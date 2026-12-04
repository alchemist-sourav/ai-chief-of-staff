"""Olostep Email Context Enrichment API.

Optional, user-initiated web research for email topics. All endpoints require
authentication and operate on the current user only. Olostep is never invoked
automatically and never receives private email bodies or OAuth tokens.
"""

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_current_user
from app.models.user import User
from app.services.olostep_service import (
    OlostepService,
    OlostepResult,
    OlostepError,
    OlostepConfigurationError,
    OlostepURLRejectedError,
    validate_url,
)

logger = logging.getLogger("ai_chief_of_staff.olostep_api")

router = APIRouter(prefix="/olostep", tags=["Olostep Enrichment"])


def _get_olostep_service() -> OlostepService:
    return OlostepService()


@router.get(
    "/status",
    summary="Olostep enrichment configuration status",
    description="Return whether Olostep enrichment is enabled and available "
    "(no secrets exposed).",
)
async def olostep_status(
    current_user: User = Depends(get_current_user),
    service: OlostepService = Depends(_get_olostep_service),
) -> Dict[str, Any]:
    """Public read-only status of the Olostep integration for the current user."""
    return {
        "enabled": service.is_enabled,
        "available": service.is_enabled,
        "configured": bool(service.api_key),
        "base_url_configured": bool(service.base_url.strip()),
    }


@router.post(
    "/enrich",
    summary="Enrich an email topic with web context",
    description="Run an Olostep search for a topic and optionally scrape a "
    "user-approved public URL. Returns a research summary, extracted facts, "
    "and sources. Never sends private email content or OAuth tokens.",
)
async def olostep_enrich(
    topic: str = Query(..., min_length=1, max_length=500, description="Topic or query to research."),
    approved_url: Optional[str] = Query(
        None,
        description="User-approved public URL to scrape for deeper detail.",
    ),
    current_user: User = Depends(get_current_user),
    service: OlostepService = Depends(_get_olostep_service),
) -> Dict[str, Any]:
    """Enrich an email topic with optional web context.

    Requires explicit user initiation. Only the topic string and an optional
    user-approved URL are sent to Olostep.
    """
    try:
        result = await service.enrich_topic(topic.strip(), approved_url=approved_url)
    except OlostepConfigurationError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(e),
        )
    except OlostepError as e:
        logger.error(f"Olostep enrichment failed for user {current_user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Olostep enrichment failed.",
        )
    except Exception as e:  # pragma: no cover - defensive
        logger.exception(f"Unexpected Olostep enrichment error for user {current_user.id}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred during enrichment.",
        )

    return result.to_dict()


@router.post(
    "/validate-url",
    summary="Validate a URL for scraping without fetching it",
    description="SSRF-safety check for a candidate scrape URL. Returns whether "
    "the URL is allowed and a normalized form. No network request is made.",
)
async def olostep_validate_url(
    url: str = Query(..., min_length=1, description="URL to validate."),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Validate a URL's safety for scraping (no network call)."""
    try:
        safe_url = validate_url(url)
        return {
            "allowed": True,
            "normalized_url": safe_url,
        }
    except OlostepURLRejectedError as e:
        return {
            "allowed": False,
            "reason": str(e),
        }
