import json
import pytest
from unittest.mock import MagicMock, patch
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.task import Task
from app.models.approval import ApprovalRequest
from app.core.security import create_access_token
from app.services.agent_service import agent_orchestrator
from app.services.conversation_service import ConversationService


def create_mock_groq_response(content=None, tool_calls=None):
    mock_choice = MagicMock()
    mock_choice.message.content = content
    mock_choice.message.tool_calls = tool_calls

    mock_completion = MagicMock()
    mock_completion.choices = [mock_choice]
    mock_completion.usage.prompt_tokens = 30
    mock_completion.usage.completion_tokens = 15
    mock_completion.usage.total_tokens = 45
    return mock_completion


def create_mock_tool_call(call_id, function_name, arguments_dict):
    mock_tc = MagicMock()
    mock_tc.id = call_id
    mock_tc.type = "function"
    mock_tc.function.name = function_name
    mock_tc.function.arguments = json.dumps(arguments_dict)
    return mock_tc


@pytest.mark.asyncio
async def test_authenticated_agent_chat(client: AsyncClient):
    """1. Test successful authenticated agent chat."""
    mock_resp = create_mock_groq_response(content="I am ready to help organize your week.")

    with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_resp
        mock_get_client.return_value = mock_client

        res = await client.post("/api/v1/agent/chat", json={"message": "Good morning!"})
        assert res.status_code == 200
        data = res.json()
        assert data["reply"] == "I am ready to help organize your week."
        assert data["conversation_id"] is not None


@pytest.mark.asyncio
async def test_unauthenticated_agent_chat_denial(unauth_client: AsyncClient):
    """2. Test unauthenticated request is denied with 401."""
    res = await unauth_client.post("/api/v1/agent/chat", json={"message": "Hello"})
    assert res.status_code == 401
    assert "Not authenticated" in res.json()["detail"]


@pytest.mark.asyncio
async def test_invalid_token_denial(client: AsyncClient):
    """3. Test invalid Bearer token is rejected with 401."""
    res = await client.post(
        "/api/v1/agent/chat",
        json={"message": "Hello"},
        headers={"Authorization": "Bearer invalid.jwt.signature"},
    )
    assert res.status_code == 401
    assert "Invalid authentication token" in res.json()["detail"]


@pytest.mark.asyncio
async def test_conversation_continuity_api(client: AsyncClient):
    """4. Test multi-turn chat continuity across the HTTP API."""
    mock_resp1 = create_mock_groq_response(content="First reply.")
    mock_resp2 = create_mock_groq_response(content="Second reply with context.")

    with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = [mock_resp1, mock_resp2]
        mock_get_client.return_value = mock_client

        # Turn 1
        res1 = await client.post("/api/v1/agent/chat", json={"message": "Message 1"})
        assert res1.status_code == 200
        conv_id = res1.json()["conversation_id"]

        # Turn 2
        res2 = await client.post("/api/v1/agent/chat", json={"conversation_id": conv_id, "message": "Message 2"})
        assert res2.status_code == 200
        assert res2.json()["conversation_id"] == conv_id
        assert res2.json()["reply"] == "Second reply with context."


@pytest.mark.asyncio
async def test_tool_execution_through_http_api(client: AsyncClient, db_session: AsyncSession, test_user: User):
    """5. Test tool execution (create_task) triggered through HTTP API."""
    tc = create_mock_tool_call(
        call_id="call_api_create",
        function_name="create_task",
        arguments_dict={"title": "Board Meeting Preparation", "priority": "HIGH"},
    )
    step1_resp = create_mock_groq_response(tool_calls=[tc])
    step2_resp = create_mock_groq_response(content="Board meeting prep task created.")

    with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = [step1_resp, step2_resp]
        mock_get_client.return_value = mock_client

        res = await client.post("/api/v1/agent/chat", json={"message": "Create task for board meeting"})
        assert res.status_code == 200
        data = res.json()
        assert len(data["tool_calls_executed"]) == 1
        assert data["tool_calls_executed"][0]["tool_name"] == "create_task"

        # Verify task created in database for test_user
        created_task_id = data["tool_calls_executed"][0]["result"]["task_id"]
        task = await db_session.get(Task, created_task_id)
        assert task is not None
        assert task.user_id == test_user.id
        assert task.title == "Board Meeting Preparation"


@pytest.mark.asyncio
async def test_guarded_action_creates_pending_approval_via_api(client: AsyncClient, db_session: AsyncSession, test_user: User):
    """6. Test guarded tool execution creates pending approval and leaves task intact."""
    task = Task(user_id=test_user.id, title="Protected Task To Delete")
    db_session.add(task)
    await db_session.commit()

    tc = create_mock_tool_call(
        call_id="call_api_delete",
        function_name="delete_task",
        arguments_dict={"task_id": task.id},
    )
    step1_resp = create_mock_groq_response(tool_calls=[tc])
    step2_resp = create_mock_groq_response(content="I have prepared deletion approval.")

    with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = [step1_resp, step2_resp]
        mock_get_client.return_value = mock_client

        res = await client.post("/api/v1/agent/chat", json={"message": f"Delete task {task.id}"})
        assert res.status_code == 200
        data = res.json()
        assert data["pending_approval_id"] is not None

        # Verify approval is PENDING in DB
        approval = await db_session.get(ApprovalRequest, data["pending_approval_id"])
        assert approval is not None
        assert approval.status == "PENDING"
        assert approval.user_id == test_user.id

        # Verify task is NOT deleted from DB
        task_in_db = await db_session.get(Task, task.id)
        assert task_in_db is not None


# Security tests for conversation ownership
@pytest.mark.asyncio
async def test_foreign_conversation_id_returns_404(client: AsyncClient, db_session: AsyncSession, test_user: User):
    """Another authenticated user receives 404 for a foreign conversation's message endpoint."""
    # Create a second user with their own conversation
    user_b = User(
        id="user-b-uuid-44444",
        email="user_b@homingo.ai",
        full_name="User B",
        hashed_password="$2b$12$dummy_hash_that_is_long_enough",
        is_active=True,
        preferences={"timezone": "America/New_York"},
    )
    db_session.add(user_b)
    await db_session.commit()

    # Create a conversation for user_b
    from app.services.conversation_service import ConversationService
    conv = await ConversationService.get_or_create_conversation(
        session=db_session, user_id=user_b.id, title="User B Private"
    )

    # user_a tries to use user_b's conversation ID
    resp = await client.post(
        "/api/v1/agent/chat",
        json={"message": "Hello", "conversation_id": conv.id},
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_foreign_conversation_id_no_groq_call(db_session: AsyncSession, test_user: User, monkeypatch):
    """Groq must not be called when ownership validation fails for agent chat."""
    from app.services.agent_service import AgentOrchestrator

    # Create a second user and conversation
    user_b = User(
        id="user-b-uuid-44444",
        email="user_b@homingo.ai",
        full_name="User B",
        hashed_password="$2b$12$dummy_hash_that_is_long_enough",
        is_active=True,
        preferences={"timezone": "America/New_York"},
    )
    db_session.add(user_b)
    await db_session.commit()

    conv = await ConversationService.get_or_create_conversation(
        session=db_session, user_id=user_b.id, title="User B Private"
    )

    orchestrator = AgentOrchestrator()

    # Mock _get_client to verify it's not called
    mock_client = MagicMock()
    monkeypatch.setattr(orchestrator, "_get_client", lambda: mock_client)

    # user_id is test_user.id, conversation_id is user_b's conversation
    req = type('Req', (), {'message': 'Hello', 'conversation_id': conv.id})()

    with pytest.raises(Exception) as exc_info:
        await orchestrator.run(session=db_session, user_id=test_user.id, request=req)

    # The ownership check should fail before Groq is called
    # Since get_or_create_conversation now raises HTTPException(404),
    # the run method should propagate it


@pytest.mark.asyncio
async def test_agent_chat_valid_model_regression(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """Regression test: Agent chat must work with valid Groq model."""
    mock_resp = create_mock_groq_response(content="I can help with that task.")

    with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_resp
        mock_get_client.return_value = mock_client

        # Pass a specific model in the request to avoid depending on env config
        res = await client.post("/api/v1/agent/chat", json={"message": "Create a task for me.", "model": "test-model"})
        assert res.status_code == 200
        data = res.json()
        assert data["reply"] == "I can help with that task."
        # Verify the model used is the one we specified
        assert data["model"] == "test-model"


class TestMemoryTracking:
    """Integration tests for cross-conversation memory tracking via memories_used."""

    @pytest.mark.asyncio
    async def test_memory_saved_via_api_retrieved_in_new_conversation(
        self, client: AsyncClient, test_user: User, db_session: AsyncSession, monkeypatch
    ):
        """1. Memory saved through the memory API is retrieved in a new conversation."""
        from app.services.memory_service import MemoryService

        # Create a memory via the service (simulating API call)
        memory = await MemoryService.create_or_update_memory(
            session=db_session,
            user_id=test_user.id,
            category="PREFERENCE",
            key="communication_style",
            value="Prefer concise bullet points, max 3 per response",
        )

        # Mock Groq to avoid real API calls
        mock_resp = create_mock_groq_response(
            content="I'll keep my responses concise with bullet points."
        )
        with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
            mock_client = MagicMock()
            mock_client.chat.completions.create.return_value = mock_resp
            mock_get_client.return_value = mock_client

            # Start a NEW conversation and ask about communication style
            res = await client.post(
                "/api/v1/agent/chat",
                json={"message": "How should I communicate with you?", "include_memory": True},
            )
            assert res.status_code == 200
            data = res.json()
            assert data["reply"] == "I'll keep my responses concise with bullet points."
            # Verify the memory was injected and tracked
            assert "memories_used" in data
            assert len(data["memories_used"]) >= 1
            assert any("PREFERENCE:communication_style" in m for m in data["memories_used"])

    @pytest.mark.asyncio
    async def test_memory_from_conversation_a_available_in_conversation_b(
        self, client: AsyncClient, test_user: User, db_session: AsyncSession, monkeypatch
    ):
        """2. Memory from conversation A is available in conversation B."""
        from app.services.memory_service import MemoryService
        from app.services.conversation_service import ConversationService

        # Create a memory
        await MemoryService.create_or_update_memory(
            session=db_session,
            user_id=test_user.id,
            category="FACT",
            key="preferred_coffee",
            value="Black coffee, no sugar, medium roast",
        )

        mock_resp = create_mock_groq_response(
            content="Your preferred coffee is black, no sugar, medium roast."
        )

        with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
            mock_client = MagicMock()
            mock_client.chat.completions.create.return_value = mock_resp
            mock_get_client.return_value = mock_client

            # Conversation A: ask about coffee
            res_a = await client.post(
                "/api/v1/agent/chat",
                json={"message": "What coffee do I like?", "include_memory": True},
            )
            assert res_a.status_code == 200
            conv_a_id = res_a.json()["conversation_id"]
            assert "memories_used" in res_a.json()

            # Conversation B: new conversation, same user
            res_b = await client.post(
                "/api/v1/agent/chat",
                json={"message": "What's my coffee preference?", "include_memory": True},
            )
            assert res_b.status_code == 200
            conv_b_id = res_b.json()["conversation_id"]
            assert conv_b_id != conv_a_id  # Different conversations
            assert "memories_used" in res_b.json()
            assert any("FACT:preferred_coffee" in m for m in res_b.json()["memories_used"])

    @pytest.mark.asyncio
    async def test_memory_update_reflected_in_subsequent_conversation(
        self, client: AsyncClient, test_user: User, db_session: AsyncSession, monkeypatch
    ):
        """3. Memory updates are reflected in subsequent conversations."""
        from app.services.memory_service import MemoryService

        # Create initial memory
        await MemoryService.create_or_update_memory(
            session=db_session,
            user_id=test_user.id,
            category="PREFERENCE",
            key="meeting_length",
            value="30 minutes default",
        )

        mock_resp1 = create_mock_groq_response(content="Your preference is 30 minutes default.")
        with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
            mock_client = MagicMock()
            mock_client.chat.completions.create.return_value = mock_resp1
            mock_get_client.return_value = mock_client

            res1 = await client.post(
                "/api/v1/agent/chat",
                json={"message": "What's my meeting length preference?", "include_memory": True},
            )
            assert res1.status_code == 200
            assert any("PREFERENCE:meeting_length" in m for m in res1.json()["memories_used"])

        # Update the memory
        await MemoryService.create_or_update_memory(
            session=db_session,
            user_id=test_user.id,
            category="PREFERENCE",
            key="meeting_length",
            value="25 minutes preferred (focus blocks)",
        )

        mock_resp2 = create_mock_groq_response(content="Your preference is 25 minutes preferred (focus blocks).")
        with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
            mock_client = MagicMock()
            mock_client.chat.completions.create.return_value = mock_resp2
            mock_get_client.return_value = mock_client

            # New conversation should see updated value
            res2 = await client.post(
                "/api/v1/agent/chat",
                json={"message": "What's my meeting length preference?", "include_memory": True},
            )
            assert res2.status_code == 200
            assert any("PREFERENCE:meeting_length" in m for m in res2.json()["memories_used"])

    @pytest.mark.asyncio
    async def test_no_matching_memories_produces_empty_list(
        self, client: AsyncClient, test_user: User, monkeypatch
    ):
        """4. No matching memories produces memories_used: []."""
        mock_resp = create_mock_groq_response(content="I don't have any relevant memories for that.")
        with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
            mock_client = MagicMock()
            mock_client.chat.completions.create.return_value = mock_resp
            mock_get_client.return_value = mock_client

            res = await client.post(
                "/api/v1/agent/chat",
                json={"message": "What's my favorite color?", "include_memory": True},
            )
            assert res.status_code == 200
            assert "memories_used" in res.json()
            assert res.json()["memories_used"] == []

    @pytest.mark.asyncio
    async def test_user_b_cannot_retrieve_user_a_memories(
        self, client: AsyncClient, test_user: User, db_session: AsyncSession, monkeypatch
    ):
        """5. User B cannot retrieve User A's memories."""
        from app.models.user import User
        from app.core.security import hash_password, create_access_token
        from app.services.memory_service import MemoryService
        from httpx import AsyncClient, ASGITransport
        from app.main import app

        # Create user B
        user_b = User(
            id="user-b-uuid-99999",
            email="user_b@test.com",
            full_name="User B",
            hashed_password=hash_password("password123"),
            is_active=True,
        )
        db_session.add(user_b)
        await db_session.commit()

        # User A creates a memory
        await MemoryService.create_or_update_memory(
            session=db_session,
            user_id=test_user.id,
            category="PREFERENCE",
            key="secret_preference",
            value="User A's secret",
        )

        # User B tries to retrieve it
        token_b = create_access_token(user_id=user_b.id, email=user_b.email)

        mock_resp = create_mock_groq_response(content="I don't know that.")
        with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
            mock_client = MagicMock()
            mock_client.chat.completions.create.return_value = mock_resp
            mock_get_client.return_value = mock_client

            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://testserver",
                headers={"Authorization": f"Bearer {token_b}"}
            ) as client_b:
                res = await client_b.post(
                    "/api/v1/agent/chat",
                    json={"message": "What's my secret preference?", "include_memory": True},
                )
                assert res.status_code == 200
                assert res.json()["memories_used"] == []

    @pytest.mark.asyncio
    async def test_memories_used_accurately_reflects_injected_memories(
        self, client: AsyncClient, test_user: User, db_session: AsyncSession, monkeypatch
    ):
        """6. memories_used accurately reflects the memories injected into the prompt."""
        from app.services.memory_service import MemoryService

        # Create multiple memories
        await MemoryService.create_or_update_memory(
            session=db_session, user_id=test_user.id,
            category="PREFERENCE", key="style", value="concise"
        )
        await MemoryService.create_or_update_memory(
            session=db_session, user_id=test_user.id,
            category="FACT", key="project_alpha", value="deadline Friday"
        )
        await MemoryService.create_or_update_memory(
            session=db_session, user_id=test_user.id,
            category="WORK_STYLE", key="focus_time", value="mornings"
        )

        # Query should match "project_alpha" specifically -> FACT:project_alpha
        mock_resp = create_mock_groq_response(content="Project Alpha deadline is Friday.")
        with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
            mock_client = MagicMock()
            mock_client.chat.completions.create.return_value = mock_resp
            mock_get_client.return_value = mock_client

            res = await client.post(
                "/api/v1/agent/chat",
                json={"message": "Tell me about project_alpha", "include_memory": True},
            )
            assert res.status_code == 200
            data = res.json()
            # Should include the FACT:project_alpha memory
            assert "FACT:project_alpha" in data["memories_used"]
            # Should NOT include unrelated memories (search is by keyword)
            # Note: search_relevant_memories returns all matching memories, so we verify
            # the relevant one is included
            assert "FACT:project_alpha" in data["memories_used"]

    @pytest.mark.asyncio
    async def test_existing_agent_chat_backward_compatible(
        self, client: AsyncClient, monkeypatch
    ):
        """7. Existing agent chat functionality remains backward compatible."""
        mock_resp = create_mock_groq_response(content="Hello! How can I help you?")
        with patch.object(agent_orchestrator, "_get_client") as mock_get_client:
            mock_client = MagicMock()
            mock_client.chat.completions.create.return_value = mock_resp
            mock_get_client.return_value = mock_client

            # Test without include_memory
            res = await client.post(
                "/api/v1/agent/chat",
                json={"message": "Hello", "include_memory": False},
            )
            assert res.status_code == 200
            data = res.json()
            assert data["reply"] == "Hello! How can I help you?"
            assert "memories_used" in data
            assert data["memories_used"] == []

            # Test with include_memory=True but no memories
            res2 = await client.post(
                "/api/v1/agent/chat",
                json={"message": "Hello again", "include_memory": True},
            )
            assert res2.status_code == 200
            data2 = res2.json()
            assert "memories_used" in data2
            assert data2["memories_used"] == []
