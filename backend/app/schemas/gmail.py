from typing import Any, List, Optional
from datetime import datetime
from pydantic import BaseModel


class EmailHeader(BaseModel):
    name: str
    value: str


class EmailSummary(BaseModel):
    """Summary metadata for a Gmail email (used in /emails list endpoint)."""

    id: str
    thread_id: str
    subject: str
    sender: str
    recipient: str
    date: str  # ISO format datetime string
    snippet: str
    labels: List[str]
    importance: str = "normal"


class EmailFull(BaseModel):
    """Full email content (used in /emails/{email_id} endpoint)."""

    id: str
    thread_id: str
    subject: str
    sender: str
    recipient: str
    date: datetime  # datetime object
    date_raw: Optional[str] = None
    body: str = ""
    body_html: Optional[str] = None
    labels: List[str]
    snippet: str = ""


class EmailClassificationSummary(BaseModel):
    """Stored AI classification for a synced email."""

    category: str
    confidence: float
    reason: Optional[str] = None
    summary: Optional[str] = None
    action_items: Optional[List[Any]] = None
    deadlines: Optional[List[Any]] = None
    suggested_action: Optional[str] = None
    reply_required: bool = False


class SyncedEmail(BaseModel):
    """A persisted email with its stored classification (dashboard listing)."""

    id: str
    thread_id: Optional[str] = None
    subject: Optional[str] = None
    sender: Optional[str] = None
    recipient: Optional[str] = None
    date: Optional[str] = None
    snippet: Optional[str] = None
    labels: List[str] = []
    importance: str = "normal"
    classification: Optional[EmailClassificationSummary] = None
