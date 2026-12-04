"""Regression tests for Olostep Email Context Enrichment.

Covers:
- URL validation / SSRF protection (public vs private/loopback/internal)
- Disabled / unconfigured Olostep degrades gracefully
- Search and scrape success/failure paths
- Enrich topic merging search + scrape
- API status and enrich endpoints
"""

import pytest
from httpx import AsyncClient

from app.services.olostep_service import (
    OlostepService,
    OlostepResult,
    validate_url,
    OlostepURLRejectedError,
)


# ---------------------------------------------------------------------------
# URL validation / SSRF protection
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/page",
        "http://example.com/page",
        "https://sub.example.com/path?q=1",
    ],
    ids=["https", "http", "subdomain-with-query"],
)
def test_validate_url_allows_public_https(url):
    """Public HTTPS/HTTP URLs are allowed and normalized."""
    result = validate_url(url)
    assert result.startswith("http")


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "https://127.0.0.1/admin",
        "http://localhost:5678/",
        "https://[::1]/",
        "http://10.0.0.1/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/",
        "http://internal.example.local/",
        "http://intranet.corp/",
        "http://example.arpa/",
    ],
    ids=[
        "ipv4-loopback",
        "ipv4-loopback-https",
        "localhost",
        "ipv6-loopback",
        "rfc1918-10",
        "rfc1918-172",
        "rfc1918-192",
        "link-local",
        "local-tld",
        "corp-tld",
        "arpa-tld",
    ],
)
def test_validate_url_rejects_private_and_loopback(url):
    """Private, loopback, link-local, and internal hostnames are rejected."""
    with pytest.raises(OlostepURLRejectedError):
        validate_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/",
        "javascript:alert(1)",
        "mailto:test@example.com",
        "file:///etc/passwd",
    ],
    ids=["ftp", "javascript", "mailto", "file"],
)
def test_validate_url_rejects_unsafe_schemes(url):
    """Only http and https schemes are allowed."""
    with pytest.raises(OlostepURLRejectedError):
        validate_url(url)


def test_validate_url_rejects_embedded_credentials():
    """URLs with embedded user:pass credentials are rejected."""
    with pytest.raises(OlostepURLRejectedError):
        validate_url("https://user:pass@example.com/")


def test_validate_url_rejects_empty():
    """Empty or missing URLs are rejected."""
    with pytest.raises(OlostepURLRejectedError):
        validate_url("")
    with pytest.raises(OlostepURLRejectedError):
        validate_url("   ")


# ---------------------------------------------------------------------------
# Service-level behavior (mocked network)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_service_disabled_when_not_configured(monkeypatch):
    """OlostepService reports disabled when not enabled or no API key."""
    monkeypatch.setenv("OLOSTEP_ENABLED", "0")
    monkeypatch.setenv("OLOSTEP_API_KEY", "")
    from app.core.config import get_settings
    get_settings.cache_clear()
    service = OlostepService()
    assert service.is_enabled is False


@pytest.mark.asyncio
async def test_enrich_topic_disabled_returns_unavailable(monkeypatch):
    """enrich_topic returns unavailable when Olostep is not configured."""
    monkeypatch.setenv("OLOSTEP_ENABLED", "0")
    monkeypatch.setenv("OLOSTEP_API_KEY", "")
    from app.core.config import get_settings
    get_settings.cache_clear()
    service = OlostepService()
    result = await service.enrich_topic("contract review")
    assert result.enabled is False
    assert result.available is False
    assert result.retrieval_status == "unavailable"
    assert "not configured" in (result.error or "")


@pytest.mark.asyncio
async def test_search_success(monkeypatch):
    """Search returns normalized sources, facts, and summary."""
    service = OlostepService()
    # Force enabled without network by monkeypatching _request.
    async def fake_request(method, path, *, json_body=None, params=None):
        return {
            "results": [
                {"title": "Contract Review Guide", "url": "https://example.com/guide", "snippet": "Review contracts carefully."},
                {"title": "Negotiation Tips", "url": "https://example.com/tips", "snippet": "Know your BATNA."},
            ],
        }

    monkeypatch.setattr(service, "_request", fake_request)
    # Pretend configured.
    service.settings.OLOSTEP_ENABLED = True
    service.settings.OLOSTEP_API_KEY = "test-key"

    result = await service.search("contract review", max_results=5)
    assert result.available is True
    assert result.retrieval_status == "ok"
    assert len(result.sources) == 2
    assert result.sources[0]["title"] == "Contract Review Guide"
    assert result.sources[0]["url"] == "https://example.com/guide"
    assert "Review contracts carefully." in result.facts


@pytest.mark.asyncio
async def test_search_failure_returns_failed(monkeypatch):
    """Search failure returns failed status without raising."""
    service = OlostepService()
    service.settings.OLOSTEP_ENABLED = True
    service.settings.OLOSTEP_API_KEY = "test-key"

    async def fake_request(method, path, *, json_body=None, params=None):
        return None  # transport failure

    monkeypatch.setattr(service, "_request", fake_request)
    result = await service.search("anything")
    assert result.available is False
    assert result.retrieval_status == "failed"
    assert result.error is not None


@pytest.mark.asyncio
async def test_scrape_success(monkeypatch):
    """Scrape extracts content from a validated public URL."""
    service = OlostepService()
    service.settings.OLOSTEP_ENABLED = True
    service.settings.OLOSTEP_API_KEY = "test-key"

    async def fake_request(method, path, *, json_body=None, params=None):
        assert json_body["url"] == "https://example.com/page"
        return {
            "title": "Example Page",
            "url": "https://example.com/page",
            "content": "This is the extracted article content.",
            "status": "ok",
        }

    monkeypatch.setattr(service, "_request", fake_request)
    result = await service.scrape("https://example.com/page")
    assert result.available is True
    assert result.retrieval_status == "ok"
    assert result.summary == "Example Page"
    assert "This is the extracted article content." in result.facts[0]
    assert result.sources[0]["url"] == "https://example.com/page"


@pytest.mark.asyncio
async def test_scrape_rejects_private_url(monkeypatch):
    """Scrape rejects a private URL without making a network call."""
    service = OlostepService()
    service.settings.OLOSTEP_ENABLED = True
    service.settings.OLOSTEP_API_KEY = "test-key"

    called = False

    async def fake_request(method, path, *, json_body=None, params=None):
        nonlocal called
        called = True
        return {}

    monkeypatch.setattr(service, "_request", fake_request)
    result = await service.scrape("http://127.0.0.1/admin")
    assert called is False
    assert result.available is False
    assert result.retrieval_status == "failed"
    assert result.error is not None


@pytest.mark.asyncio
async def test_enrich_topic_merges_search_and_scrape(monkeypatch):
    """enrich_topic merges search results with an approved scrape URL."""
    service = OlostepService()
    service.settings.OLOSTEP_ENABLED = True
    service.settings.OLOSTEP_API_KEY = "test-key"

    async def fake_request(method, path, *, json_body=None, params=None):
        if path.endswith("/search"):
            return {
                "results": [
                    {"title": "Vendor X", "url": "https://vendorx.com/", "snippet": "Vendor X provides services."},
                ],
            }
        if path.endswith("/scrape"):
            return {
                "title": "Pricing Page",
                "url": "https://vendorx.com/pricing",
                "content": "Pricing starts at $99/month.",
                "status": "ok",
            }
        return {}

    monkeypatch.setattr(service, "_request", fake_request)
    result = await service.enrich_topic("Vendor X services", approved_url="https://vendorx.com/pricing")
    assert result.available is True
    assert result.retrieval_status == "ok"
    assert len(result.sources) == 2
    assert any(s["url"] == "https://vendorx.com/pricing" for s in result.sources)
    assert any("Pricing starts at $99/month." in f for f in result.facts)


# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_olostep_status_endpoint(client: AsyncClient, monkeypatch):
    """GET /olostep/status returns configuration without secrets."""
    monkeypatch.setenv("OLOSTEP_ENABLED", "1")
    monkeypatch.setenv("OLOSTEP_API_KEY", "sk-test-12345")
    monkeypatch.setenv("OLOSTEP_BASE_URL", "https://api.olostep.com")
    from app.core.config import get_settings
    get_settings.cache_clear()

    response = await client.get("/api/v1/olostep/status")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["enabled"] is True
    assert data["configured"] is True
    # API key must never be returned.
    assert "api_key" not in data
    assert "OLOSTEP_API_KEY" not in str(data)


@pytest.mark.asyncio
async def test_olostep_status_disabled(client: AsyncClient, monkeypatch):
    """GET /olostep/status reports disabled when not configured."""
    monkeypatch.setenv("OLOSTEP_ENABLED", "0")
    monkeypatch.setenv("OLOSTEP_API_KEY", "")
    from app.core.config import get_settings
    get_settings.cache_clear()

    response = await client.get("/api/v1/olostep/status")
    assert response.status_code == 200
    data = response.json()
    assert data["enabled"] is False


@pytest.mark.asyncio
async def test_olostep_enrich_endpoint(client: AsyncClient, monkeypatch):
    """POST /olostep/enrich returns a normalized enrichment result."""
    monkeypatch.setenv("OLOSTEP_ENABLED", "1")
    monkeypatch.setenv("OLOSTEP_API_KEY", "sk-test-12345")
    from app.core.config import get_settings
    get_settings.cache_clear()

    from app.services.olostep_service import olostep_service, OlostepService

    async def fake_enrich(_self, topic, *, approved_url=None):
        return OlostepResult(
            enabled=True,
            available=True,
            summary="Vendor context found.",
            facts=["Vendor provides cloud services."],
            sources=[{"title": "Vendor", "url": "https://vendor.com/"}],
            retrieval_status="ok",
        )

    monkeypatch.setattr(OlostepService, "enrich_topic", fake_enrich)

    response = await client.post("/api/v1/olostep/enrich", params={"topic": "vendor context"})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["available"] is True
    assert data["summary"] == "Vendor context found."
    assert len(data["sources"]) == 1


@pytest.mark.asyncio
async def test_olostep_enrich_endpoint_unavailable(client: AsyncClient, monkeypatch):
    """POST /olostep/enrich degrades gracefully (200, unavailable) when not configured."""
    monkeypatch.setenv("OLOSTEP_ENABLED", "0")
    monkeypatch.setenv("OLOSTEP_API_KEY", "")
    from app.core.config import get_settings
    get_settings.cache_clear()

    response = await client.post("/api/v1/olostep/enrich", params={"topic": "x"})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["enabled"] is False
    assert data["available"] is False
    assert data["retrieval_status"] == "unavailable"


@pytest.mark.asyncio
async def test_olostep_validate_url_endpoint(client: AsyncClient):
    """POST /olostep/validate-url checks safety without network."""
    allowed = await client.post("/api/v1/olostep/validate-url", params={"url": "https://example.com/page"})
    assert allowed.status_code == 200
    assert allowed.json()["allowed"] is True

    rejected = await client.post("/api/v1/olostep/validate-url", params={"url": "http://127.0.0.1/"})
    assert rejected.status_code == 200
    assert rejected.json()["allowed"] is False
    assert rejected.json()["reason"] is not None
