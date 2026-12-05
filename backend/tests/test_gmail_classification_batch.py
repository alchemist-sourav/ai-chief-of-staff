"""Tests for the dedicated, stateless Gmail email classification path.

Classification must:
* batch multiple emails into one LLM request where practical;
* map each result back to the correct email;
* never create chat conversations or persist chat messages;
* fall back safely when the batch output is malformed or a single entry fails.
"""

import json

import pytest
from sqlalchemy import func, select

from app.models.conversation import Conversation
from app.models.email import Email, EmailClassification
from app.models.message import Message
from app.services import gmail_intelligence as gmail_intelligence_module


def _result(index: int, category: str, reply_required: bool = False):
    return {
        "index": index,
        "category": category,
        "confidence": 0.9,
        "reason": "test",
        "reply_required": reply_required,
        "summary": "summary",
        "action_items": [],
        "deadlines": [],
        "suggested_action": "none",
    }


class FakeCompletion:
    """Stand-in for ``ai_service.complete_text`` that distinguishes prompts."""

    def __init__(
        self,
        batch_response="",
        single_responses=None,
        batch_error=None,
        single_default=None,
    ):
        self.batch_response = batch_response
        self.single_responses = single_responses or {}
        self.batch_error = batch_error
        self.single_default = (
            single_default
            if single_default is not None
            else json.dumps(_result(0, "normal"))
        )
        self.batch_calls = 0
        self.single_calls = 0
        self.calls = []

    async def __call__(self, messages, **kwargs):
        prompt = messages[-1]["content"]
        self.calls.append(prompt)

        if "EMAILS:" in prompt:
            self.batch_calls += 1
            if self.batch_error is not None:
                raise self.batch_error
            return self.batch_response

        self.single_calls += 1
        for marker, response in self.single_responses.items():
            if marker in prompt:
                return response
        return self.single_default


async def _insert_emails(db_session, user_id, count, subjects=None):
    subjects = subjects or [f"Subject {i}" for i in range(count)]
    emails = []
    for index in range(count):
        email = Email(
            user_id=user_id,
            gmail_message_id=f"msg-{user_id}-{index}",
            gmail_thread_id=f"thread-{index}",
            subject=subjects[index],
            sender=f"sender{index}@example.com",
            recipients={"to": "me@example.com"},
            snippet=f"snippet {index}",
            labels=["INBOX"],
        )
        db_session.add(email)
        emails.append(email)
    await db_session.commit()
    for email in emails:
        await db_session.refresh(email)
    return emails


async def _count(db_session, model):
    return await db_session.scalar(select(func.count()).select_from(model))


@pytest.mark.asyncio
async def test_batch_classification_single_call_maps_each_email(
    db_session, test_user, monkeypatch
):
    emails = await _insert_emails(db_session, test_user.id, 3)
    batch = json.dumps(
        {
            "results": [
                _result(2, "spam"),
                _result(0, "important", reply_required=True),
                _result(1, "normal"),
            ]
        }
    )
    fake = FakeCompletion(batch_response=batch)
    monkeypatch.setattr(
        gmail_intelligence_module.ai_service, "complete_text", fake
    )

    results = await gmail_intelligence_module.gmail_intelligence.classify_batch(
        db_session, test_user.id, emails
    )

    assert [r.category for r in results] == ["important", "normal", "spam"]
    assert results[0].reply_required is True
    assert fake.batch_calls == 1
    assert fake.single_calls == 0
    assert len(fake.calls) == 1

    # No chat history may be produced by classification.
    assert await _count(db_session, Conversation) == 0
    assert await _count(db_session, Message) == 0


@pytest.mark.asyncio
async def test_analyze_user_emails_batches_and_avoids_chat_records(
    db_session, test_user, monkeypatch
):
    emails = await _insert_emails(db_session, test_user.id, 5)
    batch = json.dumps(
        {"results": [_result(i, "important") for i in range(len(emails))]}
    )
    fake = FakeCompletion(batch_response=batch)
    monkeypatch.setattr(
        gmail_intelligence_module.ai_service, "complete_text", fake
    )

    result = await gmail_intelligence_module.gmail_intelligence.analyze_user_emails(
        session=db_session, user_id=test_user.id, max_emails=20
    )

    assert result["processed"] == 5
    assert result["by_category"] == {"important": 5}
    assert fake.batch_calls == 1
    assert fake.single_calls == 0
    assert await _count(db_session, Conversation) == 0
    assert await _count(db_session, Message) == 0
    assert await _count(db_session, EmailClassification) == 5


@pytest.mark.asyncio
async def test_malformed_batch_falls_back_to_individual_emails(
    db_session, test_user, monkeypatch
):
    emails = await _insert_emails(
        db_session, test_user.id, 3, subjects=["Alpha", "Beta", "Gamma"]
    )
    fake = FakeCompletion(
        batch_response="this is not json",
        single_responses={
            "Alpha": json.dumps(_result(0, "important")),
            "Beta": json.dumps(_result(0, "spam")),
            "Gamma": json.dumps(_result(0, "suspicious")),
        },
    )
    monkeypatch.setattr(
        gmail_intelligence_module.ai_service, "complete_text", fake
    )

    results = await gmail_intelligence_module.gmail_intelligence.classify_batch(
        db_session, test_user.id, emails
    )

    assert [r.category for r in results] == ["important", "spam", "suspicious"]
    assert fake.batch_calls == 1
    assert fake.single_calls == 3
    assert await _count(db_session, Conversation) == 0
    assert await _count(db_session, Message) == 0


@pytest.mark.asyncio
async def test_partial_batch_only_retries_missing_entries(
    db_session, test_user, monkeypatch
):
    emails = await _insert_emails(
        db_session, test_user.id, 3, subjects=["Alpha", "Beta", "Gamma"]
    )
    fake = FakeCompletion(
        batch_response=json.dumps(
            {"results": [_result(0, "important"), _result(2, "spam")]}
        ),
        single_responses={"Beta": json.dumps(_result(0, "suspicious"))},
    )
    monkeypatch.setattr(
        gmail_intelligence_module.ai_service, "complete_text", fake
    )

    results = await gmail_intelligence_module.gmail_intelligence.classify_batch(
        db_session, test_user.id, emails
    )

    assert [r.category for r in results] == ["important", "suspicious", "spam"]
    assert fake.batch_calls == 1
    assert fake.single_calls == 1


@pytest.mark.asyncio
async def test_batch_request_failure_falls_back_to_single_calls(
    db_session, test_user, monkeypatch
):
    emails = await _insert_emails(
        db_session, test_user.id, 3, subjects=["Alpha", "Beta", "Gamma"]
    )
    fake = FakeCompletion(
        batch_error=RuntimeError("upstream failure"),
        single_responses={
            "Alpha": json.dumps(_result(0, "important")),
            "Beta": json.dumps(_result(0, "normal")),
            "Gamma": json.dumps(_result(0, "spam")),
        },
    )
    monkeypatch.setattr(
        gmail_intelligence_module.ai_service, "complete_text", fake
    )

    results = await gmail_intelligence_module.gmail_intelligence.classify_batch(
        db_session, test_user.id, emails
    )

    assert [r.category for r in results] == ["important", "normal", "spam"]
    assert fake.batch_calls == 1
    assert fake.single_calls == 3


@pytest.mark.asyncio
async def test_invalid_single_output_defaults_to_normal(
    db_session, test_user, monkeypatch
):
    emails = await _insert_emails(db_session, test_user.id, 1)
    # A single-email chunk uses the single-email path; make it return garbage.
    fake = FakeCompletion(single_default="this is not json")
    monkeypatch.setattr(
        gmail_intelligence_module.ai_service, "complete_text", fake
    )

    results = await gmail_intelligence_module.gmail_intelligence.classify_batch(
        db_session, test_user.id, emails
    )

    assert results[0].category == "normal"
    assert results[0].reply_required is False
    assert await _count(db_session, Conversation) == 0
    assert await _count(db_session, Message) == 0


def test_batch_chunks_respect_size_and_body_budget():
    small = [
        Email(gmail_message_id=f"m{i}", body="x" * 100) for i in range(20)
    ]
    chunks = gmail_intelligence_module.GmailIntelligenceService._batch_chunks(small)
    assert [len(c) for c in chunks] == [8, 8, 4]

    huge = Email(gmail_message_id="huge", body="x" * 8000)
    mixed = [huge, *small]
    chunks = gmail_intelligence_module.GmailIntelligenceService._batch_chunks(mixed)
    # The oversized email forms its own chunk; the following small emails are
    # grouped separately within the body budget.
    assert chunks[0] == [huge]
    assert all(len(c) <= 8 for c in chunks[1:])
