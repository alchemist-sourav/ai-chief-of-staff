# Gmail Intelligence Automation — n8n Cloud Setup

> Authoritative requirements: [Email Intelligence Product Charter](EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md).

## Goal
Configure n8n Cloud to schedule email analysis by calling FastAPI. Each user's Gmail OAuth connection stays inside the backend.

## Before editing the live workflow
1. Open the existing Daily Email workflow in n8n Cloud.
2. Export/download its JSON as a backup.
3. Preserve the original workflow and execution history until replacement is verified.
4. Confirm deployed backend URL and actual service-auth mechanism from current code.
5. Never paste OAuth tokens, API keys or secrets into workflow fields that may be exported or committed.

## Target node layout
```text
Schedule Trigger
  → HTTP Request (POST to exact FastAPI scheduled-sync endpoint)
  → evaluate application response
  → complete success / partial success / failure
```

Endpoint URL and authentication are placeholders until confirmed from backend source. Do not guess a route or invent a secret name.

## Required behavior
- n8n triggers a sync run; it does not choose users in the request body.
- FastAPI selects users with Gmail connected and automatic analysis enabled.
- FastAPI fetches mail through each user's own encrypted OAuth credentials.
- Backend performs incremental sync, deduplication, four-way classification, Needs Reply detection, summaries and action/deadline extraction.
- n8n receives aggregate run status/counts only.
- No Gmail node, shared Gmail OAuth credential or direct Gmail API call is used for this triage flow.
- Suggested replies are drafts. Sending requires explicit ApprovalService approval and GmailService sends through the same user's account.

## Configure n8n Cloud
1. Create or repurpose a workflow named **AI Chief of Staff — Scheduled Gmail Intelligence**.
2. Add a Schedule Trigger with a cadence appropriate for the MVP and Gmail API quota.
3. Add an HTTP Request node using the exact endpoint/auth contract verified in backend code.
4. Store service credentials in n8n credentials/secrets, not fixed expressions or exported JSON.
5. Handle complete success, partial success and failure. HTTP 200 alone is not proof of application success.
6. Configure bounded retries only for retryable responses. Do not blindly retry ambiguous runs unless backend idempotency makes it safe.
7. Test with a connected test account and inspect backend logs for run ID and per-user outcomes.
8. Enable only after end-to-end verification.

## Legacy Send Email workflow
The old workflow contains a Google Gmail Send Email node using an n8n-owned credential. Messages originate from that configured account, not each AI Chief of Staff user's account. Do not use it for personal inbox triage or sending. Keep it backed up and separate/disabled during migration; do not delete history or credentials until replacement testing and explicit cleanup approval.

## New scheduled workflow — AI Chief of Staff — Gmail Intelligence Scheduler

The replacement workflow is exported at `docs/N8N_GMAIL_INTELLIGENCE_SCHEDULER.json`. It is shipped **inactive** (`active: false`) and must be imported and activated manually by an operator with n8n Cloud access.

### Workflow summary
1. **Schedule Trigger** — every 15 minutes, timezone `Asia/Kolkata`.
2. **Build Request** (Set node) — builds `baseUrl` (operator-replaceable placeholder) and `requestId` (`{{ $execution.id }}`).
3. **Request Scheduled Sync** (HTTP Request) — `POST` to `<baseUrl>/api/v1/gmail/analyze-scheduled`, authenticated via an n8n HTTP Header Auth credential, sends `X-Request-ID`, bounded retries (max 3), 30s request timeout, 5min execution timeout.

### Security invariants
- The workflow contains **no Gmail node, no Gmail Send node, and no Gmail OAuth credentials**.
- It does **not** send emails or bypass user approval; the backend owns all Gmail access and the `ApprovalService` send gate.
- No secrets are stored in the workflow JSON. The Bearer token (`N8N_SERVICE_API_KEY`) lives only in an n8n credential referenced by name (`ai-chief-of-staff-n8n-service-auth`).
- `baseUrl` is a placeholder the operator must replace with the deployed FastAPI base URL (never `localhost` in production).

### Credential to create in n8n (before importing)
Create an n8n **HTTP Header Auth** credential named exactly `ai-chief-of-staff-n8n-service-auth`:
- Header Name: `Authorization`
- Header Value: `Bearer <N8N_SERVICE_API_KEY>` (the backend service key, set in backend `.env` as `N8N_SERVICE_API_KEY`)
- Do **not** paste this key into workflow fields or exported JSON.

### Manual import and activation instructions
1. If a legacy n8n workflow previously existed in your n8n Cloud account, leave it disabled and inactive. The legacy workflow definition (`N8N_EMAIL_WORKFLOW.json`) has been removed from this repository and is not required for setup; do not re-import or activate it.
2. In n8n Cloud, go to Workflows → Import → select `docs/N8N_GMAIL_INTELLIGENCE_SCHEDULER.json`.
3. In the imported workflow, open the **Build Request** node and replace `REPLACE_ME_WITH_FASTAPI_BASE_URL` with the deployed FastAPI base URL (e.g. `https://api.yourdomain.com`). Do not use `http://localhost` in production.
4. Open the **Request Scheduled Sync** node and select/create the `ai-chief-of-staff-n8n-service-auth` HTTP Header Auth credential.
5. (Recommended) Enable "Do not execute if another execution is still running" on the Schedule Trigger if your n8n version supports it, to prevent overlapping scheduled executions.
6. Verify the backend `/api/v1/gmail/auth-test` endpoint rejects missing/invalid auth (401) and accepts the service key (200) **before** enabling the workflow — use the safe auth-test endpoint only; do not trigger the real analyze-scheduled endpoint until side effects are understood.
7. Activate the workflow only after all checks pass. Confirm Active = true and review the next scheduled execution in n8n Cloud without forcing a Gmail processing run.

### Manual verification checklist
- [ ] Any legacy workflow (if present) is disabled and left inactive.
- [ ] New workflow imported; `baseUrl` replaced; service-auth credential selected.
- [ ] FastAPI rejects missing/invalid service authentication (401) via `/api/v1/gmail/auth-test`.
- [ ] FastAPI selects eligible users itself; never trusts caller-supplied user IDs.
- [ ] A connected test user's new email is fetched, classified, summarized.
- [ ] Repeated run does not duplicate email or analysis (X-Request-ID idempotency).
- [ ] User data remains isolated; partial failures reported accurately.
- [ ] n8n receives no OAuth tokens or full email bodies.
- [ ] Sending requires explicit ApprovalService approval and uses connected user's Gmail.
- [ ] Workflow Active = true; next scheduled execution visible.

## Troubleshooting
| Symptom | Check |
|---|---|
| Workflow remains offline | Confirm n8n Cloud is reachable and workflow enabled. |
| Backend returns 401/403 | Check exact service-auth header/credential in backend and n8n. |
| No users processed | Confirm Gmail is connected and automatic analysis enabled for a user. |
| Emails repeat | Inspect per-user cursor persistence and (user_id, gmail_message_id) uniqueness. |
| HTTP 200 but job reports failure | Inspect response body; application status takes precedence over transport status. |
| Some users fail | Inspect per-user outcomes; retry only failed idempotent work. |
| Email sent from shared account | Stop legacy Gmail-node workflow; approved sending must use backend GmailService and user's OAuth. |
