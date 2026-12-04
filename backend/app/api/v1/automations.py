"""n8n Workflow Automation API endpoints.

Provides authenticated endpoints for listing workflows, checking n8n
integration status, creating workflow execution proposals, and retrieving
execution history. All endpoints enforce user isolation and use the existing
ApprovalRequest records as the audit source.
"""

import json
import logging
import re
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, desc, func

from app.api.deps import get_db, get_current_user
from app.core.config import get_settings
from app.core.limiter import conditional_limiter
from app.models.user import User
from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash
from app.schemas.automation import (
    N8NStatusResponse,
    N8NWorkflowInfo,
    TriggerN8NWorkflowRequest,
    TriggerN8NWorkflowResponse,
    AutomationHistoryItem,
    AutomationHistoryResponse,
    GenerateProposalRequest,
    GenerateProposalResponse,
)
from app.services.approval_service import ApprovalService, ApprovalError
from app.services.n8n_service import (
    N8NService,
    N8NConfigurationError,
    N8NWorkflowNotFoundError,
    N8NWorkflowDisabledError,
)

logger = logging.getLogger("ai_chief_of_staff.automations_api")

router = APIRouter(prefix="/automations", tags=["Automations (n8n)"])
settings = get_settings()


def extract_from_natural_language(
    natural_instruction: str, workflow_config: Dict[str, Any]
) -> Dict[str, Any]:
    """Extract structured parameters from a natural language instruction
    using the workflow's parameter schema.

    Uses deterministic keyword-based extraction from the instruction text.
    Required fields that cannot be extracted are left absent so validation
    can report them as missing.

    Returns a dict of extracted parameters (may be incomplete if required
    fields are not found in the instruction).
    """
    # Get the workflow's parameter schema
    properties = workflow_config.get("parameters", {}).get("properties", {})
    required = workflow_config.get("parameters", {}).get("required", [])
    options = workflow_config.get("parameters", {}).get("options", {})

    # Normalize the instruction for matching
    instruction_lower = natural_instruction.lower()

    # Start with empty extracted params
    extracted: Dict[str, Any] = {}

    # Extract date fields
    date_patterns = [
        r"\b(\d{4})-(\d{2})-(\d{2})",
        r"\btoday\b",
        r"\btomorrow\b",
        r"\byesterday\b",
    ]
    for pattern in date_patterns:
        match = re.search(pattern, instruction_lower)
        if match:
            if match.group(0) in ("today", "tomorrow", "yesterday"):
                extracted["date"] = match.group(0)
            else:
                extracted["date"] = match.group(0)
            break  # Take first date found

    # Extract recipient/email fields
    email_keywords = ["email", "send to", "mailto", "recipient"]
    for kw in email_keywords:
        if kw in instruction_lower:
            # Try to find an email address after the keyword
            idx = instruction_lower.find(kw)
            after = instruction_idx_to_email(instruction_lower, idx)
            if after and "@" in after:
                extracted["recipient"] = after
                break

    # Extract subject - look for "subject" keyword or quoted text
    subject_keywords = ["subject", "title"]
    for kw in subject_keywords:
        if kw in instruction_lower:
            idx = instruction_lower.find(kw)
            # Look for quoted text after the keyword
            after = instruction_lower[idx:]
            # Try to find quoted text
            quoted_match = re.search(r'["\']([^"\']+)["\']', after)
            if quoted_match:
                extracted["subject"] = quoted_match.group(1)
                break
            # Fallback: try to find text after "subject" up to next keyword
            subject_match = re.search(rf'{re.escape(kw)}\s*[:\-]?\s*([^,.]+)', after)
            if subject_match:
                candidate = subject_match.group(1).strip()
                if candidate and len(candidate) > 3:
                    extracted["subject"] = candidate
                    break

    # Extract body - look for "body", "message", "content" keywords
    body_keywords = ["body", "message", "content"]
    for kw in body_keywords:
        if kw in instruction_lower:
            idx = instruction_lower.find(kw)
            after = instruction_lower[idx:]
            # Try to find quoted text
            quoted_match = re.search(r'["\']([^"\']+)["\']', after)
            if quoted_match:
                extracted["body"] = quoted_match.group(1)
                break
            # Fallback: text after keyword
            body_match = re.search(rf'{re.escape(kw)}\s*[:\-]?\s*([^,.]+)', after)
            if body_match:
                candidate = body_match.group(1).strip()
                if candidate and len(candidate) > 5:
                    extracted["body"] = candidate
                    break

    # Extract email type
    email_types = ["daily_summary", "weekly_digest", "monthly_report", "task_update"]
    for et in email_types:
        if et in instruction_lower:
            extracted["email_type"] = et
            break

    # Extract include fields (boolean flags)
    include_keywords = {
        "tasks": ["tasks", "task list"],
        "completed_tasks": ["completed tasks", "finished tasks", "done tasks"],
        "pending_tasks": ["pending tasks", "to-do", "todo"],
        "upcoming_deadlines": ["deadlines", "upcoming", "due dates"],
        "project_updates": ["project updates", "projects"],
        "important_reminders": ["reminders", "important"],
    }
    include_config = options.get("include", {}) if options else {}
    for field_name, keywords in include_keywords.items():
        if any(kw in instruction_lower for kw in keywords):
            extracted[f"include_{field_name}"] = True

    # Extract workflow-specific keywords
    workflow_name = workflow_config.get("name", "").lower()
    if workflow_name and workflow_name in instruction_lower:
        # workflow-specific extraction could go here
        pass

    # If we extracted nothing meaningful, return the raw instruction
    if not extracted:
        return {"original_instruction": natural_instruction}

    return extracted


def instruction_idx_to_email(instruction: str, idx: int) -> str:
    """Extract an email address from instruction text starting at idx."""
    rest = instruction[idx:]
    email_match = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", rest)
    if email_match:
        return email_match.group(0)
    return ""


def build_human_readable_summary(
    natural_instruction: str, extracted: Dict[str, Any], workflow_config: Dict[str, Any]
) -> str:
    """Build a human-readable summary for the approval proposal."""
    lines = [
        f"Workflow: {workflow_config.get('name', 'Unknown')}",
        f"Instruction: {natural_instruction[:120]}{'...' if len(natural_instruction) > 120 else ''}",
    ]

    # Add extracted parameters
    for key, value in extracted.items():
        # Skip internal keys
        if key.startswith("include_"):
            display_key = key.replace("include_", "").replace("_", " ").title()
            lines.append(f"  • {display_key}: {'Yes' if value else 'No'}")
        elif key == "date":
            lines.append(f"  • Date: {value}")
        elif key == "recipient":
            lines.append(f"  • Recipient: {value}")
        elif key == "email_type":
            lines.append(f"  • Email type: {value}")
        else:
            lines.append(f"  • {key}: {value}")

    return "\n".join(lines)


def validate_payload_fields(
    extracted: Dict[str, Any], workflow_config: Dict[str, Any]
) -> List[str]:
    """Validate that the extracted payload contains all required fields."""
    errors = []
    required = workflow_config.get("parameters", {}).get("required", [])

    for field in required:
        if field not in extracted:
            errors.append(f"Missing required field: {field}")

    return errors


# --- Endpoint: Generate proposal from natural language ---

@router.post(
    "/generate-proposal",
    summary="Generate structured payload from natural language instruction",
    description=(
        "Interpret a natural language instruction and generate a structured payload "
        "for an n8n workflow. Uses deterministic keyword extraction and the workflow's "
        "parameter schema to extract relevant parameters from the instruction."
    ),
    response_model=GenerateProposalResponse,
    responses={
        200: {"description": "Proposal generated successfully."},
        400: {"description": "Invalid workflow or instruction."},
        404: {"description": "Workflow not found or disabled."},
        422: {"description": "Validation error (missing required fields)."},
    },
)
async def generate_proposal(
    request_data: GenerateProposalRequest,
    current_user: User = Depends(get_current_user),
):
    """Generate a structured payload from a natural language instruction."""
    workflow_id = request_data.workflow_id
    natural_instruction = request_data.natural_instruction
    reason = request_data.reason or ""

    n8n_service = N8NService()

    # Validate workflow exists and is enabled
    workflow = n8n_service.get_workflow(workflow_id)
    if not workflow:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workflow '{workflow_id}' not found.",
        )
    if not workflow.enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workflow '{workflow_id}' is disabled.",
        )

    # Get optional raw workflow parameter schema from N8N_WORKFLOWS_JSON (dict keyed by workflow_id)
    workflows_json = getattr(settings, "N8N_WORKFLOWS_JSON", "{}")
    workflows_data: Any = {}
    if isinstance(workflows_json, str):
        try:
            workflows_data = json.loads(workflows_json)
        except (json.JSONDecodeError, TypeError):
            workflows_data = {}
    elif isinstance(workflows_json, (dict, list)):
        workflows_data = workflows_json

    workflow_config: Optional[Dict[str, Any]] = None
    if isinstance(workflows_data, dict):
        entry = workflows_data.get(workflow_id)
        if isinstance(entry, dict):
            workflow_config = entry
    elif isinstance(workflows_data, list):
        for w in workflows_data:
            if isinstance(w, dict) and (w.get("id") == workflow_id or w.get("name") == workflow_id):
                workflow_config = w
                break

    if not workflow_config:
        workflow_config = {
            "name": workflow.name,
            "description": workflow.description,
            "parameters": {},
        }

    # Merge explicit user-provided fields with deterministic extraction.
    # Explicit values win; they are never inferred from the connected Gmail identity.
    extracted = extract_from_natural_language(natural_instruction, workflow_config)
    extracted.update({
        key: value
        for key, value in (request_data.input or {}).items()
        if value is not None and value != ""
    })

    if not natural_instruction.strip() and not extracted:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter an instruction or provide the required workflow fields.",
        )

    # Validate required fields
    validation_errors = validate_payload_fields(extracted, workflow_config)
    if validation_errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="; ".join(validation_errors),
        )

    # Build human-readable summary
    summary = build_human_readable_summary(natural_instruction, extracted, workflow_config)

    # Compute payload hash for the approval request
    proposed_payload = {
        "workflow_id": workflow_id,
        "workflow_name": workflow_config.get("name", workflow.name),
        "input": extracted,
        "reason": reason or f"Natural language: {natural_instruction[:80]}",
    }
    payload_hash = compute_canonical_payload_hash(proposed_payload)

    return {
        "workflow_id": workflow_id,
        "workflow_name": workflow_config.get("name", workflow.name),
        "natural_instruction": natural_instruction,
        "structured_payload": extracted,
        "human_readable_summary": summary,
        "payload_hash": payload_hash,
    }


# --- Endpoint: Get n8n status ---

@router.get(
    "/status",
    summary="Get n8n integration status",
    description="Returns n8n enabled/configured state, workflow list, and configured flags.",
    response_model=N8NStatusResponse,
    responses={
        200: {"description": "n8n status returned successfully."},
    },
)
async def get_automations_status(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Get n8n integration status."""
    n8n_service = N8NService()
    return await n8n_service.check_configuration()


# --- Endpoint: List workflows ---

@router.get(
    "/workflows",
    summary="List enabled n8n workflows",
    description="Returns enabled workflows from the n8n allowlist.",
    response_model=List[N8NWorkflowInfo],
    responses={
        200: {"description": "Workflow list returned successfully."},
    },
)
async def list_automations_workflows(
    current_user: User = Depends(get_current_user),
):
    """List enabled n8n workflows."""
    n8n_service = N8NService()
    return n8n_service.list_enabled_workflows()


# --- Endpoint: Request workflow trigger ---

from pydantic import BaseModel

class WorkflowTriggerRequest(BaseModel):
    input: Optional[Dict[str, Any]] = None
    reason: Optional[str] = None


@router.post(
    "/workflows/{workflow_id}/request",
    summary="Create PENDING approval request to trigger a workflow",
    description="Creates a pending approval request that requires human authorization before the n8n webhook is sent. "
                "The workflow input and reason are validated against the workflow's schema.",
    response_model=TriggerN8NWorkflowResponse,
    responses={
        200: {"description": "Approval request created successfully."},
        404: {"description": "Workflow not found or disabled."},
    },
)
async def request_workflow_trigger(
    workflow_id: str,
    request_data: WorkflowTriggerRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Create a PENDING approval request to trigger an n8n workflow."""
    n8n_service = N8NService()

    # Validate workflow exists and is enabled
    workflow = n8n_service.get_workflow(workflow_id)
    if not workflow:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workflow '{workflow_id}' not found.",
        )
    if not workflow.enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workflow '{workflow_id}' is disabled.",
        )

    # Create approval request via approval service
    from app.services.approval_service import ApprovalService

    input_data = request_data.input or {}
    workflow_parameters = workflow.parameters or {}
    validation_errors = validate_payload_fields(input_data, {"parameters": workflow_parameters})
    if validation_errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="; ".join(validation_errors),
        )

    proposed_payload = {
        "workflow_id": workflow_id,
        "workflow_name": workflow.name,
        "input": input_data,
        "reason": request_data.reason or f"Trigger workflow: {workflow.name}",
    }
    payload_hash = compute_canonical_payload_hash(proposed_payload)

    approval = ApprovalRequest(
        user_id=current_user.id,
        action_type="TRIGGER_N8N_WORKFLOW",
        summary=f"Trigger n8n workflow: {workflow.name}",
        proposed_payload=proposed_payload,
        payload_hash=payload_hash,
        status="PENDING",
    )
    session.add(approval)
    await session.commit()
    await session.refresh(approval)

    return {
        "request_id": approval.id,
        "action_type": approval.action_type,
        "summary": approval.summary,
        "status": approval.status,
        "workflow_id": workflow_id,
        "workflow_name": workflow.name,
        "created_at": approval.created_at,
    }


# --- Endpoint: Get execution history ---

@router.get(
    "/history",
    summary="Get paginated automation execution history",
    description="Returns paginated execution history. User-isolated: each user sees only their own records.",
    response_model=AutomationHistoryResponse,
    responses={
        200: {"description": "History returned successfully."},
    },
)
async def get_automations_history(
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Get paginated automation execution history (user-isolated)."""
    from app.services.approval_service import ApprovalService

    items, total = await ApprovalService.get_history(
        session=session,
        user_id=current_user.id,
        page=page,
        page_size=page_size,
    )
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
    }