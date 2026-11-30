import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional

from app.api.deps import get_current_user, get_db
from app.core.config import get_settings
from app.core.limiter import conditional_limiter
from app.models.user import User
from app.services.gmail_service import GmailService
from app.schemas.gmail import EmailSummary, EmailFull

logger = logging.getLogger("ai_chief_of_staff.gmail_api")

settings = get_settings()

router = APIRouter(prefix="/gmail", tags=["Gmail"])


@router.get(
    "/emails",
    response_model=List[EmailSummary],
    summary="Retrieve recent Gmail messages",
    description="Fetch recent emails from the authenticated user's Gmail inbox. "
                "Uses the Gmail API with offline access. Requires an active Gmail connection.",
    responses={
        200: {"description": "List of email summaries returned."},
        401: {"description": "Not authenticated - Bearer JWT required."},
        403: {"description": "Gmail not connected for this user."},
        429: {"description": "Rate limit exceeded."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_recent_emails(
    request: Request,
    max_results: int = Query(10, ge=1, le=50, description="Maximum number of emails to retrieve (default: 10)"),
    query: str = Query("", description="Optional Gmail search query (e.g., 'is:unread', 'from:example.com')"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Retrieve recent Gmail emails for the authenticated user.

    Uses the GmailService to connect to the user's Gmail account and fetch
    recent email metadata. Respects the user's Gmail connection status and
    handles disconnected accounts gracefully.

    Args:
        max_results: Maximum number of emails to retrieve (1-50).
        query: Optional Gmail search query string.
        current_user: Authenticated user from Bearer JWT.
        db_session: Database session dependency.

    Returns:
        List of email summary objects with metadata.
    """
    # Use the user's ID to create a GmailService instance, reusing the request's
    # database session so GmailService reads/writes the same database as the route
    # (critical for test isolation: the test DB is in-memory and must be shared).
    gmail_service = GmailService(user_id=current_user.id, session=session)

    # Retrieve recent emails (this handles disconnected accounts, expired tokens, etc.)
    try:
        emails = await gmail_service.retrieve_recent_emails(
            max_results=max_results,
            query=query if query else None,
        )
    except Exception as e:
        logger.error(f"Error retrieving emails for user {current_user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to retrieve emails from Gmail API.",
        )

    if not emails:
        # User may not have a connected Gmail account
        # Verify the token is actually usable by attempting to connect
        service = GmailService(user_id=current_user.id, session=session)
        connect_result = await service.connect()
        if not connect_result:
            # Token decryption/refresh failed - credentials are invalid/stale
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Gmail account connection expired. Please reconnect using /auth/gmail/connect.",
            )
        # User has no emails (empty inbox)
        return []

    return emails


@router.get(
    "/emails/{email_id}",
    response_model=EmailFull,
    summary="Read a complete Gmail email",
    description="Fetch the full content of a specific email by message ID from the "
                "authenticated user's Gmail account. Includes headers, body, and metadata.",
    responses={
        200: {"description": "Full email content returned."},
        401: {"description": "Not authenticated - Bearer JWT required."},
        403: {"description": "Gmail not connected or user does not have access."},
        404: {"description": "Email not found or access denied."},
        429: {"description": "Rate limit exceeded."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_read_email(
    request: Request,
    email_id: str = ...,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Read the full content of a specific Gmail email.

    Uses the GmailService to connect to the user's Gmail account and fetch
    the complete email message including headers, plain text body, HTML body,
    and metadata.

    Args:
        email_id: The Gmail message ID to read.
        current_user: Authenticated user from Bearer JWT.
        db_session: Database session dependency.

    Returns:
        Full email object with metadata and message body.
    """
    gmail_service = GmailService(user_id=current_user.id, session=session)

    # Read the full email content
    try:
        email_data = await gmail_service.read_email_full(email_id=email_id)
    except Exception as e:
        logger.error(f"Error reading email {email_id} for user {current_user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to retrieve email from Gmail API.",
        )

    if not email_data:
        # Either no Gmail connected or email not found
        from app.core.config import get_settings
        from sqlalchemy import select
        from app.models.user import User as UserModel
        stmt = select(UserModel).where(UserModel.id == current_user.id)
        result = await session.execute(stmt)
        user = result.scalar_one_or_none()

        if not user or not user.gmail_access_token:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Gmail account not connected. Please connect your Gmail account first.",
            )
        # User has no Gmail connected
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Email not found or Gmail account not connected.",
        )

    return email_data
