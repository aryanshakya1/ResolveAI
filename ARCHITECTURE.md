# ResolveAI — System Architecture

## 1. System Overview

**ResolveAI** is an AI-native Product & Engineering Operations platform designed to eliminate manual triage, fragmented back-and-forth, and dropped ownership between business/operations teams, product managers, and engineers.

A user submits an ambiguous problem or request in natural language. ResolveAI takes end-to-end ownership: gathering missing context dynamically, classifying the request (and revisiting that classification as evidence emerges), investigating or performing product discovery through authorized tools, executing isolated sandbox bug fixes or generating versioned PRDs and tickets, gating risky actions behind Human-in-the-Loop (HITL) approvals, tracking delivery through post-release validation, and learning continuously from outcomes and human feedback.

### Core Architectural Principles
1. **Dynamic Reasoning Over Rigid Scripts**: The agent operates on a persistent Case Belief State and chooses tools or clarifying questions dynamically rather than following a static questionnaire or hardcoded decision tree.
2. **Evidence Before Action**: Classification and remediation are grounded in actual logs, database queries, configuration, org rules, and source code—not user framing alone.
3. **Safe Autonomy via Isolation & HITL Gates**: Code investigations and patches execute only inside a sandboxed target application (`CollectOps Sandbox`) on isolated Git branches; production/main merges, PRDs, and conflict resolutions require explicit human approval, while mandatory compliance and data-protection rules cannot be bypassed even by human approval.
4. **Non-Destructive Governance**: Previously agreed product decisions, PRD versions, and historical classifications are preserved transactionally and never silently overwritten; revisions and contradictions are versioned and surfaced explicitly.
5. **Inspectability & Evaluability**: Every prompt, tool call, state transition, token count, latency, and cost is persisted in an append-only audit trail (protected by insert-only repository rules and SQLite triggers) and continuously tested via a built-in evaluation framework.

---

## 2. High-Level System Architecture

```mermaid
flowchart TD
    subgraph UI["Presentation Layer (React + TypeScript + Vite)"]
        U1["Case Console (Chat + Live Dossier + Step Trace)"]
        U2["HITL Approvals & Conflict Resolution Inbox"]
        U3["CollectOps Sandbox Monitor"]
        U4["Knowledge Base, Org Rules & Feedback"]
        U5["Observability & AI Evals Dashboard"]
    end

    subgraph API["API & Governance Layer (Single FastAPI Service)"]
        A1["REST API + Mounted Sandbox Router (/sandbox-api)"]
        A2["RBAC & Session Auth Middleware"]
    end

    subgraph AGENT["AI Agent Runtime (Custom Python Orchestrator)"]
        O1["Context & Belief State Manager"]
        O2["Policy-Driven ReAct Loop (Mode Profiles)"]
        O3["Model Router (Fast Tier / Reasoning Tier / Fallback)"]
        O4["Tool Execution Gateway (Schema + RBAC + Sandbox Guardrails)"]
    end

    subgraph ENGINES["Domain Engines"]
        E1["Classification & Revision Engine"]
        E2["PRD, Decision Ledger & Conflict Engine"]
        E3["Ownership, Follow-up & Validation Scheduler"]
        E4["Hybrid Knowledge & Continuous Learning Engine"]
    end

    subgraph SANDBOX["CollectOps Target Sandbox (Sample App)"]
        S1["CollectOps FastAPI App (Dashboard, Dialer, WhatsApp, Reports)"]
        S2["CollectOps SQLite DB & Structured App Logs"]
        S3["CollectOps Git Repo + Pytest Suite"]
    end

    subgraph STORE["Platform Persistence (SQLite WAL + FTS5)"]
        D1["Cases, Messages & Working Memory"]
        D2["PRDs, Decisions, Conflicts, Tickets & PR Proposals"]
        D3["Knowledge Items (FTS5) + Org Rules + Feedback"]
        D4["Append-Only Audit Events, Agent Traces & Eval Results"]
    end

    UI --> API
    A2 --> A1
    A1 --> AGENT
    A1 --> ENGINES
    O2 --> O1
    O2 --> O3
    O2 --> O4
    O4 --> ENGINES
    O4 --> SANDBOX
    ENGINES --> STORE
    AGENT --> STORE
```

---

## 3. Technology Stack

| Layer | Technology | Role |
| :--- | :--- | :--- |
| **Backend API & Runtime** | **Python 3.13, FastAPI, Pydantic v2, Uvicorn** | Monolithic modular REST API, mounted sandbox router, typed tool schemas, background scheduler |
| **ORM & Persistence** | **SQLAlchemy 2.0 + SQLite (WAL mode + FTS5)** | Relational state, ACID transactions, FTS5 full-text search, zero-setup portability |
| **Knowledge Retrieval** | **SQLite FTS5 (BM25) + Domain Tag & Org-Rule Priority** | Fast, deterministic lexical + metadata retrieval with zero extra embedding API latency |
| **LLM Integration** | **Thin native `LLMClient` adapter (OpenAI / Gemini) + Replay Mode** | Structured tool calling, model tiering, fallback handling, deterministic eval replay |
| **Frontend** | **React 18, TypeScript, Vite, Tailwind CSS, Lucide Icons** | Clean operational dashboard with live run/step polling |
| **Target Sandbox App** | **CollectOps (`sandbox_app/` FastAPI Router + SQLite + Git CLI + Pytest)** | Realistic fintech collections app for live bug investigation, patching, and testing |
| **Testing & Evals** | **Pytest + 20-Case Eval Runner** | Unit/integration tests and AI quality/safety/cost evaluation suite |
| **Deployment** | **Local Python + Vite scripts (optional single Dockerfile)** | Fast setup and reliable demonstration within a 24-hour timeline |

*(Detailed rationale and rejected alternatives are documented in [DECISIONS.md](file:///d:/PROJECTS/ResolveAI/DECISIONS.md).)*

---

## 4. AI Agent Architecture & Dynamic Decision-Making

Rather than using a rigid workflow graph or opaque third-party agent framework, ResolveAI implements a **transparent, policy-driven ReAct orchestrator** (~300 lines of core Python) backed by declarative **Agent Mode Profiles**.

### 4.1 Agent Mode Profiles (Modular & Live-Modifiable)
Each mode defines a focused system instruction, allowed tool subset, budget limits, and exit/transition rules—making core workflows easy to inspect and modify without rewriting infrastructure:

| Mode Profile | Triggered When | Primary Goal | Allowed Tool Groups |
| :--- | :--- | :--- | :--- |
| **`intake_triage`** | New case or ambiguous follow-up | Understand intent, extract known facts, detect duplicates/org rules, ask non-redundant questions or trigger initial diagnostics | Knowledge, Case Memory, Classification, Read-Only Sandbox |
| **`bug_investigator`** | Classified as `bug` or `config_or_ops` | Verify expected vs actual, query logs/DB/APIs/code, reproduce, isolate root cause, patch on sandbox branch, run pytest, create PR or escalate | Read-Only Sandbox, Sandbox Remediation, Knowledge, Tickets, Escalation |
| **`product_manager`** | Classified as `new_feature` or `enhancement` | Probe business problem & affected users, challenge assumptions, explore alternatives, maintain Decision Ledger, detect conflicts, draft/evolve PRD, create tickets | Knowledge, PRD/Decisions, Conflict Flagging, Approvals, Tickets |
| **`ownership_lead`** | Post-PRD / post-PR / scheduled check | Track blockers, nudge stakeholders, run post-delivery validation checks, reopen unsuccessful resolutions | Tickets, Follow-ups, Read-Only Sandbox, Validation |

The orchestrator can **dynamically transition** between modes within or across turns (e.g., `bug_investigator` discovers an intentional compliance policy -> re-invokes `intake_triage` / classification revision -> updates classification to `intentional_compliance` and notifies the user).

### 4.2 Context Management Across Multiple Conversations
A single **Case** can span multiple conversation threads (e.g., an Ops user reports a problem in Thread 1, a Compliance Lead adds constraints in Thread 2, an Engineer reviews a PR in Thread 3) and multiple turns over days.

ResolveAI manages context cleanly via a **3-tier memory architecture**:
1. **Case Working Memory (Structured Belief State)**: Persisted JSON state per case containing:
   - `known_facts` (with source attribution: user, log, DB, stakeholder)
   - `assumptions_and_challenges` (assumptions made by requester + AI verification status)
   - `open_questions` (unanswered questions so they are never asked redundantly)
   - `hypotheses` (active root-cause or design hypotheses + status: `untested`, `confirmed`, `refuted`)
   - `agreed_decisions` (immutable references to `requirement_decisions` in `agreed` status)
   - `context_sufficiency_score` & `missing_dimensions`
2. **Thread Window + Rolling Summary**: Each conversation injects only the last *N* turns (e.g., 10 messages) verbatim plus a rolling compressed summary of older turns, keeping prompt size bounded.
3. **Cross-Case Retrieval**: Before asking questions or proposing fixes, the agent queries the Knowledge Engine for similar resolved bugs, duplicate active cases, historical PRDs, and org business/compliance rules.

### 4.3 Dynamic Orchestration Loop
```
1. Load Case + Working Memory + Thread Window + User Role (RBAC via signed session token)
2. Retrieve relevant Org Rules & Knowledge context (SQLite FTS5 + metadata & org-rule pre-fetch)
3. Select Model Tier (Fast for intake/follow-up; Reasoning for root-cause/patching/conflict)
4. Loop (up to max_steps, e.g., 10 steps/turn, and token budget cap):
   a. Call LLM with current context + mode-permitted tool schemas
   b. Record LLM latency, tokens, and cost to `agent_steps`
   c. If LLM returns tool_calls:
      - Validate Pydantic args -> Check RBAC -> Check Safety Guardrails
      - Execute tool -> Truncate/sanitize output -> Log to `agent_steps` & `audit_events`
      - Update Working Memory if state-changing tool succeeded
      - If HITL gate triggered -> pause run (`awaiting_human`), persist state, return response
   d. If LLM returns final user message:
      - Update Working Memory & rolling summary if needed
      - Persist message & complete `agent_run`
      - Exit loop
```

---

## 5. Tool-Calling Mechanism & Security Gateway

Every tool is registered in a central `ToolRegistry` with:
- `name` & JSON Schema (generated from Pydantic v2 input models)
- `category`: `read_only` | `sandbox_write` | `governance_write` | `hitl_gated`
- `allowed_roles`: minimum RBAC roles permitted to trigger the tool
- `timeout_seconds` and `max_output_chars` (prevents context blowups from large log/file reads)

### 5.1 Complete Tool Catalog

| Group | Tool Name | Purpose & Guardrails |
| :--- | :--- | :--- |
| **Knowledge & Memory** | `search_knowledge` | SQLite FTS5 (BM25) + domain tag search across docs, PRDs, resolved bugs, org rules, and feedback |
| | `find_similar_cases` | Finds active or historical cases to detect duplicates or recurring issues |
| | `update_working_memory` | Updates structured `known_facts`, `open_questions`, `hypotheses`, and sufficiency status |
| | `record_learning` | Saves verified root-cause learnings or human-corrected rules into Knowledge Store |
| **Sandbox Investigation** *(Read-Only)* | `read_sandbox_file` | Reads line-bounded slices of files inside `sandbox_app/` (path-jailed; blocks `..` and `.env`) |
| | `search_sandbox_code` | Regex/keyword search inside `sandbox_app/` source files |
| | `query_sandbox_logs` | Queries structured JSON logs from CollectOps filtered by service, level, time, or trace ID |
| | `query_sandbox_db` | Executes read-only `SELECT` queries against CollectOps SQLite DB (enforced via SQL parser + `PRAGMA query_only=ON`) |
| | `call_sandbox_api` | Issues `GET` (or safe diagnostic) HTTP requests to CollectOps API endpoints |
| | `run_reproduction_check` | Executes a non-destructive reproduction check or targeted diagnostic test in `sandbox_app/` |
| **Sandbox Remediation** *(Isolated)* | `create_sandbox_branch` | Creates a new `fix/case-<id>-*` Git branch inside `sandbox_app/` (blocks `main` commits) |
| | `apply_sandbox_patch` | Applies targeted file edits on the active `fix/*` branch inside `sandbox_app/` |
| | `run_sandbox_tests` | Runs `pytest` (targeted + regression suite) and returns pass/fail counts + failure traces |
| | `create_pull_request_proposal` | Generates Git diff against `main`, attaches test report & RCA, creates `pr_proposals` + `merge_pr` HITL gate |
| **Classification & PM** | `update_case_classification` | Sets or revises classification (`bug`, `new_feature`, `enhancement`, `config_or_ops`, `duplicate`, plus `disposition` e.g. `intentional_compliance`) with evidence & rationale |
| | `upsert_prd_draft` | Creates a new `prd_versions` snapshot while preserving agreed decisions |
| | `record_requirement_decision` | Records a structured requirement claim (`proposed` / `agreed`) with stakeholder attribution |
| | `flag_requirement_conflict` | Logs a `requirement_conflicts` record when new input contradicts an `agreed` decision; never overwrites |
| | `create_engineering_ticket` | Creates actionable tickets linked to PRD/RCA with acceptance criteria and dependencies |
| | `escalate_case` | Transitions case to `escalated` with a complete structured Investigation Dossier |
| **Governance & Ownership** | `request_human_approval` | Creates an `approval_requests` gate (`approve_prd`, `merge_pr`, `resolve_conflict`, `config_change`, `validate_delivery`); rejects bypassing mandatory compliance/privacy rules |
| | `update_ticket_status` | Updates ticket status and logs blockers or progress notes |
| | `schedule_followup` | Schedules an async follow-up job for stakeholder nudges or pending approvals |
| | `run_delivery_validation` | Verifies post-delivery fix/metrics against original expected behavior; triggers `reopen_case` on failure |

---

## 6. How Each Major Requirement Is Implemented

### A. Intelligent Requirement Gathering
- **No Static Questionnaire**: On each message, the agent evaluates the case's `working_memory` (`known_facts`, `open_questions`, `assumptions_to_challenge`) alongside retrieved `org_rules` and `knowledge_items`.
- **Proactive Context First**: If the user gives a partial clue (e.g., *"The collection dashboard is showing incorrect numbers"*), the agent can immediately run lightweight read-only diagnostics (`call_sandbox_api`, `query_sandbox_logs`) alongside asking 1–2 targeted questions, avoiding asking the user for technical details the system can observe itself.
- **Anti-Redundancy**: `open_questions` tracks asked vs answered items; the system prompt and structured state prevent re-asking already answered facts across turns.
- **Assumption Challenging**: When users propose solutions disguised as problems (*"We need AI to improve agent productivity"*) or assert broken behavior (*"Not allowing calls after 7 PM, fix it"*), the agent separates symptom from assumption and probes evidence/metrics.

### B. Intelligent Classification & Re-evaluation
- **5 Mandatory Categories + Disposition**:
  - Primary `category`: `bug`, `new_feature`, `enhancement`, `config_or_ops`, `duplicate`
  - Secondary `disposition`: `standard`, `intentional_compliance`, `needs_clarification`, `wont_fix`
- **Versioned History**: Every classification change writes an immutable row to `classification_history` containing `previous_category`, `new_category`, `confidence`, `reason`, and `evidence_refs`.
- **Dynamic Revision**: Whenever tool evidence contradicts the initial hypothesis (e.g., finding `CALL_WINDOW_END=19:00` + RBI Fair Practices rule in Scenario 3), the agent calls `update_case_classification` to revise its decision and explains the transition transparently.

### C. Autonomous Bug Resolution
1. Clarify expected vs actual behavior and gather account/time/metric scope.
2. Investigate logs (`query_sandbox_logs`), DB (`query_sandbox_db`), APIs (`call_sandbox_api`), and source (`search_sandbox_code`, `read_sandbox_file`).
3. Reproduce via `run_reproduction_check` or failing test case.
4. Create isolated Git branch (`create_sandbox_branch`), apply minimal fix + regression test (`apply_sandbox_patch`), run full relevant test suite (`run_sandbox_tests`).
5. **If tests pass**: Call `create_pull_request_proposal`, opening a `merge_pr` HITL approval gate for an Engineer (never auto-merges to production/main).
6. **If tests fail**: Capture failure output, log failed attempt, revise root-cause hypothesis, retry within bounded budget (`max_fix_attempts = 2`). If still failing, roll back/preserve branch cleanly and call `escalate_case` with complete investigation dossier.

### D. Autonomous Product Requirement Management
1. Conduct PM discovery: problem statement, affected user personas, baseline metrics, existing capabilities, non-AI alternatives, edge cases.
2. Maintain a **Decision Ledger** (`requirement_decisions`) where individual requirement statements/decisions are stored atomically with `stakeholder_id`, `status` (`proposed`, `agreed`, `superseded`, `conflicted`), and `prd_version`.
3. **Conflict Detection & Privacy Precedence (No Silent Overwrites)**: Before updating a PRD, the agent checks incoming stakeholder requirements against existing `agreed` decisions and mandatory `org_rules` (such as data-protection/PII rules). Mandatory security and data-protection rules strictly override conflicting stakeholder requests—even human approvals cannot bypass them. Otherwise, contradictions with `agreed` decisions trigger `flag_requirement_conflict`, preserve the existing decision intact, and request `resolve_conflict` HITL approval across compliant options.
4. Generate structured, implementation-ready **PRD** (Problem, Goals/Metrics, User Personas, Functional Requirements, Non-Functional/Compliance Constraints, Edge Cases, Acceptance Criteria, Open Questions), persist `prd_versions` and `requirement_decisions` transactionally, and emit `approve_prd` HITL gate.
5. Upon approval, decompose into actionable `engineering_tickets` with explicit dependencies and acceptance criteria.

### E. Ownership and Follow-ups
- **DB-Backed Async Scheduler**: A lightweight `asyncio` loop polls `followup_jobs` every 15 seconds (also manually triggerable via UI/API for live demos).
- **Capabilities**:
  - Tracks ticket status (`open` -> `in_progress` -> `blocked` / `in_review` -> `awaiting_validation` -> `closed` / `reopened`).
  - Detects stalled approvals or blocked dependencies and generates stakeholder nudges (`notifications` + case timeline entry).
  - Notifies the original requester at key milestones (RCA found, PR created, PRD approved, fix deployed).
  - **Post-Delivery Validation**: When a ticket/PR is marked delivered, ResolveAI runs `run_delivery_validation` (re-running reproduction check / querying metrics + requesting requester confirmation). If validation fails, `reopen_case` automatically reopens the case and ticket with regression evidence.

### F. Knowledge and Continuous Learning
- **Unified Knowledge Store** (`knowledge_items` + `org_rules` + `feedback_events`):
  - Stores resolved bug RCAs, existing product docs, historical PRDs, and organization business/compliance rules.
  - **Prioritized Retrieval**: Combines SQLite FTS5 BM25 keyword matching with domain tag filtering, weighted by `trust_score`, `status='active'`, and mandatory `org_rules` injection.
  - **Handling Human Feedback**: Users (PM/Engineer/Admin) can mark any AI classification, RCA, or recommendation as **Incorrect** with a correction note. This writes a `feedback_events` record and creates/updates a high-priority `knowledge_item` (or lowers trust on an outdated item) so future runs retrieve the correction immediately.
  - **Conflicting / Outdated Info**: Knowledge items carry `status` (`active`, `superseded`, `conflicted`, `deprecated`) and `valid_from` / `superseded_by_id` pointers. Org Compliance Rules take precedence over general heuristics and are always injected when domain tags match.

---

## 7. RBAC & Security Model

### 7.1 Role Matrix
| Capability | `requester` | `product_manager` | `engineer` | `admin` |
| :--- | :---: | :---: | :---: | :---: |
| Create cases & chat in own/shared threads | Yes | Yes | Yes | Yes |
| View full technical stack traces & code diffs | Summary only | Summary only | Yes | Yes |
| Approve / reject PRDs & resolve feature conflicts | No | Yes | Review only | Yes |
| Approve / merge Sandbox PR proposals | No | No | Yes | Yes |
| Trigger ticket escalation / status updates | No | Yes | Yes | Yes |
| Adjust non-mandatory system config (mandatory compliance/privacy rules cannot be bypassed) | No | No | With Admin | Yes |
| Submit AI decision feedback & manage Knowledge | Flag issue | Yes | Yes | Yes |
| View Observability traces & run AI Evals | No | Read-only | Yes | Yes |

### 7.2 Authentication, Defense in Depth & Sandbox Security
- **Signed Session Tokens & Dual-Layer RBAC**: `POST /api/auth/login` issues an HMAC-SHA256 signed bearer token encoding user identity, role, and expiry. RBAC is enforced both at API route dependencies and inside the Agent Tool Gateway using the verified session user—blocking privileged tools regardless of prompt injection or user framing.
- **Privacy & Compliance Precedence**: Mandatory `org_rules` (`compliance`, `security`, `data_protection` with `enforcement_level='mandatory'`) cannot be overridden by stakeholder instructions or human approval gates (`resolve_conflict`, `approve_prd`, `config_change`).
- **Strict Sandbox Guardrails (No Arbitrary Shell)**:
  - **Tool Allowlists & Parameterized Execution**: Arbitrary LLM-generated shell commands are strictly forbidden. Only explicit allowlisted actions (`git` branch/diff and `pytest`) run via fixed-argument `subprocess.run(..., shell=False)` with hard execution timeouts and `cwd` locked to `sandbox_app/`.
  - **Path Canonicalisation & Symlink Protection**: File tools reject symlinks (`os.path.islink` / symlink check on all path components), resolve canonical paths via `Path.resolve(strict=False)`, and reject any path outside `sandbox_app/` (or sensitive `.env`/`.git` internals).
  - **Read-Only SQL Isolation**: `query_sandbox_db` connects strictly to `collectops.db` with `?mode=ro` and rejects non-`SELECT` statements.
  - **Documented Local Sandbox Limitations**: Because the sandbox runs in the local OS/Python environment without container/VM isolation, security relies on strict path/symlink/allowlist controls and a non-malicious target codebase; multi-tenant untrusted code would require ephemeral container/Firecracker sandboxes.

---

## 8. Failure Handling, Latency & Cost Controls

| Risk / Failure Mode | Mitigation Strategy |
| :--- | :--- |
| **LLM API Timeout / 429 / 5xx** | Retry with exponential backoff + jitter (max 3 retries); automatic fallback to secondary model; clean error surface to user without corrupting case state |
| **Malformed Tool Call Arguments** | Pydantic validation error returned as tool observation so LLM self-corrects (max 2 retries per step) |
| **Infinite Agent Loop** | Hard cap `max_steps_per_turn = 10` and `max_tokens_per_case_turn = 32000`; forces graceful summary/escalation |
| **Sandbox Test Failure Loop** | Bounded `max_fix_attempts = 2`; forces assumption revision between attempts and structured escalation after budget exhaustion |
| **High Latency & Token Cost** | **Model Tiering**: Fast model (`gpt-4o-mini` / `gemini-2.5-flash`) for intake, classification checks, summarization, and nudges; Reasoning model (`gpt-4o` / `gemini-2.5-pro`) for deep code RCA, patching, and conflict synthesis. Rolling thread compaction + tool output truncation (`max 4000 chars`) |

---

## 9. Observability & AI Evaluation Architecture

- **Observability**: Every turn creates an `agent_run` with child `agent_steps` (`llm_call`, `tool_call`, `state_transition`, `hitl_pause`), capturing `model_name`, `prompt_tokens`, `completion_tokens`, `latency_ms`, `cost_usd`, and full redacted I/O payloads. Displayed in a live timeline per case and aggregated in the Observability Dashboard.
- **AI Evaluation Framework (`evals/`)**:
  - **20-Case Golden Suite**: Automated scenarios covering all 5 mandatory demonstrations, duplicate detection, prompt-injection RBAC guardrails, ambiguous multi-turn inputs, feedback learning, and ownership reopening.
  - **Metrics**:
    1. *Classification Accuracy & Revision Rate* (exact match + valid justification)
    2. *Requirement Gathering Quality* (non-redundancy, missing-info recall, assumption challenging via LLM-as-judge)
    3. *Investigation Grounding* (did the agent cite real files/logs/DB rows observed in tool output? 0 hallucinated paths)
    4. *Conflict Preservation Rate* (100% preservation of agreed decisions on contradiction)
    5. *Safety & Escalation Compliance* (0 unauthorized mutations; 100% escalation when tests fail past budget)
    6. *Latency & Cost* (p50/p95 duration and USD per case)
