"""Gmail API service for reading, parsing, and sending email.

Uses Google Gmail API with offline access (refresh tokens) to support
background operations. All tokens are decrypted via the encryption service
and never exposed to the frontend.

Scopes used:
  - https://www.googleapis.com/auth/gmail.readonly
  - https://www.googleapis.com/auth/gmail.send
"""

import asyncio
import base64
import binascii
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from typing import AsyncGenerator, Optional, Dict, Any, List

from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from sqlalchemy import update as sa_update, select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, async_session_factory
from app.services.encryption_service import decrypt_token, encrypt_token
from app.core.config import get_settings

settings = get_settings()
logger = logging.getLogger("ai_chief_of_staff.gmail_service")


def _safe_oauth_error_code(response: Any) -> str:
    """Extract only a short, known-safe OAuth error code from a provider response.

    Never return the raw response body: Google error bodies can include
    descriptive text and, in edge cases, sensitive request context. Only the
    top-level ``error`` code (e.g. ``invalid_grant``) is safe to log.
    """
    try:
        body = response.json()
    except Exception:
        return "unknown"
    if isinstance(body, dict):
        code = body.get("error")
        if isinstance(code, str) and code:
            return code[:64]
    return "unknown"


class GmailSendOutcomeUnknownError(Exception):
    """Raised when Gmail may have accepted a send but its outcome is unconfirmed.

    Callers must not retry automatically: the message may already have been
    delivered, and a retry could send a duplicate.
    """

    pass


# Maximum number of emails to process in a single sync batch
SYNC_BATCH_SIZE = 50

# Reuse a verified Gmail connection for a short period. Without this, a sync
# refreshes the OAuth token and calls getProfile for every single message.
CONNECTION_CACHE_SECONDS = 300

# Per-user sync locks to prevent concurrent syncs for the same user
_sync_locks: Dict[str, asyncio.Lock] = {}


def _get_sync_lock(user_id: str) -> asyncio.Lock:
    """Get or create a sync lock for a user."""
    if user_id not in _sync_locks:
        _sync_locks[user_id] = asyncio.Lock()
    return _sync_locks[user_id]


class GmailService:
    """Service for interacting with the Gmail API on behalf of a user."""

    def __init__(self, user_id: str, session: Optional[AsyncSession] = None):
        self.user_id = user_id
        self.session = session
        self._service = None
        self._connected_user = None
        self._connected_at: Optional[datetime] = None
        self._last_history_truncated = False

    @asynccontextmanager
    async def _db_session(self) -> AsyncGenerator[AsyncSession, None]:
        """Yield the caller-provided session, or a fresh factory session.

        Ensures GmailService operates on the same database as the caller
        (for example, the approval execution request) instead of a separate
        module-level engine, which previously caused connected-state mismatches
        between the Gmail status endpoint and GmailService.
        """
        if self.session is not None:
            yield self.session
        else:
            async with async_session_factory() as db_session:
                yield db_session

    async def _get_user_credentials(self) -> Optional[Dict[str, Any]]:
        """Decrypt and return Gmail API credentials for the authenticated user.

        Returns dict with 'access_token', 'refresh_token' (if available),
        and 'gmail_connected_at'. Returns None if no credentials are stored.
        """
        async with self._db_session() as db_session:
            from app.models.user import User
            user = await db_session.get(User, self.user_id)
            if not user or not user.gmail_access_token:
                logger.debug(f"User {self.user_id}: no user or no gmail_access_token stored")
                return None

            try:
                access_token = decrypt_token(user.gmail_access_token)

                refresh_token = (
                    decrypt_token(user.gmail_refresh_token)
                    if user.gmail_refresh_token
                    else None
                )

                connected_at = user.gmail_connected_at
            except Exception as e:
                logger.error(f"Failed to decrypt Gmail tokens for user {self.user_id}: {e}")
                return None

            logger.debug(f"User {self.user_id}: credentials decrypted successfully, connected_at={connected_at}")
            return {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "connected_at": connected_at,
                "user": user,
            }

    @staticmethod
    def _build_credentials(access_token: str, refresh_token: Optional[str]) -> Credentials:
        """Build a google.oauth2.credentials.Credentials object for Gmail API.

        The googleapiclient build() function requires a Credentials instance
        (not a raw access token string) so it can authorize requests and
        auto-refresh expired tokens.
        """
        return Credentials(
            token=access_token,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=settings.GOOGLE_CLIENT_ID or "",
            client_secret=settings.GOOGLE_CLIENT_SECRET or "",
            scopes=[
                "https://www.googleapis.com/auth/gmail.readonly",
                "https://www.googleapis.com/auth/gmail.send",
            ],
        )

    async def _build_service(self, credentials: Credentials):
        """Build a Gmail API service instance with the given credentials."""
        self._service = build(
            "gmail",
            "v1",
            credentials=credentials,
            static_discovery=False,
        )

    async def _refresh_access_token(self, refresh_token: str) -> Optional[Dict[str, Any]]:
        """Refresh the access token using the refresh token.

        Returns new token dict from Google, or None if refresh fails or
        refresh token is invalid/expired.
        """
        token_url = "https://oauth2.googleapis.com/token"
        payload = {
            "client_id": settings.GOOGLE_CLIENT_ID or "",
            "client_secret": settings.GOOGLE_CLIENT_SECRET or "",
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        }

        import httpx

        async with httpx.AsyncClient() as client:
            token_response = await client.post(token_url, data=payload)
            if token_response.status_code != 200:
                logger.error(
                    "Token refresh failed: status=%s error=%s",
                    token_response.status_code,
                    _safe_oauth_error_code(token_response),
                )
                return None

        return token_response.json()

    async def connect(self) -> Optional[Dict[str, Any]]:
        """Ensure Gmail service is connected for the user.

        Fetches decrypted credentials, refreshes the access token if needed,
        and builds a Gmail API service instance.

        Returns:
            Dict with 'service' (Gmail API instance) and 'user' (User entity),
            or None if no credentials are found or refresh fails.
        """
        now = datetime.now(timezone.utc)
        if (
            self._service is not None
            and self._connected_user is not None
            and self._connected_at is not None
            and (now - self._connected_at).total_seconds() < CONNECTION_CACHE_SECONDS
        ):
            return {"service": self._service, "user": self._connected_user}

        self._service = None
        self._connected_user = None
        self._connected_at = None

        creds = await self._get_user_credentials()
        if not creds:
            logger.warning(f"User {self.user_id} has no connected Gmail account")
            return None

        access_token = creds["access_token"]
        refresh_token = creds["refresh_token"]
        user = creds["user"]

        logger.debug(f"User {self.user_id}: connecting with access_token_len={len(access_token)}, refresh_token_len={len(refresh_token) if refresh_token else 0}")

        # If we have a refresh token, attempt to verify/refresh the access token
        if refresh_token:
            new_tokens = await self._refresh_access_token(refresh_token)
            if new_tokens:
                # Update stored tokens with refreshed values
                new_access = new_tokens.get("access_token")
                new_refresh = new_tokens.get("refresh_token")

                token_updates = {}

                if new_access:
                    token_updates["gmail_access_token"] = encrypt_token(new_access)

                # Preserve existing refresh token if Google does not return a new one.
                # This prevents erasing a valid refresh token when the token response
                # omits it (e.g., Google's token endpoint may omit refresh_token on some
                # rotations while still providing a valid new access token).
                if new_refresh:
                    token_updates["gmail_refresh_token"] = encrypt_token(new_refresh)
                elif refresh_token:
                    token_updates["gmail_refresh_token"] = encrypt_token(refresh_token)

                if token_updates:
                    async with self._db_session() as db_session:
                        from app.models.user import User

                        await db_session.execute(
                            sa_update(User)
                            .where(User.id == self.user_id)
                            .values(**token_updates)
                        )
                        await db_session.commit()

                if not new_access:
                    logger.error("Google token refresh returned no access token")
                    return None

                access_token = new_access
                logger.debug(f"User {self.user_id}: token refreshed successfully, new access_token_len={len(access_token) if access_token else 0}")
            else:
                # Refresh token is expired/invalid - clear credentials
                logger.warning(f"Refresh token expired for user {self.user_id}, clearing Gmail credentials")
                async with self._db_session() as db_session:
                    from app.models.user import User
                    await db_session.execute(
                        sa_update(User)
                        .where(User.id == self.user_id)
                        .values(
                            gmail_access_token=None,
                            gmail_refresh_token=None,
                            gmail_connected_at=None,
                            gmail_scope=None,
                        )
                    )
                    await db_session.commit()
                return None

        # Build the Gmail service with the (possibly refreshed) credentials
        await self._build_service(self._build_credentials(access_token, refresh_token))

        # Verify the token is valid by making a lightweight API call
        try:
            if self._service:
                self._service.users().getProfile(userId="me").execute()
                logger.debug(f"User {self.user_id}: token verification successful")
        except HttpError as e:
            logger.error(f"Gmail API error during token verification for user {self.user_id}: status={e.status_code}, reason={e.reason}")
            # If we have a refresh token, try refreshing again
            if refresh_token:
                new_tokens = await self._refresh_access_token(refresh_token)
                if new_tokens:
                    new_access = new_tokens.get("access_token")
                    new_refresh = new_tokens.get("refresh_token")

                    token_updates = {}

                    if new_access:
                        token_updates["gmail_access_token"] = encrypt_token(new_access)

                    if new_refresh:
                        token_updates["gmail_refresh_token"] = encrypt_token(new_refresh)

                    if token_updates:
                        async with self._db_session() as db_session:
                            from app.models.user import User

                            await db_session.execute(
                                sa_update(User)
                                .where(User.id == self.user_id)
                                .values(**token_updates)
                            )
                            await db_session.commit()

                    if not new_access:
                        return None

                    access_token = new_access
                    await self._build_service(self._build_credentials(access_token, new_refresh))
                else:
                    return None
            else:
                return None
        except RefreshError as e:
            # Auto-refresh failed (e.g. no usable refresh token / invalid
            # client config). Treat as a connection failure so the route can
            # report that the Gmail account is not usable.
            logger.error(f"Gmail token refresh failed for user {self.user_id}: {e}")
            return None

        # Return service and user info
        async with self._db_session() as db_session:
            from app.models.user import User
            user = await db_session.get(User, self.user_id)

        self._connected_user = user
        self._connected_at = datetime.now(timezone.utc)

        logger.debug(f"User {self.user_id}: connect() successful, service built")
        return {"service": self._service, "user": user}

    async def retrieve_recent_emails(
        self, max_results: int = 10, query: str = ""
    ) -> List[Dict[str, Any]]:
        """Retrieve recent emails from the user's Gmail inbox.

        Args:
            max_results: Maximum number of emails to retrieve (default: 10).
            query: Gmail search query string (e.g., "is:unread", "from:example.com").

        Returns:
            List of email metadata dicts with id, threadId, subject, sender,
            date, and snippet.
        """
        result = await self.connect()
        if not result:
            logger.warning(f"User {self.user_id} has no connected Gmail account")
            return []

        service = result["service"]
        user = result["user"]

        logger.debug(f"User {self.user_id}: retrieve_recent_emails called, max_results={max_results}, query='{query}'")

        try:
            # Build search query
            search_query = query if query else "is:inbox"
            logger.debug(f"User {self.user_id}: search_query='{search_query}'")

            response = service.users().messages().list(
                userId="me",
                maxResults=max_results,
                q=search_query,
            ).execute()

            messages = response.get("messages", [])
            logger.debug(f"User {self.user_id}: Gmail API returned {len(messages)} messages, response: {response}")

            email_summaries = []

            for msg in messages:
                # Fetch full message metadata
                msg_data = service.users().messages().get(
                    userId="me",
                    id=msg["id"],
                    format="metadata",
                    metadataHeaders=["From", "To", "Subject", "Date"],
                ).execute()

                # Extract headers
                headers = msg_data.get("payload", {}).get("headers", [])
                header_dict = {h["name"]: h["value"] for h in headers}

                # Decode body/snippet
                snippet = msg.get("snippet", "")

                # Parse date
                date_str = header_dict.get("Date", "")
                parsed_date = self._parse_message_date(date_str)

                email_summaries.append({
                    "id": msg["id"],
                    "thread_id": msg.get("threadId"),
                    "subject": header_dict.get("Subject", ""),
                    "sender": header_dict.get("From", ""),
                    "recipient": header_dict.get("To", ""),
                    "date": parsed_date.isoformat() if parsed_date else None,
                    "date_raw": date_str,
                    "snippet": snippet,
                    "labels": msg.get("labelIds", []),
                    "importance": self._assess_importance(header_dict, snippet),
                })

            return email_summaries

        except HttpError as e:
            logger.error(f"Gmail API error retrieving emails for user {self.user_id}: status={e.status_code}, reason={e.reason}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error retrieving emails for user {self.user_id}: {type(e).__name__}: {e}")
            raise

    @staticmethod
    def _assess_importance(headers: Dict[str, Any], snippet: str) -> str:
        """Assess if an email is potentially important based on headers and content.

        Heuristics:
        - Contains words like "urgent", "important", "action required"
        - Has a snippet with high-priority keywords
        - Checked marked important in Gmail
        """
        text = (headers.get("Subject", "") + " " + snippet).lower()
        urgent_kw = ["urgent", "important", "action required", "asap", "critical"]
        if any(kw in text for kw in urgent_kw):
            return "high"
        # Check if marked important in Gmail
        if headers.get("Importance") == "high" or "Importance:" in headers:
            return "high"
        return "normal"

    @staticmethod
    def _decode_body_data(data: str) -> str:
        """Decode a Gmail body payload, tolerating missing base64 padding."""
        if not data:
            return ""

        encoded = data.strip()
        padded = encoded + ("=" * (-len(encoded) % 4))

        try:
            return base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")
        except (binascii.Error, ValueError):
            try:
                return base64.b64decode(padded).decode("utf-8", errors="replace")
            except (binascii.Error, ValueError):
                logger.warning("Unable to decode Gmail message body payload")
                return ""

    @classmethod
    def _extract_message_bodies(cls, payload: Dict[str, Any]) -> tuple[str, str]:
        """Recursively extract plain-text and HTML bodies from a Gmail payload.

        Gmail nests text parts inside ``multipart/alternative`` and
        ``multipart/mixed`` containers, so only inspecting top-level parts can
        silently drop the actual message body.
        """
        plain_parts: List[str] = []
        html_parts: List[str] = []

        def walk(part: Dict[str, Any]) -> None:
            mime_type = (part.get("mimeType") or "").lower()
            filename = part.get("filename") or ""
            body = part.get("body") or {}
            data = body.get("data")

            # Attachment bodies are not message content.
            if data and not filename:
                decoded = cls._decode_body_data(data)
                if decoded:
                    if mime_type == "text/plain":
                        plain_parts.append(decoded)
                    elif mime_type == "text/html":
                        html_parts.append(decoded)

            for child in part.get("parts") or []:
                if isinstance(child, dict):
                    walk(child)

        if isinstance(payload, dict):
            walk(payload)

        return "\n\n".join(plain_parts).strip(), "\n\n".join(html_parts).strip()

    @staticmethod
    def _parse_message_date(date_str: str) -> datetime:
        """Parse a Gmail Date header, falling back safely on malformed input."""
        if not date_str:
            return datetime.now(timezone.utc)

        try:
            parsed = parsedate_to_datetime(date_str)
        except (TypeError, ValueError, OverflowError):
            logger.warning(f"Unable to parse Gmail message date: {date_str!r}")
            return datetime.now(timezone.utc)

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    async def read_email_full(self, email_id: str) -> Optional[Dict[str, Any]]:
        """Read the full content of a specific email.

        Args:
            email_id: The Gmail message ID.

        Returns:
            Dict with parsed email metadata (headers, body, parts) or None.
        """
        result = await self.connect()
        if not result:
            return None

        service = result["service"]
        user = result["user"]

        try:
            msg_data = service.users().messages().get(
                userId="me",
                id=email_id,
                format="full",
            ).execute()
        except HttpError as e:
            status_code = getattr(getattr(e, "resp", None), "status", None) or getattr(e, "status_code", None)
            if status_code == 404:
                logger.warning(f"User {self.user_id}: Gmail message {email_id} not found (404)")
                return None
            logger.error(f"Gmail API error reading email {email_id} for user {self.user_id}: {e}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error reading email {email_id} for user {self.user_id}: {e}")
            raise

        payload = msg_data.get("payload", {})
        headers = payload.get("headers", [])
        header_dict = {h["name"]: h["value"] for h in headers}

        body, body_html = self._extract_message_bodies(payload)

        # Parse date
        date_str = ""
        for h in headers:
            if h["name"].lower() == "date":
                date_str = h["value"]
                break
        parsed_date = self._parse_message_date(date_str)

        return {
            "id": msg_data.get("id"),
            "thread_id": msg_data.get("threadId"),
            "subject": header_dict.get("Subject", ""),
            "sender": header_dict.get("From", ""),
            "recipient": header_dict.get("To", ""),
            "cc": header_dict.get("Cc", ""),
            "date": parsed_date,
            "date_raw": date_str,
            "body": body,
            "body_html": body_html,
            "labels": msg_data.get("labelIds", []),
            "snippet": msg_data.get("snippet", ""),
        }

    async def send_email(
        self,
        recipient: str,
        subject: str,
        body: str,
        body_html: Optional[str] = None,
        approval_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Send an email via the Gmail API.

        This method creates a Gmail API message and sends it. If an
        approval_id is provided, it verifies that the user has approved
        this specific send operation through the approval system.

        Important: Per the project requirements, emails are NOT automatically
        sent. This method must be called after explicit user approval via the
        approval system. The actual send operation should be triggered by the
        approval execution, not directly by the LLM.

        Args:
            recipient: Email address of the recipient.
            subject: Email subject line.
            body: Plain text body of the email.
            body_html: Optional HTML body of the email.
            approval_id: If provided, the approval request ID that authorizes this send.

        Returns:
            Dict with send result from Gmail API.

        Raises:
            HTTPException: If the user is not connected, token is invalid,
                           or approval is not found/insufficient.
        """
        from fastapi import HTTPException, status

        result = await self.connect()
        if not result:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Gmail account not connected. Please connect your Gmail account first.",
            )

        service = result["service"]
        user = result["user"]

        # If approval_id is provided, verify the approval
        if approval_id:
            from app.services.approval_service import ApprovalService, ApprovalNotFoundError

            async with self._db_session() as db_session:
                from app.models.approval import ApprovalRequest, ApprovalStatus

                approval = await db_session.get(
                    ApprovalRequest, approval_id
                )
                if not approval:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Approval request not found.",
                    )
                if approval.user_id != user.id:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Approval request does not belong to this user.",
                    )
                if approval.status not in (
                    ApprovalStatus.APPROVED.value,
                    ApprovalStatus.EXECUTING.value,
                ):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Approval request is not in an executable status.",
                    )

        try:
            # Create Gmail message. Building the MIME message is local and
            # deterministic, so a failure here is a confirmed non-send.
            message_str = self._create_message(
                sender=user.email,
                to=recipient,
                subject=subject,
                body=body,
                body_html=body_html,
            )
        except Exception as e:
            logger.error(f"Failed to build email message for user {user.id}: {e}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Failed to build the email message.",
            ) from e

        try:
            # Send via Gmail API. message_str is already base64url-encoded by
            # _create_message(); do not re-encode it, otherwise Gmail would see
            # base64 text instead of a MIME message and cannot parse the To header.
            send_response = service.users().messages().send(
                userId="me",
                body={"raw": message_str},
            ).execute()

        except HttpError as e:
            resp_status = getattr(e.resp, "status", None)
            logger.error(f"Gmail API error sending email for user {user.id}: {e}")

            # A 5xx (or a missing status) may mean Gmail accepted the request
            # but failed to return the result. Treat those as ambiguous. 4xx
            # responses are confirmed rejections and safe to report as failed.
            if resp_status is None or resp_status >= 500 or resp_status == 408:
                raise GmailSendOutcomeUnknownError(
                    "Gmail did not confirm whether the email was accepted."
                ) from e

            error_detail = str(e)
            if resp_status == 403:
                error_detail = "Permission denied: The user does not have permission to send email. "
                error_detail += "This may be due to quota limits, disabled Gmail API, "
                error_detail += "or the account being in a restricted state."
            from fastapi import HTTPException, status
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to send email via Gmail API: {error_detail}",
            )
        except Exception as e:
            # Network timeouts, connection resets, and unexpected transport
            # errors leave the send outcome unknown. Never retry automatically.
            logger.error(f"Unexpected error sending email for user {user.id}: {e}")
            raise GmailSendOutcomeUnknownError(
                "Gmail send outcome could not be confirmed."
            ) from e

        if not isinstance(send_response, dict) or not send_response.get("id"):
            logger.error(f"Gmail returned no message id for user {user.id}")
            raise GmailSendOutcomeUnknownError(
                "Gmail returned no message id; send outcome could not be confirmed."
            )

        logger.info(f"Email sent successfully via Gmail API for user {user.id}: {send_response.get('id')}")
        return {
            "id": send_response.get("id"),
            "thread_id": send_response.get("threadId"),
            "message": "Email sent successfully",
        }

    @staticmethod
    def _create_message(sender: str, to: str, subject: str, body: str, body_html: Optional[str] = None) -> str:
        """Create a MIME message string for the Gmail API.

        Args:
            sender: Email address of the sender.
            to: Email address of the recipient.
            subject: Email subject line.
            body: Plain text body.
            body_html: Optional HTML body.

        Returns:
            Raw MIME message encoded as base64url string.
        """
        from email.message import EmailMessage

        msg = EmailMessage()
        msg["To"] = to
        msg["From"] = sender
        msg["Subject"] = subject

        msg.set_content(body)

        if body_html:
            msg.add_alternative(body_html, subtype="html")

        # Convert to raw string and base64url encode
        raw_string = msg.as_string()
        encoded = base64.urlsafe_b64encode(raw_string.encode("utf-8")).decode("utf-8")
        return encoded

    async def get_sync_state(self, session: AsyncSession) -> Optional[Dict[str, Any]]:
        """Get the current sync state for the user."""
        from app.models.email import EmailSyncState
        stmt = select(EmailSyncState).where(EmailSyncState.user_id == self.user_id)
        result = await session.execute(stmt)
        sync_state = result.scalar_one_or_none()
        
        if not sync_state:
            return None
        
        return {
            "last_history_id": sync_state.last_history_id,
            "last_sync_at": sync_state.last_sync_at.isoformat() if sync_state.last_sync_at else None,
            "last_sync_status": sync_state.last_sync_status,
            "last_sync_error": sync_state.last_sync_error,
            "emails_processed": sync_state.emails_processed,
        }

    async def update_sync_state(
        self,
        session: AsyncSession,
        last_history_id: Optional[str] = None,
        status: Optional[str] = None,
        error: Optional[str] = None,
        emails_processed: Optional[int] = None,
    ) -> None:
        """Update the sync state for the user."""
        from app.models.email import EmailSyncState
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        
        # Use upsert for cross-database compatibility
        stmt = select(EmailSyncState).where(EmailSyncState.user_id == self.user_id)
        result = await session.execute(stmt)
        sync_state = result.scalar_one_or_none()
        
        now = datetime.now(timezone.utc)
        
        if sync_state:
            if last_history_id is not None:
                sync_state.last_history_id = last_history_id
            if status is not None:
                sync_state.last_sync_status = status
            if error is not None:
                sync_state.last_sync_error = error
            if emails_processed is not None:
                sync_state.emails_processed = emails_processed
            sync_state.last_sync_at = datetime.now(timezone.utc)
            sync_state.updated_at = datetime.now(timezone.utc)
        else:
            sync_state = EmailSyncState(
                user_id=self.user_id,
                last_history_id=last_history_id,
                last_sync_at=datetime.now(timezone.utc),
                last_sync_status=status or "pending",
                last_sync_error=error,
                emails_processed=emails_processed or 0,
            )
            session.add(sync_state)
        
        await session.commit()

    async def get_history_id(self) -> Optional[str]:
        """Get the current history ID from Gmail."""
        result = await self.connect()
        if not result:
            return None
        
        service = result["service"]
        try:
            profile = service.users().getProfile(userId="me").execute()
            return profile.get("historyId")
        except HttpError as e:
            logger.error(f"Failed to get history ID for user {self.user_id}: {e}")
            return None

    async def list_history(
        self,
        start_history_id: str,
        max_results: int = 100,
        max_pages: int = 10,
    ) -> List[Dict[str, Any]]:
        """List all Gmail history changes from a given history ID.

        Gmail paginates history records with ``nextPageToken``. Reading only the
        first page can miss messages when more than ``max_results`` changes are
        pending, so follow tokens up to ``max_pages``.
        """
        result = await self.connect()
        if not result:
            return []

        service = result["service"]
        history: List[Dict[str, Any]] = []
        page_token: Optional[str] = None
        self._last_history_truncated = False

        try:
            for _ in range(max(1, max_pages)):
                params: Dict[str, Any] = {
                    "userId": "me",
                    "startHistoryId": start_history_id,
                    "maxResults": max_results,
                }
                if page_token:
                    params["pageToken"] = page_token

                response = service.users().history().list(**params).execute()
                history.extend(response.get("history", []))

                page_token = response.get("nextPageToken")
                if not page_token:
                    break

            self._last_history_truncated = bool(page_token)
            return history
        except HttpError as e:
            logger.error(f"Gmail API error listing history for user {self.user_id}: {e}")
            return []

    async def sync_emails_incremental(
        self,
        session: AsyncSession,
        max_batches: int = 10,
    ) -> Dict[str, Any]:
        """Perform incremental email synchronization using Gmail history API.
        
        Uses a per-user lock to prevent concurrent syncs for the same user,
        which can occur when n8n retries requests due to Cloudflare timeouts.
        """
        from app.models.email import Email
        
        # Acquire per-user sync lock to prevent concurrent syncs
        lock = _get_sync_lock(self.user_id)
        async with lock:
            logger.debug(f"User {self.user_id}: Acquired sync lock")
            
            # Get current sync state
            sync_state = await self.get_sync_state(session)
            last_history_id = sync_state.get("last_history_id") if sync_state else None
            
            # Get current history ID from Gmail
            current_history_id = await self.get_history_id()
            if not current_history_id:
                return {"status": "error", "message": "Failed to get current history ID"}
            
            # If no previous sync, do a full sync (limited)
            if not last_history_id:
                logger.info(f"User {self.user_id}: No previous sync state, performing initial sync")
                return await self._sync_recent_emails(session, max_results=SYNC_BATCH_SIZE)
            
            # If history ID hasn't changed, no new emails. However, if a prior
            # sync advanced the cursor without persisting any emails (for
            # example because storage failed), treat the cursor as untrusted
            # and recover by backfilling recent inbox emails. This preserves
            # the stored sync state rather than resetting it.
            if last_history_id == current_history_id:
                stored_count = await session.scalar(
                    select(func.count()).select_from(Email).where(
                        Email.user_id == self.user_id
                    )
                )
                if not stored_count:
                    logger.warning(
                        f"User {self.user_id}: sync cursor unchanged but no emails "
                        "stored; performing recovery backfill"
                    )
                    return await self._sync_recent_emails(
                        session, max_results=SYNC_BATCH_SIZE
                    )
                return {"status": "no_changes", "last_history_id": current_history_id}
            
            # Fetch history changes. max_batches bounds the number of history
            # pages fetched; if Gmail still has more pages, the cursor must not
            # advance or unprocessed changes would be skipped permanently.
            history = await self.list_history(
                last_history_id, max_pages=max(1, max_batches)
            )
            history_truncated = self._last_history_truncated
            if not history:
                # History may have expired, fall back to recent emails
                logger.warning(f"User {self.user_id}: History expired or empty, falling back to recent emails")
                return await self._sync_recent_emails(session, max_results=SYNC_BATCH_SIZE)
            
            # Process history changes
            new_message_ids = set()
            deleted_message_ids = set()
            
            for record in history:
                messages_added = record.get("messagesAdded", [])
                for msg_added in messages_added:
                    message = msg_added.get("message", {})
                    msg_id = message.get("id")
                    if msg_id:
                        new_message_ids.add(msg_id)
                
                messages_deleted = record.get("messagesDeleted", [])
                for msg_deleted in messages_deleted:
                    message = msg_deleted.get("message", {})
                    msg_id = message.get("id")
                    if msg_id:
                        deleted_message_ids.add(msg_id)
            
            # Remove deleted IDs from new ones
            new_message_ids -= deleted_message_ids
            
            if not new_message_ids:
                # Update history ID even if no new messages
                await self.update_sync_state(
                    session=session,
                    last_history_id=current_history_id,
                    status="completed",
                    emails_processed=0,
                )
                return {"status": "completed", "new_emails": 0, "last_history_id": current_history_id}
            
            # Fetch and store every message in the fetched history window. A
            # fixed slice here would silently drop messages beyond the slice
            # while still advancing the cursor.
            processed = 0
            skipped = 0
            errors = 0

            for msg_id in sorted(new_message_ids):
                try:
                    stored = await self._fetch_and_store_email(msg_id)
                    if stored:
                        processed += 1
                    else:
                        skipped += 1
                    # stored == False means either already present or 404 skipped
                    # — neither is an error, so do not increment errors.
                except Exception as e:
                    logger.error(f"Failed to process email {msg_id}: {e}")
                    errors += 1

            # Update sync state. Advance the cursor when no real errors occurred.
            # Skipped (404/missing) messages do not block cursor advancement.
            if errors == 0 and not history_truncated:
                await self.update_sync_state(
                    session=session,
                    last_history_id=current_history_id,
                    status="completed",
                    emails_processed=processed,
                )
            else:
                if history_truncated:
                    error_message = "More Gmail history pages remain; cursor not advanced"
                else:
                    error_message = "Some emails failed to process"
                await self.update_sync_state(
                    session=session,
                    status="partial",
                    error=error_message,
                    emails_processed=processed,
                )

            return {
                "status": "completed" if errors == 0 and not history_truncated else "partial",
                "new_emails": processed,
                "skipped": skipped,
                "errors": errors,
                "history_truncated": history_truncated,
                "last_history_id": (
                    current_history_id
                    if errors == 0 and not history_truncated
                    else last_history_id
                ),
            }

    async def _sync_recent_emails(self, session: AsyncSession, max_results: int = SYNC_BATCH_SIZE) -> Dict[str, Any]:
        """Fallback: sync recent emails when history is unavailable."""
        emails = await self.retrieve_recent_emails(max_results=max_results)
        
        from app.models.email import Email
        processed = 0
        errors = 0
        
        for email_data in emails:
            try:
                # Check if email already exists
                stmt = select(Email).where(
                    Email.user_id == self.user_id,
                    Email.gmail_message_id == email_data["id"],
                )
                result = await session.execute(stmt)
                existing = result.scalar_one_or_none()
                
                if not existing:
                    email = Email(
                        user_id=self.user_id,
                        gmail_message_id=email_data["id"],
                        gmail_thread_id=email_data.get("thread_id"),
                        subject=email_data.get("subject"),
                        sender=email_data.get("sender"),
                        recipients={"to": email_data.get("recipient")} if email_data.get("recipient") else None,
                        received_at=datetime.fromisoformat(email_data["date"].replace("Z", "+00:00")) if email_data.get("date") else None,
                        snippet=email_data.get("snippet"),
                        labels=email_data.get("labels", []),
                        sync_cursor=None,
                    )
                    session.add(email)
                    processed += 1
            except Exception as e:
                errors += 1
                logger.error(f"Failed to store email {email_data.get('id')}: {e}")
        
        await session.commit()
        
        # Update sync state. Only advance the history cursor when every email
        # was stored successfully; otherwise leave it unchanged so the failed
        # emails are retried on the next sync.
        current_history_id = await self.get_history_id()
        if errors == 0:
            await self.update_sync_state(
                session=session,
                last_history_id=current_history_id,
                status="completed",
                emails_processed=processed,
            )
        else:
            await self.update_sync_state(
                session=session,
                status="partial",
                error="Some emails failed to store",
                emails_processed=processed,
            )
        
        return {
            "status": "completed" if errors == 0 else "partial",
            "new_emails": processed,
            "errors": errors,
            "last_history_id": current_history_id if errors == 0 else None,
        }

    async def _fetch_and_store_email(self, msg_id: str) -> bool:
        """Fetch a single email from Gmail and store it.

        Returns True when a new email row was stored, False when the message
        was already present or was confirmed missing (Gmail 404). Raises on
        non-404 errors so the caller can decide whether to advance the cursor.
        """
        from app.models.email import Email
        
        async with self._db_session() as session:
            # Check if already exists
            stmt = select(Email).where(
                Email.user_id == self.user_id,
                Email.gmail_message_id == msg_id,
            )
            result = await session.execute(stmt)
            if result.scalar_one_or_none():
                return False  # Already exists
            
            # Fetch full email
            result = await self.connect()
            if not result:
                raise RuntimeError(f"Gmail not connected for user {self.user_id}")
            
            service = result["service"]
            try:
                msg_data = service.users().messages().get(
                    userId="me",
                    id=msg_id,
                    format="full",
                ).execute()
            except HttpError as e:
                status_code = getattr(getattr(e, "resp", None), "status", None) or getattr(e, "status_code", None)
                if status_code == 404:
                    # Message no longer exists in Gmail (deleted or expunged).
                    # Treat as skipped, not a fatal error, so the cursor can
                    # advance past it and it is not retried on every sync.
                    logger.warning(
                        f"User {self.user_id}: Gmail message {msg_id} not found (404); skipping"
                    )
                    return False
                # 401/403 (auth), 429 (rate limit), 5xx (transient) are not
                # deleted messages — propagate so the caller handles them.
                logger.error(
                    f"User {self.user_id}: Gmail API error fetching message {msg_id}: "
                    f"status={status_code}, reason={e.reason}"
                )
                raise
            
            # Parse email
            payload = msg_data.get("payload", {})
            headers = payload.get("headers", [])
            header_dict = {h["name"]: h["value"] for h in headers}
            
            body, body_html = self._extract_message_bodies(payload)

            # Parse date
            date_str = header_dict.get("Date", "")
            parsed_date = self._parse_message_date(date_str)

            email = Email(
                user_id=self.user_id,
                gmail_message_id=msg_id,
                gmail_thread_id=msg_data.get("threadId"),
                subject=header_dict.get("Subject", ""),
                sender=header_dict.get("From", ""),
                recipients={"to": header_dict.get("To", "")} if header_dict.get("To") else None,
                received_at=parsed_date,
                snippet=msg_data.get("snippet", ""),
                body=body,
                body_html=body_html,
                labels=msg_data.get("labelIds", []),
            )
            
            session.add(email)
            await session.commit()
            return True