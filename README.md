# ResolveAI — Autonomous Product & Engineering Agent

> "From business problems to verified engineering outcomes."

ResolveAI is an AI-native product and engineering platform built with **FastAPI**, **SQLite (WAL + FTS5)**, **React + TypeScript + Vite**, and an isolated **CollectOps** engineering sandbox.

> **New to the project?** Follow the step-by-step **[Local Windows Setup & Startup Guide](docs/LOCAL_SETUP_GUIDE.md)** for exact PowerShell commands, browser URLs, demo accounts, and troubleshooting.

## High-Level Design (HLD)

```mermaid
flowchart TB
    UI["React + TypeScript + Vite UI (Port 5173)"] -->|HTTPS / Vite Proxy + Bearer HMAC-SHA256| API["FastAPI Modular Monolith (Port 8000)"]

    subgraph Core["Backend Core & Governance"]
        AUTH["HMAC-SHA256 Auth & RBAC"]
        ORCH["AgentOrchestrator (Bounded ReAct Loop)"]
        PRD["PRD & Conflict Engine (17-Section + RULE-PRIV-PII)"]
        KB["Knowledge Service (SQLite FTS5 + BM25 + OrgRules)"]
        SCHED["Follow-up Scheduler (15s Loop + Simulated Notifications)"]
        EVAL["20-Case Evaluation Runner"]
    end

    API --> AUTH
    API --> ORCH
    API --> PRD
    API --> KB
    API --> SCHED
    API --> EVAL

    ORCH --> LLM["LLMClient (OpenAI / Gemini / Replay Mode)"]
    ORCH --> REG["ToolRegistry (Pydantic + Role Checks)"]
    REG --> GW["Sandbox Security Gateway (Path, ?mode=ro SQL, shell=False)"]
    GW --> SBX["CollectOps Sandbox (collectops.db, Logs, Git fix/*, pytest)"]

    Core --> DB[("resolveai.db (SQLite WAL + FTS5 + Append-Only Audit Triggers)")]
```

- **Presentation Layer (`frontend/`)**: React + Vite workspace for live case triage, investigation diffs, 17-section PRD editing/diffs, conflict resolution, knowledge/rules management, ownership/follow-ups, and the 5-scenario Demo Lab + 20-case Evaluation view.
- **API & Security Layer (`backend/app/api/`, `backend/app/auth/rbac.py`)**: FastAPI routers protected by HMAC-SHA256 Bearer tokens and role-based access control (`requester`, `product_manager`, `engineer`, `admin`).
- **Autonomous Agent & Tool Layer (`backend/app/agent/`, `backend/app/llm/`)**: Bounded ReAct orchestrator (`intake_triage`, `bug_investigator`, `product_manager`) backed by `LLMClient` (with explicit Replay Mode fallback) and a Pydantic-validated `ToolRegistry`.
- **Isolated Sandbox (`backend/app/sandbox_security.py`, `sandbox_app/`)**: Enforces path canonicalisation, symlink rejection, `?mode=ro` read-only SQLite queries, and `shell=False` allowlisted commands (`pytest`, local `fix/case-*` Git branches).
- **Persistence & Auditability (`backend/app/db/`)**: SQLite in WAL mode with `knowledge_fts` FTS5 search and `BEFORE UPDATE` / `BEFORE DELETE` triggers enforcing append-only `audit_events`.

For full module details, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/SECURITY.md](docs/SECURITY.md).

## Key Capabilities

- **Dynamic Intake & Multi-Turn Context (`CaseConsole`)**: Maintains structured `CaseWorkingMemory` (`known_facts_json`, `assumptions_json`, `open_questions_json`, `missing_dimensions_json`, `sufficiency_score`) alongside conversation history.
- **Intelligent Classification & Reclassification**: Supports `bug`, `new_feature`, `enhancement`, `config_or_ops`, and `duplicate`, persisting every change in `ClassificationHistory`.
- **Autonomous Bug Investigation**: ReAct orchestrator (`AgentOrchestrator`) + 11 controlled sandbox tools (`query_sandbox_logs`, `call_sandbox_api`, `query_sandbox_db`, `search_sandbox_code`, `read_sandbox_file`, `run_reproduction_check`, `create_sandbox_branch`, `apply_sandbox_patch`, `run_sandbox_tests`, `create_pull_request_proposal`, `escalate_case`) with a max-2-attempt patch/retry loop and human-gated PR merge.
- **Autonomous Product Manager & Conflict Resolution**: Dynamic discovery, 17-section structured PRD generation (`PrdVersion`), version diffs, stakeholder comments, `RequirementConflict` preservation, and non-bypassable `RULE-PRIV-PII` enforcement.
- **Knowledge Base & Continuous Feedback**: SQLite FTS5 + BM25 search, mandatory `OrgRule` retrieval, and persistent `FeedbackEvent` / `human_correction` records (no automatic model retraining).
- **Ownership, 15s Scheduler & Post-Delivery Validation**: Case assignment, ticket blockers, duplicate-prevented `FollowupJob`s, simulated internal notifications, and requester confirmation / reopening.
- **Demo Lab & 20-Case Evaluation Suite**: One-click execution of all 5 mandatory scenarios and a real-execution 20-case evaluation runner persisted in `EvalRun` / `EvalResult`.

## Prerequisites

- Python 3.13+ (virtual environment at `.venv`)
- Node.js 18+ and npm
- Git (for local `fix/case-*` sandbox branches)

## Setup & Running Locally

### 1. Backend & CollectOps Sandbox
```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --port 8000
```
- Initializes `resolveai.db` (WAL + FTS5 + append-only `audit_events` triggers) and `sandbox_app/collectops.db`.
- Starts the 15-second background follow-up scheduler.
- If `OPENAI_API_KEY` and `GEMINI_API_KEY` are unset, the agent runs in **Replay Mode** (clearly labeled in UI, traces, and evaluation output).

### 2. Frontend
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

### 3. Seeded Demo Accounts
| Email | Role |
|---|---|
| `priya.ops@collectops.local` | `requester` |
| `vikram.risk@collectops.local` | `requester` |
| `arjun.pm@collectops.local` | `product_manager` |
| `rohan.eng@collectops.local` | `engineer` |
| `kavita.admin@collectops.local` | `admin` |

## Running Tests & Evaluations

```powershell
# All backend + sandbox tests (includes 20-case evaluation suite & all 5 demo scenarios)
.\.venv\Scripts\python.exe -m pytest sandbox_app\tests backend\tests -v

# Frontend TypeScript check & production build
cd frontend
npm run build
```

See [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md) for the 5 mandatory demonstration walkthroughs and [docs/EVALUATION.md](docs/EVALUATION.md) for evaluation details.
