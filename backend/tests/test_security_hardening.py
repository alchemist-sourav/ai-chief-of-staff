import hashlib
import pytest
from unittest.mock import MagicMock, patch
from fastapi import HTTPException
from httpx import AsyncClient, ASGITransport
from passlib.hash import bcrypt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, DEFAULT_DEV_SECRET
from app.core.limiter import limiter, conditional_limiter, sync_limiter_state, get_client_ip
from app.core.security import (
    hash_password,
    verify_password,
    verify_and_check_rehash,
    _prehash_password,
)
from app.models.user import User
from app.main import app
from app.schemas.ai import AIChatRequest
from app.schemas.agent import AgentChatRequest


# ============================================================================
# 1. SECRET_KEY & CORS Configuration Tests
# ============================================================================

def test_secret_key_production_rejection_of_default():
    """Reject default development secret in production."""
    with pytest.raises(ValueError, match="Default, missing, or well-known development SECRET_KEY"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY=DEFAULT_DEV_SECRET,
            FRONTEND_URL="https://app.homingo.ai",
        )


def test_secret_key_production_rejection_of_weak():
    """Reject weak secret (<32 chars) in production."""
    with pytest.raises(ValueError, match="SECRET_KEY must be at least 32 characters in production"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="short-secret-only-24-chars",
            FRONTEND_URL="https://app.homingo.ai",
        )


def test_secret_key_production_rejection_of_disallowed():
    """Reject common disallowed secrets in production."""
    with pytest.raises(ValueError, match="Default, missing, or well-known development SECRET_KEY"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="password",
            FRONTEND_URL="https://app.homingo.ai",
        )


def test_secret_key_production_valid():
    """Valid high-entropy 32+ char secret is accepted in production."""
    valid_key = "0123456789abcdef0123456789abcdef0123456789abcdef"
    s = Settings(
        ENVIRONMENT="production",
        SECRET_KEY=valid_key,
        FRONTEND_URL="https://app.homingo.ai",
    )
    assert s.SECRET_KEY == valid_key
    assert s.is_production is True


def test_secret_key_development_allows_default():
    """Development environment permits the default key for developer convenience."""
    s = Settings(
        ENVIRONMENT="development",
        SECRET_KEY=DEFAULT_DEV_SECRET,
    )
    assert s.SECRET_KEY == DEFAULT_DEV_SECRET
    assert s.is_production is False


def test_cors_production_rejection_of_wildcard():
    """Wildcard CORS origin is forbidden in production with credentials."""
    valid_key = "0123456789abcdef0123456789abcdef0123456789abcdef"
    with pytest.raises(ValueError, match="Wildcard '\\*' CORS origin is strictly forbidden in production"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY=valid_key,
            FRONTEND_URL="*",
        )


def test_cors_production_rejection_of_trailing_slash():
    """CORS origins in production must not contain trailing slash."""
    valid_key = "0123456789abcdef0123456789abcdef0123456789abcdef"
    with pytest.raises(ValueError, match="must not have a trailing slash"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY=valid_key,
            FRONTEND_URL="https://app.homingo.ai/",
        )


def test_cors_production_rejection_of_invalid_scheme():
    """CORS origins in production must start with http:// or https://."""
    valid_key = "0123456789abcdef0123456789abcdef0123456789abcdef"
    with pytest.raises(ValueError, match="must start with http:// or https://"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY=valid_key,
            FRONTEND_URL="app.homingo.ai",
        )


def test_cors_production_valid_multiple_origins():
    """Production accepts multiple valid comma-separated origins."""
    valid_key = "0123456789abcdef0123456789abcdef0123456789abcdef"
    s = Settings(
        ENVIRONMENT="production",
        SECRET_KEY=valid_key,
        FRONTEND_URL="https://app.homingo.ai, https://admin.homingo.ai",
    )
    assert s.cors_origins == ["https://app.homingo.ai", "https://admin.homingo.ai"]


def test_cors_development_defaults_to_localhost():
    """In development, empty FRONTEND_URL safely defaults to localhost."""
    s = Settings(
        ENVIRONMENT="development",
        FRONTEND_URL="",
    )
    assert "http://localhost:3000" in s.cors_origins
    assert "http://127.0.0.1:3000" in s.cors_origins
    assert "*" not in s.cors_origins


# ============================================================================
# 2. Password Hashing & Bcrypt 72-Byte Safety Tests
# ============================================================================

def test_password_72_bytes_handling():
    """72-byte password hashes and verifies correctly."""
    pw = "A" * 72
    h = hash_password(pw)
    assert verify_password(pw, h) is True
    assert verify_password(pw + "B", h) is False


def test_password_over_72_bytes_handling():
    """Passwords exceeding 72 bytes (e.g. 100 bytes) hash and verify correctly."""
    pw = "SuperSecretLongPassphraseWithPlentyOfCharacters_" * 3  # 144 chars
    h = hash_password(pw)
    assert verify_password(pw, h) is True
    assert verify_password(pw + "extra", h) is False


def test_password_multibyte_utf8_handling():
    """Multibyte UTF-8 passwords with Unicode and emojis hash and verify correctly."""
    pw = "P@sswørd_日本語_🔐_123_Éxecutive"
    h = hash_password(pw)
    assert verify_password(pw, h) is True
    assert verify_password(pw + "x", h) is False


def test_password_diff_after_72_bytes_do_not_collide():
    """Crucial security test: Passwords differing only after byte 72 must NOT match."""
    p1 = ("x" * 72) + "Alpha"
    p2 = ("x" * 72) + "Beta"

    h1 = hash_password(p1)
    h2 = hash_password(p2)

    # Must verify their own hashes
    assert verify_password(p1, h1) is True
    assert verify_password(p2, h2) is True

    # Must NOT verify each other
    assert verify_password(p2, h1) is False
    assert verify_password(p1, h2) is False


def test_password_incorrect_verification():
    """Incorrect password fails verification."""
    h = hash_password("CorrectHorseBatteryStaple123!")
    assert verify_password("WrongPassword123!", h) is False


def test_legacy_bcrypt_hash_backward_compatibility():
    """Legacy raw bcrypt hashes still verify and flag for upgrade."""
    legacy_pw = "legacy_test_password_456"
    # Create raw bcrypt hash without pre-hashing
    legacy_raw_hash = bcrypt.hash(legacy_pw)

    # Standard verify_password works
    assert verify_password(legacy_pw, legacy_raw_hash) is True
    assert verify_password("wrong_password", legacy_raw_hash) is False

    # Check that it identifies the hash as needing upgrade
    is_valid, needs_upgrade = verify_and_check_rehash(legacy_pw, legacy_raw_hash)
    assert is_valid is True
    assert needs_upgrade is True

    # New hash should NOT need upgrade
    new_hash = hash_password(legacy_pw)
    is_valid_new, needs_upgrade_new = verify_and_check_rehash(legacy_pw, new_hash)
    assert is_valid_new is True
    assert needs_upgrade_new is False


@pytest.mark.asyncio
async def test_legacy_hash_transparent_upgrade_on_login(
    unauth_client: AsyncClient,
    db_session: AsyncSession,
):
    """User with legacy raw bcrypt hash has their hash upgraded to SHA-256 pre-hashed on login."""
    raw_pw = "upgrade_me_pass_123"
    legacy_hash = bcrypt.hash(raw_pw)

    user = User(
        email="legacy_user@homingo.ai",
        full_name="Legacy User",
        hashed_password=legacy_hash,
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    # Verify it is currently legacy
    _, needs_upgrade_before = verify_and_check_rehash(raw_pw, user.hashed_password)
    assert needs_upgrade_before is True

    # Perform login
    resp = await unauth_client.post(
        "/api/v1/auth/login",
        json={"email": "legacy_user@homingo.ai", "password": raw_pw},
    )
    assert resp.status_code == 200

    # Refresh user from DB and verify hash was upgraded
    await db_session.refresh(user)
    _, needs_upgrade_after = verify_and_check_rehash(raw_pw, user.hashed_password)
    assert needs_upgrade_after is False  # Now upgraded!
    assert verify_password(raw_pw, user.hashed_password) is True


# ============================================================================
# 3. Security Response Headers Tests
# ============================================================================

@pytest.mark.asyncio
async def test_security_headers_present_on_responses(unauth_client: AsyncClient):
    """Standard security response headers are added by middleware."""
    resp = await unauth_client.get("/api/health")
    assert resp.status_code == 200

    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"


@pytest.mark.asyncio
async def test_hsts_disabled_in_development(unauth_client: AsyncClient):
    """HSTS must NOT be present on localhost development responses."""
    resp = await unauth_client.get("/api/health")
    assert "Strict-Transport-Security" not in resp.headers


# ============================================================================
# 4. Rate Limiting Tests
# ============================================================================


def _parse_rate_limit(limit_str: str) -> int:
    """Parse the request count from a SlowAPI limit string (e.g. '60/minute' → 60)."""
    return int(limit_str.split("/")[0])


@pytest.mark.asyncio
async def test_login_rate_limiting_enforced(
    unauth_client: AsyncClient, test_user: User, monkeypatch
):
    """Login rate limit enforces HTTP 429 when the configured limit is exceeded."""
    from app.core.config import get_settings

    # Avoid paying bcrypt cost for every attempt; otherwise the per-minute
    # rate-limit window can reset before the configured count is reached.
    monkeypatch.setattr(
        "app.services.auth_service.verify_and_check_rehash",
        lambda *args, **kwargs: (False, False),
    )

    settings = get_settings()
    limit_count = _parse_rate_limit(settings.RATELIMIT_LOGIN)

    limiter.enabled = True
    sync_limiter_state()
    try:
        # Issue requests up to and slightly beyond the limit.
        # All requests within the limit return 401 (invalid credentials), never 429.
        success_count = 0
        res = None
        for i in range(limit_count + 5):
            res = await unauth_client.post(
                "/api/v1/auth/login",
                json={"email": test_user.email, "password": "wrongpassword123"},
            )
            if res.status_code == 429:
                break
            assert res.status_code == 401, (
                f"Request {i + 1} expected 401 but got {res.status_code}"
            )
            success_count += 1

        # Rate limit must eventually be enforced
        assert res is not None and res.status_code == 429, (
            f"Expected 429 after {limit_count} requests but got {res.status_code}"
        )
        data = res.json()
        assert "Rate limit exceeded" in data["detail"]
        assert "Retry-After" in res.headers
        assert int(res.headers["Retry-After"]) > 0

        # At least `limit_count` requests should have succeeded before the 429
        assert success_count >= limit_count, (
            f"Expected at least {limit_count} successes before rate limit, got {success_count}"
        )
    finally:
        limiter.enabled = False


@pytest.mark.asyncio
async def test_registration_rate_limiting_enforced(unauth_client: AsyncClient):
    """Registration rate limit enforces HTTP 429 when the configured limit is exceeded."""
    from app.core.config import get_settings

    settings = get_settings()
    limit_count = _parse_rate_limit(settings.RATELIMIT_REGISTER)

    limiter.enabled = True
    sync_limiter_state()
    try:
        # Issue requests up to and slightly beyond the limit
        success_count = 0
        res = None
        for i in range(limit_count + 5):
            res = await unauth_client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"ratelimit_user_{i}_{i}@homingo.ai",
                    "password": "ValidPassword123!",
                    "full_name": f"Rate Limit Test {i}",
                },
            )
            if res.status_code == 429:
                break
            assert res.status_code == 201, (
                f"Registration {i + 1} expected 201 but got {res.status_code}"
            )
            success_count += 1

        # Rate limit must eventually be enforced
        assert res is not None and res.status_code == 429, (
            f"Expected 429 after {limit_count} requests but got {res.status_code}"
        )
        data = res.json()
        assert "Rate limit exceeded" in data["detail"]
        assert "Retry-After" in res.headers

        # At least `limit_count` requests should have succeeded before the 429
        assert success_count >= limit_count, (
            f"Expected at least {limit_count} successes before rate limit, got {success_count}"
        )
    finally:
        limiter.enabled = False


def test_reverse_proxy_ip_spoofing_prevention():
    """Client IP extraction does not trust X-Forwarded-For when TRUST_PROXY_HEADERS=False."""
    from starlette.requests import Request

    # Request with spoofed X-Forwarded-For
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/login",
        "headers": [(b"x-forwarded-for", b"203.0.113.195, 10.0.0.1")],
        "client": ("198.51.100.2", 12345),
    }
    req = Request(scope)

    # By default, TRUST_PROXY_HEADERS is False, so it must return the actual client socket IP
    resolved_ip = get_client_ip(req)
    assert resolved_ip == "198.51.100.2"
    assert resolved_ip != "203.0.113.195"


@pytest.mark.asyncio
async def test_ai_service_error_disclosure(db_session: AsyncSession, test_user: User, caplog):
    """AI service errors should not expose internal details to clients."""
    from app.services.ai_service import GroqAIService

    service = GroqAIService()

    # Mock the Groq client to raise an AuthenticationError
    with patch.object(service, "_get_client") as mock_get_client:
        mock_groq_client = MagicMock()
        from groq import AuthenticationError
        mock_groq_client.chat.completions.create.side_effect = AuthenticationError(
            message="Invalid API key", response=MagicMock(status_code=401), body={"error": {"message": "Invalid API key"}}
        )
        mock_get_client.return_value = mock_groq_client

        request = AIChatRequest(message="Hello")

        with caplog.at_level("ERROR"):
            with pytest.raises(HTTPException) as exc_info:
                await service.chat(
                    session=db_session,
                    user_id=test_user.id,
                    request=request,
                )

        # Client-facing message should be generic, not expose raw exception or API key
        assert "AI service authentication failed." in exc_info.value.detail
        assert "Invalid API key" not in exc_info.value.detail
        assert "sk-" not in exc_info.value.detail  # No API keys in detail

    # Detailed error should still be logged server-side
    assert "Groq AI authentication failed" in caplog.text


@pytest.mark.asyncio
async def test_agent_service_error_disclosure(db_session: AsyncSession, test_user: User, caplog):
    """Agent service errors should not expose internal details to clients."""
    from app.services.agent_service import AgentOrchestrator
    from groq import AuthenticationError

    orchestrator = AgentOrchestrator()

    # Mock the Groq client to raise an AuthenticationError
    with patch.object(orchestrator, "_get_client") as mock_get_client:
        mock_groq_client = MagicMock()
        mock_groq_client.chat.completions.create.side_effect = AuthenticationError(
            message="Invalid API key", response=MagicMock(status_code=401), body={"error": {"message": "Invalid API key"}}
        )
        mock_get_client.return_value = mock_groq_client

        req = AgentChatRequest(message="Hello", conversation_id=None)

        with caplog.at_level("ERROR"):
            with pytest.raises(HTTPException) as exc_info:
                await orchestrator.run(session=db_session, user_id=test_user.id, request=req)

        # Client-facing message should be generic (not expose raw exception or API key)
        assert "AI service authentication failed." in exc_info.value.detail
        assert "Invalid API key" not in exc_info.value.detail
        assert "sk-" not in exc_info.value.detail  # No API keys in detail

    # Detailed error should still be logged server-side
    assert "Groq AI authentication failed" in caplog.text
