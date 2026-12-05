"""Concurrency and payload-binding regression tests for sending an approved draft.

These tests use a file-backed SQLite database so two requests can operate on
separate connections concurrently. The shared in-memory test database uses a
single connection and cannot model a real database race.
"""
import asyncio

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import get_db
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models.approval import (
    ApprovalRequest,
    ApprovalStatus,
    compute_canonical_payload_hash,
)
from app.models.base import Base
from app.models.email import EmailDraft
from app.models.user import User
from app.services.gmail_service import GmailService

USER_ID = "concurrency-user-001"
DRAFT_ID = "concurrency-draft-001"
APPROVAL_ID = "concurrency-approval-001"

DRAFT_PAYLOAD = {
    "action_type": "DRAFT_EMAIL",
    "recipient": "recipient@example.com",
    "subject": "Approved subject",
    "body": "Approved body",
    "body_html": None,
}


@pytest_asyncio.fixture
async def session_factory(tmp_path):
    db_path = tmp_path / "send-concurrency.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    async with engine.begin() as conn:
        await conn.exec_driver_sql("PRAGMA journal_mode=WAL;")
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    try:
        yield factory
    finally:
        await engine.dispose()


async def _seed(factory, draft_status="approved", draft_overrides=None):
    async with factory() as session:
        session.add(
            User(
                id=USER_ID,
                email="concurrency@example.com",
                full_name="Concurrency User",
                hashed_password=hash_password("testpassword123"),
                is_active=True,
            )
        )
        session.add(
            ApprovalRequest(
                id=APPROVAL_ID,
                user_id=USER_ID,
                action_type="DRAFT_EMAIL",
                summary="Approved draft",
                proposed_payload=DRAFT_PAYLOAD,
                payload_hash=compute_canonical_payload_hash(DRAFT_PAYLOAD),
                status=ApprovalStatus.EXECUTED.value,
            )
        )
        draft = EmailDraft(
            id=DRAFT_ID,
            user_id=USER_ID,
            recipient=DRAFT_PAYLOAD["recipient"],
            subject=DRAFT_PAYLOAD["subject"],
            body=DRAFT_PAYLOAD["body"],
            body_html=DRAFT_PAYLOAD["body_html"],
            approval_id=APPROVAL_ID,
            status=draft_status,
        )
        for key, value in (draft_overrides or {}).items():
            setattr(draft, key, value)
        session.add(draft)
        await session.commit()


def _auth_headers():
    token = create_access_token(user_id=USER_ID, email="concurrency@example.com")
    return {"Authorization": f"Bearer {token}"}


async def _post_send():
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
        headers=_auth_headers(),
    ) as client:
        return await client.post(f"/api/v1/gmail/drafts/{DRAFT_ID}/send")


def _install_db_override(factory):
    async def override():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override


@pytest.mark.asyncio
async def test_concurrent_send_requests_send_only_once(session_factory, monkeypatch):
    """Two simultaneous send requests result in one send and one conflict."""
    factory = session_factory
    await _seed(factory)

    send_calls = []

    async def fake_send(self, recipient, subject, body, body_html=None, approval_id=None):
        send_calls.append(approval_id)
        await asyncio.sleep(0.2)
        return {"id": "msg-concurrent-1", "thread_id": "thread-concurrent-1"}

    monkeypatch.setattr(GmailService, "send_email", fake_send)

    _install_db_override(factory)
    try:
        first, second = await asyncio.gather(_post_send(), _post_send())
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert sorted([first.status_code, second.status_code]) == [200, 409], (
        first.status_code,
        second.text,
        second.status_code,
        second.text,
    )
    assert len(send_calls) == 1

    async with factory() as session:
        draft = await session.get(EmailDraft, DRAFT_ID)
        assert draft.status == "sent"
        assert draft.message_id == "msg-concurrent-1"


@pytest.mark.asyncio
async def test_atomic_claim_allows_only_one_winner(session_factory):
    """The compare-and-set claim can succeed for exactly one concurrent writer."""
    factory = session_factory
    await _seed(factory)

    async def claim():
        async with factory() as session:
            result = await session.execute(
                update(EmailDraft)
                .where(
                    EmailDraft.id == DRAFT_ID,
                    EmailDraft.status == "approved",
                )
                .values(status="sending")
            )
            await session.commit()
            return result.rowcount

    rowcounts = sorted(await asyncio.gather(claim(), claim()))
    assert rowcounts == [0, 1]

    async with factory() as session:
        draft = await session.get(EmailDraft, DRAFT_ID)
        assert draft.status == "sending"


@pytest.mark.asyncio
async def test_send_rejected_when_draft_differs_from_approved_payload(
    session_factory, monkeypatch
):
    """Content changed after approval is never sent."""
    factory = session_factory
    await _seed(factory, draft_overrides={"body": "tampered body"})

    send_calls = []

    async def fake_send(self, recipient, subject, body, body_html=None, approval_id=None):
        send_calls.append(1)
        return {"id": "should-not-send", "thread_id": "t"}

    monkeypatch.setattr(GmailService, "send_email", fake_send)

    _install_db_override(factory)
    try:
        response = await _post_send()
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 409, response.text
    assert "no longer matches" in response.json()["detail"].lower()
    assert send_calls == []

    async with factory() as session:
        draft = await session.get(EmailDraft, DRAFT_ID)
        assert draft.status == "approved"


@pytest.mark.asyncio
async def test_send_rejected_when_approval_payload_hash_mismatches(
    session_factory, monkeypatch
):
    """A mutated approved payload that no longer matches its hash is rejected."""
    factory = session_factory
    await _seed(factory)

    async with factory() as session:
        approval = await session.get(ApprovalRequest, APPROVAL_ID)
        approval.proposed_payload = dict(approval.proposed_payload, body="changed after approval")
        await session.commit()

    send_calls = []

    async def fake_send(self, recipient, subject, body, body_html=None, approval_id=None):
        send_calls.append(1)
        return {"id": "should-not-send", "thread_id": "t"}

    monkeypatch.setattr(GmailService, "send_email", fake_send)

    _install_db_override(factory)
    try:
        response = await _post_send()
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 409, response.text
    assert "integrity verification" in response.json()["detail"].lower()
    assert send_calls == []
