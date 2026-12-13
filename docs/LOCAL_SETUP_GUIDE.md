# ResolveAI — Local Windows Setup & Startup Guide

This beginner-friendly guide explains how to run the entire **ResolveAI** project (FastAPI backend, SQLite databases, CollectOps sandbox, and React + Vite frontend) on your local Windows machine using **PowerShell**.

---

## 1. Project Structure & Software Requirements

### Required Software (Verified on This Workspace)
- **Python**: `3.13.1` (virtual environment already present at `.venv\`)
- **Node.js & npm**: Node `v24.14.0`, npm `10.8.3` (any Node.js 18+ works)
- **Git**: Required for local `fix/case-*` sandbox branching inside `sandbox_app/`

### Key Directories & Files
| Path | Purpose |
|---|---|
| `backend\` | FastAPI application (`backend\app\main.py`), `requirements.txt`, `seed_db.py`, `resolveai.db` |
| `sandbox_app\` | Isolated CollectOps sample app, `collectops.db`, `reset_sandbox.py`, and tests |
| `frontend\` | React + TypeScript + Vite UI (`package.json`, `vite.config.ts`) |
| `.venv\` | Python virtual environment with backend dependencies installed |
| `.env.example` | Template for environment variables (copy to `.env` if customizing) |

---

## 2. Environment Setup (Optional `.env`)

ResolveAI works **out of the box** without creating a `.env` file (it defaults to Replay Mode and local SQLite paths). If you want to customize settings or add an OpenAI/Gemini API key, copy `.env.example` to `.env` from the project root:

```powershell
Copy-Item .env.example .env
```

Default settings in `.env.example`:
- `LLM_PROVIDER=openai` (`openai` | `gemini` | `mock`)
- `OPENAI_API_KEY=` / `GEMINI_API_KEY=` (empty by default → Replay Mode)
- `RESOLVEAI_SECRET_KEY=dev-only-change-me-in-production-32bytes`
- `PLATFORM_DB_PATH=backend/resolveai.db`
- `SANDBOX_DIR=sandbox_app`
- `SANDBOX_DB_PATH=sandbox_app/collectops.db`
- `SCHEDULER_POLL_INTERVAL_SECONDS=15`

---

## 3. Step-by-Step Startup (Two PowerShell Terminals)

You need **two separate Windows PowerShell terminals** running at the same time: one for the **Backend** and one for the **Frontend**.

### Terminal 1 — Backend (FastAPI + SQLite + CollectOps Sandbox)

1. Open PowerShell and navigate to the project root:
   ```powershell
   cd D:\PROJECTS\ResolveAI
   ```

2. Activate the existing virtual environment:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```
   *(If PowerShell blocks script execution, you can skip activation and call `.\.venv\Scripts\python.exe` directly, as shown in step 5.)*

3. *(Only if dependencies are missing)* Install backend packages:
   ```powershell
   .\.venv\Scripts\pip.exe install -r backend\requirements.txt
   ```

4. *(Optional — FastAPI also auto-initializes on startup)* Manually initialize/seed the platform DB and CollectOps sandbox:
   ```powershell
   .\.venv\Scripts\python.exe backend\seed_db.py
   .\.venv\Scripts\python.exe sandbox_app\reset_sandbox.py
   ```
   > **Note:** Only run `reset_sandbox.py` when you want to restore the CollectOps sandbox (`collectops.db`, logs, and `main` Git branch) to its initial buggy baseline.

5. Start the FastAPI server on port **8000**:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --port 8000
   ```
   Wait until you see `Application startup complete.` Leave this terminal open.

---

### Terminal 2 — Frontend (React + Vite)

1. Open a **second** PowerShell window and navigate to `frontend`:
   ```powershell
   cd D:\PROJECTS\ResolveAI\frontend
   ```

2. *(Only if `frontend\node_modules` is missing)* Install npm dependencies:
   ```powershell
   npm install
   ```

3. Start the Vite development server on port **5173**:
   ```powershell
   npm run dev
   ```
   Vite proxies `/api`, `/sandbox-api`, and `/health` to `http://127.0.0.1:8000` (configured in `frontend/vite.config.ts`). Leave this terminal open.

---

## 4. Browser Access & URLs

Once both terminals are running, open your browser:

| Purpose | URL |
|---|---|
| **ResolveAI Web App (Frontend)** | `http://localhost:5173` |
| **Backend API Base** | `http://127.0.0.1:8000` |
| **Swagger Interactive API Docs** | `http://127.0.0.1:8000/docs` |
| **Backend Health Check** | `http://127.0.0.1:8000/health` |

The `/health` endpoint should return `"status": "ok"`, `"journal_mode": "wal"`, `"fts5_ready": true`, and `"sandbox_db_ready": true`.

---

## 5. Demo Login Credentials (No Passwords Required)

ResolveAI uses **email-based demo login** (`POST /api/auth/login` with `{"email": "..."}`) that issues a signed HMAC-SHA256 Bearer token valid for 24 hours (`expires_in: 86400`). **No passwords exist in the database or login form** — simply select or enter one of the 5 seeded accounts on the login screen:

| Role to Test | Name | Email | Team | What You Can Do |
|---|---|---|---|---|
| **Requester** | Priya Sharma | `priya.ops@collectops.local` | Operations | Create cases, answer AI follow-ups, validate/reopen deliveries |
| **Requester (Compliance/Risk)** | Vikram Patel | `vikram.risk@collectops.local` | Risk & Compliance | Submit conflicting compliance/privacy requirements |
| **Product Manager** | Arjun Mehta | `arjun.pm@collectops.local` | Product | Manage KB, create/edit/approve 17-section PRDs, resolve conflicts, assign owners, run evaluations |
| **Engineer** | Rohan Verma | `rohan.eng@collectops.local` | Engineering | Investigate bugs, approve & merge `fix/case-*` PR proposals, manage tickets, run evaluations |
| **Admin** | Kavita Rao | `kavita.admin@collectops.local` | Platform Admin | Full access, including creating and updating mandatory `OrgRule`s |

---

## 6. Replay Mode vs. Live LLM Setup

### Running in Replay Mode (Default — No API Key Needed)
- When `OPENAI_API_KEY` and `GEMINI_API_KEY` are empty or unset, `LLMClient` automatically runs in **Replay Mode** (`replay-deterministic-v1`).
- **How to verify active mode**: Agent responses, execution traces, and the **20-Case Evaluation Suite** (`execution_mode: "replay"`) explicitly label Replay Mode.
- **What still works for real**: The `AgentOrchestrator`, `ToolRegistry`, SQLite FTS5 knowledge search, CollectOps SQLite queries, log inspection, Git branch creation (`fix/case-*`), code patching, and `pytest` runs all execute for real.
- **What is unavailable without a live key**: Open-ended live LLM reasoning on arbitrary unseen prompts outside the seeded scenarios, and real LLM token cost tracking (`live_llm_token_cost_usd` is reported as unavailable).

### Enabling Live OpenAI or Gemini LLM (Optional)
1. Copy `.env.example` to `.env` in `D:\PROJECTS\ResolveAI`.
2. Set `LLM_PROVIDER=openai` with `OPENAI_API_KEY=<your-key>`, **or** set `LLM_PROVIDER=gemini` with `GEMINI_API_KEY=<your-key>`.
3. Restart the backend (`uvicorn`) terminal so `Settings` reloads `.env`.
4. Never commit `.env` or paste real keys into documentation.

---

## 7. Troubleshooting Common Issues

| Issue | Solution |
|---|---|
| **`python` or `pip` not recognised** | Use the project virtual environment directly: `.\.venv\Scripts\python.exe` and `.\.venv\Scripts\pip.exe`. If `.venv` is missing, install Python 3.13+ with "Add Python to PATH" checked, then run `python -m venv .venv` and `.\.venv\Scripts\pip.exe install -r backend\requirements.txt`. |
| **`node` or `npm` not recognised** | Install Node.js 18+ (LTS) from nodejs.org, close and reopen PowerShell, then verify with `node --version` and `npm --version`. |
| **Port `8000` or `5173` already in use** | Stop the other process using that port, or start uvicorn on another port (note: if you change backend port `8000`, update `frontend\vite.config.ts` proxy targets to match). |
| **Missing Python or npm dependencies** | Run `.\.venv\Scripts\pip.exe install -r backend\requirements.txt` in root, and `npm install` inside `frontend\`. |
| **Database initialization errors** | Ensure you run `uvicorn` from the project root `D:\PROJECTS\ResolveAI` (not inside `backend\`), so relative paths `backend/resolveai.db` and `sandbox_app/collectops.db` resolve correctly. |
| **Frontend unable to connect to backend** | Confirm Terminal 1 (`uvicorn` on port `8000`) is running and `http://127.0.0.1:8000/health` returns `"status": "ok"`. Check that you opened `http://localhost:5173` (so Vite's proxy forwards `/api` to `127.0.0.1:8000`). |
| **Login failures (`401 account not found`)** | Use one of the exact 5 seeded emails in Section 5 (e.g., `arjun.pm@collectops.local`). If `resolveai.db` was created empty, run `.\.venv\Scripts\python.exe backend\seed_db.py`. |
| **Missing environment variables** | Copy `.env.example` to `.env` if needed; otherwise built-in defaults in `backend/app/config.py` apply automatically. |
| **Sandbox database not found (`collectops.db`)** | Run `.\.venv\Scripts\python.exe sandbox_app\reset_sandbox.py` from `D:\PROJECTS\ResolveAI` (or restart `uvicorn`, which auto-seeds `collectops.db` if missing). |
