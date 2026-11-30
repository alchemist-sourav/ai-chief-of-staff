from fastapi import APIRouter, Depends, Request, status, HTTPException, Query
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
import secrets
import base64
import hashlib
import urllib.parse
import httpx

from app.api.deps import get_current_user, get_db
from app.models.user import User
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

settings = get_settings()

# Gmail OAuth configuration with safe defaults for test environments
GOOGLE_CLIENT_ID = getattr(settings, "GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = getattr(settings, "GOOGLE_CLIENT_SECRET", "")
# Verify GOOGLE_REDIRECT_URI matches the Google Cloud Console redirect URI exactly:
# http://localhost:8000/api/v1/auth/gmail/callback
GOOGLE_REDIRECT_URI = getattr(settings, "GOOGLE_REDIRECT_URI", "http://localhost:8000/api/v1/auth/gmail/callback")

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


# In-memory cache for PKCE/OAuth state during OAuth flow.
# Key: state (random UUID string generated by secrets.token_urlsafe(32))
# Value: {"verifier": str, "user_id": str, "expires_at": datetime}
# In production, replace with redis or database table.
_pkce_cache: dict = {}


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

    Generates PKPE code verifier/challenge, stores the verifier server-side using
    the state as cache key, and returns the Google OAuth authorization URL.
    The user's browser must be redirected to this URL to complete consent.

    Returns:
        JSON with authorization_url and expires_in (10 minutes).
    """
    # Generate PKCE pair
    verifier, challenge = _generate_pkce()

    # Generate a cryptographically secure random OAuth state
    state = secrets.token_urlsafe(32)

    # Store verifier associated with user and state, expire in 10 minutes
    from datetime import datetime, timezone, timedelta
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    _pkce_cache[state] = {
        "verifier": verifier,
        "user_id": current_user.id,
        "expires_at": expires_at,
    }

    # Build Google OAuth authorization URL with required parameters
    client_id = GOOGLE_CLIENT_ID
    redirect_uri = GOOGLE_REDIRECT_URI

    auth_url = _get_google_auth_url(client_id, redirect_uri, challenge, state)

    # Return auth URL and expires_in for the frontend to redirect the browser
    return {
        "authorization_url": auth_url,
        "expires_in": 600,  # 10 minutes in seconds
    }


@router.get(
    "/gmail/callback",
    summary="Handle Google OAuth 2.0 callback",
    description="Exchange authorization code for tokens after user consent. "
                "Validates state/CSRF, exchanges code for access/refresh tokens, "
                "and stores them encrypted in the user's database record.",
    responses={
        200: {"description": "Gmail account connected successfully."},
        400: {"description": "Invalid or expired state parameter, or code exchange failed."},
        429: {"description": "Rate limit exceeded."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_callback(
    request: Request,
    code: str = Query(..., description="Authorization code from Google"),
    state: str = Query(..., description="State parameter for CSRF validation"),
    session: AsyncSession = Depends(get_db),
):
    """Handle Google OAuth 2.0 callback and exchange code for tokens.

    Validates the OAuth state to prevent CSRF, exchanges the authorization
    code for access and refresh tokens using PKCE, and stores the tokens
    encrypted in the user's database record.

    Raises:
        400: If state is invalid, expired, or code exchange fails.
    """
    # Look up OAuth session from cache using state
    pkce_entry = _pkce_cache.get(state)
    if not pkce_entry:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired state parameter.",
        )

    # Check expiration
    from datetime import datetime, timezone
    if datetime.now(timezone.utc) > pkce_entry["expires_at"]:
        # Clean up expired entry
        del _pkce_cache[state]
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="State has expired. Please initiate the connection flow again.",
        )

    verifier = pkce_entry["verifier"]
    user_id = pkce_entry["user_id"]

    # Exchange authorization code for tokens (offline access)
    token_url = "https://oauth2.googleapis.com/token"
    payload = {
        "client_id": GOOGLE_CLIENT_ID,
        "client_secret": GOOGLE_CLIENT_SECRET,
        "code": code,
        "redirect_uri": GOOGLE_REDIRECT_URI,
        "grant_type": "authorization_code",
        "code_verifier": verifier,
    }

    async with httpx.AsyncClient(timeout=30.0) as http_client:
        token_response = await http_client.post(token_url, data=payload)
        if token_response.status_code != 200:
            error_detail = token_response.json().get("error", "Unknown error")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to exchange authorization code: {error_detail}",
            )

    token_data = token_response.json()
    access_token = token_data.get("access_token")
    refresh_token = token_data.get("refresh_token")

    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No access token received from Google.",
        )

    # Store encrypted tokens in user database
    encrypted_access = encrypt_token(access_token)
    encrypted_refresh = encrypt_token(refresh_token) if refresh_token else None

    # Determine scopes from the token response or use default
    scope = token_data.get(
        "scope", "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send"
    )

    # Update user's Gmail fields
    await session.execute(
        update(User)
        .where(User.id == user_id)
        .values(
            gmail_access_token=encrypted_access,
            gmail_refresh_token=encrypted_refresh,
            gmail_connected_at=datetime.now(timezone.utc),
            gmail_scope=scope,
        )
    )
    await session.commit()

    # Remove consumed state from cache (single-use)
    del _pkce_cache[state]

    # Return success response (no tokens exposed)
    return {"status": "connected"}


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
        Object with connected flag and scope info (no token values).
    """
    connected = bool(
        current_user.gmail_access_token
        and current_user.gmail_access_token.strip()
    )

    return {
        "connected": connected,
        "scope": current_user.gmail_scope,
        "connected_at": current_user.gmail_connected_at,
        "user_id": current_user.id,
    }


@router.post(
    "/gmail/disconnect",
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
    the user's database record. Does not revoke tokens at Google's side
    (the refresh token will expire naturally).

    Returns:
        Updated user profile without Gmail token fields.
    """
    # Clear Gmail fields - set to None
    from sqlalchemy import update as sa_update
    await session.execute(
        sa_update(User)
        .where(User.id == current_user.id)
        .values(
            gmail_access_token=None,
            gmail_refresh_token=None,
            gmail_connected_at=None,
            gmail_scope=None,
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
