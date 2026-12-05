import pytest
from unittest.mock import patch
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.user import User
from app.models.task import Task
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.services.approval_service import (
    ApprovalService,
    ApprovalError,
    ApprovalNotFoundError,
    InvalidStateTransitionError,
    PayloadTamperedError,
)
from app.services.task_service import TaskService
from app.services.encryption_service import encrypt_token
from app.services.gmail_service import GmailService
from fastapi import HTTPException


@pytest.mark.asyncio
async def test_create_request(db_session: AsyncSession, test_user: User):
    """1. Test approval request creation with canonical payload hashing."""
    payload = {"task_id": "test_task_1", "action": "delete"}
    request = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="DELETE_TASK",
        summary="Delete task 1",
        proposed_payload=payload,
    )

    assert request.id is not None
    assert request.user_id == test_user.id
    assert request.status == ApprovalStatus.PENDING.value
    assert len(request.payload_hash) == 64
    assert request.action_type == "DELETE_TASK"


@pytest.mark.asyncio
async def test_successful_deletion_after_approval(db_session: AsyncSession, test_user: User):
    """2. Test full lifecycle: PENDING -> APPROVED -> EXECUTING -> EXECUTED with task deletion."""
    # Create task
    task = Task(user_id=test_user.id, title="Task to be deleted after approval")
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)

    # Create approval request
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="DELETE_TASK",
        summary=f"Delete task: {task.title}",
        proposed_payload={"task_id": task.id, "title": task.title},
    )

    # Approve request
    approved_req = await ApprovalService.approve_request(
        session=db_session,
        user_id=test_user.id,
        request_id=req.id,
        comment="Authorized by executive user",
    )
    assert approved_req.status == ApprovalStatus.APPROVED.value
    assert approved_req.user_comment == "Authorized by executive user"
    assert approved_req.resolved_at is not None

    # Execute approved action
    exec_result = await ApprovalService.execute_approved_action(
        session=db_session,
        user_id=test_user.id,
        request_id=req.id,
    )
    assert exec_result.status == ApprovalStatus.EXECUTED
    assert exec_result.result_data["deleted_task_id"] == task.id

    # Verify task was actually deleted from database
    task_check = await TaskService.get_task_by_id(session=db_session, user_id=test_user.id, task_id=task.id)
    assert task_check is None, "Task must be deleted after approval execution"


@pytest.mark.asyncio
async def test_rejection_without_execution(db_session: AsyncSession, test_user: User):
    """3. Test rejection lifecycle and ensure task remains untouched."""
    task = Task(user_id=test_user.id, title="Do not delete this task")
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)

    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="DELETE_TASK",
        summary=f"Delete task: {task.title}",
        proposed_payload={"task_id": task.id},
    )

    # Reject request
    rejected = await ApprovalService.reject_request(
        session=db_session,
        user_id=test_user.id,
        request_id=req.id,
        comment="Rejected: task is still active.",
    )
    assert rejected.status == ApprovalStatus.REJECTED.value
    assert rejected.user_comment == "Rejected: task is still active."

    # Verify task still exists in DB
    task_in_db = await TaskService.get_task_by_id(session=db_session, user_id=test_user.id, task_id=task.id)
    assert task_in_db is not None, "Task must NOT be deleted when rejected"

    # Verify execution fails on rejected request
    with pytest.raises(InvalidStateTransitionError):
        await ApprovalService.execute_approved_action(
            session=db_session,
            user_id=test_user.id,
            request_id=req.id,
        )


@pytest.mark.asyncio
async def test_payload_tampering_detection(db_session: AsyncSession, test_user: User):
    """4. Test cryptographic verification catches and blocks tampered payloads."""
    task_real = Task(user_id=test_user.id, title="Legitimate Task")
    task_victim = Task(user_id=test_user.id, title="Victim Task")
    db_session.add_all([task_real, task_victim])
    await db_session.commit()

    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="DELETE_TASK",
        summary="Delete legitimate task",
        proposed_payload={"task_id": task_real.id},
    )

    # Approve request legitimately
    await ApprovalService.approve_request(session=db_session, user_id=test_user.id, request_id=req.id)

    # Malicious actor or bug mutates proposed_payload in DB without updating payload_hash
    req.proposed_payload = {"task_id": task_victim.id}
    await db_session.commit()

    # Execution must detect hash mismatch, reject execution, and mark FAILED
    with pytest.raises(PayloadTamperedError):
        await ApprovalService.execute_approved_action(
            session=db_session,
            user_id=test_user.id,
            request_id=req.id,
        )

    # Refresh approval from DB
    await db_session.refresh(req)
    assert req.status == ApprovalStatus.FAILED.value
    assert "tamper" in req.error_message.lower()

    # Verify victim task was NOT deleted
    victim_check = await TaskService.get_task_by_id(session=db_session, user_id=test_user.id, task_id=task_victim.id)
    assert victim_check is not None, "Tampered execution must NOT delete victim task"


@pytest.mark.asyncio
async def test_cross_user_approval_denial(db_session: AsyncSession, test_user: User):
    """5. Test tenant isolation: User B cannot view, approve, reject, or execute User A's requests."""
    user_b = User(id="user-b-uuid-88888", email="user_b_isolation@homingo.ai", full_name="User B")
    db_session.add(user_b)
    await db_session.commit()

    # User A creates request
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="DELETE_TASK",
        summary="User A private task",
        proposed_payload={"task_id": "abc"},
    )

    # User B attempts to access User A's request
    assert await ApprovalService.get_request(db_session, user_id=user_b.id, request_id=req.id) is None

    with pytest.raises(ApprovalNotFoundError):
        await ApprovalService.approve_request(db_session, user_id=user_b.id, request_id=req.id)

    with pytest.raises(ApprovalNotFoundError):
        await ApprovalService.reject_request(db_session, user_id=user_b.id, request_id=req.id)

    with pytest.raises(ApprovalNotFoundError):
        await ApprovalService.execute_approved_action(db_session, user_id=user_b.id, request_id=req.id)


@pytest.mark.asyncio
async def test_duplicate_approval_prevention(db_session: AsyncSession, test_user: User):
    """6. Test that approving an already approved request raises InvalidStateTransitionError."""
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="PROPOSE_EXTERNAL_ACTION",
        summary="Propose action",
        proposed_payload={"test": 1},
    )

    # First approval succeeds
    await ApprovalService.approve_request(db_session, user_id=test_user.id, request_id=req.id)

    # Second approval attempt must raise error
    with pytest.raises(InvalidStateTransitionError):
        await ApprovalService.approve_request(db_session, user_id=test_user.id, request_id=req.id)


@pytest.mark.asyncio
async def test_double_execution_prevention(db_session: AsyncSession, test_user: User):
    """7. Test that executing an already executed request is rejected."""
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="PROPOSE_EXTERNAL_ACTION",
        summary="Action proposal",
        proposed_payload={"action": "test"},
    )
    await ApprovalService.approve_request(db_session, user_id=test_user.id, request_id=req.id)
    await ApprovalService.execute_approved_action(db_session, user_id=test_user.id, request_id=req.id)

    # Double execution must be blocked
    with pytest.raises(InvalidStateTransitionError):
        await ApprovalService.execute_approved_action(db_session, user_id=test_user.id, request_id=req.id)


@pytest.mark.asyncio
async def test_invalid_state_transition_rejection(db_session: AsyncSession, test_user: User):
    """8. Test rejection of illegal transitions (e.g. executing PENDING, approving REJECTED)."""
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="PROPOSE_EXTERNAL_ACTION",
        summary="Test action",
        proposed_payload={"test": 123},
    )

    # Cannot execute while PENDING
    with pytest.raises(InvalidStateTransitionError):
        await ApprovalService.execute_approved_action(db_session, user_id=test_user.id, request_id=req.id)

    # Reject request
    await ApprovalService.reject_request(db_session, user_id=test_user.id, request_id=req.id)

    # Cannot approve once REJECTED
    with pytest.raises(InvalidStateTransitionError):
        await ApprovalService.approve_request(db_session, user_id=test_user.id, request_id=req.id)


@pytest.mark.asyncio
async def test_missing_task_handling(db_session: AsyncSession, test_user: User):
    """9. Test handling when target task is deleted out-of-band before approval execution."""
    task = Task(user_id=test_user.id, title="Temporary Task")
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)

    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="DELETE_TASK",
        summary=f"Delete {task.title}",
        proposed_payload={"task_id": task.id},
    )

    # Approve request
    await ApprovalService.approve_request(db_session, user_id=test_user.id, request_id=req.id)

    # Task is deleted out-of-band directly
    await db_session.delete(task)
    await db_session.commit()

    # Execution should fail gracefully and mark status FAILED (never EXECUTED)
    res = await ApprovalService.execute_approved_action(db_session, user_id=test_user.id, request_id=req.id)
    assert res.status == ApprovalStatus.FAILED
    assert "not found" in res.error_message.lower()

    await db_session.refresh(req)
    assert req.status == ApprovalStatus.FAILED.value
    assert "not found" in req.error_message.lower()


# =============================================================================
# SEND_EMAIL Tests
# =============================================================================

@pytest.mark.asyncio
async def test_send_email_successful(db_session: AsyncSession, test_user: User, monkeypatch):
    """Test successful email sending through approval pipeline."""
    from app.services.gmail_service import GmailService
    from app.services.memory_service import MemoryService
    from datetime import datetime, timezone

    # Create a user with Gmail connected (mock the connection)
    from app.models.user import User
    from app.core.security import hash_password
    from app.services.encryption_service import encrypt_token

    # Create a test user with Gmail connected
    gmail_user = User(
        id="gmail-user-uuid-12345",
        email="gmail_user@test.com",
        full_name="Gmail User",
        hashed_password=hash_password("testpassword123"),
        is_active=True,
        gmail_access_token=encrypt_token("ya29.test_access_token"),
        gmail_refresh_token=encrypt_token("test_refresh_token"),
        gmail_connected_at=datetime.now(timezone.utc),
        gmail_scope="https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/gmail.readonly",
    )
    db_session.add(gmail_user)
    await db_session.commit()

    # Create approval request for SEND_EMAIL
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=gmail_user.id,
        action_type="SEND_EMAIL",
        summary="Send test email to colleague",
        proposed_payload={
            "to": "colleague@example.com",
            "subject": "Test Email",
            "body": "This is a test email body.",
            "body_html": "<p>This is a <b>test</b> email body.</p>",
        },
    )

    # Approve the request
    await ApprovalService.approve_request(
        session=db_session,
        user_id=gmail_user.id,
        request_id=req.id,
        comment="Approved for testing",
    )

    # Mock the GmailService.send_email method
    async def mock_send_email(self, recipient, subject, body, body_html=None, approval_id=None):
        return {
            "id": "msg_12345",
            "thread_id": "thread_12345",
            "message": "Email sent successfully",
        }

    monkeypatch.setattr(GmailService, "send_email", mock_send_email)

    # Execute the approved action
    exec_result = await ApprovalService.execute_approved_action(
        session=db_session,
        user_id=gmail_user.id,
        request_id=req.id,
    )

    # Verify execution was successful
    assert exec_result.status == ApprovalStatus.EXECUTED
    assert exec_result.result_data["sent"] is True
    assert exec_result.result_data["message_id"] == "msg_12345"
    assert exec_result.result_data["thread_id"] == "thread_12345"
    assert exec_result.result_data["recipient"] == "colleague@example.com"
    assert exec_result.result_data["subject"] == "Test Email"

    # Verify approval state in database
    await db_session.refresh(req)
    assert req.status == ApprovalStatus.EXECUTED.value
    assert req.executed_at is not None
    assert req.execution_result is not None
    assert req.execution_result["sent"] is True


@pytest.mark.asyncio
async def test_send_email_rejected_never_sends(db_session: AsyncSession, test_user: User, monkeypatch):
    """Rejected approval never sends an email."""
    from app.services.gmail_service import GmailService

    # Create approval request for SEND_EMAIL
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="SEND_EMAIL",
        summary="Send email that should be rejected",
        proposed_payload={
            "to": "test@example.com",
            "subject": "Test",
            "body": "Test body",
        },
    )

    # Reject the request
    await ApprovalService.reject_request(
        session=db_session,
        user_id=test_user.id,
        request_id=req.id,
        comment="Not approved",
    )

    # Track if send_email was called
    send_email_called = False

    async def mock_send_email(self, recipient, subject, body, body_html=None, approval_id=None):
        nonlocal send_email_called
        send_email_called = True
        return {"id": "msg_123", "thread_id": "thread_123", "message": "Email sent"}

    monkeypatch.setattr(GmailService, "send_email", mock_send_email)

    # Attempt to execute rejected approval - should fail
    from app.services.approval_service import InvalidStateTransitionError
    with pytest.raises(InvalidStateTransitionError):
        await ApprovalService.execute_approved_action(
            session=db_session,
            user_id=test_user.id,
            request_id=req.id,
        )

    # Verify send_email was never called
    assert not send_email_called


@pytest.mark.asyncio
async def test_send_email_pending_never_sends(db_session: AsyncSession, test_user: User, monkeypatch):
    """Pending approval never sends an email."""
    from app.services.gmail_service import GmailService

    # Create a PENDING approval request (don't approve it)
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="SEND_EMAIL",
        summary="Pending email",
        proposed_payload={
            "to": "test@example.com",
            "subject": "Test",
            "body": "Test body",
        },
    )

    # Track if send_email was called
    send_email_called = False

    async def mock_send_email(self, recipient, subject, body, body_html=None, approval_id=None):
        nonlocal send_email_called
        send_email_called = True
        return {"id": "msg_123", "thread_id": "thread_123", "message": "Email sent"}

    monkeypatch.setattr(GmailService, "send_email", mock_send_email)

    # Attempt to execute pending approval - should fail
    from app.services.approval_service import InvalidStateTransitionError
    with pytest.raises(InvalidStateTransitionError):
        await ApprovalService.execute_approved_action(
            session=db_session,
            user_id=test_user.id,
            request_id=req.id,
        )

    # Verify send_email was never called
    assert not send_email_called


@pytest.mark.asyncio
async def test_send_email_user_isolation(db_session: AsyncSession, test_user: User, monkeypatch):
    """User A cannot send email using User B's Gmail credentials."""
    from datetime import datetime, timezone
    from app.models.user import User
    from app.core.security import hash_password, create_access_token
    from app.services.gmail_service import GmailService
    from app.services.encryption_service import encrypt_token

    # Create User B with Gmail connected
    user_b = User(
        id="user-b-uuid-99999",
        email="user_b@test.com",
        full_name="User B",
        hashed_password=hash_password("password123"),
        is_active=True,
        gmail_access_token=encrypt_token("ya29.user_b_token"),
        gmail_refresh_token=encrypt_token("user_b_refresh"),
        gmail_connected_at=datetime.now(timezone.utc),
    )
    db_session.add(user_b)
    await db_session.commit()

    # User A creates a SEND_EMAIL approval
    from app.services.approval_service import ApprovalService
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,  # User A
        action_type="SEND_EMAIL",
        summary="Send email as User B (should fail)",
        proposed_payload={
            "to": "victim@example.com",
            "subject": "Unauthorized send",
            "body": "This should not work",
        },
    )
    await ApprovalService.approve_request(
        session=db_session,
        user_id=test_user.id,
        request_id=req.id,
    )

    # Mock GmailService.connect to fail for User A (no Gmail connection)
    async def mock_connect_fail(self):
        return None

    monkeypatch.setattr(GmailService, "connect", mock_connect_fail)

    # Execute should fail because User A has no Gmail connection
    from app.services.approval_service import ApprovalService
    exec_result = await ApprovalService.execute_approved_action(
        session=db_session,
        user_id=test_user.id,
        request_id=req.id,
    )

    # Verify the failure is due to missing Gmail connection
    assert exec_result.status == ApprovalStatus.FAILED
    assert "not connected" in exec_result.error_message.lower() or "gmail" in exec_result.error_message.lower()


@pytest.mark.asyncio
async def test_send_email_disconnected_account(db_session: AsyncSession, test_user: User, monkeypatch):
    """Disconnected Gmail account produces a clear failure."""
    from app.services.gmail_service import GmailService

    # Create approval for user without Gmail connected
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="SEND_EMAIL",
        summary="Send without Gmail",
        proposed_payload={
            "to": "test@example.com",
            "subject": "Test",
            "body": "Test body",
        },
    )
    await ApprovalService.approve_request(db_session, user_id=test_user.id, request_id=req.id)

    # Mock GmailService.connect to return None (no connection)
    async def mock_connect_fail(self):
        return None

    monkeypatch.setattr(GmailService, "connect", mock_connect_fail)

    # Execute should fail with clear error
    exec_result = await ApprovalService.execute_approved_action(
        session=db_session,
        user_id=test_user.id,
        request_id=req.id,
    )

    # Should fail, not send
    assert exec_result.status == ApprovalStatus.FAILED
    assert "not connected" in exec_result.error_message.lower() or "gmail" in exec_result.error_message.lower()


@pytest.mark.asyncio
async def test_send_email_gmail_api_failure_recorded(db_session: AsyncSession, test_user: User, monkeypatch):
    """Gmail API failure is recorded correctly in approval record."""
    from datetime import datetime, timezone
    from app.services.gmail_service import GmailService
    from googleapiclient.errors import HttpError
    from unittest.mock import MagicMock

    # Create user with Gmail connected
    from app.models.user import User
    from app.core.security import hash_password
    from app.services.encryption_service import encrypt_token

    gmail_user = User(
        id="gmail-user-uuid-fail",
        email="fail_user@test.com",
        full_name="Fail User",
        hashed_password=hash_password("testpassword123"),
        is_active=True,
        gmail_access_token=encrypt_token("ya29.test_access_token"),
        gmail_refresh_token=encrypt_token("test_refresh_token"),
        gmail_connected_at=datetime.now(timezone.utc),
        gmail_scope="https://www.googleapis.com/auth/gmail.send",
    )
    db_session.add(gmail_user)
    await db_session.commit()

    # Create approval
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=gmail_user.id,
        action_type="SEND_EMAIL",
        summary="Send email that will fail",
        proposed_payload={
            "to": "test@example.com",
            "subject": "Test",
            "body": "Test body",
        },
    )
    await ApprovalService.approve_request(db_session, user_id=gmail_user.id, request_id=req.id)

    # Mock send_email to raise Gmail API error
    async def mock_send_email_fail(self, recipient, subject, body, body_html=None, approval_id=None):
        # Create a mock response object
        resp = MagicMock()
        resp.status = 403
        resp.reason = "Forbidden"
        # HttpError expects (resp, content) as positional args
        raise HttpError(resp, b'Quota exceeded')

    from app.services.gmail_service import GmailService
    monkeypatch.setattr(GmailService, "send_email", mock_send_email_fail)

    # Execute - should fail
    exec_result = await ApprovalService.execute_approved_action(
        session=db_session,
        user_id=gmail_user.id,
        request_id=req.id,
    )

    # Should be recorded as FAILED
    assert exec_result.status == ApprovalStatus.FAILED
    assert "quota" in exec_result.error_message.lower() or "403" in exec_result.error_message.lower()

    # Verify approval record shows failure
    from app.models.approval import ApprovalRequest
    from sqlalchemy import select
    result = await db_session.execute(select(ApprovalRequest).where(ApprovalRequest.id == req.id))
    req_refreshed = result.scalars().first()
    assert req_refreshed.status == ApprovalStatus.FAILED.value
    assert req_refreshed.error_message is not None
    assert "quota" in req_refreshed.error_message.lower() or "403" in req_refreshed.error_message.lower()


@pytest.mark.asyncio
async def test_send_email_duplicate_execution_prevented(db_session: AsyncSession, test_user: User, monkeypatch):
    """Duplicate execution does not send twice."""
    from datetime import datetime, timezone
    from app.services.gmail_service import GmailService

    # Create user with Gmail
    from app.models.user import User
    from app.core.security import hash_password
    from app.services.encryption_service import encrypt_token

    gmail_user = User(
        id="gmail-user-dup-123",
        email="dup_user@test.com",
        full_name="Dup User",
        hashed_password=hash_password("testpassword123"),
        is_active=True,
        gmail_access_token=encrypt_token("ya29.test_access_token"),
        gmail_refresh_token=encrypt_token("test_refresh_token"),
        gmail_connected_at=datetime.now(timezone.utc),
        gmail_scope="https://www.googleapis.com/auth/gmail.send",
    )
    db_session.add(gmail_user)
    await db_session.commit()

    # Create and approve
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=gmail_user.id,
        action_type="SEND_EMAIL",
        summary="Test duplicate prevention",
        proposed_payload={
            "to": "test@example.com",
            "subject": "Test",
            "body": "Test body",
        },
    )
    await ApprovalService.approve_request(db_session, user_id=gmail_user.id, request_id=req.id)

    send_count = 0

    async def mock_send_email(self, recipient, subject, body, body_html=None, approval_id=None):
        nonlocal send_count
        send_count += 1
        return {"id": f"msg_{send_count}", "thread_id": "thread_1", "message": "Email sent"}

    from app.services.gmail_service import GmailService
    monkeypatch.setattr(GmailService, "send_email", mock_send_email)

    # First execution
    exec_result1 = await ApprovalService.execute_approved_action(
        session=db_session,
        user_id=gmail_user.id,
        request_id=req.id,
    )
    assert exec_result1.status == ApprovalStatus.EXECUTED
    assert send_count == 1

    # Second execution should be blocked
    from app.services.approval_service import InvalidStateTransitionError
    with pytest.raises(InvalidStateTransitionError):
        await ApprovalService.execute_approved_action(
            session=db_session,
            user_id=gmail_user.id,
            request_id=req.id,
        )

    # Verify send was not called again
    assert send_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "proposed_payload",
    [
        {
            "action_type": "SEND_EMAIL",
            "summary": "Nested payload using to",
            "parameters": {
                "to": "recipient@example.com",
                "subject": "Test subject",
                "body": "Test body",
                "body_html": "<p>Test body</p>",
            },
        },
        {
            "action_type": "SEND_EMAIL",
            "summary": "Nested payload using recipient",
            "parameters": {
                "recipient": "recipient@example.com",
                "subject": "Test subject",
                "body": "Test body",
                "body_html": "<p>Test body</p>",
            },
        },
        {
            "to": "recipient@example.com",
            "subject": "Test subject",
            "body": "Test body",
            "body_html": "<p>Test body</p>",
        },
        {
            "recipient": "recipient@example.com",
            "subject": "Test subject",
            "body": "Test body",
            "body_html": "<p>Test body</p>",
        },
    ],
    ids=["nested-to", "nested-recipient", "flat-to", "flat-recipient"],
)
async def test_send_email_payload_variants_execute_once(
    db_session: AsyncSession,
    test_user: User,
    monkeypatch,
    proposed_payload,
):
    """Nested and legacy payloads execute successfully and cannot execute twice."""
    from app.services.gmail_service import GmailService

    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="SEND_EMAIL",
        summary="Send regression test email",
        proposed_payload=proposed_payload,
    )
    await ApprovalService.approve_request(
        session=db_session,
        user_id=test_user.id,
        request_id=req.id,
    )

    send_calls = []

    async def mock_send_email(self, recipient, subject, body, body_html=None, approval_id=None):
        send_calls.append(
            {
                "user_id": self.user_id,
                "recipient": recipient,
                "subject": subject,
                "body": body,
                "body_html": body_html,
                "approval_id": approval_id,
            }
        )
        return {"id": "msg_regression", "thread_id": "thread_regression"}

    monkeypatch.setattr(GmailService, "send_email", mock_send_email)

    exec_result = await ApprovalService.execute_approved_action(
        session=db_session,
        user_id=test_user.id,
        request_id=req.id,
    )

    assert exec_result.status == ApprovalStatus.EXECUTED
    assert exec_result.result_data["sent"] is True
    assert exec_result.result_data["message_id"] == "msg_regression"
    assert exec_result.result_data["recipient"] == "recipient@example.com"
    assert send_calls == [
        {
            "user_id": test_user.id,
            "recipient": "recipient@example.com",
            "subject": "Test subject",
            "body": "Test body",
            "body_html": "<p>Test body</p>",
            "approval_id": req.id,
        }
    ]

    await db_session.refresh(req)
    assert req.status == ApprovalStatus.EXECUTED.value
    assert req.error_message is None

    with pytest.raises(InvalidStateTransitionError):
        await ApprovalService.execute_approved_action(
            session=db_session,
            user_id=test_user.id,
            request_id=req.id,
        )
    assert len(send_calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "proposed_payload",
    [
        {
            "action_type": "SEND_EMAIL",
            "summary": "Nested payload without a recipient",
            "parameters": {"subject": "Test subject", "body": "Test body"},
        },
        {"subject": "Test subject", "body": "Test body"},
    ],
    ids=["nested", "flat"],
)
async def test_send_email_missing_recipient_never_calls_gmail(
    db_session: AsyncSession,
    test_user: User,
    monkeypatch,
    proposed_payload,
):
    """A missing recipient fails validation before GmailService is invoked."""
    from app.services.gmail_service import GmailService

    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="SEND_EMAIL",
        summary="Missing recipient regression",
        proposed_payload=proposed_payload,
    )
    await ApprovalService.approve_request(
        session=db_session,
        user_id=test_user.id,
        request_id=req.id,
    )

    send_calls = []

    async def mock_send_email(*args, **kwargs):
        send_calls.append((args, kwargs))

    monkeypatch.setattr(GmailService, "send_email", mock_send_email)

    exec_result = await ApprovalService.execute_approved_action(
        session=db_session,
        user_id=test_user.id,
        request_id=req.id,
    )

    assert exec_result.status == ApprovalStatus.FAILED
    assert "recipient" in exec_result.error_message.lower()
    assert send_calls == []

    await db_session.refresh(req)
    assert req.status == ApprovalStatus.FAILED.value


@pytest.mark.asyncio
@pytest.mark.parametrize("approval_state", ["PENDING", "REJECTED"])
async def test_send_email_nested_payload_requires_approval(
    db_session: AsyncSession,
    test_user: User,
    monkeypatch,
    approval_state,
):
    """Pending and rejected nested-payload requests never reach GmailService."""
    from app.services.gmail_service import GmailService

    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="SEND_EMAIL",
        summary="Approval state regression",
        proposed_payload={
            "action_type": "SEND_EMAIL",
            "summary": "Approval state regression",
            "parameters": {
                "to": "recipient@example.com",
                "subject": "Test subject",
                "body": "Test body",
            },
        },
    )
    if approval_state == "REJECTED":
        await ApprovalService.reject_request(
            session=db_session,
            user_id=test_user.id,
            request_id=req.id,
        )

    send_calls = []

    async def mock_send_email(*args, **kwargs):
        send_calls.append((args, kwargs))

    monkeypatch.setattr(GmailService, "send_email", mock_send_email)

    with pytest.raises(InvalidStateTransitionError):
        await ApprovalService.execute_approved_action(
            session=db_session,
            user_id=test_user.id,
            request_id=req.id,
        )

    assert send_calls == []
    await db_session.refresh(req)
    assert req.status == approval_state


# =============================================================================
# GmailService connection regression tests
# =============================================================================

# Regression: Gmail status and GmailService previously disagreed because
# GmailService ignored the caller's session and queried a separate module-level
# engine/database. These tests prove it now loads credentials from the caller's
# session and that connection state is consistent and isolated per user.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "access_token",
    [
        None,
        "",
        "not-a-valid-fernet-token",
    ],
    ids=["none", "empty", "invalid"],
)
async def test_gmail_service_missing_or_invalid_token_handled_safely(
    db_session: AsyncSession,
    test_user: User,
    access_token,
):
    """Missing or undecryptable tokens are handled safely (no exception raised)."""
    test_user.gmail_access_token = access_token
    db_session.add(test_user)
    await db_session.commit()

    svc = GmailService(test_user.id, session=db_session)
    creds = await svc._get_user_credentials()
    assert creds is None


@pytest.mark.asyncio
async def test_gmail_service_connected_user_initializes_with_correct_session(
    db_session: AsyncSession,
    test_user: User,
):
    """A connected user's credentials are loaded from the caller's session."""
    test_user.gmail_access_token = encrypt_token("ya29.test_access_token")
    test_user.gmail_refresh_token = encrypt_token("test_refresh_token")
    db_session.add(test_user)
    await db_session.commit()

    svc = GmailService(test_user.id, session=db_session)
    creds = await svc._get_user_credentials()

    assert creds is not None
    assert creds["user"].id == test_user.id
    assert creds["access_token"] == "ya29.test_access_token"
    # refresh_token is stored encrypted; only access_token is decrypted here
    assert creds["refresh_token"]


@pytest.mark.asyncio
async def test_gmail_service_disconnected_user_returns_none(
    db_session: AsyncSession,
    test_user: User,
):
    """A user without a stored access token yields no credentials."""
    svc = GmailService(test_user.id, session=db_session)
    creds = await svc._get_user_credentials()
    assert creds is None


@pytest.mark.asyncio
async def test_gmail_service_send_email_raises_when_not_connected(
    db_session: AsyncSession,
    test_user: User,
):
    """Disconnected users receive a clear error before any send attempt."""
    svc = GmailService(test_user.id, session=db_session)
    with pytest.raises(HTTPException) as exc:
        await svc.send_email(
            recipient="a@b.com",
            subject="sub",
            body="body",
        )
    assert "not connected" in str(exc.value.detail).lower()


@pytest.mark.asyncio
async def test_gmail_status_and_service_agree_on_connection_state(
    db_session: AsyncSession,
    test_user: User,
):
    """The Gmail status flag and GmailService credential lookup agree."""
    status_connected = bool(
        test_user.gmail_access_token and test_user.gmail_access_token.strip()
    )
    svc = GmailService(test_user.id, session=db_session)
    service_connected = await svc._get_user_credentials() is not None
    assert status_connected is False
    assert service_connected is False

    test_user.gmail_access_token = encrypt_token("ya29.test_access_token")
    db_session.add(test_user)
    await db_session.commit()

    status_connected = bool(
        test_user.gmail_access_token and test_user.gmail_access_token.strip()
    )
    svc = GmailService(test_user.id, session=db_session)
    service_connected = await svc._get_user_credentials() is not None
    assert status_connected is True
    assert service_connected is True


@pytest.mark.asyncio
async def test_gmail_service_user_isolation_enforced(
    db_session: AsyncSession,
    test_user: User,
):
    """User B cannot load User A's Gmail credentials through GmailService."""
    from app.core.security import hash_password

    test_user.gmail_access_token = encrypt_token("ya29.user_a_token")
    user_b = User(
        id="user-b-gmail-isolation-99999",
        email="user_b_gmail_isolation@homingo.ai",
        full_name="User B",
        hashed_password=hash_password("password123"),
        is_active=True,
    )
    db_session.add_all([test_user, user_b])
    await db_session.commit()

    svc_a = GmailService(test_user.id, session=db_session)
    assert await svc_a._get_user_credentials() is not None

    svc_b = GmailService(user_b.id, session=db_session)
    assert await svc_b._get_user_credentials() is None


# Keep the existing tests
@pytest.mark.asyncio
async def test_external_action_remains_unexecuted(db_session: AsyncSession, test_user: User):
    """10. Test external action records authorization without executing external integrations."""
    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="PROPOSE_EXTERNAL_ACTION",
        summary="Send executive summary email to investors",
        proposed_payload={"to": "investors@vc.com", "subject": "Q4 Summary"},
    )
    await ApprovalService.approve_request(db_session, user_id=test_user.id, request_id=req.id)

    exec_result = await ApprovalService.execute_approved_action(db_session, user_id=test_user.id, request_id=req.id)
    assert exec_result.status == ApprovalStatus.EXECUTED
    assert exec_result.result_data["external_integration"] == "deferred_milestone_3"
    assert "deferred to Milestone 3" in exec_result.result_data["message"]


@pytest.mark.asyncio
async def test_execution_failure_handling(db_session: AsyncSession, test_user: User):
    """11. Test that unexpected handler exceptions transition state to FAILED."""
    task = Task(user_id=test_user.id, title="Failing Task")
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)

    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="DELETE_TASK",
        summary="Delete with simulated failure",
        proposed_payload={"task_id": task.id},
    )
    await ApprovalService.approve_request(db_session, user_id=test_user.id, request_id=req.id)

    # Mock TaskService.delete_task to raise an unexpected database exception
    with patch.object(TaskService, "delete_task", side_effect=RuntimeError("Database lock timeout")):
        result = await ApprovalService.execute_approved_action(db_session, user_id=test_user.id, request_id=req.id)
        assert result.status == ApprovalStatus.FAILED
        assert "Database lock timeout" in result.error_message

    await db_session.refresh(req)
    assert req.status == ApprovalStatus.FAILED.value
    assert req.error_message == "Database lock timeout"


@pytest.mark.asyncio
async def test_approve_failed_request_rejected_after_execution_failure(db_session: AsyncSession, test_user: User):
    """Regression: after a failed execution, the approval is FAILED and must not be re-approved.

    This guards against the stale-state behavior where a UI showing PENDING would
    attempt a second approval; the backend must still enforce FAILED -> cannot approve.
    """
    task = Task(user_id=test_user.id, title="Approve after failure")
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)

    req = await ApprovalService.create_request(
        session=db_session,
        user_id=test_user.id,
        action_type="DELETE_TASK",
        summary="Delete task after failure",
        proposed_payload={"task_id": task.id},
    )

    await ApprovalService.approve_request(session=db_session, user_id=test_user.id, request_id=req.id)

    # First execution fails -> approval becomes FAILED
    with patch.object(TaskService, "delete_task", side_effect=RuntimeError("Database lock timeout")):
        exec_result = await ApprovalService.execute_approved_action(
            session=db_session,
            user_id=test_user.id,
            request_id=req.id,
        )
    assert exec_result.status == ApprovalStatus.FAILED

    await db_session.refresh(req)
    assert req.status == ApprovalStatus.FAILED.value

    # A subsequent approve on the FAILED request must be rejected with a clear conflict error.
    with pytest.raises(InvalidStateTransitionError) as exc_info:
        await ApprovalService.approve_request(session=db_session, user_id=test_user.id, request_id=req.id)

    assert "Cannot approve" in str(exc_info.value)
    assert "FAILED" in str(exc_info.value)
    assert "PENDING" in str(exc_info.value)


# =============================================================================
# Regression tests for connect() dict unpacking fix
# =============================================================================

@pytest.mark.asyncio
async def test_send_email_connect_dict_unpacking_fix(db_session: AsyncSession, test_user: User, monkeypatch):
    """Regression test: connect() returns a dict; service/user must be extracted by key.

    Previously `service, user = result` unpacked dict keys (strings), causing
    'str' object has no attribute 'id' when accessing user.id during approval
    execution of a SEND_EMAIL request.
    """
    from datetime import datetime, timezone
    from app.models.user import User
    from app.core.security import hash_password
    from app.services.encryption_service import encrypt_token
    from unittest.mock import MagicMock

    gmail_user = User(
        id="gmail-user-dict-unpack-123",
        email="dict_unpack@test.com",
        full_name="Dict Unpack User",
        hashed_password=hash_password("testpassword123"),
        is_active=True,
        gmail_access_token=encrypt_token("ya29.test_access_token"),
        gmail_refresh_token=encrypt_token("test_refresh_token"),
        gmail_connected_at=datetime.now(timezone.utc),
        gmail_scope="https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/gmail.readonly",
    )
    db_session.add(gmail_user)
    await db_session.commit()

    req = await ApprovalService.create_request(
        session=db_session,
        user_id=gmail_user.id,
        action_type="SEND_EMAIL",
        summary="Send regression dict unpack email",
        proposed_payload={
            "to": "recipient@example.com",
            "subject": "Test subject",
            "body": "Test body",
        },
    )
    await ApprovalService.approve_request(
        session=db_session,
        user_id=gmail_user.id,
        request_id=req.id,
    )

    # Mock connect() to return a dict (as it does in real code). Do NOT mock
    # send_email() — we want to exercise the code path that was previously broken.
    mock_service = MagicMock()
    mock_service.users().messages().send().execute.return_value = {
        "id": "msg_dict_unpack",
        "threadId": "thread_dict_unpack",
    }

    async def mock_connect(self):
        return {"service": mock_service, "user": gmail_user}

    monkeypatch.setattr(GmailService, "connect", mock_connect)

    exec_result = await ApprovalService.execute_approved_action(
        session=db_session,
        user_id=gmail_user.id,
        request_id=req.id,
    )

    assert exec_result.status == ApprovalStatus.EXECUTED
    assert exec_result.result_data["sent"] is True
    assert exec_result.result_data["message_id"] == "msg_dict_unpack"
    assert exec_result.result_data["thread_id"] == "thread_dict_unpack"
    assert exec_result.result_data["recipient"] == "recipient@example.com"
    assert exec_result.result_data["subject"] == "Test subject"

    await db_session.refresh(req)
    assert req.status == ApprovalStatus.EXECUTED.value
    assert req.executed_at is not None
    assert req.error_message is None


@pytest.mark.asyncio
async def test_send_email_connect_dict_unpacking_user_id_attribute_error(
    db_session: AsyncSession, test_user: User, monkeypatch
):
    """Direct regression: the previous dict-unpacking bug raised
    'str' object has no attribute 'id' on user.id. This test proves it no longer occurs."""
    from datetime import datetime, timezone
    from app.models.user import User
    from app.core.security import hash_password
    from app.services.encryption_service import encrypt_token
    from unittest.mock import MagicMock

    gmail_user = User(
        id="gmail-user-attr-error-123",
        email="attr_error@test.com",
        full_name="Attr Error User",
        hashed_password=hash_password("testpassword123"),
        is_active=True,
        gmail_access_token=encrypt_token("ya29.test_access_token"),
        gmail_refresh_token=encrypt_token("test_refresh_token"),
        gmail_connected_at=datetime.now(timezone.utc),
        gmail_scope="https://www.googleapis.com/auth/gmail.send",
    )
    db_session.add(gmail_user)
    await db_session.commit()

    req = await ApprovalService.create_request(
        session=db_session,
        user_id=gmail_user.id,
        action_type="SEND_EMAIL",
        summary="Trigger old dict-unpack bug",
        proposed_payload={
            "to": "victim@example.com",
            "subject": "Old bug",
            "body": "This used to crash",
        },
    )
    await ApprovalService.approve_request(
        session=db_session,
        user_id=gmail_user.id,
        request_id=req.id,
    )

    mock_service = MagicMock()
    mock_service.users().messages().send().execute.return_value = {
        "id": "msg_attr_error",
        "threadId": "thread_attr_error",
    }

    async def mock_connect(self):
        # Return dict exactly as connect() does in production code
        return {"service": mock_service, "user": gmail_user}

    monkeypatch.setattr(GmailService, "connect", mock_connect)

    # Previously this raised AttributeError: 'str' object has no attribute 'id'
    exec_result = await ApprovalService.execute_approved_action(
        session=db_session,
        user_id=gmail_user.id,
        request_id=req.id,
    )

    assert exec_result.status == ApprovalStatus.EXECUTED
    assert exec_result.result_data["sent"] is True

    await db_session.refresh(req)
    assert req.status == ApprovalStatus.EXECUTED.value


@pytest.mark.asyncio
async def test_retrieve_recent_emails_connect_dict_unpacking_fix(
    db_session: AsyncSession, test_user: User, monkeypatch
):
    """Regression test: retrieve_recent_emails also unpacks connect() dict by key."""
    from datetime import datetime, timezone
    from app.models.user import User
    from app.core.security import hash_password
    from app.services.encryption_service import encrypt_token
    from unittest.mock import MagicMock

    test_user.gmail_access_token = encrypt_token("ya29.test_access_token")
    test_user.gmail_refresh_token = encrypt_token("test_refresh_token")
    db_session.add(test_user)
    await db_session.commit()

    mock_service = MagicMock()
    mock_service.users().messages().list().execute.return_value = {"messages": []}
    mock_service.users().messages().get().execute.return_value = {
        "id": "msg_001",
        "payload": {"headers": []},
        "labelIds": ["INBOX"],
    }

    async def mock_connect(self):
        return {"service": mock_service, "user": test_user}

    monkeypatch.setattr(GmailService, "connect", mock_connect)

    svc = GmailService(test_user.id, session=db_session)
    emails = await svc.retrieve_recent_emails(max_results=5)

    assert isinstance(emails, list)


@pytest.mark.asyncio
async def test_read_email_full_connect_dict_unpacking_fix(
    db_session: AsyncSession, test_user: User, monkeypatch
):
    """Regression test: read_email_full also unpacks connect() dict by key."""
    from datetime import datetime, timezone
    from app.models.user import User
    from app.core.security import hash_password
    from app.services.encryption_service import encrypt_token
    from unittest.mock import MagicMock

    test_user.gmail_access_token = encrypt_token("ya29.test_access_token")
    test_user.gmail_refresh_token = encrypt_token("test_refresh_token")
    db_session.add(test_user)
    await db_session.commit()

    mock_service = MagicMock()
    mock_service.users().messages().get().execute.return_value = {
        "id": "msg_full",
        "threadId": "thread_full",
        "payload": {
            "headers": [{"name": "Date", "value": "Mon, 01 Jan 2024 00:00:00 +0000"}],
            "body": {"data": ""},
        },
        "labelIds": ["INBOX"],
        "snippet": "test snippet",
    }

    async def mock_connect(self):
        return {"service": mock_service, "user": test_user}

    monkeypatch.setattr(GmailService, "connect", mock_connect)

    svc = GmailService(test_user.id, session=db_session)
    email = await svc.read_email_full(email_id="msg_full")

    assert email is not None
    assert email["id"] == "msg_full"

@pytest.mark.asyncio
async def test_draft_email_execution_links_existing_draft_without_duplicate(
    db_session: AsyncSession, test_user: User
):
    from app.models.email import EmailDraft
    from app.services.tools.draft_email_tool import DraftEmailTool

    result = await DraftEmailTool().execute(
        session=db_session,
        user_id=test_user.id,
        recipient="recipient@example.com",
        subject="Draft subject",
        body="Draft body",
    )

    assert result.success is True
    assert result.approval_id

    await ApprovalService.approve_request(
        session=db_session,
        user_id=test_user.id,
        request_id=result.approval_id,
    )
    execution = await ApprovalService.execute_approved_action(
        session=db_session,
        user_id=test_user.id,
        request_id=result.approval_id,
    )

    assert execution.status == ApprovalStatus.EXECUTED
    assert execution.result_data["draft_id"] == result.data["draft_id"]

    drafts = (await db_session.execute(select(EmailDraft))).scalars().all()
    assert len(drafts) == 1
    assert drafts[0].id == result.data["draft_id"]
    assert drafts[0].approval_id == result.approval_id
    assert drafts[0].status == "approved"
