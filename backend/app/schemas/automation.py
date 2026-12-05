"""Pydantic schemas for the n8n automation API."""

from typing import Optional, Dict, Any, List
from datetime import datetime
from pydantic import BaseModel, ConfigDict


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
