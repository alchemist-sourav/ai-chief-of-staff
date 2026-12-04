# AI Chief of Staff

**A personal AI Chief of Staff with email intelligence at its core.**

AI Chief of Staff is a personal assistant whose defining automation monitors each user's own connected Gmail inbox, classifies incoming messages, highlights important email, identifies spam and suspicious messages, detects which messages need replies, summarizes conversations, extracts actions and deadlines, and prepares suggested replies for review.

AI-generated drafts are never sent automatically. A classification is not a send instruction, and sending requires explicit, explicit human approval through the same user's Gmail connection.

## Problem statement

Professionals spend significant time triaging email: separating signal from noise, spotting messages that need a reply, extracting deadlines and action items, and drafting responses. Existing tools either require manual folder rules, lack per-user context, or automate sending without sufficient human oversight. AI Chief of Staff gives each user a private, approval-gated email triage assistant that works with their own Gmail account.

## Product vision

Every user connects their own Gmail account once. From then on, the system automatically retrieves new messages, classifies them, detects reply needs, summarizes content, extracts actions and deadlines, and prepares suggested drafts — all visible in a dashboard. Nothing is sent until the user explicitly approves it through a human-in-the-loop approval flow. n8n serves only as a scheduler/coordinator that calls the backend; it never touches user Gmail tokens or message bodies.

## Key features

- **Per-user Gmail OAuth** — each user connects their own Gmail account; OAuth tokens are encrypted at rest and never shared.
- **Automatic incremental synchronization** — new messages are retrieved using each user's own credentials, with duplicate prevention and cursor-based history tracking.
- **Four-way AI classification** — Important, Normal, Spam, or Suspicious, with confidence and rationale.
- **Independent Needs Reply detection** — a separate yes/no/uncertain decision with explanation, independent of category.
- **Summaries, action items and deadlines** — faithful, concise extraction with uncertainty preserved.
- **Suggested reply drafts** — thread-aware drafts that the user reviews and edits; a draft is never authorization to send.
- **Approval-gated sending** — `ApprovalService` is the mandatory gate; edits after approval require fresh approval; ownership and duplicate-send protection are enforced.
- **n8n scheduled orchestration** — n8n triggers an authenticated FastAPI endpoint; the backend selects eligible users itself. n8n never chooses arbitrary user IDs and never accesses Gmail.
- **Task, memory, conversation and approval management** — broader assistant capabilities supporting the core Gmail intelligence journey.

## Screenshots

No screenshots are included in this repository. To generate accurate screenshots, run the application locally (see Local development) and capture the Gmail Intelligence dashboard, email detail, and draft review pages yourself. Do not invent or fabricate images.

## Technology stack

- **Frontend:** Next.js 14.2.15 (App Router, React 18), Tailwind CSS 3.4.14, Radix UI, Lucide icons, Sonner toasts, React Hook Form, Axios, TypeScript, Playwright (E2E).
- **Backend:** FastAPI, SQLAlchemy 2.0 (async), Alembic migrations, Pydantic settings, PyJWT, passlib/bcrypt with SHA-256 pre-hashing, SlowAPI rate limiting, Google Auth / Google API Python client, httpx, cryptography (Fernet token encryption), Groq AI client.
- **Optional enrichment:** Olostep (web search/scrape for email context; disabled by default, user-initiated only).
- **Database:** SQLite (zero-setup local dev/tests) with an absolute path derived from the config location; PostgreSQL via asyncpg supported through `DATABASE_URL`.
- **Scheduling/coordination:** n8n Cloud (scheduler only; does not access Gmail or store user tokens).

## System requirements and prerequisites

- Python 3.11+ (backend)
- Node.js and npm (frontend)
- Git
- Groq API key (AI features)
- Google Cloud OAuth client credentials (Gmail)
- An encryption key for stored Gmail OAuth tokens (Fernet)

## Environment variable configuration

Create `backend/.env` from `backend/.env.example`. All values below are placeholders — replace them with your own values and never commit real secrets.

```ini
# Groq API
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=openai/gpt-oss-120b
GROQ_TIMEOUT_SECONDS=30.0

# Database (default SQLite is derived automatically; override for PostgreSQL)
# DATABASE_URL=postgresql+asyncpg://postgres:password@localhost:5432/chief_of_staff
DB_ECHO=false

# Server
HOST=0.0.0.0
PORT=8000
ENVIRONMENT=development
LOG_LEVEL=info

# Security — generate a strong key in production: openssl rand -hex 32
SECRET_KEY=change-me-in-production
ACCESS_TOKEN_EXPIRE_MINUTES=1440

# CORS
FRONTEND_URL=http://localhost:3000

# Google OAuth 2.0
GOOGLE_CLIENT_ID=your_google_client_id
GOOGLE_CLIENT_SECRET=your_google_client_secret
GOOGLE_REDIRECT_URI=http://localhost:8000/api/v1/auth/gmail/callback
# Fernet key (43-char URL-safe base64) to encrypt Gmail OAuth tokens at rest:
# python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
GOOGLE_TOKEN_ENCRYPTION_KEY=your_43_char_urlsafe_base64_fernet_key_here

# Rate limiting (SlowAPI format)
RATELIMIT_ENABLED=true
RATELIMIT_REGISTER=10/minute
RATELIMIT_LOGIN=20/minute
RATELIMIT_AI_CHAT=30/minute
RATELIMIT_AGENT_CHAT=15/minute
RATELIMIT_GMAIL=20/minute
TRUST_PROXY_HEADERS=false

# Testing — set TESTING=1 to force permissive rate limits for the test suite
# TESTING=1

# n8n (disabled by default; never commit real credentials)
N8N_ENABLED=false
N8N_BASE_URL=
N8N_WEBHOOK_AUTH_HEADER=Authorization
N8N_WEBHOOK_AUTH_VALUE=
N8N_REQUEST_TIMEOUT_SECONDS=30
N8N_MAX_RESPONSE_BYTES=1048576
N8N_WORKFLOWS_JSON={}
```

Keep `.env`, OAuth secrets, API keys, encryption keys, and database credentials out of Git (see `.gitignore`).

## Backend setup

```bash
cd backend
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
# Copy .env.example to .env and fill in placeholders
# Apply database migrations
alembic upgrade head
# Start the API
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The API serves on `http://localhost:8000`. Versioned routes live under `/api/v1/`.

## Frontend setup

```bash
cd frontend
npm install
# Start the Next.js dev server (single-server workflow with port guard)
npm run dev
```

The app serves on `http://localhost:3000`. Available scripts:

| Script | Purpose |
|--------|---------|
| `npm run dev` | Start the dev server via `scripts/dev.js` (port guard, one server at a time) |
| `npm run dev:clean` | Remove `.next` before starting the dev server |
| `npm run build` | Production Next.js build |
| `npm run start` | Start the production server |
| `npm run typecheck` | TypeScript type checking (`tsc --noEmit`) |
| `npm run lint` | ESLint |
| `npx playwright test` | End-to-end tests |

## Database setup and migrations

Migrations are managed with Alembic (`backend/alembic/`). The default local database is an SQLite file at `backend/chief_of_staff.db` (absolute path, resolved from the config location so the database is found regardless of working directory). Override with `DATABASE_URL` for PostgreSQL or other databases.

```bash
cd backend
# Apply all pending migrations
alembic upgrade head
# Inspect current migration state
alembic current
# Show migration history
alembic history
```

Do not delete existing user data. Back up `chief_of_staff.db` before destructive operations.

## Gmail OAuth setup

1. Create a Google Cloud project and configure the OAuth consent screen.
2. Create OAuth 2.0 Client ID credentials (Web application).
3. Add the redirect URI `http://localhost:8000/api/v1/auth/gmail/callback` (adjust for your deployment).
4. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in `backend/.env`.
5. Generate and set `GOOGLE_TOKEN_ENCRYPTION_KEY` (Fernet key) to encrypt stored OAuth tokens.
6. Users connect Gmail through the app's Gmail connection flow; tokens are stored encrypted per-user.

Scopes used: `gmail.readonly` and `gmail.send`.

## n8n integration and configuration

n8n Cloud is the scheduler/coordinator only. It calls an authenticated FastAPI endpoint; it never accesses Gmail, stores user OAuth tokens, classifies, drafts, sends, or bypasses approvals. The backend selects eligible users itself — n8n must not submit arbitrary user IDs.

See `docs/N8N_INTEGRATION.md` and `docs/N8N_EMAIL_SETUP_GUIDE.md` for the workflow contract, endpoint/auth details, incremental-sync requirements, and migration guidance from the legacy shared-Gmail-credential workflow.

Key invariants:
- n8n triggers a sync run; it does not choose users in the request body.
- FastAPI selects users with Gmail connected and automatic analysis enabled.
- Each user's mail is fetched through their own encrypted OAuth credentials.
- No Gmail node or shared Gmail credential is used for the triage flow.
- Suggested replies are drafts; sending requires explicit `ApprovalService` approval through the same user's Gmail.

## Olostep email context enrichment (optional)

Olostep provides optional, user-initiated web research for email topics. It is **disabled by default** and must be explicitly enabled with `OLOSTEP_ENABLED=true` plus a valid `OLOSTEP_API_KEY`.

Key invariants:
- Enrichment is **never automatic** — it runs only when the user explicitly clicks "Enrich with Web" on an email.
- Only the email topic/subject and an optional user-approved URL are sent to Olostep. **Private email bodies and OAuth tokens are never sent.**
- Links are never scraped automatically from Spam or Suspicious emails.
- All scraped URLs are validated server-side to block private, loopback, link-local, and internal-network destinations (SSRF protection). Redirects are followed only to public https/http destinations.
- Scraped content is size-bounded and treated as untrusted input; source titles/URLs are kept separate from the original email content.
- The feature degrades gracefully (returns unavailable) when the API key is missing or the service is unreachable.

API routes (authenticated):
- `GET /api/v1/olostep/status` — enrichment configuration status (no secrets exposed).
- `POST /api/v1/olostep/enrich` — search a topic and optionally scrape a user-approved URL; returns summary, facts, and sources.
- `POST /api/v1/olostep/validate-url` — SSRF-safety check for a candidate URL (no network call).

See `backend/.env.example` for the Olostep environment variables.

## Testing

Backend tests (pytest) run against an isolated in-memory SQLite database:

```bash
cd backend
# Ensure .env is present (TESTING=1 forces permissive rate limits)
pytest -q
```

Frontend checks:

```bash
cd frontend
npm run typecheck
npm run lint
npm run build
npx playwright test
```

Mocked tests do not prove live Google OAuth, Gmail delivery, or live n8n Cloud operation. Report unit, integration, and live verification separately.

## API documentation

Versioned API routes are mounted under `/api/v1/` (see `backend/app/api/v1/`). Key areas:

- `GET /api/health` — health check
- `POST /api/ai/test` — AI completion smoke test
- `POST /api/v1/auth/*` — registration, login, token refresh
- `GET /api/v1/auth/gmail/*` — Gmail OAuth connect/callback/status
- `GET /api/v1/gmail/emails` — recent Gmail messages
- `GET /api/v1/gmail/synced-emails` — persisted emails with classifications
- `GET /api/v1/gmail/emails/{email_id}` — full email content
- `POST /api/v1/gmail/analyze-scheduled` — n8n-triggered scheduled sync + analysis (service-authenticated)
- `GET /api/v1/tasks`, `GET /api/v1/memory`, `GET /api/v1/approvals` — tasks, memory, approvals

FastAPI auto-generates OpenAPI docs at `/docs` and `/openapi.json` when the server is running.

Rate limiting is enforced per endpoint via SlowAPI; limits are environment-aware (permissive in `TESTING=1`, restrictive in production).

## Security and privacy considerations

- Per-user OAuth tokens are encrypted at rest (Fernet) and never sent to n8n or the frontend.
- No shared n8n Gmail credential is used for inbox retrieval or sending.
- Email content and LLM output cannot authorize tools, reveal secrets, or trigger external actions; prompt-injection patterns are stripped before model input.
- Classification does not trigger automatic delete/archive/label/send side effects.
- Spam and suspicious messages do not receive automatic replies.
- Email HTML is rendered safely; scripts and untrusted remote content are not executed by default.
- Per-user ownership is enforced for email, draft, sync, and approval APIs.
- Sensitive headers are redacted on the debug endpoint (development only).
- Tokens and unnecessary email bodies are not logged.

See `docs/EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md` for the full security invariants and responsibility boundaries.

## Project structure

```
ai-chief-of-staff/
├── README.md                      # This file (primary entry point)
├── FINAL_AUDIT_SUMMARY.md         # Historical audit snapshot
├── docs/                          # Maintained documentation
│   ├── EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md   # Authoritative product source of truth
│   ├── N8N_INTEGRATION.md         # n8n scheduler/coordinator contract
│   ├── N8N_EMAIL_SETUP_GUIDE.md   # n8n Cloud setup and legacy-workflow migration
│   ├── PROJECT_STATUS_AND_ROADMAP.md # Feature evidence and MVP roadmap
│   └── PHASE_10_VALIDATION_REPORT.md # Historical n8n validation evidence
├── backend/                       # FastAPI application
│   ├── app/
│   │   ├── api/v1/                # Versioned HTTP routes
│   │   ├── core/                  # config, database, security, limiter
│   │   ├── models/                # SQLAlchemy models
│   │   ├── schemas/               # Pydantic schemas
│   │   └── services/              # Gmail, AI, approval, task, memory, n8n services
│   ├── alembic/                   # Database migrations
│   ├── tests/                     # pytest suite
│   ├── .env.example               # Environment variable template
│   └── requirements.txt
├── frontend/                      # Next.js application
│   ├── src/app/                   # App Router pages and layouts
│   ├── src/components/            # Shared UI components
│   ├── src/lib/                   # auth, api, utils
│   ├── scripts/dev.js             # Single-server dev launcher with port guard
│   ├── tests/e2e/                 # Playwright end-to-end tests
│   ├── tailwind.config.ts
│   ├── postcss.config.js
│   └── package.json
├── .gitignore
├── LICENSE
└── run_tests.cmd
```

## Roadmap

The core email triage vertical slice is the priority. See `docs/PROJECT_STATUS_AND_ROADMAP.md` for the feature-evidence matrix, P0 roadmap, and deferred items.

## Release status and known limitations

**Verified (current branch, fresh test run):**
- Backend pytest suite: 365 total tests. Every test passes when run individually or within its own test file. Running the full suite in default order (`pytest -q`) reports 244 passed / 121 failed due to pre-existing cross-module test isolation pollution (a shared `get_settings()` lru_cache is polluted by tests that monkeypatch env vars) in `test_gmail_oauth.py` and `test_gmail_sync.py` — these are test-infrastructure issues, not functional defects; all 121 affected tests pass in isolation. Core workflow regression tests (draft approval→send, message ID persistence, duplicate-send prevention, `EXECUTING` recovery, Olostep) all pass.
- Frontend typecheck, lint, and production build: all pass.
- Gmail Intelligence Playwright regression tests: all pass (45 passed, 0 failed — API routes mocked; frontend behavior verified).
- Approval→send lifecycle verified end-to-end via backend regression tests: generate draft → approve (payload hash covers edited content) → send → Gmail message ID recorded on the draft → duplicate send blocked (409).
- Stuck `EXECUTING` recovery verified: no durable delivery evidence → `FAILED` (never retried); persisted `message_id` → `EXECUTED` (no resend); repeated recovery attempts are safe.
- User isolation and OAuth token encryption (Fernet) enforced; token refresh failures surface as actionable errors.
- Olostep enrichment verified: URL validation/SSRF protection, disabled-state graceful degradation, search/scrape success/failure, and enrich endpoint (32 backend tests).

**Not live-verified (mocked only; do not claim live operation):**
- Live Google OAuth consent and Gmail message delivery (no real emails are sent in automated tests).
- Live n8n Cloud execution (n8n is scheduler/coordinator only; workflows are unpublished by default).

Deferred until the core flow works: Gmail Pub/Sub push notifications, advanced autonomous email actions, automatic archive/delete/label behavior, calendar integration.

P0 (core email slice): per-user Gmail OAuth, incremental sync, four-way AI classification, independent Needs Reply detection, summaries/actions/deadlines, suggested reply drafts, explicit approval-gated send via the user's own Gmail, n8n scheduled orchestration calling FastAPI.


## Contributing guidelines

1. Inspect the current branch and working tree before making changes; do not trust historical audit reports without re-verifying source and test output.
2. Preserve existing uncommitted work; do not overwrite or delete user changes.
3. Reuse existing components (OAuth, `GmailService`, AI, models, `ApprovalService`, n8n) where possible; do not introduce unnecessary dependencies or rewrite working modules.
4. Add a regression test for every bug fix or behavior change.
5. Run the backend test suite, frontend typecheck/lint/build, and E2E tests before requesting review.
6. Never commit `.env`, OAuth secrets, API keys, encryption keys, or real credentials.
7. Do not publish n8n workflows or trigger real email sending without explicit approval.
8. Do not force-push or rewrite shared history.

## License

See `LICENSE` for licensing information.