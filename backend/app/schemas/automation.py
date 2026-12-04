"""Pydantic schemas for the n8n automation API."""

from typing import Optional, Dict, Any, List
from datetime import datetime
from pydantic import BaseModel, Field, ConfigDict


class N8NWorkflowInfo(BaseModel):
    """Public workflow metadata (no secrets, no webhook paths)."""

    id: str
    name: str
    description: str
    parameters: Optional[Dict[str, Any]] = None


class N8NStatusResponse(BaseModel):
    """n8n integration configuration status."""

    enabled: bool
    configured: bool
    base_url_configured: bool
    auth_configured: bool
    workflow_count: int
    enabled_workflow_count: int
    workflows: List[N8NWorkflowInfo]


class TriggerN8NWorkflowRequest(BaseModel):
    """Request to propose triggering an n8n workflow."""

    input: Optional[Dict[str, Any]] = Field(
        default_factory=dict,
        description="Structured input data to send to the n8n workflow",
    )
    reason: Optional[str] = Field(
        None,
        max_length=1000,
        description="Executive explanation of why this workflow is being proposed",
    )


class TriggerN8NWorkflowResponse(BaseModel):
    """Response after creating a workflow execution proposal."""

    request_id: str
    action_type: str
    summary: str
    status: str
    workflow_id: str
    workflow_name: str
    created_at: datetime


class AutomationHistoryItem(BaseModel):
    """A single automation execution history entry from approval records."""

    request_id: str
    workflow_id: str
    workflow_name: str
    status: str
    execution_status: Optional[str] = None
    created_at: datetime
    executed_at: Optional[datetime] = None
    summary: str
    result_data: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class AutomationHistoryResponse(BaseModel):
    """Paginated automation execution history."""

    items: List[AutomationHistoryItem]
    total: int
    page: int
    page_size: int


class GenerateProposalRequest(BaseModel):
    """Request body for generating a structured payload from natural language."""

    workflow_id: str = Field(..., min_length=1, max_length=100)
    natural_instruction: str = Field(default="", max_length=5000)
    input: Dict[str, Any] = Field(default_factory=dict)
    reason: Optional[str] = Field(None, max_length=1000)


class GenerateProposalResponse(BaseModel):
    """Structured workflow payload generated from a natural language instruction."""

    workflow_id: str
    workflow_name: str
    natural_instruction: str
    structured_payload: Dict[str, Any]
    human_readable_summary: str
    payload_hash: str
