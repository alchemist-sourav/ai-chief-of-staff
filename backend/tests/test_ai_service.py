import pytest
from unittest.mock import MagicMock, patch
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException
from app.models.user import User
from app.services.ai_service import GroqAIService
from app.services.memory_service import MemoryService
from app.schemas.ai import AIChatRequest, AITestRequest


def test_ai_service_config():
    """Verify AI service configures the default model and settings."""
    service = GroqAIService()
    # The model should be configured (non-empty string), not a specific hardcoded value
    assert service.settings.GROQ_MODEL
    assert isinstance(service.settings.GROQ_MODEL, str)
    assert len(service.settings.GROQ_MODEL) > 0
    assert service.settings.GROQ_TIMEOUT_SECONDS == 30.0


@pytest.mark.asyncio
async def test_ai_chat_foreign_conversation_id_rejected_service(db_session: AsyncSession, test_user: User):
    """A foreign conversation ID is rejected by the AI chat service."""
    from app.services.conversation_service import ConversationService

    # Create a second user and conversation
    user2 = User(
        id="user-two-uuid-88888",
        email="second_executive@homingo.ai",
        full_name="Second Chief",
        hashed_password="$2b$12$dummy_hash_that_is_long_enough",
        is_active=True,
        preferences={"timezone": "America/New_York"},
    )
    db_session.add(user2)
    await db_session.commit()

    # Create a conversation for user2
    conv = await ConversationService.get_or_create_conversation(
        session=db_session, user_id=user2.id, title="User2 Secret Plan"
    )

    # user1 tries to use user2's conversation ID - should raise 404
    with pytest.raises(HTTPException) as exc_info:
        await ConversationService.get_or_create_conversation(
            session=db_session,
            user_id=test_user.id,
            conversation_id=conv.id,
        )
    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Conversation not found"


@pytest.mark.asyncio
async def test_ai_chat_existing_continuity_works(db_session: AsyncSession, test_user: User):
    """Existing conversation continuity continues working."""
    from app.services.conversation_service import ConversationService

    # Create a conversation for test_user
    conv = await ConversationService.get_or_create_conversation(
        session=db_session, user_id=test_user.id, title="Test Thread"
    )

    # Add a message
    await ConversationService.add_message(
        session=db_session,
        conversation_id=conv.id,
        user_id=test_user.id,
        sender_role="user",
        content="Existing message",
    )

    # Retrieve history - should work
    history = await ConversationService.get_conversation_history(
        session=db_session,
        conversation_id=conv.id,
        user_id=test_user.id,
        limit=10,
    )
    assert len(history) >= 1