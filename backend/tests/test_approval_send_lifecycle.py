"""Regression tests for the complete draft lifecycle and the approval state machine.

Covers:
- Generate draft -> approve -> send (real execution, no mocked execution layer)
- Gmail message ID persisted on the draft record
- Duplicate sends prevented (409)
- Send blocked when draft is not approved (403)
- Send blocked for drafts owned by other users (404)
- State machine: duplicate approve rejected (400), double execution rejected
- Stuck EXECUTING recovery: no evidence -> FAILED (no retry); message_id evidence -> EXECUTED (no resend)
- Repeated recovery attempts are safe / idempotent
- Crash-between-EXECUTING-and-EXECUTED (uncertain outcome) never blindly resends
"""
import pytest
from types import SimpleNamespace
from unittest.mock import MagicMock
from datetime import datetime, timezone

from httpx import AsyncClient
from app.models.user import User
from app.models.email import Email, EmailDraft
from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash
from app.core.security import hash_password
from app.services.encryption_service import encrypt_token


@pytest.mark.asyncio
async def _ensure_gmail(db_session, user: User):
    """Ensure a user has Gmail credentials stored (idempotent; updates in place)."""
    user.gmail_access_token = encrypt_token("ya29.test_access_token")
    user.gmail_refresh_token = encrypt_token("test_refresh_token")
    user.gmail_connected_at = datetime.now(timezone.utc)
    user.gmail_scope = (
        "https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/gmail.readonly"
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest.mark.asyncio
async def _make_user_with_gmail(db_session, user_id, email_suffix=""):
    user = User(
        id=user_id,
        email=f"user{email_suffix}@test.com",
        full_name="Test User",
        hashed_password=hash_password("testpassword123"),
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return await _ensure_gmail(db_session, user)


def _mock_gmail_send(monkeypatch, message_id="msg_lifecycle_001", thread_id="thread_lifecycle_001"):
    mock_service = MagicMock()
    mock_service.users().messages().send().execute.return_value = {
        "id": message_id,
        "threadId": thread_id,
    }

    async def mock_connect_with_user(self):
        return {
            "service": mock_service,
            "user": SimpleNamespace(id=getattr(self, "user_id", "user"), email="user@test.com"),
        }

    monkeypatch.setattr("app.services.gmail_service.GmailService.connect", mock_connect_with_user)
    return mock_service


@pytest.mark.asyncio
async def test_full_draft_lifecycle_generate_approve_send(
    client: AsyncClient, db_session, test_user: User, monkeypatch
):
    """1. Generate -> Approve -> Send. Gmail returns a message ID; DB records sent + message_id."""
    # Give the user Gmail credentials
    await _ensure_gmail(db_session, test_user)

    # Synced email to generate a draft for
    email = Email(
        id="lifecycle-email-001",
        user_id=test_user.id,
        gmail_message_id="lifecycle-email-001",
        gmail_thread_id="lifecycle-thread-001",
        subject="Hello",
        sender="sender@example.com",
        recipients={"to": "me@example.com"},
        received_at=datetime.now(timezone.utc),
        body="Original body",
        labels=["INBOX"],
    )
    db_session.add(email)
    await db_session.commit()

    async def mock_generate_draft(session, user_id, email, classification):
        return "Thank you for your email."

    monkeypatch.setattr(
        "app.services.gmail_intelligence.gmail_intelligence.generate_draft",
        mock_generate_draft,
    )
    _mock_gmail_send(monkeypatch)

    # Step 1: Generate draft
    gen_resp = await client.post(f"/api/v1/gmail/emails/{email.id}/draft")
    assert gen_resp.status_code == 200, gen_resp.text
    gen_data = gen_resp.json()
    draft_id = gen_data["draft_id"]
    approval_id = gen_data["approval_id"]
    assert gen_data["status"] == "draft"
    # No message ID at draft time
    assert gen_data.get("message_id") is None

    draft = await db_session.get(EmailDraft, draft_id)
    approval = await db_session.get(ApprovalRequest, approval_id)
    assert draft.status == "draft"
    assert draft.approval_id == approval.id
    assert approval.status == ApprovalStatus.PENDING.value
    assert approval.action_type == "DRAFT_EMAIL"

    # Step 2: Approve the exact draft (DRAFT_EMAIL -> APPROVED -> EXECUTED, draft marked "approved")
    appr_resp = await client.post(
        f"/api/v1/approvals/{approval_id}/approve",
        json={"recipient": "sender@example.com", "subject": "Re: Hello", "body": "Thank you."},
    )
    assert appr_resp.status_code == 200, appr_resp.text
    assert appr_resp.json()["status"] == "EXECUTED"

    await db_session.refresh(draft)
    await db_session.refresh(approval)
    assert draft.status == "approved"
    assert approval.status == ApprovalStatus.EXECUTED.value

    # Step 3: Send only after explicit user action
    send_resp = await client.post(f"/api/v1/gmail/drafts/{draft_id}/send")
    assert send_resp.status_code == 200, send_resp.text
    send_data = send_resp.json()
    assert send_data["status"] == "sent"
    assert send_data["message_id"] == "msg_lifecycle_001"

    # Step 4: DB records the sent status AND the message ID
    await db_session.refresh(draft)
    assert draft.status == "sent"
    assert draft.message_id == "msg_lifecycle_001"

    # Step 5: Duplicate sends are prevented
    dup_resp = await client.post(f"/api/v1/gmail/drafts/{draft_id}/send")
    assert dup_resp.status_code == 409, dup_resp.text
    assert "already been sent" in dup_resp.json()["detail"].lower()


@pytest.mark.asyncio
async def test_send_blocked_when_draft_not_approved(
    client: AsyncClient, db_session, test_user: User
):
    """A draft in 'draft' status cannot be sent."""
    draft = EmailDraft(
        id="draft-not-approved-001",
        user_id=test_user.id,
        recipient="recipient@example.com",
        subject="Not Approved",
        body="Body",
        status="draft",
    )
    db_session.add(draft)
    await db_session.commit()

    resp = await client.post("/api/v1/gmail/drafts/draft-not-approved-001/send")
    assert resp.status_code == 403
    assert "not approved" in resp.json()["detail"].lower()


@pytest.mark.asyncio
async def test_send_unowned_draft(client: AsyncClient, db_session):
    """Users cannot send drafts owned by another user."""
    other_user = User(
        id="send-other-user-id",
        email="send-other@example.com",
        full_name="Other User",
        hashed_password=hash_password("dummy-hash"),
        is_active=True,
    )
    db_session.add(other_user)
    await db_session.commit()

    draft = EmailDraft(
        id="draft-other-user-001",
        user_id="send-other-user-id",
        recipient="recipient@example.com",
        subject="Other User Draft",
        body="Body",
        status="approved",
    )
    db_session.add(draft)
    await db_session.commit()

    resp = await client.post("/api/v1/gmail/drafts/draft-other-user-001/send")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_duplicate_approval_rejected_and_double_execution_blocked(
    client: AsyncClient, db_session, test_user: User, monkeypatch
):
    """Repeated approval requests are handled safely (400 on duplicate, not a second send)."""
    await _ensure_gmail(db_session, test_user)

    approval = ApprovalRequest(
        id="approval-dup-001",
        user_id=test_user.id,
        action_type="SEND_EMAIL",
        summary="Dup send test",
        proposed_payload={
            "to": "recipient@example.com",
            "subject": "Test",
            "body": "Body",
        },
        payload_hash=compute_canonical_payload_hash({
            "to": "recipient@example.com",
            "subject": "Test",
            "body": "Body",
        }),
        status=ApprovalStatus.PENDING.value,
    )
    db_session.add(approval)
    await db_session.commit()

    _mock_gmail_send(monkeypatch)

    # Approval only authorizes the send; it must not call Gmail.
    res1 = await client.post("/api/v1/approvals/approval-dup-001/approve")
    assert res1.status_code == 200, res1.text
    assert res1.json()["status"] == "APPROVED"

    # Duplicate approval is rejected (request is no longer PENDING).
    res2 = await client.post("/api/v1/approvals/approval-dup-001/approve")
    assert res2.status_code == 400

    # The separate explicit send action performs the one delivery.
    res3 = await client.post("/api/v1/approvals/approval-dup-001/send")
    assert res3.status_code == 200, res3.text
    assert res3.json()["status"] == "EXECUTED"

    # A second send is rejected after execution.
    res4 = await client.post("/api/v1/approvals/approval-dup-001/send")
    assert res4.status_code == 400



@pytest.mark.asyncio
async def test_send_email_approval_does_not_send_until_explicit_send(
    client: AsyncClient, db_session, test_user: User, monkeypatch
):
    """Approving a SEND_EMAIL request must not call Gmail; explicit /send does."""
    await _ensure_gmail(db_session, test_user)
    mock_service = _mock_gmail_send(monkeypatch)
    # Clear the setup-time chained MagicMock call so assertions reflect only
    # calls made by the endpoint under test.
    mock_service.reset_mock()

    payload = {"to": "recipient@example.com", "subject": "Approval test", "body": "Hello"}
    approval = ApprovalRequest(
        id="approval-explicit-send-001",
        user_id=test_user.id,
        action_type="SEND_EMAIL",
        summary="Explicit send lifecycle",
        proposed_payload=payload,
        payload_hash=compute_canonical_payload_hash(payload),
        status=ApprovalStatus.PENDING.value,
    )
    db_session.add(approval)
    await db_session.commit()

    approve_response = await client.post(
        "/api/v1/approvals/approval-explicit-send-001/approve"
    )
    assert approve_response.status_code == 200, approve_response.text
    assert approve_response.json()["status"] == ApprovalStatus.APPROVED.value
    mock_service.users().messages().send.assert_not_called()

    send_response = await client.post(
        "/api/v1/approvals/approval-explicit-send-001/send"
    )
    assert send_response.status_code == 200, send_response.text
    assert send_response.json()["status"] == ApprovalStatus.EXECUTED.value
    mock_service.users().messages().send.assert_called_once()

    duplicate_response = await client.post(
        "/api/v1/approvals/approval-explicit-send-001/send"
    )
    assert duplicate_response.status_code == 400
    mock_service.users().messages().send.assert_called_once()


@pytest.mark.asyncio
async def test_recover_stale_executing_no_evidence_marks_failed_no_retry(
    client: AsyncClient, db_session, test_user: User, monkeypatch
):
    """Recovery of EXECUTING with no durable delivery evidence -> FAILED, never retried."""
    send_calls = []

    async def mock_send_email(self, recipient, subject, body, body_html=None, approval_id=None):
        send_calls.append(1)
        return {"id": "msg_should_not_send", "thread_id": "t"}

    monkeypatch.setattr("app.services.gmail_service.GmailService.send_email", mock_send_email)

    approval = ApprovalRequest(
        id="recover-no-evidence-001",
        user_id=test_user.id,
        action_type="SEND_EMAIL",
        summary="Recovery no evidence",
        proposed_payload={"to": "r@e.com", "subject": "S", "body": "B"},
        payload_hash=compute_canonical_payload_hash({"to": "r@e.com", "subject": "S", "body": "B"}),
        status=ApprovalStatus.EXECUTING.value,
    )
    db_session.add(approval)
    await db_session.commit()

    resp = await client.post("/api/v1/approvals/recover-no-evidence-001/recover")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "FAILED"
    assert "recovery" in resp.json()["error_message"].lower()
    assert "not retried" in resp.json()["error_message"].lower()

    # No blind retry happened
    assert send_calls == []

    # Repeated recovery on an already-FAILED approval is a 400 (not EXECUTING)
    resp2 = await client.post("/api/v1/approvals/recover-no-evidence-001/recover")
    assert resp2.status_code == 400


@pytest.mark.asyncio
async def test_recover_stale_executing_with_message_id_marks_executed_no_resend(
    client: AsyncClient, db_session, test_user: User, monkeypatch
):
    """Recovery of EXECUTING with a persisted message_id -> EXECUTED, no resend."""
    send_calls = []

    async def mock_send_email(self, recipient, subject, body, body_html=None, approval_id=None):
        send_calls.append(1)
        return {"id": "msg_should_not_send", "thread_id": "t"}

    monkeypatch.setattr("app.services.gmail_service.GmailService.send_email", mock_send_email)

    approval = ApprovalRequest(
        id="recover-with-evidence-001",
        user_id=test_user.id,
        action_type="SEND_EMAIL",
        summary="Recovery with evidence",
        proposed_payload={"to": "r@e.com", "subject": "S", "body": "B"},
        payload_hash=compute_canonical_payload_hash({"to": "r@e.com", "subject": "S", "body": "B"}),
        status=ApprovalStatus.EXECUTING.value,
        execution_result={"message_id": "msg_persisted_123", "sent": True},
    )
    db_session.add(approval)
    await db_session.commit()

    resp = await client.post("/api/v1/approvals/recover-with-evidence-001/recover")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "EXECUTED"

    # No blind resend
    assert send_calls == []


@pytest.mark.asyncio
async def test_recover_non_executing_and_nonexistent(
    client: AsyncClient, db_session, test_user: User
):
    """Recovery of non-EXECUTING approval returns 400; nonexistent returns 404."""
    approval = ApprovalRequest(
        id="recover-pending-001",
        user_id=test_user.id,
        action_type="SEND_EMAIL",
        summary="Pending recovery",
        proposed_payload={"to": "r@e.com", "subject": "S", "body": "B"},
        payload_hash=compute_canonical_payload_hash({"to": "r@e.com", "subject": "S", "body": "B"}),
        status=ApprovalStatus.PENDING.value,
    )
    db_session.add(approval)
    await db_session.commit()

    resp = await client.post("/api/v1/approvals/recover-pending-001/recover")
    assert resp.status_code == 400
    assert "not in executing state" in resp.json()["detail"].lower()

    resp2 = await client.post("/api/v1/approvals/nonexistent-recover-001/recover")
    assert resp2.status_code == 404


@pytest.mark.asyncio
async def test_uncertain_outcome_never_blindly_resends(
    client: AsyncClient, db_session, test_user: User, monkeypatch
):
    """Simulates a crash after Gmail accepted the send but before EXECUTED was committed.

    The DB still shows EXECUTING with no durable execution_result, so recovery
    marks FAILED and never resends (safe: a duplicate Gmail send is avoided even
    though the message may already have been delivered).
    """
    send_calls = []

    async def mock_send_email(self, recipient, subject, body, body_html=None, approval_id=None):
        send_calls.append(1)
        return {"id": "msg_uncertain", "thread_id": "t"}

    monkeypatch.setattr("app.services.gmail_service.GmailService.send_email", mock_send_email)

    approval = ApprovalRequest(
        id="recover-uncertain-001",
        user_id=test_user.id,
        action_type="SEND_EMAIL",
        summary="Uncertain outcome",
        proposed_payload={"to": "r@e.com", "subject": "S", "body": "B"},
        payload_hash=compute_canonical_payload_hash({"to": "r@e.com", "subject": "S", "body": "B"}),
        status=ApprovalStatus.EXECUTING.value,
        # execution_result is NULL in DB: the Gmail send may have succeeded but
        # we have no durable evidence of it.
    )
    db_session.add(approval)
    await db_session.commit()

    resp = await client.post("/api/v1/approvals/recover-uncertain-001/recover")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "FAILED"
    assert send_calls == []
