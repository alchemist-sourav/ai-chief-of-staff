import logging
import hmac
import hashlib
import time
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status, Header
from sqlalchemy import select, and_, update as sa_update
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List

from app.api.deps import get_current_user, get_db
from app.core.config import get_settings
from app.core.limiter import limiter
from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash
from app.models.email import Email, EmailClassification, EmailDraft
from app.models.user import User
from app.services.gmail_intelligence import gmail_intelligence
from app.services.approval_service import (
    AmbiguousSendOutcomeError,
    ApprovalService,
    ApprovalNotFoundError,
)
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


async def _force_draft_status(
    session: AsyncSession,
    draft: EmailDraft,
    new_status: str,
    message_id: Optional[str] = None,
) -> None:
    """Atomically reset a post-claim draft status after rollback-safe failure.

    The request session may already be rolled back by the failing approval
    execution; roll it back again to be safe, then persist the terminal status
    on the loaded draft object. Never auto-retries a send. If recovery later
    finds durable completion evidence, it may move the draft to "sent";
    otherwise it stays failed or "send_unknown" until explicitly reconciled.
    """
    try:
        await session.rollback()
    except Exception:
        pass
    draft.status = new_status
    if message_id is not None:
        draft.message_id = message_id
    await session.commit()
    await session.refresh(draft)


async def _find_send_approval_for_draft(
    session: AsyncSession,
    user_id: str,
    draft_id: str,
) -> Optional[ApprovalRequest]:
    """Find the latest SEND_EMAIL approval linked to a draft via its payload."""
    stmt = (
        select(ApprovalRequest)
        .where(
            and_(
                ApprovalRequest.user_id == user_id,
                ApprovalRequest.action_type == "SEND_EMAIL",
            )
        )
        .order_by(ApprovalRequest.created_at.desc())
        .limit(100)
    )
    result = await session.execute(stmt)
    for approval in result.scalars():
        payload = approval.proposed_payload or {}
        params = payload.get("parameters")
        if not isinstance(params, dict):
            params = payload
        if params.get("draft_id") == draft_id:
            return approval
    return None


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
@limiter.limit(settings.RATELIMIT_GMAIL)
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
@limiter.limit(settings.RATELIMIT_GMAIL)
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
@limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_synced_emails(
    request: Request,
    limit: int = Query(50, ge=1, le=200, description="Maximum number of emails to return"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """List synced emails (from the database) with their stored classifications."""
    # Select only the columns required by SyncedEmail. In particular, do not
    # load the potentially large body/body_html TEXT columns, which are never
    # returned by this summary endpoint.
    stmt = (
        select(
            Email.id.label("email_id"),
            Email.gmail_thread_id.label("gmail_thread_id"),
            Email.subject.label("subject"),
            Email.sender.label("sender"),
            Email.recipients.label("recipients"),
            Email.received_at.label("received_at"),
            Email.snippet.label("snippet"),
            Email.labels.label("labels"),
            EmailClassification.category.label("classification_category"),
            EmailClassification.confidence.label("classification_confidence"),
            EmailClassification.reason.label("classification_reason"),
            EmailClassification.summary.label("classification_summary"),
            EmailClassification.action_items.label("classification_action_items"),
            EmailClassification.deadlines.label("classification_deadlines"),
            EmailClassification.suggested_action.label("classification_suggested_action"),
            EmailClassification.reply_required.label("classification_reply_required"),
        )
        .outerjoin(EmailClassification, EmailClassification.email_id == Email.id)
        .where(Email.user_id == current_user.id)
        .order_by(Email.received_at.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()

    results: List[SyncedEmail] = []
    for row in rows:
        recipients = row.recipients
        if isinstance(recipients, dict):
            recipient = recipients.get("to") or ", ".join(
                str(value) for value in recipients.values() if value
            )
        elif isinstance(recipients, list):
            recipient = ", ".join(str(value) for value in recipients if value)
        else:
            recipient = recipients

        classification_summary = None
        if row.classification_category is not None:
            classification_summary = EmailClassificationSummary(
                category=row.classification_category,
                confidence=row.classification_confidence,
                reason=row.classification_reason,
                summary=row.classification_summary,
                action_items=row.classification_action_items,
                deadlines=row.classification_deadlines,
                suggested_action=row.classification_suggested_action,
                reply_required=row.classification_reply_required,
            )

        results.append(
            SyncedEmail(
                id=row.email_id,
                thread_id=row.gmail_thread_id,
                subject=row.subject,
                sender=row.sender,
                recipient=recipient,
                date=row.received_at.isoformat() if row.received_at else None,
                snippet=row.snippet,
                labels=row.labels or [],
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
@limiter.limit(settings.RATELIMIT_GMAIL)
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
@limiter.limit(settings.RATELIMIT_GMAIL)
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
@limiter.limit(settings.RATELIMIT_GMAIL)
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
    # 1. Verify the draft exists and belongs to the authenticated user.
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

    # 2. Idempotency / state checks.
    if draft.status == "sent":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Draft has already been sent.",
        )
    if draft.status == "sending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Draft is already being sent.",
        )
    if draft.status != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Draft is not approved. Approve the draft before sending.",
        )
    if not draft.approval_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Draft has no associated approval request.",
        )

    # 3. Bind the draft to the DRAFT_EMAIL approval the user explicitly
    #    approved. The draft row is populated from that approved payload, so any
    #    drift in recipient/subject/body means the content is no longer what the
    #    user authorized and must not be sent.
    approval_stmt = select(ApprovalRequest).where(
        and_(
            ApprovalRequest.id == draft.approval_id,
            ApprovalRequest.user_id == current_user.id,
        )
    )
    approval = (await session.execute(approval_stmt)).scalar_one_or_none()
    if not approval:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Associated approval request not found.",
        )
    if approval.action_type != "DRAFT_EMAIL":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Draft is not linked to an approved draft request.",
        )
    if approval.status != ApprovalStatus.EXECUTED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Draft approval has not completed. Re-approve the draft before sending.",
        )
    if approval.payload_hash != compute_canonical_payload_hash(approval.proposed_payload or {}):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Approved draft payload failed integrity verification.",
        )
    approved_payload = approval.proposed_payload or {}
    approved_params = approved_payload.get("parameters")
    if not isinstance(approved_params, dict):
        approved_params = approved_payload
    approved_recipient = approved_params.get("recipient") or approved_params.get("to")
    approved_subject = approved_params.get("subject")
    approved_body = approved_params.get("body")
    approved_body_html = approved_params.get("body_html")
    if (
        draft.recipient != approved_recipient
        or draft.subject != approved_subject
        or draft.body != approved_body
        or (draft.body_html or None) != (approved_body_html or None)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Draft content no longer matches the approved content.",
        )

    # 4. Atomically claim the draft for sending. This compare-and-set is the
    #    concurrency guard: only one request can move approved -> sending, so
    #    two simultaneous send requests can never both call Gmail.
    claim = await session.execute(
        sa_update(EmailDraft)
        .where(
            and_(
                EmailDraft.id == draft_id,
                EmailDraft.user_id == current_user.id,
                EmailDraft.status == "approved",
            )
        )
        .values(status="sending")
    )
    await session.commit()
    if claim.rowcount != 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Draft is already being sent or has been sent.",
        )

    # 5. Create a SEND_EMAIL approval request from the approved draft content.
    #    All post-claim work is wrapped below so an exception cannot leave the
    #    draft stranded in "sending" without a recovery path.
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

    execution = None
    try:
        # Authorize the send, then execute it (APPROVED -> EXECUTING -> EXECUTED).
        await ApprovalService.approve_request(
            session=session,
            user_id=current_user.id,
            request_id=send_approval.id,
        )

        execution = await ApprovalService.execute_approved_action(
            session=session,
            user_id=current_user.id,
            request_id=send_approval.id,
        )
    except AmbiguousSendOutcomeError as e:
        # Gmail may already have delivered the message. Mark the draft
        # "send_unknown" so it is reconciled manually and never auto-retried.
        logger.error(f"Ambiguous send outcome for draft {draft_id}: {e}")
        await _force_draft_status(session, draft, "send_unknown")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Email send outcome is unknown. The draft was not retried; use the draft recovery endpoint to reconcile it.",
        )
    except ApprovalNotFoundError:
        logger.error(f"Send approval not found for draft {draft_id}")
        await _force_draft_status(session, draft, "failed")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Send approval request not found.",
        )
    except HTTPException:
        logger.error(f"Send HTTP failure after claim for draft {draft_id}")
        await _force_draft_status(session, draft, "failed")
        raise
    except Exception as e:
        logger.error(f"Send draft failed for draft {draft_id}: {e}")
        await _force_draft_status(session, draft, "failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to send draft.",
        )

    if execution is None or execution.status.value == "FAILED":
        detail = execution.error_message or "Failed to send draft."
        await _force_draft_status(session, draft, "failed")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to send email: {detail}",
        )

    # 8. Update draft status to sent and persist the Gmail message ID.
    #    If this commit fails, Gmail may already have accepted the email. Leave
    #    the draft in "sending" and let recovery reconcile it instead of
    #    marking it failed.
    draft.status = "sent"
    if execution.result_data and isinstance(execution.result_data, dict):
        draft.recipient = execution.result_data.get("recipient", draft.recipient)
        draft.message_id = execution.result_data.get("message_id")
    try:
        await session.commit()
        await session.refresh(draft)
    except Exception as e:
        logger.error(f"Send succeeded for draft {draft_id} but DB commit failed: {e}")
        try:
            await session.rollback()
        except Exception:
            pass
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Email was sent but the draft status could not be updated. Use the draft recovery endpoint to reconcile it.",
        )

    return {
        "draft_id": draft.id,
        "status": "sent",
        "message_id": execution.result_data.get("message_id") if execution.result_data else None,
        "thread_id": execution.result_data.get("thread_id") if execution.result_data else None,
        "recipient": draft.recipient,
        "subject": draft.subject,
        "sent_at": execution.result_data.get("sent_at") if execution.result_data else None,
    }


@router.post(
    "/drafts/{draft_id}/recover",
    summary="Recover Stuck Draft Send",
    description="Reconcile a draft left in sending/send_unknown after a crash or ambiguous Gmail outcome. Never resends.",
    responses={
        200: {"description": "Draft recovery result returned."},
        400: {"description": "Draft is not in a recoverable state."},
        404: {"description": "Draft not found."},
    },
)
@limiter.limit(settings.RATELIMIT_GMAIL)
async def gmail_recover_draft(
    request: Request,
    draft_id: str = ...,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Recover a draft stuck in sending or send_unknown without retrying.

    Rules:
    - No linked SEND_EMAIL approval: treat as a confirmed non-send -> failed.
    - Linked approval FAILED: mark draft failed.
    - Linked approval EXECUTED with a message_id: mark draft sent.
    - Linked approval EXECUTING with completion evidence: mark approval EXECUTED
      and draft sent; do not resend.
    - Linked approval EXECUTING with no completion evidence: mark draft
      "send_unknown"; do not retry.
    """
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

    if draft.status not in ("sending", "send_unknown"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Draft is not in a recoverable state (current: {draft.status}).",
        )

    send_approval = await _find_send_approval_for_draft(session, current_user.id, draft_id)
    if send_approval is None:
        # No send was ever started; this is a confirmed non-send.
        draft.status = "failed"
        await session.commit()
        await session.refresh(draft)
        return {
            "draft_id": draft.id,
            "status": draft.status,
            "message_id": draft.message_id,
            "recovered": True,
        }

    execution_result = send_approval.execution_result or {}
    message_id = (
        execution_result.get("message_id") if isinstance(execution_result, dict) else None
    )

    if send_approval.status == ApprovalStatus.EXECUTED.value:
        draft.status = "sent"
        if message_id:
            draft.message_id = message_id
        await session.commit()
        await session.refresh(draft)
        return {
            "draft_id": draft.id,
            "status": draft.status,
            "message_id": draft.message_id,
            "recovered": True,
        }

    if send_approval.status == ApprovalStatus.FAILED.value:
        draft.status = "failed"
        await session.commit()
        await session.refresh(draft)
        return {
            "draft_id": draft.id,
            "status": draft.status,
            "message_id": draft.message_id,
            "recovered": True,
        }

    if send_approval.status == ApprovalStatus.EXECUTING.value:
        if isinstance(execution_result, dict) and (
            execution_result.get("message_id") or execution_result.get("sent")
        ):
            # Completion evidence exists even though EXECUTED was never
            # committed. Reconcile without retrying.
            send_approval.status = ApprovalStatus.EXECUTED.value
            send_approval.executed_at = datetime.now(timezone.utc)
            send_approval.error_message = None
            draft.status = "sent"
            if message_id:
                draft.message_id = message_id
            await session.commit()
            await session.refresh(draft)
            return {
                "draft_id": draft.id,
                "status": draft.status,
                "message_id": draft.message_id,
                "recovered": True,
            }

        # Ambiguous: the Gmail call may still be in flight or may have
        # succeeded. Do not reset to approved and do not retry.
        draft.status = "send_unknown"
        await session.commit()
        await session.refresh(draft)
        return {
            "draft_id": draft.id,
            "status": draft.status,
            "message_id": draft.message_id,
            "recovered": True,
        }

    # PENDING / APPROVED / other: execute never started, so no send occurred.
    draft.status = "failed"
    await session.commit()
    await session.refresh(draft)
    return {
        "draft_id": draft.id,
        "status": draft.status,
        "message_id": draft.message_id,
        "recovered": True,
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
