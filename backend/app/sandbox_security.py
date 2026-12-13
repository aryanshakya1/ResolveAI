"""Strict sandbox security guardrails: path canonicalisation, symlink protection,
allowlisted parameterized commands (no arbitrary shell), and read-only SQL validation.
"""

from pathlib import Path
import re
import subprocess
import sys
from typing import Iterable

from backend.app.config import settings
from sandbox_app.collectops.db import get_ro_connection


class SandboxSecurityError(PermissionError):
    """Raised when a sandbox tool call violates path, SQL, or command guardrails."""


FORBIDDEN_PATH_PARTS = {".git", ".env", "__pycache__", ".pytest_cache"}
FORBIDDEN_SQL_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX)\b",
    re.IGNORECASE,
)
SAFE_BRANCH_RE = re.compile(r"^fix/case-[a-z0-9][a-z0-9-]{1,60}$")


def get_sandbox_root() -> Path:
    """Return canonical resolved path to sandbox_app/."""
    return settings.resolved_sandbox_dir.resolve()


def resolve_sandbox_path(relative_path: str, *, allow_missing: bool = False) -> Path:
    """Canonicalize a relative path inside sandbox_app/ and reject symlinks or escapes."""
    if not relative_path or not isinstance(relative_path, str):
        raise SandboxSecurityError("Path must be a non-empty relative string.")

    raw = Path(relative_path)
    if raw.is_absolute():
        raise SandboxSecurityError(f"Absolute paths are forbidden: {relative_path}")

    sandbox_root = get_sandbox_root()
    if not sandbox_root.exists():
        raise SandboxSecurityError("Sandbox directory does not exist.")

    # Check every path segment for traversal, forbidden internals, or symlinks
    cursor = sandbox_root
    for part in raw.parts:
        if part in ("", "."):
            continue
        if part == "..":
            raise SandboxSecurityError(f"Path traversal ('..') is forbidden: {relative_path}")
        if part in FORBIDDEN_PATH_PARTS or part.endswith(".db") or part.endswith(".db-wal") or part.endswith(".db-shm"):
            raise SandboxSecurityError(f"Access to internal/protected path segment '{part}' is forbidden.")
        cursor = cursor / part
        if cursor.is_symlink():
            raise SandboxSecurityError(f"Symlink access is forbidden in sandbox: {cursor}")

    resolved = cursor.resolve(strict=False)
    if not resolved.is_relative_to(sandbox_root):
        raise SandboxSecurityError(f"Resolved path escapes sandbox boundary: {resolved}")

    if not allow_missing and not resolved.exists():
        raise FileNotFoundError(f"Sandbox path not found: {relative_path}")

    return resolved


def validate_readonly_sql(sql: str) -> str:
    """Ensure SQL is a single read-only SELECT or WITH...SELECT statement."""
    cleaned = sql.strip()
    if not cleaned:
        raise SandboxSecurityError("SQL query cannot be empty.")

    # Strip trailing single semicolon, reject embedded semicolons
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    if ";" in cleaned:
        raise SandboxSecurityError("Multiple SQL statements are forbidden.")

    # Reject SQL comments that could hide mutations
    if "--" in cleaned or "/*" in cleaned:
        raise SandboxSecurityError("SQL comments are forbidden in sandbox queries.")

    upper = cleaned.upper()
    if not (upper.startswith("SELECT ") or upper.startswith("WITH ")):
        raise SandboxSecurityError("Only SELECT queries are permitted on CollectOps DB.")

    if FORBIDDEN_SQL_KEYWORDS.search(cleaned):
        raise SandboxSecurityError("Mutating or administrative SQL keywords are forbidden.")

    return cleaned


def execute_readonly_sandbox_sql(sql: str, max_rows: int = 100) -> list[dict]:
    """Execute a validated SELECT query against collectops.db in strict ?mode=ro mode."""
    validated = validate_readonly_sql(sql)
    conn = get_ro_connection(settings.resolved_sandbox_db_path)
    try:
        rows = conn.execute(validated).fetchmany(max_rows)
        return [dict(r) for r in rows]
    finally:
        conn.close()


def run_allowlisted_sandbox_command(
    action: str,
    *,
    branch_name: str | None = None,
    test_target: str | None = None,
    commit_message: str | None = None,
    timeout_seconds: int | None = None,
) -> dict:
    """Execute ONLY strictly allowlisted parameterized git/pytest actions in sandbox_app/.

    Never uses shell=True and never accepts arbitrary shell strings from an LLM.
    """
    sandbox_root = get_sandbox_root()
    timeout = timeout_seconds or settings.sandbox_command_timeout_seconds

    cmd: list[str]
    if action == "git_status":
        cmd = ["git", "status", "--short"]
    elif action == "git_current_branch":
        cmd = ["git", "rev-parse", "--abbrev-ref", "HEAD"]
    elif action == "git_create_fix_branch":
        if not branch_name or not SAFE_BRANCH_RE.match(branch_name):
            raise SandboxSecurityError(
                f"Branch name must match '^fix/case-[a-z0-9-]+$', got: {branch_name}"
            )
        cmd = ["git", "checkout", "-B", branch_name]
    elif action == "git_diff_main":
        # Stage intent-to-add so untracked test files show in diff against main
        subprocess.run(
            ["git", "add", "-N", "collectops", "tests"],
            cwd=str(sandbox_root),
            capture_output=True,
            text=True,
            shell=False,
            timeout=timeout,
        )
        cmd = ["git", "diff", "main"]
    elif action == "git_changed_files":
        cmd = ["git", "diff", "--name-only", "main"]
    elif action == "git_checkout_main":
        cmd = ["git", "checkout", "main"]
    elif action == "git_reset_working_tree":
        subprocess.run(
            ["git", "checkout", "--", "collectops", "tests"],
            cwd=str(sandbox_root),
            capture_output=True,
            text=True,
            shell=False,
            timeout=timeout,
        )
        cmd = ["git", "clean", "-fd", "collectops", "tests"]
    elif action == "git_merge_fix_branch":
        if not branch_name or not SAFE_BRANCH_RE.match(branch_name):
            raise SandboxSecurityError(f"Invalid fix branch name for merge: {branch_name}")
        subprocess.run(
            ["git", "checkout", "main"],
            cwd=str(sandbox_root),
            capture_output=True,
            text=True,
            shell=False,
            timeout=timeout,
            check=True,
        )
        cmd = ["git", "merge", "--no-ff", branch_name, "-m", f"Merge approved PR {branch_name}"]
    elif action == "git_commit_fix":
        msg = (commit_message or "Apply sandbox fix").strip()[:120]
        # Ensure we are NOT on main before committing
        cur = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(sandbox_root),
            capture_output=True,
            text=True,
            shell=False,
            timeout=timeout,
        )
        if cur.stdout.strip() == "main":
            raise SandboxSecurityError("Direct commits on 'main' are forbidden.")
        subprocess.run(
            ["git", "add", "collectops", "tests"],
            cwd=str(sandbox_root),
            capture_output=True,
            text=True,
            shell=False,
            timeout=timeout,
            check=True,
        )
        # Check if there are staged changes before committing
        diff_chk = subprocess.run(
            ["git", "diff", "--cached", "--quiet"],
            cwd=str(sandbox_root),
            shell=False,
            timeout=timeout,
        )
        if diff_chk.returncode == 0:
            return {"action": action, "returncode": 0, "stdout": "No new staged changes.", "stderr": ""}
        cmd = ["git", "commit", "-m", msg]
    elif action == "pytest_run":
        target = "tests"
        if test_target:
            resolved_test = resolve_sandbox_path(test_target)
            target = str(resolved_test.relative_to(sandbox_root))
        cmd = [sys.executable, "-m", "pytest", target, "-v", "--tb=short"]
    else:
        raise SandboxSecurityError(f"Command action '{action}' is not in the sandbox allowlist.")

    proc = subprocess.run(
        cmd,
        cwd=str(sandbox_root),
        capture_output=True,
        text=True,
        shell=False,
        timeout=timeout,
    )
    return {
        "action": action,
        "returncode": proc.returncode,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-2000:],
    }


def patch_sandbox_file(
    relative_path: str,
    *,
    old_text: str | None = None,
    new_text: str,
) -> dict:
    """Safely patch or create a file inside sandbox_app/collectops or sandbox_app/tests on a fix/* branch."""
    branch_res = run_allowlisted_sandbox_command("git_current_branch")
    current_branch = branch_res["stdout"].strip()
    if not SAFE_BRANCH_RE.match(current_branch):
        raise SandboxSecurityError(
            f"Patches may only be applied on a 'fix/case-*' branch (current branch: '{current_branch}')."
        )

    normalized = relative_path.replace("\\", "/").lstrip("./")
    if not (normalized.startswith("collectops/") or normalized.startswith("tests/")):
        raise SandboxSecurityError(
            f"Patches are restricted to 'collectops/' or 'tests/', got: {relative_path}"
        )

    resolved = resolve_sandbox_path(normalized, allow_missing=True)
    resolved.parent.mkdir(parents=True, exist_ok=True)

    if resolved.exists():
        original = resolved.read_text(encoding="utf-8")
        if old_text is not None:
            if old_text not in original:
                raise ValueError(f"Target snippet not found in {normalized}.")
            updated = original.replace(old_text, new_text, 1)
        else:
            updated = new_text
    else:
        if old_text:
            raise FileNotFoundError(f"Cannot replace snippet in non-existent file: {normalized}")
        updated = new_text

    resolved.write_text(updated, encoding="utf-8")
    return {
        "file": normalized,
        "branch": current_branch,
        "bytes_written": len(updated.encode("utf-8")),
    }
