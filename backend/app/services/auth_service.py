from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status

from app.models.user import User
from app.schemas.auth import RegisterRequest, LoginRequest, TokenResponse, UserMeResponse
from app.core.security import (
    create_access_token,
    hash_password,
    verify_and_check_rehash,
    get_settings,
)


class AuthService:
    """Service handling user authentication and registration."""

    def __init__(self):
        self.settings = get_settings()

    async def register(self, session: AsyncSession, data: RegisterRequest) -> UserMeResponse:
        """Register a new user with email and password."""
        existing = await session.execute(select(User).where(User.email == data.email))
        if existing.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )

        hashed = hash_password(data.password)
        user = User(
            email=data.email,
            full_name=data.full_name,
            hashed_password=hashed,
            is_active=True,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)

        return UserMeResponse.model_validate(user)

    async def login(self, session: AsyncSession, data: LoginRequest) -> TokenResponse:
        """Authenticate user and return access token."""
        result = await session.execute(select(User).where(User.email == data.email))
        user = result.scalars().first()

        if not user or not user.hashed_password:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        is_valid, needs_upgrade = verify_and_check_rehash(data.password, user.hashed_password)
        if not is_valid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        if needs_upgrade:
            # Transparently upgrade legacy password hash to SHA-256 pre-hashed bcrypt
            user.hashed_password = hash_password(data.password)
            await session.commit()
            await session.refresh(user)

        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is deactivated.",
            )

        access_token = create_access_token(
            user_id=user.id,
            email=user.email,
        )
        expires_in = self.settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60

        return TokenResponse(
            access_token=access_token,
            token_type="bearer",
            expires_in=expires_in,
        )

    async def get_current_user_profile(self, session: AsyncSession, user_id: str) -> UserMeResponse:
        """Get the authenticated user's profile."""
        user = await session.get(User, user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found.",
            )
        return UserMeResponse.model_validate(user)


auth_service = AuthService()