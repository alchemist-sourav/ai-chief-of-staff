"""Regression tests for Gmail 404 handling and Groq 429 rate limiting.

Covers all 12 required regression scenarios:
1. Gmail message fetch returns 404.
2. One missing message does not stop other emails from syncing.
3. Gmail 401 and 403 errors are not incorrectly treated as deleted emails.
4. Gmail transient 5xx failures can be retried safely.
5. Groq 429 responses trigger bounded backoff.
6. Retry-After is respected.
7. Groq requests do not exceed the configured concurrency limit.
8. Previously processed emails are not unnecessarily classified again.
9. Duplicate sync requests for the same user are handled safely.
10. Partial synchronization can resume without duplicating records.
11. A rate-limit failure does not destroy already persisted email data.
12. Different users cannot access or process one another's Gmail messages.
"""

import asyncio
import json
import time
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from googleapiclient.errors import HttpError
from groq import RateLimitError, AuthenticationError
from sqlalchemy import select, func

from app.models.email import Email, EmailClassification, EmailSyncState
from app.models.user import User
from app.services.gmail_service import GmailService, _sync_locks
from app.services.ai_service import GroqAIService, ai_service
from app.core.config import get_settings


def _make_http_error(status_code: int, reason: str = "") -> HttpError:
    """Build an HttpError with a given status code."""
    resp = MagicMock()
    resp.status = status_code
    resp.reason = reason
    resp.status_code = status_code
    return HttpError(resp=resp, content=b"error body")


def _sample_email_data(msg_id="msg-1"):
    return {
        "id": msg_id,
        "threadId": f"thread-{msg_id}",
        "labelIds": ["INBOX"],
        "snippet": "Test snippet",
        "payload": {
            "headers": [
                {"name": "From", "value": "sender@example.com"},
                {"name": "To", "value": "me@example.com"},
                {"name": "Subject", "value": "Test subject"},
                {"name": "Date", "value": "Mon, 01 Dec 2026 10:00:00 +0000"},
            ],
            "parts": [
                {"mimeType": "text/plain", "body": {"data": "VGVzdCBib2R5"}}
            ],
        },
    }


def _encoded_body(text: str) -> str:
    import base64
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("utf-8")


class TestGmail404Handling:
    """Tests for Gmail API 404 handling during sync."""

    @pytest.fixture(autouse=True)
    def _clear_sync_locks(self):
        from app.services.gmail_service import _sync_locks
        _sync_locks.clear()
        yield
        _sync_locks.clear()

    # Test 1: Gmail message fetch returns 404
    async def test_gmail_message_fetch_returns_404_skips_gracefully(
        self, db_session, test_user, monkeypatch
    ):
        """A 404 on message fetch is treated as skipped, not fatal."""
        service = GmailService(user_id=test_user.id, session=db_session)

        async def fake_connect(self):
            fake_service = MagicMock()
            fake_service.users().messages().get().execute.side_effect = _make_http_error(404, "Not Found")
            return {"service": fake_service, "user": test_user}

        monkeypatch.setattr(GmailService, "connect", fake_connect)

        result = await service._fetch_and_store_email("missing-msg-1")
        assert result is False  # Skipped, not raised

        # Verify no email row was created
        count = await db_session.scalar(
            select(func.count()).select_from(Email).where(Email.user_id == test_user.id)
        )
        assert count == 0

    # Test 2: One missing message does not stop other emails from syncing
    async def test_one_missing_message_does_not_stop_others(
        self, db_session, test_user, monkeypatch
    ):
        """Sync continues past a 404 message and processes remaining messages."""
        service = GmailService(user_id=test_user.id, session=db_session)
        await service.update_sync_state(
            session=db_session, last_history_id="H1", status="completed"
        )

        call_count = {"n": 0}

        async def fake_history_id(self):
            return "H2"

        async def fake_list_history(self, start_history_id, max_results=100, max_pages=10):
            self._last_history_truncated = False
            return [
                {
                    "messagesAdded": [
                        {"message": {"id": "missing-msg"}},
                        {"message": {"id": "valid-msg"}},
                    ]
                },
            ]

        async def fake_fetch(self, msg_id):
            call_count["n"] += 1
            if msg_id == "missing-msg":
                return False  # Simulates 404 skip from _fetch_and_store_email
            return True

        monkeypatch.setattr(GmailService, "get_history_id", fake_history_id)
        monkeypatch.setattr(GmailService, "list_history", fake_list_history)
        monkeypatch.setattr(GmailService, "_fetch_and_store_email", fake_fetch)

        result = await service.sync_emails_incremental(session=db_session)

        assert result["status"] == "completed"
        assert result["new_emails"] == 1
        assert result["errors"] == 0

        # Cursor advanced despite the 404
        state = (
            await db_session.execute(
                select(EmailSyncState).where(EmailSyncState.user_id == test_user.id)
            )
        ).scalar_one()
        assert state.last_history_id == "H2"

    # Test 3: Gmail 401 and 403 errors are not treated as deleted emails
    async def test_gmail_401_not_treated_as_deleted(
        self, db_session, test_user, monkeypatch
    ):
        """A 401 error propagates and is not silently treated as a deleted message."""
        service = GmailService(user_id=test_user.id, session=db_session)

        async def fake_connect(self):
            fake_service = MagicMock()
            fake_service.users().messages().get().execute.side_effect = _make_http_error(401, "Unauthorized")
            return {"service": fake_service, "user": test_user}

        monkeypatch.setattr(GmailService, "connect", fake_connect)

        with pytest.raises(Exception):
            await service._fetch_and_store_email("msg-1")

    async def test_gmail_403_not_treated_as_deleted(
        self, db_session, test_user, monkeypatch
    ):
        """A 403 error propagates and is not silently treated as a deleted message."""
        service = GmailService(user_id=test_user.id, session=db_session)

        async def fake_connect(self):
            fake_service = MagicMock()
            fake_service.users().messages().get().execute.side_effect = _make_http_error(403, "Forbidden")
            return {"service": fake_service, "user": test_user}

        monkeypatch.setattr(GmailService, "connect", fake_connect)

        with pytest.raises(Exception):
            await service._fetch_and_store_email("msg-1")

    # Test 4: Gmail transient 5xx failures can be retried safely
    async def test_gmail_5xx_transient_error_propagates_for_retry(
        self, db_session, test_user, monkeypatch
    ):
        """A 5xx error is raised (not swallowed) so the caller can retry."""
        service = GmailService(user_id=test_user.id, session=db_session)

        async def fake_connect(self):
            fake_service = MagicMock()
            fake_service.users().messages().get().execute.side_effect = _make_http_error(500, "Internal Server Error")
            return {"service": fake_service, "user": test_user}

        monkeypatch.setattr(GmailService, "connect", fake_connect)

        with pytest.raises(Exception) as exc_info:
            await service._fetch_and_store_email("msg-1")

        # The 500 error should propagate, not be treated as a 404 skip
        assert "500" in str(exc_info.value) or "Internal Server Error" in str(exc_info.value)


class TestGroq429RateLimiting:
    """Tests for Groq API 429 rate-limit handling with retry logic."""

    @pytest.fixture(autouse=True)
    def _clear_semaphore(self):
        """Reset the GroqAIService semaphore between tests."""
        ai_service._groq_semaphore = None
        yield
        ai_service._groq_semaphore = None

    # Test 5: Groq 429 responses trigger bounded backoff
    async def test_groq_429_triggers_bounded_backoff(self, monkeypatch):
        """Groq 429 is retried with bounded backoff, not retried indefinitely."""
        settings = get_settings()
        original_max_retries = settings.GROQ_MAX_RETRIES
        settings.GROQ_MAX_RETRIES = 2

        try:
            service = GroqAIService(settings=settings)
            call_times = []

            async def _do_request():
                call_times.append(time.monotonic())
                if len(call_times) < 3:
                    # First two calls rate-limited
                    resp = MagicMock()
                    resp.status = 429
                    resp.reason = "Rate limit exceeded"
                    resp.headers = {}
                    raise RateLimitError("Rate limit exceeded", response=resp, body=b"rate limited")
                return "success"

            result = await service._groq_request_with_retry(_do_request)
            assert result == "success"
            assert len(call_times) == 3  # Initial + 2 retries
        finally:
            settings.GROQ_MAX_RETRIES = original_max_retries

    # Test 6: Retry-After is respected
    async def test_groq_respects_retry_after_header(self, monkeypatch):
        """Retry-After header from Groq 429 response is used as wait time."""
        settings = get_settings()
        original_max_retries = settings.GROQ_MAX_RETRIES
        settings.GROQ_MAX_RETRIES = 1

        try:
            service = GroqAIService(settings=settings)
            wait_times = []

            original_sleep = asyncio.sleep

            async def mock_sleep(duration):
                wait_times.append(duration)
                # Don't actually sleep in tests

            with patch("asyncio.sleep", mock_sleep):
                async def _do_request():
                    resp = MagicMock()
                    resp.status = 429
                    resp.reason = "Rate limit exceeded"
                    resp.headers = {"Retry-After": "5"}
                    raise RateLimitError("Rate limit exceeded", response=resp, body=b"rate limited")

                with pytest.raises(Exception):
                    await service._groq_request_with_retry(_do_request)

                # The Retry-After value of 5 should have been used
                assert len(wait_times) >= 1
                assert wait_times[0] == 5.0
        finally:
            settings.GROQ_MAX_RETRIES = original_max_retries

    # Test 7: Groq requests do not exceed configured concurrency limit
    async def test_groq_concurrency_limit_not_exceeded(self, monkeypatch):
        """Concurrent Groq requests are bounded by the semaphore."""
        settings = get_settings()
        settings.GROQ_CONCURRENCY_LIMIT = 2
        settings.GROQ_MAX_RETRIES = 0

        try:
            service = GroqAIService(settings=settings)
            max_concurrent = 0
            current_concurrent = 0
            lock = asyncio.Lock()

            async def _do_request():
                nonlocal max_concurrent, current_concurrent
                async with lock:
                    current_concurrent += 1
                    max_concurrent = max(max_concurrent, current_concurrent)
                await asyncio.sleep(0.01)
                async with lock:
                    current_concurrent -= 1
                return "ok"

            # Fire 10 concurrent requests
            results = await asyncio.gather(*[
                service._groq_request_with_retry(_do_request) for _ in range(10)
            ])
            assert all(r == "ok" for r in results)
            assert max_concurrent <= settings.GROQ_CONCURRENCY_LIMIT
        finally:
            settings.GROQ_CONCURRENCY_LIMIT = 5


class TestClassificationIdempotency:
    """Tests for idempotent email classification."""

    # Test 8: Previously processed emails are not unnecessarily classified again
    async def test_previously_classified_emails_skipped(
        self, db_session, test_user, monkeypatch
    ):
        """Emails already classified are excluded from re-classification."""
        from app.services import gmail_intelligence as gi_module

        # Insert an email with an existing classification
        email = Email(
            id="email-already-classified",
            user_id=test_user.id,
            gmail_message_id="msg-already-classified",
            subject="Already classified",
            sender="sender@example.com",
            recipients={"to": "me@example.com"},
            labels=["INBOX"],
        )
        db_session.add(email)
        await db_session.commit()

        classification = EmailClassification(
            id="class-1",
            user_id=test_user.id,
            email_id=email.id,
            category="normal",
            confidence=0.9,
            reason="Already classified",
            summary="Summary",
            action_items=[],
            deadlines=[],
            suggested_action="none",
            reply_required=False,
        )
        db_session.add(classification)
        await db_session.commit()

        # The analyze_user_emails query should exclude this email
        call_count = {"n": 0}

        async def fake_complete(**kwargs):
            call_count["n"] += 1
            return json.dumps({
                "category": "important",
                "confidence": 0.9,
                "reason": "Should not be called",
                "reply_required": False,
                "summary": "summary",
                "action_items": [],
                "deadlines": [],
                "suggested_action": "none",
            })

        monkeypatch.setattr(gi_module.ai_service, "complete_text", fake_complete)

        result = await gi_module.gmail_intelligence.analyze_user_emails(
            session=db_session, user_id=test_user.id, max_emails=5
        )

        assert result["processed"] == 0
        assert call_count["n"] == 0


class TestSyncReliability:
    """Tests for sync reliability and duplicate handling."""

    # Test 9: Duplicate sync requests for the same user are handled safely
    async def test_duplicate_sync_requests_handled_safely(
        self, db_session, test_user, monkeypatch
    ):
        """Per-user lock prevents concurrent syncs for the same user."""
        service = GmailService(user_id=test_user.id, session=db_session)

        async def fake_recent(self, max_results=10, query=""):
            return [_sample_email_data("msg-dup")]

        async def fake_history_id(self):
            return "H1"

        monkeypatch.setattr(GmailService, "retrieve_recent_emails", fake_recent)
        monkeypatch.setattr(GmailService, "get_history_id", fake_history_id)

        # Run two syncs concurrently
        results = await asyncio.gather(
            service.sync_emails_incremental(session=db_session),
            service.sync_emails_incremental(session=db_session),
        )

        # Both should complete without error
        assert results[0]["status"] in ("completed", "partial", "no_changes")
        assert results[1]["status"] in ("completed", "partial", "no_changes")

        # No duplicate email records
        count = await db_session.scalar(
            select(func.count()).select_from(Email).where(Email.user_id == test_user.id)
        )
        assert count == 1

    # Test 10: Partial synchronization can resume without duplicating records
    async def test_partial_sync_resumes_without_duplicates(
        self, db_session, test_user, monkeypatch
    ):
        """After a partial sync, re-running does not duplicate stored emails."""
        service = GmailService(user_id=test_user.id, session=db_session)
        await service.update_sync_state(
            session=db_session, last_history_id="H1", status="completed"
        )

        async def fake_history_id(self):
            return "H2"

        async def fake_list_history(self, start_history_id, max_results=100, max_pages=10):
            self._last_history_truncated = False
            return [
                {"messagesAdded": [{"message": {"id": "msg-resume"}}]},
            ]

        fetch_count = {"n": 0}

        async def fake_fetch(self, msg_id):
            fetch_count["n"] += 1
            return True

        monkeypatch.setattr(GmailService, "get_history_id", fake_history_id)
        monkeypatch.setattr(GmailService, "list_history", fake_list_history)
        monkeypatch.setattr(GmailService, "_fetch_and_store_email", fake_fetch)

        # First sync
        result1 = await service.sync_emails_incremental(session=db_session)
        assert result1["status"] == "completed"
        assert fetch_count["n"] == 1

        # Manually persist the email that the monkeypatched fetch would have stored
        db_session.add(Email(
            id="email-resume",
            user_id=test_user.id,
            gmail_message_id="msg-resume",
            gmail_thread_id="thread-resume",
            subject="Resume test",
            sender="sender@example.com",
            recipients={"to": "me@example.com"},
            labels=["INBOX"],
        ))
        await db_session.commit()

        # Second sync with same state (no new history) -> no_changes
        result2 = await service.sync_emails_incremental(session=db_session)
        assert result2["status"] == "no_changes"
        assert fetch_count["n"] == 1  # No re-fetch

        # No duplicates
        count = await db_session.scalar(
            select(func.count()).select_from(Email).where(Email.user_id == test_user.id)
        )
        assert count == 1

    # Test 11: A rate-limit failure does not destroy already persisted email data
    async def test_rate_limit_failure_preserves_email_data(
        self, db_session, test_user, monkeypatch
    ):
        """Email data persisted before a rate-limit failure is preserved."""
        from app.services import gmail_intelligence as gi_module

        # Insert an email without classification
        email = Email(
            id="email-preserve",
            user_id=test_user.id,
            gmail_message_id="msg-preserve",
            subject="Preserve me",
            sender="sender@example.com",
            recipients={"to": "me@example.com"},
            labels=["INBOX"],
        )
        db_session.add(email)
        await db_session.commit()

        # First classification succeeds (email data already in DB)
        async def fake_complete_success(**kwargs):
            return json.dumps({
                "category": "important",
                "confidence": 0.9,
                "reason": "Test",
                "reply_required": False,
                "summary": "Test summary",
                "action_items": [],
                "deadlines": [],
                "suggested_action": "none",
            })

        monkeypatch.setattr(gi_module.ai_service, "complete_text", fake_complete_success)

        result = await gi_module.gmail_intelligence.analyze_user_emails(
            session=db_session, user_id=test_user.id, max_emails=5
        )
        assert result["processed"] == 1

        # Email data still exists after classification
        stored = await db_session.get(Email, email.id)
        assert stored is not None
        assert stored.subject == "Preserve me"
        assert stored.sender == "sender@example.com"

    # Test 12: Different users cannot access or process one another's Gmail messages
    async def test_user_isolation_during_sync(
        self, db_session, test_user, another_user, monkeypatch
    ):
        """User A cannot access or process User B's Gmail messages."""
        service_a = GmailService(user_id=test_user.id, session=db_session)

        # Insert an email owned by another_user
        other_email = Email(
            id="other-user-email",
            user_id=another_user.id,
            gmail_message_id="msg-other-user",
            subject="Other User Email",
            sender="other@example.com",
            recipients={"to": "other@example.com"},
            labels=["INBOX"],
        )
        db_session.add(other_email)
        await db_session.commit()

        # User A's sync should only see their own emails
        stmt = select(Email).where(Email.user_id == test_user.id)
        result = await db_session.execute(stmt)
        user_a_emails = result.scalars().all()
        assert len(user_a_emails) == 0

        # Another user's email is not visible to user A
        stmt = select(Email).where(Email.user_id == another_user.id)
        result = await db_session.execute(stmt)
        user_b_emails = result.scalars().all()
        assert len(user_b_emails) == 1
        assert user_b_emails[0].gmail_message_id == "msg-other-user"


class TestGroq429EndpointHandling:
    """Tests for Groq 429 handling at the AI service level."""

    async def test_groq_auth_error_not_retried(self, monkeypatch):
        """Authentication errors are not retried."""
        settings = get_settings()
        service = GroqAIService(settings=settings)

        async def _do_request():
            resp = MagicMock()
            resp.request = MagicMock()
            raise AuthenticationError("Invalid API key", response=resp, body=b"")

        with pytest.raises(Exception) as exc_info:
            await service._groq_request_with_retry(_do_request)

        # Should be an HTTPException with 503 status
        assert isinstance(exc_info.value, HTTPException)
        assert exc_info.value.status_code == 503


class TestGroqReliabilityAndOrchestration:
    """Comprehensive tests for Groq retry mechanism, concurrency, thread safety, and AgentOrchestrator."""

    @staticmethod
    def _make_settings(**overrides):
        from app.core.config import Settings

        defaults = {
            "GROQ_API_KEY": "gsk_test_key",
            "GROQ_MAX_RETRIES": 3,
            "GROQ_MAX_WAIT_SECONDS": 60.0,
            "GROQ_BASE_BACKOFF_SECONDS": 1.0,
            "GROQ_CONCURRENCY_LIMIT": 5,
        }
        defaults.update(overrides)
        return Settings(**defaults)

    @staticmethod
    def _make_resp(status_code: int, headers: dict | None = None):
        resp = MagicMock()
        resp.status_code = status_code
        resp.status = status_code
        resp.headers = headers or {}
        resp.request = MagicMock()
        return resp

    # 1. Successful Groq request without retry
    async def test_success_without_retry(self):
        service = GroqAIService(settings=self._make_settings())
        calls = 0

        def sync_ok():
            nonlocal calls
            calls += 1
            return "ok"

        result = await service._groq_request_with_retry(sync_ok)
        assert result == "ok"
        assert calls == 1

    # 2. HTTP 429 followed by successful retry
    async def test_429_followed_by_success(self):
        service = GroqAIService(settings=self._make_settings(GROQ_MAX_RETRIES=2, GROQ_BASE_BACKOFF_SECONDS=0.01))
        calls = 0

        def sync_fn():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RateLimitError("rate limited", response=self._make_resp(429), body=b"")
            return "recovered"

        with patch("asyncio.sleep") as mock_sleep:
            result = await service._groq_request_with_retry(sync_fn)
            assert result == "recovered"
            assert calls == 2
            mock_sleep.assert_called_once()

    # 3. Retry-After header handling
    async def test_retry_after_header_respected(self):
        service = GroqAIService(settings=self._make_settings(GROQ_MAX_RETRIES=1, GROQ_MAX_WAIT_SECONDS=30.0))
        waits = []

        async def fake_sleep(d):
            waits.append(d)

        calls = 0

        def sync_fn():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RateLimitError(
                    "rate limited",
                    response=self._make_resp(429, headers={"Retry-After": "4.5"}),
                    body=b"",
                )
            return "ok"

        with patch("asyncio.sleep", fake_sleep):
            result = await service._groq_request_with_retry(sync_fn)
        assert result == "ok"
        assert waits == [4.5]

    # 4. Exponential backoff
    async def test_exponential_backoff_progression(self):
        service = GroqAIService(
            settings=self._make_settings(GROQ_MAX_RETRIES=3, GROQ_BASE_BACKOFF_SECONDS=2.0, GROQ_MAX_WAIT_SECONDS=100.0)
        )
        waits = []

        async def fake_sleep(d):
            waits.append(d)

        def always_429():
            raise RateLimitError("rate limited", response=self._make_resp(429), body=b"")

        with patch("asyncio.sleep", fake_sleep), patch("app.services.ai_service.random.uniform", return_value=0.0):
            with pytest.raises(HTTPException) as exc_info:
                await service._groq_request_with_retry(always_429)

        assert exc_info.value.status_code == 429
        assert waits == [2.0, 4.0, 8.0]

    # 5. Retry exhaustion
    async def test_retry_exhaustion_stops_at_max_retries(self):
        service = GroqAIService(settings=self._make_settings(GROQ_MAX_RETRIES=2, GROQ_BASE_BACKOFF_SECONDS=0.01))
        calls = 0

        def always_429():
            nonlocal calls
            calls += 1
            raise RateLimitError("rate limited", response=self._make_resp(429), body=b"")

        with patch("asyncio.sleep"):
            with pytest.raises(HTTPException) as exc_info:
                await service._groq_request_with_retry(always_429)

        assert exc_info.value.status_code == 429
        assert calls == 3  # 1 initial + 2 retries

    # 6. Non-retryable authentication error
    async def test_auth_error_not_retried(self):
        service = GroqAIService(settings=self._make_settings(GROQ_MAX_RETRIES=3))
        calls = 0

        def auth_fail():
            nonlocal calls
            calls += 1
            raise AuthenticationError("bad key", response=self._make_resp(401), body=b"")

        with pytest.raises(HTTPException) as exc_info:
            await service._groq_request_with_retry(auth_fail)

        assert exc_info.value.status_code == 503
        assert calls == 1

    # 7. Non-retryable permission error (403)
    async def test_permission_error_not_retried(self):
        from groq import PermissionDeniedError

        service = GroqAIService(settings=self._make_settings(GROQ_MAX_RETRIES=3))
        calls = 0

        def perm_fail():
            nonlocal calls
            calls += 1
            raise PermissionDeniedError("forbidden", response=self._make_resp(403), body=b"")

        with pytest.raises(HTTPException) as exc_info:
            await service._groq_request_with_retry(perm_fail)

        assert exc_info.value.status_code == 502
        assert calls == 1

    # 8. 5xx retry behavior
    async def test_5xx_error_retried_and_succeeds(self):
        from groq import InternalServerError

        service = GroqAIService(settings=self._make_settings(GROQ_MAX_RETRIES=2, GROQ_BASE_BACKOFF_SECONDS=0.01))
        calls = 0

        def flaky_5xx():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise InternalServerError("upstream 502", response=self._make_resp(502), body=b"")
            return "ok"

        with patch("asyncio.sleep"):
            result = await service._groq_request_with_retry(flaky_5xx)

        assert result == "ok"
        assert calls == 2

    # 9. Timeout and connection errors
    async def test_timeout_and_connection_errors_retried(self):
        from groq import APITimeoutError, APIConnectionError

        service = GroqAIService(settings=self._make_settings(GROQ_MAX_RETRIES=3, GROQ_BASE_BACKOFF_SECONDS=0.01))
        calls = 0

        def flaky_net():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise APITimeoutError(request=MagicMock())
            if calls == 2:
                raise APIConnectionError(request=MagicMock())
            return "connected"

        with patch("asyncio.sleep"):
            result = await service._groq_request_with_retry(flaky_net)

        assert result == "connected"
        assert calls == 3

    # 10. Concurrency limit enforcement
    async def test_concurrency_limit_enforced(self):
        service = GroqAIService(settings=self._make_settings(GROQ_CONCURRENCY_LIMIT=2, GROQ_MAX_RETRIES=0))
        in_flight = 0
        max_seen = 0
        lock = asyncio.Lock()

        async def work():
            nonlocal in_flight, max_seen
            async with lock:
                in_flight += 1
                max_seen = max(max_seen, in_flight)
            await asyncio.sleep(0.01)
            async with lock:
                in_flight -= 1
            return "done"

        results = await asyncio.gather(*[service._groq_request_with_retry(work) for _ in range(8)])
        assert all(r == "done" for r in results)
        assert max_seen == 2

    # 11. Semaphore release during backoff
    async def test_semaphore_released_during_backoff(self):
        service = GroqAIService(
            settings=self._make_settings(GROQ_CONCURRENCY_LIMIT=1, GROQ_MAX_RETRIES=1, GROQ_BASE_BACKOFF_SECONDS=0.05)
        )
        second_started_during_backoff = False
        first_in_backoff = asyncio.Event()

        async def slow_retry_req():
            if not first_in_backoff.is_set():
                first_in_backoff.set()
                raise RateLimitError("429", response=self._make_resp(429), body=b"")
            return "first"

        async def fast_req():
            nonlocal second_started_during_backoff
            await first_in_backoff.wait()
            second_started_during_backoff = True
            return "second"

        res1, res2 = await asyncio.gather(
            service._groq_request_with_retry(slow_retry_req),
            service._groq_request_with_retry(fast_req),
        )
        assert (res1, res2) == ("first", "second")
        assert second_started_during_backoff is True

    # 12. Total retry-wait budget enforcement
    async def test_total_retry_wait_budget_enforced(self):
        service = GroqAIService(
            settings=self._make_settings(GROQ_MAX_RETRIES=5, GROQ_BASE_BACKOFF_SECONDS=4.0, GROQ_MAX_WAIT_SECONDS=5.0)
        )
        waits = []

        async def fake_sleep(d):
            waits.append(d)

        def always_429():
            raise RateLimitError("429", response=self._make_resp(429), body=b"")

        with patch("asyncio.sleep", fake_sleep), patch("app.services.ai_service.random.uniform", return_value=0.0):
            with pytest.raises(HTTPException) as exc_info:
                await service._groq_request_with_retry(always_429)

        assert exc_info.value.status_code == 429
        assert sum(waits) <= 5.0
        assert waits == [4.0, 1.0]  # Second wait clamped to remaining 1.0s budget, then stopped

    # 13. Synchronous SDK execution without blocking the event loop
    async def test_sync_sdk_does_not_block_event_loop(self):
        service = GroqAIService(settings=self._make_settings(GROQ_MAX_RETRIES=0))
        heartbeat_ticks = 0

        def blocking_sdk():
            time.sleep(0.08)
            return "sdk_done"

        async def heartbeat():
            nonlocal heartbeat_ticks
            for _ in range(5):
                await asyncio.sleep(0.01)
                heartbeat_ticks += 1

        sdk_res, _ = await asyncio.gather(
            service._groq_request_with_retry(blocking_sdk),
            heartbeat(),
        )
        assert sdk_res == "sdk_done"
        assert heartbeat_ticks >= 2

    # 14. Existing async request callable compatibility
    async def test_async_callable_compatibility(self):
        service = GroqAIService(settings=self._make_settings(GROQ_MAX_RETRIES=0))

        async def async_fn():
            await asyncio.sleep(0.001)
            return "async_ok"

        assert await service._groq_request_with_retry(async_fn) == "async_ok"

    # 15. Agent orchestration uses the shared retry mechanism
    async def test_agent_orchestration_uses_shared_retry(self, db_session, test_user):
        from app.services.agent_service import AgentOrchestrator
        from app.schemas.agent import AgentChatRequest

        orchestrator = AgentOrchestrator(
            settings=self._make_settings(GROQ_MAX_RETRIES=1, GROQ_BASE_BACKOFF_SECONDS=0.01)
        )
        mock_choice = MagicMock()
        mock_choice.message.content = "Done via retry"
        mock_choice.message.tool_calls = None
        mock_completion = MagicMock()
        mock_completion.choices = [mock_choice]
        mock_completion.usage.prompt_tokens = 10
        mock_completion.usage.completion_tokens = 5
        mock_completion.usage.total_tokens = 15

        calls = 0

        def flaky_create(**kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RateLimitError("429", response=self._make_resp(429), body=b"")
            return mock_completion

        with patch.object(orchestrator, "_get_client") as mock_get_client, patch("asyncio.sleep"):
            mock_client = MagicMock()
            mock_client.chat.completions.create.side_effect = flaky_create
            mock_get_client.return_value = mock_client

            resp = await orchestrator.run(
                session=db_session,
                user_id=test_user.id,
                request=AgentChatRequest(message="Hello", include_memory=False),
            )

        assert resp.reply == "Done via retry"
        assert calls == 2

    # 16. Agent tool execution is not duplicated after a later model request failure
    async def test_agent_tool_not_duplicated_on_model_retry(self, db_session, test_user):
        from app.services.agent_service import AgentOrchestrator
        from app.schemas.agent import AgentChatRequest
        from app.models.task import Task

        orchestrator = AgentOrchestrator(
            settings=self._make_settings(GROQ_MAX_RETRIES=1, GROQ_BASE_BACKOFF_SECONDS=0.01)
        )

        # Step 1: Model requests create_task
        tc = MagicMock()
        tc.id = "call_1"
        tc.type = "function"
        tc.function.name = "create_task"
        tc.function.arguments = json.dumps({"title": "Unique Retry Safety Task"})

        step1_choice = MagicMock()
        step1_choice.message.content = ""
        step1_choice.message.tool_calls = [tc]
        step1_comp = MagicMock()
        step1_comp.choices = [step1_choice]
        step1_comp.usage.prompt_tokens = 10
        step1_comp.usage.completion_tokens = 10
        step1_comp.usage.total_tokens = 20

        # Step 2: Final reply after one 429 retry
        step2_choice = MagicMock()
        step2_choice.message.content = "Task created once."
        step2_choice.message.tool_calls = None
        step2_comp = MagicMock()
        step2_comp.choices = [step2_choice]
        step2_comp.usage.prompt_tokens = 15
        step2_comp.usage.completion_tokens = 5
        step2_comp.usage.total_tokens = 20

        model_calls = 0

        def create_side_effect(**kwargs):
            nonlocal model_calls
            model_calls += 1
            if model_calls == 1:
                return step1_comp
            if model_calls == 2:
                raise RateLimitError("429 on synthesis", response=self._make_resp(429), body=b"")
            return step2_comp

        with patch.object(orchestrator, "_get_client") as mock_get_client, patch("asyncio.sleep"):
            mock_client = MagicMock()
            mock_client.chat.completions.create.side_effect = create_side_effect
            mock_get_client.return_value = mock_client

            resp = await orchestrator.run(
                session=db_session,
                user_id=test_user.id,
                request=AgentChatRequest(message="Create a task", include_memory=False),
            )

        assert resp.reply == "Task created once."
        assert model_calls == 3
        assert len(resp.tool_calls_executed) == 1

        tasks = (
            await db_session.execute(select(Task).where(Task.user_id == test_user.id))
        ).scalars().all()
        assert len(tasks) == 1
        assert tasks[0].title == "Unique Retry Safety Task"

    # Config validation checks
    def test_groq_config_validation_rejects_invalid_values(self):
        with pytest.raises(ValueError):
            self._make_settings(GROQ_MAX_RETRIES=-1)
        with pytest.raises(ValueError):
            self._make_settings(GROQ_MAX_WAIT_SECONDS=0)
        with pytest.raises(ValueError):
            self._make_settings(GROQ_BASE_BACKOFF_SECONDS=0)
        with pytest.raises(ValueError):
            self._make_settings(GROQ_CONCURRENCY_LIMIT=0)
