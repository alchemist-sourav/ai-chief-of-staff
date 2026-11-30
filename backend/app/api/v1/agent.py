from fastapi import APIRouter, Depends, HTTPException, Request, status
import logging

from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_user
from app.core.config import get_settings
from app.core.limiter import conditional_limiter
from app.models.user import User
from app.schemas.agent import AgentChatRequest, AgentChatResponse
from app.services.agent_service import agent_orchestrator

settings = get_settings()

router = APIRouter(prefix="/agent", tags=["AI Agent"])


@router.post(
    "/chat",
    response_model=AgentChatResponse,
    summary="Agent Chat Loop",
    description="Send a command or query to the autonomous AI Chief of Staff. Executes multi-step tool calls and returns final response.",
    responses={
        200: {"description": "Agent completed reasoning and generated response."},
        401: {"description": "Unauthenticated access."},
        429: {"description": "Rate limit exceeded."},
        500: {"description": "Internal agent error."},
    },
)
@conditional_limiter.limit(settings.RATELIMIT_AGENT_CHAT)
async def agent_chat(
    request: Request,
    request_data: AgentChatRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AgentChatResponse:
    """Autonomous agent orchestration endpoint with tool calling, memory context, and approval generation."""
    try:
        return await agent_orchestrator.run(
            session=session,
            user_id=current_user.id,
            request=request_data,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Unexpected error during agent execution")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred during agent execution.",
        )
