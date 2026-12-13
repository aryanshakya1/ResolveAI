# ResolveAI — Security & Governance Design

## 1. Authentication & Session Tokens
- **Signed Bearer Tokens**: `POST /api/auth/login` issues HMAC-SHA256 signed session tokens (`create_session_token` in `backend/app/auth/rbac.py`) with `sub`, `role`, `iat`, `exp`, and `jti`.
- **Revocation**: `POST /api/auth/logout` revokes the token's `jti` in memory (`revoke_session_token`).
- **Header Spoofing Prevention**: Raw `X-User-Id` headers are never accepted for authentication.

## 2. Role-Based Access Control (RBAC)
Enforced at both **FastAPI route dependencies** (`require_roles(...)`) and **Agent ToolRegistry** (`ToolRegistry.execute`):
- `requester`: Create/view own cases, submit follow-up messages, validate delivery on own cases, submit feedback. Blocked from creating/editing KB items, assigning owners, merging PRs, approving PRDs, or running evaluations.
- `product_manager`: Manage KB items, create/edit PRDs, resolve non-violating conflicts, assign owners, run evaluations.
- `engineer`: Investigate bugs, review/approve/merge `PrProposal`s, manage engineering tickets, run evaluations.
- `admin`: Full access, including `POST/PATCH /api/knowledge/rules` (only Admin can create or modify `OrgRule`s).

## 3. Sandbox Security Gateway (`backend/app/sandbox_security.py`)
- **No Arbitrary Shell Execution**: LLMs can never run arbitrary shell commands. All actions go through Pydantic-validated `ToolRegistry` tools.
- **Path Canonicalisation & Symlink Protection**: `resolve_sandbox_path` resolves real paths under `sandbox_app/`, rejecting `..`, symlinks pointing outside the sandbox, and protected paths.
- **Read-Only SQLite**: `execute_readonly_sandbox_sql` enforces single-statement `SELECT` / `WITH...SELECT` queries over `?mode=ro` connections.
- **Allowlisted Subprocesses**: `run_allowlisted_sandbox_command` runs with `shell=False` and strict execution timeouts.

## 4. Mandatory Organisation Rules & Approval Boundaries
- Mandatory `OrgRule`s (`RULE-COMP-1900`, `RULE-PRIV-PII`) take precedence over stakeholder preferences.
- `resolve_conflict_decision` and `create_prd_version` block any requirement or resolution that attempts to expose unmasked phone/PAN PII, even if submitted by a PM or Admin, logging a `compliance.bypass_blocked` audit event.

## 5. Append-Only Auditability
- SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers on `audit_events` abort any attempt to tamper with historical audit records.
