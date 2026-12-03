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

## Manual verification
- [ ] Backup JSON exported.
- [ ] Schedule trigger fires.
- [ ] FastAPI rejects missing/invalid service authentication.
- [ ] FastAPI selects eligible users itself.
- [ ] A test user's new email is fetched and analyzed.
- [ ] Repeated run does not duplicate email or analysis.
- [ ] User data remains isolated.
- [ ] Partial failure is reported accurately.
- [ ] n8n receives no OAuth tokens or full email bodies.
- [ ] Suggested reply appears in dashboard.
- [ ] Sending requires explicit approval and uses connected user's Gmail.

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