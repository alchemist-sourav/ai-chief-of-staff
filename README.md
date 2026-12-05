# AI Chief of Staff

> **A personal AI assistant that turns a user's own Gmail inbox into an organized, approval-first workflow.**

AI Chief of Staff connects to an individual's Gmail account, synchronizes messages, classifies email, identifies messages that may need a reply, summarizes conversations, extracts action items and deadlines, and prepares reply drafts for the user to review. The user remains in control: **AI-generated drafts are not sent automatically. Sending requires an explicit approval step.**

## Why this project

Important messages and deadlines are easy to miss in a busy inbox. Manually sorting messages, understanding long threads, extracting follow-ups, and writing replies takes time. AI Chief of Staff brings these steps into one personal dashboard while keeping account access, data ownership, and sending decisions under the user's control.

## Core capabilities

- **Personal Gmail connection:** OAuth-based connection for each user; Gmail tokens are encrypted at rest by the backend.
- **Email synchronization:** incremental synchronization through the connected user's Gmail account, with persisted sync state.
- **AI email intelligence:** classify messages as Important, Normal, Spam, or Suspicious.
- **Needs Reply detection:** independently assess whether a message needs a response.
- **Context extraction:** generate summaries and identify action items and deadlines.
- **Reply assistance:** prepare editable, thread-aware reply drafts.
- **Human-in-the-loop approvals:** review and approve proposed actions; sending is a separate, explicit action.
- **Assistant workspace:** dashboard areas for tasks, memory, conversations, and approvals.
- **Optional n8n orchestration:** n8n can schedule backend processing; it does not receive Gmail tokens or email bodies and does not send messages.

## Product workflow

```mermaid
flowchart TD
    A[User signs in] --> B[Connect personal Gmail with OAuth]
    B --> C[Backend encrypts and stores OAuth tokens]
    C --> D[Sync messages from that user's Gmail]
    D --> E[AI analyzes each message]
    E --> F[Classify and detect Needs Reply]
    F --> G[Summaries, actions and deadlines]
    G --> H[Show results in dashboard]
    H --> I[Prepare suggested reply]
    I --> J[User reviews and edits draft]
    J --> K[Explicit approval]
    K --> L[Separate send action]
    L --> M[Send through the same user's Gmail]
```

## Architecture

The frontend communicates with a FastAPI backend. The backend owns authentication, Gmail OAuth, token encryption, synchronization, AI processing, persistence, and approval enforcement. n8n is an optional scheduler/coordinator only.

```mermaid
flowchart LR
    U[User] --> FE[Next.js Web App]
    FE <-->|HTTPS / JSON| API[FastAPI API]
    API --> AUTH[Auth and Gmail OAuth]
    API --> INTEL[Email Intelligence Service]
    API --> APPROVAL[Approval Service]
    API --> TASKS[Tasks, Memory and Conversations]
    AUTH --> ENC[Token Encryption]
    INTEL --> GROQ[Groq API<br/>openai/gpt-oss-120b]
    AUTH <-->|User-scoped OAuth| GMAIL[Google Gmail API]
    APPROVAL --> GMAIL
    API <--> DB[(SQLite / PostgreSQL)]
    N8N[n8n Scheduler<br/>optional] -->|Authenticated trigger| API
```

### Trust boundaries and safety

- Gmail access is performed by FastAPI using the individual user's OAuth connection.
- OAuth tokens are encrypted at rest and are not sent to the frontend or n8n.
- Email content and model output are treated as untrusted input.
- Classification does not automatically delete, archive, label, or send messages.
- A suggested draft is not authorization to send. The approval workflow and send action remain separate.
- User ownership is enforced for email, draft, and approval operations.
- Optional Olostep enrichment is user-initiated and disabled by default; it must not receive private email bodies or OAuth tokens.

See [Architecture and sequence diagrams](docs/ARCHITECTURE.md) for component responsibilities, the approval lifecycle, and the scheduled n8n flow.

## AI tools, model, and libraries used

This section lists the AI service/model and the principal frameworks and libraries used in the implementation.

| Area | Tools, models, frameworks and libraries | How they are used |
|---|---|---|
| AI provider | **Groq API** | Sends AI analysis and generation requests from the backend. |
| AI model | **`openai/gpt-oss-120b`** (configured through `GROQ_MODEL`) | Powers email classification, Needs Reply assessment, conversation summaries, action/deadline extraction, and suggested reply generation. |
| Backend | Python, **FastAPI**, Uvicorn | API, authentication, Gmail workflows, and service orchestration. |
| Data validation and configuration | Pydantic, Pydantic Settings | Request/response schemas and environment-based application settings. |
| Database and migrations | SQLAlchemy 2 (async), aiosqlite, asyncpg, Alembic | Persistence and schema migrations; SQLite is the local default and PostgreSQL is supported. |
| Gmail integration | Google OAuth 2.0, Gmail API, `google-auth`, `google-api-python-client` | Per-user Gmail authorization, message synchronization, and approved sending. |
| Security | `cryptography` (Fernet), PyJWT, passlib/bcrypt, SlowAPI | OAuth-token encryption, authentication, password hashing, and rate limiting. |
| Frontend | Next.js 14 App Router, React 18, TypeScript, Tailwind CSS 3 | Web application and user interface. |
| Frontend libraries | Radix UI, Lucide React, Axios, React Hook Form, Zod, Framer Motion, Sonner | UI primitives, icons, API requests, forms, validation, motion, and notifications. |
| Orchestration | Optional n8n Cloud | Schedules backend Gmail processing; it does not access Gmail directly or send messages. |
| Testing | pytest, Playwright, TypeScript, ESLint | Backend tests, browser end-to-end tests, type checking, and linting. |

**Optional integration:** Olostep web research is available as an opt-in enrichment path. It is disabled by default, requires its own API key, and is not required to run the core application. The project does not depend on LangChain; AI requests are made through the Groq integration in the backend.

## Repository layout

```text
.
├── backend/
│   ├── app/
│   │   ├── api/v1/          # FastAPI route modules
│   │   ├── core/            # Settings, database, security and rate limits
│   │   ├── models/          # SQLAlchemy models
│   │   ├── schemas/         # Pydantic request/response schemas
│   │   └── services/        # Gmail, AI, approval, task and memory services
│   ├── alembic/             # Database migrations
│   ├── tests/               # pytest suite
│   ├── .env.example         # Safe environment template
│   └── requirements.txt
├── frontend/
│   ├── src/app/             # Next.js App Router pages
│   ├── src/components/      # Shared UI components
│   ├── src/lib/             # API client, auth and utilities
│   ├── tests/e2e/           # Playwright end-to-end tests
│   └── package.json
├── docs/
│   ├── ARCHITECTURE.md
│   ├── EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md
│   ├── N8N_INTEGRATION.md
│   ├── N8N_EMAIL_SETUP_GUIDE.md
│   └── PROJECT_STATUS_AND_ROADMAP.md
├── .gitignore
├── LICENSE
└── README.md
```

## Prerequisites

- Python 3.11 or newer
- Node.js and npm
- Git
- A Groq API key for AI features
- Google Cloud OAuth 2.0 credentials for Gmail connection
- A Fernet key for encrypting Gmail OAuth tokens

## Quick start

Run the backend and frontend in two separate terminals.

### 1. Clone the repository

```bash
git clone https://github.com/alchemist-sourav/ai-chief-of-staff.git
cd ai-chief-of-staff
```

### 2. Configure and start the backend

```bash
cd backend
python -m venv .venv

# Windows PowerShell
.\.venv\Scripts\Activate.ps1

# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
```

Create your local environment file:

- Windows PowerShell: `Copy-Item .env.example .env`
- Linux / macOS: `cp .env.example .env`

Edit `backend/.env` and provide your own values. At minimum, configure `GROQ_API_KEY` for AI features. Gmail connection additionally requires the Google OAuth values and token-encryption key described below.

Apply migrations and run the API:

```bash
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Backend API: [http://localhost:8000](http://localhost:8000)  
Interactive API documentation: [http://localhost:8000/docs](http://localhost:8000/docs)

### 3. Start the frontend

In a second terminal, from the repository root:

```bash
cd frontend
npm install
npm run dev
```

The frontend uses `http://127.0.0.1:8000/api/v1` as its default backend URL. If you need to override it, create `frontend/.env.local` (or copy `frontend/.env.example` to `frontend/.env.local`) and set `NEXT_PUBLIC_API_URL` to your backend API base URL.

Frontend: [http://localhost:3000](http://localhost:3000)

If your backend is not running at the default local URL, configure the frontend API base URL using the variable expected by `frontend/src/lib/api.ts`.

## Environment configuration

Copy `backend/.env.example` to `backend/.env`. The example file documents the available settings. Important values:

| Variable | Purpose |
|---|---|
| `GROQ_API_KEY` | Groq API key for model requests |
| `GROQ_MODEL` | Model identifier; default is `openai/gpt-oss-120b` |
| `SECRET_KEY` | Strong random key for application security/JWT signing |
| `GOOGLE_CLIENT_ID` | Google OAuth client ID |
| `GOOGLE_CLIENT_SECRET` | Google OAuth client secret |
| `GOOGLE_REDIRECT_URI` | Must match the redirect URI registered in Google Cloud |
| `GOOGLE_TOKEN_ENCRYPTION_KEY` | Fernet key used to encrypt Gmail OAuth tokens |
| `DATABASE_URL` | Optional database override; SQLite is the local default |
| `N8N_ENABLED` | Enables the optional n8n scheduler integration (disabled by default) |
| `N8N_BASE_URL` | Base URL of the n8n instance; required only when `N8N_ENABLED=true` |
| `N8N_SERVICE_API_KEY` | Service-to-service key accepted by the scheduled Gmail analysis endpoint |
| `N8N_WEBHOOK_AUTH_HEADER` | Header name n8n uses to send the service key (default `Authorization`) |
| `N8N_WEBHOOK_AUTH_VALUE` | Optional header value override for n8n service authentication |
| `N8N_REQUEST_TIMEOUT_SECONDS` | Timeout for outbound n8n requests (default `30`) |
| `N8N_MAX_RESPONSE_BYTES` | Maximum accepted n8n response size in bytes (default `1048576`) |
| `N8N_WORKFLOWS_JSON` | Optional read-only workflow catalogue JSON (default `{}`); does not enable triggering |
| `OLOSTEP_ENABLED` / `OLOSTEP_API_KEY` | Optional, user-initiated enrichment configuration |

Generate a Fernet key:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Generate a strong application secret:

```bash
openssl rand -hex 32
```

**Never commit `.env` files, OAuth secrets, API keys, encryption keys, or database credentials.** The repository's `.gitignore` excludes local environment files and generated artifacts.

## Configure Gmail OAuth

1. Create a project in [Google Cloud Console](https://console.cloud.google.com/).
2. Enable the Gmail API.
3. Configure the OAuth consent screen and create an OAuth 2.0 Client ID for a Web application.
4. Add the redirect URI matching `GOOGLE_REDIRECT_URI` (local default: `http://localhost:8000/api/v1/auth/gmail/callback`).
5. Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `GOOGLE_TOKEN_ENCRYPTION_KEY` in `backend/.env`.
6. Start the application and connect Gmail through the app's Gmail connection flow.

The backend's Gmail integration uses the `gmail.readonly` and `gmail.send` scopes. A user must grant the requested permissions. Sending remains behind the explicit approval workflow.

## n8n scheduled orchestration (optional)

n8n is designed to trigger scheduled backend processing; it is not the Gmail client and does not send email. FastAPI selects eligible users and performs per-user Gmail synchronization and analysis.

A scheduler workflow definition and setup guide are included, but **a committed workflow JSON does not mean a live n8n Cloud workflow is configured or active**. Configure the actual backend URL and service credential in your n8n instance, then verify a safe end-to-end run before activation.

- [n8n architecture and contract](docs/N8N_INTEGRATION.md)
- [n8n setup guide](docs/N8N_EMAIL_SETUP_GUIDE.md)
- [Scheduler workflow JSON](docs/N8N_GMAIL_INTELLIGENCE_SCHEDULER.json)

## Tests and quality checks

### Backend

```bash
cd backend
# Activate the virtual environment first
pytest -q
```

### Frontend

```bash
cd frontend
npm run typecheck
npm run lint
npm run build
npx playwright test
```

Tests that mock Google or other external APIs do not establish that live OAuth, real Gmail delivery, n8n Cloud, or Olostep services have been configured. Record mocked tests and live integration checks separately.

## Documentation

| Document | What reviewers can learn |
|---|---|
| [Architecture diagrams](docs/ARCHITECTURE.md) | Components, data flow, approval lifecycle, and scheduler boundary |
| [Product charter](docs/EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md) | Product requirements, safety invariants, and MVP acceptance criteria |
| [n8n integration](docs/N8N_INTEGRATION.md) | Scheduler responsibilities, API contract, security boundaries, migration notes |
| [n8n setup guide](docs/N8N_EMAIL_SETUP_GUIDE.md) | How to configure the optional scheduled workflow |
| [Project roadmap](docs/PROJECT_STATUS_AND_ROADMAP.md) | Feature evidence requirements, priorities, and deferred work |

## Current limitations and verification boundaries

- Live Google OAuth consent and real Gmail delivery must be verified with a real test account; mocked tests are not proof of live operation.
- Live n8n Cloud execution depends on operator-side configuration and must be checked in the n8n instance.
- Olostep is optional, disabled by default, and requires a valid API key for live use.
- Gmail Pub/Sub push notifications, automatic archive/delete/label actions, and calendar integration are outside the current MVP scope.

## License

See [LICENSE](LICENSE).
