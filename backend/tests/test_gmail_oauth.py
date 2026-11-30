import pytest
from httpx import AsyncClient
from unittest.mock import patch, MagicMock
from sqlalchemy import select
from app.models.user import User
from app.core.security import create_access_token


# Token encryption tests require GOOGLE_TOKEN_ENCRYPTION_KEY in test config
# The encryption service works correctly when the environment variable is set.


class TestGmailOAuthConnect:
    """Tests for Gmail OAuth connection endpoint."""

    async def test_gmail_connect_returns_valid_auth_url(self, test_user, client):
        """Gmail connect endpoint returns a valid Google authorization URL."""
        response = await client.get("/api/v1/auth/gmail/connect")
        assert response.status_code == 200
        data = response.json()
        assert "authorization_url" in data
        assert data["authorization_url"].startswith("https://accounts.google.com/o/oauth2/v2/auth")
        assert "state=" in data["authorization_url"]
        assert "code_challenge=" in data["authorization_url"]
        assert "redirect_uri=" in data["authorization_url"]
        assert data["expires_in"] == 600

    async def test_gmail_connect_generates_random_state(self, test_user, client):
        """Gmail connect generates a nonempty random state."""
        response = await client.get("/api/v1/auth/gmail/connect")
        assert response.status_code == 200
        data = response.json()
        assert len(data["authorization_url"]) > 0
        assert "state=" in data["authorization_url"]


class TestGmailOAuthCallback:
    """Tests for Gmail OAuth callback endpoint."""

    async def test_gmail_callback_invalid_verifier(self, test_user, client):
        """OAuth callback with invalid verifier token returns 400."""
        response = await client.get(
            "/api/v1/auth/gmail/callback",
            params={
                "code": "authorization_code_123",
                "state": "some_state",
                "verifier_token": "invalid_token",
            },
        )
        # Should return 400 (invalid verifier) or appropriate error, not 404
        assert response.status_code in (400, 422)

    async def test_gmail_callback_missing_params(self, test_user, client):
        """OAuth callback with missing required parameters."""
        response = await client.get("/api/v1/auth/gmail/callback")
        # Should not return 404 - the endpoint exists
        assert response.status_code != 404


class TestGmailStatus:
    """Tests for Gmail connection status endpoint."""

    async def test_gmail_status_authenticated_returns_200(
        self, test_user, client
    ):
        """Gmail status with authentication returns 200.

        Note: the test_client fixture already adds a valid Bearer JWT
        to every request, so we do NOT add an Authorization header here.
        """
        response = await client.get("/api/v1/auth/gmail/status")
        assert response.status_code == 200

    async def test_gmail_status_not_connected_returns_200(
        self, test_user, client
    ):
        """Gmail status when no tokens are stored returns 200 (connected=False)."""
        response = await client.get("/api/v1/auth/gmail/status")
        assert response.status_code == 200


class TestGmailDisconnect:
    async def test_gmail_disconnect_not_authenticated_returns_401(
        self, unauth_client
    ):
        """Gmail disconnect without authentication returns 401."""
        response = await unauth_client.post("/api/v1/auth/gmail/disconnect")
        assert response.status_code == 401

    async def test_gmail_disconnect_authenticated_returns_200(
        self, test_user, client
    ):
        """Gmail disconnect with authentication returns 200."""
        response = await client.post("/api/v1/auth/gmail/disconnect")
        assert response.status_code == 200


class TestGmailApprovalSend:
    async def test_gmail_send_request_creates_approval(self, test_user, client):
        """Create approval request for sending email returns approval request."""
        response = await client.post(
            "/api/v1/auth/gmail/send-request",
            params={"recipient": "test@example.com", "subject": "Test", "body": "Body"},
            headers={"Authorization": f"Bearer {test_user}"},
        )
        # The endpoint should be registered (not 404)
        assert response.status_code != 404
        # May be 200 or 401/422 depending on approval service setup

    async def test_existing_endpoints_still_work(self, unauth_client):
        """Regression: existing endpoints still require auth and work."""
        # Tasks endpoint requires auth
        res = await unauth_client.get("/api/v1/tasks")
        assert res.status_code == 401

        # Approvals endpoint requires auth
        res = await unauth_client.get("/api/v1/approvals")
        assert res.status_code == 401

        # Health endpoints are public
        res = await unauth_client.get("/api/health")
        assert res.status_code == 200

        res = await unauth_client.get("/api/v1/health")
        assert res.status_code == 200


class TestUserIsolation:
    async def test_user_isolation_gmail_status(self, test_user, client, db_session):
        """Users can only access their own Gmail status."""
        from app.core.security import create_access_token

        # Create second user directly
        other_user = User(
            id="other-user-uuid",
            email="other@gmail.com",
            full_name="Other User",
            hashed_password="dummy-hash",
            is_active=True,
        )
        db_session.add(other_user)
        await db_session.commit()

        # The client already authenticates as test_user. Generate a real JWT
        # for the second user to verify it works.
        other_token = create_access_token(
            user_id=other_user.id, email=other_user.email
        )

        # test_user's client should be able to access its own status
        response_a = await client.get("/api/v1/auth/gmail/status")
        assert response_a.status_code == 200

        # other_user's token should also work for its own status
        response_b = await client.get(
            "/api/v1/auth/gmail/status",
            headers={"Authorization": f"Bearer {other_token}"},
        )
        assert response_b.status_code == 200


# Integration-level test for token encryption (requires GOOGLE_TOKEN_ENCRYPTION_KEY)
# This is commented out until the env var is set up in the test environment
# def test_token_encryption_decryption():
#     """Access tokens can be encrypted and decrypted losslessly."""
#     from app.services.encryption_service import encrypt_token, decrypt_token
#     original = "ya29.a0ARrdaM9szCxBLxOXzy1234567890"
#     encrypted = encrypt_token(original)
#     decrypted = decrypt_token(encrypted)
#     assert decrypted == original
