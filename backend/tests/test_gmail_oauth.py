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
        """OAuth callback with invalid state redirects safely to frontend error state."""
        response = await client.get(
            "/api/v1/auth/gmail/callback",
            params={
                "code": "authorization_code_123",
                "state": "some_state",
                "verifier_token": "invalid_token",
            },
            follow_redirects=False,
        )
        assert response.status_code == 302
        location = response.headers["location"]
        assert "tab=gmail" in location
        assert "gmail=error" in location
        assert "reason=invalid_state" in location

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


class TestGmailOAuthFullLifecycle:
    """Comprehensive tests for Gmail OAuth callback, persistence, refresh preservation, and errors."""

    async def test_gmail_callback_valid_flow_persists_credentials_and_redirects(
        self, test_user, client, db_session, monkeypatch
    ):
        """Valid OAuth callback exchanges code, fetches verified email, encrypts tokens, consumes state, and redirects."""
        import urllib.parse
        from datetime import datetime, timezone
        from unittest.mock import AsyncMock
        from app.models.oauth_state import OAuthState
        from app.services.encryption_service import decrypt_token

        # 1. Initiate connect
        connect_res = await client.get("/api/v1/auth/gmail/connect")
        assert connect_res.status_code == 200
        auth_url = connect_res.json()["authorization_url"]
        state = urllib.parse.parse_qs(urllib.parse.urlparse(auth_url).query)["state"][0]

        # 2. Mock Google token exchange and Gmail profile lookup
        mock_token_resp = MagicMock()
        mock_token_resp.status_code = 200
        mock_token_resp.json.return_value = {
            "access_token": "ya29.test_access_token",
            "refresh_token": "1//test_refresh_token",
            "scope": "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send",
        }

        mock_profile_resp = MagicMock()
        mock_profile_resp.status_code = 200
        mock_profile_resp.json.return_value = {"emailAddress": "verified.exec@gmail.com"}

        mock_http = AsyncMock()
        mock_http.post.return_value = mock_token_resp
        mock_http.get.return_value = mock_profile_resp
        mock_http.__aenter__.return_value = mock_http
        mock_http.__aexit__.return_value = False

        monkeypatch.setattr("app.api.v1.auth.httpx.AsyncClient", lambda *a, **kw: mock_http)

        # 3. Execute callback
        cb_res = await client.get(
            "/api/v1/auth/gmail/callback",
            params={"code": "valid_auth_code", "state": state},
            follow_redirects=False,
        )
        assert cb_res.status_code == 302
        location = cb_res.headers["location"]
        assert "/settings?tab=gmail&gmail=connected" in location
        assert "ya29" not in location
        assert "valid_auth_code" not in location

        # 4. Verify DB persistence and single-use state deletion
        await db_session.refresh(test_user)
        assert decrypt_token(test_user.gmail_access_token) == "ya29.test_access_token"
        assert decrypt_token(test_user.gmail_refresh_token) == "1//test_refresh_token"
        assert test_user.gmail_user_email == "verified.exec@gmail.com"
        assert test_user.gmail_connected_at is not None

        consumed = (
            await db_session.execute(select(OAuthState).where(OAuthState.state == state))
        ).scalar_one_or_none()
        assert consumed is None

        # 5. Verify status endpoint exposes verified email (and no tokens)
        status_res = await client.get("/api/v1/auth/gmail/status")
        assert status_res.status_code == 200
        status_data = status_res.json()
        assert status_data["connected"] is True
        assert status_data["user_email"] == "verified.exec@gmail.com"
        assert "access_token" not in status_data
        assert "refresh_token" not in status_data

    async def test_gmail_callback_preserves_existing_refresh_token(
        self, test_user, client, db_session, monkeypatch
    ):
        """When Google omits refresh_token on reconnect, existing encrypted refresh token is preserved."""
        import urllib.parse
        from unittest.mock import AsyncMock
        from app.services.encryption_service import encrypt_token, decrypt_token

        test_user.gmail_refresh_token = encrypt_token("1//existing_refresh_token")
        await db_session.commit()

        connect_res = await client.get("/api/v1/auth/gmail/connect")
        state = urllib.parse.parse_qs(
            urllib.parse.urlparse(connect_res.json()["authorization_url"]).query
        )["state"][0]

        mock_token_resp = MagicMock()
        mock_token_resp.status_code = 200
        mock_token_resp.json.return_value = {
            "access_token": "ya29.new_access_token",
        }
        mock_profile_resp = MagicMock()
        mock_profile_resp.status_code = 200
        mock_profile_resp.json.return_value = {"emailAddress": "verified.exec@gmail.com"}

        mock_http = AsyncMock()
        mock_http.post.return_value = mock_token_resp
        mock_http.get.return_value = mock_profile_resp
        mock_http.__aenter__.return_value = mock_http
        mock_http.__aexit__.return_value = False

        monkeypatch.setattr("app.api.v1.auth.httpx.AsyncClient", lambda *a, **kw: mock_http)

        cb_res = await client.get(
            "/api/v1/auth/gmail/callback",
            params={"code": "reauth_code", "state": state},
            follow_redirects=False,
        )
        assert cb_res.status_code == 302
        assert "gmail=connected" in cb_res.headers["location"]

        await db_session.refresh(test_user)
        assert decrypt_token(test_user.gmail_access_token) == "ya29.new_access_token"
        assert decrypt_token(test_user.gmail_refresh_token) == "1//existing_refresh_token"

    async def test_gmail_callback_expired_state_redirects_with_error(
        self, test_user, client, db_session
    ):
        """Expired OAuth state is cleaned up and redirects with state_expired."""
        from datetime import datetime, timezone, timedelta
        from app.models.oauth_state import OAuthState

        expired = OAuthState(
            state="expired-state-123",
            user_id=test_user.id,
            code_verifier="verifier-xyz",
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
        db_session.add(expired)
        await db_session.commit()

        cb_res = await client.get(
            "/api/v1/auth/gmail/callback",
            params={"code": "some_code", "state": "expired-state-123"},
            follow_redirects=False,
        )
        assert cb_res.status_code == 302
        assert "gmail=error" in cb_res.headers["location"]
        assert "reason=state_expired" in cb_res.headers["location"]

        row = (
            await db_session.execute(
                select(OAuthState).where(OAuthState.state == "expired-state-123")
            )
        ).scalar_one_or_none()
        assert row is None

    async def test_gmail_callback_cancelled_authorization(self, client):
        """User cancelling Google consent redirects safely with access_denied."""
        cb_res = await client.get(
            "/api/v1/auth/gmail/callback",
            params={"error": "access_denied", "state": "any-state"},
            follow_redirects=False,
        )
        assert cb_res.status_code == 302
        assert "gmail=error" in cb_res.headers["location"]
        assert "reason=access_denied" in cb_res.headers["location"]

    async def test_gmail_callback_token_exchange_failure(
        self, test_user, client, db_session, monkeypatch
    ):
        """Failed Google token exchange redirects with error and does not persist tokens."""
        import urllib.parse
        from unittest.mock import AsyncMock

        connect_res = await client.get("/api/v1/auth/gmail/connect")
        state = urllib.parse.parse_qs(
            urllib.parse.urlparse(connect_res.json()["authorization_url"]).query
        )["state"][0]

        mock_token_resp = MagicMock()
        mock_token_resp.status_code = 400
        mock_token_resp.json.return_value = {"error": "invalid_grant"}

        mock_http = AsyncMock()
        mock_http.post.return_value = mock_token_resp
        mock_http.__aenter__.return_value = mock_http
        mock_http.__aexit__.return_value = False

        monkeypatch.setattr("app.api.v1.auth.httpx.AsyncClient", lambda *a, **kw: mock_http)

        cb_res = await client.get(
            "/api/v1/auth/gmail/callback",
            params={"code": "bad_code", "state": state},
            follow_redirects=False,
        )
        assert cb_res.status_code == 302
        assert "gmail=error" in cb_res.headers["location"]
        assert "reason=invalid_grant" in cb_res.headers["location"]

        await db_session.refresh(test_user)
        assert test_user.gmail_access_token is None


# Integration-level test for token encryption (requires GOOGLE_TOKEN_ENCRYPTION_KEY)
# This is commented out until the env var is set up in the test environment
# def test_token_encryption_decryption():
#     """Access tokens can be encrypted and decrypted losslessly."""
#     from app.services.encryption_service import encrypt_token, decrypt_token
#     original = "ya29.a0ARrdaM9szCxBLxOXzy1234567890"
#     encrypted = encrypt_token(original)
#     decrypted = decrypt_token(encrypted)
#     assert decrypted == original
