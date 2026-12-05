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
            client_ip = forwarded_for.split(",")[0].strip()
            if client_ip:
                return client_ip

    if request.client and request.client.host:
        return request.client.host

    return "127.0.0.1"


def get_test_client_ip(request: Request) -> str:
    """Extract a test-specific client identifier for rate limiting during testing.

    Uses the request path as a deterministic key so that each test endpoint has its
    own rate limit bucket, without affecting production users.

    Outside of testing, falls back to the standard client IP extraction.
    """
    testing = os.environ.get("TESTING", "0") == "1"
    if not testing:
        return get_client_ip(request)

    path = request.url.path
    if path.startswith("/api/"):
        return f"test:{path}"
    return get_client_ip(request)


settings = get_settings()

limiter = Limiter(
    key_func=get_test_client_ip,
    enabled=settings.RATELIMIT_ENABLED,
)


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
