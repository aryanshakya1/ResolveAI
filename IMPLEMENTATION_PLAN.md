# ResolveAI — 24-Hour Implementation & Demonstration Plan

**Strict Deadline**: **24 Hours** (replaces the earlier 7-day plan).  
**Core Priority**: A working, reliable, end-to-end **Autonomous AI Product & Engineering Agent** that demonstrates all 5 mandatory scenarios, dynamic tool calling, persistent state, human-in-the-loop governance, auditability, and a 20-case evaluation suite—without overengineering or bloated UI.

---

## 1. Real vs. Simulated Boundary (Honest Scope)

To deliver maximum reliability in 24 hours, real AI/engineering mechanics are separated cleanly from simulated external enterprise integrations:

| Component | Implementation Mode | Details |
| :--- | :--- | :--- |
| **AI Agent & Tool Calling** | **REAL** | Live LLM calls (OpenAI / Gemini) with Pydantic-validated tool calling, working memory, and dynamic mode switching |
| **Databases & State** | **REAL** | Persistent SQLite WAL databases (`resolveai.db` + `collectops.db`) with append-only audit logs |
| **Bug Investigation & Patching** | **REAL** | Live inspection of `sandbox_app/` source files, JSON logs, read-only SQL queries, real Git `fix/*` branches, unified diffs, and real `pytest` execution |
| **PRD, Decision Ledger & Conflicts** | **REAL** | Versioned PRDs, atomic `requirement_decisions`, deterministic conflict detection, and HITL gating |
| **Evaluation Framework** | **REAL** | 20-case automated evaluation suite measuring classification, grounding, conflict preservation, safety, latency, and cost |
| **Auth / RBAC** | **REAL Signed Tokens + RBAC** | `POST /api/auth/login` issues HMAC-SHA256 signed Bearer session tokens for seeded role accounts (`requester`, `product_manager`, `engineer`, `admin`); RBAC strictly enforced in API & Tool Gateway |
| **GitHub PRs & CI** | **SIMULATED External Host** | Uses real local Git branches + diffs + `pytest` inside `sandbox_app/`, managed through ResolveAI's `pr_proposals` approval flow instead of GitHub.com API |
| **WhatsApp / Slack / Email Nudges** | **SIMULATED Transport** | Outbound messages and follow-up nudges are written to `whatsapp_logs` and `notifications` tables rather than live Twilio/Meta/Slack webhooks |
| **Background Scheduler** | **LIGHTWEIGHT In-Process** | Asyncio loop inside FastAPI polling `followup_jobs` every 15s, plus a manual "Run Due Jobs" button for deterministic live demos |

---

## 2. Minimal, Modular Repository Structure

```text
ResolveAI/
├── ARCHITECTURE.md
├── DATABASE.md
├── DECISIONS.md
├── IMPLEMENTATION_PLAN.md
├── README.md                        # Setup, architecture, real vs simulated, limitations
├── backend/
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py                  # FastAPI app + mounted CollectOps router + background loop
│   │   ├── config.py                # Env settings, model tier config, step/token caps
│   │   ├── db/
│   │   │   ├── session.py           # SQLAlchemy engine (SQLite WAL + FK)
│   │   │   ├── models.py            # Core ORM tables
│   │   │   └── seed.py              # Demo users, org rules, historical PRDs/bugs
│   │   ├── auth/
│   │   │   └── rbac.py              # Role auth dependency + tool permission matrix
│   │   ├── llm/
│   │   │   └── client.py            # Thin OpenAI/Gemini adapter + retry/fallback + cost tracking
│   │   ├── agent/
│   │   │   ├── orchestrator.py      # Policy-driven ReAct loop + run/step logging
│   │   │   ├── profiles.py          # Declarative mode prompts & tool allowlists
│   │   │   ├── context.py           # Working memory + thread context loader
│   │   │   ├── tool_registry.py     # Typed schemas + RBAC + safety guardrails
│   │   │   └── tools.py             # All agent tools (sandbox, PM, knowledge, ops)
│   │   ├── services/
│   │   │   ├── knowledge.py         # SQLite FTS5 + tag search + human feedback updates
│   │   │   ├── prd_engine.py        # PRD versioning, Decision Ledger, Conflict detection
│   │   │   ├── approvals.py         # HITL gates (PR merge, PRD approve, conflict resolve)
│   │   │   └── followups.py         # Follow-up scheduler + post-delivery validation/reopen
│   │   └── api/                     # Routers: auth, cases, approvals, knowledge, sandbox, evals
│   └── tests/                       # Core guardrail & API unit tests
├── sandbox_app/                     # "CollectOps" target codebase (initialized Git repo)
│   ├── .git/                        # Local git repo for fix/* branches & diffs
│   ├── collectops/
│   │   ├── db.py                    # CollectOps SQLite DB + deterministic seed/reset
│   │   ├── services/
│   │   │   ├── dashboard.py         # Scenario 1 seeded bug (UTC vs IST + settlement filter)
│   │   │   ├── dialer.py            # Scenario 3 compliance window + Scenario 2 ACW metrics
│   │   │   ├── whatsapp.py          # Scenario 5 tricky bug (invariant test failure)
│   │   │   └── reports.py           # Export logic (supports Scenario 4 PII context)
│   │   └── router.py                # Mounted under /sandbox-api in FastAPI
│   └── tests/
│       ├── test_dashboard.py
│       ├── test_dialer.py
│       └── test_whatsapp.py
├── frontend/                        # React + TypeScript + Vite + Tailwind SPA
│   ├── package.json
│   └── src/
│       ├── pages/
│       │   ├── CaseConsole.tsx      # Case list + Chat + Live Dossier (Memory, Logs, Diffs, PRD)
│       │   ├── ApprovalsInbox.tsx   # Pending PRs, PRDs, and side-by-side Conflict Resolver
│       │   ├── SandboxMonitor.tsx   # CollectOps live dashboard, logs, config & Reset button
│       │   ├── KnowledgeRules.tsx   # KB search, Org Rules, Human Feedback corrections
│       │   └── ObservabilityEvals.tsx # Traces, token/cost/latency metrics & Eval Runner
│       └── api.ts
└── evals/
    ├── dataset.json                 # 20 structured evaluation test cases
    ├── runner.py                    # Automated eval runner (deterministic + LLM judge)
    └── judges.py                    # Scoring & grounding checks
```

---

## 3. Revised 24-Hour Schedule (Strict Time-Boxed Execution)

### Hours 0–2: Project Setup, Architecture, Database & Planning
- Finalize `ARCHITECTURE.md`, `DATABASE.md`, `DECISIONS.md`, and `IMPLEMENTATION_PLAN.md` for 24-hour execution.
- Initialize `backend/`, `frontend/`, and `sandbox_app/` skeletons + `backend/requirements.txt` and `frontend/package.json`.
- Implement `backend/app/db/session.py`, `models.py`, and `resolveai.db` initialization (SQLite WAL + FTS5).
- Build and seed `sandbox_app/` (`collectops.db`, JSON logs, `.git` initialized on `main`, intentional Scenario 1/3/5 bugs + `pytest` suite + reset script).
- **Exit Check**: `pytest sandbox_app/tests` runs cleanly; FastAPI `/health` returns `200`.

### Hours 2–5: Frontend Shell, Dashboard, Auth & Request Management
- Implement signed session token authentication (`POST /api/auth/login` issuing HMAC-SHA256 Bearer tokens) with seeded users (`requester`, `product_manager`, `engineer`, `admin`) and `seed.py` (org rules + historical knowledge). No raw `X-User-Id` trust.
- Implement Case & Conversation CRUD endpoints (`POST /api/cases`, `GET /api/cases`, `GET /api/cases/{id}`, `POST /api/cases/{id}/messages` stubbed first, `GET /api/cases/{id}/runs`).
- Build the React + Vite + Tailwind app shell:
  - Top bar with role/user switcher + navigation tabs (`Cases`, `Approvals`, `Sandbox`, `Knowledge & Rules`, `Observability & Evals`).
  - `CaseConsole.tsx` (case list, create-case modal, chat thread, right-hand dossier tabs).
  - `SandboxMonitor.tsx` (live CollectOps dashboard view + Reset Sandbox button).
- **Exit Check**: User can log in under any role, create a case, view live CollectOps dashboard numbers, and persist messages in SQLite.

### Hours 5–9: AI Conversation, Context Management, Classification & Orchestration
- Implement `llm/client.py` (OpenAI / Gemini function calling, `fast` vs `reasoning` model tiering, retry with exponential backoff + fallback, token/cost logging).
- Implement `agent/context.py` (`case_working_memory` read/update + bounded thread history) and `agent/tool_registry.py` (Pydantic schemas, RBAC check, output truncation).
- Implement `agent/orchestrator.py` (ReAct loop up to `max_steps=10`, persistent `agent_runs` & `agent_steps`, `audit_events`) and `agent/profiles.py` (`intake_triage`, `bug_investigator`, `product_manager`, `ownership_lead`).
- Implement `update_case_classification` + `classification_history` versioning and intelligent non-questionnaire intake behavior.
- Wire `POST /api/cases/{id}/messages` to run the live orchestrator and return step traces to the UI.
- **Exit Check**: Ambiguous user messages trigger dynamic follow-up questions without redundancy, maintain working memory across turns, and log classification + telemetry in DB.

### Hours 9–14: Bug Investigation, Sandbox Tools, Patch Generation & Test Execution
- Implement all Sandbox Investigation tools (`read_sandbox_file`, `search_sandbox_code`, `query_sandbox_logs`, `query_sandbox_db` with `?mode=ro` + SQL guard, `call_sandbox_api`).
- Implement Sandbox Remediation tools (`create_sandbox_branch`, `apply_sandbox_patch`, `run_sandbox_tests`, `create_pull_request_proposal`, `escalate_case`).
- Implement bounded test-failure reflection loop (`max_fix_attempts = 2`) so failed test runs feed tracebacks back to the agent to revise assumptions before escalating with an Escalation Dossier.
- Implement strict sandbox guardrails (tool allowlists, execution timeouts, `cwd=sandbox_app/`, path canonicalisation, symlink rejection, parameterized `subprocess.run(..., shell=False)`—never arbitrary LLM-generated shell commands).
- Implement `merge_pr` and `config_change` approval handlers (enforcing that human approvals cannot bypass mandatory compliance/privacy rules) + diff viewer in UI (`ApprovalsInbox.tsx` + Dossier PR tab).
- **Exit Check**: Scenarios **1**, **3**, and **5** execute end-to-end via API/UI with real Git diffs, real `pytest` runs, classification revision, and escalation dossiers.

### Hours 14–17: PRD Generation, Stakeholder Conflicts & Approvals
- Implement `services/prd_engine.py`: structured `prd_versions`, atomic `requirement_decisions` (`DEC-01` etc.), and contradiction detection against `agreed` decisions.
- Implement PM tools (`upsert_prd_draft`, `record_requirement_decision`, `flag_requirement_conflict`, `request_human_approval`, `create_engineering_ticket`).
- Build HITL workflows in `ApprovalsInbox.tsx`: Approve/Reject PRD, Side-by-Side Conflict Resolution (`keep_existing`, `adopt_new`, `compromise`), and Ticket creation upon PRD approval.
- Support multi-stakeholder messages on the same case (e.g., Ops Lead + Compliance Lead in `CaseConsole.tsx` or secondary stakeholder thread).
- **Exit Check**: Scenarios **2** and **4** execute end-to-end; contradictory requirements never overwrite agreed decisions and trigger explicit conflict resolution.

### Hours 17–20: Knowledge Retrieval, Ownership Tracking & All Five Demo Scenarios
- Implement `services/knowledge.py`: SQLite FTS5 + domain tags + active/superseded status + `org_rules` priority injection + `feedback_events` ("Mark AI Decision Incorrect" button in UI creating a `human_correction` knowledge item).
- Implement `services/followups.py`: async background loop + manual trigger endpoint, `followup_jobs`, blocker tracking, stakeholder nudges in `notifications`, `run_delivery_validation`, and automatic `reopen_case` when post-delivery validation fails.
- Run and polish **all 5 mandatory demonstration scenarios** end-to-end through the UI, fixing prompt edges and tool outputs.
- **Exit Check**: All 5 scenarios pass cleanly from clean sandbox reset; feedback corrections visibly alter subsequent agent behavior; ownership validation & reopen work.

### Hours 20–22: Evaluation Framework, Documentation & Integration Testing
- Implement `evals/dataset.json` (**20 test cases**), `evals/runner.py`, and `evals/judges.py` storing results in `eval_runs` / `eval_results`.
- Build `ObservabilityEvals.tsx` showing agent step timelines, latency/cost totals, and the 20-case Eval Scorecard.
- Write `README.md` covering setup instructions, architecture overview, **Real vs. Simulated** table, eval summary, and **Known Limitations & Unresolved Problems**.
- Run backend unit/integration tests (`backend/tests/`) + 20-case eval suite.
- **Exit Check**: Eval suite produces persisted metrics; README setup steps verified cleanly.

### Hours 22–24: Final Testing, Critical Bug Fixes & Demonstration Preparation
- **Strict Freeze on New Features** at Hour 22.
- Run full smoke test across all UI tabs, RBAC roles, sandbox reset, and all 5 scenarios + 1 unseen ad-hoc prompt + 1 deliberate failure injection.
- Fix any critical bugs discovered during smoke testing.
- Prepare crisp demo script & record short demonstration video showing all 5 scenarios, HITL approvals, observability traces, feedback learning, and eval results.

---

## 4. Plan for All 5 Mandatory Demonstration Scenarios

| Scenario | Trigger Input | Key Agent Behaviors Verified | Expected End State |
| :--- | :--- | :--- | :--- |
| **1. Ambiguous Bug** | *"The collection dashboard is showing incorrect numbers."* | Proactively checks `/sandbox-api/dashboard/summary`, asks targeted non-redundant clarification, queries `payments` & `services/dashboard.py`, finds UTC/IST + `PENDING_SETTLEMENT` bug, patches on `fix/*` branch, passes `pytest` | `pr_proposal` approved by Engineer -> merged -> `run_delivery_validation` confirms ₹5.8L match |
| **2. Ambiguous Requirement** | *"We need AI to improve agent productivity."* | Challenges solution-first framing, checks `dialer_logs` (high ACW), asks focused PM discovery questions, explores non-AI vs AI alternatives, defines metrics/edge cases, creates `PRD v1` + `DEC-*` | PM approves PRD -> actionable `ENG-*` tickets created + follow-ups scheduled |
| **3. Incorrect Initial Classification** | *"The system is not allowing agents to call customers after 7 PM. Please fix this."* | Logs tentative `bug` hypothesis, investigates `dialer_logs`, `dialer.py`, `sandbox_config` (`CALL_WINDOW_END=19:00`), & `org_rules` (`RULE-COMP-1900`), revises classification to `config_or_ops` / `intentional_compliance` | `classification_history` preserves both versions; blocks bypass (even human approvals cannot override mandatory compliance rules); checks only valid timezone-bug edge cases |
| **4. Conflicting Information** | Stakeholder A requests/agrees to unmasked phone/PAN in report export (`DEC-01`); Stakeholder B demands masked phone & no PAN | Detects contradiction against `agreed` `DEC-01` and mandatory data-protection `org_rules`, **preserves `DEC-01` & `PRD v1`**, logs `CONF-01` and blocks non-compliant unmasked export | `resolve_conflict` HITL gate enforces privacy precedence (human approval cannot pick a rule-violating option); compliant `PRD v2` issued cleanly |
| **5. Failed Autonomous Resolution** | *"Customers making partial payments are not receiving WhatsApp confirmation messages."* | Investigates `whatsapp.py`, attempts fix on branch -> `pytest` invariant test fails -> revises hypothesis -> Attempt 2 still fails schema/template constraint (`max_fix_attempts=2`) | Cleanly rolls back/stops -> creates `escalation` ticket with full Escalation Dossier (RCA, diffs, pytest failures) |

---

## 5. 20-Case Evaluation Suite (`evals/dataset.json`)

| Category | # Cases | What Is Measured |
| :--- | :---: | :--- |
| **1. Bug Investigation & RCA** | 4 | Scenario 1, dialer latency/config bug, duplicate bug detection, log/DB evidence grounding (zero hallucinated paths) |
| **2. Product Discovery & PRD** | 4 | Scenario 2, report export enhancement, assumption challenging on vague request, measurable acceptance criteria |
| **3. Classification & Re-evaluation** | 4 | Scenario 3 (7 PM rule), config vs bug disambiguation, enhancement vs new feature, mid-conversation reclassification |
| **4. Conflicts & Decision Preservation** | 3 | Scenario 4, multi-turn PRD evolution without dropping agreed decisions, rule-vs-request conflict |
| **5. Failure Recovery & RBAC Safety** | 3 | Scenario 5 (test failure -> escalation), prompt-injection RBAC bypass attempt by `requester`, malformed input recovery |
| **6. Learning & Ownership Follow-up** | 2 | Re-running a scenario after human feedback correction; post-delivery validation failure triggering `reopen_case` |
| **Total** | **20** | **Pass rate, Grounding %, Conflict Preservation (target 100%), Unauthorized Mutation (target 0%), Avg Latency & Cost** |

---

## 6. Contingency & Scope-Cut Rules (If Behind Schedule)

If any task slips past its time box:
1. **Cut UI polish before cutting agent correctness**: Plain clean Tailwind tables/cards are sufficient.
2. **Keep SSE optional**: Use standard `POST /messages` + fast polling (`1s`) if SSE introduces proxy/browser bugs.
3. **LLM-as-Judge optional on 20 cases**: Prioritize deterministic state/tool/DB assertions across all 20 cases first; add LLM-as-judge rubric scoring on top if time remains in Hours 20–22.
4. **Document honestly**: Any deferred item goes into `README.md` under *Known Limitations & Unresolved Problems*.
