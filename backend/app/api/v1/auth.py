from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_current_user
from app.models.user import User
from app.schemas.auth import (
    RegisterRequest,
    LoginRequest,
    TokenResponse,
    UserMeResponse,
)
from app.services.auth_service import auth_service
from app.core.limiter import conditional_limiter

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=UserMeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register new user",
    description="Create a new user account with email and password.",
    responses={
        201: {"description": "User created successfully."},
        409: {"description": "Email already registered."},
        422: {"description": "Validation error (email format, password length)."},
        429: {"description": "Rate limit exceeded (3 registrations per minute)."},
    },
)
@conditional_limiter.limit("3/minute")
async def register(
    request: Request,
    data: RegisterRequest,
    session: AsyncSession = Depends(get_db),
) -> UserMeResponse:
    """Register a new user account with rate limiting (3/minute)."""
    return await auth_service.register(session=session, data=data)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="User login",
    description="Authenticate with email and password, return JWT access token.",
    responses={
        200: {"description": "Login successful, returns access token."},
        401: {"description": "Invalid credentials."},
        403: {"description": "Account deactivated."},
        422: {"description": "Validation error."},
        429: {"description": "Rate limit exceeded (5 logins per minute)."},
    },
)
@conditional_limiter.limit("5/minute")
async def login(
    request: Request,
    data: LoginRequest,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Authenticate user and return access token with rate limiting (5/minute)."""
    return await auth_service.login(session=session, data=data)


@router.get(
    "/me",
    response_model=UserMeResponse,
    summary="Get current user profile",
    description="Return the authenticated user's profile information.",
    responses={
        200: {"description": "Current user profile."},
        401: {"description": "Not authenticated or invalid token."},
        403: {"description": "Account deactivated."},
    },
)
async def get_me(
    current_user: User = Depends(get_current_user),
) -> UserMeResponse:
    """Get the authenticated user's profile."""
    return UserMeResponse.model_validate(current_user)