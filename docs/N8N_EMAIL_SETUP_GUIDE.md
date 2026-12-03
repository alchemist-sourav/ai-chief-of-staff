# n8n Email Automation Setup Guide

This guide explains how to deploy and configure the n8n email automation workflow for the AI Chief of Staff integration.

## Prerequisites

- n8n instance running (see [n8n installation docs](https://n8n.io) for binary or Docker options)
- A Gmail account authorized in n8n via OAuth2 (see "Gmail Credential Setup" below)
- Backend configured with n8n integration enabled (see `N8N_INTEGRATION.md`)
- Backend environment variables set (`N8N_ENABLED`, `N8N_BASE_URL`, `N8N_WORKFLOWS_JSON`)

## Step 1: Import the Workflow JSON

1. In your n8n instance, navigate to **Workflows → Import**.
2. Click **Choose File** and select `docs/N8N_EMAIL_WORKFLOW.json` from the AI Chief of Staff repository.
3. Click **Import**. The workflow "AI Chief of Staff - Send Email" will appear in your workflow list.
4. Turn the workflow **on** (toggle the switch at the top right).

## Step 2: Configure Google Gmail Credentials

The workflow uses n8n's Google Gmail node to send emails. This node requires OAuth2 credentials:

1. In n8n, go to **Credentials → OAuth2 → Gmail** (or **Add new credential → Gmail**).
2. Click **Connect Account** and follow the Google OAuth2 consent flow.
   - You'll be asked to select the Gmail account and grant permissions (`gmail.send`, `gmail.readonly`).
   - After authorization, n8n will store the refresh token and can send emails on behalf of that account.
3. Select the newly created credential in the "Send Email" node of the imported workflow.
4. **Verify**: Send a test message from the n8n workflow editor (the workflow's "Webhook" node can be triggered with a test payload from the editor).

**Important**: The email will be sent from the Gmail account you authorized in step 2. All emails triggered through this workflow will come from that address. This is a n8n-level limitation — the Chief of Staff backend does not per-user configure the Gmail sender; it's set at the n8n credential level.

## Step 3: Configure the Webhook URL

The workflow's Webhook node listens for POST requests at the path `email-trigger`. The full URL is constructed by the backend:

```
{BASE_URL}/webhook/email-trigger?workflow_id={workflow_id}&request_id={request_id}&user_id={user_id}&reason={reason}
```

Where:
- `BASE_URL` is your n8n instance URL (e.g., `https://n8n.yourdomain.com` or `http://localhost:5678`)
- The query parameters are added by the Chief of Staff backend when triggering the workflow

**No manual URL configuration is needed in n8n** — the workflow's Webhook node automatically receives whatever path it's deployed at (`email-trigger`). The backend constructs the full URL with the query parameters.

**To test the webhook manually** (e.g., with curl):

```bash
curl -X POST https://n8n.yourdomain.com/webhook/email-trigger \
  -H "Content-Type: application/json" \
  -d '{
        "event": "ai_chief_of_staff.workflow.trigger",
        "workflow": {"id": "daily_email"},
        "input": {"recipient": "user@example.com", "subject": "Test", "body": "Hello world"},
        "metadata": {"source": "ai_chief_of_staff", "approval_required": true},
        "request_id": "test-rec-001",
        "user_id": "user-123",
        "reason": "Test email trigger"
      }'
```

You should see the n8n workflow execute, and the "Send Email" node should attempt to send the email using the configured Gmail credentials.

## Step 4: Backend Environment Configuration

Ensure your `backend/.env` has the n8n integration enabled:

```
N8N_ENABLED=true
N8N_BASE_URL=https://n8n.yourdomain.com  # or http://localhost:5678 for dev
N8N_WEBHOOK_AUTH_HEADER=Authorization
N8N_WEBHOOK_AUTH_VALUE=Bearer your-secret-token
N8N_REQUEST_TIMEOUT_SECONDS=30
N8N_MAX_RESPONSE_BYTES=1048576
N8N_WORKFLOWS_JSON={"daily_email":{"name":"Daily Email","description":"Sends a daily email summary","webhook_path":"email-trigger","enabled":true}}
```

- `N8N_BASE_URL` must match your n8n instance URL.
- `N8N_WORKFLOWS_JSON` must include `daily_email` (or your chosen workflow identifier) with `webhook_path: "email-trigger"`.
- The `webhook_path` must match the n8n workflow's webhook path (`email-trigger`) exactly.

## Step 5: End-to-End Test Flow

### 1. Create approval request

```bash
curl -X POST https://localhost:8000/api/v1/automations/workflows/daily_email/request \
  -H "Authorization: Bearer your-jwt-token" \
  -H "Content-Type: application/json" \
  -d '{
        "input": {"recipient": "user@example.com", "subject": "Daily Summary", "body": "Summary of your tasks for today."},
        "reason": "Daily task summary"
      }'
```

Expected response: `{ "workflow_id": "daily_email", "workflow_name": "Daily Email", "status": "PENDING", "approval_id": "..." }`

### 2. Approve the request

```bash
curl -X POST https://localhost:8000/api/v1/approvals/{approval_id}/approve \
  -H "Authorization: Bearer your-jwt-token"
```

Expected: Approval transitions to `APPROVED`, then backend executes the webhook.

### 3. n8n workflow executes

The n8n workflow receives the webhook, sends the email via Gmail, and returns a result. The backend normalizes the result and transitions the approval to `EXECUTED` or `FAILED`.

### 4. Check the result

```bash
curl -X GET https://localhost:8000/api/v1/automations/history \
  -H "Authorization: Bearer your-jwt-token"
```

You should see the execution record with the appropriate status and the message ID from Gmail.

## Step 6: Security Checklist

- [ ] n8n Gmail credentials are set up and the authorized Gmail account is trusted.
- [ ] `N8N_WORKFLOWS_JSON` only includes workflows that are safe to trigger (the `daily_email` workflow only sends email, no arbitrary actions).
- [ ] `N8N_BASE_URL` uses `https://` in production; `http://localhost` is exempt for development.
- [ ] The n8n workflow's webhook path (`email-trigger`) is not guessable or accessible without going through the approval system.
- [ ] Cross-user approval isolation is enforced (a user cannot approve another user's request).
- [ ] Canonical payload hash verification is active (default behavior; cannot be disabled).

## Troubleshooting

| Issue | Likely Cause | Fix |
|---|---|---|
| `UNKNOWN` status after approval | Webhook timeout | Increase `N8N_REQUEST_TIMEOUT_SECONDS`; check n8n connectivity |
| `FAILED: Unable to connect` | n8n unreachable or auth mismatch | Verify `N8N_BASE_URL`, `N8N_WEBHOOK_AUTH_HEADER`/`VALUE`, and n8n reachability |
| Email sent from unexpected address | n8n Gmail credentials configured to a different account | Reconfigure the Google Gmail credential in n8n to the desired sending account |
| `PayloadTamperedError` | Payload modified between approval creation and execution | Ensure no modifications to the proposed payload between steps 1 and 4 |
| Workflow not appearing in catalogue | `webhook_path` in `N8N_WORKFLOWS_JSON` doesn't match n8n workflow path | Set `webhook_path: "email-trigger"` in the allowlist JSON |

## Frequently Asked Questions

**Q: Can I use per-user Gmail accounts instead of a shared n8n Gmail account?**
A: Not directly with the current n8n Google Gmail node design. The node uses credentials configured at the n8n level. Per-user Gmail sending would require the backend (Chief of Staff) to send the email via `GmailService`, which is the existing direct `SEND_EMAIL` pathway. This n8n workflow pathway uses the n8n-configured Gmail account.

**Q: Can I customize the email sending behavior (e.g., attachments, priority)?**
A: The current workflow supports plain text and HTML body text. For attachments or other MIME features, you would need to extend the n8n workflow's "Send Email" node configuration or use a different n8n node (e.g., an "SMTP" node with appropriate credentials).

**Q: What happens if the n8n Gmail node fails to send the email?** 
A: The workflow's error handler captures the failure, sets `execution_status: FAILED`, and the backend transitions the approval to `FAILED` with the error message from the Gmail API.

**Q: Do I need to configure CORS or auth for the n8n webhook?**
A: The webhook is called internally by the Chief of Staff backend (which sends an auth header if `N8N_WEBHOOK_AUTH_HEADER/VALUE` are configured). If you want to test the webhook with curl or Postman without the auth header, you can set `N8N_WEBHOOK_AUTH_VALUE` to empty or configure the backend to not require auth for development.
