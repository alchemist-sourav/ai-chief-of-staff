# AI Chief of Staff

**A Personal AI Chief of Staff — with email intelligence at its core.**

AI Chief of Staff is a personal assistant. Its defining automation monitors each user's connected Gmail inbox, classifies incoming messages, highlights important email, identifies spam and suspicious messages, detects which messages need replies, summarizes conversations, extracts actions, and prepares suggested replies for review.

> **Product source of truth:** [Email Intelligence Product Charter](docs/EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md). Read it before implementing Gmail, n8n, agent, or approval features. It takes precedence over older workflow documentation.

## Core email experience

1. Connect your own Gmail account using Google OAuth.
2. Enable automatic email analysis.
3. AI classifies new messages as **Important**, **Normal**, **Spam**, or **Suspicious**.
4. Independently identify messages that **Need a Reply**.
5. Review summaries, classification reasons, action items, and deadlines.
6. Review and edit suggested replies.
7. Explicitly approve a draft before it is sent through your own connected Gmail account.

A classification is not a send instruction. AI-generated drafts are never sent automatically.

## Architecture

- **Next.js frontend:** Gmail connection/settings, intelligence dashboard, category filters, Needs Reply view, email details, draft review, and approvals.
- **FastAPI backend:** authentication, per-user authorization, sync orchestration, persistence, AI coordination, and APIs.
- **GmailService / Google Gmail API:** per-user inbox retrieval and approved sending using each user's OAuth credentials.
- **AI service (Groq):** classification, reply-needed detection, summaries, action/deadline extraction, and suggested replies. Email content is untrusted input.
- **Database:** per-user email records, analysis, sync state, and drafts as required.
- **ApprovalService:** exact-payload, human-approved sending with ownership and duplicate-execution protections.
- **n8n Cloud:** scheduled trigger and coordination only. It calls FastAPI; it does not access Gmail or send email.

See the [Email Intelligence Product Charter](docs/EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md) for responsibilities, safety rules, and MVP acceptance criteria.

## n8n's role

Schedule Trigger → authenticated FastAPI endpoint → backend selects eligible users → incremental per-user Gmail sync → AI analysis → persist results → report outcome.

FastAPI selects eligible users. Do not pass arbitrary user IDs from n8n. Never use a shared n8n Gmail credential for user inboxes or sending. The generic workflow proposal feature is separate from the primary Gmail experience.

See [n8n Integration](docs/N8N_INTEGRATION.md) and [n8n Email Setup Guide](docs/N8N_EMAIL_SETUP_GUIDE.md).

**Legacy migration warning:** older documentation and docs/N8N_EMAIL_WORKFLOW.json describe a shared n8n Gmail node that sends from an n8n-configured account. That is not the personal Gmail architecture. Back up and inspect the live Cloud workflow before replacing it. Preserve execution history.

## Other assistant capabilities

The repository also contains conversational AI, task management, personal memory, an agent/tool framework, and human-in-the-loop approvals. These support the broader assistant but must not displace the core Gmail intelligence journey.

## Implementation status

Historical reports describe Gmail OAuth, retrieval, approval-controlled sending, and generic n8n triggering. These claims must be rechecked against the current working tree. Mocked tests do not prove live Google OAuth, Gmail delivery, or n8n Cloud operation. The email intelligence MVP must be verified before being marked complete.

## Local development

### Prerequisites
- Python version supported by backend requirements
- Node.js and npm version supported by frontend package
- Git
- Groq API key for AI features
- Google Cloud OAuth client credentials for Gmail
- Encryption key for stored Gmail OAuth tokens
- Database supported by current backend configuration

### Clone
```bash
git clone https://github.com/alchemist-sourav/ai-chief-of-staff.git
cd ai-chief-of-staff
```

### Backend
```bash
cd backend
python -m venv .venv
# Windows PowerShell: .\\.venv\\Scripts\\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
# Create .env from .env.example and configure secrets locally.
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```

Keep .env files, OAuth secrets, API keys, encryption keys, and database credentials out of Git.

## Submission demo

Show the complete vertical slice: connect Gmail → automatic sync → four-way classification → Needs Reply detection → summaries/actions → suggested reply → explicit approval → send through the user's Gmail.

Prefer this complete, reliable flow over unfinished advanced infrastructure.