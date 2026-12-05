"""Comprehensive rate-limiting tests for the AI Chief of Staff backend.

Covers:
- Requests below the limit succeed
- Requests exceeding the limit return HTTP 429 with Retry-After
- Different endpoints have independent rate-limit buckets
- Testing configuration is permissive; production configuration is restrictive
- Rate limiting is never globally disabled
- Authentication and authorization are not bypassed
"""

import os
import re

import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from app.core.limiter import limiter


def _parse_limit(limit_str: str) -> int:
    """Extract the request count from a SlowAPI limit string (e.g. '60/minute' → 60)."""
    return int(limit_str.split("/")[0])


@pytest.mark.asyncio
async def test_rate_limiting_is_never_globally_disabled(client: AsyncClient):
    """Rate limiting remains enabled (not bypassed) during normal test operation."""
    # The conftest fixture enables the limiter for every test.
    assert limiter.enabled is True


@pytest.mark.asyncio
async def test_requests_below_limit_succeed(client: AsyncClient, test_user):
    """Requests below the configured limit succeed (no 429)."""
    from app.core.config import get_settings

    settings = get_settings()
    login_limit = _parse_limit(settings.RATELIMIT_LOGIN)

    limiter.enabled = True
    try:
        # Make a small number of requests well below the limit
        for _ in range(min(3, login_limit)):
            res = await client.post(
                "/api/v1/auth/login",
                json={"email": test_user.email, "password": "wrongpassword123"},
            )
            # Below the limit: should be 401 (invalid credentials), never 429
            assert res.status_code == 401
    finally:
        limiter.enabled = False


@pytest.mark.asyncio
async def test_requests_exceeding_limit_return_429(client: AsyncClient, test_user):
    """Requests exceeding the configured limit return HTTP 429 with Retry-After."""
    from app.core.config import get_settings

    settings = get_settings()
    register_limit = _parse_limit(settings.RATELIMIT_REGISTER)

    limiter.enabled = True
    try:
        # Consume the full register limit
        for i in range(register_limit):
            res = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"below_limit_{i}_{i}@homingo.ai",
                    "password": "ValidPassword123!",
                    "full_name": f"Below Limit {i}",
                },
            )
            assert res.status_code == 201, (
                f"Registration {i + 1} expected 201 but got {res.status_code}"
            )

        # The next request must be rate-limited
        res = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "at_limit@homingo.ai",
                "password": "ValidPassword123!",
                "full_name": "At Limit",
            },
        )
        assert res.status_code == 429
        data = res.json()
        assert "Rate limit exceeded" in data["detail"]
        assert "Retry-After" in res.headers
        assert int(res.headers["Retry-After"]) > 0
    finally:
        limiter.enabled = False


@pytest.mark.asyncio
async def test_endpoints_have_independent_limits(client: AsyncClient, test_user):
    """Register and login endpoints have independent rate-limit buckets.

    Exhausting the register limit must not affect the login limit, and vice versa.
    """
    from app.core.config import get_settings

    settings = get_settings()
    register_limit = _parse_limit(settings.RATELIMIT_REGISTER)
    login_limit = _parse_limit(settings.RATELIMIT_LOGIN)

    limiter.enabled = True
    try:
        # Exhaust the register limit
        for i in range(register_limit):
            res = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"independent_{i}_{i}@homingo.ai",
                    "password": "ValidPassword123!",
                    "full_name": f"Independent {i}",
                },
            )
            assert res.status_code == 201

        # Register is now rate-limited
        res = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "independent_blocked@homingo.ai",
                "password": "ValidPassword123!",
                "full_name": "Blocked",
            },
        )
        assert res.status_code == 429

        # Login must still work (independent bucket) - within remaining limit
        for _ in range(min(3, login_limit)):
            res = await client.post(
                "/api/v1/auth/login",
                json={"email": test_user.email, "password": "wrongpassword123"},
            )
            assert res.status_code == 401, (
                f"Login expected 401 (independent bucket) but got {res.status_code}"
            )
    finally:
        limiter.enabled = False


@pytest.mark.asyncio
async def test_testing_defaults_are_permissive():
    """Testing configuration uses permissive limits suitable for integration tests."""
    from app.core.config import get_settings

    settings = get_settings()
    assert os.environ.get("TESTING", "0") == "1", (
        "TESTING must be set for this test (loaded by conftest)"
    )

    # Testing defaults must be higher than production defaults
    assert _parse_limit(settings.RATELIMIT_REGISTER) >= 60
    assert _parse_limit(settings.RATELIMIT_LOGIN) >= 120
    assert _parse_limit(settings.RATELIMIT_AI_CHAT) >= 60
    assert _parse_limit(settings.RATELIMIT_AGENT_CHAT) >= 30
    assert _parse_limit(settings.RATELIMIT_GMAIL) >= 30


@pytest.mark.asyncio
async def test_production_defaults_are_restrictive(monkeypatch):
    """Production configuration uses restrictive limits (security retained)."""
    from app.core.config import Settings

    # Simulate production environment
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.setenv("SECRET_KEY", "production-secret-key-at-least-32-chars-long!!")

    # Force re-creation of settings (bypass lru_cache)
    get_settings.cache_clear()
    settings = Settings()

    assert settings.is_production
    # Production limits must be restrictive
    assert _parse_limit(settings.RATELIMIT_REGISTER) == 3
    assert _parse_limit(settings.RATELIMIT_LOGIN) == 5
    assert _parse_limit(settings.RATELIMIT_AI_CHAT) == 10
    assert _parse_limit(settings.RATELIMIT_AGENT_CHAT) == 5
    assert _parse_limit(settings.RATELIMIT_GMAIL) == 10

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_development_defaults_are_moderate(monkeypatch):
    """Development configuration uses moderate, configurable limits."""
    from app.core.config import Settings

    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("TESTING", raising=False)

    get_settings.cache_clear()
    settings = Settings()

    assert not settings.is_production
    assert os.environ.get("TESTING", "0") != "1"

    # Development defaults (field-level, not overridden by validator)
    assert _parse_limit(settings.RATELIMIT_REGISTER) == 10
    assert _parse_limit(settings.RATELIMIT_LOGIN) == 20
    assert _parse_limit(settings.RATELIMIT_AI_CHAT) == 30
    assert _parse_limit(settings.RATELIMIT_AGENT_CHAT) == 15
    assert _parse_limit(settings.RATELIMIT_GMAIL) == 20

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_429_preserves_response_format(client: AsyncClient, test_user):
    """HTTP 429 responses preserve the standard JSON detail format."""
    from app.core.config import get_settings

    settings = get_settings()
    register_limit = _parse_limit(settings.RATELIMIT_REGISTER)

    limiter.enabled = True
    try:
        for i in range(register_limit):
            await client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"format_{i}_{i}@homingo.ai",
                    "password": "ValidPassword123!",
                    "full_name": f"Format {i}",
                },
            )

        res = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "format_blocked@homingo.ai",
                "password": "ValidPassword123!",
                "full_name": "Blocked",
            },
        )
        assert res.status_code == 429
        data = res.json()
        assert "detail" in data
        assert isinstance(data["detail"], str)
        assert "Rate limit exceeded" in data["detail"]
    finally:
        limiter.enabled = False


@pytest.mark.asyncio
async def test_auth_not_bypassed_by_rate_limit(client: AsyncClient, test_user):
    """Rate limiting does not bypass authentication - invalid creds still return 401."""
    from app.core.config import get_settings

    settings = get_settings()
    login_limit = _parse_limit(settings.RATELIMIT_LOGIN)

    limiter.enabled = True
    try:
        # Even well below the limit, invalid credentials return 401 (not 200)
        for _ in range(min(5, login_limit)):
            res = await client.post(
                "/api/v1/auth/login",
                json={"email": "nonexistent@homingo.ai", "password": "wrongpassword"},
            )
            assert res.status_code == 401
    finally:
        limiter.enabled = False


@pytest.mark.asyncio
async def test_rate_limit_settings_are_configurable(monkeypatch):
    """Rate limits can be overridden via environment variables."""
    from app.core.config import Settings

    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.setenv("RATELIMIT_REGISTER", "7/minute")
    monkeypatch.setenv("RATELIMIT_LOGIN", "13/minute")

    get_settings.cache_clear()
    settings = Settings()

    assert _parse_limit(settings.RATELIMIT_REGISTER) == 7
    assert _parse_limit(settings.RATELIMIT_LOGIN) == 13

    get_settings.cache_clear()


# ============================================================================
# Gmail detail endpoint rate limiting regression tests
# ============================================================================

@pytest.mark.asyncio
async def test_gmail_detail_no_429_when_rate_limiting_disabled(
    client: AsyncClient, test_user, db_session
):
    """With rate limiting disabled, repeated Gmail detail requests must not return 429.

    Regression test for the dual-limiter bug where Gmail routes used a separate
    conditional_limiter that could remain enabled even when RATELIMIT_ENABLED=false.
    """
    from app.models.email import Email
    from datetime import datetime, timezone

    # Create a stored email so the detail endpoint returns 200 (not 403/404)
    email = Email(
        id="rate-limit-test-email",
        user_id=test_user.id,
        gmail_message_id="rate-limit-test-email",
        gmail_thread_id="thread-1",
        subject="Rate Limit Test",
        sender="sender@example.com",
        recipients={"to": "me@example.com"},
        received_at=datetime.now(timezone.utc),
        snippet="Test snippet",
        body="Test body",
        labels=["INBOX"],
    )
    db_session.add(email)
    await db_session.commit()

    # Disable rate limiting
    limiter.enabled = False
    try:
        # Make multiple rapid requests - none should be 429
        for i in range(5):
            res = await client.get(f"/api/v1/gmail/emails/{email.id}")
            assert res.status_code == 200, (
                f"Request {i + 1} expected 200 but got {res.status_code}"
            )
    finally:
        limiter.enabled = True


@pytest.mark.asyncio
async def test_gmail_detail_429_when_rate_limiting_enabled(
    client: AsyncClient, test_user, db_session
):
    """With rate limiting enabled, Gmail detail endpoint enforces the configured limit."""
    from app.models.email import Email
    from datetime import datetime, timezone

    email = Email(
        id="rate-limit-test-email-2",
        user_id=test_user.id,
        gmail_message_id="rate-limit-test-email-2",
        gmail_thread_id="thread-1",
        subject="Rate Limit Test 2",
        sender="sender@example.com",
        recipients={"to": "me@example.com"},
        received_at=datetime.now(timezone.utc),
        snippet="Test snippet",
        body="Test body",
        labels=["INBOX"],
    )
    db_session.add(email)
    await db_session.commit()

    settings = get_settings()
    gmail_limit = _parse_limit(settings.RATELIMIT_GMAIL)

    limiter.enabled = True
    try:
        # Consume the full Gmail limit
        for i in range(gmail_limit):
            res = await client.get(f"/api/v1/gmail/emails/{email.id}")
            assert res.status_code == 200, (
                f"Request {i + 1} expected 200 but got {res.status_code}"
            )

        # The next request must be rate-limited
        res = await client.get(f"/api/v1/gmail/emails/{email.id}")
        assert res.status_code == 429, (
            f"Expected 429 after {gmail_limit} requests but got {res.status_code}"
        )
        data = res.json()
        assert "Rate limit exceeded" in data["detail"]
        assert "Retry-After" in res.headers
        assert int(res.headers["Retry-After"]) > 0
    finally:
        limiter.enabled = False


@pytest.mark.asyncio
async def test_429_exception_handler_format(client: AsyncClient, test_user, db_session):
    """Custom 429 exception handler returns structured JSON with Retry-After header."""
    from app.models.email import Email
    from datetime import datetime, timezone

    email = Email(
        id="rate-limit-test-email-3",
        user_id=test_user.id,
        gmail_message_id="rate-limit-test-email-3",
        gmail_thread_id="thread-1",
        subject="Rate Limit Test 3",
        sender="sender@example.com",
        recipients={"to": "me@example.com"},
        received_at=datetime.now(timezone.utc),
        snippet="Test snippet",
        body="Test body",
        labels=["INBOX"],
    )
    db_session.add(email)
    await db_session.commit()

    settings = get_settings()
    gmail_limit = _parse_limit(settings.RATELIMIT_GMAIL)

    limiter.enabled = True
    try:
        for i in range(gmail_limit):
            await client.get(f"/api/v1/gmail/emails/{email.id}")

        res = await client.get(f"/api/v1/gmail/emails/{email.id}")
        assert res.status_code == 429
        data = res.json()
        assert "detail" in data
        assert isinstance(data["detail"], str)
        assert "Rate limit exceeded" in data["detail"]
        assert "Retry-After" in res.headers
        assert int(res.headers["Retry-After"]) > 0
    finally:
        limiter.enabled = False
