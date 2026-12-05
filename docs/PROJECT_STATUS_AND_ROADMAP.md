# AI Chief of Staff — Project Status and Roadmap

> Product requirements: [EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md](EMAIL_INTELLIGENCE_PRODUCT_CHARTER.md). This roadmap is not proof of implementation; status must be updated from current source and actual verification.

## Product priority
1. Per-user Gmail OAuth.
2. Automatic incremental email synchronization.
3. AI classification: Important / Normal / Spam / Suspicious.
4. Independent Needs Reply detection.
5. Summaries, action items and deadlines.
6. Suggested reply drafts.
7. Explicit approval before sending through the same user's Gmail.
8. n8n scheduled orchestration calling FastAPI.

Generic natural-language n8n workflow triggering was removed; only read-only automation status/history remains. Gmail intelligence is unaffected.

## Status policy
- **Verified implemented:** source exists and relevant tests/runtime checks were actually run.
- **Implemented, mocked tests only:** tests pass with external services mocked; live integration is unverified.
- **Partially implemented:** some behavior exists but acceptance criteria are incomplete.
- **Not implemented:** no supporting implementation found.
- **Not verified:** evidence is insufficient.

Never copy historical test totals into a current status report without rerunning commands and recording actual output.

## Feature evidence required
| Capability | Required evidence |
|---|---|
| Gmail OAuth | Per-user connect/callback/status/disconnect, encrypted token persistence; live OAuth reported separately |
| Gmail read | GmailService retrieves messages through owning user's credentials |
| Email persistence | User-scoped records, unique Gmail message IDs, safe content handling |
| Incremental sync | Cursor/history tracking, pagination, duplicate prevention, expired-cursor fallback |
| Classification | Validated AI output for all four categories with confidence and rationale |
| Needs Reply | Independent yes/no/uncertain decision and explanation |
| Summaries/actions | Faithful summary and action/deadline extraction with uncertainty handling |
| Suggested replies | Thread-aware draft generation, persisted and editable |
| Approval-gated send | Exact payload approval, ownership, changed-payload invalidation, GmailService send |
| n8n scheduler | Authenticated trigger, backend-selected eligible users, idempotency, partial-failure reporting |
| Gmail Intelligence UI | Four category views, Needs Reply view, detail, sync state, draft review |
| Security | Prompt-injection tests, user isolation, no credentials or full bodies sent to n8n |

## Prioritized MVP roadmap
### P0 — Core email vertical slice
- [ ] Audit current branch and preserve existing working features.
- [ ] Verify per-user Gmail OAuth and encrypted token storage.
- [ ] Implement/verify incremental sync and duplicate prevention.
- [ ] Implement structured four-way AI classification.
- [ ] Implement independent Needs Reply detection.
- [ ] Implement summaries and action/deadline extraction.
- [ ] Persist analysis and sync state.
- [ ] Build Gmail Intelligence dashboard and email detail.
- [ ] Generate and edit suggested replies.
- [ ] Enforce explicit ApprovalService approval before sending.
- [ ] Verify sending uses the same user's Gmail OAuth connection.

### P0 — n8n orchestration
- [ ] Export and back up live n8n Cloud workflow.
- [ ] Replace/repurpose legacy Gmail-node workflow with Schedule Trigger → authenticated FastAPI request.
- [ ] Ensure FastAPI selects eligible users; n8n does not pass arbitrary user IDs.
- [ ] Verify idempotency, bounded retries, partial failure and application-level status.
- [ ] Run a live n8n Cloud execution.

### P1 — Reliability and hardening
- [ ] Prompt-injection and malformed LLM-output tests.
- [ ] Gmail rate-limit and expired-cursor recovery.
- [ ] Safe HTML rendering and sensitive-data logging review.
- [ ] Performance baseline and measured improvements.
- [ ] Deployment and operations documentation.

### Deferred until core flow works
- Gmail Pub/Sub push notifications.
- Advanced autonomous email actions.
- Automatic archive/delete/label behavior.
- Calendar integration and unrelated workflow-builder expansion.

## Verification record
For each run, record date, branch/commit, exact command, actual result/test count, mocked vs integration vs live status, and remaining blockers. No completion claims are made without fresh evidence.