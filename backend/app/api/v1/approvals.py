from datetime import datetime, timezone
from typing import List, Optional, Union
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_current_user
from app.models.user import User
from app.schemas.approval import (
    ApprovalRequestRead,
    ApprovalDecisionRequest,
    ApprovalExecutionResult,
)
from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash
from app.services.approval_service import (
    ApprovalService,
    ApprovalNotFoundError,
    AmbiguousSendOutcomeError,
    InvalidStateTransitionError,
    PayloadTamperedError,
    LegacyActionTypeError,
    is_retired_action_type,
)

router = APIRouter(prefix="/approvals", tags=["Approvals"])


@router.get(
    "",
    response_model=List[ApprovalRequestRead],
    summary="List Approval Requests",
    description="Retrieve all approval requests for the authenticated user, optionally filtered by status.",
)
async def list_approvals(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status, e.g. PENDING, APPROVED, EXECUTED"),
    limit: int = Query(50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """List approval requests for current user with tenant isolation."""
    return await ApprovalService.list_requests(
        session=session,
        user_id=current_user.id,
        status=status_filter,
        limit=limit,
    )


@router.get(
    "/{approval_id}",
    response_model=ApprovalRequestRead,
    summary="Get Approval Request",
    description="Retrieve details of a specific approval request.",
    responses={
        404: {"description": "Approval request not found or unauthorized."},
    },
)
async def get_approval(
    approval_id: str,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Get single approval request enforcing user ownership."""
    approval = await ApprovalService.get_request(
        session=session,
        user_id=current_user.id,
        request_id=approval_id,
    )
    if not approval:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Approval request not found.",
        )
    return approval


@router.post(
    "/{approval_id}/approve",
    response_model=Union[ApprovalRequestRead, ApprovalExecutionResult],
    summary="Approve Approval Request",
    description="Authorize a pending request. SEND_EMAIL requests are approved only; sending requires the separate /send endpoint.",
    responses={
        200: {"description": "Action authorized and executed successfully."},
        400: {"description": "Invalid state transition or execution failed."},
        404: {"description": "Approval request not found."},
        409: {"description": "Payload tamper detected."},
    },
)
async def approve_and_execute_approval(
    approval_id: str,
    decision: Optional[ApprovalDecisionRequest] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Authorize and execute a pending approval request."""
    comment = decision.comment if decision else None
    try:
        # Load and validate the request before changing state. This also gives
        # us a clear 404 instead of allowing a missing row to become an opaque 500.
        approval = await ApprovalService.get_request(
            session=session,
            user_id=current_user.id,
            request_id=approval_id,
        )
        if not approval:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval request not found.",
            )

        # 1. State transition: PENDING -> APPROVED
        await ApprovalService.approve_request(
            session=session,
            user_id=current_user.id,
            request_id=approval_id,
            comment=comment,
        )

        # Re-fetch the approval after the state transition so we work with a
        # fresh instance that reflects the committed database row.
        approval = await ApprovalService.get_request(
            session=session,
            user_id=current_user.id,
            request_id=approval_id,
        )
        if not approval:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval request not found.",
            )

        # Apply draft content overrides before execution so the cryptographic
        # hash covers the exact content being approved. If the user edited the
        # draft in the UI, the edited values become the approved payload.
        if decision and approval.action_type in ("DRAFT_EMAIL", "SEND_EMAIL"):
            overrides = {}
            if decision.recipient is not None:
                overrides["recipient"] = decision.recipient
            if decision.subject is not None:
                overrides["subject"] = decision.subject
            if decision.body is not None:
                overrides["body"] = decision.body
            if decision.body_html is not None:
                overrides["body_html"] = decision.body_html
            if overrides:
                updated_payload = dict(approval.proposed_payload or {})
                # DraftEmailTool stores draft fields at the payload root. Keep
                # that shape stable; merge only the fields the user explicitly
                # edited so omitted optional values do not erase stored content.
                updated_payload.update(overrides)
                approval.proposed_payload = updated_payload
                approval.payload_hash = compute_canonical_payload_hash(updated_payload)
                await session.commit()
                await session.refresh(approval)

        # SEND_EMAIL approval is authorization-only. Delivery is performed
        # exclusively by the separate POST /{approval_id}/send action.
        if approval.action_type == "SEND_EMAIL":
            return ApprovalRequestRead.model_validate(approval)

        # Non-email actions retain their existing approve-and-execute behaviour.
        # DRAFT_EMAIL execution creates a Gmail draft; it does not send it.
        result = await ApprovalService.execute_approved_action(
            session=session,
            user_id=current_user.id,
            request_id=approval_id,
        )
        if result.status.value == "FAILED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Action execution failed: {result.error_message}",
            )
        return result

    except ApprovalNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Approval request not found.",
        )
    except InvalidStateTransitionError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except LegacyActionTypeError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except PayloadTamperedError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    except HTTPException:
        raise
    except Exception:
        # Keep internal exception details in server logs, not in the API
        # response. The persisted approval record also captures handler errors.
        import logging
        logging.getLogger("ai_chief_of_staff.approvals_api").exception(
            "Unexpected approval failure for request %s (user %s)",
            approval_id,
            current_user.id,
        )
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Approval failed due to an internal error. Check the approval record and server logs.",
        )


@router.post(
    "/{approval_id}/send",
    response_model=ApprovalExecutionResult,
    summary="Explicitly Send Approved Email",
    description="Execute an already-approved SEND_EMAIL request. This explicit action initiates email delivery.",
    responses={
        200: {"description": "Email send execution result returned."},
        400: {"description": "Request is not an approved SEND_EMAIL action or execution failed."},
        404: {"description": "Approval request not found."},
        409: {"description": "Send outcome is ambiguous or payload integrity failed."},
    },
)
async def send_approved_email(
    approval_id: str,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Send an email only after a separate, explicit user send action."""
    try:
        approval = await ApprovalService.get_request(
            session=session,
            user_id=current_user.id,
            request_id=approval_id,
        )
        if not approval:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        if approval.action_type != "SEND_EMAIL":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only SEND_EMAIL approvals can be sent through this endpoint.",
            )
        if approval.status != ApprovalStatus.APPROVED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Email must be approved before sending (current status: {approval.status}).",
            )

        result = await ApprovalService.execute_approved_action(
            session=session,
            user_id=current_user.id,
            request_id=approval_id,
        )
        if result.status == ApprovalStatus.FAILED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Email send failed: {result.error_message}",
            )
        return result

    except ApprovalNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
    except InvalidStateTransitionError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except LegacyActionTypeError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except PayloadTamperedError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except AmbiguousSendOutcomeError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except HTTPException:
        raise
    except Exception:
        import logging
        logging.getLogger("ai_chief_of_staff.approvals_api").exception(
            "Unexpected email send failure for approval %s (user %s)",
            approval_id,
            current_user.id,
        )
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Email send failed due to an internal error. Check the approval record before taking further action.",
        )


@router.post(
    "/{approval_id}/recover",
    response_model=ApprovalRequestRead,
    summary="Recover Stale Executing Approval",
    description="Recover an approval request stuck in EXECUTING state. "
                "Checks whether the operation actually completed before marking "
                "it as FAILED. Never blindly retries a potentially completed email send.",
    responses={
        200: {"description": "Recovery result returned."},
        400: {"description": "Approval is not in EXECUTING state."},
        404: {"description": "Approval request not found."},
    },
)
async def recover_stale_execution(
    approval_id: str,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Recover an approval request stuck in EXECUTING state.

    Safety rules:
    - Only EXECUTING approvals can be recovered.
    - For SEND_EMAIL actions, checks whether a Gmail message ID was persisted
      before marking as FAILED — never blindly resends.
    - Other action types are marked FAILED without re-execution.
    """
    approval = await ApprovalService.get_request(
        session=session,
        user_id=current_user.id,
        request_id=approval_id,
    )
    if not approval:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Approval request not found.",
        )

    if is_retired_action_type(approval.action_type):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Action type '{approval.action_type}' has been retired and cannot be recovered or retried.",
        )

    if approval.status != ApprovalStatus.EXECUTING.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Approval is not in EXECUTING state (current: {approval.status}). Only EXECUTING approvals can be recovered.",
        )

    # For SEND_EMAIL, check if the operation actually completed by looking
    # for a persisted Gmail message ID in the execution result or draft record.
    from app.models.email import EmailDraft
    actually_completed = False

    if approval.action_type == "SEND_EMAIL" and approval.execution_result:
        result = approval.execution_result or {}
        if result.get("message_id") or result.get("sent"):
            actually_completed = True

    # Also check the linked draft for a persisted send result
    if not actually_completed and approval.action_type == "SEND_EMAIL":
        stmt = select(EmailDraft).where(
            and_(
                EmailDraft.approval_id == approval_id,
                EmailDraft.user_id == current_user.id,
            )
        )
        result = await session.execute(stmt)
        draft = result.scalar_one_or_none()
        if draft and draft.status == "sent":
            actually_completed = True

    if actually_completed:
        # The operation actually succeeded — mark as EXECUTED without retrying
        approval.status = ApprovalStatus.EXECUTED.value
        approval.executed_at = datetime.now(timezone.utc)
        approval.error_message = None
        await session.commit()
        await session.refresh(approval)

        return ApprovalRequestRead.model_validate(approval)

    # Operation did not complete — mark as FAILED
    approval.status = ApprovalStatus.FAILED.value
    approval.executed_at = datetime.now(timezone.utc)
    approval.error_message = (
        "Recovery: execution was stuck in EXECUTING state. "
        "No completion evidence found. Operation was not retried."
    )
    await session.commit()
    await session.refresh(approval)

    return ApprovalRequestRead.model_validate(approval)


@router.post(
    "/{approval_id}/reject",
    response_model=ApprovalRequestRead,
    summary="Reject Approval Request",
    description="Reject a pending approval request without executing the proposed action.",
    responses={
        200: {"description": "Approval request rejected."},
        400: {"description": "Invalid state transition."},
        404: {"description": "Approval request not found."},
    },
)
async def reject_approval(
    approval_id: str,
    decision: Optional[ApprovalDecisionRequest] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Reject a pending approval request."""
    comment = decision.comment if decision else None
    try:
        return await ApprovalService.reject_request(
            session=session,
            user_id=current_user.id,
            request_id=approval_id,
            comment=comment,
        )
    except ApprovalNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Approval request not found.",
        )
    except InvalidStateTransitionError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except LegacyActionTypeError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while rejecting the action.",
        )
