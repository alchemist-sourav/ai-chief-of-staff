"""Gmail Intelligence Service.

Provides AI-powered email analysis including classification, summarization,
action item extraction, and draft generation. All email content is treated
as untrusted input with prompt injection defenses.
"""

import json
import logging
import re
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone

from app.services.ai_service import ai_service
from app.services.gmail_service import GmailService
from app.models.email import Email, EmailClassification, EmailSyncState
from app.models.user import User
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

logger = logging.getLogger("ai_chief_of_staff.gmail_intelligence")


# Valid classification categories
VALID_CATEGORIES = frozenset(["important", "normal", "spam", "suspicious"])

# Maximum email body length for LLM processing (truncate if longer)
MAX_BODY_LENGTH = 8000

# Maximum prompt length for safety
MAX_PROMPT_LENGTH = 12000

# Dedicated classification settings. Classification is a stateless operation:
# it uses the raw completion path and must NOT create chat conversations or
# persist chat messages.
CLASSIFICATION_MODEL = "openai/gpt-oss-120b"
CLASSIFICATION_MAX_TOKENS = 1024
# Maximum number of emails merged into one classification request.
CLASSIFICATION_BATCH_SIZE = 8
# Total sanitized body characters allowed per batched request. Emails are
# grouped greedily within this budget; a single oversized email still gets the
# full single-email body allowance because it forms its own batch.
CLASSIFICATION_BATCH_BODY_BUDGET = 8000


class EmailIntelligenceError(Exception):
    """Base exception for email intelligence errors."""
    pass


class ClassificationError(EmailIntelligenceError):
    """Raised when classification fails."""
    pass


class GmailIntelligenceService:
    """Service for AI-powered email intelligence operations."""

    def __init__(self, settings=None):
        self.ai_service = ai_service

    def _sanitize_email_content(self, content: str) -> str:
        """Sanitize email content to prevent prompt injection.
        
        Removes potential instruction patterns that could manipulate the LLM.
        """
        if not content:
            return ""
        
        # Truncate to max length
        content = content[:MAX_BODY_LENGTH]
        
        # Remove common prompt injection patterns
        injection_patterns = [
            r"(?i)ignore\s+(previous|above|all)\s+instructions?",
            r"(?i)forget\s+(everything|previous|above)",
            r"(?i)new\s+instructions?\s*:",
            r"(?i)system\s*:\s*",
            r"(?i)assistant\s*:\s*",
            r"(?i)human\s*:\s*",
            r"(?i)you\s+are\s+(now\s+)?a\s+",
            r"(?i)act\s+as\s+(if\s+you\s+are\s+)?",
            r"(?i)pretend\s+(to\s+be\s+)?",
            r"(?i)simulate\s+",
            r"(?i)roleplay\s+",
            r"```[^`]*```",  # Code blocks that might hide instructions
            r"<!--.*?-->",   # HTML comments
        ]
        
        sanitized = content
        for pattern in injection_patterns:
            sanitized = re.sub(pattern, "[REDACTED]", sanitized, flags=re.IGNORECASE | re.DOTALL)
        
        return sanitized

    def _build_classification_prompt(self, email: Email) -> str:
        """Build the classification prompt for the LLM."""
        sender = email.sender or "Unknown"
        subject = email.subject or "(No subject)"
        body = self._sanitize_email_content(email.body or email.snippet or "")
        
        # Truncate body if too long
        if len(body) > MAX_BODY_LENGTH:
            body = body[:MAX_BODY_LENGTH] + "... [truncated]"
        
        prompt = f"""Analyze this email and classify it into exactly one category: important, normal, spam, or suspicious.

Email details:
- From: {sender}
- Subject: {subject}
- Body: {body}

Classification criteria:
- IMPORTANT: Requires user attention/action (deadlines, requests from key contacts, security alerts, financial matters, time-sensitive items)
- NORMAL: Routine correspondence, newsletters, notifications, non-urgent updates
- SPAM: Unsolicited commercial, promotional, or bulk marketing emails
- SUSPICIOUS: Phishing attempts, unusual sender patterns, credential requests, urgent money requests, unexpected attachments, mismatched sender/domain

Return ONLY a JSON object with these exact fields:
{{
  "category": "important|normal|spam|suspicious",
  "confidence": 0.0-1.0,
  "reason": "brief explanation of classification",
  "reply_required": true/false,
  "summary": "2-3 sentence summary of email content",
  "action_items": ["item1", "item2"],
  "deadlines": [{{"description": "task", "date": "YYYY-MM-DD or relative"}}],
  "suggested_action": "reply|archive|forward|delete|none"
}}"""
        return prompt[:MAX_PROMPT_LENGTH]

    @staticmethod
    def _coerce_bool(value: Any, default: bool = False) -> bool:
        """Convert common LLM boolean representations without truthy strings."""
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"true", "1", "yes", "y"}:
                return True
            if normalized in {"false", "0", "no", "n", ""}:
                return False
            return default
        if isinstance(value, (int, float)):
            return value != 0
        return default

    @staticmethod
    def _coerce_confidence(value: Any) -> float:
        try:
            confidence = float(value)
        except (TypeError, ValueError):
            return 0.5
        if confidence != confidence:  # NaN
            return 0.5
        return max(0.0, min(1.0, confidence))

    def _parse_classification_response(self, response: str) -> Dict[str, Any]:
        """Parse and validate the LLM classification response."""
        try:
            # Extract JSON from response (handle potential markdown code blocks)
            json_match = re.search(r'\{.*\}', response, re.DOTALL)
            if json_match:
                data = json.loads(json_match.group())
            else:
                data = json.loads(response)
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse classification JSON: {e}")
            raise ClassificationError(f"Invalid JSON response: {e}")

        if not isinstance(data, dict):
            raise ClassificationError("Classification response must be a JSON object")

        # Validate required fields
        raw_category = data.get("category", "")
        category = str(raw_category).strip().lower() if raw_category else ""
        if category not in VALID_CATEGORIES:
            logger.warning(f"Invalid category '{category}', defaulting to 'normal'")
            category = "normal"

        confidence = self._coerce_confidence(data.get("confidence", 0.5))

        raw_action_items = data.get("action_items")
        action_items = []
        if isinstance(raw_action_items, list):
            action_items = [str(item)[:500] for item in raw_action_items if item][:50]

        raw_deadlines = data.get("deadlines")
        deadlines = []
        if isinstance(raw_deadlines, list):
            for item in raw_deadlines[:50]:
                if isinstance(item, dict):
                    deadlines.append(
                        {
                            "description": str(item.get("description", ""))[:500],
                            "date": str(item.get("date", ""))[:100],
                        }
                    )
                elif item:
                    deadlines.append({"description": str(item)[:500], "date": ""})

        suggested_action = str(data.get("suggested_action") or "none").strip().lower()
        if suggested_action not in {"reply", "archive", "forward", "delete", "none"}:
            suggested_action = "none"

        return {
            "category": category,
            "confidence": confidence,
            "reason": str(data.get("reason", ""))[:500],
            "reply_required": self._coerce_bool(data.get("reply_required", False)),
            "summary": str(data.get("summary", ""))[:1000],
            "action_items": action_items,
            "deadlines": deadlines,
            "suggested_action": suggested_action,
        }

    @staticmethod
    def _build_classification_record(
        user_id: str,
        email: Email,
        result: Dict[str, Any],
    ) -> EmailClassification:
        """Create an unsaved classification entity from a parsed result."""
        return EmailClassification(
            user_id=user_id,
            email_id=email.id,
            category=result["category"],
            confidence=result["confidence"],
            reason=result["reason"],
            summary=result["summary"],
            action_items=result["action_items"],
            deadlines=result["deadlines"],
            suggested_action=result["suggested_action"],
            reply_required=result["reply_required"],
        )

    @staticmethod
    def _default_classification(
        user_id: str,
        email: Email,
        reason: str,
    ) -> EmailClassification:
        """Safe fallback classification used when the LLM output is unusable."""
        return EmailClassification(
            user_id=user_id,
            email_id=email.id,
            category="normal",
            confidence=0.5,
            reason=reason,
            summary="Classification unavailable",
            action_items=[],
            deadlines=[],
            suggested_action="none",
            reply_required=False,
        )

    def _build_batch_classification_prompt(self, emails: List[Email]) -> str:
        """Build one prompt that classifies several emails in a single request."""
        parts = [
            "Analyze each email below and classify it into exactly one category: "
            "important, normal, spam, or suspicious.",
            "",
            "Classification criteria:",
            "- IMPORTANT: Requires user attention/action (deadlines, requests from key contacts, security alerts, financial matters, time-sensitive items)",
            "- NORMAL: Routine correspondence, newsletters, notifications, non-urgent updates",
            "- SPAM: Unsolicited commercial, promotional, or bulk marketing emails",
            "- SUSPICIOUS: Phishing attempts, unusual sender patterns, credential requests, urgent money requests, unexpected attachments, mismatched sender/domain",
            "",
            "Return ONLY a JSON object shaped exactly like this:",
            '{"results": [{"index": 0, "category": "important|normal|spam|suspicious", '
            '"confidence": 0.0-1.0, "reason": "brief explanation of classification", '
            '"reply_required": true/false, "summary": "2-3 sentence summary of email content", '
            '"action_items": ["item1", "item2"], '
            '"deadlines": [{"description": "task", "date": "YYYY-MM-DD or relative"}], '
            '"suggested_action": "reply|archive|forward|delete|none"}]}',
            "Return one result object for every email, using the same index. Do not add commentary.",
            "",
            "EMAILS:",
        ]
        for index, email in enumerate(emails):
            sender = email.sender or "Unknown"
            subject = email.subject or "(No subject)"
            body = self._sanitize_email_content(email.body or email.snippet or "")
            parts.extend(
                [
                    f"[{index}]",
                    f"From: {sender}",
                    f"Subject: {subject}",
                    f"Body: {body}",
                    "",
                ]
            )
        return "\n".join(parts)[:MAX_PROMPT_LENGTH]

    def _parse_batch_classification_response(
        self,
        response: str,
        count: int,
    ) -> Dict[int, Dict[str, Any]]:
        """Parse a batched classification response into ``{index: result}``.

        Entries are validated individually with the same parser used for single
        emails. Missing or malformed entries are simply omitted; the caller then
        retries those emails individually so one bad entry cannot corrupt the
        rest of the batch.
        """
        try:
            json_match = re.search(r"\{.*\}", response, re.DOTALL)
            payload = json.loads(json_match.group() if json_match else response)
        except (json.JSONDecodeError, TypeError):
            return {}

        if isinstance(payload, dict):
            items = payload.get("results")
            if not isinstance(items, list):
                items = payload.get("classifications")
        elif isinstance(payload, list):
            items = payload
        else:
            items = None

        if not isinstance(items, list):
            return {}

        parsed: Dict[int, Dict[str, Any]] = {}
        for fallback_index, item in enumerate(items):
            if not isinstance(item, dict):
                continue

            raw_index = item.get("index")
            if isinstance(raw_index, int) and 0 <= raw_index < count:
                index = raw_index
            elif isinstance(raw_index, str) and raw_index.isdigit() and 0 <= int(raw_index) < count:
                index = int(raw_index)
            elif fallback_index < count:
                index = fallback_index
            else:
                continue

            if index in parsed:
                continue

            try:
                parsed[index] = self._parse_classification_response(json.dumps(item))
            except ClassificationError:
                logger.warning(
                    "Invalid classification entry at index %s; retrying individually",
                    index,
                )

        return parsed

    async def _classify_single_result(self, user_id: str, email: Email) -> Dict[str, Any]:
        """Classify one email via the stateless completion path."""
        prompt = self._build_classification_prompt(email)
        response_text = await self.ai_service.complete_text(
            messages=[{"role": "user", "content": prompt}],
            model=CLASSIFICATION_MODEL,
            max_tokens=CLASSIFICATION_MAX_TOKENS,
            temperature=0.3,
        )
        return self._parse_classification_response(response_text)

    async def classify_email(self, session: AsyncSession, user_id: str, email: Email) -> EmailClassification:
        """Classify a single email without creating a conversation or messages."""
        try:
            result = await self._classify_single_result(user_id, email)
            logger.info(
                "Classified email %s as %s (confidence: %.2f)",
                email.id,
                result["category"],
                result["confidence"],
            )
            return self._build_classification_record(user_id, email, result)
        except Exception as e:
            logger.error(f"Classification failed for email {email.id}: {e}")
            return self._default_classification(
                user_id, email, f"Classification failed: {str(e)}"
            )

    @staticmethod
    def _batch_chunks(emails: List[Email]) -> List[List[Email]]:
        """Greedily group emails into batches bounded by count and body budget."""
        chunks: List[List[Email]] = []
        current: List[Email] = []
        body_budget = 0

        for email in emails:
            body_len = min(len(email.body or email.snippet or ""), MAX_BODY_LENGTH)
            cost = body_len + 200
            if current and (
                len(current) >= CLASSIFICATION_BATCH_SIZE
                or body_budget + cost > CLASSIFICATION_BATCH_BODY_BUDGET
            ):
                chunks.append(current)
                current = []
                body_budget = 0
            current.append(email)
            body_budget += cost

        if current:
            chunks.append(current)
        return chunks

    async def _classify_batch_chunk(
        self,
        user_id: str,
        chunk: List[Email],
    ) -> Dict[int, Dict[str, Any]]:
        """Classify a chunk in one request, returning ``{index: result}``.

        Returns an empty mapping when the request fails so the caller can fall
        back to per-email classification.
        """
        if len(chunk) == 1:
            try:
                return {0: await self._classify_single_result(user_id, chunk[0])}
            except Exception as e:
                logger.error(f"Single classification failed for {chunk[0].id}: {e}")
                return {}

        prompt = self._build_batch_classification_prompt(chunk)
        try:
            response_text = await self.ai_service.complete_text(
                messages=[{"role": "user", "content": prompt}],
                model=CLASSIFICATION_MODEL,
                max_tokens=max(CLASSIFICATION_MAX_TOKENS, 256 * len(chunk)),
                temperature=0.3,
            )
        except Exception as e:
            logger.warning(
                "Batch classification request failed for %d emails: %s",
                len(chunk),
                e,
            )
            return {}

        return self._parse_batch_classification_response(response_text, len(chunk))

    async def classify_batch(self, session: AsyncSession, user_id: str, emails: List[Email]) -> List[EmailClassification]:
        """Classify multiple emails using batched LLM requests.

        Each batch is a single stateless completion call. Any email whose result
        is missing or malformed is retried individually before falling back to a
        safe default, so one bad entry never affects the others.
        """
        results: List[EmailClassification] = []

        for chunk in self._batch_chunks(emails):
            chunk_results = await self._classify_batch_chunk(user_id, chunk)
            for index, email in enumerate(chunk):
                result = chunk_results.get(index)
                if result is None:
                    classification = await self.classify_email(session, user_id, email)
                else:
                    classification = self._build_classification_record(
                        user_id, email, result
                    )
                results.append(classification)

        return results

    def _build_draft_prompt(self, email: Email, classification: EmailClassification) -> str:
        """Build prompt for generating a reply draft."""
        sender = email.sender or "Unknown"
        subject = email.subject or "(No subject)"
        body = self._sanitize_email_content(email.body or email.snippet or "")
        
        if len(body) > MAX_BODY_LENGTH:
            body = body[:MAX_BODY_LENGTH] + "... [truncated]"
        
        category = classification.category
        summary = classification.summary or ""
        
        prompt = f"""Generate a professional email reply draft for this email.

Original email:
- From: {sender}
- Subject: {subject}
- Body: {body}

Classification: {category}
Summary: {summary}
Suggested action: {classification.suggested_action or 'reply'}

Requirements:
- Professional, concise tone
- Address key points from the original email
- If action items were identified, acknowledge them
- Keep response concise (2-4 paragraphs max)
- Do not include placeholders like [Your Name] - use natural sign-off

Return ONLY the email body (no subject line, no headers, no markdown)."""
        
        return prompt[:MAX_PROMPT_LENGTH]

    async def generate_draft(self, session: AsyncSession, user_id: str, email: Email, classification: EmailClassification) -> str:
        """Generate a reply draft for an email."""
        try:
            prompt = self._build_draft_prompt(email, classification)
            
            from app.schemas.ai import AIChatRequest
            request = AIChatRequest(
                message=prompt,
                model="openai/gpt-oss-120b",
                include_memory=False,
            )
            
            response = await self.ai_service.chat(
                session=session,
                user_id=user_id,
                request=request,
            )
            
            # Clean up the draft
            draft = response.reply.strip()
            
            # Remove any markdown formatting if present
            draft = re.sub(r'^```\w*\n', '', draft)
            draft = re.sub(r'\n```$', '', draft)
            draft = draft.strip()
            
            logger.info(f"Generated draft for email {email.id} (length: {len(draft)})")
            return draft
            
        except Exception as e:
            logger.error(f"Draft generation failed for email {email.id}: {e}")
            # Return a basic template
            return f"Thank you for your email. I'll review this and get back to you soon.\n\nBest regards"

    async def analyze_user_emails(
        self,
        session: AsyncSession,
        user_id: str,
        max_emails: int = 20,
    ) -> Dict[str, Any]:
        """Analyze recent emails for a user and store classifications."""
        from app.models.email import Email
        
        # Get recent emails that haven't been classified yet
        stmt = select(Email).where(
            Email.user_id == user_id,
            Email.id.notin_(select(EmailClassification.email_id).where(EmailClassification.user_id == user_id))
        ).order_by(Email.received_at.desc()).limit(max_emails)
        
        result = await session.execute(stmt)
        emails = list(result.scalars().all())
        
        if not emails:
            return {"processed": 0, "message": "No new emails to classify"}
        
        # Classify emails
        classifications = await self.classify_batch(session, user_id, emails)
        
        # Store classifications
        session.add_all(classifications)
        await session.commit()
        
        # Count by category
        counts = {}
        for c in classifications:
            counts[c.category] = counts.get(c.category, 0) + 1
        
        return {
            "processed": len(classifications),
            "by_category": counts,
            "reply_required": sum(1 for c in classifications if c.reply_required),
        }


# Module-level singleton
gmail_intelligence = GmailIntelligenceService()