import logging
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, Request, status, HTTPException, Query
from fastapi.responses import RedirectResponse
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, insert, delete, table, column, String, DateTime
import secrets
import base64
import hashlib
import urllib.parse
import httpx

from app.api.deps import get_current_user, get_db
from app.models.user import User
from app.models.oauth_state import OAuthState
from app.schemas.auth import (
    RegisterRequest,
    LoginRequest,
    TokenResponse,
    UserMeResponse,
)
from app.services.auth_service import auth_service
from app.core.limiter import conditional_limiter
from app.services.encryption_service import encrypt_token, decrypt_token
from app.core.config import get_settings

logger = logging.getLogger("ai_chief_of_staff.auth")
settings = get_settings()

_oauth_states_table = OAuthState.__table__

# Gmail OAuth configuration with safe defaults for test environments
GOOGLE_CLIENT_ID = getattr(settings, "GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = getattr(settings, "GOOGLE_CLIENT_SECRET", "")
# Verify GOOGLE_REDIRECT_URI matches the Google Cloud Console redirect URI exactly:
# http://localhost:8000/api/v1/auth/gmail/callback
GOOGLE_REDIRECT_URI = getattr(settings, "GOOGLE_REDIRECT_URI", "http://localhost:8000/api/v1/auth/gmail/callback")


def _get_frontend_base_url() -> str:
    """Return the primary frontend base URL for safe OAuth redirects."""
    origins = settings.cors_origins
    if origins:
        return origins[0].rstrip("/")
    return "http://localhost:3000"


def _build_gmail_settings_redirect(gmail_status: str, reason: Optional[str] = None) -> RedirectResponse:
    """Build a safe RedirectResponse to the frontend Gmail Settings tab (never includes tokens or codes)."""
    params = {"tab": "gmail", "gmail": gmail_status}
    if reason:
        params["reason"] = reason
    query = urllib.parse.urlencode(params)
    redirect_url = f"{_get_frontend_base_url()}/settings?{query}"
    return RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=UserMeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register new user",
    description="Create a new user account with email and password.",
    responses={
        201: {"description": "User created successfully."},
        409: {"description": "Email already registered."},
        422: {"description": "Validation error (email format, password length)."},
        429: {"description": "Rate limit exceeded (3 registrations per minute)."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_REGISTER)
async def register(
    request: Request,
    data: RegisterRequest,
    session: AsyncSession = Depends(get_db),
) -> UserMeResponse:
    """Register a new user account with rate limiting (3/minute)."""
    return await auth_service.register(session=session, data=data)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="User login",
    description="Authenticate with email and password, return JWT access token.",
    responses={
        200: {"description": "Login successful, returns access token."},
        401: {"description": "Invalid credentials."},
        403: {"description": "Account deactivated."},
        422: {"description": "Validation error."},
        429: {"description": "Rate limit exceeded (5 logins per minute)."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_LOGIN)
async def login(
    request: Request,
    data: LoginRequest,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Authenticate user and return access token with rate limiting (5/minute)."""
    return await auth_service.login(session=session, data=data)


@router.get(
    "/me",
    response_model=UserMeResponse,
    summary="Get current user profile",
    description="Return the authenticated user's profile information.",
    responses={
        200: {"description": "Current user profile."},
        401: {"description": "Not authenticated or invalid token."},
        403: {"description": "Account deactivated."},
    },
)
async def get_me(
    current_user: User = Depends(get_current_user),
) -> UserMeResponse:
    """Get the authenticated user's profile."""
    return UserMeResponse.model_validate(current_user)


# Gmail OAuth 2.0 Integration endpoints

def _generate_pkce() -> tuple[str, str]:
    """Generate PKCE code verifier and code challenge.

    Returns:
        (verifier, challenge) tuple.
        verifier: Random string (43-128 characters, alphanumeric+/-._~)
        challenge: SHA-256 hash of verifier, base64-urlencoded
    """
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    # Code challenge = SHA-256(verifier) base64-urlencoded
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("utf-8")).digest()
    ).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _get_google_auth_url(client_id: str, redirect_uri: str, code_challenge: str, state: str) -> str:
    """Build Google OAuth 2.0 authorization URL.

    Scopes: gmail.readonly + gmail.send (offline access for refresh tokens).
    Includes access_type=offline, prompt=consent, include_granted_scopes=true.
    """
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    }
    base_url = "https://accounts.google.com/o/oauth2/v2/auth"
    query = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    return f"{base_url}?{query}"


# OAuth state is now stored in the PostgreSQL oauth_states table via SQLAlchemy.

@router.get(
    "/gmail/connect",
    summary="Initiate Gmail OAuth 2.0 connection",
    description="Start the Google OAuth 2.0 authorization code flow with PKCE. "
                "Generates PKPE code verifier/challenge, stores the verifier server-side using "
                "the state as cache key, and returns the Google OAuth authorization URL. "
                "The user's browser must be redirected to this URL to complete consent. "
                "After consent, Google redirects to the callback endpoint with an authorization code.",
    responses={
        200: {"description": "OAuth authorization URL returned."},
        401: {"description": "Not authenticated - Bearer JWT required."},
        429: {"description": "Rate limit exceeded."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_connect(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Initiate Gmail OAuth 2.0 connection flow.

    Generates PKCE code verifier/challenge, stores the verifier server-side using
    the state as cache key, and returns the Google OAuth authorization URL.
    The user's browser must be redirected to this URL to complete consent.

    Returns:
        JSON with authorization_url and expires_in (10 minutes).
    """
    client_id = settings.GOOGLE_CLIENT_ID or GOOGLE_CLIENT_ID
    redirect_uri = settings.GOOGLE_REDIRECT_URI or GOOGLE_REDIRECT_URI
    if not client_id:
        logger.warning("Gmail OAuth connect attempted without GOOGLE_CLIENT_ID configured")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Gmail OAuth is not configured on the server (missing GOOGLE_CLIENT_ID).",
        )

    # Generate PKCE pair and cryptographically secure random OAuth state
    verifier, challenge = _generate_pkce()
    state = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)

    await session.execute(
        insert(_oauth_states_table).values(
            state=state,
            user_id=current_user.id,
            code_verifier=verifier,
            expires_at=expires_at,
        )
    )
    await session.commit()

    auth_url = _get_google_auth_url(client_id, redirect_uri, challenge, state)

    return {
        "authorization_url": auth_url,
        "expires_in": 600,  # 10 minutes in seconds
    }


@router.get(
    "/gmail/callback",
    summary="Handle Google OAuth 2.0 callback",
    description="Exchange authorization code for tokens after user consent. "
                "Validates state/CSRF, exchanges code for access/refresh tokens, "
                "stores them encrypted in the user's database record, and redirects to Settings.",
    responses={
        302: {"description": "Redirect to frontend Settings page with connection result."},
        429: {"description": "Rate limit exceeded."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_callback(
    request: Request,
    code: Optional[str] = Query(None, description="Authorization code from Google"),
    state: Optional[str] = Query(None, description="State parameter for CSRF validation"),
    error: Optional[str] = Query(None, description="Error parameter from Google OAuth"),
    session: AsyncSession = Depends(get_db),
):
    """Handle Google OAuth 2.0 callback and exchange code for tokens."""
    logger.info("Gmail OAuth callback stage=1_callback_received")

    # Handle user-cancelled or Google-reported OAuth errors
    if error:
        logger.warning("Gmail OAuth callback received provider error category=%s", error)
        if state:
            try:
                await session.execute(
                    delete(_oauth_states_table).where(_oauth_states_table.c.state == state)
                )
                await session.commit()
            except Exception:
                await session.rollback()
        safe_reason = "access_denied" if error == "access_denied" else "oauth_provider_error"
        return _build_gmail_settings_redirect("error", reason=safe_reason)

    if not code or not state:
        logger.warning("Gmail OAuth callback missing required query parameters")
        return _build_gmail_settings_redirect("error", reason="missing_parameters")

    # Stage 2: State validation started
    logger.info("Gmail OAuth callback stage=2_state_validation_started")
    result = await session.execute(
        select(_oauth_states_table).where(_oauth_states_table.c.state == state)
    )
    row = result.fetchone()
    if row is None:
        logger.warning("Gmail OAuth callback state not found")
        return _build_gmail_settings_redirect("error", reason="invalid_state")

    # Stage 3 & 4: State validation completed / OAuth state retrieved
    # row: (state, user_id, code_verifier, expires_at)
    user_id = row[1]
    verifier = row[2]
    db_expires_at = row[3]
    if db_expires_at is not None and db_expires_at.tzinfo is None:
        db_expires_at = db_expires_at.replace(tzinfo=timezone.utc)

    logger.info("Gmail OAuth callback stage=3_state_validation_completed user_id=%s", user_id)

    if db_expires_at is None or datetime.now(timezone.utc) > db_expires_at:
        logger.warning("Gmail OAuth callback state expired user_id=%s", user_id)
        try:
            await session.execute(
                delete(_oauth_states_table).where(_oauth_states_table.c.state == state)
            )
            await session.commit()
        except Exception:
            await session.rollback()
        return _build_gmail_settings_redirect("error", reason="state_expired")

    logger.info("Gmail OAuth callback stage=4_oauth_state_retrieved user_id=%s", user_id)

    # Stage 5: Authorization code exchange started
    logger.info("Gmail OAuth callback stage=5_code_exchange_started user_id=%s", user_id)
    token_url = "https://oauth2.googleapis.com/token"
    client_id = settings.GOOGLE_CLIENT_ID or GOOGLE_CLIENT_ID
    client_secret = settings.GOOGLE_CLIENT_SECRET or GOOGLE_CLIENT_SECRET
    redirect_uri = settings.GOOGLE_REDIRECT_URI or GOOGLE_REDIRECT_URI

    payload = {
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
        "code_verifier": verifier,
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as http_client:
            token_response = await http_client.post(token_url, data=payload)
    except httpx.HTTPError as exc:
        logger.error(
            "Gmail OAuth token exchange network error user_id=%s error_type=%s",
            user_id,
            type(exc).__name__,
        )
        return _build_gmail_settings_redirect("error", reason="token_exchange_network_error")

    # Stage 6: Google token response received
    logger.info(
        "Gmail OAuth callback stage=6_google_token_response_received user_id=%s status=%s",
        user_id,
        token_response.status_code,
    )
    if token_response.status_code != 200:
        try:
            error_category = token_response.json().get("error", "token_exchange_failed")
        except Exception:
            error_category = "token_exchange_failed"
        logger.warning(
            "Gmail OAuth token exchange rejected user_id=%s error_category=%s",
            user_id,
            error_category,
        )
        return _build_gmail_settings_redirect("error", reason=str(error_category))

    try:
        token_data = token_response.json()
    except Exception:
        logger.error("Gmail OAuth token response invalid JSON user_id=%s", user_id)
        return _build_gmail_settings_redirect("error", reason="invalid_token_response")

    access_token = token_data.get("access_token")
    refresh_token = token_data.get("refresh_token")

    if not access_token:
        logger.warning("Gmail OAuth token response missing access_token user_id=%s", user_id)
        return _build_gmail_settings_redirect("error", reason="missing_access_token")

    # Stage 7: Retrieve verified Gmail identity before persisting
    person_email = await _fetch_google_user_email(access_token)
    logger.info(
        "Gmail OAuth callback stage=7_google_identity_retrieved user_id=%s email_resolved=%s",
        user_id,
        bool(person_email),
    )

    # Stage 8: Persist credentials securely and consume single-use state atomically
    try:
        user = await session.get(User, user_id)
        if not user:
            logger.error("Gmail OAuth callback user not found user_id=%s", user_id)
            return _build_gmail_settings_redirect("error", reason="user_not_found")

        encrypted_access = encrypt_token(access_token)
        # Preserve existing refresh token if Google does not return a new one
        encrypted_refresh = (
            encrypt_token(refresh_token) if refresh_token else user.gmail_refresh_token
        )
        scope = token_data.get(
            "scope",
            "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send",
        )

        update_values = {
            "gmail_access_token": encrypted_access,
            "gmail_refresh_token": encrypted_refresh,
            "gmail_connected_at": datetime.now(timezone.utc),
            "gmail_scope": scope,
        }
        if person_email:
            update_values["gmail_user_email"] = person_email

        await session.execute(
            update(User).where(User.id == user_id).values(**update_values)
        )
        # Consume state only after token exchange succeeds
        await session.execute(
            delete(_oauth_states_table).where(_oauth_states_table.c.state == state)
        )
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.error(
            "Gmail OAuth credential persistence failed user_id=%s error_type=%s",
            user_id,
            type(exc).__name__,
        )
        return _build_gmail_settings_redirect("error", reason="persistence_failed")

    logger.info("Gmail OAuth callback stage=8_credentials_persisted user_id=%s", user_id)

    # Stage 9: Callback redirect generated (never expose tokens/codes in URL)
    logger.info("Gmail OAuth callback stage=9_callback_redirect_generated user_id=%s", user_id)
    return _build_gmail_settings_redirect("connected")


async def _fetch_google_user_email(access_token: str) -> Optional[str]:
    """Fetch the verified email address for the authenticated Google user.

    Uses the Gmail API users.getProfile endpoint first (covered by gmail.readonly
    scope) and falls back to Google OAuth2 userinfo if needed.
    """
    headers = {"Authorization": f"Bearer {access_token}"}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            profile_resp = await client.get(
                "https://gmail.googleapis.com/gmail/v1/users/me/profile",
                headers=headers,
            )
            if profile_resp.status_code == 200:
                email = profile_resp.json().get("emailAddress")
                if email:
                    return email
            else:
                logger.warning(
                    "Gmail profile lookup returned non-200 status=%s",
                    profile_resp.status_code,
                )

            userinfo_resp = await client.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers=headers,
            )
            if userinfo_resp.status_code == 200:
                email = userinfo_resp.json().get("email")
                if email:
                    return email
    except httpx.HTTPError as exc:
        logger.warning("Google identity lookup HTTP error error_type=%s", type(exc).__name__)

    return None


@router.get(
    "/gmail/status",
    summary="Check Gmail connection status",
    description="Return whether the authenticated user has a Gmail account connected, "
                "without exposing any tokens or credentials.",
    responses={
        200: {"description": "Gmail connection status returned."},
        401: {"description": "Not authenticated - Bearer JWT required."},
        429: {"description": "Rate limit exceeded."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_status(
    request: Request,
    current_user: User = Depends(get_current_user),
):
    """Check Gmail connection status for the authenticated user.

    Returns:
        Object with connected flag, verified email, and scope info (no token values).
    """
    connected = bool(
        current_user.gmail_access_token
        and current_user.gmail_access_token.strip()
    )

    return {
        "connected": connected,
        "user_email": current_user.gmail_user_email if connected else None,
        "scope": current_user.gmail_scope if connected else None,
        "connected_at": current_user.gmail_connected_at if connected else None,
        "user_id": current_user.id,
    }


@router.post(
    "/gmail/disconnect",
    response_model=UserMeResponse,
    summary="Disconnect Gmail account",
    description="Revoke Gmail OAuth tokens and clear stored credentials "
                "for the authenticated user. The user can reconnect later.",
    responses={
        200: {"description": "Gmail account disconnected."},
        401: {"description": "Not authenticated - Bearer JWT required."},
        429: {"description": "Rate limit exceeded."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_disconnect(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Disconnect the authenticated user's Gmail account.

    Clears all stored Gmail OAuth tokens and connection metadata from
    the user's database record. Attempts to revoke the Google grant
    so that refresh tokens are invalidated at Google's side.

    Returns:
        Updated user profile without Gmail token fields.
    """
    # Attempt to revoke the Google grant at Google's side.
    # We do this before clearing local credentials so that if the
    # revocation fails, we can report the failure accurately.
    revocation_error = None
    try:
        # Revoke using the refresh token if available; otherwise access token.
        # The Google revoke endpoint accepts the token as a form parameter.
        revoke_url = "https://oauth2.googleapis.com/revoke"
        async with httpx.AsyncClient(timeout=10.0) as client:
            refresh_token = current_user.gmail_refresh_token
            if refresh_token:
                # Decrypt to get the raw token for revocation
                from app.services.encryption_service import decrypt_token
                try:
                    raw_refresh = decrypt_token(refresh_token)
                except Exception:
                    raw_refresh = None
                if raw_refresh:
                    await client.post(
                        revoke_url,
                        data={"token": raw_refresh},
                        timeout=10.0,
                    )
            else:
                # Fall back to access token if no refresh token
                access_token = current_user.gmail_access_token
                if access_token:
                    from app.services.encryption_service import decrypt_token
                    try:
                        raw_access = decrypt_token(access_token)
                    except Exception:
                        raw_access = None
                    if raw_access:
                        await client.post(
                            revoke_url,
                            data={"token": raw_access},
                            timeout=10.0,
                        )
    except Exception as e:
        logger.warning(f"Google grant revocation failed for user {current_user.id}: {e}")

    # Clear all local Gmail credentials and metadata
    from sqlalchemy import update as sa_update
    await session.execute(
        sa_update(User)
        .where(User.id == current_user.id)
        .values(
            gmail_access_token=None,
            gmail_refresh_token=None,
            gmail_connected_at=None,
            gmail_scope=None,
            gmail_user_email=None,
        )
    )
    await session.commit()

    # Return updated user profile (excluding sensitive fields)
    return await session.get(User, current_user.id)


@router.post(
    "/gmail/send-request",
    response_model=dict,
    summary="Create approval request for sending email",
    description="Create a PENDING approval request for sending an email. "
                "The user must approve the request before the email is sent. "
                "Returns the approval request ID for status checking.",
    responses={
        200: {"description": "Approval request created."},
        401: {"description": "Not authenticated - Bearer JWT required."},
        429: {"description": "Rate limit exceeded."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_send_request(
    request: Request,
    recipient: str = Query(..., description="Email recipient address"),
    subject: str = Query(..., description="Email subject line"),
    body: str = Query(..., description="Plain text email body"),
    body_html: Optional[str] = Query(None, description="Optional HTML email body"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Create a pending approval request for sending an email.

    Per the approval integration requirements, every send operation must
    go through the human-in-the-loop approval system. This endpoint creates
    a pending approval request that the user must approve via the UI.

    Returns:
        Dict with approval request ID and status information.
    """
    from app.services.approval_service import ApprovalService

    proposed_payload = {
        "recipient": recipient,
        "subject": subject,
        "body": body,
        "body_html": body_html,
    }

    approval = await ApprovalService.create_request(
        session=session,
        user_id=current_user.id,
        action_type="SEND_EMAIL",
        summary=f"Send email to {recipient}",
        proposed_payload=proposed_payload,
    )

    return {
        "request_id": approval.id,
        "action_type": approval.action_type,
        "summary": approval.summary,
        "status": approval.status,
        "created_at": approval.created_at,
    }
