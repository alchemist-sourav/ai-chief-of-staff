import pytest
from httpx import AsyncClient

from app import main
from app.models.base import Base


@pytest.mark.asyncio
async def test_root_health_endpoint(client: AsyncClient):
    """Verify GET /api/health returns 200 with database and groq statuses."""
    response = await client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ["healthy", "degraded"]
    assert "database_connected" in data
    assert "groq_configured" in data
    assert data["service"] == "AI Chief of Staff"


@pytest.mark.asyncio
async def test_v1_health_endpoint(client: AsyncClient):
    """Verify GET /api/v1/health returns 200."""
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["version"] == "0.2.0"
    # default_model should be configured (non-empty string), not a specific hardcoded value
    assert "default_model" in data
    assert isinstance(data["default_model"], str)
    assert len(data["default_model"]) > 0


@pytest.mark.asyncio
async def test_startup_checks_database_without_creating_tables(monkeypatch):
    checks = []

    async def database_is_available():
        checks.append(True)
        return True

    def unexpected_create_all(*args, **kwargs):
        raise AssertionError("Application startup must not create database tables.")

    monkeypatch.setattr(main, "check_db_health", database_is_available)
    monkeypatch.setattr(Base.metadata, "create_all", unexpected_create_all)

    async with main.lifespan(main.app):
        assert checks == [True]


@pytest.mark.asyncio
async def test_startup_fails_when_database_is_unavailable(monkeypatch):
    async def database_is_unavailable():
        return False

    monkeypatch.setattr(main, "check_db_health", database_is_unavailable)

    with pytest.raises(RuntimeError, match="Database is unavailable"):
        async with main.lifespan(main.app):
            pass
