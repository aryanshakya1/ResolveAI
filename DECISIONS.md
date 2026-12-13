# ResolveAI — Architectural Decision Log

This document records the major architectural, technology, and design decisions for ResolveAI—including options considered, approaches rejected, trade-offs accepted, and triggers to revisit each choice.

---

## ADR-01: Custom Policy-Driven Agent Runtime vs. Heavy Agent Frameworks (LangGraph / CrewAI / AutoGen)

- **Context**: The platform requires dynamic multi-turn reasoning, tool calling, mid-flight classification revision, bounded test-failure retries, HITL pausing, and strict RBAC—plus the ability to inspect and modify core workflows quickly during live evaluation.
- **Options Considered**:
  1. *LangGraph / CrewAI*: High-level graph or multi-agent role frameworks.
  2. *Custom Python Orchestrator*: ~300-line typed ReAct loop over Pydantic tool schemas and declarative Mode Profiles (`intake_triage`, `bug_investigator`, `product_manager`, `ownership_lead`).
- **Decision (Implemented)**: **Custom Python Orchestrator with Declarative Mode Profiles**.
- **Why Rejected**:
  - Multi-agent chat frameworks (CrewAI/AutoGen) add hidden prompt overhead, unpredictable agent-to-agent chatter, higher latency/cost, and awkward state persistence.
  - Graph frameworks often encourage static node-edge wiring that mimics hardcoded workflows and makes ad-hoc dynamic mode transitions or live workflow edits harder to trace.
- **Trade-offs & Revisit Trigger**: We write our own retry, tool-dispatch, and state-checkpoint loop (~300 LOC), which is simple and transparent. Revisit only if we later need distributed multi-worker DAG execution across dozens of parallel sub-agents.

---

## ADR-02: SQLite (WAL + FTS5) vs. PostgreSQL + pgvector

- **Context**: ResolveAI needs ACID transactions, relational foreign keys, full-text search, and JSON fields—while remaining easy to set up, run locally, and deploy reliably within a strict 24-hour timeline.
- **Options Considered**:
  1. *PostgreSQL + pgvector (via Docker)*
  2. *SQLite (WAL mode + FTS5) via SQLAlchemy 2.0*
- **Decision (Implemented)**: **SQLite (WAL mode + FTS5) via SQLAlchemy 2.0**.
- **Why Rejected**:
  - PostgreSQL + pgvector adds local installation/Docker daemon prerequisites and migration/extension setup overhead within a 24-hour window.
- **Trade-offs & Revisit Trigger**: SQLite allows single-writer concurrency per database file (`busy_timeout=5000` handles single-node async traffic cleanly). If ResolveAI scales to multi-replica horizontal backend deployments, swap the SQLAlchemy URL to PostgreSQL.

---

## ADR-03: Isolated Target Sandbox (`CollectOps` App + Separate DB + Local Git Branches) vs. Live Production / Docker-in-Docker

- **Context**: Requirement 2.C demands reproducing bugs, querying logs/DB/source code, patching files, running tests, and opening PRs—while strictly prohibiting unauthorized production changes.
- **Options Considered**:
  1. *Mocked string-based code/test responses*: Fast to build, but fake and fails unseen live tests.
  2. *Docker-in-Docker isolated containers per patch*: High security, but heavy setup and brittle on Windows/local environments.
  3. *Dedicated `CollectOps` FastAPI+SQLite+Git Sandbox (`sandbox_app/`)*: Real Python codebase, real SQLite DB (`collectops.db`), real Git CLI branching (`fix/case-*`), real `pytest` execution, strictly jailed to `sandbox_app/`.
- **Decision (Implemented)**: **Real `CollectOps` Sandbox Application with isolated DB and Git branch workflow**.
- **Why Rejected**:
  - Pure mocks fail genuine root-cause investigation and live failure injection.
  - Docker-in-Docker adds host-daemon coupling and slow per-step container spin-up inside a 24-hour build.
- **Trade-offs & Revisit Trigger**: Local execution enforces strict tool allowlists, execution timeouts, `cwd=sandbox_app/` locking, path canonicalisation, symlink rejection, and parameterized `subprocess.run(..., shell=False)` (never arbitrary LLM-generated shell commands). **Limitation**: Because it shares the host Python runtime/OS kernel without container/VM isolation, it assumes a non-malicious sandbox codebase; untrusted multi-tenant repositories require ephemeral Docker/Firecracker sandboxes.

---

## ADR-04: Multi-Provider LLM Adapter with Model Tiering & Deterministic Replay Mode vs. Single Model

- **Context**: The platform must balance quality on complex code RCA/conflict synthesis with low latency and cost on triage/follow-ups, and must survive LLM outages and run deterministic regression tests.
- **Options Considered**:
  1. *Single flagship model for every call* (e.g., `gpt-4o` or `gemini-2.5-pro` everywhere).
  2. *Thin `LLMClient` adapter with `fast` vs `reasoning` model tiers, fallback model support, and an optional Replay/Fixture provider for offline CI*.
- **Decision (Implemented)**: **Thin `LLMClient` with Model Tiering + Automatic Fallback + CI Replay Mode**.
- **Why Rejected**:
  - Using a heavy reasoning model for simple follow-up nudges, thread summarization, or classification checks wastes 5–10× cost and adds unnecessary latency.
  - Coupling directly to one vendor SDK breaks resilience when rate-limited.
- **Trade-offs & Revisit Trigger**: Maintaining two tier prompts requires testing both tiers in the eval suite. Live runs always invoke real LLMs (`OPENAI_API_KEY` or `GEMINI_API_KEY`); Replay Mode is restricted strictly to offline unit tests.

---

## ADR-05: Immutable Decision Ledger + Explicit Conflict Gate vs. Mutable PRD Overwrites

- **Context**: Scenario 4 and Requirement 2.D require evolving PRDs as new information arrives **without losing previously agreed decisions** when two stakeholders provide contradictory inputs.
- **Options Considered**:
  1. *Single mutable Markdown PRD overwritten by LLM on each turn*.
  2. *Versioned `prd_versions` + atomic `requirement_decisions` ledger + `requirement_conflicts` table gated by HITL*.
- **Decision (Implemented)**: **Versioned PRDs + Atomic Decision Ledger + Explicit Conflict Gate**.
- **Why Rejected**:
  - Letting an LLM rewrite a whole Markdown blob silently drops earlier stakeholder agreements, hides who agreed to what, and cannot deterministically block contradictory updates.
- **Trade-offs & Revisit Trigger**: Adds one extra structured step (`record_requirement_decision` / `flag_requirement_conflict`) during PM discovery, which is well worth the auditability and zero-overwrite guarantee.

---

## ADR-06: In-Process DB-Backed Async Scheduler vs. Celery + Redis

- **Context**: Requirement 2.E requires persistent follow-ups, blocker checks, and post-delivery validations.
- **Options Considered**:
  1. *Celery + Redis*: Industry standard for distributed queues, but adds an extra Redis broker service and worker process.
  2. *Asyncio background loop polling `followup_jobs` table in SQLite* (plus an API trigger to run due jobs immediately during demos).
- **Decision (Implemented)**: **DB-Backed Asyncio Scheduler**.
- **Why Rejected**:
  - Running Redis + Celery workers complicates local setup and adds failure surface for minimal gain on a single-node 24-hour build.
- **Trade-offs & Revisit Trigger**: Tied to a single FastAPI worker process (ideal here; avoids multi-worker SQLite lock contention too). Migrate to Celery/Dramatiq + Redis if deploying horizontally across multiple API instances.

---

## ADR-07: Signed Session Tokens & Dual-Layer RBAC + Privacy Precedence vs. UI/Header-Only Checks

- **Context**: Business users interact with an autonomous AI capable of reading logs/DB, editing sandbox branches, and changing configs. Unverified identity headers (such as raw `X-User-Id`), prompt injection, or stakeholder override requests (e.g., *"Bypass the 7 PM rule"* or *"Export unmasked PANs"*) must never trigger unauthorized or non-compliant actions.
- **Options Considered**:
  1. *Raw `X-User-Id` header + UI role hiding*.
  2. *HMAC-SHA256 signed session tokens verified on every API call + dual-layer RBAC in API and Tool Gateway + non-overridable mandatory compliance/privacy rules*.
- **Decision (Implemented)**: **Signed Session Tokens + Dual-Layer RBAC + Non-Bypassable Compliance/Privacy Precedence**.
- **Why Rejected**:
  - Raw `X-User-Id` headers are trivially spoofed; UI-only checks fail when the AI agent executes autonomous tool calls; allowing human approvals to override mandatory security/data-protection rules violates organisational compliance.
- **Trade-offs & Revisit Trigger**: Requires issuing and verifying signed bearer tokens on login (`POST /api/auth/login`) and checking `org_rules` (`enforcement_level='mandatory'`) before any config or conflict approval. Zero downside; essential security boundary.

---

## ADR-08: SQLite FTS5 + Metadata Filtering & Priority Org Rules (Single Retrieval Approach)

- **Context**: Requirement 2.F requires handling resolved bugs, docs, historical PRDs, duplicates, org-specific business rules, human corrections, and conflicting/outdated info reliably within 24 hours.
- **Options Considered**:
  1. *Dual FTS5 + embedding/vector RAG pipeline*.
  2. *Single retrieval approach: SQLite FTS5 (BM25) + metadata filtering (`status='active'`, `domain_tags`, `trust_score`) + mandatory `org_rules` injection*.
- **Decision (Implemented)**: **SQLite FTS5 + Metadata Filtering + Mandatory Org Rules Store**.
- **Why Rejected**:
  - Embedding/vector pipelines introduce extra API latency, synchronization complexity, and failure modes within a 24-hour build, and often miss exact error codes, config keys (`CALL_WINDOW_END`), or rule IDs.
- **Trade-offs & Revisit Trigger**: Lexical FTS5 + tag retrieval may miss pure synonyms when zero keywords overlap, which we mitigate via rich domain tags and concise canonical titles in seeded and learned items.

---

## ADR-09: React + TypeScript + Vite + Tailwind (REST + Polling) vs. Next.js / Streamlit

- **Context**: We need a clean, reliable operational console with live step trace updates, diff viewers, PRD/conflict side-by-side resolution, and an eval dashboard in 24 hours.
- **Options Considered**:
  1. *Streamlit / Gradio*: Rapid prototyping, but poor multi-panel layout and limited interactive HITL/diff UX.
  2. *Next.js*: Powerful SSR, but unnecessary server-side Node complexity when FastAPI already owns the backend API.
  3. *React + TypeScript + Vite + Tailwind CSS* talking to FastAPI REST + lightweight polling.
- **Decision (Implemented)**: **React + TypeScript + Vite + Tailwind CSS (REST + Polling)**.
- **Why Rejected**: Streamlit limits UI clarity for complex dossier/conflict views; Next.js adds a second backend layer; full SSE adds avoidable proxy/buffering edge cases under a 24-hour deadline.
- **Trade-offs & Revisit Trigger**: 1-second polling while an `agent_run` is active is trivial and resilient; can be upgraded to SSE/WebSockets later without changing the core orchestrator.
