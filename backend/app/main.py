import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded

from app.core.config import get_settings
from app.core.database import check_db_health
from app.core.limiter import limiter, rate_limit_exceeded_handler
from app.api.v1.router import api_v1_router
from app.api.v1.health import health_check
from app.api.v1.ai import test_ai_completion

logger = logging.getLogger("ai_chief_of_staff")
logging.basicConfig(level=logging.INFO)

settings = get_settings()

# Diagnostic: log N8N_SERVICE_API_KEY status without exposing the secret
n8n_key = getattr(settings, "N8N_SERVICE_API_KEY", "")
if n8n_key:
    import hashlib
    fingerprint = hashlib.sha256(n8n_key.encode()).hexdigest()[:12]
    logger.info("N8N_SERVICE_API_KEY loaded: present (len=%d, sha256_prefix=%s)", len(n8n_key), fingerprint)
else:
    logger.warning("N8N_SERVICE_API_KEY not configured - n8n scheduled sync will fail with 401")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan context for startup and shutdown routines."""
    logger.info("Checking database connectivity...")
    logger.info("Using database: %s", settings.DATABASE_URL)
    if not await check_db_health():
        raise RuntimeError(
            "Database is unavailable. Check DATABASE_URL and apply Alembic migrations before starting the API."
        )
    yield
    logger.info("Shutting down AI Chief of Staff backend.")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Backend API for AI Chief of Staff - A Personal Staff for Everyone",
    lifespan=lifespan,
)

# Attach SlowAPI rate limiter state and exception handler
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Add defensive security headers to all HTTP responses."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    # Enforce HSTS strictly in production environments over HTTPS
    if settings.is_production:
        is_https = (
            request.url.scheme == "https"
            or (settings.TRUST_PROXY_HEADERS and request.headers.get("x-forwarded-proto") == "https")
        )
        if is_https:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

    return response


# CORS middleware - use strictly validated origins from settings
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Root-level backward-compatible endpoints (Phase 1 verified)
app.add_api_route("/api/health", health_check, methods=["GET"], tags=["Root Health"])
app.add_api_route("/api/ai/test", test_ai_completion, methods=["POST"], tags=["Root AI Test"])

# Include versioned v1 router
app.include_router(api_v1_router)
