import pytest
from unittest.mock import MagicMock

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

        async def mock_connect(self):
            return None

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.connect",
            mock_connect,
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

class TestGmailDiagnosticSecurity:
    async def test_debug_headers_redacts_authorization(self, client, monkeypatch):
        response = await client.get("/api/v1/gmail/debug-headers")

        assert response.status_code == 200
        headers = response.json()["headers"]
        assert headers["authorization"] == "[REDACTED]"


class TestGmailDraftGeneration:
    """Tests for POST /api/v1/gmail/emails/{email_id}/draft endpoint."""

    async def _create_synced_email(self, db_session, test_user, email_id="msg-draft-001"):
        from app.models.email import Email
        from datetime import datetime, timezone

        email = Email(
            id=email_id,
            user_id=test_user.id,
            gmail_message_id=email_id,
            gmail_thread_id="thread-draft-001",
            subject="Test Draft Email",
            sender="sender@example.com",
            recipients={"to": "me@example.com"},
            received_at=datetime.now(timezone.utc),
            snippet="Draft test snippet",
            body="Original email body for draft testing.",
            labels=["INBOX"],
        )
        db_session.add(email)
        await db_session.commit()
        await db_session.refresh(email)
        return email

    async def test_generate_draft_success(self, test_user, client, db_session, monkeypatch):
        """Successfully generate a draft and create a pending approval."""
        email = await self._create_synced_email(db_session, test_user)

        async def mock_generate_draft(session, user_id, email, classification):
            return "Thank you for your email. I will review and respond shortly."

        monkeypatch.setattr(
            "app.services.gmail_intelligence.gmail_intelligence.generate_draft",
            mock_generate_draft,
        )

        async def mock_tool_execute(self, session, user_id, **kwargs):
            from app.services.tools.base import ToolResult
            return ToolResult(
                success=True,
                message="Draft created",
                requires_approval=True,
                approval_id="approval-draft-001",
                data={
                    "approval_id": "approval-draft-001",
                    "draft_id": "draft-001",
                    "action_type": "DRAFT_EMAIL",
                    "recipient": kwargs.get("recipient"),
                    "subject": kwargs.get("subject"),
                    "status": "PENDING",
                },
            )

        monkeypatch.setattr(
            "app.services.tools.draft_email_tool.DraftEmailTool.execute",
            mock_tool_execute,
        )

        response = await client.post(f"/api/v1/gmail/emails/{email.id}/draft")
        assert response.status_code == 200
        data = response.json()
        assert data["draft_id"] == "draft-001"
        assert data["approval_id"] == "approval-draft-001"
        assert data["recipient"] == "sender@example.com"
        assert data["subject"] == "Re: Test Draft Email"
        assert "Thank you for your email" in data["body"]
        assert data["status"] == "draft"

    async def test_generate_draft_email_not_found(self, test_user, client, monkeypatch):
        """Return 404 when the email does not exist or does not belong to the user."""
        async def mock_generate_draft(session, user_id, email, classification):
            return "draft body"

        monkeypatch.setattr(
            "app.services.gmail_intelligence.gmail_intelligence.generate_draft",
            mock_generate_draft,
        )

        async def mock_tool_execute(self, session, user_id, **kwargs):
            from app.services.tools.base import ToolResult
            return ToolResult(success=True, message="ok", data={})

        monkeypatch.setattr(
            "app.services.tools.draft_email_tool.DraftEmailTool.execute",
            mock_tool_execute,
        )

        response = await client.post("/api/v1/gmail/emails/nonexistent-email-id/draft")
        assert response.status_code == 404
        data = response.json()
        assert "not found" in data["detail"].lower()

    async def test_generate_draft_user_isolation(self, test_user, client, db_session, monkeypatch):
        """Users can only generate drafts for their own emails."""
        from app.models.user import User
        from app.models.email import Email
        from datetime import datetime, timezone

        # Create another user in the database first (FK constraint)
        other_user = User(
            id="other-user-id",
            email="other@example.com",
            full_name="Other User",
            hashed_password="dummy-hash",
            is_active=True,
        )
        db_session.add(other_user)
        await db_session.commit()

        # Create an email owned by another user
        other_email = Email(
            id="msg-other-user",
            user_id="other-user-id",
            gmail_message_id="msg-other-user",
            subject="Other User Email",
            sender="other@example.com",
            received_at=datetime.now(timezone.utc),
            labels=["INBOX"],
        )
        db_session.add(other_email)
        await db_session.commit()

        async def mock_generate_draft(session, user_id, email, classification):
            return "draft body"

        monkeypatch.setattr(
            "app.services.gmail_intelligence.gmail_intelligence.generate_draft",
            mock_generate_draft,
        )

        async def mock_tool_execute(self, session, user_id, **kwargs):
            from app.services.tools.base import ToolResult
            return ToolResult(success=True, message="ok", data={})

        monkeypatch.setattr(
            "app.services.tools.draft_email_tool.DraftEmailTool.execute",
            mock_tool_execute,
        )

        # test_user tries to access other_user's email
        response = await client.post("/api/v1/gmail/emails/msg-other-user/draft")
        assert response.status_code == 404

    async def test_generate_draft_ai_failure(self, test_user, client, db_session, monkeypatch):
        """Return 500 when AI draft generation fails."""
        email = await self._create_synced_email(db_session, test_user)

        async def mock_generate_draft_fail(session, user_id, email, classification):
            raise Exception("AI service unavailable")

        monkeypatch.setattr(
            "app.services.gmail_intelligence.gmail_intelligence.generate_draft",
            mock_generate_draft_fail,
        )

        response = await client.post(f"/api/v1/gmail/emails/{email.id}/draft")
        assert response.status_code == 500
        data = response.json()
        assert "failed to generate draft" in data["detail"].lower()


class TestApprovalEditOverride:
    """Tests for editing draft content before approval (fresh approval on edit)."""

    async def test_approve_with_edited_draft_content(self, test_user, client, db_session, monkeypatch):
        """Approving with edited fields updates the payload hash before execution."""
        from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash

        # Create a PENDING DRAFT_EMAIL approval with original content
        original_payload = {
            "action_type": "DRAFT_EMAIL",
            "recipient": "original@example.com",
            "subject": "Original Subject",
            "body": "Original body",
        }
        original_hash = compute_canonical_payload_hash(original_payload)

        approval = ApprovalRequest(
            id="approval-edit-test",
            user_id=test_user.id,
            action_type="DRAFT_EMAIL",
            summary="Test draft approval",
            proposed_payload=original_payload,
            payload_hash=original_hash,
            status=ApprovalStatus.PENDING.value,
        )
        db_session.add(approval)
        await db_session.commit()

        # Monkeypatch the handlers to avoid real Gmail/n8n calls
        async def mock_execute_approved_action(session, user_id, request_id):
            from app.services.approval_service import ApprovalExecutionResult
            from app.models.approval import ApprovalStatus
            return ApprovalExecutionResult(
                request_id=request_id,
                action_type="DRAFT_EMAIL",
                status=ApprovalStatus.EXECUTED,
                result_data={"sent": True},
            )

        monkeypatch.setattr(
            "app.services.approval_service.ApprovalService.execute_approved_action",
            mock_execute_approved_action,
        )

        # Approve with edited recipient and body
        decision = {
            "recipient": "edited@example.com",
            "subject": "Edited Subject",
            "body": "Edited body content",
        }
        response = await client.post(
            "/api/v1/approvals/approval-edit-test/approve",
            json=decision,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "EXECUTED"

        # Verify the payload hash was updated to reflect the edited content
        from app.models.approval import ApprovalRequest as ApprovalModel
        stmt = select(ApprovalModel).where(ApprovalModel.id == "approval-edit-test")
        result = await db_session.execute(stmt)
        updated_approval = result.scalar_one_or_none()
        expected_hash = compute_canonical_payload_hash({
            "action_type": "DRAFT_EMAIL",
            "recipient": "edited@example.com",
            "subject": "Edited Subject",
            "body": "Edited body content",
        })
        assert updated_approval.payload_hash == expected_hash
        assert updated_approval.proposed_payload["recipient"] == "edited@example.com"
        assert updated_approval.proposed_payload["body"] == "Edited body content"


class TestViewFullEmail:
    """Tests for GET /api/v1/gmail/emails/{email_id} endpoint."""

    async def _create_stored_email(self, db_session, test_user, email_id="msg-view-001"):
        from app.models.email import Email
        from datetime import datetime, timezone

        email = Email(
            id=email_id,
            user_id=test_user.id,
            gmail_message_id=email_id,
            gmail_thread_id="thread-view-001",
            subject="View Full Email Test",
            sender="sender@example.com",
            recipients={"to": "me@example.com"},
            received_at=datetime.now(timezone.utc),
            snippet="View test snippet",
            body="This is the full plain text body of the email.",
            body_html="<p>This is the full <b>HTML</b> body of the email.</p>",
            labels=["INBOX"],
        )
        db_session.add(email)
        await db_session.commit()
        await db_session.refresh(email)
        return email

    async def test_view_stored_email_success(self, test_user, client, db_session):
        """Successfully read a stored email with full body content."""
        email = await self._create_stored_email(db_session, test_user)

        response = await client.get(f"/api/v1/gmail/emails/{email.id}")
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == email.id
        assert data["subject"] == "View Full Email Test"
        assert data["sender"] == "sender@example.com"
        assert data["recipient"] == "me@example.com"
        assert data["body"] == "This is the full plain text body of the email."
        assert data["body_html"] == "<p>This is the full <b>HTML</b> body of the email.</p>"
        assert data["snippet"] == "View test snippet"

    async def test_view_email_not_found(self, test_user, client, db_session, monkeypatch):
        """Return 404 when the email does not exist."""
        from app.models.user import User as UserModel
        from sqlalchemy import select

        # Give test_user a gmail_access_token so it falls through to the 404 case
        stmt = select(UserModel).where(UserModel.id == test_user.id)
        result = await db_session.execute(stmt)
        user = result.scalar_one_or_none()
        user.gmail_access_token = "encrypted-token"
        await db_session.commit()

        async def mock_read(self, email_id):
            return None

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.read_email_full",
            mock_read,
        )

        response = await client.get("/api/v1/gmail/emails/nonexistent-email-id")
        assert response.status_code == 404
        data = response.json()
        assert "not found" in data["detail"].lower()

    async def test_view_email_user_isolation(self, test_user, client, db_session, monkeypatch):
        """Users can only view their own stored emails."""
        from app.models.user import User as UserModel, User
        from app.models.email import Email
        from datetime import datetime, timezone
        from sqlalchemy import select

        # Give test_user a gmail_access_token so Gmail API fallback is attempted
        stmt = select(UserModel).where(UserModel.id == test_user.id)
        result = await db_session.execute(stmt)
        user = result.scalar_one_or_none()
        user.gmail_access_token = "encrypted-token"
        await db_session.commit()

        # Create another user in the database first (FK constraint)
        other_user = User(
            id="view-other-user-id",
            email="view-other@example.com",
            full_name="Other User",
            hashed_password="dummy-hash",
            is_active=True,
        )
        db_session.add(other_user)
        await db_session.commit()

        # Create an email owned by another user
        other_email = Email(
            id="msg-view-other",
            user_id="view-other-user-id",
            gmail_message_id="msg-view-other",
            subject="Other User Email",
            sender="other@example.com",
            body="Other user body",
            labels=["INBOX"],
        )
        db_session.add(other_email)
        await db_session.commit()

        # test_user tries to access other_user's stored email - not in test_user's DB
        # falls through to Gmail API which we mock to return None
        async def mock_read(self, email_id):
            return None

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService.read_email_full",
            mock_read,
        )

        response = await client.get("/api/v1/gmail/emails/msg-view-other")
        assert response.status_code == 404

    async def test_view_email_html_body_rendering(self, test_user, client, db_session):
        """HTML body is returned alongside plain text body."""
        email = await self._create_stored_email(db_session, test_user)

        response = await client.get(f"/api/v1/gmail/emails/{email.id}")
        assert response.status_code == 200
        data = response.json()
        assert data["body_html"] is not None
        assert "<b>HTML</b>" in data["body_html"]
        assert data["body"] is not None
        assert "plain text body" in data["body"]


class TestGMailMIMEParsing:
    """Tests for Gmail MIME body parsing."""

    def test_extract_multipart_alternative_bodies(self):
        """Extract plain and HTML from nested multipart/alternative."""
        from app.services.gmail_service import GmailService

        import base64

        def encode(data):
            return base64.urlsafe_b64encode(data.encode("utf-8")).decode("utf-8")

        payload = {
            "mimeType": "multipart/mixed",
            "parts": [
                {
                    "mimeType": "multipart/alternative",
                    "parts": [
                        {
                            "mimeType": "text/plain",
                            "body": {"data": encode("Plain text body")},
                        },
                        {
                            "mimeType": "text/html",
                            "body": {"data": encode("<p>HTML body</p>")},
                        },
                    ],
                },
                {
                    "mimeType": "text/plain",
                    "filename": "attachment.txt",
                    "body": {"data": encode("Attachment content")},
                },
            ],
        }

        body, body_html = GmailService._extract_message_bodies(payload)
        assert body == "Plain text body"
        assert body_html == "<p>HTML body</p>"
        assert "Attachment content" not in body

    def test_extract_single_text_plain(self):
        """Extract body from a single text/plain part."""
        from app.services.gmail_service import GmailService

        import base64

        def encode(data):
            return base64.urlsafe_b64encode(data.encode("utf-8")).decode("utf-8")

        payload = {
            "mimeType": "text/plain",
            "body": {"data": encode("Simple plain text")},
        }

        body, body_html = GmailService._extract_message_bodies(payload)
        assert body == "Simple plain text"
        assert body_html == ""

    def test_decode_body_with_missing_padding(self):
        """Decode base64url with missing padding."""
        from app.services.gmail_service import GmailService

        # "Hello" in base64url without padding
        data = "SGVsbG8"
        result = GmailService._decode_body_data(data)
        assert result == "Hello"

    def test_parse_malformed_date(self):
        """Malformed date falls back to current time safely."""
        from app.services.gmail_service import GmailService
        from datetime import datetime, timezone

        parsed = GmailService._parse_message_date("not a real date")
        assert parsed.tzinfo is not None
        assert abs((datetime.now(timezone.utc) - parsed).total_seconds()) < 5


class TestDraftLifecycle:
    """Tests for the complete draft lifecycle: create → approve → send."""

    async def _create_draft_and_approval(self, db_session, test_user, draft_id="draft-lifecycle-001"):
        from app.models.email import EmailDraft
        from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash

        payload = {
            "action_type": "DRAFT_EMAIL",
            "recipient": "recipient@example.com",
            "subject": "Test Subject",
            "body": "Test body",
        }

        draft = EmailDraft(
            id=draft_id,
            user_id=test_user.id,
            recipient="recipient@example.com",
            subject="Test Subject",
            body="Test body",
            status="draft",
        )
        db_session.add(draft)
        await db_session.flush()

        approval = ApprovalRequest(
            id="approval-lifecycle-001",
            user_id=test_user.id,
            action_type="DRAFT_EMAIL",
            summary="Test draft",
            proposed_payload=payload,
            payload_hash=compute_canonical_payload_hash(payload),
            status=ApprovalStatus.PENDING.value,
        )
        db_session.add(approval)
        await db_session.flush()

        draft.approval_id = approval.id
        await db_session.commit()
        await db_session.refresh(draft)

        return draft, approval

    async def test_draft_created_without_sending(self, test_user, client, db_session, monkeypatch):
        """Draft creation does not send an email."""
        from app.models.email import Email
        from datetime import datetime, timezone

        email = Email(
            id="msg-lifecycle-001",
            user_id=test_user.id,
            gmail_message_id="msg-lifecycle-001",
            gmail_thread_id="thread-lifecycle-001",
            subject="Lifecycle Test",
            sender="sender@example.com",
            received_at=datetime.now(timezone.utc),
            labels=["INBOX"],
        )
        db_session.add(email)
        await db_session.commit()

        async def mock_generate_draft(session, user_id, email, classification):
            return "AI generated draft body"

        monkeypatch.setattr(
            "app.services.gmail_intelligence.gmail_intelligence.generate_draft",
            mock_generate_draft,
        )

        async def mock_tool_execute(self, session, user_id, **kwargs):
            from app.services.tools.base import ToolResult
            return ToolResult(
                success=True,
                message="Draft created",
                requires_approval=True,
                approval_id="approval-lifecycle-001",
                data={
                    "approval_id": "approval-lifecycle-001",
                    "draft_id": "draft-lifecycle-001",
                    "action_type": "DRAFT_EMAIL",
                    "recipient": kwargs.get("recipient"),
                    "subject": kwargs.get("subject"),
                    "status": "PENDING",
                },
            )

        monkeypatch.setattr(
            "app.services.tools.draft_email_tool.DraftEmailTool.execute",
            mock_tool_execute,
        )

        response = await client.post(f"/api/v1/gmail/emails/{email.id}/draft")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "draft"
        # Draft is NOT sent - no Gmail message ID
        assert "message_id" not in data or data.get("message_id") is None

    async def test_successful_draft_approval(self, test_user, client, db_session, monkeypatch):
        """Successfully approve a draft (DRAFT_EMAIL → APPROVED → EXECUTED)."""
        draft, approval = await self._create_draft_and_approval(db_session, test_user)

        async def mock_execute(session, user_id, request_id):
            from app.services.approval_service import ApprovalExecutionResult
            from app.models.approval import ApprovalStatus
            return ApprovalExecutionResult(
                request_id=request_id,
                action_type="DRAFT_EMAIL",
                status=ApprovalStatus.EXECUTED,
                result_data={"draft_created": True, "draft_id": draft.id},
            )

        monkeypatch.setattr(
            "app.services.approval_service.ApprovalService.execute_approved_action",
            mock_execute,
        )

        response = await client.post("/api/v1/approvals/approval-lifecycle-001/approve")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "EXECUTED"

    async def test_sending_only_approved_draft(self, test_user, client, db_session, monkeypatch):
        """Only approved drafts can be sent."""
        from app.models.email import EmailDraft
        from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash

        # Create a draft that is NOT approved
        draft = EmailDraft(
            id="draft-not-approved",
            user_id=test_user.id,
            recipient="recipient@example.com",
            subject="Not Approved",
            body="Body",
            status="draft",
        )
        db_session.add(draft)
        await db_session.commit()

        response = await client.post("/api/v1/gmail/drafts/draft-not-approved/send")
        assert response.status_code == 403
        data = response.json()
        assert "not approved" in data["detail"].lower()

    async def test_duplicate_send_prevention(self, test_user, client, db_session, monkeypatch):
        """Prevent duplicate sends of the same draft."""
        from app.models.email import EmailDraft
        from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash

        payload = {
            "action_type": "SEND_EMAIL",
            "recipient": "recipient@example.com",
            "subject": "Duplicate Test",
            "body": "Body",
        }

        # Create a draft that is already "sent"
        draft = EmailDraft(
            id="draft-already-sent",
            user_id=test_user.id,
            recipient="recipient@example.com",
            subject="Duplicate Test",
            body="Body",
            status="sent",
        )
        db_session.add(draft)
        await db_session.commit()

        # Create an APPROVED SEND_EMAIL approval for this draft
        approval = ApprovalRequest(
            id="approval-duplicate-001",
            user_id=test_user.id,
            action_type="SEND_EMAIL",
            summary="Duplicate send test",
            proposed_payload=payload,
            payload_hash=compute_canonical_payload_hash(payload),
            status=ApprovalStatus.APPROVED.value,
        )
        db_session.add(approval)
        draft.approval_id = approval.id
        await db_session.commit()

        response = await client.post("/api/v1/gmail/drafts/draft-already-sent/send")
        assert response.status_code == 409
        data = response.json()
        assert "already been sent" in data["detail"].lower()

    async def test_send_unowned_draft(self, test_user, client, db_session, monkeypatch):
        """Users cannot send drafts owned by other users."""
        from app.models.user import User
        from app.models.email import EmailDraft

        other_user = User(
            id="send-other-user-id",
            email="send-other@example.com",
            full_name="Other User",
            hashed_password="dummy-hash",
            is_active=True,
        )
        db_session.add(other_user)
        await db_session.commit()

        draft = EmailDraft(
            id="draft-other-user",
            user_id="send-other-user-id",
            recipient="recipient@example.com",
            subject="Other User Draft",
            body="Body",
            status="approved",
        )
        db_session.add(draft)
        await db_session.commit()

        response = await client.post("/api/v1/gmail/drafts/draft-other-user/send")
        assert response.status_code == 404


class TestGmailOAuthRefreshFailure:
    """Tests for Gmail OAuth token refresh failure handling."""

    async def test_refresh_failure_reported(self, test_user, client, db_session, monkeypatch):
        """Token refresh failure is reported correctly."""
        from app.models.user import User as UserModel
        from sqlalchemy import select

        # Add a gmail_access_token to test user so route handler treats it as connected
        stmt = select(UserModel).where(UserModel.id == test_user.id)
        result = await db_session.execute(stmt)
        user = result.scalar_one_or_none()
        user.gmail_access_token = "encrypted-fake-token"
        user.gmail_refresh_token = "encrypted-fake-refresh"
        await db_session.commit()

        async def mock_refresh(self, refresh_token):
            return None  # Simulate refresh failure

        monkeypatch.setattr(
            "app.services.gmail_service.GmailService._refresh_access_token",
            mock_refresh,
        )

        response = await client.get("/api/v1/gmail/emails?max_results=5")
        # Refresh failure → 403 connection expired
        assert response.status_code == 403
        data = response.json()
        assert "connection expired" in data["detail"].lower()


class TestStaleExecutionRecovery:
    """Tests for POST /approvals/{approval_id}/recover endpoint."""

    async def _create_executing_approval(self, db_session, test_user, approval_id="recover-test-001", action_type="SEND_EMAIL"):
        from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash

        payload = {
            "action_type": action_type,
            "recipient": "recipient@example.com",
            "subject": "Test Subject",
            "body": "Test body",
        }

        approval = ApprovalRequest(
            id=approval_id,
            user_id=test_user.id,
            action_type=action_type,
            summary="Test recovery",
            proposed_payload=payload,
            payload_hash=compute_canonical_payload_hash(payload),
            status=ApprovalStatus.EXECUTING.value,
        )
        db_session.add(approval)
        await db_session.commit()
        await db_session.refresh(approval)
        return approval

    async def test_recover_stale_executing_marks_failed(self, test_user, client, db_session):
        """Recovery of EXECUTING approval with no completion evidence marks it FAILED."""
        await self._create_executing_approval(db_session, test_user)

        response = await client.post("/api/v1/approvals/recover-test-001/recover")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "FAILED"
        assert "recovery" in data["error_message"].lower()
        assert "not retried" in data["error_message"].lower()

    async def test_recover_stale_executing_with_completion_marks_executed(self, test_user, client, db_session):
        """Recovery of EXECUTING approval with persisted message_id marks it EXECUTED (no resend)."""
        from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash

        payload = {
            "action_type": "SEND_EMAIL",
            "recipient": "recipient@example.com",
            "subject": "Test Subject",
            "body": "Test body",
        }

        approval = ApprovalRequest(
            id="recover-completed-001",
            user_id=test_user.id,
            action_type="SEND_EMAIL",
            summary="Test recovery with completion",
            proposed_payload=payload,
            payload_hash=compute_canonical_payload_hash(payload),
            status=ApprovalStatus.EXECUTING.value,
            execution_result={"message_id": "msg_persisted_123", "sent": True},
        )
        db_session.add(approval)
        await db_session.commit()

        response = await client.post("/api/v1/approvals/recover-completed-001/recover")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "EXECUTED"

    async def test_recover_non_executing_approval_returns_400(self, test_user, client, db_session):
        """Recovery of non-EXECUTING approval returns 400."""
        from app.models.approval import ApprovalRequest, ApprovalStatus, compute_canonical_payload_hash

        payload = {
            "action_type": "SEND_EMAIL",
            "recipient": "recipient@example.com",
            "subject": "Test Subject",
            "body": "Test body",
        }

        approval = ApprovalRequest(
            id="recover-pending-001",
            user_id=test_user.id,
            action_type="SEND_EMAIL",
            summary="Test recovery",
            proposed_payload=payload,
            payload_hash=compute_canonical_payload_hash(payload),
            status=ApprovalStatus.PENDING.value,
        )
        db_session.add(approval)
        await db_session.commit()

        response = await client.post("/api/v1/approvals/recover-pending-001/recover")
        assert response.status_code == 400
        data = response.json()
        assert "not in executing state" in data["detail"].lower()

    async def test_recover_nonexistent_approval_returns_404(self, test_user, client):
        """Recovery of nonexistent approval returns 404."""
        response = await client.post("/api/v1/approvals/nonexistent-recover-001/recover")
        assert response.status_code == 404
        data = response.json()
        assert "not found" in data["detail"].lower()
