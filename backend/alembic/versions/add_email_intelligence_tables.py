"""Add email intelligence tables

Revision ID: add_email_intelligence
Revises: 1123de272b71
Create Date: 2026-12-03

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'add_email_intelligence'
down_revision: Union[str, Sequence[str], None] = '1123de272b71'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Email sync states table
    op.execute("DROP TABLE IF EXISTS email_sync_states")
    op.execute("DROP TABLE IF EXISTS emails")
    op.execute("DROP TABLE IF EXISTS email_classifications")
    op.execute("DROP TABLE IF EXISTS email_drafts")
    
    op.create_table(
        "email_sync_states",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("last_history_id", sa.String(length=100), nullable=True),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sync_status", sa.String(length=20), nullable=True),
        sa.Column("last_sync_error", sa.Text(), nullable=True),
        sa.Column("emails_processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )

    # Emails table
    op.create_table(
        "emails",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("gmail_message_id", sa.String(length=255), nullable=False),
        sa.Column("gmail_thread_id", sa.String(length=255), nullable=True),
        sa.Column("subject", sa.String(length=500), nullable=True),
        sa.Column("sender", sa.String(length=255), nullable=True),
        sa.Column("recipients", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("snippet", sa.Text(), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("body_html", sa.Text(), nullable=True),
        sa.Column("labels", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("sync_cursor", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_emails_user_gmail_id", "emails", ["user_id", "gmail_message_id"], unique=True)
    op.create_index("ix_emails_user_thread", "emails", ["user_id", "gmail_thread_id"])
    op.create_index("ix_emails_user_received", "emails", ["user_id", "received_at"])

    # Email classifications table
    op.create_table(
        "email_classifications",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("email_id", sa.String(length=36), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("action_items", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("deadlines", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("suggested_action", sa.String(length=200), nullable=True),
        sa.Column("analyzed_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("analysis_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["email_id"], ["emails.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email_id", "analysis_version", name="uq_email_classification_version"),
    )
    op.create_index("ix_email_classifications_user", "email_classifications", ["user_id"])
    op.create_index("ix_email_classifications_category", "email_classifications", ["category"])

    # Email drafts table
    op.create_table(
        "email_drafts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("email_id", sa.String(length=36), nullable=True),
        sa.Column("thread_id", sa.String(length=255), nullable=True),
        sa.Column("recipient", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=500), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("body_html", sa.Text(), nullable=True),
        sa.Column("approval_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="draft"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["email_id"], ["emails.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approval_id"], ["approval_requests.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email_id", name="uq_email_draft_email"),
    )
    op.create_index("ix_email_drafts_user", "email_drafts", ["user_id"])
    op.create_index("ix_email_drafts_status", "email_drafts", ["status"])

    # Add draft relationship to approval_requests (use batch mode for SQLite)
    with op.batch_alter_table("approval_requests") as batch_op:
        batch_op.add_column(sa.Column("draft_id", sa.String(length=36), nullable=True))
        batch_op.create_foreign_key(
            "fk_approval_requests_draft",
            "email_drafts",
            ["draft_id"], ["id"],
            ondelete="SET NULL"
        )


def downgrade() -> None:
    # Remove draft relationship from approval_requests
    op.drop_constraint("fk_approval_requests_draft", "approval_requests", type_="foreignkey")
    op.drop_column("approval_requests", "draft_id")

    # Drop tables in reverse order
    op.drop_index("ix_email_drafts_status", table_name="email_drafts")
    op.drop_index("ix_email_drafts_user", table_name="email_drafts")
    op.drop_table("email_drafts")

    op.drop_index("ix_email_classifications_category", table_name="email_classifications")
    op.drop_index("ix_email_classifications_user", table_name="email_classifications")
    op.drop_table("email_classifications")

    op.drop_index("ix_emails_user_received", table_name="emails")
    op.drop_index("ix_emails_user_thread", table_name="emails")
    op.drop_index("ix_emails_user_gmail_id", table_name="emails")
    op.drop_table("emails")

    op.drop_table("email_sync_states")