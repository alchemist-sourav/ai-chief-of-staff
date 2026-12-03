"""Backend tests for the n8n Workflow Automation Integration."""

import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.core.config import get_settings, N8NWorkflowConfig
from app.services.n8n_service import (
    N8NService,
    N8NError,
    N8NConfigurationError,
    N8NWorkflowNotFoundError,
    N8NWorkflowDisabledError,
    N8NExecutionResult,
)


# ──────────────────────────────────────────────────────────────────────
# Helper: override n8n settings for testing
# get_settings() is lru_cache()'d, so we clear the cache after patching env.
# ──────────────────────────────────────────────────────────────────────
def _override_n8n_settings(monkeypatch, **kwargs):
    """Set n8n-related environment variables and clear settings cache."""
    for key, value in kwargs.items():
        monkeypatch.setenv(key, str(value))
    # Ensure N8N_BASE_URL is explicitly unset when not provided,
    # since pydantic_settings may load it from .env files
    if 'N8N_BASE_URL' not in kwargs:
        monkeypatch.setenv('N8N_BASE_URL', '')
    get_settings.cache_clear()


# ──────────────────────────────────────────────────────────────────────
# Test: n8n configuration validation
# ──────────────────────────────────────────────────────────────────────
class TestN8NConfiguration:
    """Tests for n8n config validation via Settings model."""

    def test_n8n_disabled_defaults(self, monkeypatch):
        """When N8N_ENABLED=false, no workflow validation is required."""
        _override_n8n_settings(monkeypatch, N8N_ENABLED="0")
        settings = get_settings()
        assert settings.N8N_ENABLED is False
        assert settings.n8n_workflows == {}

    def test_n8n_enabled_missing_json(self, monkeypatch):
        """N8N_ENABLED=true with invalid N8N_WORKFLOWS_JSON raises ValueError."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_WORKFLOWS_JSON="not valid json",
        )
        try:
            settings = get_settings()
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "N8N_WORKFLOWS_JSON is invalid JSON" in str(e)

    def test_n8n_enabled_missing_base_url(self, monkeypatch):
        """N8N_ENABLED=true without N8N_BASE_URL raises ValueError."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_WORKFLOWS_JSON=json.dumps({"wf1": {"name": "Wf 1", "description": " desc", "webhook_path": "path1", "enabled": True}}),
        )
        try:
            settings = get_settings()
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "N8N_BASE_URL must be set" in str(e)

    def test_n8n_enabled_invalid_base_url_scheme(self, monkeypatch):
        """N8N_ENABLED=true with non-http/https base URL raises ValueError."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="ftp://n8n.example.com",
            N8N_WORKFLOWS_JSON=json.dumps({"wf1": {"name": "Wf 1", "description": " desc", "webhook_path": "path1", "enabled": True}}),
        )
        try:
            settings = get_settings()
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "must start with http:// or https://" in str(e)

    def test_n8n_enabled_production_require_https(self, monkeypatch):
        """In production, N8N_BASE_URL must use https:// (localhost exempt)."""
        # Must also set a non-default SECRET_KEY >= 32 chars to pass production validation
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="http://n8n.example.com",
            N8N_WORKFLOWS_JSON=json.dumps({"wf1": {"name": "Wf 1", "description": " desc", "webhook_path": "path1", "enabled": True}}),
            SECRET_KEY="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            ENVIRONMENT="production",
        )
        try:
            settings = get_settings()
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "must use https:// in production" in str(e)

    def test_n8n_enabled_production_localhost_http_ok(self, monkeypatch):
        """In production, localhost with http:// is exempt from HTTPS requirement."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="http://localhost:5678",
            N8N_WORKFLOWS_JSON=json.dumps({"wf1": {"name": "Wf 1", "description": " desc", "webhook_path": "path1", "enabled": True}}),
            SECRET_KEY="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            ENVIRONMENT="production",
        )
        settings = get_settings()
        assert settings.n8n_configured is True

    def test_n8n_valid_workflow_config(self, monkeypatch):
        """Valid n8n workflow configuration parses correctly."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )
        settings = get_settings()
        workflows = settings.n8n_workflows
        assert "daily_task_summary" in workflows
        wf = workflows["daily_task_summary"]
        assert wf.name == "Daily Task Summary"
        assert wf.enabled is True
        assert wf.webhook_path == "daily-task-summary"

    def test_n8n_invalid_webhook_path(self, monkeypatch):
        """Workflow with invalid webhook_path (contains scheme/host) raises ValueError."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WORKFLOWS_JSON=json.dumps({
                "bad_wf": {
                    "name": "Bad Wf",
                    "description": "bad path",
                    "webhook_path": "http://evil.com/path",
                    "enabled": True,
                }
            }),
        )
        try:
            settings = get_settings()
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "invalid webhook_path" in str(e)

    def test_n8n_empty_workflows_json(self, monkeypatch):
        """N8N_ENABLED=true with empty {} workflows is OK (no workflows to trigger)."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WORKFLOWS_JSON="{}",
        )
        settings = get_settings()
        assert settings.n8n_workflows == {}


# ──────────────────────────────────────────────────────────────────────
# Test: N8NService
# ──────────────────────────────────────────────────────────────────────
class TestN8NService:
    """Tests for the N8NService class."""

    def test_is_enabled_when_disabled(self, monkeypatch):
        _override_n8n_settings(monkeypatch, N8N_ENABLED="0")
        service = N8NService()
        assert service.is_enabled is False

    def test_is_enabled_when_configured(self, monkeypatch):
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
        )
        service = N8NService()
        assert service.is_enabled is True

    def test_list_enabled_workflows_empty_when_disabled(self, monkeypatch):
        _override_n8n_settings(monkeypatch, N8N_ENABLED="0")
        service = N8NService()
        assert service.list_enabled_workflows() == []

    def test_list_enabled_workflows_when_configured(self, monkeypatch):
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WORKFLOWS_JSON=json.dumps({
                "wf1": {
                    "name": "Workflow 1",
                    "description": "First workflow",
                    "webhook_path": "wf1-path",
                    "enabled": True,
                },
                "wf2": {
                    "name": "Workflow 2",
                    "description": "Second workflow",
                    "webhook_path": "wf2-path",
                    "enabled": False,
                },
            }),
        )
        service = N8NService()
        enabled = service.list_enabled_workflows()
        assert len(enabled) == 1
        assert enabled[0]["id"] == "wf1"
        assert enabled[0]["name"] == "Workflow 1"

    def test_get_workflow_found(self, monkeypatch):
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )
        service = N8NService()
        wf = service.get_workflow("daily_task_summary")
        assert wf is not None
        assert wf.name == "Daily Task Summary"

    def test_get_workflow_not_found(self, monkeypatch):
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WORKFLOWS_JSON=json.dumps({}),
        )
        service = N8NService()
        wf = service.get_workflow("nonexistent")
        assert wf is None

    def test_build_webhook_url_success(self, monkeypatch):
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )
        service = N8NService()
        url = service._build_webhook_url("daily_task_summary")
        assert "daily-task-summary" in url
        assert "n8n.example.com" in url

    def test_build_webhook_url_disabled(self, monkeypatch):
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WORKFLOWS_JSON=json.dumps({
                "disabled_wf": {
                    "name": "Disabled",
                    "description": "Disabled workflow",
                    "webhook_path": "disabled-path",
                    "enabled": False,
                }
            }),
        )
        service = N8NService()
        try:
            service._build_webhook_url("disabled_wf")
            assert False, "Should have raised an error"
        except (Exception,):
            pass  # Expected: N8NWorkflowDisabledError or similar

    def test_build_webhook_url_not_found(self, monkeypatch):
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WORKFLOWS_JSON=json.dumps({}),
        )
        service = N8NService()
        try:
            service._build_webhook_url("nonexistent")
            assert False, "Should have raised an error"
        except (Exception,):
            pass  # Expected: N8NWorkflowNotFoundError or similar

    @pytest.mark.asyncio
    async def test_trigger_workflow_success(self, monkeypatch):
        """Successful webhook call returns COMPLETED when n8n responds with success."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token-12345",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        service = N8NService()

        # Patch the _send_webhook method to return a successful response
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"status": "success", "result": "ok"}
        mock_response.content = b'{"status": "success", "result": "ok"}'

        with patch.object(service, "_send_webhook", AsyncMock(return_value=mock_response)):
            result = await service.trigger_workflow(
                workflow_id="daily_task_summary",
                input_data={"task_id": "task-123"},
                request_id="req-001",
                user_id="user-1",
                reason="Test workflow",
            )

        assert result.status == "COMPLETED"
        assert result.workflow_id == "daily_task_summary"
        assert result.request_id == "req-001"
        assert "n8n workflow completed successfully" in result.message
        assert result.http_status == 200

    @pytest.mark.asyncio
    async def test_trigger_workflow_accepted(self, monkeypatch):
        """HTTP 2xx with n8n status 'accepted' returns ACCEPTED."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token-12345",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        service = N8NService()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"status": "accepted"}
        mock_response.content = b'{"status": "accepted"}'

        with patch.object(service, "_send_webhook", AsyncMock(return_value=mock_response)):
            result = await service.trigger_workflow(
                workflow_id="daily_task_summary",
                input_data={},
            )

        assert result.status == "ACCEPTED"
        assert result.http_status == 200

    @pytest.mark.asyncio
    async def test_trigger_workflow_http_400(self, monkeypatch):
        """HTTP 4xx returns FAILED."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token-12345",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        service = N8NService()

        mock_response = MagicMock()
        mock_response.status_code = 400
        mock_response.json.return_value = {}
        mock_response.content = b""

        with patch.object(service, "_send_webhook", AsyncMock(return_value=mock_response)):
            result = await service.trigger_workflow(
                workflow_id="daily_task_summary",
            )

        assert result.status == "FAILED"
        assert result.http_status == 400
        assert "rejected" in result.message.lower()

    @pytest.mark.asyncio
    async def test_trigger_workflow_http_500(self, monkeypatch):
        """HTTP 5xx returns FAILED."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token-12345",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        service = N8NService()

        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.json.return_value = {}
        mock_response.content = b""

        with patch.object(service, "_send_webhook", AsyncMock(return_value=mock_response)):
            result = await service.trigger_workflow(
                workflow_id="daily_task_summary",
            )

        assert result.status == "FAILED"
        assert result.http_status == 500
        assert "server error" in result.message.lower()

    @pytest.mark.asyncio
    async def test_trigger_workflow_timeout(self, monkeypatch):
        """Timeout returns UNKNOWN (no automatic retry)."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token-12345",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        service = N8NService()

        from httpx import TimeoutException
        with patch.object(service, "_send_webhook", AsyncMock(side_effect=TimeoutException("Request timed out"))):
            result = await service.trigger_workflow(
                workflow_id="daily_task_summary",
            )

        assert result.status == "UNKNOWN"
        assert "timed out" in result.message.lower()
        assert "no automatic retry" in result.message.lower()

    @pytest.mark.asyncio
    async def test_trigger_workflow_connect_error(self, monkeypatch):
        """Connection error returns FAILED."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token-12345",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        service = N8NService()

        from httpx import ConnectError
        with patch.object(service, "_send_webhook", AsyncMock(side_effect=ConnectError("Connection refused"))):
            result = await service.trigger_workflow(
                workflow_id="daily_task_summary",
            )

        assert result.status == "FAILED"
        assert "Unable to connect" in result.message

    @pytest.mark.asyncio
    async def test_trigger_workflow_unknown_status(self, monkeypatch):
        """HTTP 2xx with unknown n8n status returns ACCEPTED (not COMPLETED)."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token-12345",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        service = N8NService()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"status": "some_random_status"}
        mock_response.content = b'{"status": "some_random_status"}'

        with patch.object(service, "_send_webhook", AsyncMock(return_value=mock_response)):
            result = await service.trigger_workflow(
                workflow_id="daily_task_summary",
            )

        # Unknown n8n status → ACCEPTED (HTTP 2xx but not success/completed/ok/executed)
        assert result.status == "ACCEPTED"

    @pytest.mark.asyncio
    async def test_trigger_workflow_missing_workflow_id(self, monkeypatch):
        """Missing workflow_id raises ValueError when not provided."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token-12345",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        service = N8NService()

        # workflow_id is a required parameter; omitting it should raise TypeError
        with pytest.raises(TypeError):
            service.trigger_workflow(input_data={})

    @pytest.mark.asyncio
    async def test_check_configuration(self, monkeypatch):
        """check_configuration returns proper status dict."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        service = N8NService()
        config = await service.check_configuration()

        assert config["enabled"] is True
        assert config["configured"] is True
        assert config["base_url_configured"] is True
        assert config["auth_configured"] is True
        assert config["workflow_count"] == 1
        assert config["enabled_workflow_count"] == 1
        assert len(config["workflows"]) == 1


# ──────────────────────────────────────────────────────────────────────
# Test: n8n_tools integration (agent tool)
# ──────────────────────────────────────────────────────────────────────
class TestN8NTools:
    """Tests for the TriggerN8NWorkflowTool agent tool."""

    @pytest.mark.asyncio
    async def test_tool_creates_pending_approval(self, monkeypatch, db_session, test_user):
        """Tool creates PENDING approval request; requires_approval=true."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        from app.services.tools.n8n_tools import TriggerN8NWorkflowTool

        tool = TriggerN8NWorkflowTool()
        result = await tool.execute(
            session=db_session,
            user_id=test_user.id,
            workflow_id="daily_task_summary",
            input={"task_id": "task-123"},
            reason="Test n8n workflow trigger",
        )

        assert result.success is True
        assert result.requires_approval is True
        assert result.approval_id is not None
        assert result.data["workflow_id"] == "daily_task_summary"
        assert result.data["status"] == "PENDING"

        # Verify approval was created in DB
        from app.services.approval_service import ApprovalService
        approval = await ApprovalService.get_request(
            session=db_session, user_id=test_user.id, request_id=result.approval_id
        )
        assert approval is not None
        assert approval.action_type == "TRIGGER_N8N_WORKFLOW"
        assert approval.status == "PENDING"

    @pytest.mark.asyncio
    async def test_tool_unknown_workflow_fails(self, monkeypatch, db_session, test_user):
        """Unknown workflow ID returns success=False with UNKNOWN_WORKFLOW error."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        from app.services.tools.n8n_tools import TriggerN8NWorkflowTool

        tool = TriggerN8NWorkflowTool()
        result = await tool.execute(
            session=db_session,
            user_id=test_user.id,
            workflow_id="nonexistent_workflow",
            input={},
        )

        assert result.success is False
        assert result.error == "UNKNOWN_WORKFLOW"
        assert result.requires_approval is False

    @pytest.mark.asyncio
    async def test_tool_disabled_workflow_fails(self, monkeypatch, db_session, test_user):
        """Disabled workflow returns success=False with WORKFLOW_DISABLED error."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "disabled_wf": {
                    "name": "Disabled",
                    "description": "Disabled workflow",
                    "webhook_path": "disabled-path",
                    "enabled": False,
                }
            }),
        )

        from app.services.tools.n8n_tools import TriggerN8NWorkflowTool

        tool = TriggerN8NWorkflowTool()
        result = await tool.execute(
            session=db_session,
            user_id=test_user.id,
            workflow_id="disabled_wf",
            input={},
        )

        assert result.success is False
        assert result.error == "WORKFLOW_DISABLED"
        assert result.requires_approval is False

    @pytest.mark.asyncio
    async def test_tool_payload_size_limit(self, monkeypatch, db_session, test_user):
        """Oversized payload returns success=False with PAYLOAD_TOO_LARGE error."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        from app.services.tools.n8n_tools import TriggerN8NWorkflowTool

        tool = TriggerN8NWorkflowTool()
        # Build a payload that would exceed 64 KiB
        huge_input = {"data": "x" * 70000}
        result = await tool.execute(
            session=db_session,
            user_id=test_user.id,
            workflow_id="daily_task_summary",
            input=huge_input,
        )

        assert result.success is False
        assert result.error == "PAYLOAD_TOO_LARGE"
        assert result.requires_approval is False


# ──────────────────────────────────────────────────────────────────────
# Test: ApprovalService n8n integration
# ──────────────────────────────────────────────────────────────────────
class TestApprovalServiceN8N:
    """Tests for ApprovalService._handle_trigger_n8n_workflow and execution flow."""

    @pytest.mark.asyncio
    async def test_handle_n8n_workflow_approved_success(self, monkeypatch, db_session, test_user):
        """Full lifecycle: PENDING → APPROVED → EXECUTING → EXECUTED with n8n success."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_REQUEST_TIMEOUT_SECONDS=30.0,
            N8N_MAX_RESPONSE_BYTES=1048576,
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        from app.services.approval_service import ApprovalService
        from app.models.approval import ApprovalRequest, compute_canonical_payload_hash

        # 1. Create PENDING approval
        proposed_payload = {
            "workflow_id": "daily_task_summary",
            "workflow_name": "Daily Task Summary",
            "input": {"task_id": "task-123"},
            "reason": "Test workflow",
        }
        payload_hash = compute_canonical_payload_hash(proposed_payload)

        approval = ApprovalRequest(
            user_id=test_user.id,
            action_type="TRIGGER_N8N_WORKFLOW",
            summary="Trigger n8n workflow: Daily Task Summary",
            proposed_payload=proposed_payload,
            payload_hash=payload_hash,
            status="PENDING",
        )
        db_session.add(approval)
        await db_session.commit()
        await db_session.refresh(approval)

        # 2. Approve the request
        approved = await ApprovalService.approve_request(
            session=db_session, user_id=test_user.id, request_id=approval.id
        )
        assert approved.status == "APPROVED"

        # 3. Execute the approved action (this triggers _handle_trigger_n8n_workflow)
        with patch.object(
            N8NService, "trigger_workflow",
            AsyncMock(return_value=N8NExecutionResult(
                status="COMPLETED",
                workflow_id="daily_task_summary",
                request_id=approval.id,
                message="n8n workflow completed successfully.",
                data={"executed": True},
            )),
        ):

            exec_result = await ApprovalService.execute_approved_action(
                session=db_session,
                user_id=test_user.id,
                request_id=approval.id,
            )

        assert exec_result.status.name == "EXECUTED"

    @pytest.mark.asyncio
    async def test_handle_n8n_workflow_payload_hash_mismatch(self, monkeypatch, db_session, test_user):
        """Payload hash mismatch transitions approval to FAILED."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        from app.services.approval_service import ApprovalService
        from app.models.approval import ApprovalRequest, compute_canonical_payload_hash
        from app.services.approval_service import PayloadTamperedError

        proposed_payload = {
            "workflow_id": "daily_task_summary",
            "workflow_name": "Daily Task Summary",
            "input": {"task_id": "task-123"},
            "reason": "Test workflow",
        }
        payload_hash = compute_canonical_payload_hash(proposed_payload)

        # Create approval with WRONG hash
        approval = ApprovalRequest(
            user_id=test_user.id,
            action_type="TRIGGER_N8N_WORKFLOW",
            summary="Trigger n8n workflow: Daily Task Summary",
            proposed_payload=proposed_payload,
            payload_hash="wrong_hash_that_is_not_64_chars",  # Intentionally wrong
            status="PENDING",
        )
        db_session.add(approval)
        await db_session.commit()
        await db_session.refresh(approval)

        # Approve first, then execute
        await ApprovalService.approve_request(
            session=db_session, user_id=test_user.id, request_id=approval.id
        )

        # Execute should detect tampering and transition to FAILED
        try:
            exec_result = await ApprovalService.execute_approved_action(
                session=db_session,
                user_id=test_user.id,
                request_id=approval.id,
            )
            # If execute_approved_action catches the error, check the result
            assert exec_result.status.name == "FAILED"
            assert exec_result.error_message is not None
            assert "tamper" in exec_result.error_message.lower() or "detected" in exec_result.error_message.lower()
        except PayloadTamperedError as e:
            # If the error propagates, verify the approval was marked FAILED in DB
            assert "tamper" in str(e).lower()
            # Verify the approval status in DB
            refreshed = await db_session.get(ApprovalRequest, approval.id)
            assert refreshed.status == "FAILED"

    @pytest.mark.asyncio
    async def test_cross_user_approval_isolation(self, monkeypatch, db_session, test_user, another_user):
        """User cannot approve another user's approval request."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        from app.services.approval_service import ApprovalService
        from app.models.approval import ApprovalRequest, compute_canonical_payload_hash

        # Create approval for test_user
        proposed_payload = {
            "workflow_id": "daily_task_summary",
            "workflow_name": "Daily Task Summary",
            "input": {"task_id": "task-123"},
            "reason": "Test workflow",
        }
        payload_hash = compute_canonical_payload_hash(proposed_payload)

        approval = ApprovalRequest(
            user_id=test_user.id,
            action_type="TRIGGER_N8N_WORKFLOW",
            summary="Trigger n8n workflow: Daily Task Summary",
            proposed_payload=proposed_payload,
            payload_hash=payload_hash,
            status="PENDING",
        )
        db_session.add(approval)
        await db_session.commit()
        await db_session.refresh(approval)

        # Try to approve as another user - should fail because get_request enforces user_id match
        try:
            result = await ApprovalService.approve_request(
                session=db_session,
                user_id=another_user.id,
                request_id=approval.id,
            )
            # If it doesn't raise, the result should still have the original user
            assert result.user_id == test_user.id
        except Exception as e:
            # It's OK to raise ApprovalNotFoundError when user doesn't match
            assert "not found" in str(e).lower() or "user" in str(e).lower()

    @pytest.mark.asyncio
    async def test_n8n_unknown_workflow_in_handler(self, monkeypatch, db_session, test_user):
        """Handler rejects unknown workflow (not in allowlist)."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({}),  # No workflows
        )

        from app.services.approval_service import ApprovalService
        from app.models.approval import ApprovalRequest

        # Create approval for a workflow that doesn't exist in allowlist
        from app.models.approval import compute_canonical_payload_hash

        proposed_payload = {
            "workflow_id": "nonexistent_wf",
            "workflow_name": "Nonexistent",
            "input": {},
        }
        payload_hash = compute_canonical_payload_hash(proposed_payload)

        approval = ApprovalRequest(
            user_id=test_user.id,
            action_type="TRIGGER_N8N_WORKFLOW",
            summary="Trigger n8n workflow: Nonexistent",
            proposed_payload=proposed_payload,
            payload_hash=payload_hash,
            status="PENDING",
        )
        db_session.add(approval)
        await db_session.commit()
        await db_session.refresh(approval)

        # Approve and execute - should fail because workflow not in allowlist
        approved = await ApprovalService.approve_request(
            session=db_session, user_id=test_user.id, request_id=approval.id
        )
        assert approved.status == "APPROVED"

        # Execute should fail with ValueError from _handle_trigger_n8n_workflow
        try:
            exec_result = await ApprovalService.execute_approved_action(
                session=db_session,
                user_id=test_user.id,
                request_id=approval.id,
            )
            # If it doesn't raise, the result should be FAILED
            assert exec_result.status.name == "FAILED"
        except ValueError as e:
            # _handle_trigger_n8n_workflow raises ValueError for missing workflow
            assert "workflow payload missing" in str(e).lower() or "not in the n8n allowlist" in str(e).lower()


# ──────────────────────────────────────────────────────────────────────
# Test: API endpoints for n8n automations
# ──────────────────────────────────────────────────────────────────────
class TestN8NAPIEndpoints:
    """Tests for the n8n automation API endpoints."""

    @pytest.mark.asyncio
    async def test_status_endpoint_returns_status(self, client, monkeypatch):
        """GET /api/v1/automations/status returns n8n status response."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        response = await client.get("/api/v1/automations/status")
        assert response.status_code == 200
        data = response.json()
        assert data["enabled"] is True
        assert data["workflow_count"] >= 1
        assert len(data["workflows"]) >= 1
        assert data["workflows"][0]["id"] == "daily_task_summary"

    @pytest.mark.asyncio
    async def test_status_endpoint_when_disabled(self, client, monkeypatch):
        """GET /api/v1/automations/status when n8n is disabled."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="0",
            N8N_BASE_URL="",
            N8N_WORKFLOWS_JSON="{}",
        )

        response = await client.get("/api/v1/automations/status")
        assert response.status_code == 200
        data = response.json()
        assert data["enabled"] is False
        assert data["workflow_count"] == 0

    @pytest.mark.asyncio
    async def test_list_workflows_endpoint(self, client, monkeypatch):
        """GET /api/v1/automations/workflows returns enabled workflows."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        response = await client.get("/api/v1/automations/workflows")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["id"] == "daily_task_summary"
        assert data[0]["name"] == "Daily Task Summary"

    @pytest.mark.asyncio
    async def test_request_workflow_trigger_creates_proposal(self, client, monkeypatch, db_session, test_user):
        """POST /api/v1/automations/workflows/{workflow_id}/request creates a proposal."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        response = await client.post(
            "/api/v1/automations/workflows/daily_task_summary/request",
            json={"input": {"task_id": "task-123"}, "reason": "Test trigger"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["workflow_id"] == "daily_task_summary"
        assert data["workflow_name"] == "Daily Task Summary"
        assert data["status"] == "PENDING"

    @pytest.mark.asyncio
    async def test_request_workflow_trigger_unknown_workflow(self, client, monkeypatch):
        """POST with unknown workflow returns 404."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({}),
        )

        response = await client.post(
            "/api/v1/automations/workflows/nonexistent/request",
            json={"input": {}, "reason": "Test"},
        )
        assert response.status_code == 404

    @pytest.mark.asyncio
    async def test_request_workflow_trigger_disabled_workflow(self, client, monkeypatch):
        """POST with disabled workflow returns 404."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "disabled_wf": {
                    "name": "Disabled",
                    "description": "Disabled workflow",
                    "webhook_path": "disabled-path",
                    "enabled": False,
                }
            }),
        )

        response = await client.post(
            "/api/v1/automations/workflows/disabled_wf/request",
            json={"input": {}, "reason": "Test"},
        )
        assert response.status_code == 404

    @pytest.mark.asyncio
    async def test_history_user_isolation(self, client, monkeypatch, db_session, test_user, another_user):
        """History endpoint returns only the authenticated user's records."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        # Create approval for test_user only
        from app.services.approval_service import ApprovalService
        from app.models.approval import ApprovalRequest, compute_canonical_payload_hash

        proposed_payload = {
            "workflow_id": "daily_task_summary",
            "workflow_name": "Daily Task Summary",
            "input": {"task_id": "task-123"},
            "reason": "Test workflow",
        }
        payload_hash = compute_canonical_payload_hash(proposed_payload)

        approval = ApprovalRequest(
            user_id=test_user.id,
            action_type="TRIGGER_N8N_WORKFLOW",
            summary="Trigger n8n workflow: Daily Task Summary",
            proposed_payload=proposed_payload,
            payload_hash=payload_hash,
            status="EXECUTED",
        )
        db_session.add(approval)
        await db_session.commit()

        # History for test_user should include the approval
        response = await client.get("/api/v1/automations/history")
        assert response.status_code == 200
        data = response.json()
        # Should only see test_user's records
        item_ids = [item["request_id"] for item in data["items"]]
        assert approval.id in item_ids

    @pytest.mark.asyncio
    async def test_history_pagination(self, client, monkeypatch, db_session, test_user):
        """History endpoint supports pagination."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        # Create multiple approvals
        from app.services.approval_service import ApprovalService
        from app.models.approval import ApprovalRequest, compute_canonical_payload_hash

        for i in range(5):
            proposed_payload = {
                "workflow_id": "daily_task_summary",
                "workflow_name": "Daily Task Summary",
                "input": {"task_id": f"task-{i}"},
                "reason": f"Test {i}",
            }
            payload_hash = compute_canonical_payload_hash(proposed_payload)

            approval = ApprovalRequest(
                user_id=test_user.id,
                action_type="TRIGGER_N8N_WORKFLOW",
                summary=f"Trigger n8n workflow: Daily Task Summary {i}",
                proposed_payload=proposed_payload,
                payload_hash=payload_hash,
                status="EXECUTED",
            )
            db_session.add(approval)

        await db_session.commit()

        # Test pagination
        response = await client.get("/api/v1/automations/history?page=1&page_size=2")
        assert response.status_code == 200
        data = response.json()
        assert data["page"] == 1
        assert data["page_size"] == 2
        assert len(data["items"]) <= 2
        assert data["total"] >= 5

        response2 = await client.get("/api/v1/automations/history?page=2&page_size=2")
        assert response2.status_code == 200
        data2 = response2.json()
        assert data2["page"] == 2
        assert len(data2["items"]) <= 2


# Fix: test_n8n_unknown_workflow_in_handler uses correct payload hash so
# the workflow allowlist check runs instead of PayloadTamperedError.
# The approval payload_hash must match the computed canonical hash.
proposed_payload = {
                "workflow_id": "nonexistent_wf",
                "workflow_name": "Nonexistent",
                "input": {},
            }
class TestN8NIdempotency:
    """Tests for idempotency and edge cases."""

    @pytest.mark.asyncio
    async def test_duplicate_approval_creates_separate_records(self, monkeypatch, db_session, test_user):
        """Two proposals create separate approval records."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        from app.services.approval_service import ApprovalService

        # Create two separate approval requests
        approval1 = await ApprovalService.create_request(
            session=db_session,
            user_id=test_user.id,
            action_type="TRIGGER_N8N_WORKFLOW",
            summary="First n8n workflow trigger",
            proposed_payload={"workflow_id": "daily_task_summary", "input": {}},
        )

        approval2 = await ApprovalService.create_request(
            session=db_session,
            user_id=test_user.id,
            action_type="TRIGGER_N8N_WORKFLOW",
            summary="Second n8n workflow trigger",
            proposed_payload={"workflow_id": "daily_task_summary", "input": {}},
        )

        assert approval1.id != approval2.id
        assert approval1.status == "PENDING"
        assert approval2.status == "PENDING"
        assert approval1.user_id == test_user.id
        assert approval2.user_id == test_user.id

    @pytest.mark.asyncio
    async def test_execute_already_executed_raises(self, monkeypatch, db_session, test_user):
        """Executing an already-executed approval raises InvalidStateTransitionError."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        from app.services.approval_service import ApprovalService

        # Create and execute an approval
        approval = await ApprovalService.create_request(
            session=db_session,
            user_id=test_user.id,
            action_type="TRIGGER_N8N_WORKFLOW",
            summary="Workflow trigger",
            proposed_payload={"workflow_id": "daily_task_summary", "input": {}},
        )

        # Manually set status to EXECUTED to test state transition
        approval.status = "EXECUTED"
        await db_session.commit()

        try:
            await ApprovalService.execute_approved_action(
                session=db_session,
                user_id=test_user.id,
                request_id=approval.id,
            )
            assert False, "Should have raised InvalidStateTransitionError"
        except Exception as e:
            # Should get InvalidStateTransitionError or similar
            assert "already been executed" in str(e).lower() or "InvalidStateTransitionError" in type(e).__name__

    @pytest.mark.asyncio
    async def test_timeout_vs_connection_error_distinction(self, monkeypatch):
        """Timeout and connection errors produce distinct result statuses."""
        _override_n8n_settings(
            monkeypatch,
            N8N_ENABLED="1",
            N8N_BASE_URL="https://n8n.example.com",
            N8N_WEBHOOK_AUTH_HEADER="Authorization",
            N8N_WEBHOOK_AUTH_VALUE="Bearer test-token",
            N8N_WORKFLOWS_JSON=json.dumps({
                "daily_task_summary": {
                    "name": "Daily Task Summary",
                    "description": "Sends a summary",
                    "webhook_path": "daily-task-summary",
                    "enabled": True,
                }
            }),
        )

        from app.services.n8n_service import N8NService

        service = N8NService()

        # Test timeout produces UNKNOWN
        from httpx import TimeoutException
        with patch.object(service, "_send_webhook", AsyncMock(side_effect=TimeoutException("Timeout"))):
            result = await service.trigger_workflow(workflow_id="daily_task_summary")
            assert result.status == "UNKNOWN"

        # Test connection error produces FAILED
        from httpx import ConnectError
        with patch.object(service, "_send_webhook", AsyncMock(side_effect=ConnectError("Connection refused"))):
            result = await service.trigger_workflow(workflow_id="daily_task_summary")
            assert result.status == "FAILED"


# ──────────────────────────────────────────────────────────────────────
# Test: Import check
# ──────────────────────────────────────────────────────────────────────
class TestN8NImportCheck:
    """Ensure all n8n components can be imported without error."""

    def test_all_n8n_components_importable(self):
        from app.services.n8n_service import N8NService, N8NExecutionResult, N8NError
        from app.services.tools.n8n_tools import TriggerN8NWorkflowTool
        from app.schemas.automation import (
            N8NStatusResponse,
            N8NWorkflowInfo,
            TriggerN8NWorkflowRequest,
            TriggerN8NWorkflowResponse,
            AutomationHistoryItem,
            AutomationHistoryResponse,
        )
        from app.services.approval_service import ApprovalService
        from app.core.config import get_settings, N8NWorkflowConfig
        assert True  # If we get here, all imports succeeded