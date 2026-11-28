import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException
from httpx import AsyncClient
from app.models.user import User
from app.services.conversation_service import ConversationService


@pytest.mark.asyncio
async def test_conversation_history_persistence(db_session: AsyncSession, test_user: User):
    """Test conversation thread creation, message additions, and chronological history retrieval."""
    # 1. Create conversation
    conv = await ConversationService.get_or_create_conversation(
        session=db_session,
        user_id=test_user.id,
        title="Weekly Planning",
    )
    assert conv.id is not None
    assert conv.title == "Weekly Planning"

    # 2. Add multiple messages
    msg1 = await ConversationService.add_message(
        session=db_session,
        conversation_id=conv.id,
        user_id=test_user.id,
        sender_role="user",
        content="Good morning, Chief.",
    )
    msg2 = await ConversationService.add_message(
        session=db_session,
        conversation_id=conv.id,
        user_id=test_user.id,
        sender_role="assistant",
        content="Good morning. Here are your 3 top priorities today.",
        model="llama-3.1-70b-versatile",
    )
    msg3 = await ConversationService.add_message(
        session=db_session,
        conversation_id=conv.id,
        user_id=test_user.id,
        sender_role="user",
        content="Reschedule my 2 PM meeting.",
    )

    # 3. Retrieve history with limit
    history = await ConversationService.get_conversation_history(
        session=db_session,
        conversation_id=conv.id,
        user_id=test_user.id,
        limit=2,
    )
    # Chronological ordering of last 2 messages
    assert len(history) == 2
    assert history[0].content == msg2.content
    assert history[1].content == msg3.content

    # 4. List user conversations
    convs = await ConversationService.list_user_conversations(
        session=db_session, user_id=test_user.id
    )
    assert len(convs) >= 1
    assert convs[0].id == conv.id


@pytest.mark.asyncio
async def test_user_cannot_access_another_user_conversation_history(
    db_session: AsyncSession, test_user: User, client: AsyncClient
):
    """A user cannot retrieve another user's conversation history."""
    # Create a second user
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

    # user1 tries to retrieve user2's conversation history
    resp = await client.get(f"/api/v1/conversations/{conv.id}/messages")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_invalid_conversation_id_raises_404(db_session: AsyncSession, test_user: User):
    """An invalid conversation ID raises 404."""
    fake_id = "nonexistent-conversation-id"
    with pytest.raises(HTTPException) as exc_info:
        await ConversationService.get_or_create_conversation(
            session=db_session,
            user_id=test_user.id,
            conversation_id=fake_id,
        )
    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Conversation not found"


@pytest.mark.asyncio
async def test_omitting_conversation_id_creates_new(db_session: AsyncSession, test_user: User):
    """Omitting the conversation ID still creates a new conversation."""
    conv = await ConversationService.get_or_create_conversation(
        session=db_session,
        user_id=test_user.id,
    )
    assert conv.id is not None
    assert conv.user_id == test_user.id


@pytest.mark.asyncio
async def test_list_conversations_endpoint_no_lazy_load_error(
    db_session: AsyncSession, test_user: User, client: AsyncClient
):
    """Regression test: GET /conversations must not trigger lazy-load of messages relationship."""
    # Create a conversation with messages
    conv = await ConversationService.get_or_create_conversation(
        session=db_session, user_id=test_user.id, title="Test Conv"
    )
    await ConversationService.add_message(
        session=db_session,
        conversation_id=conv.id,
        user_id=test_user.id,
        sender_role="user",
        content="Test message",
    )

    # Call the list endpoint - must not raise MissingGreenlet error
    resp = await client.get("/api/v1/conversations?limit=20")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["id"] == conv.id
    assert data[0]["title"] == "Test Conv"
    # messages field should not be present in list response
    assert "messages" not in data[0]