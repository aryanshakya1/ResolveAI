# ResolveAI — API Reference

All protected endpoints require `Authorization: Bearer <token>` obtained from `POST /api/auth/login`. Raw `X-User-Id` headers are never trusted.

## Authentication
- `POST /api/auth/login` — Body: `{"email": "arjun.pm@collectops.local"}`. Returns `access_token`, `expires_at`, and `user`.
- `POST /api/auth/logout` — Revokes the current token's `jti`.
- `GET /api/auth/me` — Returns the authenticated user profile.

## Dashboard & Cases
- `GET /api/dashboard/overview` — Live DB-computed metrics, distributions, and pending actions.
- `GET /api/cases` / `POST /api/cases` — List (filtered by role isolation for `requester`) or create a case (optionally `run_agent: true`).
- `GET /api/cases/{case_id}` — Case details, working memory, messages, classifications, PRs, PRDs, and audit trail.
- `POST /api/cases/{case_id}/messages` — Append a message and optionally trigger `AgentOrchestrator.run_case_turn`.

## Agent & Execution Traces
- `POST /api/agent/cases/{case_id}/run` — Start an agent run on a case.
- `GET /api/agent/runs` / `GET /api/agent/runs/{run_id}` — Inspect execution runs and `AgentStep` traces.
- `POST /api/agent/runs/{run_id}/cancel` — Set `cancel_requested = True`.

## Investigations, PR Proposals & Escalations
- `GET /api/cases/{case_id}/investigations` — View PR proposals, escalation tickets, and tool evidence.
- `POST /api/investigations/pr-proposals/{proposal_id}/approve` — (`engineer`, `admin`) Approve or reject PR proposal.
- `POST /api/investigations/pr-proposals/{proposal_id}/merge` — (`engineer`, `admin`) Merge approved `fix/case-*` branch into sandbox `main`.

## PRDs, Conflicts & Approvals
- `GET /api/cases/{case_id}/prds` — Fetch PRD versions, comments, decisions, conflicts, and approvals.
- `POST /api/cases/{case_id}/prds` — (`product_manager`, `admin`) Create new PRD version.
- `GET /api/cases/{case_id}/prds/diff?v1=1&v2=2` — Structured section diff.
- `POST /api/cases/{case_id}/prds/{prd_id}/comments` — Add stakeholder comment.
- `POST /api/cases/{case_id}/conflicts/{conflict_id}/resolve` — (`product_manager`, `admin`) Resolve conflict; strictly blocked (`403`/`400`) if resolution violates `RULE-PRIV-PII`.
- `POST /api/approvals/{approval_id}/decide` — Role-checked approval/rejection.

## Knowledge Base, Rules & Feedback
- `GET /api/knowledge?q=...&kind=...&status=...` — FTS5 + BM25 search and metadata filter; always returns active `org_rules`.
- `POST /api/knowledge` / `PATCH /api/knowledge/{item_id}` — (`product_manager`, `engineer`, `admin`) Create/update/supersede/archive KB items.
- `GET /api/knowledge/rules` / `POST /api/knowledge/rules` / `PATCH /api/knowledge/rules/{rule_id}` — Mandatory rule listing (`POST`/`PATCH` are `admin`-only).
- `POST /api/knowledge/feedback` — Persist `FeedbackEvent` and create `human_correction` KB item on `is_correct=false`.

## Ownership, Follow-ups & Post-Delivery Validation
- `GET /api/ownership/overview` — Cases, overdue flags, tickets, follow-up jobs, and user notifications.
- `POST /api/cases/{case_id}/assign` — (`product_manager`, `engineer`, `admin`) Assign owner.
- `PATCH /api/ownership/tickets/{ticket_id}` — Update ticket status/blocker (auto-schedules `check_blocker` when `blocked`).
- `POST /api/ownership/followups` — Schedule follow-up job (with duplicate pending prevention).
- `POST /api/ownership/scheduler/run` — Manually run due follow-up jobs.
- `POST /api/ownership/notifications/{notif_id}/read` — Mark notification read.
- `POST /api/cases/{case_id}/validate-delivery` — Confirm fix (`closed`) or reopen (`reopened`) preserving history.

## Demo Lab & Evaluations
- `GET /api/demo/scenarios` — List all 5 mandatory scenarios and latest case state.
- `POST /api/demo/scenarios/{scenario_id}/reset` — Reset CollectOps sandbox to `baseline`.
- `POST /api/demo/scenarios/{scenario_id}/run` — Execute scenario through `AgentOrchestrator`.
- `POST /api/evaluations/run` — (`product_manager`, `engineer`, `admin`) Execute 20-case evaluation suite.
- `GET /api/evaluations/results` — Retrieve latest `EvalRun`, metrics summary, and 20 `EvalResult` rows.
