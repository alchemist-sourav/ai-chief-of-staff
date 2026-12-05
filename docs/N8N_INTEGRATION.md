# n8n Integration — Scheduled Gmail Intelligence

> Product source of truth: [Email Intelligence Product Charter](EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md).

## Purpose
n8n Cloud is the scheduler/coordinator for automatic Gmail analysis. It triggers synchronization and reports outcomes. It is not the Gmail client, classifier, drafting service, or sender.

## Target workflow
```text
Schedule Trigger
  → authenticated HTTP request to FastAPI
  → FastAPI selects eligible Gmail-connected users
  → per-user GmailService incremental sync
  → AI classification, Needs Reply detection, summaries and actions
  → persist results and return aggregate status
```

## Responsibility boundaries
- **n8n:** schedule, authenticated FastAPI call, bounded safe retries, minimal execution metadata. No Gmail access, no user OAuth tokens, no full email bodies.
- **FastAPI:** authenticate n8n, select users with Gmail connected and analysis enabled, fetch each user's mail through their own encrypted OAuth credentials, sync/deduplicate/analyze/persist, report per-user outcomes. Never trust arbitrary user IDs supplied by n8n.
- **GmailService:** reads and sends only through the individual user's Gmail OAuth grant. Never substitute an n8n-owned shared Gmail account.
- **AI service:** classify Important / Normal / Spam / Suspicious; independently detect reply requirement; summarize; extract actions/deadlines; draft replies. Email content is untrusted and cannot authorize tools or actions.
- **ApprovalService:** mandatory send gate. Approval binds to exact user, recipient, subject and body. Edits after approval require fresh approval. Enforce ownership and duplicate-send prevention.

## Endpoint and authentication contract
The exact endpoint, header, request/response schema and retry policy must be taken from current FastAPI source. Do not invent a route or secret name. The endpoint must accept a service-authenticated trigger without a caller-selected user ID, select eligible users itself, support idempotency, return run ID and aggregate counts, distinguish success/partial success/failure, and avoid returning email bodies or credentials.

## Incremental synchronization
- Use Gmail history IDs/cursors where supported by existing code.
- Persist per-user cursor and last-sync status; enforce uniqueness on (user_id, gmail_message_id).
- Handle pagination, rate limits, transient failures, expired cursors with bounded full-sync fallback, and partial per-user failures.
- HTTP 2xx alone is not application success; inspect response body.
- Retries must be bounded and idempotent.

Scheduled polling is sufficient for MVP. Gmail Pub/Sub is deferred.

## Migration from legacy Daily Email workflow
The legacy workflow described in prior docs contains Webhook → field mapping → validation → Send Email (Google Gmail node). That node uses an n8n-configured credential and sends from that account, not each AI Chief of Staff user's account. It conflicts with personal Gmail architecture.

1. Export and back up the live n8n Cloud workflow JSON.
2. Preserve the original workflow and execution history.
3. Inspect actual nodes, expressions, webhook path, authentication and response behavior.
4. Replace its role with Schedule Trigger → authenticated FastAPI sync request, or create a new workflow and disable the legacy one only after verification.
5. New triage workflow must not contain a Gmail node or shared Gmail credential.
6. Configure actual backend URL and service authentication using secrets.
7. Test with a safe connected account; verify backend user selection, classification, partial failures and idempotency.
8. Enable only after backend endpoint and live configuration are verified.

Do not delete the legacy workflow or execution history until replacement is verified and cleanup is explicitly approved.

## Verification checklist
- [ ] Live workflow exported as backup.
- [ ] Schedule trigger configured.
- [ ] HTTP Request uses endpoint implemented in FastAPI.
- [ ] Service authentication enabled; no secrets in exported JSON/source.
- [ ] No shared Gmail node/credential used for inbox access or sending.
- [ ] FastAPI selects eligible users itself.
- [ ] Incremental sync and duplicate prevention verified.
- [ ] Partial failures and application-level status handled accurately.
- [ ] Retry is bounded and idempotent.
- [ ] Live n8n Cloud execution verified.
- [ ] Sending remains behind explicit ApprovalService approval and uses user's Gmail.

## Generic automation subsystem
The generic natural-language n8n workflow proposal/trigger feature (the TRIGGER_N8N_WORKFLOW approval action, the /automations/generate-proposal and /automations/workflows/{id}/request endpoints, and the chat/automations trigger UI) was retired during the architecture restoration phase. The /automations API now exposes read-only status, workflow catalogue and execution history only.