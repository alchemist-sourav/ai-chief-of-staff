from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
from sqlalchemy import String, Text, DateTime, JSON, ForeignKey, Index, BigInteger
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, generate_uuid


class Email(Base, TimestampMixin):
    """Persisted Gmail message for a user."""
    __tablename__ = "emails"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    gmail_message_id: Mapped[str] = mapped_column(String(255), nullable=False)
    gmail_thread_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    subject: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    sender: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    recipients: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    received_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    snippet: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    body_html: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    labels: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    is_read: Mapped[bool] = mapped_column(default=False, nullable=False)
    sync_cursor: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="emails")
    classification: Mapped[Optional["EmailClassification"]] = relationship(
        "EmailClassification", back_populates="email", uselist=False, cascade="all, delete-orphan"
    )
    draft: Mapped[Optional["EmailDraft"]] = relationship(
        "EmailDraft", back_populates="email", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_emails_user_gmail_id", "user_id", "gmail_message_id", unique=True),
        Index("ix_emails_user_thread", "user_id", "gmail_thread_id"),
        Index("ix_emails_user_received", "user_id", "received_at"),
    )


class EmailClassification(Base, TimestampMixin):
    """AI classification result for an email."""
    __tablename__ = "email_classifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    email_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("emails.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    category: Mapped[str] = mapped_column(String(20), nullable=False)  # important, normal, spam, suspicious
    confidence: Mapped[float] = mapped_column(nullable=False)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    action_items: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSON, nullable=True)
    deadlines: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSON, nullable=True)
    suggested_action: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    reply_required: Mapped[bool] = mapped_column(default=False, nullable=False)
    analyzed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    analysis_version: Mapped[int] = mapped_column(default=1, nullable=False)

    # Relationships
    email: Mapped["Email"] = relationship("Email", back_populates="classification")
    user: Mapped["User"] = relationship("User", back_populates="email_classifications")


class EmailSyncState(Base, TimestampMixin):
    """Per-user Gmail synchronization state."""
    __tablename__ = "email_sync_states"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    last_history_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    last_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    last_sync_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    emails_processed: Mapped[int] = mapped_column(default=0, nullable=False)

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="email_sync_state")


class EmailDraft(Base, TimestampMixin):
    """AI-generated email draft pending user review/approval."""
    __tablename__ = "email_drafts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    email_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("emails.id", ondelete="SET NULL"), unique=True, nullable=True
    )
    thread_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    recipient: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[str] = mapped_column(String(500), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    body_html: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    message_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    approval_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("approval_requests.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)  # draft, approved, sent, failed

    # Relationships
    email: Mapped[Optional["Email"]] = relationship("Email", back_populates="draft")
    approval: Mapped[Optional["ApprovalRequest"]] = relationship("ApprovalRequest", back_populates="draft")
    user: Mapped["User"] = relationship("User", back_populates="email_drafts")


# Update User model to include new relationships
# This will be done by adding to the User model in user.py