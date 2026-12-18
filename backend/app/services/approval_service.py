from __future__ import annotations
import logging
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any, Set
from googleapiclient.errors import HttpError
from sqlalchemy import select, func, and_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash
from app.models.task import Task
from app.schemas.approval import ApprovalExecutionResult
from app.services.task_service import TaskService
from app.services.gmail_service import GmailSendOutcomeUnknownError, GmailService

logger = logging.getLogger("ai_chief_of_staff.approval_service")

# Explicit whitelist of permitted action types
ALLOWED_ACTION_TYPES: Set[str] = {
    "DELETE_TASK",
    "PROPOSE_EXTERNAL_ACTION",
    "SEND_EMAIL",
    "DRAFT_EMAIL",
    "SCHEDULE_EVENT",
    "EXTERNAL_API_CALL",
}

# Action types that were removed from the system. Historical approval rows may
# still reference them; those records are retained for audit only and must
# never be approved, rejected, recovered, retried, or executed.
RETIRED_ACTION_TYPES: Set[str] = {
    "TRIGGER_N8N_WORKFLOW",
}


def is_retired_action_type(action_type: Optional[str]) -> bool:
    """Return True when an approval action type has been retired from the system."""
    if not action_type:
        return False
    return action_type.strip().upper() in RETIRED_ACTION_TYPES


class ApprovalError(Exception):
    """Base exception for approval operations."""
    pass


class ApprovalNotFoundError(ApprovalError):
    """Raised when an approval request is not found or does not belong to the user."""
    pass


class InvalidStateTransitionError(ApprovalError):
    """Raised when an invalid state transition is attempted."""
    pass


class PayloadTamperedError(ApprovalError):
    """Raised when the stored payload does not match its cryptographic hash."""
    pass


class LegacyActionTypeError(ApprovalError):
    """Raised when an operation is attempted on a retired/legacy action type."""
    pass


class AmbiguousSendOutcomeError(ApprovalError):
    """Raised when an email send may have succeeded but cannot be confirmed.

    The approval stays in EXECUTING and must be reconciled through the recovery
    path. Callers must never retry the send automatically.
    """

    pass


def _is_ambiguous_send_exception(exc: Exception) -> bool:
    """Return True when an email send exception leaves delivery unconfirmed."""
    if isinstance(exc, GmailSendOutcomeUnknownError):
        return True
    if isinstance(exc, HttpError):
        status_code = getattr(exc.resp, "status", None)
        return status_code is None or status_code >= 500 or status_code == 408
    return isinstance(exc, (TimeoutError, ConnectionError, OSError))


class ApprovalService:
    """Service managing the secure lifecycle and execution of human-in-the-loop approvals."""

    @staticmethod
    async def create_request(
        session: AsyncSession,
        user_id: str,
        action_type: str,
        summary: str,
        proposed_payload: Dict[str, Any],
    ) -> ApprovalRequest:
        """Create a new PENDING approval request with canonical payload hashing."""
        action_type_clean = action_type.strip().upper()
        if action_type_clean not in ALLOWED_ACTION_TYPES:
            raise ApprovalError(f"Action type '{action_type_clean}' is not in the approved whitelist.")

        payload_hash = compute_canonical_payload_hash(proposed_payload)

        approval = ApprovalRequest(
            user_id=user_id,
            action_type=action_type_clean,
            summary=summary.strip(),
            proposed_payload=proposed_payload,
            payload_hash=payload_hash,
            status=ApprovalStatus.PENDING.value,
        )
        session.add(approval)
        await session.commit()
        await session.refresh(approval)

        logger.info(f"Created approval request {approval.id} ({action_type_clean}) for user {user_id}")
        return approval

    @staticmethod
    async def get_request(
        session: AsyncSession,
        user_id: str,
        request_id: str,
    ) -> Optional[ApprovalRequest]:
        """Fetch approval request strictly isolated by user_id."""
        query = select(ApprovalRequest).where(
            and_(ApprovalRequest.id == request_id, ApprovalRequest.user_id == user_id)
        )
        result = await session.execute(query)
        return result.scalars().first()

    @staticmethod
    async def list_requests(
        session: AsyncSession,
        user_id: str,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> List[ApprovalRequest]:
        """List approval requests for a user, optionally filtered by status."""
        filters = [ApprovalRequest.user_id == user_id]
        if status:
            filters.append(ApprovalRequest.status == status.upper())

        query = (
            select(ApprovalRequest)
            .where(and_(*filters))
            .order_by(ApprovalRequest.created_at.desc())
            .limit(limit)
        )
        result = await session.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def approve_request(
        session: AsyncSession,
        user_id: str,
        request_id: str,
        comment: Optional[str] = None,
    ) -> ApprovalRequest:
        """Transition request: PENDING -> APPROVED.
        
        Rejects invalid transitions and raises safe not-found if unauthorized.
        """
        approval = await ApprovalService.get_request(session, user_id, request_id)
        if not approval:
            raise ApprovalNotFoundError(f"Approval request '{request_id}' not found.")

        if is_retired_action_type(approval.action_type):
            raise LegacyActionTypeError(
                f"Action type '{approval.action_type}' has been retired and cannot be approved."
            )

        if approval.status != ApprovalStatus.PENDING.value:
            raise InvalidStateTransitionError(
                f"Cannot approve request '{request_id}' in '{approval.status}' status. Must be 'PENDING'."
            )

        approval.status = ApprovalStatus.APPROVED.value
        approval.resolved_at = datetime.now(timezone.utc)
        if comment:
            approval.user_comment = comment

        await session.commit()
        await session.refresh(approval)
        logger.info(f"Approval request {request_id} transitioned to APPROVED by user {user_id}")
        return approval

    @staticmethod
    async def reject_request(
        session: AsyncSession,
        user_id: str,
        request_id: str,
        comment: Optional[str] = None,
    ) -> ApprovalRequest:
        """Transition request: PENDING -> REJECTED."""
        approval = await ApprovalService.get_request(session, user_id, request_id)
        if not approval:
            raise ApprovalNotFoundError(f"Approval request '{request_id}' not found.")

        if is_retired_action_type(approval.action_type):
            raise LegacyActionTypeError(
                f"Action type '{approval.action_type}' has been retired and cannot be rejected."
            )

        if approval.status != ApprovalStatus.PENDING.value:
            raise InvalidStateTransitionError(
                f"Cannot reject request '{request_id}' in '{approval.status}' status. Must be 'PENDING'."
            )

        approval.status = ApprovalStatus.REJECTED.value
        approval.resolved_at = datetime.now(timezone.utc)
        if comment:
            approval.user_comment = comment

        await session.commit()
        await session.refresh(approval)
        logger.info(f"Approval request {request_id} transitioned to REJECTED by user {user_id}")
        return approval

    @staticmethod
    async def execute_approved_action(
        session: AsyncSession,
        user_id: str,
        request_id: str,
    ) -> ApprovalExecutionResult:
        """Execute an approved action through the state machine: APPROVED -> EXECUTING -> EXECUTED (or FAILED).
        
        Guarantees:
        1. User ownership is enforced.
        2. Status must be APPROVED.
        3. Canonical payload hash is verified against stored hash before executing.
        4. State is locked to EXECUTING during execution to prevent race conditions.
        5. Handlers are strictly mapped from an explicit allowlist (no arbitrary code execution).
        6. If operation fails, state transitions to FAILED (never marked EXECUTED).
        """
        # Lock the approval row while claiming execution. On PostgreSQL this
        # serializes concurrent send requests: the second request observes the
        # first request's EXECUTING/EXECUTED state after the lock is released.
        claim_query = (
            select(ApprovalRequest)
            .where(
                and_(
                    ApprovalRequest.id == request_id,
                    ApprovalRequest.user_id == user_id,
                )
            )
            .with_for_update()
        )
        claim_result = await session.execute(claim_query)
        approval = claim_result.scalars().first()
        if not approval:
            raise ApprovalNotFoundError(f"Approval request '{request_id}' not found.")

        # Retired action types can never be executed, regardless of status.
        if is_retired_action_type(approval.action_type):
            raise LegacyActionTypeError(
                f"Action type '{approval.action_type}' has been retired and cannot be executed."
            )

        # State transition validation
        if approval.status == ApprovalStatus.EXECUTED.value:
            raise InvalidStateTransitionError(f"Approval request '{request_id}' has already been executed.")
        elif approval.status == ApprovalStatus.REJECTED.value:
            raise InvalidStateTransitionError(f"Cannot execute rejected approval request '{request_id}'.")
        elif approval.status == ApprovalStatus.FAILED.value:
            raise InvalidStateTransitionError(f"Cannot execute failed approval request '{request_id}'.")
        elif approval.status == ApprovalStatus.EXECUTING.value:
            raise InvalidStateTransitionError(f"Approval request '{request_id}' is already executing.")
        elif approval.status != ApprovalStatus.APPROVED.value:
            raise InvalidStateTransitionError(
                f"Approval request '{request_id}' must be in 'APPROVED' status to execute (current: '{approval.status}')."
            )

        # 1. Cryptographic payload tamper verification
        computed_hash = compute_canonical_payload_hash(approval.proposed_payload)
        if computed_hash != approval.payload_hash:
            logger.critical(
                f"TAMPER DETECTED on approval {request_id}! "
                f"Expected hash {approval.payload_hash}, computed {computed_hash}"
            )
            approval.status = ApprovalStatus.FAILED.value
            approval.error_message = "Cryptographic tamper detected: proposed payload does not match original signature."
            approval.executed_at = datetime.now(timezone.utc)
            await session.commit()
            raise PayloadTamperedError(approval.error_message)

        # 2. Atomically claim execution: only one request may transition
        # APPROVED -> EXECUTING. The conditional UPDATE is the cross-database
        # idempotency guard; row locks above add protection on PostgreSQL.
        claim = await session.execute(
            update(ApprovalRequest)
            .where(
                and_(
                    ApprovalRequest.id == request_id,
                    ApprovalRequest.user_id == user_id,
                    ApprovalRequest.status == ApprovalStatus.APPROVED.value,
                )
            )
            .values(status=ApprovalStatus.EXECUTING.value)
        )
        if claim.rowcount != 1:
            await session.rollback()
            raise InvalidStateTransitionError(
                f"Approval request '{request_id}' was already claimed or is no longer approved."
            )
        await session.commit()
        await session.refresh(approval)

        # 3. Dispatch to explicit action handler
        handler_succeeded = False
        result_status = None
        try:
            if approval.action_type == "DELETE_TASK":
                result = await ApprovalService._handle_delete_task(session, user_id, approval)
            elif approval.action_type == "SEND_EMAIL":
                result = await ApprovalService._handle_send_email(session, user_id, approval)
            elif approval.action_type == "DRAFT_EMAIL":
                result = await ApprovalService._handle_create_draft(session, user_id, approval)
            elif approval.action_type in ["PROPOSE_EXTERNAL_ACTION", "SCHEDULE_EVENT", "EXTERNAL_API_CALL"]:
                result = await ApprovalService._handle_external_action(session, user_id, approval)
            else:
                raise ApprovalError(f"Unsupported action type: {approval.action_type}")

            handler_succeeded = True

            # 4. Success transition: EXECUTING -> EXECUTED
            # Determine outcome from the handler result before committing a
            # success state. A confirmed FAILED execution (e.g., n8n webhook
            # rejected with HTTP 404) must never be marked EXECUTED.
            if isinstance(result, dict):
                result_status = str(result.get("status") or "").upper()

            if result_status == ApprovalStatus.FAILED.value:
                # Execution confirmed failed: transition EXECUTING -> FAILED.
                approval.status = ApprovalStatus.FAILED.value
                approval.executed_at = datetime.now(timezone.utc)
                approval.execution_result = result
                approval.error_message = (
                    result.get("message")
                    or result.get("error_message")
                    or "Action execution failed."
                )
                await session.commit()
                await session.refresh(approval)

                logger.warning(
                    f"Approval request {request_id} executed with failure status '{result_status}'."
                )
                return ApprovalExecutionResult(
                    request_id=approval.id,
                    action_type=approval.action_type,
                    status=ApprovalStatus.FAILED,
                    executed_at=approval.executed_at,
                    result_data=result,
                    error_message=approval.error_message,
                )

            approval.status = ApprovalStatus.EXECUTED.value
            approval.executed_at = datetime.now(timezone.utc)
            approval.execution_result = result
            approval.error_message = None
            await session.commit()
            await session.refresh(approval)

            logger.info(f"Approval request {request_id} executed successfully.")
            return ApprovalExecutionResult(
                request_id=approval.id,
                action_type=approval.action_type,
                status=ApprovalStatus.EXECUTED,
                executed_at=approval.executed_at,
                result_data=result,
                error_message=None,
            )

        except Exception as e:
            # A send that may already have reached Gmail must not be labelled a
            # confirmed failure, and it must not be retried. Leave the approval
            # in EXECUTING so the recovery path can reconcile it safely.
            send_outcome_unknown = approval.action_type == "SEND_EMAIL" and (
                _is_ambiguous_send_exception(e)
                or (handler_succeeded and result_status != ApprovalStatus.FAILED.value)
            )
            if send_outcome_unknown:
                logger.error(
                    f"Ambiguous SEND_EMAIL outcome for approval request {request_id}: {e}"
                )
                await session.rollback()
                raise AmbiguousSendOutcomeError(
                    "Email send outcome is unknown; the operation was not retried."
                ) from e

            # 5. Failure transition: EXECUTING -> FAILED
            logger.error(f"Execution failed for approval request {request_id}: {e}")
            approval.status = ApprovalStatus.FAILED.value
            approval.executed_at = datetime.now(timezone.utc)
            approval.error_message = str(e)
            approval.execution_result = {"error": str(e)}
            await session.commit()
            await session.refresh(approval)

            return ApprovalExecutionResult(
                request_id=approval.id,
                action_type=approval.action_type,
                status=ApprovalStatus.FAILED,
                executed_at=approval.executed_at,
                error_message=str(e),
            )

    @staticmethod
    async def _handle_delete_task(
        session: AsyncSession,
        user_id: str,
        approval: ApprovalRequest,
    ) -> Dict[str, Any]:
        """Guarded handler for DELETE_TASK."""
        task_id = approval.proposed_payload.get("task_id")
        if not task_id:
            raise ValueError("Approval payload missing required 'task_id'.")

        task = await TaskService.get_task_by_id(session, user_id, task_id)
        if not task:
            raise ValueError(f"Task '{task_id}' not found or does not belong to you.")

        task_title = task.title
        deleted = await TaskService.delete_task(session, user_id, task_id)
        if not deleted:
            raise RuntimeError(f"Failed to delete task '{task_id}'.")

        return {
            "deleted_task_id": task_id,
            "title": task_title,
            "deleted_at": datetime.now(timezone.utc).isoformat(),
        }

    @staticmethod
    async def _handle_send_email(
        session: AsyncSession,
        user_id: str,
        approval: ApprovalRequest,
    ) -> Dict[str, Any]:
        """Guarded handler for SEND_EMAIL.

        Sends an email via the Gmail API using the user's stored credentials.
        Validates recipient, subject, and body before sending.
        """
        # Agent-created approvals wrap email fields in "parameters"; older
        # requests store them directly at the top level.
        proposed_payload = approval.proposed_payload or {}
        parameters = proposed_payload.get("parameters")
        if not isinstance(parameters, dict):
            parameters = proposed_payload

        # Support both 'to' (preferred) and 'recipient' (legacy) for recipient field
        recipient = parameters.get("to") or parameters.get("recipient")
        subject = parameters.get("subject")
        body = parameters.get("body")
        body_html = parameters.get("body_html")

        if not recipient:
            raise ValueError("Email payload missing required 'to' (or 'recipient').")
        if not subject:
            raise ValueError("Email payload missing required 'subject'.")
        if not body:
            raise ValueError("Email payload missing required 'body'.")

        # Basic email validation
        if "@" not in recipient or "." not in recipient.split("@")[-1]:
            raise ValueError(f"Invalid recipient email address: {recipient}")

        if not subject.strip():
            raise ValueError("Email subject cannot be empty.")

        if not body.strip():
            raise ValueError("Email body cannot be empty.")

        # Create GmailService instance for the user, reusing the request's
        # database session so credentials are read from the same database that
        # the Gmail status endpoint and the approval record live in.
        gmail_service = GmailService(user_id, session=session)

        try:
            # Send the email using the user's Gmail credentials
            send_result = await gmail_service.send_email(
                recipient=recipient,
                subject=subject,
                body=body,
                body_html=body_html,
                approval_id=approval.id,  # Pass approval ID for verification
            )

            logger.info(f"Email sent successfully for approval {approval.id} to {recipient}")

            return {
                "sent": True,
                "message_id": send_result.get("id"),
                "thread_id": send_result.get("thread_id"),
                "recipient": recipient,
                "subject": subject,
                "sent_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            # Re-raise the exception to be caught by the caller's exception handler
            # which will transition the approval to FAILED state
            logger.error(f"Failed to send email for approval {approval.id}: {e}")
            raise

    @staticmethod
    async def _handle_create_draft(
        session: AsyncSession,
        user_id: str,
        approval: ApprovalRequest,
    ) -> Dict[str, Any]:
        """Guarded handler for DRAFT_EMAIL.
        
        Creates an email draft for user review. The actual sending is deferred
        until the user explicitly approves the draft through a separate SEND_EMAIL
        approval request. This handler finalizes the draft and links it to the
        approval record.
        """
        proposed_payload = approval.proposed_payload or {}
        parameters = proposed_payload.get("parameters")
        if not isinstance(parameters, dict):
            parameters = proposed_payload

        # Extract draft details from payload
        recipient = parameters.get("recipient") or parameters.get("to")
        subject = parameters.get("subject")
        body = parameters.get("body")
        body_html = parameters.get("body_html")
        thread_id = parameters.get("thread_id")
        email_id = parameters.get("email_id")

        if not recipient:
            raise ValueError("Draft payload missing required 'recipient'.")
        if not subject:
            raise ValueError("Draft payload missing required 'subject'.")
        if not body:
            raise ValueError("Draft payload missing required 'body'.")

        # Basic email validation
        if "@" not in recipient or "." not in recipient.split("@")[-1]:
            raise ValueError(f"Invalid recipient email address: {recipient}")
        if not subject.strip():
            raise ValueError("Email subject cannot be empty.")
        if not body.strip():
            raise ValueError("Email body cannot be empty.")

        from sqlalchemy import or_, select

        from app.models.email import Email, EmailDraft

        draft = (
            await session.execute(
                select(EmailDraft).where(
                    or_(
                        EmailDraft.approval_id == approval.id,
                        EmailDraft.id == approval.id,
                    )
                )
            )
        ).scalars().first()

        if draft and draft.user_id != user_id:
            raise ValueError("Draft does not belong to this user.")

        if draft is None:
            draft = EmailDraft(
                user_id=user_id,
                approval_id=approval.id,
                recipient=recipient,
                subject=subject,
                body=body,
                body_html=body_html,
                thread_id=thread_id,
                status="approved",
            )
            session.add(draft)
        else:
            draft.recipient = recipient
            draft.subject = subject
            draft.body = body
            draft.body_html = body_html
            if thread_id is not None:
                draft.thread_id = thread_id
            draft.status = "approved"
            draft.approval_id = approval.id

        if email_id:
            source_email = await session.get(Email, email_id)
            if not source_email or source_email.user_id != user_id:
                raise ValueError("Associated email not found or does not belong to you.")
            draft.email_id = email_id

        await session.commit()
        await session.refresh(draft)

        logger.info(f"Email draft {draft.id} approved for approval {approval.id}")

        return {
            "draft_created": True,
            "draft_id": draft.id,
            "recipient": recipient,
            "subject": subject,
            "message": "Email draft approved and ready for sending. Use the send approval to send it.",
        }

    @staticmethod
    async def _handle_external_action(
        session: AsyncSession,
        user_id: str,
        approval: ApprovalRequest,
    ) -> Dict[str, Any]:
        """Guarded handler for external action proposals.
        
        Records authorization without performing live external network side-effects.
        """
        return {
            "authorized": True,
            "action_type": approval.action_type,
            "summary": approval.summary,
            "external_integration": "deferred_milestone_3",
            "message": "Action proposal approved and authorized. Live external integration is deferred to Milestone 3.",
            "authorized_at": datetime.now(timezone.utc).isoformat(),
        }

    @staticmethod
    async def get_history(
        session: AsyncSession,
        user_id: str,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[List[AutomationHistoryItem], int]:
        """Get paginated execution history for a specific user.

        Returns a tuple of (items, total) where items is a list of
        AutomationHistoryItem and total is the total count of records.
        """
        from app.models.approval import ApprovalRequest
        from app.schemas.automation import AutomationHistoryItem

        # Query approval requests for this user, ordered by created_at desc
        count_query = select(func.count()).select_from(ApprovalRequest).where(
            ApprovalRequest.user_id == user_id
        )
        total = await session.scalar(count_query)

        # Paginated query
        offset = (page - 1) * page_size
        items_query = (
            select(ApprovalRequest)
            .where(ApprovalRequest.user_id == user_id)
            .order_by(ApprovalRequest.created_at.desc())
            .offset(offset)
            .limit(page_size)
        )
        result = await session.execute(items_query)
        items = result.scalars().all()

        # Convert to AutomationHistoryItem schema
        history_items = []
        for approval in items:
            history_items.append(
                AutomationHistoryItem(
                    request_id=approval.id,
                    workflow_id=approval.proposed_payload.get("workflow_id", "") if approval.proposed_payload else "",
                    workflow_name=approval.proposed_payload.get("workflow_name", "") if approval.proposed_payload else "",
                    status=approval.status,
                    execution_status=approval.execution_result.get("status") if approval.execution_result else None,
                    created_at=str(approval.created_at) if approval.created_at else "",
                    executed_at=(
                        str(approval.execution_result.get("executed_at")) if approval and approval.execution_result and approval.execution_result.get("executed_at") else None
                    ),
                    summary=approval.summary,
                    result_data=approval.execution_result.get("data") if approval and approval.execution_result and approval.execution_result.get("data") else None,
                    error_message=approval.error_message,
                )
            )

        return history_items, total
