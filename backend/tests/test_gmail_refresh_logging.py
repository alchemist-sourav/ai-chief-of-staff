"""Regression tests for sanitized Gmail token-refresh error logging."""
import pytest

from app.services.gmail_service import GmailService


class _FakeResponse:
    def __init__(self, status_code, body, json_error=None):
        self.status_code = status_code
        self.text = body
        self._json_error = json_error

    def json(self):
        if self._json_error is not None:
            raise ValueError("not json")
        return {
            "error": "invalid_grant",
            "error_description": "Token has been expired or revoked for user@example.com",
            "access_token": "ya29.SUPER_SECRET",
        }


@pytest.mark.asyncio
async def test_refresh_failure_logs_status_and_code_not_response_body(monkeypatch, caplog):
    response = _FakeResponse(
        status_code=400,
        body='{"error":"invalid_grant","access_token":"ya29.SUPER_SECRET"}',
    )

    async def fake_post(self, url, data=None, **kwargs):
        return response

    monkeypatch.setattr("httpx.AsyncClient.post", fake_post)

    service = GmailService(user_id="refresh-log-test-user")
    with caplog.at_level("ERROR", logger="ai_chief_of_staff.gmail_service"):
        result = await service._refresh_access_token("refresh-SUPER_SECRET")

    assert result is None
    assert "status=400" in caplog.text
    assert "invalid_grant" in caplog.text
    # Raw provider body, description, tokens, and refresh token must not leak.
    assert "ya29.SUPER_SECRET" not in caplog.text
    assert "user@example.com" not in caplog.text
    assert "error_description" not in caplog.text
    assert "refresh-SUPER_SECRET" not in caplog.text


@pytest.mark.asyncio
async def test_refresh_failure_with_non_json_body_logs_unknown_code(monkeypatch, caplog):
    response = _FakeResponse(
        status_code=502,
        body="<html>Bad Gateway: token=ya29.SUPER_SECRET</html>",
        json_error=True,
    )

    async def fake_post(self, url, data=None, **kwargs):
        return response

    monkeypatch.setattr("httpx.AsyncClient.post", fake_post)

    service = GmailService(user_id="refresh-log-test-user")
    with caplog.at_level("ERROR", logger="ai_chief_of_staff.gmail_service"):
        result = await service._refresh_access_token("refresh-SUPER_SECRET")

    assert result is None
    assert "status=502" in caplog.text
    assert "error=unknown" in caplog.text
    assert "ya29.SUPER_SECRET" not in caplog.text
    assert "refresh-SUPER_SECRET" not in caplog.text
