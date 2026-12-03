"""n8n Workflow Automation Agent Tool.

The `trigger_n8n_workflow` tool allows the AI agent to propose n8n workflow
executions. It does NOT execute workflows directly — it creates a PENDING
approval request that requires human authorization before the n8n webhook is
invoked. All workflow identifiers are resolved server-side from the n8n
allowlist; the LLM cannot supply arbitrary URLs, headers, or credentials.
"""

import json
import logging
from typing import Optional, Dict, Any
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash
from app.services.tools.base import BaseTool, ToolResult, ToolSecurityLevel
from app.core.config import get_settings

logger = logging.getLogger("ai_chief_of_staff.tools.n8n")


class TriggerN8NWorkflowArgs(BaseModel):
    """Arguments for the trigger_n8n_workflow agent tool."""

    workflow_id: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Identifier of the configured n8n workflow to trigger (e.g. daily_task_summary)",
    )
    input: Dict[str, Any] = Field(
        default_factory=dict,
        description="Structured input data to send to the n8n workflow",
    )
    reason: Optional[str] = Field(
        None,
        max_length=1000,
        description="Executive explanation of why this workflow is being proposed",
    )


class TriggerN8NWorkflowTool(BaseTool):
    """Propose triggering an n8n workflow behind human approval.

    Security level: GUARDED — creates a PENDING approval request, never
    executes the external action directly.
    """

    name = "trigger_n8n_workflow"
    description = (
        "Propose triggering a configured n8n automation workflow. "
        "Does not execute immediately — creates a pending approval request "
        "that requires human authorization before the workflow is triggered. "
        "Only workflows registered in the server-side n8n allowlist may be "
        "proposed. Provide the workflow_id and optional structured input data."
    )
    security_level = ToolSecurityLevel.GUARDED
    args_schema = TriggerN8NWorkflowArgs

    async def execute(
        self,
        session: AsyncSession,
        user_id: str,
        **kwargs: Any,
    ) -> ToolResult:
        workflow_id = kwargs["workflow_id"].strip()
        input_data = kwargs.get("input") or {}
        reason = kwargs.get("reason")

        settings = get_settings()

        # Validate workflow ID against the server-side allowlist.
        workflow = settings.n8n_workflows.get(workflow_id)
        if not workflow:
            return ToolResult(
                success=False,
                error="UNKNOWN_WORKFLOW",
                message=f"Workflow '{workflow_id}' is not in the n8n allowlist or does not exist.",
                data={"workflow_id": workflow_id},
            )

        if not workflow.enabled:
            return ToolResult(
                success=False,
                error="WORKFLOW_DISABLED",
                message=f"Workflow '{workflow_id}' is disabled and cannot be triggered.",
                data={"workflow_id": workflow_id},
            )

        # Validate payload size (bound to prevent abuse).
        payload_bytes = len(json.dumps({"workflow_id": workflow_id, "input": input_data, "reason": reason}).encode("utf-8"))
        max_payload_bytes = 65536  # 64 KiB limit for proposed payloads
        if payload_bytes > max_payload_bytes:
            return ToolResult(
                success=False,
                error="PAYLOAD_TOO_LARGE",
                message=f"Proposed payload exceeds {max_payload_bytes} bytes.",
                data={"workflow_id": workflow_id},
            )

        # Build the proposed payload for the approval request.
        # The n8n service will resolve the webhook URL server-side at execution time.
        proposed_payload = {
            "workflow_id": workflow_id,
            "workflow_name": workflow.name,
            "input": input_data,
            "reason": reason,
        }
        payload_hash = compute_canonical_payload_hash(proposed_payload)

        # Create PENDING ApprovalRequest (no external side effect executed).
        approval = ApprovalRequest(
            user_id=user_id,
            action_type="TRIGGER_N8N_WORKFLOW",
            summary=f"Trigger n8n workflow: {workflow.name}",
            proposed_payload=proposed_payload,
            payload_hash=payload_hash,
            status=ApprovalStatus.PENDING.value,
        )
        session.add(approval)
        await session.commit()
        await session.refresh(approval)

        logger.info(
            f"Created n8n workflow approval request {approval.id} ({workflow_id}) for user {user_id}"
        )

        return ToolResult(
            success=True,
            message=(
                f"Workflow proposal created: '{workflow.name}'. "
                f"Approval Request #{approval.id} is pending your authorization. "
                f"The workflow will not be triggered until you approve it."
            ),
            requires_approval=True,
            approval_id=approval.id,
            data={
                "approval_id": approval.id,
                "action_type": "TRIGGER_N8N_WORKFLOW",
                "workflow_id": workflow_id,
                "workflow_name": workflow.name,
                "status": "PENDING",
            },
        )
