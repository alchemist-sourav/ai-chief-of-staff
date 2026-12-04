"""Draft Email Tool.

Allows the AI agent to propose an email draft for user review and approval.
Creates a PENDING approval request with the draft content.
"""

import logging
from typing import Dict, Any, Optional
from pydantic import BaseModel, Field, EmailStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash
from app.models.email import EmailDraft
from app.services.tools.base import BaseTool, ToolResult, ToolSecurityLevel

logger = logging.getLogger("ai_chief_of_staff.tools.draft_email")


class DraftEmailArgs(BaseModel):
    """Arguments for the draft_email agent tool."""

    recipient: EmailStr = Field(
        ...,
        description="Email address of the recipient",
    )
    subject: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Email subject line",
    )
    body: str = Field(
        ...,
        min_length=1,
        description="Plain text email body",
    )
    body_html: Optional[str] = Field(
        None,
        description="Optional HTML email body",
    )
    thread_id: Optional[str] = Field(
        None,
        description="Optional Gmail thread ID for reply context",
    )
    email_id: Optional[str] = Field(
        None,
        description="Optional associated email ID from the user's inbox",
    )
    reason: Optional[str] = Field(
        None,
        max_length=1000,
        description="Why this draft is being proposed",
    )


class DraftEmailTool(BaseTool):
    """Propose an email draft for user review and approval.

    Security level: GUARDED — creates a PENDING approval request with the draft.
    The email is NOT sent until the user explicitly approves it.
    """

    name = "draft_email"
    description = (
        "Create an email draft for user review and approval. "
        "The draft is stored and an approval request is created. "
        "The email is NOT sent until the user explicitly approves it via the approval system. "
        "Supports both new emails and replies (with thread_id)."
    )
    security_level = ToolSecurityLevel.GUARDED
    args_schema = DraftEmailArgs

    async def execute(
        self,
        session: AsyncSession,
        user_id: str,
        **kwargs: Any,
    ) -> ToolResult:
        recipient = kwargs["recipient"]
        subject = kwargs["subject"].strip()
        body = kwargs["body"]
        body_html = kwargs.get("body_html")
        thread_id = kwargs.get("thread_id")
        email_id = kwargs.get("email_id")
        reason = kwargs.get("reason")

        # Validate required fields
        if not recipient:
            return ToolResult(
                success=False,
                error="INVALID_ARGUMENTS",
                message="Recipient email address is required.",
            )
        if not subject:
            return ToolResult(
                success=False,
                error="INVALID_ARGUMENTS",
                message="Email subject is required.",
            )
        if not body or not body.strip():
            return ToolResult(
                success=False,
                error="INVALID_ARGUMENTS",
                message="Email body is required.",
            )

        # Build the proposed payload for the approval request
        proposed_payload = {
            "action_type": "DRAFT_EMAIL",
            "recipient": recipient,
            "subject": subject,
            "body": body,
            "body_html": body_html,
            "thread_id": thread_id,
            "email_id": email_id,
        }
        payload_hash = compute_canonical_payload_hash(proposed_payload)

        # Create EmailDraft record
        draft = EmailDraft(
            user_id=user_id,
            recipient=recipient,
            subject=subject,
            body=body,
            body_html=body_html,
            thread_id=thread_id,
            status="draft",
        )
        session.add(draft)
        await session.flush()  # Get the draft ID

        # Create PENDING ApprovalRequest
        summary = f"Send email to {recipient}: {subject[:80]}"
        approval = ApprovalRequest(
            user_id=user_id,
            action_type="DRAFT_EMAIL",
            summary=summary,
            proposed_payload=proposed_payload,
            payload_hash=payload_hash,
            status=ApprovalStatus.PENDING.value,
        )
        session.add(approval)
        await session.flush()

        # Link draft to approval
        draft.approval_id = approval.id
        await session.commit()

        logger.info(f"Created email draft approval {approval.id} for user {user_id}")

        return ToolResult(
            success=True,
            message=(
                f"Email draft created for '{recipient}' with subject '{subject}'. "
                f"Approval Request #{approval.id} is pending your authorization. "
                f"The email will not be sent until you approve it."
            ),
            requires_approval=True,
            approval_id=approval.id,
            data={
                "approval_id": approval.id,
                "draft_id": draft.id,
                "action_type": "DRAFT_EMAIL",
                "recipient": recipient,
                "subject": subject,
                "status": "PENDING",
            },
        )


# Export for tool registry
__all__ = ["DraftEmailTool"]