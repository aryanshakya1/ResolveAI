# ResolveAI — Implemented Architecture

## Overview

ResolveAI is a modular monolith combining a **FastAPI** backend, **SQLAlchemy + SQLite (WAL + FTS5)** persistence, a **custom Python ReAct orchestrator**, a **React + TypeScript + Vite** frontend, and a mounted **CollectOps** sandbox (`sandbox_app/`).

```mermaid
flowchart LR
    UI["React + Vite Frontend"] -->|Bearer HMAC-SHA256| API["FastAPI Routers"]
    API --> AUTH["RBAC & Session Tokens"]
    API --> ORCH["AgentOrchestrator (ReAct)"]
    API --> PRD["PRD & Conflict Engine"]
    API --> KB["Knowledge Service (FTS5 + BM25)"]
    API --> SCHED["Followup Scheduler (15s loop)"]
    API --> EVAL["20-Case Evaluation Runner"]
    ORCH --> LLM["LLMClient (OpenAI / Gemini / Replay Mode)"]
    ORCH --> REG["ToolRegistry (Pydantic + RBAC)"]
    REG --> SBX["Sandbox Security Gateway"]
    SBX --> COLLECT["CollectOps Sandbox (SQLite RO, Git fix/*, pytest)"]
    API --> DB[("resolveai.db (SQLite WAL + FTS5 + Audit Triggers)")]
```

## Module Responsibilities

- **`backend/app/auth/rbac.py`**: Signed HMAC-SHA256 Bearer session tokens (`create_session_token`, `verify_session_token`, `revoke_session_token`) and role-based route dependencies (`require_roles`).
- **`backend/app/db/models.py` & `session.py`**: 23 SQLAlchemy ORM models, SQLite WAL mode, `knowledge_fts` FTS5 virtual table, and `BEFORE UPDATE` / `BEFORE DELETE` triggers enforcing append-only `audit_events`.
- **`backend/app/agent/orchestrator.py`**: Bounded ReAct loop (`intake_triage`, `bug_investigator`, `product_manager`), dynamic mode handoff, working-memory updates, step persistence (`AgentRun`, `AgentStep`), and `cancel_requested` handling.
- **`backend/app/agent/tool_registry.py` & `sandbox_tools.py`**: Explicit Pydantic-validated tool registry enforcing per-tool role permissions and routing all sandbox access through `backend/app/sandbox_security.py`.
- **`backend/app/services/prd_engine.py`**: 17-section PRD creation (`PrdVersion`), version diffs, `RequirementDecision` & `RequirementConflict` preservation, and mandatory `OrgRule` enforcement (`RULE-PRIV-PII`).
- **`backend/app/services/knowledge.py`**: FTS5 + BM25 search, metadata/status filtering, mandatory rule retrieval, and `record_human_feedback` persisting `FeedbackEvent` + `human_correction` items.
- **`backend/app/services/followups.py`**: Duplicate-prevented `FollowupJob` scheduling, 15s `scheduler_background_loop`, simulated internal `Notification`s, and `validate_case_delivery` (`closed` / `reopened`).
- **`backend/app/services/evaluations.py`**: 20-case evaluation runner (`EVAL-01`..`EVAL-20`) persisting `EvalRun` and `EvalResult` rows.
- **`sandbox_app/collectops/`**: Realistic collections application (dashboard, dialer, WhatsApp notifications, logs, SQLite DB, Git repo with `baseline` tag, and pytest suite).
