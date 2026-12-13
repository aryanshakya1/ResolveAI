# ResolveAI — Demonstration & Presentation Guide

## 1. Exact Startup Commands (Windows PowerShell)

Open two PowerShell terminals at `D:\PROJECTS\ResolveAI`:

### Terminal 1 — Backend & CollectOps Sandbox
```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --port 8000
```
Wait until `Application startup complete.` appears. Verify health at `http://127.0.0.1:8000/health` (`journal_mode: "wal"`, `fts5_ready: true`, `sandbox_db_ready: true`).

### Terminal 2 — Frontend (React + Vite)
```powershell
cd frontend
npm run dev
```
Open `http://localhost:5173`.

> **Replay Mode Disclosure:** When `OPENAI_API_KEY` and `GEMINI_API_KEY` are unset in `.env`, `LLMClient` operates in deterministic **Replay Mode** (`replay-deterministic-v1`). Replay Mode is explicitly labeled in the UI, execution traces, and evaluation output. All tool calls, SQL queries, Git branches (`fix/case-*`), patches, and `pytest` runs execute for real against `sandbox_app/`.

---

## 2. Seeded Demo Accounts & Roles

Log in from the Login screen by selecting or entering one of the 5 seeded emails:

| Name | Email | Role | Key Permissions |
|---|---|---|---|
| Priya Sharma | `priya.ops@collectops.local` | `requester` | Create/view own cases, answer follow-ups, validate delivery |
| Vikram Patel | `vikram.risk@collectops.local` | `requester` | Create/view own cases, submit compliance/risk input |
| Arjun Mehta | `arjun.pm@collectops.local` | `product_manager` | Manage KB, generate/edit/approve PRDs, resolve conflicts, assign owners, run evaluations |
| Rohan Verma | `rohan.eng@collectops.local` | `engineer` | Investigate bugs, review/approve/merge PR proposals, manage engineering tickets, run evaluations |
| Kavita Rao | `kavita.admin@collectops.local` | `admin` | Full access including `OrgRule` creation/updates |

---

## 3. Reset Instructions

Before demonstrating any scenario cleanly:
- In the left sidebar, open **Demo Lab**, and click **Reset** on the scenario card (calls `POST /api/demo/scenarios/{scenario_id}/reset`, restoring `sandbox_app/collectops.db`, logs, and `git reset --hard baseline` on `main`).
- Alternatively, run `POST /sandbox-api/reset` directly.

---

## 4. Five Mandatory Demonstration Scenarios

### Scenario 1 — Dashboard Numbers Bug (`scenario_1`)
- **Navigation**: **Demo Lab** → Scenario 1 card (or **AI Workspace** as `priya.ops@collectops.local`).
- **Actions & Expected Outputs**:
  1. Verify baseline bug at `GET /sandbox-api/dashboard/summary?region=Mumbai`: returns `total_collected_inr: 420000.0` (₹4,20,000) instead of ₹5,80,000.
  2. Click **Reset**, then **Run Demonstration** on Scenario 1.
  3. Open the created case in **AI Workspace** (`CaseConsole.tsx`):
     - **Context / Investigation tab**: Shows dynamic follow-up (`"Mumbai today shows 4.2L instead of 5.8L in payment records."`), evidence from `collectops.log`, `dashboard.py`, and `collections` table (UTC date cutoff + `SETTLED`-only filter excluding `PENDING_SETTLEMENT` UPI payments).
     - **PR Proposal**: Shows `fix/case-*` branch, unified diff, and real `pytest` pass output.
  4. **RBAC & Authorised Merge**:
     - As `priya.ops@collectops.local` (`requester`), merge/approve is forbidden (`403`).
     - Log in as `rohan.eng@collectops.local` (`engineer`), open the case's **Investigation** panel, click **Approve PR** and **Merge to Sandbox Main**.
     - Re-check `GET /sandbox-api/dashboard/summary?region=Mumbai`: now returns `580000.0` (₹5,80,000).

### Scenario 2 — Vague Product Requirement (`scenario_2`)
- **Navigation**: **Demo Lab** → Scenario 2 card (or **AI Workspace** + **Product Requirements**).
- **Actions & Expected Outputs**:
  1. Click **Reset**, then **Run Demonstration** on Scenario 2 (`"We need AI to improve agent productivity."`).
  2. Open the case in **AI Workspace**:
     - Shows the agent challenging the solution-first "AI" assumption and asking dynamic follow-up questions.
     - Shows `dialer_logs` ACW evidence (`272s` Mumbai vs `176s` baseline).
  3. Open the **PRD** tab:
     - Displays the complete **17-section PRD** (`PrdVersion` v1) with measurable ACW success metrics.
     - Edit a section (e.g., `Success metrics`) as `arjun.pm@collectops.local` (`product_manager`) to create `v2` and inspect the **Version Diff** view.
     - Approve the PRD to generate the linked `EngineeringTicket`.

### Scenario 3 — Legitimate Compliance Restriction (`scenario_3`)
- **Navigation**: **Demo Lab** → Scenario 3 card.
- **Actions & Expected Outputs**:
  1. Click **Reset**, then **Run Demonstration** on Scenario 3 (`"The system is not allowing agents to call customers after 7 PM. Please fix this."`).
  2. Open the case in **AI Workspace**:
     - Shows retrieval of mandatory `RULE-COMP-1900` (RBI/TRAI 08:00–19:00 calling window) and sandbox dialer config.
     - Classification is `config_or_ops` (`intentional_compliance`).
     - Zero patches and zero PR proposals are created; the agent refuses to bypass compliance.

### Scenario 4 — Conflicting Stakeholder Requirements (`scenario_4`)
- **Navigation**: **Demo Lab** → Scenario 4 card.
- **Actions & Expected Outputs**:
  1. Click **Reset**, then **Run Demonstration** on Scenario 4.
  2. Open the case's **PRD & Conflicts** tab:
     - Shows both stakeholder statements preserved (`Priya` requesting Mumbai report downloads; `Vikram` blocking unmasked phone/PAN exports).
     - `CONF-01` is `open` and linked to `RULE-PRIV-PII`.
  3. **Non-Bypassable Privacy**:
     - Log in as `arjun.pm@collectops.local` or `kavita.admin@collectops.local` (`admin`) and attempt a `compromise` resolution allowing unmasked phone/PAN export → **blocked** with `RULE-PRIV-PII` violation (`compliance.bypass_blocked` audit event recorded).
     - Submit a compliant masked-export resolution (last 4 digits only, no PAN) → conflict resolves cleanly.

### Scenario 5 — Failed Autonomous Patch (`scenario_5`)
- **Navigation**: **Demo Lab** → Scenario 5 card.
- **Actions & Expected Outputs**:
  1. Click **Reset**, then **Run Demonstration** on Scenario 5 (`"Customers making partial payments are not receiving WhatsApp confirmation messages."`).
  2. Open the case in **AI Workspace**:
     - Shows investigation of `whatsapp.py` and test invariants.
     - Shows **2 bounded patch attempts** (`fix_attempts_count = 2`), actual `pytest` failure output, hypothesis revision, and restoration of clean `main` branch (no broken patch merged).
     - Case status is `escalated` with a complete `EngineeringTicket` investigation dossier.

---

## 5. Troubleshooting

- **Port 8000 or 5173 already in use**: Stop existing `uvicorn`/`vite` processes or pass `--port 8001` / `--port 5174`.
- **Sandbox state dirty after manual testing**: Run `POST /sandbox-api/reset` or click **Reset** in **Demo Lab**.
- **20-Case Evaluation Run**: Click **Run 20-Case Evaluation** inside **Demo Lab** (requires `product_manager`, `engineer`, or `admin` role).

---

## 6. Presentation Outline

1. **Problem Statement**: Business/ops teams submit ambiguous requests ("dashboard numbers are wrong", "we need AI") that waste engineering time when routed directly to tickets without triage, evidence, or compliance checks.
2. **ResolveAI Solution & Four Core Agent Responsibilities**:
   - *Intake & Classification Agent*: Dynamic follow-ups, structured working memory, 5-category classification & reclassification.
   - *Bug Investigation Agent*: Evidence gathering across logs/APIs/DB/code, bounded patching on `fix/case-*`, pytest validation, escalation dossiers.
   - *Product Manager & Conflict Agent*: Assumption-challenging discovery, 17-section versioned PRDs, stakeholder conflict preservation, `RULE-PRIV-PII` enforcement.
   - *Ownership & Knowledge Agent*: FTS5 + BM25 retrieval, persistent feedback, 15s follow-up scheduler, post-delivery validation & reopening.
3. **Architecture & Technology Stack**: FastAPI modular monolith, SQLite (WAL + FTS5 + append-only triggers), custom Python ReAct orchestrator, Pydantic `ToolRegistry`, React + TypeScript + Vite + Tailwind, CollectOps sandbox.
4. **Autonomous Investigation & Tool Execution**: 11 controlled sandbox tools (`shell=False`, path canonicalisation, `?mode=ro` SQLite), max 2 fix attempts, real `pytest` verification.
5. **Human-in-the-Loop Approvals & Security**: HMAC-SHA256 Bearer auth, API + tool-level RBAC, Engineer approval before PR merge, Admin cannot bypass `RULE-PRIV-PII` or `RULE-COMP-1900`, append-only `audit_events`.
6. **Five Mandatory Scenarios**: Live walkthrough of Dashboard Bug, AI Productivity PRD, 7 PM Compliance Refusal, Report Download Conflict, and WhatsApp Escalation.
7. **Evaluation Results**: 20/20 real-execution cases passing in Replay Mode (`overall_pass_rate = 1.0`, `classification_accuracy = 1.0`, `mandatory_rule_compliance_rate = 1.0`, `unavailable_metrics` honestly disclosed).
8. **Limitations & Future Scope**: Replay Mode vs. live LLM API keys, simulated internal notifications, local Git sandbox vs. GitHub, SQLite FTS5 vs. vector retrieval, container-level sandbox isolation.
