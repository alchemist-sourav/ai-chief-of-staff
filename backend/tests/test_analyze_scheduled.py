"""Tests for the scheduled Gmail analysis endpoint."""

import pytest
from httpx import AsyncClient
from unittest.mock import patch, MagicMock, AsyncMock
from sqlalchemy import select
from app.core.config import get_settings
from app.models.user import User


def _override_n8n_settings(monkeypatch, **kwargs):
    """Set n8n-related environment variables and clear settings cache."""
    for key, value in kwargs.items():
        monkeypatch.setenv(key, str(value))
    if 'N8N_BASE_URL' not in kwargs:
        monkeypatch.setenv('N8N_BASE_URL', '')
    get_settings.cache_clear()


def _make_mock_session():
    """Create a mock async database session that returns no users."""
    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_scalars = MagicMock()
    mock_scalars.all.return_value = []
    mock_result.scalars.return_value = mock_scalars
    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(return_value=mock_result)
    return mock_session


async def _mock_get_db(mock_session):
    """Create a mock get_db generator that yields the mock session."""
    async def mock_get_db():
        yield mock_session
    return mock_get_db


class TestAnalyzeScheduledEndpoint:
    """Tests for the scheduled Gmail analysis endpoint."""

    async def test_analyze_scheduled_missing_auth_returns_401(self, client, monkeypatch):
        """Missing Authorization header returns 401."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        response = await client.post("/api/v1/gmail/analyze-scheduled")
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_analyze_scheduled_invalid_scheme_returns_401(self, client, monkeypatch):
        """Invalid Authorization scheme returns 401."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        response = await client.post(
            "/api/v1/gmail/analyze-scheduled",
            headers={"Authorization": "Basic invalid"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_analyze_scheduled_missing_bearer_prefix_returns_401(self, client, monkeypatch):
        """Missing Bearer prefix returns 401."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        response = await client.post(
            "/api/v1/gmail/analyze-scheduled",
            headers={"Authorization": "test-secret"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_analyze_scheduled_wrong_secret_returns_401(self, client, monkeypatch):
        """Wrong secret returns 401."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="correct-secret")
        response = await client.post(
            "/api/v1/gmail/analyze-scheduled",
            headers={"Authorization": "Bearer wrong-secret"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_analyze_scheduled_valid_key_returns_200(self, client, monkeypatch):
        """Valid service key returns 200 with correct response structure."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_result.scalars.return_value = mock_scalars
        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        
        async def mock_get_db():
            yield mock_session
        
        with patch("app.api.deps.get_db", lambda: _mock_get_db_gen(mock_session)):
            with patch("sqlalchemy.select", return_value=select(User).where()):
                with patch("app.api.v1.gmail.settings.N8N_SERVICE_API_KEY", "test-secret"):
                    response = await client.post(
                        "/api/v1/gmail/analyze-scheduled",
                        headers={"Authorization": "Bearer test-secret"},
                    )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert "processed_users" in data
        assert "timestamp" in data

    async def test_analyze_scheduled_no_users_returns_empty(self, client, monkeypatch):
        """Returns empty result when no users have Gmail connected."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        
        from sqlalchemy import select
        from app.models.user import User
        
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_result.scalars.return_value = mock_scalars
        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        
        async def mock_get_db():
            yield mock_session
        
        with patch("app.api.deps.get_db", lambda: _mock_get_db_gen(mock_session)):
            with patch("sqlalchemy.select", return_value=select(User).where()):
                with patch("app.api.v1.gmail.settings.N8N_SERVICE_API_KEY", "test-secret"):
                    response = await client.post(
                        "/api/v1/gmail/analyze-scheduled",
                        headers={"Authorization": "Bearer test-secret"},
                    )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert data["processed_users"] == 0
        assert "No users with connected Gmail accounts" in data["message"]

    async def test_analyze_scheduled_no_service_key_configured_returns_401(self, client, monkeypatch):
        """Missing N8N_SERVICE_API_KEY returns 401."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="")
        response = await client.post(
            "/api/v1/gmail/analyze-scheduled",
            headers={"Authorization": "Bearer test-secret"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_analyze_scheduled_case_insensitive_header(self, client, monkeypatch):
        """Authorization header name is case-insensitive."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_result.scalars.return_value = mock_scalars
        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        
        async def mock_get_db():
            yield mock_session
        
        with patch("app.api.deps.get_db", lambda: _mock_get_db_gen(mock_session)):
            with patch("sqlalchemy.select", return_value=select(User).where()):
                with patch("app.api.v1.gmail.settings.N8N_SERVICE_API_KEY", "test-secret"):
                    response = await client.post(
                        "/api/v1/gmail/analyze-scheduled",
                        headers={"authorization": "Bearer test-secret"},  # lowercase
                    )
        
        assert response.status_code == 200

    async def test_analyze_scheduled_malformed_bearer_returns_401(self, client, monkeypatch):
        """Malformed Bearer token (empty) returns 401."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        response = await client.post(
            "/api/v1/gmail/analyze-scheduled",
            headers={"Authorization": "Bearer "},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_analyze_scheduled_case_sensitive_secret(self, client, monkeypatch):
        """Secret comparison is case-sensitive."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="Test-Secret")
        response = await client.post(
            "/api/v1/gmail/analyze-scheduled",
            headers={"Authorization": "Bearer test-secret"},  # lowercase
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_analyze_scheduled_extra_whitespace_rejected(self, client, monkeypatch):
        """Extra whitespace in Bearer token is rejected."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        response = await client.post(
            "/api/v1/gmail/analyze-scheduled",
            headers={"Authorization": "Bearer  test-secret"},  # double space
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."


class TestAuthTestEndpoint:
    """Tests for the n8n authentication test endpoint."""

    async def test_auth_test_missing_auth_returns_401(self, client, monkeypatch):
        """Missing Authorization header returns 401."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        response = await client.get("/api/v1/gmail/auth-test")
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_auth_test_invalid_scheme_returns_401(self, client, monkeypatch):
        """Invalid Authorization scheme returns 401."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        response = await client.get(
            "/api/v1/gmail/auth-test",
            headers={"Authorization": "Basic invalid"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_auth_test_missing_bearer_prefix_returns_401(self, client, monkeypatch):
        """Missing Bearer prefix returns 401."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        response = await client.get(
            "/api/v1/gmail/auth-test",
            headers={"Authorization": "test-secret"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_auth_test_wrong_secret_returns_401(self, client, monkeypatch):
        """Wrong secret returns 401."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="correct-secret")
        response = await client.get(
            "/api/v1/gmail/auth-test",
            headers={"Authorization": "Bearer wrong-secret"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_auth_test_valid_key_returns_200(self, client, monkeypatch):
        """Valid service key returns 200 with correct response structure."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        with patch("app.api.v1.gmail.settings.N8N_SERVICE_API_KEY", "test-secret"):
            response = await client.get(
                "/api/v1/gmail/auth-test",
                headers={"Authorization": "Bearer test-secret"},
            )
        assert response.status_code == 200
        data = response.json()
        assert data["authenticated"] is True
        assert "message" in data
        assert "timestamp" in data

    async def test_auth_test_no_service_key_configured_returns_401(self, client, monkeypatch):
        """Missing N8N_SERVICE_API_KEY returns 401."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="")
        response = await client.get(
            "/api/v1/gmail/auth-test",
            headers={"Authorization": "Bearer test-secret"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_auth_test_case_insensitive_header(self, client, monkeypatch):
        """Authorization header name is case-insensitive."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        with patch("app.api.v1.gmail.settings.N8N_SERVICE_API_KEY", "test-secret"):
            response = await client.get(
                "/api/v1/gmail/auth-test",
                headers={"authorization": "Bearer test-secret"},  # lowercase
            )
        assert response.status_code == 200
        assert response.json()["authenticated"] is True

    async def test_auth_test_malformed_bearer_returns_401(self, client, monkeypatch):
        """Malformed Bearer token (empty) returns 401."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        response = await client.get(
            "/api/v1/gmail/auth-test",
            headers={"Authorization": "Bearer "},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_auth_test_case_sensitive_secret(self, client, monkeypatch):
        """Secret comparison is case-sensitive."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="Test-Secret")
        response = await client.get(
            "/api/v1/gmail/auth-test",
            headers={"Authorization": "Bearer test-secret"},  # lowercase
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."

    async def test_auth_test_extra_whitespace_rejected(self, client, monkeypatch):
        """Extra whitespace in Bearer token is rejected."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        response = await client.get(
            "/api/v1/gmail/auth-test",
            headers={"Authorization": "Bearer  test-secret"},  # double space
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid or missing service authentication."


class TestAnalyzeScheduledIdempotency:
    """Tests for idempotency via X-Request-ID header."""

    async def test_analyze_scheduled_idempotent_request(self, client, monkeypatch):
        """Same X-Request-ID returns cached response."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_result.scalars.return_value = mock_scalars
        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        
        request_id = "test-run-123"
        
        async def mock_get_db():
            yield mock_session
        
        with patch("app.api.deps.get_db", lambda: _mock_get_db_gen(mock_session)):
            with patch("sqlalchemy.select", return_value=select(User).where()):
                with patch("app.api.v1.gmail.settings.N8N_SERVICE_API_KEY", "test-secret"):
                    # First request
                    response1 = await client.post(
                        "/api/v1/gmail/analyze-scheduled",
                        headers={
                            "Authorization": "Bearer test-secret",
                            "X-Request-ID": request_id,
                        },
                    )
                    # Second request with same ID
                    response2 = await client.post(
                        "/api/v1/gmail/analyze-scheduled",
                        headers={
                            "Authorization": "Bearer test-secret",
                            "X-Request-ID": request_id,
                        },
                    )
        
        assert response1.status_code == 200
        assert response2.status_code == 200
        # Both should return identical responses (cached)
        data1 = response1.json()
        data2 = response2.json()
        assert data1 == data2

    async def test_analyze_scheduled_idempotency_cache_hit(self, client, monkeypatch):
        """Verify cache is actually populated and hit."""
        from app.api.v1.gmail import _idempotency_cache
        
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_result.scalars.return_value = mock_scalars
        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        
        request_id = "cache-test-456"
        
        # Clear cache before test
        _idempotency_cache.clear()
        
        async def mock_get_db():
            yield mock_session
        
        with patch("app.api.deps.get_db", lambda: _mock_get_db_gen(mock_session)):
            with patch("sqlalchemy.select", return_value=select(User).where()):
                with patch("app.api.v1.gmail.settings.N8N_SERVICE_API_KEY", "test-secret"):
                    # First request - should populate cache
                    response1 = await client.post(
                        "/api/v1/gmail/analyze-scheduled",
                        headers={
                            "Authorization": "Bearer test-secret",
                            "X-Request-ID": request_id,
                        },
                    )
                    
                    # Verify cache was populated
                    assert request_id in _idempotency_cache
                    cached_timestamp, cached_response = _idempotency_cache[request_id]
                    assert cached_response["status"] == "completed"
                    
                    # Second request - should hit cache
                    response2 = await client.post(
                        "/api/v1/gmail/analyze-scheduled",
                        headers={
                            "Authorization": "Bearer test-secret",
                            "X-Request-ID": request_id,
                        },
                    )
        
        assert response1.status_code == 200
        assert response2.status_code == 200
        # Second response should be identical to cached response
        assert response2.json() == cached_response

    async def test_analyze_scheduled_different_request_id_not_cached(self, client, monkeypatch):
        """Different X-Request-ID executes independently."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_result.scalars.return_value = mock_scalars
        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        
        async def mock_get_db():
            yield mock_session
        
        with patch("app.api.deps.get_db", lambda: _mock_get_db_gen(mock_session)):
            with patch("sqlalchemy.select", return_value=select(User).where()):
                with patch("app.api.v1.gmail.settings.N8N_SERVICE_API_KEY", "test-secret"):
                    response1 = await client.post(
                        "/api/v1/gmail/analyze-scheduled",
                        headers={
                            "Authorization": "Bearer test-secret",
                            "X-Request-ID": "run-1",
                        },
                    )
                    response2 = await client.post(
                        "/api/v1/gmail/analyze-scheduled",
                        headers={
                            "Authorization": "Bearer test-secret",
                            "X-Request-ID": "run-2",
                        },
                    )
        
        assert response1.status_code == 200
        assert response2.status_code == 200
        # Both succeed but are independent executions

    async def test_analyze_scheduled_no_request_id_works(self, client, monkeypatch):
        """Works without X-Request-ID header (no caching)."""
        _override_n8n_settings(monkeypatch, N8N_SERVICE_API_KEY="test-secret")
        
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_result.scalars.return_value = mock_scalars
        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        
        async def mock_get_db():
            yield mock_session
        
        with patch("app.api.deps.get_db", lambda: _mock_get_db_gen(mock_session)):
            with patch("sqlalchemy.select", return_value=select(User).where()):
                with patch("app.api.v1.gmail.settings.N8N_SERVICE_API_KEY", "test-secret"):
                    response = await client.post(
                        "/api/v1/gmail/analyze-scheduled",
                        headers={"Authorization": "Bearer test-secret"},
                    )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"


def _mock_get_db_gen(mock_session):
    """Create a mock get_db generator that yields the mock session."""
    async def mock_get_db():
        yield mock_session
    return mock_get_db


def _override_n8n_settings(monkeypatch, **kwargs):
    """Set n8n-related environment variables and clear settings cache."""
    for key, value in kwargs.items():
        monkeypatch.setenv(key, str(value))
    if 'N8N_BASE_URL' not in kwargs:
        monkeypatch.setenv('N8N_BASE_URL', '')
    get_settings.cache_clear()