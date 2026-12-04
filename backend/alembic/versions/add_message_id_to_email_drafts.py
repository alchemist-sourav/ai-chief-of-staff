"""Add message_id to email_drafts

Revision ID: add_message_id_to_email_drafts
Revises: add_reply_required
Create Date: 2026-12-04

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'add_message_id_to_email_drafts'
down_revision: Union[str, Sequence[str], None] = 'add_reply_required'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("email_drafts") as batch_op:
        batch_op.add_column(
            sa.Column("message_id", sa.String(length=255), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("email_drafts") as batch_op:
        batch_op.drop_column("message_id")
