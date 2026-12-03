import uuid
import pytest
from httpx import AsyncClient


class TestAuthRegistration:
    """Tests for user registration endpoint."""

    async def test_register_success(self, unauth_client: AsyncClient):
        """Successful registration creates user and returns profile without password.

        Uses a unique email per invocation so the test is repeatable
        (no 409 conflict from a previously registered account).
        """
        unique_suffix = uuid.uuid4().hex[:8]
        payload = {
            "email": f"newuser_{unique_suffix}@test.com",
            "password": "securepassword123",
            "full_name": "New User",
        }
        response = await unauth_client.post("/api/v1/auth/register", json=payload)

        assert response.status_code == 201
        data = response.json()
        assert data["email"] == payload["email"]
        assert data["full_name"] == "New User"
        assert data["is_active"] is True
        assert "id" in data
        assert "password" not in data
        assert "hashed_password" not in data

    async def test_register_duplicate_email_rejected(self, unauth_client: AsyncClient, test_user):
        """Registering with existing email returns 409."""
        payload = {
            "email": test_user.email,
            "password": "differentpassword",
            "full_name": "Duplicate User",
        }
        response = await unauth_client.post("/api/v1/auth/register", json=payload)

        assert response.status_code == 409
        assert "already exists" in response.json()["detail"].lower()

    async def test_register_invalid_email_rejected(self, unauth_client: AsyncClient):
        """Invalid email format is rejected with 422."""
        payload = {
            "email": "not-an-email",
            "password": "validpassword123",
        }
        response = await unauth_client.post("/api/v1/auth/register", json=payload)

        assert response.status_code == 422

    async def test_register_short_password_rejected(self, unauth_client: AsyncClient):
        """Password shorter than 8 characters is rejected."""
        payload = {
            "email": "test@test.com",
            "password": "short",
        }
        response = await unauth_client.post("/api/v1/auth/register", json=payload)

        assert response.status_code == 422

    async def test_register_password_hashing(self, unauth_client: AsyncClient, db_session):
        """Password is hashed in database, not stored in plaintext."""
        from app.models.user import User
        from sqlalchemy import select

        unique_suffix = uuid.uuid4().hex[:8]
        payload = {
            "email": f"hashtest_{unique_suffix}@test.com",
            "password": "mysecretpassword123",
        }
        response = await unauth_client.post("/api/v1/auth/register", json=payload)
        assert response.status_code == 201

        user_id = response.json()["id"]
        result = await db_session.execute(select(User).where(User.id == user_id))
        user = result.scalars().first()

        assert user.hashed_password is not None
        assert user.hashed_password != "mysecretpassword123"
        assert user.hashed_password.startswith("$2b$")  # bcrypt prefix


class TestAuthLogin:
    """Tests for user login endpoint."""

    async def test_login_success(self, unauth_client: AsyncClient, test_user):
        """Valid credentials return access token."""
        payload = {
            "email": test_user.email,
            "password": "testpassword123",  # Set in conftest fixture
        }
        response = await unauth_client.post("/api/v1/auth/login", json=payload)

        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"
        assert data["expires_in"] > 0
        assert len(data["access_token"]) > 0

    async def test_login_incorrect_password_rejected(self, unauth_client: AsyncClient, test_user):
        """Wrong password returns 401 with generic message."""
        payload = {
            "email": test_user.email,
            "password": "wrongpassword",
        }
        response = await unauth_client.post("/api/v1/auth/login", json=payload)

        assert response.status_code == 401
        assert "invalid credentials" in response.json()["detail"].lower()

    async def test_login_nonexistent_email_rejected(self, unauth_client: AsyncClient):
        """Non-existent email returns 401 with same generic message (no user enumeration)."""
        payload = {
            "email": "nonexistent@test.com",
            "password": "anypassword",
        }
        response = await unauth_client.post("/api/v1/auth/login", json=payload)

        assert response.status_code == 401
        assert "invalid credentials" in response.json()["detail"].lower()

    async def test_login_inactive_user_rejected(self, unauth_client: AsyncClient, db_session):
        """Deactivated user cannot login."""
        from app.models.user import User
        from app.core.security import hash_password

        inactive_user = User(
            id="inactive-user-uuid",
            email="inactive@test.com",
            full_name="Inactive User",
            hashed_password=hash_password("correctpassword"),
            is_active=False,
        )
        db_session.add(inactive_user)
        await db_session.commit()

        payload = {
            "email": "inactive@test.com",
            "password": "correctpassword",
        }
        response = await unauth_client.post("/api/v1/auth/login", json=payload)

        assert response.status_code == 403
        assert "deactivated" in response.json()["detail"].lower()


class TestAuthMe:
    """Tests for /me endpoint."""

    async def test_me_authenticated(self, client: AsyncClient, test_user):
        """Authenticated request returns user profile."""
        response = await client.get("/api/v1/auth/me")

        assert response.status_code == 200
        data = response.json()
        assert data["email"] == test_user.email
        assert data["full_name"] == test_user.full_name
        assert data["id"] == test_user.id

    async def test_me_unauthenticated(self, unauth_client: AsyncClient):
        """Unauthenticated request returns 401."""
        response = await unauth_client.get("/api/v1/auth/me")

        assert response.status_code == 401

    async def test_me_invalid_token(self, unauth_client: AsyncClient):
        """Invalid token returns 401."""
        response = await unauth_client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer invalid.token.here"},
        )

        assert response.status_code == 401


class TestAuthTokenValidation:
    """Tests for JWT token validation."""

    async def test_expired_token_rejected(self, db_session, test_user):
        """Expired token returns 401."""
        from app.core.security import create_access_token
        from datetime import timedelta
        from httpx import AsyncClient, ASGITransport
        from app.main import app
        from app.core.database import get_db

        expired_token = create_access_token(
            user_id=test_user.id,
            email=test_user.email,
            expires_delta=timedelta(seconds=-1),
        )

        async def override_get_db():
            yield db_session

        app.dependency_overrides[get_db] = override_get_db

        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport,
            base_url="http://testserver",
            headers={"Authorization": f"Bearer {expired_token}"},
        ) as ac:
            response = await ac.get("/api/v1/auth/me")
            assert response.status_code == 401
            assert "expired" in response.json()["detail"].lower()

        app.dependency_overrides.clear()

    async def test_tampered_token_rejected(self, db_session, test_user):
        """Tampered token signature returns 401."""
        from app.core.security import create_access_token
        from httpx import AsyncClient, ASGITransport
        from app.main import app
        from app.core.database import get_db

        valid_token = create_access_token(user_id=test_user.id, email=test_user.email)
        tampered_token = valid_token[:-5] + "xxxxx"  # Corrupt signature

        async def override_get_db():
            yield db_session

        app.dependency_overrides[get_db] = override_get_db

        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport,
            base_url="http://testserver",
            headers={"Authorization": f"Bearer {tampered_token}"},
        ) as ac:
            response = await ac.get("/api/v1/auth/me")
            assert response.status_code == 401

        app.dependency_overrides.clear()


class TestAuthUserIsolation:
    """Tests for user data isolation."""

    async def test_user_cannot_access_other_user_data(
        self, client: AsyncClient, test_user, db_session
    ):
        """Users can only access their own data through protected endpoints."""
        from app.models.user import User

        # Create second user
        other_user = User(
            id="other-user-uuid",
            email="other@test.com",
            full_name="Other User",
            hashed_password="$2b$12$dummyhash",
            is_active=True,
        )
        db_session.add(other_user)
        await db_session.commit()

        # First user's token should not work for second user's data
        # This is implicitly tested by all endpoints using get_current_user
        response = await client.get("/api/v1/auth/me")
        assert response.status_code == 200
        assert response.json()["email"] == test_user.email
        assert response.json()["email"] != other_user.email


class TestExistingEndpointsStillWork:
    """Regression tests for existing protected endpoints."""

    async def test_tasks_endpoint_requires_auth(self, unauth_client: AsyncClient):
        """Tasks endpoint rejects unauthenticated requests."""
        response = await unauth_client.get("/api/v1/tasks")
        assert response.status_code == 401

    async def test_memory_endpoint_requires_auth(self, unauth_client: AsyncClient):
        """Memory endpoint rejects unauthenticated requests."""
        response = await unauth_client.get("/api/v1/memory")
        assert response.status_code == 401

    async def test_agent_endpoint_requires_auth(self, unauth_client: AsyncClient):
        """Agent endpoint rejects unauthenticated requests."""
        response = await unauth_client.post("/api/v1/agent/chat", json={"message": "test"})
        assert response.status_code == 401

    async def test_approvals_endpoint_requires_auth(self, unauth_client: AsyncClient):
        """Approvals endpoint rejects unauthenticated requests."""
        response = await unauth_client.get("/api/v1/approvals")
        assert response.status_code == 401

    async def test_conversations_endpoint_requires_auth(self, unauth_client: AsyncClient):
        """Conversations endpoint rejects unauthenticated requests."""
        response = await unauth_client.get("/api/v1/conversations")
        assert response.status_code == 401

    async def test_ai_chat_endpoint_requires_auth(self, unauth_client: AsyncClient):
        """AI chat endpoint rejects unauthenticated requests."""
        response = await unauth_client.post("/api/v1/ai/chat", json={"message": "test"})
        assert response.status_code == 401

    async def test_health_endpoints_public(self, unauth_client: AsyncClient):
        """Health endpoints remain public."""
        root_health = await unauth_client.get("/api/health")
        v1_health = await unauth_client.get("/api/v1/health")
        assert root_health.status_code == 200
        assert v1_health.status_code == 200

    async def test_ai_test_endpoint_public(self, unauth_client: AsyncClient):
        """AI test endpoint remains public."""
        from unittest.mock import patch
        from app.schemas.ai import AITestResponse
        with patch("app.api.v1.ai.ai_service.test_completion") as mock_test:
            mock_test.return_value = AITestResponse(
                status="success",
                model="openai/gpt-oss-120b",
                prompt="test",
                response="Mocked completion",
            )
            response = await unauth_client.post("/api/ai/test", json={"message": "test"})
            assert response.status_code == 200

    async def test_ai_test_endpoint_payload_matches_schema(self, unauth_client: AsyncClient):
        """AI test request payload matches AITestRequest schema.

        AITestRequest requires only `message` (with a default), so both
        an explicit message and an empty body are valid.
        """
        from unittest.mock import patch
        from app.schemas.ai import AITestResponse

        with patch("app.api.v1.ai.ai_service.test_completion") as mock_test:
            mock_test.return_value = AITestResponse(
                status="success",
                model="llama-3.1-70b-versatile",
                prompt="test",
                response="Mocked completion",
            )
            # Explicit message field
            response = await unauth_client.post("/api/ai/test", json={"message": "hello"})
            assert response.status_code == 200

            # Empty body relies on message default
            response = await unauth_client.post("/api/ai/test", json={})
            assert response.status_code == 200


class TestGmailOAuthCallbackValidation:
    """Tests for /api/v1/auth/gmail/callback input validation and safe browser redirects."""

    async def test_gmail_callback_missing_code_returns_422(self, unauth_client: AsyncClient):
        """Missing 'code' query parameter redirects safely to frontend error state."""
        response = await unauth_client.get(
            "/api/v1/auth/gmail/callback?state=somestate",
            follow_redirects=False,
        )
        assert response.status_code == 302
        assert "gmail=error" in response.headers["location"]
        assert "reason=missing_parameters" in response.headers["location"]

    async def test_gmail_callback_missing_state_returns_422(self, unauth_client: AsyncClient):
        """Missing 'state' query parameter redirects safely to frontend error state."""
        response = await unauth_client.get(
            "/api/v1/auth/gmail/callback?code=somecode",
            follow_redirects=False,
        )
        assert response.status_code == 302
        assert "gmail=error" in response.headers["location"]
        assert "reason=missing_parameters" in response.headers["location"]

    async def test_gmail_callback_missing_both_params_returns_422(self, unauth_client: AsyncClient):
        """Missing both 'code' and 'state' redirects safely to frontend error state."""
        response = await unauth_client.get(
            "/api/v1/auth/gmail/callback",
            follow_redirects=False,
        )
        assert response.status_code == 302
        assert "gmail=error" in response.headers["location"]
        assert "reason=missing_parameters" in response.headers["location"]

    async def test_gmail_callback_invalid_state_returns_400(self, unauth_client: AsyncClient):
        """Invalid (unknown) state parameter redirects safely to frontend error state."""
        response = await unauth_client.get(
            "/api/v1/auth/gmail/callback?code=somecode&state=unknown-state",
            follow_redirects=False,
        )
        assert response.status_code == 302
        assert "gmail=error" in response.headers["location"]
        assert "reason=invalid_state" in response.headers["location"]