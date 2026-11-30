from typing import List, Optional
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
