"""Add Gmail OAuth fields to users table.

Revision ID: c6e8f9a0b1d2
Revises: bfd90a8a6a7b
Create Date: 2026-11-29 21:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c6e8f9a0b1d2"
down_revision: Union[str, Sequence[str], None] = "bfd90a8a6a7b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add Gmail OAuth columns to the users table."""
    op.add_column(
        "users",
        sa.Column(
            "gmail_access_token",
            sa.String(length=512),
            nullable=True,
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "gmail_refresh_token",
            sa.String(length=512),
            nullable=True,
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "gmail_connected_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "gmail_scope",
            sa.String(length=100),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Remove Gmail OAuth columns from the users table."""
    op.drop_column("users", "gmail_scope")
    op.drop_column("users", "gmail_connected_at")
    op.drop_column("users", "gmail_refresh_token")
    op.drop_column("users", "gmail_access_token")
