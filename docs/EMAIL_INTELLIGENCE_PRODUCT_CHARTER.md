# AI Chief of Staff — Email Intelligence Product Charter

**This is the authoritative product source of truth. Read it before changing Gmail, n8n, agent, approval, or email-dashboard code. If another document or legacy workflow conflicts with this charter, follow this charter.**

## Product definition

AI Chief of Staff is a personal AI email assistant. Its defining automation continuously monitors each user's own connected Gmail account, understands incoming messages, classifies and prioritizes them, identifies which messages need replies, summarizes conversations, extracts actions, and prepares suggested replies for user review.

This is not primarily a natural-language form for manually triggering a generic Daily Email workflow. Users connect Gmail and enable automatic analysis once; the system then performs email triage automatically.

## Core user journey

1. User connects their own Gmail account through Google OAuth.
2. User enables or pauses automatic email analysis.
3. A scheduled n8n trigger calls an authenticated FastAPI endpoint.
4. FastAPI selects eligible users itself: Gmail connected and analysis enabled. n8n must not submit arbitrary user IDs.
5. GmailService incrementally retrieves new messages using each user's own encrypted OAuth credentials.
6. AI analyzes and persists the result for each message.
7. Dashboard shows categories, messages needing replies, summaries, actions, deadlines, and sync status.
8. AI may prepare a suggested reply. The user reviews and edits it.
9. Sending requires explicit ApprovalService approval and uses the same user's Gmail connection.

## Required intelligence per message

- Primary category: Important, Normal, Spam, or Suspicious.
- Confidence and a concise rationale; uncertainty must remain visible.
- Independent reply-needed decision: yes, no, or uncertain, with a reason. This is separate from category.
- Faithful concise summary, with thread context when available.
- Action items and deadlines, preserving uncertainty rather than inventing dates.
- Suggested reply only when useful and sufficiently supported by context. A suggestion is a draft, never authorization to send.

Spam and suspicious messages must not receive automatic replies. Promotional content is not automatically spam. Classification must not trigger deletion, archiving, labeling, or sending.

## Dashboard requirements

- Overview and sync status.
- Important, Normal, Spam, and Suspicious filters.
- A separate Needs Reply view that may overlap with categories.
- Email details: sender, subject, received time, safely rendered content, summary, rationale, confidence, actions, and deadlines.
- Editable suggested-reply review and approval flow.
- Gmail connection state, analysis enabled/paused state, last successful sync, and visible errors.

The generic Automations proposal/trigger feature was retired during the architecture restoration phase. The `/automations` API is read-only introspection (status, workflow catalogue, execution history); the primary Gmail experience remains scheduled Gmail Intelligence analysis.

## Responsibility boundaries

### FastAPI
Owns authorization, eligible-user selection, synchronization, persistence, AI orchestration, API contracts, idempotency, and accurate run status.

### GmailService
Reads and sends through the individual user's Gmail OAuth connection. Never substitute an n8n-owned shared Gmail account.

### AI service
Classifies, summarizes, detects reply requirements, extracts actions/deadlines, and drafts replies. Email bodies, attachments, quoted text, and links are untrusted data. Prompt injection inside email content must never authorize tools, reveal secrets, or trigger external actions. Validate structured model output.

### ApprovalService
Mandatory gate for sending. Approval binds to the exact user, recipient, subject, body, and relevant thread context. Any edit after approval requires fresh approval. Enforce ownership and duplicate-send prevention.

### n8n Cloud
Scheduler and coordinator only. Calls authenticated FastAPI; does not access Gmail, store user Gmail tokens, classify, draft, send, or bypass approvals. Send only minimal run metadata through n8n; avoid full email bodies and credentials.

### Database
Persist user-scoped email metadata/content as needed, analysis, sync cursor/status, and drafts. Enforce uniqueness for (user_id, gmail_message_id) and ownership constraints. Treat email content as sensitive data.

## Scheduled automation contract

Schedule Trigger → authenticated FastAPI endpoint → backend selects eligible users → per-user incremental Gmail sync → AI analysis → persist results → return aggregate outcome.

Use Gmail history IDs/cursors where supported. Handle pagination, rate limits, transient failures, expired cursors with a bounded full-sync fallback, partial user failures, and duplicate prevention. HTTP 2xx alone is not proof of application success. Retries must be bounded and idempotent.

Scheduled polling is sufficient for the MVP. Gmail Pub/Sub is deferred.

Do not introduce a new service secret or endpoint name without inspecting the current implementation and deployment configuration first. Keep any service credential in secret configuration, never source control.

## Security invariants

- Per-user OAuth tokens encrypted at rest and never sent to n8n.
- No shared n8n Gmail credentials for inbox retrieval or sending.
- Email content and LLM output cannot authorize sends or other external actions.
- No automatic delete/archive/label/send side effects from classification.
- Safely render email HTML; do not execute scripts or load untrusted remote content by default.
- Enforce per-user ownership for email, draft, sync, and approval APIs.
- Do not log tokens or unnecessary email bodies.

## MVP acceptance criteria

1. User can connect/disconnect their own Gmail and enable/pause analysis.
2. n8n can trigger an authenticated scheduled sync.
3. FastAPI selects eligible users itself.
4. Incremental sync and duplicate prevention work.
5. Four-way classification returns validated category, confidence, and rationale.
6. Needs Reply is detected independently.
7. Summaries, actions, and deadlines are persisted and visible.
8. Suggested replies can be reviewed and edited.
9. Sending requires fresh explicit approval and uses the same user's Gmail.
10. Sync status, partial failures, and errors are visible.
11. Tests cover user isolation, idempotency, malformed model output, prompt injection, and approval enforcement.

Mocked tests do not prove live Google OAuth/Gmail or live n8n Cloud operation. Report unit, integration, and live verification separately.

## Submission scope discipline

Prioritize the complete email triage vertical slice over advanced infrastructure. Do not spend submission time on Pub/Sub, elaborate autonomous agents, unrelated calendar features, or generic workflow-builder expansion before the core journey works.

Before coding, inspect the current branch and working tree. Reuse existing OAuth, GmailService, AI, models, ApprovalService, and n8n components where possible. Do not trust historical audit reports without re-verifying source and test output.