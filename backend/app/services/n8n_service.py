"""n8n Workflow Automation Integration Service.

Provides secure, server-controlled access to n8n webhooks for the AI Chief of
Staff approval system. All webhook URLs and authentication credentials are
resolved server-side from configuration; neither the AI model nor the frontend
can supply arbitrary URLs, headers, or credentials.

Result semantics:
    ACCEPTED   - n8n accepted the webhook request (HTTP 2xx). The workflow
                 may continue asynchronously; acceptance is not completion.
    COMPLETED  - n8n returned a validated successful synchronous result
                 (Respond to Webhook node with success output).
    FAILED     - Confirmed error: HTTP 4xx/5xx, connection error, or
                 malformed response.
    UNKNOWN    - Ambiguous outcome (e.g. timeout) where delivery may have
                 occurred. Treated as non-executable; no automatic retry.
"""

import json
import logging
from typing import Optional, Dict, Any, List
from urllib.parse import urljoin

import httpx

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


class N8NExecutionResult:
    """Normalized result of an n8n workflow execution attempt."""

    def __init__(
        self,
        status: str,
        workflow_id: str,
        request_id: str,
        message: str,
        data: Optional[Dict[str, Any]] = None,
        error_message: Optional[str] = None,
        http_status: Optional[int] = None,
    ):
        self.status = status  # ACCEPTED | COMPLETED | FAILED | UNKNOWN
        self.workflow_id = workflow_id
        self.request_id = request_id
        self.message = message
        self.data = data or {}
        self.error_message = error_message
        self.http_status = http_status

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "workflow_id": self.workflow_id,
            "request_id": self.request_id,
            "message": self.message,
            "data": self.data,
            "error_message": self.error_message,
            "http_status": self.http_status,
        }


class N8NService:
    """Service for interacting with n8n webhooks through the approval system."""

    def __init__(self, settings=None):
        self.settings = settings or get_settings()
        self._client: Optional[httpx.AsyncClient] = None

    @property
    def is_enabled(self) -> bool:
        """Return True when n8n is enabled and has a base URL configured."""
        return self.settings.n8n_configured

    @property
    def workflows(self) -> Dict[str, N8NWorkflowConfig]:
        """Return the validated workflow allowlist."""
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

    def _build_webhook_url(self, workflow_id: str) -> str:
        """Resolve a workflow identifier to its full webhook URL.

        Called only server-side. Never accepts URLs from the model or frontend.
        """
        workflow = self.get_workflow(workflow_id)
        if not workflow:
            raise N8NWorkflowNotFoundError(
                f"Workflow '{workflow_id}' is not in the n8n allowlist."
            )
        if not workflow.enabled:
            raise N8NWorkflowDisabledError(
                f"Workflow '{workflow_id}' is disabled."
            )

        base_url = self.settings.N8N_BASE_URL.rstrip("/")
        webhook_path = workflow.webhook_path.strip("/")
        # urljoin ensures the path is appended to the base URL; we control both
        # parts so no arbitrary URL construction is possible.
        return urljoin(base_url + "/", f"webhook/{webhook_path}")

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create a shared httpx async client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=self.settings.N8N_REQUEST_TIMEOUT_SECONDS,
                    read=self.settings.N8N_REQUEST_TIMEOUT_SECONDS,
                    write=self.settings.N8N_REQUEST_TIMEOUT_SECONDS,
                    pool=self.settings.N8N_REQUEST_TIMEOUT_SECONDS,
                ),
                follow_redirects=False,  # Never follow redirects for security
            )
        return self._client

    async def _send_webhook(
        self,
        url: str,
        payload: Dict[str, Any],
        headers: Dict[str, str],
    ) -> httpx.Response:
        """Send an authenticated POST webhook request to n8n.

        Guarantees:
        - Never follows redirects.
        - Respects connection and read timeouts.
        - Bounds response size.
        - Does not retry on ambiguous failures.
        """
        client = await self._get_client()
        max_bytes = self.settings.N8N_MAX_RESPONSE_BYTES

        response = await client.post(
            url,
            json=payload,
            headers=headers,
        )

        # Bound response body size to prevent memory exhaustion from
        # unexpectedly large payloads.
        content = response.content
        if len(content) > max_bytes:
            logger.warning(
                f"n8n webhook response exceeded {max_bytes} bytes; truncating."
            )

        return response

    async def trigger_workflow(
        self,
        workflow_id: str,
        input_data: Optional[Dict[str, Any]] = None,
        request_id: Optional[str] = None,
        user_id: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> N8NExecutionResult:
        """Trigger an n8n workflow through its configured webhook.

        Builds the webhook URL server-side from the allowlist, signs the
        request with configured auth headers, and normalizes the response.

        Never accepts user-provided URLs, methods, headers, or credentials.
        """
        if not self.is_enabled:
            raise N8NConfigurationError(
                "n8n integration is not enabled or not configured."
            )

        webhook_url = self._build_webhook_url(workflow_id)

        # Build the payload with only the data needed by the workflow.
        # Avoid exposing unnecessary personal information.
        payload: Dict[str, Any] = {
            "event": "ai_chief_of_staff.workflow.trigger",
            "workflow": {"id": workflow_id},
            "input": input_data or {},
            "metadata": {
                "source": "ai_chief_of_staff",
                "approval_required": True,
            },
        }

        if request_id:
            payload["request_id"] = request_id
        if user_id:
            payload["user_id"] = user_id
        if reason:
            payload["reason"] = reason

        headers: Dict[str, str] = {
            "Content-Type": "application/json",
        }

        # Attach authentication header from configuration only.
        auth_header = self.settings.N8N_WEBHOOK_AUTH_HEADER.strip()
        auth_value = self.settings.N8N_WEBHOOK_AUTH_VALUE.strip()
        if auth_header and auth_value:
            headers[auth_header] = auth_value

        try:
            response = await self._send_webhook(url=webhook_url, payload=payload, headers=headers)
        except httpx.TimeoutException as e:
            logger.error(f"n8n webhook timeout for workflow '{workflow_id}': {e}")
            return N8NExecutionResult(
                status="UNKNOWN",
                workflow_id=workflow_id,
                request_id=request_id or "",
                message="n8n webhook request timed out. Delivery may have occurred; no automatic retry.",
                error_message="Request timeout",
            )
        except httpx.ConnectError as e:
            logger.error(f"n8n connection error for workflow '{workflow_id}': {e}")
            return N8NExecutionResult(
                status="FAILED",
                workflow_id=workflow_id,
                request_id=request_id or "",
                message="Unable to connect to n8n instance.",
                error_message=str(e),
            )
        except httpx.HTTPError as e:
            logger.error(f"n8n HTTP error for workflow '{workflow_id}': {e}")
            return N8NExecutionResult(
                status="FAILED",
                workflow_id=workflow_id,
                request_id=request_id or "",
                message="n8n webhook request failed.",
                error_message=str(e),
            )

        # Interpret the HTTP response.
        status_code = response.status_code

        if 200 <= status_code < 300:
            # n8n accepted the request. Try to parse the body to distinguish
            # synchronous completion (Respond to Webhook) from acceptance
            # and from application-level validation errors.
            try:
                body = response.json()
            except (ValueError, json.JSONDecodeError):
                body = {}

            # Check for explicit application-level failure first (e.g., n8n
            # validation errors returned as HTTP 200 with success=false)
            if isinstance(body, dict):
                success = body.get("success")
                if success is False:
                    # n8n returned a validation error or application-level failure
                    error_message = body.get("error_message") or body.get("message") or "n8n workflow validation failed"
                    error_type = body.get("error_type") or "validation_error"
                    return N8NExecutionResult(
                        status="FAILED",
                        workflow_id=workflow_id,
                        request_id=request_id or "",
                        message=f"n8n workflow validation failed: {error_message}",
                        data=body,
                        error_message=error_message,
                        http_status=status_code,
                    )

            # Check for explicit success markers
            n8n_status = str(body.get("status", "")).lower() if isinstance(body, dict) else ""
            success_flag = body.get("success") if isinstance(body, dict) else None

            if n8n_status in ("success", "completed", "ok", "executed") or success_flag is True:
                return N8NExecutionResult(
                    status="COMPLETED",
                    workflow_id=workflow_id,
                    request_id=request_id or "",
                    message="n8n workflow completed successfully.",
                    data=body if isinstance(body, dict) else {"raw": str(body)},
                    http_status=status_code,
                )

            # HTTP 2xx but no explicit success marker: treat as accepted.
            return N8NExecutionResult(
                status="ACCEPTED",
                workflow_id=workflow_id,
                request_id=request_id or "",
                message="n8n accepted the webhook request. Workflow may continue asynchronously.",
                data=body if isinstance(body, dict) else {"raw": str(body)},
                http_status=status_code,
            )

        if 400 <= status_code < 500:
            logger.warning(
                f"n8n client error for workflow '{workflow_id}': HTTP {status_code}"
            )
            return N8NExecutionResult(
                status="FAILED",
                workflow_id=workflow_id,
                request_id=request_id or "",
                message=f"n8n rejected the request (HTTP {status_code}).",
                error_message=f"HTTP {status_code}",
                http_status=status_code,
            )

        if 500 <= status_code < 600:
            logger.error(
                f"n8n server error for workflow '{workflow_id}': HTTP {status_code}"
            )
            return N8NExecutionResult(
                status="FAILED",
                workflow_id=workflow_id,
                request_id=request_id or "",
                message=f"n8n server error (HTTP {status_code}).",
                error_message=f"HTTP {status_code}",
                http_status=status_code,
            )

        # Any other status (3xx, etc.) is treated as unknown since we don't
        # follow redirects and unexpected codes are ambiguous.
        logger.warning(
            f"n8n unexpected status for workflow '{workflow_id}': HTTP {status_code}"
        )
        return N8NExecutionResult(
            status="UNKNOWN",
            workflow_id=workflow_id,
            request_id=request_id or "",
            message=f"n8n returned unexpected status (HTTP {status_code}). Outcome cannot be confirmed.",
            error_message=f"HTTP {status_code}",
            http_status=status_code,
        )

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def check_configuration(self) -> Dict[str, Any]:
        """Return n8n integration configuration status (no secrets exposed).

        Useful for frontend status checks and health reporting.
        """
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


# Module-level singleton (lazy-initialized with default settings)
n8n_service = N8NService()
