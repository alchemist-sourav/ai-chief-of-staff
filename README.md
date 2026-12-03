# AI Chief of Staff

**A Personal Staff for Everyone**

AI Chief of Staff is an AI-powered personal assistant designed to help people organize their work, manage everyday tasks, retain useful context, and perform routine actions with human approval.

The project combines conversational AI, an autonomous agent with a modular tool registry, personal memory, task management, human-in-the-loop approvals, and Gmail integration in one application.

**Status:** MVP released. Backend API and frontend are implemented and tested. Gmail OAuth, encrypted token storage, email retrieval, and approval-controlled email sending are implemented on the backend; live Gmail delivery was **not** verified during this review (it remains a planned manual verification). Automated tests mock the Google API and do not by themselves prove live delivery.

---

## Features

### Implemented

**AI Assistant**
- Conversational AI powered by the Groq API.
- Multi-turn conversations with persistent history.
- Autonomous agent that selects and executes registered tools, with memory injection and a step cap.
- Context-aware responses using stored user memories.

**Task Management**
- Create, view, update, and delete tasks.
- Organize tasks using status (`TODO`/`IN_PROGRESS`/`DONE`/`ARCHIVED`) and priority (`LOW`/`MEDIUM`/`HIGH`/`URGENT`).
- Track due dates and task details.

**Personal Memory**
- Store user preferences and personal facts (category / key / value).
- Retrieve relevant memories during agent interactions.
- Manage stored memory entries.

**Human-in-the-Loop Approvals**
- Review actions before execution.
- Approve or reject pending requests.
- Track approval and execution status (`PENDING` → `APPROVED`/`REJECTED` → `EXECUTING` → `EXECUTED`/`FAILED`).
- Canonical payload-hash tamper detection and duplicate-execution prevention.
- Approval-controlled email sending and guarded task deletion.

**Gmail Integration**
- Gmail OAuth 2.0 connection flow (PKCE, `access_type=offline`, `prompt=consent`, scopes `gmail.readonly` + `gmail.send`).
- Fernet-encrypted storage of OAuth access/refresh tokens in the database.
- Gmail service integration for email operations.
- Retrieve recent emails and read a full message by ID.
- Approval-controlled email sending: create a send request, then explicitly approve before the email is sent.

Gmail functionality requires valid Google OAuth configuration. Live account authorization and email delivery should be tested in the target environment before relying on them.

## n8n Workflow Automation Integration

AI Chief of Staff can trigger n8n workflows through a human-in-the-loop approval system. When a workflow is triggered, an approval request is created; a human must approve it before the webhook is sent to the n8n instance. This ensures no autonomous external actions occur without explicit consent.

### Natural Language Workflow Interaction

Users can now trigger workflows using natural language instead of raw JSON. The system:

1. **Natural language input** — Users describe what they want in plain English (e.g., "Prepare my daily productivity summary with completed tasks and upcoming deadlines, send it to my connected Gmail").
2. **AI-powered payload generation** — The backend interprets the instruction and generates a structured payload matching the workflow's schema.
3. **Human-readable proposal** — The approval page shows a human-readable summary of what the workflow will do, with an expandable "Show technical details" section for the raw JSON payload.
4. **Approval & execution** — After user approval, the workflow executes via n8n webhook.

This feature makes workflow automation accessible to non-technical users while preserving the structured, auditable approval system.

### Installation

1. Install n8n (official [n8n.io](https://n8n.io)):
   ```bash
   npm install -g n8n
   # or using Docker:
   docker run -p 5678:5678 -e N8N_BASIC_AUTH_ACTIVE=true \
     -e N8N_BASIC_AUTH_USER=admin -e N8N_BASIC_AUTH_PASSWORD=secret \
     n8n/n8n
   ```
2. Ensure n8n is running and accessible at `https://n8n.yourdomain.com` or `http://localhost:5678`.
3. Create at least one workflow with a **Webhook** trigger node. Note the webhook path and keep the workflow **enabled**.

### Configuration

Set the following environment variables in `backend/.env` (`backend/.env.example`):

| Variable | Required? | Description |
|---|---|---|
| `N8N_ENABLED` | Yes | Set to `true` to enable n8n workflow triggering. |
| `N8N_BASE_URL` | Yes | Base URL of your n8n instance, **must use `https://`** in production (localhost `http://` is exempt). |
| `N8N_WEBHOOK_AUTH_HEADER` | No | Header name for webhook auth (default: `Authorization`). |
| `N8N_WEBHOOK_AUTH_VALUE` | Yes (if auth enabled) | Header value, e.g. `Bearer <token>` or `X-n8n-Api-Key <key>`. |
| `N8N_REQUEST_TIMEOUT_SECONDS` | No | Timeout for webhook requests (default: `30`). |
| `N8N_MAX_RESPONSE_BYTES` | No | Max response body size in bytes (default: `1048576` = 1 MiB). |
| `N8N_WORKFLOWS_JSON` | Yes (if enabled) | JSON map of allowed workflows (see below). |

### Workflow allowlist (`N8N_WORKFLOWS_JSON`)

A JSON object mapping workflow identifiers to configuration. Only workflows listed here can be triggered. Example:

```json
{
  "daily_task_summary": {
    "name": "Daily Task Summary",
    "description": "Generates a summary of outstanding tasks",
    "webhook_path": "daily-task-summary",
    "enabled": true
  }
}
```

- Keys are the **workflow IDs** used by the agent.
- `webhook_path` must be alphanumeric with underscores/hyphens only — **no scheme or host**.
- `enabled: false` excludes the workflow from the allowlist.
- The webhook URL is: `BASE_URL/webhook_path?workflow_id=ID&request_id=ID&user_id=USER&reason=REASON`.

### Production HTTPS requirement

In `ENVIRONMENT=production`, `N8N_BASE_URL` must use `https://`. Localhost with `http://` is exempt.

### Approval Lifecycle

1. **Proposal creation** — A `PENDING` approval request is created with a canonical payload hash.
2. **User review** — The user sees the pending approval on the `/approvals` page or via API.
3. **Approval** — User approves (`POST /api/v1/approvals/{id}/approve`) or rejects (`/reject`).
4. **Execution** — Backend transitions `PENDING → APPROVED → EXECUTING → EXECUTED` / `FAILED`. The `N8NService.trigger_workflow` method sends the webhook to n8n. Result status mapping follows the same rules as the Gmail approval flow (HTTP 2xx → `COMPLETED`/`ACCEPTED`, 4xx → `FAILED`, 5xx → `FAILED`, timeout → `UNKNOWN`, connection error → `FAILED`, hash mismatch → `PayloadTamperedError` → `FAILED`).

### API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET /api/v1/automations/status` | Returns n8n status: enabled, workflow list, configured flags. |
| `GET /api/v1/automations/workflows` | Lists enabled workflows from the allowlist. |
| `POST /api/v1/automations/workflows/{workflow_id}/request` | Creates a PENDING approval request to trigger a workflow. |
| `GET /api/v1/automations/history` | Pagininated history of approval executions, user-isolated. |

### Example flow

```powershell
# 1. Create approval request
POST /api/v1/automations/workflows/daily_task_summary/request
{
  "input": { "task_id": "task-123" },
  "reason": "Summarize today's tasks"
}
# Response: { workflow_id, workflow_name, status: "PENDING", approval_id }

# 2. User approves (via UI or API)
POST /api/v1/approvals/{approval_id}/approve

# 3. Backend executes the webhook; status transitions to EXECUTED/FAILED/UNKNOWN
```

### Frontend

The frontend provides a status card, workflow catalogue, **natural language trigger dialog**, and execution history table (see `frontend/src/app/(dashboard)/automations/`). The trigger dialog accepts natural language instructions and displays AI-generated proposals with human-readable summaries and optional structured JSON view. The approvals page includes a "Show technical details" toggle to view the original JSON payload. All API calls go through `frontend/src/lib/api.ts`.

### Development testing

```bash
cd backend
python -m pytest tests/test_n8n_service.py -v  # 47 tests, all pass
```

```bash
cd frontend
npm run typecheck  # TypeScript validation passes
npm run lint       # ESLint passes
npm run build      # Production build succeeds
```

**Security**
- JWT-based authentication (HS256 via PyJWT, Bearer token).
- Password hashing via bcrypt (passlib), with transparent legacy-hash upgrade on login.
- User-level resource ownership checks (IDOR prevention).
- Configurable per-endpoint API rate limiting (SlowAPI) with `429` + `Retry-After`.
- Encrypted Gmail credential storage (cryptography Fernet).
- Human approval required for sensitive external actions (task deletion, email sending).
- Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, HSTS in production).
- Strict production validation of `SECRET_KEY` and CORS origins.

### Partially implemented

| Area | State | Gap |
|---|---|---|
| Playwright E2E tests | 7 spec files under `frontend/tests/e2e/` | Require both dev servers running simultaneously; no CI wiring |
| Frontend settings page | Profile / Notifications / Change Password tabs are UI stubs | Backend endpoints not yet implemented |
| Memory "delete" | Frontend deactivates by re-creating with `is_active=false` | No dedicated backend delete endpoint |

### Implemented (this release)

- **Natural language workflow interaction** — Users describe workflows in plain English; AI generates structured payloads; human-readable approval summaries with optional JSON view
- **n8n workflow automation integration** — Full backend API, frontend UI, approval lifecycle, security measures (allowlist, payload-hash, user isolation)
- **Approval page enhancements** — "Show technical details" toggle for raw JSON payload

### Planned (not implemented)

---

## Architecture

```mermaid
flowchart TD
    subgraph Frontend [Frontend — Next.js 14 App Router]
        UI[React UI: chat, tasks, memory, approvals, settings]
        APIC[Axios client + JWT interceptor<br/>localStorage access_token]
    end

    subgraph Backend [Backend — FastAPI]
        ROUTER[API Router /api/v1]
        AUTH[Auth: register/login/me,<br/>JWT issue & validation]
        AI[AI chat — Groq API]
        AGENT[Agent orchestrator +<br/>Tool Registry]
        APPROVAL[Approval service — state machine,<br/>payload-hash tamper detection]
        GMAIL[Gmail service — OAuth,<br/>send/retrieve emails]
    end

    subgraph Data [Data]
        DB[(SQLite / PostgreSQL<br/>SQLAlchemy async + Alembic)]
    end

    subgraph External [External services]
        GROQ[(Groq LLM API)]
        GOOGLE[Google OAuth 2.0 + Gmail API]
    end

    UI --> APIC
    APIC --> ROUTER
    ROUTER --> AUTH
    ROUTER --> AI
    ROUTER --> AGENT
    ROUTER --> APPROVAL
    ROUTER --> GMAIL
    AGENT --> APPROVAL
    AGENT --> DB
    GMAIL --> GOOGLE
    DB <--> Backend
    AI --> GROQ
```

### Data flow — sending an email (approval-controlled)

1. User (or agent) requests an email send → `POST /api/v1/auth/gmail/send-request` creates a `PENDING` approval with a canonical payload hash.
2. User reviews the approval on the frontend `/approvals` page and chooses **Approve** → `POST /api/v1/approvals/{id}/approve`.
3. Backend transitions `PENDING` → `EXECUTING`, verifies the payload hash, then `GmailService.send_email()` builds the MIME message and calls `users().messages().send(body={"raw": <single base64url-encoded MIME>})`.
4. On success, status transitions `EXECUTING` → `EXECUTED`; on failure, `EXECUTING` → `FAILED`.

---

## Technology Stack

| Layer | Technologies |
|---|---|
| Frontend | Next.js 14.2.15 (App Router), React 18.3.1, TypeScript 5.6.3 (strict) |
| Styling | Tailwind CSS 3.4.14, shadcn/ui (Radix UI primitives) |
| Backend | Python 3.13, FastAPI, Uvicorn |
| Database | SQLAlchemy 2.0 (async), Alembic migrations, SQLite (aiosqlite); PostgreSQL via asyncpg optional |
| AI | Groq API |
| Authentication | JWT (PyJWT), bcrypt (passlib) |
| Gmail | Google OAuth 2.0 (google-auth), google-api-python-client, Gmail API |
| Encryption | cryptography (Fernet) |
| Rate limiting | SlowAPI |
| Backend testing | pytest, pytest-asyncio |
| E2E testing | Playwright |
| Development | Git, GitHub, Uvicorn, npm |

---

## Repository Structure

```
ai-chief-of-staff/
├── .gitignore
├── LICENSE
├── README.md
├── docs/
│   └── PROJECT_STATUS_AND_ROADMAP.md
├── backend/
│   ├── .env.example
│   ├── alembic.ini
│   ├── pytest.ini
│   ├── requirements.txt
│   ├── verify_endpoints.py
│   ├── start_server.bat / start_server.ps1
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/ (initial schema, gmail OAuth fields)
│   ├── app/
│   │   ├── main.py
│   │   ├── api/
│   │   │   ├── deps.py
│   │   │   └── v1/
│   │   │       ├── router.py
│   │   │       ├── health.py
│   │   │       ├── auth.py (auth + Gmail OAuth)
│   │   │       ├── ai.py
│   │   │       ├── conversations.py
│   │   │       ├── tasks.py
│   │   │       ├── memory.py
│   │   │       ├── agent.py
│   │   │       ├── approvals.py
│   │   │       └── gmail.py
│   │   ├── core/ (config.py, database.py, security.py, limiter.py)
│   │   ├── models/ (base, user, conversation, message, task, memory, approval)
│   │   ├── schemas/ (agent, ai, approval, auth, common, conversation, gmail, memory, task, user)
│   │   └── services/
│   │       ├── agent_service.py, ai_service.py, approval_service.py,
│   │       ├── auth_service.py, conversation_service.py, encryption_service.py,
│   │       ├── gmail_service.py, memory_service.py, task_service.py
│   │       └── tools/ (base.py, registry.py, task_tools.py, memory_tools.py, approval_tools.py)
│   └── tests/ (18 modules + conftest.py)
└── frontend/
    ├── .env.example
    ├── package.json / package-lock.json
    ├── next.config.js, tailwind.config.ts, tsconfig.json, postcss.config.js
    ├── eslint config
    ├── playwright.config.ts, global-setup.ts
    ├── src/
    │   ├── app/ (page, layout, (auth)/{login,register}, (dashboard)/{dashboard,chat,tasks,memory,approvals,settings})
    │   ├── components/ (layout/header, layout/sidebar, ui/*)
    │   ├── lib/ (api.ts, auth.tsx, utils.ts)
    │   └── types/ (api.ts)
    └── tests/e2e/ (7 spec files + helpers.ts)
```

> Note: `backend/scripts/reset_password.py`, `backend/chief_of_staff.db`, `node_modules/`, `.next/`, `.venv/`, `.pytest_cache/`, and `__pycache__/` are gitignored local artifacts and are not part of the repository tree.

---

## Prerequisites

Install the following:

- Python 3.13+ and pip
- Node.js 18+ and npm
- Git
- A Groq API key (for AI chat/agent features)
- Google Cloud project with OAuth 2.0 client credentials (for Gmail integration)
- A Fernet key for encrypting Gmail tokens (generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`)

---

## Installation and Setup

### 1. Clone the repository

```powershell
git clone https://github.com/alchemist-sourav/ai-chief-of-staff.git
cd ai-chief-of-staff
```

### 2. Configure the backend

```powershell
cd backend

python -m venv .venv
.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

Create your local environment file from the example:

```powershell
Copy-Item .env.example .env
```

Edit `backend/.env` and configure the required values. At minimum set `GROQ_API_KEY` (AI features), `SECRET_KEY` (JWT signing; must be ≥32 chars and not the dev default in production), and — for Gmail — `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_TOKEN_ENCRYPTION_KEY`. See the Environment Variables section and `backend/.env.example`.

> Keep API keys, OAuth secrets, encryption keys, and database credentials private. Never commit your `.env` file.

Apply database migrations (from the `backend` directory):

```powershell
alembic upgrade head
```

Start the backend:

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Backend API: `http://127.0.0.1:8000`
Interactive API documentation (Swagger UI): `http://127.0.0.1:8000/docs`

### 3. Configure the frontend

Open another terminal at the repository root:

```powershell
cd frontend
npm install
npm run dev
```

Open: `http://localhost:3000`

The frontend calls the backend at `http://localhost:8000/api/v1` by default (overridable via `NEXT_PUBLIC_API_URL` in `frontend/.env`).

---

## Environment Variables

Backend (`backend/.env`, example in `backend/.env.example`). Loaded by `app/core/config.py` (pydantic-settings); env files searched: repo-root `.env`, `backend/.venv/.env`, `./.env`.

| Variable | Default | Required | Notes |
|---|---|---|---|
| `PROJECT_NAME` | `"AI Chief of Staff"` | No | Display name |
| `VERSION` | `"0.2.0"` | No | App version |
| `ENVIRONMENT` | `"development"` | No | `production`/`prod` triggers strict validation |
| `HOST` | `"0.0.0.0"` | No | Bind host |
| `PORT` | `8000` | No | Bind port |
| `LOG_LEVEL` | `"info"` | No | Logging level |
| `GROQ_API_KEY` | `""` | Effectively yes for AI | Required for AI chat/agent; health reports `degraded` if unset |
| `GROQ_MODEL` | `"openai/gpt-oss-120b"` | No | Groq model name |
| `GROQ_TIMEOUT_SECONDS` | `30.0` | No | Groq request timeout |
| `DATABASE_URL` | absolute SQLite path under `backend/` | No | Override for PostgreSQL (`postgresql+asyncpg://...`) |
| `DB_ECHO` | `False` | No | SQL echo |
| `SECRET_KEY` | dev default | Production: yes | JWT signing; must be ≥32 chars and not a known weak value in production |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `1440` | No | JWT lifetime (1 day) |
| `GOOGLE_CLIENT_ID` | `""` | Gmail: yes | Google OAuth client ID |
| `GOOGLE_CLIENT_SECRET` | `""` | Gmail: yes | Google OAuth client secret |
| `GOOGLE_REDIRECT_URI` | `http://localhost:8000/api/v1/auth/gmail/callback` | No | Must match Google Console exactly |
| `GOOGLE_TOKEN_ENCRYPTION_KEY` | `""` | Gmail: yes | Fernet key to encrypt tokens at rest |
| `FRONTEND_URL` | `"http://localhost:3000"` | Production: yes | CORS origins; wildcard `*` forbidden with credentials |
| `RATELIMIT_ENABLED` | `True` | No | Master rate-limit toggle |
| `TRUST_PROXY_HEADERS` | `False` | No | Honor X-Forwarded-For only when true |
| `RATELIMIT_REGISTER` | `10/minute` | No | SlowAPI format |
| `RATELIMIT_LOGIN` | `20/minute` | No | SlowAPI format |
| `RATELIMIT_AI_CHAT` | `30/minute` | No | SlowAPI format |
| `RATELIMIT_AGENT_CHAT` | `15/minute` | No | SlowAPI format |
| `RATELIMIT_GMAIL` | `20/minute` | No | SlowAPI format |
| `TESTING` | unset | No | Read via `os.environ`; `1` forces permissive test rate limits |

Frontend (`frontend/.env`, example in `frontend/.env.example`):

| Variable | Default | Notes |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000/api/v1` | Backend base URL |

---

## Gmail OAuth Setup

### Backend configuration

1. In the [Google Cloud Console](https://console.cloud.google.com/), create or select a project.
2. **Enable the Gmail API** for the project (APIs & Services → Library → Gmail API).
3. Configure the **OAuth consent screen**:
   - Choose **External** publishing status and add your own email as a test user (unless the app is published/verified).
4. Create **OAuth 2.0 Client ID** credentials (application type: **Web application**).
   - Authorized redirect URI: `http://localhost:8000/api/v1/auth/gmail/callback`
   - Record the **Client ID** and **Client Secret**.
5. In `backend/.env`, set:
   - `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` from the credentials above
   - `GOOGLE_REDIRECT_URI=http://localhost:8000/api/v1/auth/gmail/callback`
   - `GOOGLE_TOKEN_ENCRYPTION_KEY` — generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`

### Connecting Gmail (backend API)

- `GET /api/v1/auth/gmail/connect` — initiates the PKCE OAuth flow (`access_type=offline`, `prompt=consent`, scopes `gmail.readonly` + `gmail.send`, `code_challenge_method=S256`). Redirects the user to Google's consent screen.
- Google redirects back to `/api/v1/auth/gmail/callback`, which exchanges the authorization code for tokens and stores them **Fernet-encrypted** in the `users` table.
- `GET /api/v1/auth/gmail/status` — reports whether the user's Gmail account is connected.
- `POST /api/v1/auth/gmail/disconnect` — clears stored Gmail credentials.

### Reading emails

- `GET /api/v1/gmail/emails?max_results=10&query=...` — lists recent inbox messages (requires a connected Gmail account).
- `GET /api/v1/gmail/emails/{email_id}` — reads a full message by ID.

### Sending an email (approval-controlled)

1. `POST /api/v1/auth/gmail/send-request` — creates a `PENDING` `SEND_EMAIL` approval request (recipient, subject, body). Returns the approval request ID.
2. The user reviews pending approvals and **explicitly approves** before any email is sent:
   - `POST /api/v1/approvals/{id}/approve` — executes the send (`EXECUTING` → `EXECUTED` on success, `EXECUTING` → `FAILED` on error).
   - `POST /api/v1/approvals/{id}/reject` — rejects without sending.

**Email sending always requires explicit user approval.** The agent or frontend cannot send email autonomously.

### Frontend integration — current coverage

| Capability | Backend | Frontend UI |
|---|---|---|
| Gmail connect / OAuth flow | ✅ `GET /auth/gmail/connect`, `/callback` | ❌ No dedicated Gmail connect page |
| Gmail connection status | ✅ `GET /auth/gmail/status` | ❌ No dedicated status UI |
| Gmail disconnect | ✅ `POST /auth/gmail/disconnect` | ❌ No dedicated disconnect UI |
| Retrieve / read emails | ✅ `GET /gmail/emails`, `/{id}` | ❌ No Gmail email UI page |
| Create email send request | ✅ `POST /auth/gmail/send-request` | ❌ No Gmail send-request UI |
| Review & approve email actions | ✅ `POST /approvals/{id}/approve`, `/reject` | ✅ Generic `/approvals` page lists/approves/rejects all approvals, including `SEND_EMAIL` |

Frontend routes present: `/`, `/login`, `/register`, `/dashboard`, `/chat`, `/tasks`, `/memory`, `/approvals`, `/settings`. The settings page (profile / notifications / change password) is a UI stub with no backend endpoints yet. Gmail connection and email operations must currently be exercised through the backend API directly (e.g. `/docs` Swagger UI or an API client) until a frontend Gmail page is added.

---

## API Documentation

The backend exposes versioned endpoints under `/api/v1`. Start the backend and visit:

- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **ReDoc:** `http://127.0.0.1:8000/redoc`
- **OpenAPI schema:** `http://127.0.0.1:8000/openapi.json`

Root aliases: `GET /api/health` and `POST /api/ai/test` (public).

| Area | Endpoints | Purpose |
|---|---|---|
| Authentication | `POST /auth/register`, `/auth/login`, `GET /auth/me` | Registration, login, current user |
| Gmail OAuth | `GET /auth/gmail/connect`, `/callback`, `/status`; `POST /auth/gmail/disconnect`; `POST /auth/gmail/send-request` | OAuth connect, token storage, send approval request |
| AI | `POST /ai/test` (public), `POST /ai/chat` | Conversational AI |
| Agent | `POST /agent/chat` | Tool-assisted agent execution |
| Conversations | `GET /conversations`, `GET /conversations/{id}/messages` | Conversation history |
| Tasks | `GET/POST /tasks`, `GET/PATCH/DELETE /tasks/{task_id}` | Task CRUD |
| Memory | `GET/POST /memory` | User memory CRUD |
| Approvals | `GET /approvals`, `GET /approvals/{id}`; `POST /approvals/{id}/approve`, `/reject` | Review, approve, reject actions |
| Gmail | `GET /gmail/emails`, `GET /gmail/emails/{id}` | Retrieve and read emails |
| Health | `GET /health` | Application + database health |

For current route definitions, request schemas, and response formats, visit `/docs`.

---

## Testing

### Backend

From the `backend` directory:

```powershell
.\.venv\Scripts\Activate.ps1
pytest tests/ -v
```

**Status:** 193 passed, 0 failed. Coverage includes authentication/authorization, conversations, tasks, memory, AI chat, agent orchestrator, approval lifecycle (incl. `SEND_EMAIL` exactly-once semantics, tamper detection, state transitions), Gmail OAuth, Gmail MIME construction and base64url round-trip, rate limiting, security hardening, models, and API endpoints.

### Frontend

From the `frontend` directory:

```powershell
npm run typecheck
npm run lint
npm run build
```

**Status:** typecheck, lint, and production build all pass.

### End-to-end tests

With the backend and frontend both running:

```powershell
npx playwright test
```

Seven spec files cover auth, chat, tasks, memory, approvals, responsive layout, and security. E2E tests require the real servers; results depend on environment configuration and external service availability. Gmail integration tests may use mocked external API interactions — successful automated tests alone do not establish that live Gmail delivery works.

---

## Security

- Passwords are hashed with bcrypt via passlib (SHA-256 pre-hash for passwords over 72 bytes; legacy hashes are transparently upgraded on login).
- Sessions use JWT (HS256) Bearer tokens; every user-specific endpoint verifies ownership of the requested resource.
- Gmail OAuth tokens are encrypted at rest with Fernet (cryptography) before being written to the database.
- Sensitive external actions (task deletion, email sending) require explicit human approval through the approval state machine; the agent cannot execute them autonomously.
- Per-endpoint rate limiting (SlowAPI) returns `429` with `Retry-After`; limits are environment-aware (permissive in testing, restrictive in production).
- Security headers middleware sets `X-Content-Type-Options: nosniff`, `X-Frame-Options`, `Referrer-Policy`, and HSTS in production over HTTPS.
- CORS origins are strictly validated; wildcard `*` is forbidden when credentials are enabled, and production requires explicitly configured `FRONTEND_URL`.
- Production startup rejects default/weak `SECRET_KEY` values and missing CORS origins.
- The frontend stores the JWT in `localStorage` (readable by XSS) — standard for this stack but a noted trade-off.
- `.env` files are gitignored and must never be committed. Rotate credentials immediately if exposed.

### Known security limitations

- `frontend/next.config.js` allows remote images from any HTTPS host (`hostname: '**'`) — tighten before production.
- Rate limiting is in-memory (single-instance only); use a shared backend such as Redis for multiple instances.
- OAuth state/PKCE verifier is kept in an in-memory cache; replace with Redis or a database table in production.

---

## Roadmap

- [x] JWT authentication
- [x] Conversation management
- [x] Task management
- [x] Personal memory
- [x] AI chat
- [x] Agent tool registry and execution
- [x] Human-in-the-loop approval system
- [x] API rate limiting and security improvements
- [x] Gmail OAuth integration foundation
- [x] Gmail service and approval-controlled email actions
- [ ] Verify live Gmail workflows end to end (manually verified; not yet automated)
- [x] **n8n workflow automation integration** (backend API, frontend UI, natural language interaction)
- [x] Natural language workflow interaction (AI-powered payload generation from plain English)
- [ ] Google Calendar integration
- [ ] Notifications and user preferences
- [ ] Distributed rate limiting and production deployment improvements
- [ ] Vector-search (RAG) memory retrieval
- [ ] Frontend Gmail connect / email UI pages

---

## Contributing

Contributions and suggestions are welcome.

1. Fork the repository.
2. Create a feature branch from `main`.
3. Implement your changes.
4. Add or update tests; run the relevant backend and frontend checks.
5. Submit a pull request with a clear description.

Keep the existing modular architecture, preserve API compatibility where possible, and review authorization and security implications when adding new functionality. Do not commit `.env` files or credentials.

---

## License

MIT License. See the repository's `LICENSE` file for licensing terms.

Copyright (c) 2026 Sourav.

---

**AI Chief of Staff — A Personal Staff for Everyone**

Built for Homingo Hack Days 2026.