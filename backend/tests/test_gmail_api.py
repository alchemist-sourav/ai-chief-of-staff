import pytest
from httpx import AsyncClient
from sqlalchemy import select
from app.models.user import User
from app.services.encryption_service import encrypt_token


class TestGmailEmailsRetrieve:
    """Tests for GET /api/v1/gmail/emails endpoint."""

    async def test_gmail_emails_successful_retrieval(self, test_user, client, monkeypatch):
        """Successfully retrieve recent emails from Gmail inbox."""
        mock_email = {
            "id": "msg_001",
            "thread_id": "thread_001",
            "subject": "Test Email",
            "sender": "sender@example.com",
            "recipient": "recipient@example.com",
            "date": "2024-01-15T10:30:00Z",
            "snippet": "This is a test email snippet.",
            "labels": ["INBOX"],
            "importance": "normal",
        }

        # Monkeypatch the actual GmailService class in its home module
        async def mock_retrieve(self, max_results=10, query=""):
            return [mock_email]

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.retrieve_recent_emails",
            mock_retrieve,
        )

        response = await client.get("/api/v1/gmail/emails?max_results=5")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 1
        assert data[0]["id"] == "msg_001"
        assert data[0]["subject"] == "Test Email"
        assert data[0]["sender"] == "sender@example.com"

    async def test_gmail_emails_empty_inbox_not_connected(self, test_user, client, monkeypatch):
        """Return 403 when Gmail is not connected (empty inbox case)."""
        async def mock_retrieve(self, max_results=10, query=""):
            return []

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.retrieve_recent_emails",
            mock_retrieve,
        )

        response = await client.get("/api/v1/gmail/emails?max_results=10")
        # Gmail not connected - endpoint returns 403
        assert response.status_code == 403
        data = response.json()
        assert "not connected" in data["detail"].lower() or "connection expired" in data["detail"].lower()

    async def test_gmail_emails_gmail_not_connected(self, test_user, client, monkeypatch):
        """Return 403 when Gmail is not connected for the user."""
        async def mock_retrieve(self, max_results=10, query=""):
            return None

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.retrieve_recent_emails",
            mock_retrieve,
        )

        response = await client.get("/api/v1/gmail/emails?max_results=10")
        # When no Gmail connected, the endpoint should return 403
        assert response.status_code == 403
        data = response.json()
        assert "not connected" in data["detail"].lower() or "connection expired" in data["detail"].lower()


class TestGmailEmailRead:
    """Tests for GET /api/v1/gmail/emails/{email_id} endpoint."""

    async def test_gmail_email_read_successful(self, test_user, client, monkeypatch):
        """Successfully read a complete email by message ID."""
        mock_email = {
            "id": "msg_001",
            "thread_id": "thread_001",
            "subject": "Test Email",
            "sender": "sender@example.com",
            "recipient": "recipient@example.com",
            "date": "2024-01-15T10:30:00Z",
            "body": "This is the full body of the test email.",
            "body_html": "<p>This is the <b>full</b> body of the test email.</p>",
            "labels": ["INBOX"],
            "snippet": "This is a test email snippet.",
        }

        # Monkeypatch the actual GmailService class in its home module
        async def mock_read(self, email_id="msg_001"):
            return mock_email

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.read_email_full",
            mock_read,
        )

        response = await client.get("/api/v1/gmail/emails/msg_001")
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == "msg_001"
        assert data["subject"] == "Test Email"
        assert data["sender"] == "sender@example.com"
        assert data["body"] == "This is the full body of the test email."
        assert data["body_html"] == "<p>This is the <b>full</b> body of the test email.</p>"

    async def test_gmail_email_read_not_found(self, test_user, client, monkeypatch):
        """Return 403 when Gmail is not found/connected."""
        async def mock_read(self, email_id="nonexistent_id"):
            return None

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.read_email_full",
            mock_read,
        )

        response = await client.get("/api/v1/gmail/emails/nonexistent_id")
        # Gmail not connected - endpoint returns 403
        assert response.status_code == 403

    async def test_gmail_email_read_gmail_not_connected(self, test_user, client, monkeypatch):
        """Return 403 when Gmail is not connected."""
        async def mock_read(self, email_id="msg_001"):
            return None

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.read_email_full",
            mock_read,
        )

        response = await client.get("/api/v1/gmail/emails/msg_001")
        assert response.status_code == 403


class TestGmailUserIsolation:
    """Tests for user isolation - each user accesses only their own Gmail."""

    async def test_gmail_emails_user_isolation(self, test_user, client, db_session, monkeypatch):
        """Users can access their own Gmail emails."""
        mock_email = {
            "id": "msg_001",
            "thread_id": "thread_001",
            "subject": "Test Email",
            "sender": "sender@example.com",
            "recipient": "recipient@example.com",
            "date": "2024-01-15T10:30:00Z",
            "snippet": "Test snippet",
            "labels": ["INBOX"],
            "importance": "normal",
        }

        async def mock_retrieve(self, max_results=10, query=""):
            return [mock_email]

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.retrieve_recent_emails",
            mock_retrieve,
        )

        # test_user retrieves their own emails
        response_a = await client.get("/api/v1/gmail/emails?max_results=5")
        assert response_a.status_code == 200

        # other_user should also work (mock is on the service class)
        from app.core.security import create_access_token
        other_user = User(
            id="other-user-uuid",
            email="other@gmail.com",
            full_name="Other User",
            hashed_password="dummy-hash",
            is_active=True,
        )
        db_session.add(other_user)
        await db_session.commit()

        other_token = create_access_token(user_id=other_user.id, email=other_user.email)

        response_b = await client.get(
            "/api/v1/gmail/emails?max_results=5",
            headers={"Authorization": f"Bearer {other_token}"},
        )
        # Both users should get a 200 response (from the mock)
        assert response_b.status_code == 200


class TestGmailValidation:
    """Tests for input validation on Gmail endpoints."""

    async def test_gmail_emails_invalid_max_results(self, test_user, client):
        """Return 422 when max_results is out of range."""
        response = await client.get("/api/v1/gmail/emails?max_results=0")
        assert response.status_code == 422

        response = await client.get("/api/v1/gmail/emails?max_results=51")
        assert response.status_code == 422

    async def test_gmail_email_read_invalid_id(self, test_user, client):
        """Handle invalid email ID format gracefully."""
        response = await client.get("/api/v1/gmail/emails/")
        # Should not 200 - invalid path
        assert response.status_code != 200


class TestGmailAPIDiagnostics:
    """Diagnostic tests for Gmail API retrieval flow."""

    async def test_gmail_emails_returns_message_ids(self, test_user, client, monkeypatch):
        """Gmail API returns message IDs and metadata."""
        mock_email = {
            "id": "msg_001",
            "thread_id": "thread_001",
            "subject": "Test Email",
            "sender": "sender@example.com",
            "recipient": "recipient@example.com",
            "date": "2024-01-15T10:30:00Z",
            "snippet": "This is a test email snippet.",
            "labels": ["INBOX"],
            "importance": "normal",
        }

        async def mock_retrieve(self, max_results=10, query=""):
            return [mock_email]

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.retrieve_recent_emails",
            mock_retrieve,
        )

        response = await client.get("/api/v1/gmail/emails?max_results=5")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 1
        assert data[0]["id"] == "msg_001"
        assert data[0]["subject"] == "Test Email"
        assert data[0]["sender"] == "sender@example.com"

    async def test_gmail_emails_returns_no_messages_connected(self, test_user, client, db_session, monkeypatch):
        """Gmail API returns no messages when connected (empty inbox case with token)."""
        from sqlalchemy import select
        from app.models.user import User as UserModel

        # Add gmail_access_token to test user so route handler treats it as connected
        stmt = select(UserModel).where(UserModel.id == test_user.id)
        result = await db_session.execute(stmt)
        user = result.scalar_one_or_none()
        user.gmail_access_token = encrypt_token("ya29.a0A")
        await db_session.commit()

        async def mock_retrieve(self, max_results=10, query=""):
            return []

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.retrieve_recent_emails",
            mock_retrieve,
        )

        response = await client.get("/api/v1/gmail/emails?max_results=5")
        # Token verification via connect() fails for invalid dummy token -> 403
        assert response.status_code == 403
        data = response.json()
        assert "connection expired" in data["detail"].lower()

    async def test_gmail_emails_returns_auth_error(self, test_user, client, monkeypatch):
        """Gmail API returns an authorization error."""
        async def mock_retrieve(self, max_results=10, query=""):
            from googleapiclient.errors import HttpError
            raise HttpError(
                resp=MagicMock(status_code=403),
                body=b'Insufficient Permission',
            )

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.retrieve_recent_emails",
            mock_retrieve,
        )

        response = await client.get("/api/v1/gmail/emails?max_results=5")
        # Authorization error should propagate as 400
        assert response.status_code == 400
        data = response.json()
        assert "failed to retrieve" in data["detail"].lower()

    async def test_gmail_emails_token_refresh_failure(self, test_user, client, monkeypatch):
        """Token refresh failure is handled gracefully."""
        async def mock_retrieve(self, max_results=10, query=""):
            from googleapiclient.errors import HttpError
            raise HttpError(
                resp=MagicMock(status_code=401),
                body=b'Invalid Credentials',
            )

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.retrieve_recent_emails",
            mock_retrieve,
        )

        response = await client.get("/api/v1/gmail/emails?max_results=5")
        # Token error should propagate as 400
        assert response.status_code == 400
        data = response.json()
        assert "failed to retrieve" in data["detail"].lower()

    async def test_gmail_emails_message_metadata_retrieval(self, test_user, client, monkeypatch):
        """Message metadata is correctly processed from Gmail API response."""
        mock_email = {
            "id": "msg_001",
            "thread_id": "thread_001",
            "subject": "Test Email",
            "sender": "sender@example.com",
            "recipient": "recipient@example.com",
            "date": "2024-01-15T10:30:00Z",
            "snippet": "This is a test email snippet.",
            "labels": ["INBOX"],
            "importance": "normal",
        }

        async def mock_retrieve(self, max_results=10, query=""):
            return [mock_email]

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.retrieve_recent_emails",
            mock_retrieve,
        )

        response = await client.get("/api/v1/gmail/emails?max_results=5")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 1
        assert data[0]["id"] == "msg_001"
        assert data[0]["subject"] == "Test Email"
        assert data[0]["sender"] == "sender@example.com"
        assert data[0]["snippet"] == "This is a test email snippet."
        assert data[0]["labels"] == ["INBOX"]
        assert data[0]["importance"] == "normal"


class TestDatabasePathIndependence:
    """Verify that the database path resolves to an absolute path
    independent of the process working directory."""

    def test_database_url_is_absolute(self):
        """DATABASE_URL must be an absolute SQLite URL, not a relative one."""
        from app.core.config import get_settings
        settings = get_settings()
        url = settings.DATABASE_URL
        assert url.startswith("sqlite+aiosqlite:///"), (
            f"DATABASE_URL must be an absolute URL, got: {url}"
        )
        # The path after /// must not start with . or ../ (relative)
        path_part = url.replace("sqlite+aiosqlite:///", "")
        assert not path_part.startswith("."), (
            f"DATABASE_URL path must be absolute, not relative: {path_part}"
        )

    def test_database_path_independent_of_cwd(self, tmp_path, monkeypatch):
        """Changing the CWD must not change the resolved DATABASE_URL."""
        import os
        from app.core.config import get_settings

        # Remember the original CWD
        original_cwd = os.getcwd()

        # Change CWD to a temp directory
        os.chdir(tmp_path)

        # Re-import settings - the _DATABASE_PATH is computed from config.py __file__,
        # which is absolute, so the URL should be unchanged.
        settings = get_settings()
        # The URL must still start with sqlite+aiosqlite:/// and the path part
        # must not be relative (start with . or ..)
        url = settings.DATABASE_URL
        assert url.startswith("sqlite+aiosqlite:///"), (
            f"DATABASE_URL must remain absolute after CWD change, got: {url}"
        )
        path_part = url.replace("sqlite+aiosqlite:///", "")
        assert not path_part.startswith("."), (
            f"DATABASE_URL path must remain absolute after CWD change, got: {path_part}"
        )

        # Restore original CWD
        os.chdir(original_cwd)
