"""n8n Workflow Automation Integration Service.

Provides server-controlled status access for the n8n scheduled-automation
integration used by the AI Chief of Staff.

n8n schedules workflows (for example the Gmail Intelligence scheduler) and
calls back into the backend through the Gmail scheduled-analysis endpoint
(``/api/v1/gmail/analyze-scheduled``). The backend no longer exposes or owns
outbound workflow trigger execution; all protected action execution remains
exclusively controlled by the ApprovalService.

All workflow identifiers are resolved server-side from configuration; workflow
identifiers or webhook paths are never accepted from the AI model or the
frontend.
"""

import logging
from typing import Optional, Dict, Any, List

from app.core.config import get_settings, N8NWorkflowConfig

logger = logging.getLogger("ai_chief_of_staff.n8n_service")


class N8NError(Exception):
    """Base exception for n8n integration errors."""


class N8NConfigurationError(N8NError):
    """Raised when n8n configuration is invalid or missing."""


class N8NWorkflowNotFoundError(N8NError):
    """Raised when a workflow identifier is not in the allowlist."""


class N8NWorkflowDisabledError(N8NError):
    """Raised when a workflow exists but is disabled."""


class N8NService:
    """Service for reading n8n integration configuration and status."""

    def __init__(self, settings=None):
        self.settings = settings or get_settings()

    @property
    def is_enabled(self) -> bool:
        """Return True when n8n is enabled and has a base URL configured."""
        return self.settings.n8n_configured

    @property
    def workflows(self) -> Dict[str, N8NWorkflowConfig]:
        """Return the validated n8n workflow allowlist."""
        return self.settings.n8n_workflows

    def list_enabled_workflows(self) -> List[Dict[str, Any]]:
        """Return metadata for all enabled workflows (no secrets, no webhook paths).

        Safe to return to authenticated frontend users.
        """
        result = []
        for workflow_id, workflow in self.workflows.items():
            if workflow.enabled:
                result.append(
                    {
                        "id": workflow_id,
                        "name": workflow.name,
                        "description": workflow.description,
                        "parameters": workflow.parameters or {},
                    }
                )
        return result

    def get_workflow(self, workflow_id: str) -> Optional[N8NWorkflowConfig]:
        """Return workflow config by identifier, or None if not found."""
        return self.workflows.get(workflow_id)

    async def check_configuration(self) -> Dict[str, Any]:
        """Return n8n integration configuration status (no secrets exposed)."""
        return {
            "enabled": self.settings.N8N_ENABLED,
            "configured": self.is_enabled,
            "base_url_configured": bool(self.settings.N8N_BASE_URL.strip()),
            "auth_configured": bool(
                self.settings.N8N_WEBHOOK_AUTH_HEADER.strip()
                and self.settings.N8N_WEBHOOK_AUTH_VALUE.strip()
            ),
            "workflow_count": len(self.workflows),
            "enabled_workflow_count": len(
                [w for w in self.workflows.values() if w.enabled]
            ),
            "workflows": self.list_enabled_workflows(),
        }


n8n_service = N8NService()
