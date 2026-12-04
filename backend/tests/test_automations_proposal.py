import json
import pytest
from unittest.mock import patch
from app.core.config import get_settings


class TestAutomationsGenerateProposal:
    """Regression tests for POST /api/v1/automations/generate-proposal."""

    async def test_generate_proposal_daily_email_success(self, client, monkeypatch):
        """Valid JSON request generates structured payload and canonical hash for daily_email."""
        workflows_json = json.dumps({
            "daily_email": {
                "name": "Daily Email",
                "description": "Send daily summary email",
                "webhook_path": "daily-email",
                "enabled": True,
            }
        })
        
        with patch("app.api.v1.automations.settings.N8N_WORKFLOWS_JSON", workflows_json):
            response = await client.post(
                "/api/v1/automations/generate-proposal",
                json={
                    "workflow_id": "daily_email",
                    "natural_instruction": "Send daily_summary email to exec@example.com for today with tasks and deadlines",
                    "reason": "Daily executive briefing",
                },
            )
        assert response.status_code == 200
        data = response.json()
        assert data["workflow_id"] == "daily_email"
        assert data["workflow_name"] == "Daily Email"
        assert data["structured_payload"]["recipient"] == "exec@example.com"
        assert data["structured_payload"]["date"] == "today"
        assert data["structured_payload"]["email_type"] == "daily_summary"
        assert data["payload_hash"]
        assert "Daily Email" in data["human_readable_summary"]

    async def test_generate_proposal_invalid_workflow_returns_404(self, client, monkeypatch):
        """Unknown workflow_id returns 404."""
        with patch("app.api.v1.automations.settings.N8N_WORKFLOWS_JSON", "{}"):
            response = await client.post(
                "/api/v1/automations/generate-proposal",
                json={
                    "workflow_id": "nonexistent_workflow",
                    "natural_instruction": "Run nonexistent workflow",
                },
            )
        assert response.status_code == 404

    async def test_generate_proposal_invalid_payload_returns_422(self, client):
        """Empty natural_instruction fails Pydantic validation with 422."""
        response = await client.post(
            "/api/v1/automations/generate-proposal",
            json={
                "workflow_id": "daily_email",
                "natural_instruction": "",
            },
        )
        assert response.status_code == 422

    async def test_generate_proposal_unauthenticated_returns_401(self, unauth_client):
        """Unauthenticated request returns 401."""
        response = await unauth_client.post(
            "/api/v1/automations/generate-proposal",
            json={
                "workflow_id": "daily_email",
                "natural_instruction": "Send daily summary",
            },
        )
        assert response.status_code == 401
