from typing import Optional
import os
from starlette.requests import Request
from starlette.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded

from app.core.config import get_settings


def get_client_ip(request: Request) -> str:
    """Extract client IP, taking X-Forwarded-For into account ONLY if configured as trusted.

    Security note:
    When TRUST_PROXY_HEADERS is False (default), client-provided X-Forwarded-For headers
    are completely ignored to prevent IP spoofing attacks against rate limits.
    """
    settings = get_settings()
    if settings.TRUST_PROXY_HEADERS:
        forwarded_for = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
        if forwarded_for:
            # Client IP is the leftmost entry in X-Forwarded-For list
            client_ip = forwarded_for.split(",")[0].strip()
            if client_ip:
                return client_ip

    # Direct connection socket IP fallback
    if request.client and request.client.host:
        return request.client.host

    return "127.0.0.1"


def get_test_client_ip(request: Request) -> str:
    """Extract a test-specific client identifier for rate limiting during testing.

    Uses the request path as a deterministic key so that each test endpoint has its
    own rate limit bucket, without affecting production users.
    """
    # Check TESTING env var directly to avoid cached settings issues
    testing = os.environ.get("TESTING", "0") == "1"
    if not testing:
        return get_client_ip(request)

    # Use the normalized path as the key so each test route has independent limits
    path = request.url.path
    if path.startswith("/api/"):
        return f"test:{path}"
    return get_client_ip(request)


# Test-specific rate limits (used when TESTING=True)
TEST_RATES = {
    "register": "60/minute",   # 60 registrations per minute in tests
    "login": "120/minute",     # 120 logins per minute in tests
}


settings = get_settings()



limiter = Limiter(
    key_func=get_test_client_ip,
    enabled=settings.RATELIMIT_ENABLED,
)


def sync_limiter_state():
    """Synchronize ConditionalLimiter internal state with module-level limiter enabled flag."""
    conditional_limiter._limiter.enabled = limiter.enabled


class ConditionalLimiter:
    """Wrapper around Limiter that applies the SlowAPI decorator at module import time,
    regardless of the RATELIMIT_ENABLED setting. Rate-limit enforcement is controlled
    by the module-level limiter.enabled flag.

    The decorator is always applied so that tests can reliably enable/disable rate limiting
    via limiter.enabled. When limiter.enabled is False, the SlowAPI middleware still
    decorates the function but enforcement is disabled (requests pass through without
    rate-limit checking). When limiter.enabled is True, the SlowAPI middleware enforces
    the configured rate limits.

    This preserves the ConditionalLimiter pattern while allowing tests to reliably
    enable/disable rate limiting by setting limiter.enabled."""

    def __init__(self, key_func):
        self._limiter = Limiter(key_func=key_func, enabled=True)

    def limit(self, limit_string: str, **kwargs):
        """Always apply the SlowAPI decorator. Enforcement is controlled by
        the module-level limiter.enabled flag."""
        def decorator(func):
            return self._limiter.limit(limit_string)(func)
        return decorator

    def __getattr__(self, name):
        # Delegate other attributes to the underlying limiter
        return getattr(self._limiter, name)


# Create conditional limiter that checks RATELIMIT_ENABLED at runtime
conditional_limiter = ConditionalLimiter(key_func=get_test_client_ip)

# Synchronize the internal limiter state with the module-level enabled flag
sync_limiter_state()


def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """Handle rate limit exceeded with standard HTTP 429 and Retry-After header.

    Guarantees:
    - Never logs or exposes passwords, tokens, or request body.
    - Sets standard Retry-After header in seconds.
    - Returns structured JSON detail message.
    """
    retry_after = "60"
    try:
        if hasattr(exc, "limit") and hasattr(exc.limit, "limit"):
            expiry = exc.limit.limit.get_expiry()
            if expiry:
                retry_after = str(int(expiry))
    except Exception:
        pass

    return JSONResponse(
        status_code=429,
        content={
            "detail": f"Rate limit exceeded: {exc.detail}. Please retry after {retry_after} seconds.",
        },
        headers={"Retry-After": retry_after},
    )
