"""Regression tests for post-claim send failure handling and draft recovery.


Covers:
- Confirmed Gmail failures mark the draft "failed", never "sending".
- Ambiguous Gmail outcomes mark the draft "send_unknown" and are never retried.
- HTTP failures after the atomic claim still move the draft out of "sending".
- Draft recovery reconciles stuck/ambiguous sends without resending.
"""
import pytest
from fastapi import HTTPException
from httpx import AsyncClient

from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash
from app.models.email import EmailDraft
from app.models.user import User
from datetime import datetime, timezone

from app.core.security import hash_password
from app.services.encryption_service import encrypt_token
from app.services.gmail_service import GmailService


async def _ensure_gmail(db_session, user: User):
    user.gmail_access_token = encrypt_token("ya29.test_access_token")
    user.gmail_refresh_token = encrypt_token("test_refresh_token")
    user.gmail_connected_at = datetime.now(timezone.utc)
    user.gmail_scope = "https://www.googleapis.com/auth/gmail.send"
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


def _mock_send(monkeypatch, exc=None, message_id="msg_recovery_001", thread_id="thread_recovery_001"):
    send_calls = []

    async def fake_send(self, recipient, subject, body, body_html=None, approval_id=None):
        send_calls.append(1)
        if exc is not None:
            raise exc
        return {"id": message_id, "thread_id": thread_id}

    monkeypatch.setattr(GmailService, "send_email", fake_send)
    return send_calls


async def _seed_approved_draft(db_session, user, draft_id="draft-recovery-001", status="approved"):
    payload = {
        "action_type": "DRAFT_EMAIL",
        "recipient": "recipient@example.com",
        "subject": "Approved subject",
        "body": "Approved body",
        "body_html": None,
    }
    draft_approval = ApprovalRequest(
        id="draft-recovery-approval-001",
        user_id=user.id,
        action_type="DRAFT_EMAIL",
        summary="Approved draft",
        proposed_payload=payload,
        payload_hash=compute_canonical_payload_hash(payload),
        status=ApprovalStatus.EXECUTED.value,
    )
    db_session.add(draft_approval)
    await db_session.flush()

    draft = EmailDraft(
        id=draft_id,
        user_id=user.id,
        recipient="recipient@example.com",
        subject="Approved subject",
        body="Approved body",
        body_html=None,
        approval_id=draft_approval.id,
        status=status,
    )
    db_session.add(draft)
    await db_session.commit()
    await db_session.refresh(draft)
    return draft, draft_approval


async def _seed_send_approval(db_session, user, draft_id, status, message_id=None):
    payload = {
        "action_type": "SEND_EMAIL",
        "recipient": "recipient@example.com",
        "subject": "Approved subject",
        "body": "Approved body",
        "draft_id": draft_id,
    }
    execution_result = None
    if message_id:
        execution_result = {"message_id": message_id, "sent": True, "recipient": "recipient@example.com"}

    approval = ApprovalRequest(
        id="send-recovery-approval-001",
        user_id=user.id,
        action_type="SEND_EMAIL",
        summary="Send recovery draft",
        proposed_payload=payload,
        payload_hash=compute_canonical_payload_hash(payload),
        status=status,
        execution_result=execution_result,
    )
    db_session.add(approval)
    await db_session.commit()
    await db_session.refresh(approval)
    return approval


@pytest.mark.asyncio
async def test_confirmed_failure_marks_failed_not_sending(
    client: AsyncClient, db_session, test_user: User, monkeypatch
):
    """A confirmed Gmail rejection marks the draft failed, not sending."""
    await _ensure_gmail(db_session, test_user)
    draft, _ = await _seed_approved_draft(db_session, test_user, status="approved")

    send_calls = _mock_send(monkeypatch, exc=HTTPException(status_code=400, detail="Gmail rejected"))

    resp = await client.post(f"/api/v1/gmail/drafts/{draft.id}/send")
    assert resp.status_code == 400, resp.text
    assert send_calls == [1]

    await db_session.refresh(draft)
    assert draft.status == "failed"


@pytest.mark.asyncio
async def test_ambiguous_timeout_marks_send_unknown_and_no_retry(
    client: AsyncClient, db_session, test_user: User, monkeypatch
):
    """An ambiguous Gmail timeout marks send_unknown and never retries."""
    await _ensure_gmail(db_session, test_user)
    draft, _ = await _seed_approved_draft(db_session, test_user, status="approved")

    send_calls = _mock_send(monkeypatch, exc=TimeoutError("gateway timeout"))

    resp = await client.post(f"/api/v1/gmail/drafts/{draft.id}/send")
    assert resp.status_code == 502, resp.text
    assert "unknown" in resp.json()["detail"].lower()
    assert "not retried" in resp.json()["detail"].lower()
    assert send_calls == [1]

    await db_session.refresh(draft)
    assert draft.status == "send_unknown"

    # Duplicate sends must remain blocked because the draft is not approved.
    dup_resp = await client.post(f"/api/v1/gmail/drafts/{draft.id}/send")
    assert dup_resp.status_code == 403, dup_resp.text
    assert send_calls == [1]


@pytest.mark.asyncio
async def test_http_exception_after_claim_marks_failed(
    client: AsyncClient, db_session, test_user: User, monkeypatch
):
    """Any HTTP failure after the atomic claim moves the draft out of sending."""
    await _ensure_gmail(db_session, test_user)
    draft, _ = await _seed_approved_draft(db_session, test_user, status="approved")

    async def fake_execute(session, user_id, request_id):
        raise HTTPException(status_code=400, detail="boom")

    monkeypatch.setattr(
        "app.services.approval_service.ApprovalService.execute_approved_action",
        fake_execute,
    )

    resp = await client.post(f"/api/v1/gmail/drafts/{draft.id}/send")
    assert resp.status_code == 400, resp.text

    await db_session.refresh(draft)
    assert draft.status == "failed"


@pytest.mark.asyncio
async def test_recover_sending_draft_with_executed_approval_marks_sent(
    client: AsyncClient, db_session, test_user: User
):
    """Recovery of a sending draft with a persisted message_id marks sent."""
    await _ensure_gmail(db_session, test_user)
    draft = EmailDraft(
        id="draft-recover-sent-001",
        user_id=test_user.id,
        recipient="recipient@example.com",
        subject="Sub",
        body="Body",
        status="sending",
    )
    db_session.add(draft)
    await db_session.commit()
    await db_session.refresh(draft)
    await _seed_send_approval(db_session, test_user, draft.id, ApprovalStatus.EXECUTED.value, message_id="msg_persisted")

    resp = await client.post(f"/api/v1/gmail/drafts/{draft.id}/recover")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "sent"
    assert data["message_id"] == "msg_persisted"

    await db_session.refresh(draft)
    assert draft.status == "sent"
    assert draft.message_id == "msg_persisted"


@pytest.mark.asyncio
async def test_recover_sending_draft_with_executing_no_evidence_marks_send_unknown(
    client: AsyncClient, db_session, test_user: User
):
    """Recovery of a sending draft with no completion evidence marks send_unknown."""
    await _ensure_gmail(db_session, test_user)
    draft = EmailDraft(
        id="draft-recover-unknown-001",
        user_id=test_user.id,
        recipient="recipient@example.com",
        subject="Sub",
        body="Body",
        status="sending",
    )
    db_session.add(draft)
    await db_session.commit()
    await db_session.refresh(draft)
    await _seed_send_approval(db_session, test_user, draft.id, ApprovalStatus.EXECUTING.value)

    resp = await client.post(f"/api/v1/gmail/drafts/{draft.id}/recover")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "send_unknown"

    await db_session.refresh(draft)
    assert draft.status == "send_unknown"

    # Repeated recovery is idempotent and still does not retry.
    resp2 = await client.post(f"/api/v1/gmail/drafts/{draft.id}/recover")
    assert resp2.status_code == 200
    assert resp2.json()["status"] == "send_unknown"


@pytest.mark.asyncio
async def test_recover_sending_draft_without_send_approval_marks_failed(
    client: AsyncClient, db_session, test_user: User
):
    """A sending draft with no SEND_EMAIL approval is treated as a non-send."""
    await _ensure_gmail(db_session, test_user)
    draft = EmailDraft(
        id="draft-recover-none-001",
        user_id=test_user.id,
        recipient="recipient@example.com",
        subject="Sub",
        body="Body",
        status="sending",
    )
    db_session.add(draft)
    await db_session.commit()

    resp = await client.post(f"/api/v1/gmail/drafts/{draft.id}/recover")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "failed"

    await db_session.refresh(draft)
    assert draft.status == "failed"


@pytest.mark.asyncio
async def test_recover_sending_draft_with_failed_approval_marks_failed(
    client: AsyncClient, db_session, test_user: User
):
    """A sending draft whose send approval failed is marked failed."""
    await _ensure_gmail(db_session, test_user)
    draft = EmailDraft(
        id="draft-recover-fail-001",
        user_id=test_user.id,
        recipient="recipient@example.com",
        subject="Sub",
        body="Body",
        status="sending",
    )
    db_session.add(draft)
    await db_session.commit()
    await db_session.refresh(draft)
    await _seed_send_approval(db_session, test_user, draft.id, ApprovalStatus.FAILED.value)

    resp = await client.post(f"/api/v1/gmail/drafts/{draft.id}/recover")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "failed"

    await db_session.refresh(draft)
    assert draft.status == "failed"


@pytest.mark.asyncio
async def test_recover_send_unknown_with_executed_approval_marks_sent(
    client: AsyncClient, db_session, test_user: User
):
    """Recovery of a send_unknown draft with completion evidence marks sent."""
    await _ensure_gmail(db_session, test_user)
    draft = EmailDraft(
        id="draft-recover-unknown-sent-001",
        user_id=test_user.id,
        recipient="recipient@example.com",
        subject="Sub",
        body="Body",
        status="send_unknown",
    )
    db_session.add(draft)
    await db_session.commit()
    await db_session.refresh(draft)
    await _seed_send_approval(db_session, test_user, draft.id, ApprovalStatus.EXECUTED.value, message_id="msg_late")

    resp = await client.post(f"/api/v1/gmail/drafts/{draft.id}/recover")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "sent"

    await db_session.refresh(draft)
    assert draft.status == "sent"
    assert draft.message_id == "msg_late"


@pytest.mark.asyncio
async def test_recover_non_recoverable_draft_returns_400(
    client: AsyncClient, db_session, test_user: User
):
    """Recovery of sent/failed/approved drafts is rejected."""
    await _ensure_gmail(db_session, test_user)
    for status in ("sent", "failed", "approved", "draft"):
        draft = EmailDraft(
            id=f"draft-recover-bad-{status}",
            user_id=test_user.id,
            recipient="recipient@example.com",
            subject="Sub",
            body="Body",
            status=status,
        )
        db_session.add(draft)
    await db_session.commit()

    for status in ("sent", "failed", "approved", "draft"):
        resp = await client.post(f"/api/v1/gmail/drafts/draft-recover-bad-{status}/recover")
        assert resp.status_code == 400, (status, resp.text)
        assert "not in a recoverable state" in resp.json()["detail"].lower()
