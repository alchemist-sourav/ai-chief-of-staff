"""n8n Workflow Automation API endpoints.

Provides authenticated endpoints for checking n8n integration status and
retrieving execution history. All endpoints enforce user isolation and use
the existing ApprovalRequest records as the audit source.

The legacy outbound workflow trigger endpoints and natural-language proposal
generation endpoints have been retired as part of the architecture
restoration phase.
"""

import logging
from typing import List
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_current_user
from app.models.user import User
from app.schemas.automation import (
    N8NStatusResponse,
    N8NWorkflowInfo,
    AutomationHistoryResponse,
)
from app.services.approval_service import ApprovalService
from app.services.n8n_service import N8NService

logger = logging.getLogger("ai_chief_of_staff.automations_api")

router = APIRouter(prefix="/automations", tags=["Automations (n8n)"])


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
