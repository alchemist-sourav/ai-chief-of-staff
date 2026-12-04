import sys
import asyncio
import pytest
import pytest_asyncio
from typing import AsyncGenerator
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy.pool import StaticPool

# Load .env into os.environ BEFORE importing the app, so that TESTING and
# other variables are detectable via os.environ.get() in limiter.py and
# config.py when get_settings() is first called (and cached by lru_cache).
_env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(_env_path)

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from httpx import AsyncClient, ASGITransport

from app.models.base import Base
from app.models.user import User
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import create_access_token, hash_password
from app.core.limiter import limiter, conditional_limiter, sync_limiter_state
from app.main import app

# Prevent Windows ProactorEventLoop self-pipe race condition with aiosqlite threads
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# In-memory SQLite async test database using StaticPool to share state safely
TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

test_engine = create_async_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

# Known password for test user (used in login tests)
TEST_USER_PASSWORD = "testpassword123"


@pytest_asyncio.fixture(scope="function", autouse=True)
async def setup_test_db():
    """Create all tables before each test, enforce foreign keys in SQLite, and clean up after.

    Rate limiting is ENABLED during tests with permissive, environment-aware defaults
    (see Settings.validate_rate_limits). The limiter storage is reset before each test
    so that rate-limit counters do not leak between tests.
    """
    limiter.enabled = True
    sync_limiter_state()
    # Reset SlowAPI in-memory storage so rate-limit counters do not leak across tests.
    # Both the module-level limiter and the conditional_limiter's internal limiter
    # are separate Limiter instances with independent storage; reset both.
    for _limiter in (limiter, conditional_limiter._limiter):
        _limiter.reset()
    # Clear the cached Settings instance before every test so each test recomputes
    # configuration from the current (monkeypatch-restored) environment. Tests that
    # monkeypatch env vars call get_settings.cache_clear() themselves, but monkeypatch
    # only restores os.environ at teardown -- it does NOT restore the lru_cache. Without
    # this, a polluted settings cache leaks from one test into the next and results
    # become dependent on execution order.
    get_settings.cache_clear()
    async with test_engine.begin() as conn:
        await conn.exec_driver_sql("PRAGMA foreign_keys = ON;")
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide an isolated database session for testing."""
    async_session = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autocommit=False,
        autoflush=False,
    )
    async with async_session() as session:
        yield session


@pytest_asyncio.fixture
async def test_user(db_session: AsyncSession) -> User:
    """Create a test user with a known password hash."""
    user = User(
        id="test-user-uuid-12345",
        email="test_executive@homingo.ai",
        full_name="Alex Chief",
        hashed_password=hash_password(TEST_USER_PASSWORD),
        is_active=True,
        preferences={"timezone": "America/New_York"},
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def another_user(db_session: AsyncSession) -> User:
    """Create another test user for isolation tests."""
    user = User(
        id="another-user-uuid-67890",
        email="another_executive@homingo.ai",
        full_name="Another Chief",
        hashed_password=hash_password(TEST_USER_PASSWORD),
        is_active=True,
        preferences={"timezone": "America/New_York"},
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def client(db_session: AsyncSession, test_user: User) -> AsyncGenerator[AsyncClient, None]:
    """Provide an AsyncClient authenticated by default with test_user Bearer JWT."""
    token = create_access_token(user_id=test_user.id, email=test_user.email)

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"Authorization": f"Bearer {token}"},
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def unauth_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Provide an unauthenticated AsyncClient without default Authorization header."""
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as ac:
        yield ac

    app.dependency_overrides.clear()