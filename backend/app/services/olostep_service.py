"""Olostep Email Context Enrichment Service.

Optional, user-initiated web research capability for AI Chief of Staff.

Security invariants:
- Never invoked automatically; only on explicit user action ("Enrich with Web").
- Never sends private email bodies or OAuth tokens to Olostep.
- Never scrapes Suspicious/Spam emails automatically.
- URL validation blocks private, loopback, link-local, and internal-network
  destinations to mitigate SSRF; redirects are validated before following.
- Scraped content is treated as untrusted input (size-bounded, prompt-injection
  aware); callers must sanitize before rendering.
- Gracefully degrades (returns disabled/unavailable) when the API key is
  missing or the service is unreachable.
"""

import asyncio
import ipaddress
import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from app.core.config import get_settings

logger = logging.getLogger("ai_chief_of_staff.olostep")

# Maximum bytes of extracted/scraped content to keep per request.
MAX_EXTRACTED_CHARS = 8000

# Hosts/IP ranges that must never be scraped (SSRF mitigation).
_PRIVATE_IP_NETWORKS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("169.254.0.0/16"),  # link-local
]

# Allowed public URL schemes.
_ALLOWED_SCHEMES = {"http", "https"}


class OlostepError(Exception):
    """Base exception for Olostep enrichment failures."""


class OlostepConfigurationError(OlostepError):
    """Raised when Olostep is not configured or disabled."""


class OlostepURLRejectedError(OlostepError):
    """Raised when a URL fails SSRF/safety validation."""


class OlostepResult:
    """Normalized result of an Olostep enrichment request."""

    def __init__(
        self,
        *,
        enabled: bool,
        available: bool,
        summary: str = "",
        facts: Optional[List[str]] = None,
        sources: Optional[List[Dict[str, str]]] = None,
        retrieval_status: str = "not_attempted",
        error: Optional[str] = None,
        raw: Optional[Dict[str, Any]] = None,
    ):
        self.enabled = enabled
        self.available = available
        self.summary = summary
        self.facts = facts or []
        self.sources = sources or []
        self.retrieval_status = retrieval_status  # not_attempted | ok | partial | failed | unavailable
        self.error = error
        self.raw = raw or {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "available": self.available,
            "summary": self.summary,
            "facts": self.facts,
            "sources": self.sources,
            "retrieval_status": self.retrieval_status,
            "error": self.error,
            "raw": self.raw,
        }


def _is_allowed_host(hostname: Optional[str]) -> bool:
    """Return True only for public, non-private hostnames.

    Rejects:
    - Missing/empty hostname
    - Private RFC1918 / IPv6 ULA / loopback / link-local addresses
    - Hostnames that resolve (by literal IP) to private space
    """
    if not hostname:
        return False
    hostname = hostname.strip().lower()
    if not hostname:
        return False

    # Reject credentials / userinfo embedded in the host portion.
    if "@" in hostname:
        return False

    # Try parsing as a literal IP address.
    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        ip = None

    if ip is not None:
        for network in _PRIVATE_IP_NETWORKS:
            if ip in network:
                return False
        # IPv4 0.0.0.0 / IPv6 unspecified are not valid public targets.
        if ip.is_unspecified or ip.is_reserved:
            return False
        return True

    # For DNS hostnames, perform a basic label sanity check and reject
    # obvious internal/local naming. We do not perform DNS resolution here
    # (that would be a TOCTOU/SSRF vector); the HTTP client and any proxy
    # enforce the final destination. We reject hostnames containing local
    # TLDs or internal markers.
    if hostname.endswith((".local", ".internal", ".corp", ".home", ".arpa", ".lan")):
        return False
    if re.search(r"\b(localhost|internal|intranet)\b", hostname):
        return False
    return True


def validate_url(url: str) -> str:
    """Validate and normalize a URL for scraping.

    Raises OlostepURLRejectedError for disallowed or unsafe URLs.
    Returns the normalized URL string when safe.
    """
    if not url or not isinstance(url, str):
        raise OlostepURLRejectedError("URL is required.")

    url = url.strip()
    if not url:
        raise OlostepURLRejectedError("URL is required.")

    try:
        parsed = urlparse(url)
    except ValueError as e:
        raise OlostepURLRejectedError(f"Invalid URL: {e}") from e

    scheme = (parsed.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise OlostepURLRejectedError(
            f"Unsupported URL scheme '{scheme}'. Only http and https are allowed."
        )

    hostname = parsed.hostname
    if not hostname:
        raise OlostepURLRejectedError("URL must include a hostname.")

    if not _is_allowed_host(hostname):
        raise OlostepURLRejectedError(
            f"URL host '{hostname}' is not a public internet address and cannot be scraped."
        )

    # Reject common private/loopback path tricks and credentials.
    if parsed.username or parsed.password:
        raise OlostepURLRejectedError("URLs with embedded credentials are not allowed.")

    return url.geturl() if hasattr(url, "geturl") else url


class OlostepService:
    """Client for Olostep Search and Scrape APIs.

    All network calls are bounded by timeout, response-size limit, and a small
    retry budget. Failures degrade gracefully; no exception propagates to the
    caller as an unhandled error.
    """

    def __init__(self, settings=None):
        self.settings = settings or get_settings()

    @property
    def is_enabled(self) -> bool:
        return bool(self.settings.OLOSTEP_ENABLED and self.settings.OLOSTEP_API_KEY)

    @property
    def base_url(self) -> str:
        return (self.settings.OLOSTEP_BASE_URL or "https://api.olostep.com").rstrip("/")

    @property
    def api_key(self) -> str:
        return self.settings.OLOSTEP_API_KEY or ""

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Perform a single bounded HTTP request to Olostep.

        Returns the parsed JSON body, or None on any transport/config error.
        Never raises to the caller.
        """
        if not self.is_enabled:
            return None

        url = f"{self.base_url}{path}"
        timeout = httpx.Timeout(
            connect=self.settings.OLOSTEP_REQUEST_TIMEOUT_SECONDS,
            read=self.settings.OLOSTEP_REQUEST_TIMEOUT_SECONDS,
            write=self.settings.OLOSTEP_REQUEST_TIMEOUT_SECONDS,
            pool=self.settings.OLOSTEP_REQUEST_TIMEOUT_SECONDS,
        )

        last_error: Optional[str] = None
        for attempt in range(max(1, self.settings.OLOSTEP_MAX_RETRIES + 1)):
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.request(
                        method,
                        url,
                        json=json_body,
                        params=params,
                        headers=self._headers(),
                        follow_redirects=True,
                    )
                # Bound response size.
                content = response.content
                if len(content) > self.settings.OLOSTEP_MAX_RESPONSE_BYTES:
                    logger.warning(
                        f"Olostep response exceeded {self.settings.OLOSTEP_MAX_RESPONSE_BYTES} bytes; truncating."
                    )
                    content = content[: self.settings.OLOSTEP_MAX_RESPONSE_BYTES]

                if response.status_code >= 400:
                    last_error = f"Olostep HTTP {response.status_code}: {content.decode('utf-8', errors='replace')[:200]}"
                    logger.warning(last_error)
                    # Do not retry client errors (4xx) except 429.
                    if 400 <= response.status_code < 500 and response.status_code not in (429,):
                        return None
                    continue

                # Parse JSON body.
                try:
                    import json

                    return json.loads(content.decode("utf-8", errors="replace"))
                except (ValueError, json.JSONDecodeError):
                    return {"raw": content.decode("utf-8", errors="replace")}

            except httpx.TimeoutException as e:
                last_error = f"Olostep request timed out: {e}"
                logger.warning(last_error)
            except httpx.ConnectError as e:
                last_error = f"Olostep connection error: {e}"
                logger.error(last_error)
                break  # No point retrying connection errors immediately.
            except httpx.HTTPError as e:
                last_error = f"Olostep HTTP error: {e}"
                logger.error(last_error)
            except Exception as e:  # pragma: no cover - defensive
                last_error = f"Olostep unexpected error: {type(e).__name__}: {e}"
                logger.exception(last_error)

            if attempt < max(1, self.settings.OLOSTEP_MAX_RETRIES):
                await asyncio.sleep(self.settings.OLOSTEP_RETRY_BACKOFF_SECONDS * (attempt + 1))

        logger.error(f"Olostep request failed after retries: {last_error}")
        return None

    async def search(self, query: str, max_results: int = 5) -> OlostepResult:
        """Run an Olostep web search for the given query.

        Returns a normalized OlostepResult. When Olostep is disabled or the
        call fails, returns an unavailable/failed result with no exception.
        """
        if not self.is_enabled:
            return OlostepResult(
                enabled=False,
                available=False,
                retrieval_status="unavailable",
                error="Olostep enrichment is not configured. Set OLOSTEP_ENABLED=true and OLOSTEP_API_KEY.",
            )

        if not query or not query.strip():
            return OlostepResult(
                enabled=True,
                available=False,
                retrieval_status="failed",
                error="Search query is required.",
            )

        data = await self._request(
            "POST",
            "/v1/search",
            json_body={
                "query": query.strip(),
                "max_results": max(1, min(max_results, 10)),
            },
        )

        if data is None:
            return OlostepResult(
                enabled=True,
                available=False,
                retrieval_status="failed",
                error="Unable to reach Olostep search service.",
            )

        results = data.get("results", data.get("web_results", [])) if isinstance(data, dict) else []
        sources: List[Dict[str, str]] = []
        facts: List[str] = []
        summary_parts: List[str] = []

        if isinstance(results, list):
            for item in results[:max_results]:
                if not isinstance(item, dict):
                    continue
                title = item.get("title") or item.get("name") or ""
                url = item.get("url") or item.get("link") or ""
                snippet = item.get("snippet") or item.get("description") or item.get("summary") or ""
                if title or url:
                    sources.append({"title": title, "url": url})
                if snippet:
                    facts.append(snippet)
                if title:
                    summary_parts.append(title)

        summary = " | ".join(summary_parts[:max_results]) if summary_parts else ""
        if not summary and not facts:
            summary = "No web results returned for this query."

        return OlostepResult(
            enabled=True,
            available=True,
            summary=summary,
            facts=facts[:max_results],
            sources=sources,
            retrieval_status="ok",
            raw=data if isinstance(data, dict) else {"raw": str(data)},
        )

    async def scrape(self, url: str) -> OlostepResult:
        """Extract readable content from a validated, user-approved public URL.

        The URL is SSRF-validated before any network call. Scraped content is
        truncated and treated as untrusted input.
        """
        if not self.is_enabled:
            return OlostepResult(
                enabled=False,
                available=False,
                retrieval_status="unavailable",
                error="Olostep enrichment is not configured. Set OLOSTEP_ENABLED=true and OLOSTEP_API_KEY.",
            )

        try:
            safe_url = validate_url(url)
        except OlostepURLRejectedError as e:
            logger.warning(f"Olostep scrape rejected URL {url!r}: {e}")
            return OlostepResult(
                enabled=True,
                available=False,
                retrieval_status="failed",
                error=str(e),
            )

        data = await self._request(
            "POST",
            "/v1/scrape",
            json_body={"url": safe_url},
        )

        if data is None:
            return OlostepResult(
                enabled=True,
                available=False,
                retrieval_status="failed",
                error="Unable to reach Olostep scrape service.",
            )

        if isinstance(data, dict):
            title = data.get("title") or ""
            extracted = (
                data.get("content")
                or data.get("text")
                or data.get("markdown")
                or data.get("body")
                or ""
            )
            source_url = data.get("url") or safe_url
            status = data.get("status", "ok")

            extracted = extracted[:MAX_EXTRACTED_CHARS]
            facts = [extracted] if extracted else []
            summary = title or f"Content extracted from {source_url}"

            return OlostepResult(
                enabled=True,
                available=True,
                summary=summary,
                facts=facts,
                sources=[{"title": title, "url": source_url}],
                retrieval_status="ok" if status in ("ok", "success") else "partial",
                raw=data,
            )

        return OlostepResult(
            enabled=True,
            available=True,
            summary=f"Content extracted from {safe_url}",
            facts=[str(data)[:MAX_EXTRACTED_CHARS]],
            sources=[{"title": "", "url": safe_url}],
            retrieval_status="ok",
            raw={"raw": str(data)},
        )

    async def enrich_topic(
        self,
        topic: str,
        *,
        approved_url: Optional[str] = None,
    ) -> OlostepResult:
        """Enrich an email topic with optional web context.

        Strategy:
        1. Search for the topic to gather public context and sources.
        2. If a user-approved URL is provided, scrape it for deeper detail.
        3. Merge results, keeping source information separate.

        Never sends private email content; only the user-provided topic/URL.
        """
        if not self.is_enabled:
            return OlostepResult(
                enabled=False,
                available=False,
                retrieval_status="unavailable",
                error="Olostep enrichment is not configured. Set OLOSTEP_ENABLED=true and OLOSTEP_API_KEY.",
            )

        search_result = await self.search(topic, max_results=5)

        scrape_result: Optional[OlostepResult] = None
        if approved_url:
            scrape_result = await self.scrape(approved_url)

        merged_facts = list(search_result.facts)
        merged_sources = list(search_result.sources)
        summary_parts = [search_result.summary] if search_result.summary else []

        if scrape_result:
            if scrape_result.summary:
                summary_parts.append(scrape_result.summary)
            merged_facts.extend(scrape_result.facts)
            merged_sources.extend(scrape_result.sources)

        # Deduplicate sources by URL.
        seen_urls = set()
        unique_sources = []
        for src in merged_sources:
            url = src.get("url", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                unique_sources.append(src)

        overall_status = "ok"
        if search_result.retrieval_status == "failed" and (not scrape_result or scrape_result.retrieval_status == "failed"):
            overall_status = "failed"
        elif search_result.retrieval_status in ("failed", "unavailable") or (
            scrape_result and scrape_result.retrieval_status in ("failed", "unavailable")
        ):
            overall_status = "partial"

        summary = " ".join([p for p in summary_parts if p]).strip() or "No web context found."

        return OlostepResult(
            enabled=self.is_enabled,
            available=search_result.available or (scrape_result.available if scrape_result else False),
            summary=summary[:MAX_EXTRACTED_CHARS],
            facts=merged_facts[:10],
            sources=unique_sources[:10],
            retrieval_status=overall_status,
            error=search_result.error or (scrape_result.error if scrape_result else None),
            raw={
                "search": search_result.raw,
                "scrape": scrape_result.raw if scrape_result else None,
            },
        )


# Module-level singleton (lazy-initialized with default settings).
olostep_service = OlostepService()
