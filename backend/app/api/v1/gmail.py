import logging
import hmac
import hashlib
import time
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status, Header
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List

from app.api.deps import get_current_user, get_db
from app.core.config import get_settings
from app.core.limiter import conditional_limiter
from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash
from app.models.email import Email, EmailClassification
from app.models.user import User
from app.services.gmail_intelligence import gmail_intelligence
from app.services.approval_service import ApprovalService, ApprovalNotFoundError
from app.services.gmail_service import GmailService
from app.services.tools.draft_email_tool import DraftEmailTool
from app.schemas.approval import ApprovalRequestCreate
from app.schemas.gmail import (
    EmailSummary,
    EmailFull,
    SyncedEmail,
    EmailClassificationSummary,
)

logger = logging.getLogger("ai_chief_of_staff.gmail_api")

settings = get_settings()

router = APIRouter(prefix="/gmail", tags=["Gmail"])

# Simple in-memory idempotency cache for analyze-scheduled endpoint
# Key: request_id (from X-Request-ID header), Value: (timestamp, response_dict)
_idempotency_cache: Dict[str, tuple[float, Dict[str, Any]]] = {}
_IDEMPOTENCY_TTL_SECONDS = 300  # 5 minutes


def _get_cached_response(request_id: str) -> Optional[Dict[str, Any]]:
    """Get cached response if request_id exists and is not expired."""
    if request_id in _idempotency_cache:
        timestamp, response = _idempotency_cache[request_id]
        if time.time() - timestamp < _IDEMPOTENCY_TTL_SECONDS:
            return response
        else:
            # Expired, remove
            del _idempotency_cache[request_id]
    return None


def _cache_response(request_id: str, response: Dict[str, Any]) -> None:
    """Cache response for request_id."""
    logger.debug(f"Caching response for request_id: {request_id}")
    _idempotency_cache[request_id] = (time.time(), response)
    logger.debug(f"Cache size after caching: {len(_idempotency_cache)}")


def verify_n8n_service_key(authorization: str = Header(None)) -> bool:
    """Verify n8n service-to-service authentication."""
    if not authorization:
        return False
    
    if not authorization.startswith("Bearer "):
        return False
    
    provided_key = authorization[7:]  # Remove "Bearer "
    expected_key = getattr(settings, "N8N_SERVICE_API_KEY", "")
    
    if not expected_key:
        logger.warning("N8N_SERVICE_API_KEY not configured")
        return False
    
    # Use constant-time comparison
    return hmac.compare_digest(provided_key, expected_key)


@router.get(
    "/auth-test",
    summary="Test n8n service authentication",
    description="Lightweight endpoint to verify n8n service authentication without triggering sync or analysis.",
    responses={
        200: {"description": "Authentication successful."},
        401: {"description": "Invalid or missing service authentication."},
    },
)
async def gmail_auth_test(
    request: Request,
    authorization: str = Header(None),
):
    """Test n8n service authentication.
    
    This endpoint verifies the service-to-service authentication works correctly
    without performing any Gmail sync, analysis, or database modifications.
    """
    if not verify_n8n_service_key(authorization):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing service authentication.",
        )
    
    return {
        "authenticated": True,
        "message": "n8n service authentication successful",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get(
    "/debug-headers",
    summary="Debug endpoint to inspect received headers",
    description="Returns the received headers for debugging. Only available in development.",
    responses={
        200: {"description": "Headers echoed back."},
    },
)
async def gmail_debug_headers(
    request: Request,
    x_request_id: Optional[str] = Header(None, alias="X-Request-ID"),
):
    """Debug endpoint to inspect received headers."""
    if not settings.is_production:
        sensitive_headers = {
            "authorization",
            "cookie",
            "set-cookie",
            "proxy-authorization",
            "x-api-key",
            "x-n8n-service-api-key",
        }
        headers = {
            name: ("[REDACTED]" if name.lower() in sensitive_headers else value)
            for name, value in request.headers.items()
        }
        return {
            "headers": headers,
            "x_request_id_param": x_request_id,
        }
    raise HTTPException(status_code=404, detail="Not found")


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
    "/sync-status",
    summary="Get Gmail synchronization status",
    description="Return the authenticated user's persisted Gmail sync cursor and last-run status.",
)
async def gmail_sync_status(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    gmail_service = GmailService(user_id=current_user.id, session=session)
    sync_state = await gmail_service.get_sync_state(session)
    if not sync_state:
        return {
            "status": "never",
            "last_history_id": None,
            "last_sync_at": None,
            "last_sync_status": None,
            "last_sync_error": None,
            "emails_processed": 0,
        }
    return {
        "status": sync_state.get("last_sync_status") or "never",
        **sync_state,
    }


@router.post(
    "/sync",
    summary="Synchronize and classify Gmail messages",
    description="Incrementally sync the authenticated user's Gmail messages, then classify newly available messages.",
)
@conditional_limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_sync(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    gmail_service = GmailService(user_id=current_user.id, session=session)
    try:
        sync_result = await gmail_service.sync_emails_incremental(session=session)
        sync_status = sync_result.get("status")
        analysis_result = {"processed": 0, "errors": 0}
        if sync_status in ("completed", "partial", "no_changes"):
            analysis_result = await gmail_intelligence.analyze_user_emails(
                session=session,
                user_id=current_user.id,
                max_emails=50,
            )
        return {
            **sync_result,
            "analysis": {
                "processed": analysis_result.get("processed", 0),
                "errors": analysis_result.get("errors", 0)
                if isinstance(analysis_result.get("errors"), int) else 0,
                "by_category": analysis_result.get("by_category", {}),
                "reply_required": analysis_result.get("reply_required", 0),
            },
            "message": (
                f"Sync {sync_status}: {sync_result.get('new_emails', 0)} new email(s); "
                f"{analysis_result.get('processed', 0)} classified."
            ),
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("Gmail sync failed for user %s", current_user.id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Gmail synchronization failed. Check the Gmail connection and try again.",
        )


@router.get(
    "/synced-emails",
    response_model=List[SyncedEmail],
    summary="List persisted emails with classifications",
    description="Return emails that have been synced into the database for the "
                "authenticated user, including their stored AI classification. "
                "This powers the Gmail Intelligence dashboard, which reads from "
                "the local database rather than calling the Gmail API on load.",
    responses={
        200: {"description": "List of synced emails returned."},
        401: {"description": "Not authenticated - Bearer JWT required."},
        429: {"description": "Rate limit exceeded."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_synced_emails(
    request: Request,
    limit: int = Query(50, ge=1, le=200, description="Maximum number of emails to return"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """List synced emails (from the database) with their stored classifications."""
    from sqlalchemy import select
    from app.models.email import Email, EmailClassification

    stmt = (
        select(Email, EmailClassification)
        .outerjoin(EmailClassification, EmailClassification.email_id == Email.id)
        .where(Email.user_id == current_user.id)
        .order_by(Email.received_at.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()

    results: List[SyncedEmail] = []
    for email, classification in rows:
        recipients = email.recipients
        if isinstance(recipients, dict):
            recipient = recipients.get("to") or ", ".join(
                str(value) for value in recipients.values() if value
            )
        elif isinstance(recipients, list):
            recipient = ", ".join(str(value) for value in recipients if value)
        else:
            recipient = recipients

        classification_summary = None
        if classification is not None:
            classification_summary = EmailClassificationSummary(
                category=classification.category,
                confidence=classification.confidence,
                reason=classification.reason,
                summary=classification.summary,
                action_items=classification.action_items,
                deadlines=classification.deadlines,
                suggested_action=classification.suggested_action,
                reply_required=classification.reply_required,
            )

        results.append(
            SyncedEmail(
                id=email.id,
                thread_id=email.gmail_thread_id,
                subject=email.subject,
                sender=email.sender,
                recipient=recipient,
                date=email.received_at.isoformat() if email.received_at else None,
                snippet=email.snippet,
                labels=email.labels or [],
                importance="normal",
                classification=classification_summary,
            )
        )

    return results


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

    Enforces per-user ownership: only the email's owner may read it.
    Returns stored body content when the email exists in the database,
    otherwise falls back to the Gmail API.

    Args:
        email_id: The Gmail message ID to read.
        current_user: Authenticated user from Bearer JWT.
        db_session: Database session dependency.

    Returns:
        Full email object with metadata and message body.
    """
    from sqlalchemy import select

    # 1. Enforce ownership: check if the email exists in the database and
    #    belongs to the authenticated user.
    stmt = select(Email).where(
        and_(
            Email.id == email_id,
            Email.user_id == current_user.id,
        )
    )
    result = await session.execute(stmt)
    stored_email = result.scalar_one_or_none()

    if stored_email:
        # Return stored content without hitting the Gmail API again.
        return {
            "id": stored_email.id,
            "thread_id": stored_email.gmail_thread_id,
            "subject": stored_email.subject or "",
            "sender": stored_email.sender or "",
            "recipient": (
                stored_email.recipients.get("to") if isinstance(stored_email.recipients, dict)
                else stored_email.recipients
            ) or "",
            "cc": (
                stored_email.recipients.get("cc") if isinstance(stored_email.recipients, dict)
                else ""
            ) or "",
            "date": stored_email.received_at,
            "date_raw": None,
            "body": stored_email.body or "",
            "body_html": stored_email.body_html,
            "labels": stored_email.labels or [],
            "snippet": stored_email.snippet or "",
        }

    # 2. Email not in database - fall back to Gmail API.
    #    This requires the user to have a connected Gmail account.
    gmail_service = GmailService(user_id=current_user.id, session=session)

    try:
        email_data = await gmail_service.read_email_full(email_id=email_id)
    except Exception as e:
        logger.error(f"Error reading email {email_id} for user {current_user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to retrieve email from Gmail API.",
        )

    if not email_data:
        from app.core.config import get_settings
        from app.models.user import User as UserModel
        stmt = select(UserModel).where(UserModel.id == current_user.id)
        result = await session.execute(stmt)
        user = result.scalar_one_or_none()

        if not user or not user.gmail_access_token:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Gmail account not connected. Please connect your Gmail account first.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Email not found or Gmail account not connected.",
        )

    return email_data


@router.post(
    "/emails/{email_id}/draft",
    summary="Generate Email Draft",
    description="Generate an AI draft reply for a synced email and create a pending approval request. The email is NOT sent until the user explicitly approves it.",
    responses={
        200: {"description": "Draft created successfully."},
        401: {"description": "Not authenticated - Bearer JWT required."},
        403: {"description": "Gmail not connected or user does not have access."},
        404: {"description": "Email not found or access denied."},
        429: {"description": "Rate limit exceeded."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_generate_draft(
    request: Request,
    email_id: str = ...,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Generate an AI draft reply for an email and create a pending approval request."""
    from app.models.email import EmailDraft

    # Verify the email exists and belongs to the authenticated user
    stmt = select(Email).where(
        and_(
            Email.id == email_id,
            Email.user_id == current_user.id,
        )
    )
    result = await session.execute(stmt)
    email = result.scalar_one_or_none()
    if not email:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Email not found.",
        )

    # Get the stored classification (if any)
    stmt = select(EmailClassification).where(
        EmailClassification.email_id == email.id
    )
    result = await session.execute(stmt)
    classification = result.scalar_one_or_none()

    # Generate the AI draft body
    try:
        draft_body = await gmail_intelligence.generate_draft(
            session=session,
            user_id=current_user.id,
            email=email,
            classification=classification,
        )
    except Exception as e:
        logger.error(f"Draft generation failed for email {email_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate draft.",
        )

    # Create the draft and a PENDING approval request via the guarded tool
    tool = DraftEmailTool()
    try:
        tool_result = await tool.execute(
            session=session,
            user_id=current_user.id,
            recipient=email.sender or "",
            subject=f"Re: {email.subject or ''}",
            body=draft_body,
            thread_id=email.gmail_thread_id,
            email_id=email.id,
            reason="AI-generated draft reply",
        )
    except Exception as e:
        logger.error(f"Draft creation failed for email {email_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create draft approval.",
        )

    if not tool_result.success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=tool_result.error or "Failed to create draft.",
        )

    return {
        "draft_id": tool_result.data["draft_id"],
        "approval_id": tool_result.data["approval_id"],
        "recipient": email.sender or "",
        "subject": f"Re: {email.subject or ''}",
        "body": draft_body,
        "body_html": None,
        "thread_id": email.gmail_thread_id,
        "email_id": email.id,
        "status": "draft",
    }


@router.post(
    "/drafts/{draft_id}/send",
    summary="Send Approved Draft",
    description="Send an approved email draft via the authenticated user's Gmail account. Requires a SEND_EMAIL approval request. Does not send unapproved or modified drafts.",
    responses={
        200: {"description": "Email sent successfully."},
        401: {"description": "Not authenticated - Bearer JWT required."},
        403: {"description": "Draft does not belong to user or is not approved."},
        404: {"description": "Draft not found."},
        409: {"description": "Draft already sent or cannot be sent."},
        429: {"description": "Rate limit exceeded."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_send_draft(
    request: Request,
    draft_id: str = ...,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Send an approved email draft via the user's Gmail account.

    Creates a SEND_EMAIL approval request and executes it, which sends
    the email through GmailService using the user's own OAuth credentials.

    Args:
        draft_id: The ID of the EmailDraft to send.
        current_user: Authenticated user from Bearer JWT.
        db_session: Database session dependency.

    Returns:
        Send result including Gmail message ID.
    """
    from app.models.email import EmailDraft

    # 1. Verify the draft exists and belongs to the authenticated user
    stmt = select(EmailDraft).where(
        and_(
            EmailDraft.id == draft_id,
            EmailDraft.user_id == current_user.id,
        )
    )
    result = await session.execute(stmt)
    draft = result.scalar_one_or_none()
    if not draft:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Draft not found.",
        )

    # 2. Check idempotency: draft already sent
    if draft.status == "sent":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Draft has already been sent.",
        )

    # 3. Verify the draft is approved
    if draft.status != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Draft is not approved. Approve the draft before sending.",
        )

    # 3. Verify the draft has an associated approval
    if not draft.approval_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Draft has no associated approval request.",
        )

    # 4. Verify the associated approval exists and belongs to the user.
    #    The draft's status == "approved" (checked above) is the evidence that
    #    the draft was approved; the associated DRAFT_EMAIL approval was already
    #    executed (EXECUTED) when the draft was approved, so we do not require
    #    it to be APPROVED here. The actual send is authorized below by a fresh
    #    SEND_EMAIL approval. Never claim an email was sent merely because an
    #    approval was created.
    from app.models.approval import ApprovalRequest
    stmt = select(ApprovalRequest).where(
        and_(
            ApprovalRequest.id == draft.approval_id,
            ApprovalRequest.user_id == current_user.id,
        )
    )
    result = await session.execute(stmt)
    approval = result.scalar_one_or_none()
    if not approval:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Associated approval request not found.",
        )

    # 5. Create a SEND_EMAIL approval request for the actual send
    send_payload = {
        "action_type": "SEND_EMAIL",
        "recipient": draft.recipient,
        "subject": draft.subject,
        "body": draft.body,
        "body_html": draft.body_html,
        "thread_id": draft.thread_id,
        "email_id": draft.email_id,
        "draft_id": draft.id,
    }
    send_approval = ApprovalRequest(
        user_id=current_user.id,
        action_type="SEND_EMAIL",
        summary=f"Send email to {draft.recipient}: {draft.subject[:80]}",
        proposed_payload=send_payload,
        payload_hash=compute_canonical_payload_hash(send_payload),
        status=ApprovalStatus.PENDING.value,
    )
    session.add(send_approval)
    await session.flush()

    # 7. Execute the SEND_EMAIL approval (APPROVED -> EXECUTING -> EXECUTED)
    try:
        # First approve the send approval
        await ApprovalService.approve_request(
            session=session,
            user_id=current_user.id,
            request_id=send_approval.id,
        )

        # Then execute it (APPROVED -> EXECUTING -> EXECUTED)
        result = await ApprovalService.execute_approved_action(
            session=session,
            user_id=current_user.id,
            request_id=send_approval.id,
        )

        if result.status.value == "FAILED":
            # Update draft status to failed
            draft.status = "failed"
            await session.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to send email: {result.error_message}",
            )

    except ApprovalNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Send approval request not found.",
        )
    except Exception as e:
        logger.error(f"Send draft failed for draft {draft_id}: {e}")
        draft.status = "failed"
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to send draft.",
        )

    # 8. Update draft status to sent and persist the Gmail message ID
    draft.status = "sent"
    if result.result_data and isinstance(result.result_data, dict):
        draft.recipient = result.result_data.get("recipient", draft.recipient)
        draft.message_id = result.result_data.get("message_id")
    await session.commit()
    await session.refresh(draft)

    return {
        "draft_id": draft.id,
        "status": "sent",
        "message_id": result.result_data.get("message_id") if result.result_data else None,
        "thread_id": result.result_data.get("thread_id") if result.result_data else None,
        "recipient": draft.recipient,
        "subject": draft.subject,
        "sent_at": result.result_data.get("sent_at") if result.result_data else None,
    }


@router.post(
    "/analyze-scheduled",
    summary="Trigger scheduled email analysis for eligible users",
    description="Called by n8n on schedule. FastAPI selects eligible Gmail-connected users and performs incremental sync + AI analysis.",
    responses={
        200: {"description": "Scheduled analysis completed."},
        401: {"description": "Invalid or missing service authentication."},
        500: {"description": "Internal server error."},
    },
)
async def gmail_analyze_scheduled(
    request: Request,
    authorization: str = Header(None),
    x_request_id: Optional[str] = Header(None, alias="X-Request-ID"),
    session: AsyncSession = Depends(get_db),
):
    """Trigger scheduled email analysis for all eligible users.
    
    This endpoint is called by n8n on a schedule. It:
    1. Authenticates the n8n service using service-to-service auth
    2. Finds all users with connected Gmail accounts
    4. Performs incremental sync + AI analysis for each user
    5. Returns structured execution summary
    
    Never trusts user IDs from the request - FastAPI determines eligible users.
    
    Idempotency: Provide an X-Request-ID header (e.g., n8n workflow run ID) to
    enable duplicate detection. If the same request_id is seen within the TTL
    window, the cached response is returned without re-executing sync/analysis.
    """
    # Verify n8n service authentication
    if not verify_n8n_service_key(authorization):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing service authentication.",
        )
    
    # Debug: log received X-Request-ID
    logger.debug(f"Received X-Request-ID: {x_request_id}")
    
    # Idempotency check
    if x_request_id:
        cached = _get_cached_response(x_request_id)
        if cached:
            logger.info(f"Returning cached response for request_id: {x_request_id}")
            return cached
        logger.debug(f"No cached response for request_id: {x_request_id}, executing and caching")
    
    from app.models.user import User
    from sqlalchemy import select
    from app.services.gmail_service import GmailService
    from app.services.gmail_intelligence import gmail_intelligence
    
    # Find all users with connected Gmail accounts
    stmt = select(User).where(
        User.gmail_access_token.isnot(None),
        User.gmail_access_token != "",
    )
    result = await session.execute(stmt)
    users = list(result.scalars().all())
    
    if not users:
        response = {
            "status": "completed",
            "message": "No users with connected Gmail accounts",
            "processed_users": 0,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    else:
        # Initialize variables for processing users
        results = []
        total_sync_processed = 0
        total_sync_errors = 0
        total_analysis_processed = 0
        total_analysis_errors = 0
        
        for user in users:
            user_result = {
                "user_id": user.id,
                "email": user.email,
            }
            sync_result = None
            analysis_result = None
            
            try:
                # Create GmailService for this user
                gmail_service = GmailService(user_id=user.id, session=session)
                
                # Step 1: Perform incremental sync
                sync_result = await gmail_service.sync_emails_incremental(session=session)
                sync_result = sync_result
                
                # Record sync metrics
                sync_processed = sync_result.get("new_emails", 0)
                sync_errors = sync_result.get("errors", 0)
                total_sync_processed += sync_processed
                total_sync_errors += sync_errors
                
                user_result["sync"] = {
                    "status": sync_result.get("status"),
                    "new_emails": sync_processed,
                    "errors": sync_errors,
                    "last_history_id": sync_result.get("last_history_id"),
                }
                
                # Only run analysis if sync succeeded (status is completed or partial but not error)
                sync_status = sync_result.get("status")
                if sync_status in ("completed", "partial", "no_changes"):
                    # Step 2: Run AI analysis on new/unclassified emails
                    analysis_result = await gmail_intelligence.analyze_user_emails(
                        session=session,
                        user_id=user.id,
                        max_emails=20,
                    )
                    analysis_result = analysis_result
                    
                    # Record analysis metrics
                    analysis_processed = analysis_result.get("processed", 0)
                    analysis_errors = analysis_result.get("errors", 0) if isinstance(analysis_result.get("errors"), int) else 0
                    total_analysis_processed += analysis_processed
                    total_analysis_errors += analysis_errors
                    
                    user_result["analysis"] = {
                        "status": "completed" if analysis_errors == 0 else "partial",
                        "processed": analysis_processed,
                        "errors": analysis_errors,
                        "by_category": analysis_result.get("by_category", {}),
                        "reply_required": analysis_result.get("reply_required", 0),
                    }
                else:
                    # Sync failed - don't run analysis
                    user_result["analysis"] = {
                        "status": "skipped",
                        "reason": f"Sync failed with status: {sync_status}",
                    }
                    total_analysis_errors += 1
            
            except Exception as e:
                logger.error(f"Scheduled sync/analysis failed for user {user.id}: {e}")
                user_result["error"] = str(e)
                total_sync_errors += 1
                total_analysis_errors += 1
            
            results.append(user_result)
        
        # Determine overall status
        has_sync_errors = total_sync_errors > 0
        has_analysis_errors = total_analysis_errors > 0
        overall_status = "completed"
        if total_sync_errors > 0 and total_sync_processed == 0:
            overall_status = "failed"
        elif has_sync_errors or has_analysis_errors:
            overall_status = "partial"
        
        response = {
            "status": overall_status,
            "processed_users": len([r for r in results if "error" not in r]),
            "failed_users": len([r for r in results if "error" in r]),
            "sync": {
                "total_emails_processed": total_sync_processed,
                "total_errors": total_sync_errors,
            },
            "analysis": {
                "total_emails_processed": total_analysis_processed,
                "total_errors": total_analysis_errors,
            },
            "details": results,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    
    # Cache response for idempotency
    logger.debug(f"About to cache: x_request_id={x_request_id}, response_keys={list(response.keys())}")
    if x_request_id:
        _cache_response(x_request_id, response)
    
    return response
