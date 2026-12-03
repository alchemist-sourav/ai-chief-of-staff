# n8n Workflow Automation Integration

## Overview

The n8n integration enables the AI Chief of Staff backend to trigger n8n workflows through a human-in-the-loop approval system. When a workflow is triggered, an approval request is created; a human must approve it before the webhook is sent to the n8n instance. This ensures no autonomous external actions occur without explicit consent.

### Natural Language Workflow Interaction

The integration now supports triggering workflows via natural language instructions. Users describe what they want in plain English (e.g., "Prepare my daily productivity summary with completed tasks and upcoming deadlines, send it to my connected Gmail"), and the backend AI interprets the instruction to generate a structured payload matching the workflow's schema.

Key features:
- **Natural language input** in the frontend trigger dialog
- **Schema-driven extraction** — backend uses workflow parameter schemas to extract parameters from natural language
- **Human-readable proposals** — approval page displays a summary of what the workflow will do
- **Technical details toggle** — expandable "Show technical details" section reveals the raw JSON payload
- **Full approval lifecycle preserved** — natural language triggers still go through the same approval workflow (PENDING → APPROVED → EXECUTING → EXECUTED/FAILED)

## n8n Installation

1. Install n8n (official [n8n.io](https://n8n.io)):
   ```bash
   npm install -g n8n
   # or using Docker:
   docker run -p 5678:5678 -e N8N_BASIC_AUTH_ACTIVE=true \
     -e N8N_BASIC_AUTH_USER=admin -e N8N_BASIC_AUTH_PASSWORD=secret \
     n8n/n8n
   ```
2. Ensure n8n is running and accessible at `https://n8n.yourdomain.com` or `http://localhost:5678`.
3. Create at least one workflow with a **Webhook** trigger node. Note the webhook path (e.g., `/daily-task-summary`) and keep the workflow **enabled**.

## Webhook Configuration

### Backend setup

Configure the following environment variables in `backend/.env` (see `backend/.env.example`):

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

- Keys (`daily_task_summary`) are the **workflow IDs** used by the agent.
- `webhook_path` must be alphanumeric with underscores/hyphens only — **no scheme or host**.
- `enabled: false` excludes the workflow from the allowlist (attempts to trigger it return `WORKFLOW_DISABLED`).
- The webhook URL built by the service is: `BASE_URL/webhook_path?workflow_id=ID&request_id=ID&user_id=USER&reason=REASON`.

### Production HTTPS requirement

In `ENVIRONMENT=production`, `N8N_BASE_URL` must use `https://`. Localhost with `http://` is exempt (useful for local development against a local n8n instance).

## Approval Lifecycle

When a workflow trigger is requested (via API or agent tool):

1. **Proposal creation** — A `PENDING` approval request is created with a canonical payload hash.
2. **User review** — The user sees the pending approval on the `/approvals` page or via API.
3. **Approval** — User approves (`POST /api/v1/approvals/{id}/approve`) or rejects (`/reject`).
4. **Execution** — Backend transitions `PENDING → APPROVED → EXECUTING → EXECUTED` / `FAILED`.
   - The `N8NService.trigger_workflow` method sends the webhook to n8n.
   - Result status mapping:
     - HTTP 200 + `{"status":"success"}` or `{"status":"ok"}` → `COMPLETED`
     - HTTP 200 + `{"status":"accepted"}` → `ACCEPTED`
     - HTTP 2xx + unknown status → `ACCEPTED`
     - HTTP 4xx → `FAILED`
     - HTTP 5xx → `FAILED`
     - Timeout (httpx.TimeoutException) → `UNKNOWN` (no automatic retry)
     - Connection error (httpx.ConnectError) → `FAILED`
     - Workflow not in allowlist → `ValueError` / `FAILED`
     - Payload hash mismatch → `PayloadTamperedError` → `FAILED`

## API Endpoints

All endpoints require JWT authentication (access token in `Authorization: Bearer <token>` header).

| Method | Endpoint | Description |
|---|---|---|
| `GET /api/v1/automations/status` | Returns n8n status: enabled, workflow list, configured flags. |
| `GET /api/v1/automations/workflows` | Lists enabled workflows from the allowlist. |
| `POST /api/v1/automations/generate-proposal` | Generates a structured payload from a natural language instruction. Body: `{ "workflow_id": "...", "natural_instruction": "...", "reason": "..." }`. Returns `{ workflow_id, workflow_name, natural_instruction, structured_payload, human_readable_summary, payload_hash }`. |
| `POST /api/v1/automations/workflows/{workflow_id}/request` | Creates a PENDING approval request to trigger a workflow. Body: `{ "input": {...}, "reason": "..." }`. |
| `GET /api/v1/automations/history` | Pagininated history of approval executions, **user-isolated** (each user sees only their own records). |
| `GET /api/v1/automations/history?page=1&page_size=2` | Pagination support. |

### Request flow example

**Option A: Natural language trigger (recommended)**

```powershell
# 1. Generate structured proposal from natural language
POST /api/v1/automations/generate-proposal
{
  "workflow_id": "daily_task_summary",
  "natural_instruction": "Prepare my daily productivity summary with completed tasks and upcoming deadlines, send it to my connected Gmail",
  "reason": "Daily summary for team"
}
# Response: { workflow_id, workflow_name, natural_instruction, structured_payload, human_readable_summary, payload_hash }

# 2. Review the proposal in the UI (human-readable summary shown, with "Show technical details" for JSON)

# 3. User creates approval request with the generated payload
POST /api/v1/automations/workflows/daily_task_summary/request
{
  "input": { "date": "2024-01-15", "include_completed_tasks": true, "include_upcoming_deadlines": true },
  "reason": "Daily summary for team"
}
# Response: { workflow_id, workflow_name, status: "PENDING", approval_id }

# 4. User reviews and approves (via UI or API)
POST /api/v1/approvals/{approval_id}/approve

# 5. Backend executes the webhook; status transitions to EXECUTED/FAILED/UNKNOWN
```

**Option B: Direct structured input (legacy)**

```powershell
# 1. Create approval request with raw input
POST /api/v1/automations/workflows/daily_task_summary/request
{
  "input": { "task_id": "task-123" },
  "reason": "Summarize today's tasks"
}
# Response: { workflow_id, workflow_name, status: "PENDING", approval_id }

# 2. User reviews and approves (via UI or API)
POST /api/v1/approvals/{approval_id}/approve

# 3. Backend executes the webhook; status transitions to EXECUTED/FAILED/UNKNOWN
```

## Frontend Integration

The frontend (`frontend/src/app/(dashboard)/automations/`) provides:

- **Status card** — Shows n8n enabled/configured state.
- **Workflow catalogue** — Lists enabled workflows from `/api/v1/automations/workflows`.
- **Natural language trigger dialog** — User describes the workflow in plain English; AI generates a structured proposal with human-readable summary and optional structured JSON view.
- **Execution history table** — Paginated list of past executions, user-isolated.
- **State-aware cards** — Connected/not configured states with appropriate messaging.

The frontend API client (`frontend/src/lib/api.ts`) provides these methods:

- `getAutomationsStatus()` → `Promise<N8NStatusResponse>`
- `getAutomationWorkflows()` → `Promise<N8NWorkflowInfo[]>`
- `generateWorkflowProposal(workflowId, naturalInstruction, reason)` → `Promise<WorkflowProposal>` — generates structured payload from natural language
- `requestWorkflowTrigger(workflowId, input, reason)` → `Promise<TriggerN8NWorkflowResponse>` — creates approval request
- `getAutomationHistory(page, pageSize)` → `Promise<AutomationHistoryResponse>`
- `getAutomationHistoryItem(requestId)` → `Promise<AutomationHistoryItem>`

## Development & Testing

### Backend tests

```bash
cd backend
python -m pytest tests/test_n8n_service.py -v
# 47 tests, all pass
```

### Manual testing checklist

- [ ] Set `N8N_ENABLED=true`, `N8N_BASE_URL=https://n8n.example.com`, `N8N_WEBHOOK_AUTH_HEADER=Authorization`, `N8N_WEBHOOK_AUTH_VALUE=Bearer test-token`, and `N8N_WORKFLOWS_JSON` with a valid workflow.
- [ ] `GET /api/v1/automations/status` returns enabled + workflow list.
- [ ] `POST /api/v1/automations/workflows/{id}/request` creates a PENDING approval.
- [ ] Approving the request triggers the webhook and returns `EXECUTED` / `ACCEPTED` / `FAILED` / `UNKNOWN` depending on n8n response.
- [ ] Disabled workflow returns `WORKFLOW_DISABLED`.
- [ ] Unknown workflow returns `UNKNOWN_WORKFLOW`.
- [ ] Payload hash tampering detection works.
- [ ] Cross-user approval isolation enforces `user_id` match.

### Example n8n workflow (Daily Task Summary)

1. Create a new workflow in n8n.
2. Add a **Webhook** trigger node — set path to `daily-task-summary`.
3. Add a **Function** node that formats a summary of tasks (you can use n8n's built-in expressions or connect to your task backend).
4. Add a **Send Email** node or any other action.
5. Enable the workflow.
6. The backend webhook will POST to `https://n8n.example.com/daily-task-summary` with query parameters `workflow_id`, `request_id`, `user_id`, `reason`.

## Security Measures

- **Allowlist-only**: Only workflows listed in `N8N_WORKFLOWS_JSON` can be triggered. Any other workflow ID returns an error.
- **User ownership**: Every approval action enforces `user_id` match; a user cannot approve another user's request.
- **Payload integrity**: Canonical payload hash (`compute_canonical_payload_hash`) is verified before execution; any modification detected raises `PayloadTamperedError`.
- **No arbitrary URLs**: The backend does not accept webhook URLs from models or frontend; all URLs are derived from the configured `N8N_BASE_URL` + allowed `webhook_path`.
- **Timeout & error handling**: Timeouts return `UNKNOWN` (no retry); connection errors return `FAILED`. No automatic retries on ambiguous timeouts.
- **Rate limiting**: Per-endpoint SlowAPI limits (default 20/min for Gmail-related, 15/min for agent chat, etc.).
- **Production hardening**: `SECRET_KEY` must be ≥32 chars; CORS origins strictly validated; HTTPS required for `N8N_BASE_URL`.

## Troubleshooting

| Symptom | Likely Cause | Fix |
|---|---|---|
| `ValueError: N8N_BASE_URL must be set` | `N8N_BASE_URL` not in `.env` | Add it |
| `ValueError: N8N_WORKFLOWS_JSON is invalid JSON` | Malformed JSON in `N8N_WORKFLOWS_JSON` | Fix JSON syntax |
| `ValueError: must start with http:// or https://` | `N8N_BASE_URL` scheme invalid | Use `https://` or `http://` (localhost) |
| `ValueError: must use https:// in production` | Production mode + `http://` base | Use `https://` or set `N8N_BASE_URL=http://localhost:5678` (localhost exempt) |
| `404: Unknown workflow` | Workflow ID not in `N8N_WORKFLOWS_JSON` | Add it to the allowlist |
| `404: Workflow disabled` | Workflow has `enabled: false` in allowlist | Set `enabled: true` or remove the `enabled` flag |
| `PayloadTamperedError` | Proposed payload hash doesn't match stored hash | Ensure payload matches the original proposal; no modifications between creation and approval |
| `UNKNOWN` status | Webhook timeout | Increase `N8N_REQUEST_TIMEOUT_SECONDS` or check n8n connectivity |
| `FAILED: Unable to connect` | n8n instance unreachable or auth mismatch | Verify `N8N_BASE_URL`, `N8N_WEBHOOK_AUTH_HEADER`/`N8N_WEBHOOK_AUTH_VALUE`, and n8n reachability |

## Safe Demonstration Example

The **Daily Task Summary** workflow is the safe demonstration example included in the integration:

1. An n8n workflow with webhook path `daily-task-summary` summaries outstanding tasks.
2. The agent can request the workflow via the approval system — a human must approve before the webhook fires.
3. The workflow should **not** expose any sensitive credentials or perform irreversible actions without explicit approval.
4. This example is intentionally limited to summary-generation and is the recommended way to validate the integration end-to-end.

### n8n Email Automation Workflow

For sending emails through n8n, import the included workflow JSON file (`N8N_EMAIL_WORKFLOW.json`) into your n8n instance. This workflow:

1. **Webhook trigger** — receives the webhook POST from the Chief of Staff backend containing email details (`recipient`, `subject`, `body`) in the `input` field.
2. **Extract Email Fields** node — reads the recipient, subject, and body from the webhook payload, supporting both top-level and `input`-based fields.
3. **Send Email** node (Google Gmail) — sends the email using the n8n-configured Gmail OAuth2 credentials. The email is sent from the n8n-configured Gmail address.
4. **Set Result** node — records the execution status (`COMPLETED` or `FAILED`), message ID, and thread ID from the Gmail API response.
5. **Error Handler** — captures any sending failures and transitions the status to `FAILED`.

**Importing the workflow:**

1. In your n8n instance, go to **Workflows → Import** and upload `docs/N8N_EMAIL_WORKFLOW.json`.
2. The workflow will appear named "AI Chief of Staff - Send Email" with all nodes positioned and connected.
3. **Configure the Google Gmail node**: Click the "Send Email" node and set up OAuth2 credentials. You must first complete the n8n OAuth2 flow for a Gmail account (in n8n, go to **Credentials → OAuth2 → Gmail** and follow the authorization flow). This n8n Gmail account will be the sender of all emails triggered through this workflow.
4. **Set the webhook URL**: The webhook path is `email-trigger`. The full webhook URL is:
   ```
   {N8N_BASE_URL}/webhook/email-trigger?workflow_id={workflow_id}&request_id={request_id}&user_id={user_id}&reason={reason}
   ```
   This URL is constructed by the backend's `_build_webhook_url` method when the `daily_task_summary` (or other allowlisted) workflow is triggered.
5. **Enable the workflow**: Turn the workflow on in n8n.

**How it works end-to-end:**

1. User (or agent) calls `POST /api/v1/automations/workflows/daily_task_summary/request` with `input` containing `{"recipient": "user@example.com", "subject": "Daily Summary", "body": "..."}` and a `reason`.
2. Backend creates a `PENDING` approval request (`TRIGGER_N8N_WORKFLOW` action type).
3. User approves the request via the UI or `POST /api/v1/approvals/{id}/approve`.
4. Backend calls `n8n_service.trigger_workflow()`, which sends a POST webhook to the n8n instance.
5. n8n workflow receives the webhook, extracts the email fields, and sends the email via the Gmail node.
6. On success, the workflow returns `execution_status: COMPLETED` and the message ID.
7. Backend normalizes the result and transitions the approval to `EXECUTED`.
8. On failure (e.g., invalid recipient, Gmail send error), the workflow returns `execution_status: FAILED` with an error message.
9. Backend transitions the approval to `FAILED` and records the error.

**Important notes:**

- Emails sent through this n8n pathway are **separate from** the direct `SEND_EMAIL` pathway (`_handle_send_email` → `GmailService.send_email()`). They use different `action_type` values and different approval records, so they cannot accidentally send the same email twice.
- The n8n Gmail node uses the OAuth2 credentials configured in n8n. All emails sent through this workflow come from that n8n-configured Gmail address, not from individual user accounts.
- The canonical payload hash (`compute_canonical_payload_hash`) is still verified before execution, preventing tampering.
- The workflow allowlist (`N8N_WORKFLOWS_JSON`) still applies — only workflows listed can be triggered.
- The human-in-the-loop approval is preserved at every step.
