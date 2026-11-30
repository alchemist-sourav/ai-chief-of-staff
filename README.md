# AI Chief of Staff

**A Personal Staff for Everyone**

AI Chief of Staff is an AI-powered personal assistant designed to help people organize their work, manage everyday tasks, retain useful context, and perform routine actions with human approval.

The project combines conversational AI, an autonomous agent, personal memory, task management, and Gmail integration in one application.

## Features

### AI Assistant
- Conversational AI powered by the Groq API.
- Multi-turn conversations with persistent history.
- Agent capable of selecting and executing registered tools.
- Context-aware responses using stored user memories.

### Task Management
- Create, view, update, and delete tasks.
- Organize tasks using status and priority.
- Track due dates and task details.

### Personal Memory
- Store user preferences and personal facts.
- Retrieve relevant memories during agent interactions.
- Manage stored memory entries.

### Human-in-the-Loop Approvals
- Review actions before execution.
- Approve or reject pending requests.
- Track approval and execution status.
- Approval-controlled email sending.

### Gmail Integration
- Gmail OAuth 2.0 connection flow.
- Encrypted storage of OAuth credentials.
- Gmail service integration for email operations.
- Email actions designed to work with the approval system.

Gmail functionality requires valid Google OAuth configuration. Live account authorization and email delivery should be tested in the target environment before relying on them.

### Security
- JWT-based authentication.
- Password hashing.
- User-level resource ownership checks.
- Configurable API rate limiting.
- Encrypted Gmail credential storage.
- Human approval for sensitive external actions.

## Architecture

```text
ai-chief-of-staff/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   └── v1/
│   │   ├── core/
│   │   ├── models/
│   │   ├── schemas/
│   │   └── services/
│   ├── alembic/
│   │   └── versions/
│   ├── scripts/
│   ├── tests/
│   └── requirements.txt
│
├── frontend/
│   ├── src/
│   │   ├── app/
│   │   ├── components/
│   │   ├── lib/
│   │   └── types/
│   └── package.json
│
├── docs/
├── .gitignore
└── README.md
```

## Technology Stack

| Layer | Technologies |
|---|---|
| Frontend | Next.js, React, TypeScript |
| Styling | Tailwind CSS, shadcn/ui |
| Backend | Python, FastAPI |
| Database | SQLAlchemy, SQLite |
| Migrations | Alembic |
| AI | Groq API |
| Authentication | JWT, bcrypt |
| Gmail | Google OAuth 2.0, Gmail API |
| Testing | pytest, Playwright |
| Development | Git, GitHub, Uvicorn, npm |

## Getting Started

### Prerequisites

Install the following:
- Python and pip
- Node.js and npm
- Git
- A Groq API key
- Google OAuth credentials for Gmail integration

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

Edit `backend/.env` and configure the required values using the variable names documented in `backend/.env.example`.

Keep API keys, OAuth secrets, encryption keys, and database credentials private. Never commit your `.env` file.

### 3. Apply database migrations

From the `backend` directory:

```powershell
alembic upgrade head
```

### 4. Start the backend

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Backend API: `http://127.0.0.1:8000`

Interactive API documentation: `http://127.0.0.1:8000/docs`

### 5. Configure the frontend

Open another terminal at the repository root:

```powershell
cd frontend
npm install
npm run dev
```

Open: `http://localhost:3000`

## Testing

### Backend

From the `backend` directory:

```powershell
.\.venv\Scripts\Activate.ps1
pytest tests/ -v
```

### Frontend

From the `frontend` directory:

```powershell
npm run typecheck
npm run lint
npm run build
```

### End-to-end tests

With the backend and frontend running:

```powershell
npx playwright test
```

Test results depend on environment configuration and external service availability. Gmail integration tests may use mocked external API interactions; successful automated tests alone do not establish that live Gmail delivery works.

## API Overview

The backend exposes versioned endpoints under `/api/v1`.

| Area | Purpose |
|---|---|
| Authentication | Registration, login, current-user information |
| AI | Conversational AI interactions |
| Agent | Tool-assisted agent execution |
| Conversations | Conversation history |
| Tasks | Task creation and management |
| Memory | User memory management |
| Approvals | Review, approve, and reject actions |
| Gmail | Gmail connection and email operations |
| Health | Application and database health checks |

For the current route definitions, request schemas, and response formats, start the backend and visit `/docs`.

## Security Considerations

- Do not commit `.env` files or credentials.
- Use strong, unique secrets for JWT signing and encryption.
- Configure trusted CORS origins for deployment.
- Keep production rate limits enabled.
- Verify user ownership before accessing user-specific resources.
- Require explicit approval before executing sensitive external actions.
- Protect and restrict access to OAuth credentials.
- Use HTTPS in production.
- Rotate credentials immediately if they are exposed.

## Current Limitations

- Gmail integration requires Google Cloud OAuth configuration and user authorization.
- Live Gmail operations must be verified with a real connected account.
- Calendar integration is not yet implemented.
- Workflow scheduling and automated trigger execution remain future work.
- Rate limiting currently uses in-memory storage; a shared backend such as Redis would be needed for consistent limits across multiple application instances.
- Memory retrieval is currently application-level retrieval, not a full vector-search RAG system.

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
- [ ] Verify live Gmail workflows end to end
- [ ] Google Calendar integration
- [ ] Workflow automation and scheduling
- [ ] Notifications and user preferences
- [ ] Distributed rate limiting and production deployment improvements

## Contributing

Contributions and suggestions are welcome.

1. Fork the repository.
2. Create a feature branch.
3. Implement your changes.
4. Add or update tests.
5. Run the relevant backend and frontend checks.
6. Submit a pull request with a clear description.

Keep the existing modular architecture, preserve API compatibility where possible, and review authorization and security implications when adding new functionality.

## License

See the repository's `LICENSE` file for licensing terms.

---

**AI Chief of Staff — A Personal Staff for Everyone**

Built for Homingo Hack Days 2026.