# Homingo Hackathon Evaluation — Remediation Audit

Repository: `alchemist-sourav/ai-chief-of-staff`
Target branch: `main`
Working branch: `fix/homingo-evaluation-remediation`
Audit basis: source inspection of the repository's current default-branch snapshot and the Homingo evaluation feedback supplied by the project owner.

## Executive summary

The project already contains meaningful Gmail OAuth, approval-state, send-recovery, and regression-test infrastructure. The evaluation findings do not justify a rewrite. The primary problem is that the intended human-in-the-loop contract is not enforced consistently across every entry point, and some capabilities are not wired into the chat tool registry.

## Confirmed findings

### P0 — Approval and execution are coupled in the generic approval endpoint

Evidence:
- `backend/app/api/v1/approvals.py`: `POST /approvals/{approval_id}/approve` is implemented by `approve_and_execute_approval`. It transitions PENDING -> APPROVED and then immediately calls `ApprovalService.execute_approved_action()`.
- `frontend/src/app/(dashboard)/approvals/page.tsx`: the approval action calls `api.approveApproval()` and displays “Action approved and executed”.
- `frontend/src/lib/api.ts`: `approveApproval()` posts to the combined endpoint.
- `backend/app/services/approval_service.py`: the `SEND_EMAIL` handler calls GmailService.send_email().

Impact: approving a SEND_EMAIL approval from the general approvals UI executes the send. This contradicts a strict approve-then-separately-send interaction.

Required remediation:
1. Separate state transition from side-effect execution.
2. Make approval endpoints incapable of sending email.
3. Require a distinct explicit send command for an approved draft.
4. Keep ownership, payload-hash verification, audit history, and state locking.
5. Update the approvals UI labels and actions so they accurately describe what will happen.

### P0 — Reply thread metadata is accepted but dropped before Gmail send

Evidence:
- `backend/app/services/tools/draft_email_tool.py`: `DraftEmailArgs` accepts `thread_id`; the draft record and approval payload retain it.
- `backend/app/services/approval_service.py`: `_handle_send_email` extracts recipient, subject, body, and body_html, but does not forward a thread ID or original message headers to GmailService.
- `backend/app/services/gmail_service.py`: `send_email()` and `_create_message()` do not accept a thread ID, and the MIME message builder only sets To, From, and Subject.

Impact: a generated reply can be sent as a new message rather than a proper reply in the original Gmail conversation.

Required remediation:
1. Persist/retrieve the original Gmail thread ID and RFC 5322 Message-ID / References metadata.
2. Build In-Reply-To and References headers for replies.
3. Include Gmail API `threadId` in the messages.send request body.
4. Preserve subject reply semantics and test both reply and new-message paths.

### P1 — Chat tool registry has no Gmail inbox-search tool

Evidence:
- `backend/app/services/tools/registry.py`: the default registry registers task, memory, external-action, and draft-email tools; no Gmail search/list/read tool is registered.
- Gmail REST endpoints exist, but REST endpoint availability does not automatically expose those capabilities to the agent's tool loop.

Impact: the chat agent cannot independently search the connected user's inbox as a tool.

Required remediation:
1. Add a user-scoped Gmail search tool to the registry.
2. Support query, sender, subject, date range, and relevant Gmail search operators.
3. Return compact metadata/snippets by default; fetch full bodies only when needed.
4. Enforce authenticated user ownership and bounded result limits.
5. Add tool-loop tests for search, no-results, malformed query, and provider errors.

### P1 — Draft-generation failures silently become canned replies

Evidence:
- `backend/app/services/gmail_intelligence.py`: `generate_draft()` catches every exception and returns a generic “Thank you for your email...” template.

Impact: the UI can present a generic fallback as though it were an AI-generated response. This is misleading and could be sent without reflecting the original email.

Required remediation:
1. Propagate a typed generation failure or return an explicit structured failure.
2. Do not create an approvable draft when generation failed.
3. Show a clear retryable error in the UI.
4. Log a correlation ID and safe error category, never the email body or raw provider payload.

### P1 — Email body can enter URL/access logs through a legacy query-parameter endpoint

Evidence:
- `backend/app/api/v1/auth.py` exposes a legacy email-send path with `subject`, `body`, and `body_html` declared as query parameters.

Impact: query strings can be captured by reverse-proxy, server, monitoring, and access logs.

Required remediation:
1. Move message content to a POST request body.
2. Remove or deprecate the query-parameter send path.
3. Ensure request/access logging redacts authorization data and never records email bodies or full query strings for sensitive routes.
4. Add tests for the new request contract and safe logging behavior.

### P1 — Duplicate-send risk requires end-to-end verification

Existing code includes approval state checks, draft status handling, send recovery, and tests covering duplicate-send scenarios. However, the evaluator still observed possible duplicate sends.

Required remediation:
1. Trace every path that can call Gmail messages.send.
2. Ensure a single durable send claim is acquired atomically before provider execution.
3. Use a persisted idempotency key / unique send-attempt record per draft or approval.
4. Treat network timeouts and ambiguous Gmail outcomes as unknown; never auto-retry.
5. Add concurrent-request tests against the actual database constraints and every public send endpoint.
6. Confirm the frontend disables duplicate clicks, while treating backend idempotency as the real protection.

## Remediation order

1. Approval/send separation (P0).
2. Thread-preserving reply delivery (P0).
3. Gmail inbox search in the agent tool registry (P1).
4. Explicit draft-generation failure handling (P1).
5. Sensitive query/body logging remediation (P1).
6. Duplicate-send path audit and concurrency hardening (P1).
7. Full regression, integration, and security verification.

## Acceptance criteria

- Approving an email draft never calls Gmail messages.send.
- Only a separate explicit Send action can initiate delivery.
- A second or concurrent send attempt cannot create a second Gmail message.
- A reply remains in the intended Gmail thread and includes valid reply headers.
- The chat agent can search only the authenticated user's Gmail data.
- Failed draft generation is visibly a failure and cannot be approved or sent.
- Email bodies, OAuth tokens, and authorization headers do not appear in application or access logs.
- Existing auth, OAuth, ownership, approval, recovery, and Gmail tests continue to pass.

## Important implementation constraint

Do not weaken or remove the existing encrypted per-user OAuth model, ownership checks, payload-integrity checks, approval audit trail, or ambiguous-send recovery behavior while implementing these fixes.
