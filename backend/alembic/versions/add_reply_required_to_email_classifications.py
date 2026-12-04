"""Add reply_required to email_classifications

Revision ID: add_reply_required
Revises: add_email_intelligence
Create Date: 2026-12-03

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "add_reply_required"
down_revision: Union[str, Sequence[str], None] = "add_email_intelligence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("email_classifications") as batch_op:
        batch_op.add_column(
            sa.Column(
                "reply_required",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("email_classifications") as batch_op:
        batch_op.drop_column("reply_required")
