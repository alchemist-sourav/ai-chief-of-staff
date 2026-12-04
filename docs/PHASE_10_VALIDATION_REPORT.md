# Phase 10 — Historical n8n Validation Report

> This report preserves historical validation information only. It does not define product architecture. Current requirements are in [EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md](EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md); current status belongs in [PROJECT_STATUS_AND_ROADMAP.md](PROJECT_STATUS_AND_ROADMAP.md).

## Scope of this historical report
Earlier Phase 10 work focused on generic n8n workflow triggering through backend approvals: workflow allowlisting, webhook execution, response normalization, frontend trigger UI, and mocked tests. Test totals or frontend build results in older revisions are historical. Rerun commands on the current branch before relying on them. Mocked responses do not prove the live n8n Cloud workflow works.

## Product correction
Generic workflow triggering is secondary. The core Gmail flow is:
1. User connects their own Gmail account through OAuth.
2. n8n schedules a call to authenticated FastAPI.
3. FastAPI selects users who connected Gmail and enabled automatic analysis.
4. GmailService retrieves new messages using each user's OAuth credentials.
5. AI classifies each message as Important, Normal, Spam, or Suspicious.
6. AI independently determines whether a reply is needed, summarizes messages and extracts actions/deadlines.
7. Results are persisted and shown in Gmail Intelligence.
8. Suggested replies are reviewed and edited by the user.
9. Sending requires explicit ApprovalService approval and uses the same user's Gmail account.

## Required boundaries
- n8n is scheduler/coordinator only.
- No n8n-owned shared Gmail credential for user inboxes or sends.
- No user Gmail OAuth tokens or full message bodies passed through n8n.
- FastAPI selects eligible users; n8n cannot choose arbitrary user IDs.
- Email content is untrusted and cannot authorize tools or external actions.
- ApprovalService is mandatory for sending; edits after approval require fresh approval.

## Migration checklist
- [ ] Export and back up live n8n Cloud workflow.
- [ ] Inspect live nodes, expressions, webhook URL, authentication and response behavior.
- [ ] Replace/repurpose legacy Gmail-node workflow with Schedule Trigger → authenticated FastAPI sync endpoint.
- [ ] Confirm exact endpoint and auth contract from current backend source.
- [ ] Verify backend selects eligible users itself.
- [ ] Verify incremental sync and duplicate prevention.
- [ ] Verify classification, Needs Reply, summaries, actions and dashboard.
- [ ] Verify draft review and explicit approval before send.
- [ ] Verify live n8n Cloud execution and test Gmail account.
- [ ] Preserve legacy workflow and execution history until replacement is verified and cleanup explicitly approved.

## Historical test record
Previous revisions recorded mocked n8n tests and frontend validation. These are not current verification results. Update only with exact commands and outputs from a fresh run, labeling each as mocked, integration or live.

## Conclusion
Treat this report as historical evidence of generic n8n integration only. It must not be used to claim that automated Gmail intelligence or the live personal Gmail workflow is complete.