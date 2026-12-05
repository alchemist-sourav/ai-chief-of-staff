"""Tests for the N8NService status/configuration surface.

The legacy outbound workflow trigger path (``trigger_workflow``), the
``TriggerN8NWorkflowTool`` agent tool and the ``TRIGGER_N8N_WORKFLOW`` approval
action were retired as part of the architecture restoration phase. These tests
cover only the remaining server-side configuration/status helpers used by the
``/automations`` introspection endpoints.
"""

import pytest

from app.core.config import N8NWorkflowConfig
from app.services.n8n_service import N8NService


class _FakeSettings:
    """Minimal settings stand-in exposing the fields N8NService reads."""

    def __init__(
        self,
        enabled: bool = True,
        base_url: str = "https://example.n8n.cloud",
        workflows=None,
        auth_header: str = "Authorization",
        auth_value: str = "token",
    ):
        self.N8N_ENABLED = enabled
        self.N8N_BASE_URL = base_url
        self.N8N_WEBHOOK_AUTH_HEADER = auth_header
        self.N8N_WEBHOOK_AUTH_VALUE = auth_value
        self.n8n_workflows = workflows or {}

    @property
    def n8n_configured(self) -> bool:
        return bool(
            self.N8N_ENABLED
            and self.N8N_BASE_URL
            and self.N8N_BASE_URL.strip()
        )


def _workflow(name: str = "Test", enabled: bool = True) -> N8NWorkflowConfig:
    return N8NWorkflowConfig(
        name=name,
        description="Test workflow",
        webhook_path="test-path",
        enabled=enabled,
    )


class TestN8NServiceConfiguration:
    @pytest.mark.asyncio
    async def test_check_configuration_empty_allowlist(self):
        service = N8NService(settings=_FakeSettings(workflows={}))
        config = await service.check_configuration()

        assert config["enabled"] is True
        assert config["configured"] is True
        assert config["base_url_configured"] is True
        assert config["auth_configured"] is True
        assert config["workflow_count"] == 0
        assert config["enabled_workflow_count"] == 0
        assert config["workflows"] == []

    @pytest.mark.asyncio
    async def test_check_configuration_disabled(self):
        service = N8NService(settings=_FakeSettings(enabled=False))
        config = await service.check_configuration()

        assert config["enabled"] is False
        assert config["configured"] is False

    def test_list_enabled_workflows_filters_disabled(self):
        service = N8NService(
            settings=_FakeSettings(
                workflows={
                    "wf_a": _workflow("A", enabled=True),
                    "wf_b": _workflow("B", enabled=False),
                }
            )
        )

        workflows = service.list_enabled_workflows()

        assert [w["id"] for w in workflows] == ["wf_a"]
        assert workflows[0]["name"] == "A"
        assert workflows[0]["description"] == "Test workflow"

    def test_get_workflow_missing_returns_none(self):
        service = N8NService(settings=_FakeSettings(workflows={}))
        assert service.get_workflow("missing") is None

    def test_get_workflow_returns_config(self):
        service = N8NService(
            settings=_FakeSettings(workflows={"wf": _workflow("W")})
        )
        workflow = service.get_workflow("wf")

        assert workflow is not None
        assert workflow.name == "W"
