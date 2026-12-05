"""Regression tests for retired/legacy approval records.

The ``TRIGGER_N8N_WORKFLOW`` action type was removed during the architecture
restoration phase, but historical approval rows remain in the database. Those
rows must stay visible for audit, keep their original status/timestamps/details,
and must never be approved, rejected, recovered, retried, or executed.
"""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.approval import (
    ApprovalRequest,
    compute_canonical_payload_hash,
)
from app.models.user import User
from app.services.approval_service import (
    ALLOWED_ACTION_TYPES,
    RETIRED_ACTION_TYPES,
    ApprovalService,
    LegacyActionTypeError,
)

LEGACY_ACTION = "TRIGGER_N8N_WORKFLOW"


async def _create_legacy_approval(
    db_session: AsyncSession,
    user_id: str,
    status: str = "PENDING",
) -> ApprovalRequest:
    """Insert a historical legacy approval directly, bypassing the whitelist.

    Phase 1 blocks creating new ``TRIGGER_N8N_WORKFLOW`` requests, but old rows
    still exist, which is exactly what these tests reproduce.
    """
    payload = {"workflow_id": "daily_email", "workflow_name": "Daily Email"}
    approval = ApprovalRequest(
        user_id=user_id,
        action_type=LEGACY_ACTION,
        summary="Legacy daily email workflow trigger",
        proposed_payload=payload,
        payload_hash=compute_canonical_payload_hash(payload),
        status=status,
    )
    db_session.add(approval)
    await db_session.commit()
    await db_session.refresh(approval)
    return approval


@pytest.mark.asyncio
async def test_legacy_approval_is_listed_with_original_details(
    client: AsyncClient, db_session: AsyncSession, test_user: User
):
    approval = await _create_legacy_approval(db_session, test_user.id)

    res = await client.get("/api/v1/approvals")
    assert res.status_code == 200

    row = next(r for r in res.json() if r["id"] == approval.id)
    assert row["action_type"] == LEGACY_ACTION
    assert row["status"] == "PENDING"
    assert row["summary"] == "Legacy daily email workflow trigger"
    assert row["proposed_payload"]["workflow_id"] == "daily_email"
    assert row["created_at"]
    assert row["updated_at"]


@pytest.mark.asyncio
async def test_legacy_approval_cannot_be_approved(
    client: AsyncClient, db_session: AsyncSession, test_user: User
):
    approval = await _create_legacy_approval(db_session, test_user.id)

    res = await client.post(f"/api/v1/approvals/{approval.id}/approve")
    assert res.status_code == 400
    assert "retired" in res.json()["detail"].lower()

    await db_session.refresh(approval)
    assert approval.status == "PENDING"
    assert approval.resolved_at is None
    assert approval.executed_at is None


@pytest.mark.asyncio
async def test_legacy_approval_cannot_be_rejected(
    client: AsyncClient, db_session: AsyncSession, test_user: User
):
    approval = await _create_legacy_approval(db_session, test_user.id)

    res = await client.post(f"/api/v1/approvals/{approval.id}/reject")
    assert res.status_code == 400

    await db_session.refresh(approval)
    assert approval.status == "PENDING"


@pytest.mark.asyncio
async def test_legacy_approval_cannot_be_recovered_or_retried(
    client: AsyncClient, db_session: AsyncSession, test_user: User
):
    approval = await _create_legacy_approval(db_session, test_user.id, status="EXECUTING")

    res = await client.post(f"/api/v1/approvals/{approval.id}/recover")
    assert res.status_code == 400
    assert "retired" in res.json()["detail"].lower()

    await db_session.refresh(approval)
    assert approval.status == "EXECUTING"


@pytest.mark.asyncio
async def test_legacy_approval_service_blocks_execution(
    db_session: AsyncSession, test_user: User
):
    approval = await _create_legacy_approval(db_session, test_user.id, status="APPROVED")

    with pytest.raises(LegacyActionTypeError):
        await ApprovalService.execute_approved_action(
            session=db_session,
            user_id=test_user.id,
            request_id=approval.id,
        )

    await db_session.refresh(approval)
    assert approval.status == "APPROVED"


def test_current_action_types_are_not_retired():
    assert LEGACY_ACTION in RETIRED_ACTION_TYPES
    assert "SEND_EMAIL" in ALLOWED_ACTION_TYPES
    assert "DRAFT_EMAIL" in ALLOWED_ACTION_TYPES
    assert "SEND_EMAIL" not in RETIRED_ACTION_TYPES
    assert "DRAFT_EMAIL" not in RETIRED_ACTION_TYPES
