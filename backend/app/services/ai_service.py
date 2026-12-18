import asyncio
import inspect
import logging
import math
import random
import time
from typing import Optional, List, Dict, Any
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from groq import (
    Groq,
    AuthenticationError,
    RateLimitError,
    APITimeoutError,
    APIConnectionError,
    APIStatusError,
    GroqError,
)

from app.core.config import Settings, get_settings
from app.services.memory_service import MemoryService
from app.services.conversation_service import ConversationService
from app.schemas.ai import AIChatRequest, AIChatResponse, AITestRequest, AITestResponse

logger = logging.getLogger("ai_chief_of_staff.ai_service")


class GroqAIService:
    """Modular AI service orchestrating Groq LLM calls, context assembly, and persistent history."""

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self._client: Optional[Groq] = None
        self._groq_semaphore: Optional[asyncio.Semaphore] = None
        self._groq_semaphore_loop: Optional[asyncio.AbstractEventLoop] = None

    def _get_client(self) -> Groq:
        """Instantiate or reuse cached Groq client with validation."""
        api_key = self.settings.GROQ_API_KEY.strip() if self.settings.GROQ_API_KEY else ""
        if not api_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Groq API key is not configured. Please set GROQ_API_KEY.",
            )
        if self._client is None:
            self._client = Groq(
                api_key=api_key,
                timeout=self.settings.GROQ_TIMEOUT_SECONDS,
            )
        return self._client

    def _get_semaphore(self) -> asyncio.Semaphore:
        """Return a concurrency-limiting semaphore bound to the active event loop."""
        loop = asyncio.get_running_loop()
        if self._groq_semaphore is None or self._groq_semaphore_loop is not loop:
            self._groq_semaphore = asyncio.Semaphore(self.settings.GROQ_CONCURRENCY_LIMIT)
            self._groq_semaphore_loop = loop
        return self._groq_semaphore

    def _extract_retry_after(self, e: Exception) -> Optional[float]:
        """Extract Retry-After seconds from a Groq exception, if available."""
        try:
            headers = getattr(e, "headers", None) or getattr(e.response, "headers", None)
            if headers:
                retry_after = headers.get("Retry-After") or headers.get("retry-after")
                if retry_after is not None:
                    parsed = float(retry_after)
                    if math.isfinite(parsed) and parsed >= 0:
                        return parsed
        except Exception:
            pass
        return None

    def _is_retryable(self, e: Exception) -> bool:
        """Determine whether a Groq exception should be retried."""
        if isinstance(e, RateLimitError):
            return True
        if isinstance(e, APITimeoutError):
            return True
        if isinstance(e, APIConnectionError):
            return True
        if isinstance(e, APIStatusError):
            status_code = getattr(e, "status_code", None)
            if status_code is None:
                return False
            try:
                if status_code >= 500:
                    return True
                if status_code == 429:
                    return True
            except TypeError:
                return False
        return False

    def _handle_groq_exception(self, e: Exception) -> HTTPException:
        """Translate Groq SDK exceptions to clean FastAPI HTTPExceptions."""
        if isinstance(e, AuthenticationError):
            logger.error("Groq AI authentication failed", exc_info=True)
            return HTTPException(status_code=503, detail="AI service authentication failed.")
        elif isinstance(e, RateLimitError):
            logger.warning("Groq API rate limit exceeded")
            return HTTPException(status_code=429, detail="AI service rate limit exceeded. Please retry momentarily.")
        elif isinstance(e, APITimeoutError):
            logger.error("Groq API request timed out")
            return HTTPException(status_code=504, detail="AI service request timed out")
        elif isinstance(e, (APIConnectionError, APIStatusError)):
            error_body = getattr(e, 'body', None)
            if error_body:
                logger.error(f"Groq API error response: {error_body}")
            else:
                logger.error(f"Groq API connection/error: {str(e)}")
            return HTTPException(status_code=502, detail="AI service gateway error")
        elif isinstance(e, GroqError):
            logger.error("Groq AI error occurred", exc_info=True)
            return HTTPException(status_code=500, detail="AI service error")
        else:
            logger.exception("Unexpected AI service error")
            return HTTPException(status_code=500, detail="Unexpected AI service error")

    async def _groq_request_with_retry(
        self,
        request_fn,
        max_retries: Optional[int] = None,
        max_wait_seconds: Optional[float] = None,
        base_backoff: Optional[float] = None,
    ) -> Any:
        """Execute a Groq SDK request with centralized retry logic.

        Handles rate limiting (429), transient errors (5xx, timeouts,
        connection errors) with exponential backoff and jitter. Respects
        Retry-After headers when available and enforces ``max_wait_seconds``
        as a total retry-wait budget across all attempts.

        Supports both synchronous SDK callables (executed via
        ``asyncio.to_thread`` so the event loop is never blocked) and
        async callables. The concurrency semaphore is held only while the
        request itself is in flight and is released before any retry backoff.
        """
        max_retries = max_retries if max_retries is not None else self.settings.GROQ_MAX_RETRIES
        max_wait = max_wait_seconds if max_wait_seconds is not None else self.settings.GROQ_MAX_WAIT_SECONDS
        base = base_backoff if base_backoff is not None else self.settings.GROQ_BASE_BACKOFF_SECONDS

        semaphore = self._get_semaphore()
        last_exception: Optional[Exception] = None
        total_wait_used = 0.0

        async def _invoke_request() -> Any:
            if inspect.iscoroutinefunction(request_fn):
                result = await request_fn()
            else:
                result = await asyncio.to_thread(request_fn)
            if inspect.isawaitable(result):
                return await result
            return result

        for attempt in range(max_retries + 1):
            try:
                async with semaphore:
                    return await _invoke_request()
            except Exception as e:
                last_exception = e

                if not self._is_retryable(e):
                    raise self._handle_groq_exception(e)

                if attempt >= max_retries:
                    logger.warning(
                        "Groq request exhausted %d retries; last error: %s",
                        max_retries,
                        type(e).__name__,
                    )
                    raise self._handle_groq_exception(e)

                remaining_budget = max_wait - total_wait_used
                if remaining_budget <= 0:
                    logger.warning(
                        "Groq total retry wait budget (%.1fs) exhausted after %d attempts; last error: %s",
                        max_wait,
                        attempt + 1,
                        type(e).__name__,
                    )
                    raise self._handle_groq_exception(e)

                # Determine wait time: Retry-After header > exponential backoff with jitter
                retry_after = self._extract_retry_after(e)
                if retry_after is not None:
                    wait = min(retry_after, remaining_budget)
                    logger.warning(
                        "Groq rate limited (attempt %d/%d); waiting %.2fs per Retry-After header (remaining budget %.2fs)",
                        attempt + 1,
                        max_retries + 1,
                        wait,
                        remaining_budget,
                    )
                else:
                    exponential = base * (2 ** attempt)
                    jitter = random.uniform(0, exponential * 0.1)
                    wait = min(exponential + jitter, remaining_budget)
                    logger.warning(
                        "Groq retryable error (attempt %d/%d): %s; waiting %.2fs (remaining budget %.2fs)",
                        attempt + 1,
                        max_retries + 1,
                        type(e).__name__,
                        wait,
                        remaining_budget,
                    )

                total_wait_used += wait
                await asyncio.sleep(wait)

        if last_exception:
            raise self._handle_groq_exception(last_exception)
        raise HTTPException(status_code=500, detail="AI service error")

    async def complete_text(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        max_tokens: int = 1024,
        temperature: float = 0.3,
    ) -> str:
        """Run a stateless chat completion without persisting any records.

        This is the dedicated path for non-conversational workloads (such as
        email classification and batch analysis). It never creates a
        ``Conversation`` or ``Message`` row, unlike :meth:`chat`.
        """
        client = self._get_client()
        model_to_use = model or self.settings.GROQ_MODEL

        def _do_request() -> str:
            completion = client.chat.completions.create(
                model=model_to_use,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            return (completion.choices[0].message.content or "").strip()

        try:
            return await self._groq_request_with_retry(_do_request)
        except HTTPException:
            raise
        except Exception as e:
            raise self._handle_groq_exception(e)

    def test_completion(self, request: AITestRequest) -> AITestResponse:
        """Synchronous/direct completion for health verification and tests (preserves /api/ai/test)."""
        client = self._get_client()
        model_to_use = request.model or self.settings.GROQ_MODEL

        messages = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": request.message})

        try:
            completion = client.chat.completions.create(
                model=model_to_use,
                messages=messages,
                max_tokens=request.max_tokens or 250,
                temperature=0.3,
            )
            content = completion.choices[0].message.content or ""
            usage_data = None
            if completion.usage:
                usage_data = {
                    "prompt_tokens": completion.usage.prompt_tokens,
                    "completion_tokens": completion.usage.completion_tokens,
                    "total_tokens": completion.usage.total_tokens,
                }
            return AITestResponse(
                status="success",
                model=model_to_use,
                prompt=request.message,
                response=content.strip(),
                usage=usage_data,
            )
        except Exception as e:
            raise self._handle_groq_exception(e)

    async def chat(
        self,
        session: AsyncSession,
        user_id: str,
        request: AIChatRequest,
    ) -> AIChatResponse:
        """Multi-turn conversation with memory injection, Groq completion, and history persistence."""

        # 1. Validate or create conversation thread FIRST (before Groq client init)
        conversation = await ConversationService.get_or_create_conversation(
            session=session,
            user_id=user_id,
            conversation_id=request.conversation_id,
        )

        model_to_use = request.model or self.settings.GROQ_MODEL

        # 2. Retrieve user memory context if requested
        memory_context = ""
        memories_used_keys = []
        if request.include_memory:
            relevant_memories = await MemoryService.search_relevant_memories(
                session=session,
                user_id=user_id,
                query_text=request.message,
                limit=10,
            )
            if relevant_memories:
                memory_context = MemoryService.format_memories_for_prompt(relevant_memories)
                memories_used_keys = [f"{m.category}:{m.key}" for m in relevant_memories]

        # 3. Build system instruction
        base_system_prompt = (
            "You are an elite, proactive AI Chief of Staff. "
            "Your objective is to help the user manage everyday responsibilities, organize their priorities, "
            "draft communications, and prepare action proposals. "
            "Communicate with executive precision: clear, concise, actionable, and courteous."
        )
        if memory_context:
            full_system_prompt = f"{base_system_prompt}\n\n{memory_context}"
        else:
            full_system_prompt = base_system_prompt

        # 4. Fetch prior message history (last 10 turns)
        history_messages = await ConversationService.get_conversation_history(
            session=session,
            conversation_id=conversation.id,
            user_id=user_id,
            limit=10,
        )

        # 5. Assemble messages array for Groq
        llm_messages: List[Dict[str, str]] = [{"role": "system", "content": full_system_prompt}]
        for msg in history_messages:
            if msg.sender_role in ["user", "assistant"]:
                llm_messages.append({"role": msg.sender_role, "content": msg.content})

        llm_messages.append({"role": "user", "content": request.message})

        # 6. Instantiate Groq client AFTER ownership validation
        client = self._get_client()

        # 7. Call Groq with centralized retry logic (non-blocking via asyncio.to_thread)
        def _do_chat_request():
            logger.info(f"Calling Groq LLM ({model_to_use}) for user {user_id}")
            completion = client.chat.completions.create(
                model=model_to_use,
                messages=llm_messages,
                max_tokens=1024,
                temperature=0.3,
            )
            reply_text = (completion.choices[0].message.content or "").strip()
            usage_dict = None
            if completion.usage:
                usage_dict = {
                    "prompt_tokens": completion.usage.prompt_tokens,
                    "completion_tokens": completion.usage.completion_tokens,
                    "total_tokens": completion.usage.total_tokens,
                }
            return reply_text, usage_dict

        try:
            reply_text, usage_dict = await self._groq_request_with_retry(_do_chat_request)
        except HTTPException:
            raise
        except Exception as e:
            raise self._handle_groq_exception(e)

        # 8. Persist user message to DB
        user_msg_record = await ConversationService.add_message(
            session=session,
            conversation_id=conversation.id,
            user_id=user_id,
            sender_role="user",
            content=request.message,
            model=model_to_use,
        )

        # 9. Persist assistant reply to DB
        assistant_msg_record = await ConversationService.add_message(
            session=session,
            conversation_id=conversation.id,
            user_id=user_id,
            sender_role="assistant",
            content=reply_text,
            model=model_to_use,
            metadata_json={"usage": usage_dict, "memories_used": memories_used_keys},
        )

        return AIChatResponse(
            conversation_id=conversation.id,
            user_message_id=user_msg_record.id,
            assistant_message_id=assistant_msg_record.id,
            model=model_to_use,
            reply=reply_text,
            memories_used=memories_used_keys,
            usage=usage_dict,
        )


ai_service = GroqAIService()