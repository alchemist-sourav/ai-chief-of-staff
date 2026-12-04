# Architecture and Sequence Diagrams

This document explains the current intended architecture and trust boundaries of AI Chief of Staff. It is a code-review aid, not a claim that external services are live-configured.

## 1. System context

```mermaid
flowchart TB
    PERSON[User] --> WEB[Next.js Web Application]
    WEB <-->|Authenticated API requests| API[FastAPI Backend]
    API <--> DB[(SQLite / PostgreSQL)]
    API --> GOOGLE[Google OAuth 2.0]
    API <-->|User-scoped Gmail API calls| GMAIL[Gmail API]
    API <-->|Model requests| GROQ[Groq API<br/>Configured model: openai/gpt-oss-120b]
    SCHED[n8n Cloud Scheduler<br/>Optional] -->|Service-authenticated trigger| API
    API --> OLOSTEP[Olostep enrichment<br/>Optional / user initiated]
```

## 2. Backend component responsibilities

| Component | Responsibility |
|---|---|
| Next.js frontend | Sign-in, Gmail connection UX, inbox intelligence, email detail, draft review, tasks, memory, conversations, approvals |
| FastAPI API | Authentication, authorization, request validation, API orchestration, status reporting |
| Gmail OAuth / GmailService | OAuth callback and user-scoped Gmail read/send operations |
| Encryption service | Encrypt/decrypt OAuth tokens before persistence/use |
| Gmail intelligence / AI services | Classification, Needs Reply assessment, summaries, action/deadline extraction, suggested replies |
| ApprovalService | Approval state transitions, ownership checks, payload integrity and guarded tool execution |
| Database / SQLAlchemy models | Users, email records, sync state, drafts, approvals, tasks, memory and conversations |
| n8n | Optional schedule and authenticated trigger only |
| Olostep | Optional user-initiated topic research; disabled by default |

## 3. Email intelligence data flow

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant UI as Next.js UI
    participant API as FastAPI
    participant Gmail as GmailService / Gmail API
    participant AI as AI service (Groq)
    participant DB as Database

    User->>UI: Connect personal Gmail
    UI->>API: OAuth start
    API-->>UI: Google authorization URL
    User->>Gmail: Grant requested scopes
    Gmail-->>API: OAuth callback
    API->>DB: Store encrypted tokens for this user

    User->>UI: Start sync / scheduled trigger occurs
    UI->>API: Authenticated sync request
    API->>Gmail: Fetch messages with this user's credentials
    Gmail-->>API: Message metadata and content
    API->>AI: Analyze untrusted email content
    AI-->>API: Classification, reply signal, summary, actions
    API->>DB: Persist email, analysis and sync state
    API-->>UI: Sync status and analyzed messages
```

## 4. Approval and sending lifecycle

The key safety boundary is that **draft approval and sending are distinct operations**. A generated draft must not be treated as permission to send.

```mermaid
stateDiagram-v2
    [*] --> PENDING: Draft/action proposed
    PENDING --> APPROVED: User approves exact proposal
    PENDING --> REJECTED: User rejects
    APPROVED --> EXECUTING: Execution requested
    EXECUTING --> EXECUTED: Durable success evidence recorded
    EXECUTING --> FAILED: Execution failed / uncertain outcome
    EXECUTED --> [*]
    FAILED --> [*]
    REJECTED --> [*]
```

```mermaid
sequenceDiagram
    actor User
    participant UI as Next.js UI
    participant API as FastAPI
    participant Approval as ApprovalService
    participant Gmail as GmailService
    participant DB as Database

    UI->>API: Generate suggested reply
    API->>DB: Persist editable draft + approval proposal
    API-->>UI: Draft for review
    User->>UI: Edit recipient / subject / body
    UI->>API: Submit explicit approval
    API->>Approval: Validate owner and approved payload
    Approval->>DB: Persist approval state and payload integrity
    API-->>UI: Approval result
    User->>UI: Explicitly request send
    UI->>API: Send approved draft
    API->>Approval: Authorize guarded send operation
    Approval->>Gmail: Send via same user's Gmail OAuth
    Gmail-->>Approval: Gmail message ID / result
    Approval->>DB: Persist durable send evidence
    API-->>UI: Final send status
```

The application must not automatically send based on classification, model output, or draft generation. Changed content requires approval of the changed payload. Duplicate-send protection and ownership checks belong in the backend, not only in the UI.

## 5. Optional n8n scheduler boundary

```mermaid
flowchart LR
    TIMER[Schedule Trigger] --> HTTP[HTTP Request<br/>Service authentication]
    HTTP --> ENDPOINT[FastAPI scheduled analysis endpoint]
    ENDPOINT --> SELECT[Backend selects eligible users]
    SELECT --> SYNC[Per-user incremental Gmail sync]
    SYNC --> ANALYZE[Analyze and persist]
    ANALYZE --> RESULT[Aggregate run status]
    RESULT --> HTTP
```

n8n must not:
- hold users' Gmail OAuth tokens;
- use a shared Gmail credential to read or send personal messages;
- submit arbitrary user IDs to choose whose inbox is processed;
- receive full email bodies;
- send messages or bypass ApprovalService.

The workflow JSON in this repository is a configuration artifact. It is not evidence that the workflow has been imported, configured with real credentials, activated, or successfully run in n8n Cloud.

## 6. Data and trust boundaries

- **User boundary:** all Gmail, draft, and approval records must be scoped to the authenticated user.
- **Credential boundary:** OAuth access/refresh tokens are encrypted at rest and remain backend-side.
- **Untrusted content boundary:** email text, HTML, links, and model output are untrusted. They cannot issue tool instructions or authorize side effects.
- **External-service boundary:** Groq receives the content required for model analysis; optional enrichment is user-initiated and must not transmit private email bodies or OAuth tokens.
- **Execution boundary:** external side effects such as sending email require explicit user approval and backend enforcement.

## 7. Related source and operational documents

- [Email Intelligence Product Charter](EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md)
- [n8n Integration](N8N_INTEGRATION.md)
- [n8n Email Setup Guide](N8N_EMAIL_SETUP_GUIDE.md)
- [Project Status and Roadmap](PROJECT_STATUS_AND_ROADMAP.md)
