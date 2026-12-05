"""Regression tests for Gmail Intelligence synchronization and persistence.

These tests pin down the failures that caused the scheduled sync to report
``total_emails_processed: 0`` even though emails existed in Gmail:

* the ``Email`` model exposes ``recipients`` (JSON), not ``recipient``;
* the ``EmailClassification`` model must accept ``reply_required``;
* storage failures must not advance the Gmail history cursor;
* the dashboard listing endpoint must read persisted emails with their
  classifications, scoped to the authenticated user.
"""

import base64
import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import event, func, select

from app.models.email import Email, EmailClassification, EmailSyncState
from app.models.user import User
from app.services import gmail_intelligence as gmail_intelligence_module
from app.services.gmail_service import GmailService


@pytest.fixture(autouse=True)
def _clear_sync_locks():
    """Avoid reusing an asyncio.Lock across different test event loops."""
    from app.services.gmail_service import _sync_locks

    _sync_locks.clear()
    yield
    _sync_locks.clear()


class _FakeExecute:
    def __init__(self, data):
        self._data = data

    def execute(self):
        return self._data


class _FakeMessages:
    def __init__(self, data):
        self._data = data

    def get(self, **kwargs):
        return _FakeExecute(self._data)


class _FakeUsers:
    def __init__(self, data):
        self._data = data

    def messages(self):
        return _FakeMessages(self._data)


class _FakeGmailService:
    def __init__(self, message_data):
        self._message_data = message_data

    def users(self):
        return _FakeUsers(self._message_data)


def _sample_email(msg_id="msg-1", recipient="me@example.com"):
    return {
        "id": msg_id,
        "thread_id": f"thread-{msg_id}",
        "subject": "Test subject",
        "sender": "sender@example.com",
        "recipient": recipient,
        "date": "2026-12-01T10:00:00+00:00",
        "snippet": "Test snippet",
        "labels": ["INBOX"],
    }


def _encoded_body(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("utf-8")


class TestModelContract:
    """Guard the ORM contract that caused the silent sync failures."""

    def test_email_accepts_recipients_and_rejects_recipient(self):
        email = Email(
            user_id="u",
            gmail_message_id="m",
            recipients={"to": "x@example.com"},
        )
        assert email.recipients == {"to": "x@example.com"}

        with pytest.raises(TypeError):
            Email(user_id="u", gmail_message_id="m", recipient="x@example.com")

    def test_classification_accepts_reply_required(self):
        classification = EmailClassification(
            user_id="u",
            email_id="e",
            category="normal",
            confidence=0.5,
            reply_required=True,
        )
        assert classification.reply_required is True


class TestInitialSync:
    """Initial (no cursor) sync must persist recent emails."""

    async def test_initial_sync_persists_email_with_recipients(
        self, db_session, test_user, monkeypatch
    ):
        async def fake_recent(self, max_results=10, query=""):
            return [_sample_email()]

        async def fake_history_id(self):
            return "H2"

        monkeypatch.setattr(GmailService, "retrieve_recent_emails", fake_recent)
        monkeypatch.setattr(GmailService, "get_history_id", fake_history_id)

        service = GmailService(user_id=test_user.id, session=db_session)
        result = await service.sync_emails_incremental(session=db_session)

        assert result["status"] == "completed"
        assert result["new_emails"] == 1
        assert result["errors"] == 0
        assert result["last_history_id"] == "H2"

        stored = (
            await db_session.execute(
                select(Email).where(Email.user_id == test_user.id)
            )
        ).scalar_one()
        assert stored.gmail_message_id == "msg-1"
        assert stored.recipients == {"to": "me@example.com"}
        assert stored.subject == "Test subject"

        state = (
            await db_session.execute(
                select(EmailSyncState).where(EmailSyncState.user_id == test_user.id)
            )
        ).scalar_one()
        assert state.last_history_id == "H2"
        assert state.last_sync_status == "completed"

    async def test_repeated_sync_does_not_duplicate(
        self, db_session, test_user, monkeypatch
    ):
        async def fake_recent(self, max_results=10, query=""):
            return [_sample_email()]

        async def fake_history_id(self):
            return "H2"

        monkeypatch.setattr(GmailService, "retrieve_recent_emails", fake_recent)
        monkeypatch.setattr(GmailService, "get_history_id", fake_history_id)

        service = GmailService(user_id=test_user.id, session=db_session)
        first = await service.sync_emails_incremental(session=db_session)
        second = await service.sync_emails_incremental(session=db_session)

        assert first["new_emails"] == 1
        assert second["status"] == "no_changes"

        count = await db_session.scalar(
            select(func.count()).select_from(Email).where(Email.user_id == test_user.id)
        )
        assert count == 1


class TestIncrementalSync:
    """History-based sync must process added messages."""

    async def test_incremental_sync_processes_added_messages(
        self, db_session, test_user, monkeypatch
    ):
        service = GmailService(user_id=test_user.id, session=db_session)
        await service.update_sync_state(
            session=db_session, last_history_id="H1", status="completed"
        )

        async def fake_history_id(self):
            return "H2"

        async def fake_list_history(
            self, start_history_id, max_results=100, max_pages=10
        ):
            self._last_history_truncated = False
            return [
                {"messagesAdded": [{"message": {"id": "msg-2"}}]},
            ]

        async def fake_fetch(self, msg_id):
            assert msg_id == "msg-2"
            return True

        monkeypatch.setattr(GmailService, "get_history_id", fake_history_id)
        monkeypatch.setattr(GmailService, "list_history", fake_list_history)
        monkeypatch.setattr(GmailService, "_fetch_and_store_email", fake_fetch)

        result = await service.sync_emails_incremental(session=db_session)

        assert result["status"] == "completed"
        assert result["new_emails"] == 1
        assert result["errors"] == 0

        state = (
            await db_session.execute(
                select(EmailSyncState).where(EmailSyncState.user_id == test_user.id)
            )
        ).scalar_one()
        assert state.last_history_id == "H2"

    async def test_fetch_and_store_full_message_uses_recipients(
        self, db_session, test_user, monkeypatch
    ):
        message_data = {
            "id": "msg-full",
            "threadId": "thread-full",
            "labelIds": ["INBOX"],
            "snippet": "snippet text",
            "payload": {
                "headers": [
                    {"name": "From", "value": "sender@example.com"},
                    {"name": "To", "value": "me@example.com"},
                    {"name": "Subject", "value": "Full subject"},
                    {"name": "Date", "value": "Mon, 01 Dec 2026 10:00:00 +0000"},
                ],
                "parts": [
                    {
                        "mimeType": "text/plain",
                        "body": {"data": _encoded_body("Hello body")},
                    }
                ],
            },
        }

        async def fake_connect(self):
            return {"service": _FakeGmailService(message_data), "user": test_user}

        monkeypatch.setattr(GmailService, "connect", fake_connect)

        service = GmailService(user_id=test_user.id, session=db_session)
        stored = await service._fetch_and_store_email("msg-full")
        assert stored is True

        row = (
            await db_session.execute(
                select(Email).where(Email.gmail_message_id == "msg-full")
            )
        ).scalar_one()
        assert row.recipients == {"to": "me@example.com"}
        assert row.body == "Hello body"
        assert row.subject == "Full subject"

        # Already stored -> False, no duplicate.
        assert await service._fetch_and_store_email("msg-full") is False

    async def test_missing_optional_headers_do_not_crash(
        self, db_session, test_user, monkeypatch
    ):
        message_data = {
            "id": "msg-min",
            "threadId": "thread-min",
            "snippet": "",
            "payload": {"headers": []},
        }

        async def fake_connect(self):
            return {"service": _FakeGmailService(message_data), "user": test_user}

        monkeypatch.setattr(GmailService, "connect", fake_connect)

        service = GmailService(user_id=test_user.id, session=db_session)
        assert await service._fetch_and_store_email("msg-min") is True

        row = (
            await db_session.execute(
                select(Email).where(Email.gmail_message_id == "msg-min")
            )
        ).scalar_one()
        assert row.recipients is None
        assert row.received_at is not None


class TestCursorSafety:
    """A storage failure must not advance the cursor past unfetched mail."""

    async def test_storage_failure_does_not_advance_cursor(
        self, db_session, test_user, monkeypatch
    ):
        service = GmailService(user_id=test_user.id, session=db_session)
        await service.update_sync_state(
            session=db_session, last_history_id="H1", status="completed"
        )

        async def fake_recent(self, max_results=10, query=""):
            # Invalid date forces the per-email store path to fail.
            return [{**_sample_email("msg-bad"), "date": "not-a-date"}]

        async def fake_history_id(self):
            return "H2"

        async def fake_list_history(
            self, start_history_id, max_results=100, max_pages=10
        ):
            self._last_history_truncated = False
            return []  # force fallback to _sync_recent_emails

        monkeypatch.setattr(GmailService, "retrieve_recent_emails", fake_recent)
        monkeypatch.setattr(GmailService, "get_history_id", fake_history_id)
        monkeypatch.setattr(GmailService, "list_history", fake_list_history)

        result = await service.sync_emails_incremental(session=db_session)

        assert result["status"] == "partial"
        assert result["errors"] == 1
        assert result["new_emails"] == 0

        state = (
            await db_session.execute(
                select(EmailSyncState).where(EmailSyncState.user_id == test_user.id)
            )
        ).scalar_one()
        assert state.last_history_id == "H1"
        assert state.last_sync_status == "partial"

    async def test_unchanged_cursor_with_no_emails_recovers(
        self, db_session, test_user, monkeypatch
    ):
        service = GmailService(user_id=test_user.id, session=db_session)
        await service.update_sync_state(
            session=db_session, last_history_id="H5", status="completed"
        )

        async def fake_recent(self, max_results=10, query=""):
            return [_sample_email("msg-recover")]

        async def fake_history_id(self):
            return "H5"

        monkeypatch.setattr(GmailService, "retrieve_recent_emails", fake_recent)
        monkeypatch.setattr(GmailService, "get_history_id", fake_history_id)

        result = await service.sync_emails_incremental(session=db_session)

        assert result["status"] == "completed"
        assert result["new_emails"] == 1

        count = await db_session.scalar(
            select(func.count()).select_from(Email).where(Email.user_id == test_user.id)
        )
        assert count == 1


class TestClassificationPersistence:
    """Classification must persist, including reply_required."""

    async def _insert_email(self, db_session, user_id, msg_id="msg-classify"):
        email = Email(
            user_id=user_id,
            gmail_message_id=msg_id,
            gmail_thread_id="thread-classify",
            subject="Action required",
            sender="boss@example.com",
            recipients={"to": "me@example.com"},
            snippet="Please review",
            labels=["INBOX"],
        )
        db_session.add(email)
        await db_session.commit()
        await db_session.refresh(email)
        return email

    async def test_classification_stores_reply_required_and_analyzed_at(
        self, db_session, test_user, monkeypatch
    ):
        email = await self._insert_email(db_session, test_user.id)

        reply = {
            "category": "important",
            "confidence": 0.92,
            "reason": "Needs action",
            "reply_required": True,
            "summary": "Please review the document",
            "action_items": ["Review document"],
            "deadlines": [],
            "suggested_action": "reply",
        }

        reply_json = json.dumps(reply)

        async def fake_complete(**kwargs):
            return reply_json

        monkeypatch.setattr(
            gmail_intelligence_module.ai_service, "complete_text", fake_complete
        )

        result = await gmail_intelligence_module.gmail_intelligence.analyze_user_emails(
            session=db_session, user_id=test_user.id, max_emails=5
        )

        assert result["processed"] == 1
        assert result["by_category"] == {"important": 1}
        assert result["reply_required"] == 1

        classification = (
            await db_session.execute(
                select(EmailClassification).where(
                    EmailClassification.email_id == email.id
                )
            )
        ).scalar_one()
        assert classification.category == "important"
        assert classification.reply_required is True
        assert classification.analyzed_at is not None

    async def test_invalid_llm_json_falls_back_to_normal(
        self, db_session, test_user, monkeypatch
    ):
        email = await self._insert_email(
            db_session, test_user.id, msg_id="msg-bad-json"
        )

        async def fake_complete(**kwargs):
            return "this is not json"

        monkeypatch.setattr(
            gmail_intelligence_module.ai_service, "complete_text", fake_complete
        )

        result = await gmail_intelligence_module.gmail_intelligence.analyze_user_emails(
            session=db_session, user_id=test_user.id, max_emails=5
        )

        assert result["processed"] == 1
        classification = (
            await db_session.execute(
                select(EmailClassification).where(
                    EmailClassification.email_id == email.id
                )
            )
        ).scalar_one()
        assert classification.category == "normal"
        assert classification.reply_required is False


class TestSyncedEmailsEndpoint:
    """The dashboard endpoint reads persisted emails, scoped per user."""

    async def test_returns_persisted_emails_with_classification(
        self, client, db_session, test_user, another_user
    ):
        own = Email(
            user_id=test_user.id,
            gmail_message_id="own-1",
            gmail_thread_id="own-thread",
            subject="Own email",
            sender="sender@example.com",
            recipients={"to": "me@example.com"},
            received_at=None,
            snippet="owned",
            labels=["INBOX"],
        )
        db_session.add(own)
        await db_session.commit()
        await db_session.refresh(own)

        db_session.add(
            EmailClassification(
                user_id=test_user.id,
                email_id=own.id,
                category="spam",
                confidence=0.8,
                reason="Promotional",
                summary="Buy now",
                action_items=[],
                deadlines=[],
                suggested_action="delete",
                reply_required=False,
            )
        )
        other = Email(
            user_id=another_user.id,
            gmail_message_id="other-1",
            subject="Other email",
            sender="other@example.com",
            recipients={"to": "other@example.com"},
            snippet="other",
            labels=["INBOX"],
        )
        db_session.add(other)
        await db_session.commit()

        response = await client.get("/api/v1/gmail/synced-emails")
        assert response.status_code == 200

        data = response.json()
        assert len(data) == 1
        assert data[0]["subject"] == "Own email"
        assert data[0]["recipient"] == "me@example.com"
        assert data[0]["classification"]["category"] == "spam"
        assert data[0]["classification"]["reply_required"] is False

    async def test_returns_empty_list_when_nothing_synced(self, client):
        response = await client.get("/api/v1/gmail/synced-emails")
        assert response.status_code == 200
        assert response.json() == []

    async def test_projection_excludes_body_columns(
        self, client, db_session, test_user
    ):
        """The summary endpoint must not load body/body_html TEXT columns."""
        db_session.add(
            Email(
                user_id=test_user.id,
                gmail_message_id="projection-1",
                gmail_thread_id="projection-thread",
                subject="Projection test",
                sender="sender@example.com",
                recipients={"to": "me@example.com"},
                snippet="visible snippet",
                body="SECRET PLAIN BODY",
                body_html="<p>SECRET HTML BODY</p>",
                labels=["INBOX"],
            )
        )
        await db_session.commit()

        engine = getattr(db_session.bind, "sync_engine", None)
        if engine is None:
            pytest.skip("Async engine not available for statement inspection")

        statements = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            if "FROM emails" in statement:
                statements.append(statement)

        event.listen(engine, "before_cursor_execute", capture)
        try:
            response = await client.get("/api/v1/gmail/synced-emails")
        finally:
            event.remove(engine, "before_cursor_execute", capture)

        assert response.status_code == 200
        payload = response.json()
        assert len(payload) == 1
        assert payload[0]["subject"] == "Projection test"
        assert payload[0]["snippet"] == "visible snippet"
        assert "body" not in payload[0]
        assert "body_html" not in payload[0]

        assert statements, "expected an emails query to be executed"
        for statement in statements:
            assert "emails.body" not in statement
            assert "emails.body_html" not in statement

class TestMessageBodyParsing:
    """Nested Gmail multipart bodies and outbound MIME must be complete."""

    def test_extracts_nested_plain_and_html_with_unpadded_data(self):
        payload = {
            "mimeType": "multipart/mixed",
            "parts": [
                {
                    "mimeType": "multipart/alternative",
                    "parts": [
                        {
                            "mimeType": "text/plain",
                            "body": {
                                "data": _encoded_body("plain nested body").rstrip("=")
                            },
                        },
                        {
                            "mimeType": "text/html",
                            "body": {"data": _encoded_body("<p>html nested</p>")},
                        },
                    ],
                },
                {
                    "mimeType": "text/plain",
                    "filename": "attachment.txt",
                    "body": {"data": _encoded_body("do not include")},
                },
            ],
        }

        body, body_html = GmailService._extract_message_bodies(payload)

        assert body == "plain nested body"
        assert body_html == "<p>html nested</p>"
        assert "do not include" not in body

    def test_outbound_message_keeps_plain_and_html_alternatives(self):
        import email

        raw = GmailService._create_message(
            "sender@example.com",
            "recipient@example.com",
            "Subject",
            "plain body",
            "<p>html body</p>",
        )
        message = email.message_from_bytes(
            base64.urlsafe_b64decode(raw), policy=email.policy.default
        )

        assert message.get_content_type() == "multipart/alternative"
        parts = {part.get_content_type() for part in message.walk()}
        assert "text/plain" in parts
        assert "text/html" in parts
        plain_body = message.get_body(preferencelist=("plain",)).get_content().strip()
        assert plain_body == "plain body"

    def test_malformed_date_falls_back_to_now(self):
        parsed = GmailService._parse_message_date("not a real date")

        assert parsed.tzinfo is not None
        assert abs((datetime.now(timezone.utc) - parsed).total_seconds()) < 5

    def test_naive_date_is_treated_as_utc(self):
        parsed = GmailService._parse_message_date("Mon, 01 Dec 2026 10:00:00")

        assert parsed.tzinfo == timezone.utc
        assert parsed.hour == 10

    async def test_connect_reuses_cached_connection(self):
        service = GmailService("user-1")
        cached_service = object()
        cached_user = object()
        service._service = cached_service
        service._connected_user = cached_user
        service._connected_at = datetime.now(timezone.utc)

        result = await service.connect()

        assert result == {"service": cached_service, "user": cached_user}


class TestHistoryPagination:
    async def test_list_history_follows_next_page_token(
        self, db_session, test_user, monkeypatch
    ):
        class _HistoryExecute:
            def __init__(self, data):
                self._data = data

            def execute(self):
                return self._data

        class _History:
            def __init__(self):
                self.calls = []

            def list(self, **kwargs):
                self.calls.append(kwargs)
                if "pageToken" not in kwargs:
                    return _HistoryExecute(
                        {"history": [{"id": "1"}], "nextPageToken": "page-2"}
                    )
                return _HistoryExecute({"history": [{"id": "2"}]})

        class _Users:
            def __init__(self, history):
                self._history = history

            def history(self):
                return self._history

        history_api = _History()
        fake_service = type("_Service", (), {"users": lambda self: _Users(history_api)})()

        async def fake_connect(self):
            return {"service": fake_service, "user": test_user}

        monkeypatch.setattr(GmailService, "connect", fake_connect)

        service = GmailService(user_id=test_user.id, session=db_session)
        records = await service.list_history("H1")

        assert [record["id"] for record in records] == ["1", "2"]
        assert history_api.calls[1]["pageToken"] == "page-2"
        assert service._last_history_truncated is False

    async def test_truncated_history_does_not_advance_cursor(
        self, db_session, test_user, monkeypatch
    ):
        service = GmailService(user_id=test_user.id, session=db_session)
        await service.update_sync_state(
            session=db_session, last_history_id="H1", status="completed"
        )

        async def fake_history_id(self):
            return "H2"

        async def fake_list_history(
            self, start_history_id, max_results=100, max_pages=10
        ):
            self._last_history_truncated = True
            return [{"messagesAdded": [{"message": {"id": "msg-3"}}]}]

        async def fake_fetch(self, msg_id):
            return True

        monkeypatch.setattr(GmailService, "get_history_id", fake_history_id)
        monkeypatch.setattr(GmailService, "list_history", fake_list_history)
        monkeypatch.setattr(GmailService, "_fetch_and_store_email", fake_fetch)

        result = await service.sync_emails_incremental(session=db_session)

        assert result["status"] == "partial"
        assert result["history_truncated"] is True
        assert result["last_history_id"] == "H1"

        state = (
            await db_session.execute(
                select(EmailSyncState).where(EmailSyncState.user_id == test_user.id)
            )
        ).scalar_one()
        assert state.last_history_id == "H1"
        assert state.last_sync_status == "partial"


class TestClassificationParsing:
    def test_string_false_reply_required_is_false(self):
        from app.services.gmail_intelligence import gmail_intelligence

        result = gmail_intelligence._parse_classification_response(
            json.dumps(
                {
                    "category": "important",
                    "confidence": "not-a-number",
                    "reason": "test",
                    "reply_required": "false",
                    "summary": "summary",
                    "action_items": ["one", "", 2],
                    "deadlines": [{"description": "due", "date": "2026-12-10"}, "soon"],
                    "suggested_action": "unexpected",
                }
            )
        )

        assert result["reply_required"] is False
        assert result["confidence"] == 0.5
        assert result["action_items"] == ["one", "2"]
        assert result["deadlines"] == [
            {"description": "due", "date": "2026-12-10"},
            {"description": "soon", "date": ""},
        ]
        assert result["suggested_action"] == "none"

    def test_string_true_reply_required_is_true(self):
        from app.services.gmail_intelligence import gmail_intelligence

        result = gmail_intelligence._parse_classification_response(
            json.dumps({"category": "normal", "reply_required": "YES"})
        )

        assert result["reply_required"] is True
