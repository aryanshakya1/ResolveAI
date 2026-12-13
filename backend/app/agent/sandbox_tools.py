"""Controlled Sandbox Investigation, Patching, Testing, PR Proposal, and Escalation Tools."""

from datetime import datetime, timezone
import importlib
import json
import os
from pathlib import Path
import re
from typing import Any
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field
from sqlalchemy import func

from backend.app.agent.tool_registry import ToolExecutionContext, ToolRegistry, ToolSpec
from backend.app.config import settings
from backend.app.db.models import (
    AgentStep,
    ApprovalRequest,
    AuditEvent,
    CaseWorkingMemory,
    ClassificationHistory,
    EngineeringTicket,
    Notification,
    PrProposal,
    User,
)
from backend.app.db.session import append_audit_event
from backend.app.sandbox_security import (
    FORBIDDEN_PATH_PARTS,
    SandboxSecurityError,
    execute_readonly_sandbox_sql,
    get_sandbox_root,
    patch_sandbox_file,
    resolve_sandbox_path,
    run_allowlisted_sandbox_command,
)
from sandbox_app.collectops.db import COLLECTOPS_LOG_PATH, get_ro_connection
from sandbox_app.collectops.router import router as sandbox_router
from sandbox_app.collectops.services import dashboard as dashboard_svc
from sandbox_app.collectops.services import dialer as dialer_svc
from sandbox_app.collectops.services import whatsapp as whatsapp_svc

ALL_ROLES = frozenset({"requester", "product_manager", "engineer", "admin"})
TECH_APPROVER_ROLES = frozenset({"engineer", "admin"})

_SANDBOX_HTTP_APP = FastAPI()
_SANDBOX_HTTP_APP.include_router(sandbox_router)


# ---------- Pydantic Input & Output Schemas ----------

class QueryLogsInput(BaseModel):
    service: str | None = Field(default=None, description="Optional service filter: dashboard, dialer, whatsapp")
    level: str | None = Field(default=None, description="Optional level filter: INFO, WARN, ERROR")
    keyword: str | None = Field(default=None, description="Optional substring keyword")
    limit: int = Field(default=20, ge=1, le=100)


class QueryLogsOutput(BaseModel):
    count: int
    logs: list[dict[str, Any]]


class CallApiInput(BaseModel):
    endpoint: str = Field(..., description="Relative CollectOps path starting with /sandbox-api/")
    query_params: dict[str, str] = Field(default_factory=dict)


class CallApiOutput(BaseModel):
    endpoint: str
    status_code: int
    response: dict[str, Any]


class QueryDbInput(BaseModel):
    sql: str = Field(..., min_length=6, max_length=1500, description="Read-only SELECT query on collectops.db")


class QueryDbOutput(BaseModel):
    row_count: int
    rows: list[dict[str, Any]]


class SearchCodeInput(BaseModel):
    pattern: str = Field(..., min_length=1, max_length=150)
    subdir: str = Field(default="collectops", description="collectops or tests")


class SearchCodeOutput(BaseModel):
    match_count: int
    matches: list[dict[str, Any]]


class ReadFileInput(BaseModel):
    relative_path: str = Field(..., min_length=1, max_length=255)
    start_line: int = Field(default=1, ge=1)
    end_line: int = Field(default=150, ge=1, le=400)


class ReadFileOutput(BaseModel):
    relative_path: str
    start_line: int
    end_line: int
    total_lines: int
    content: str


class ReproductionInput(BaseModel):
    check_name: str = Field(
        ...,
        description="dashboard_mumbai_reconciliation | dialer_after_7pm | whatsapp_partial_payment | custom_pytest",
    )
    test_target: str | None = Field(default=None, description="Optional relative pytest file inside tests/")


class ReproductionOutput(BaseModel):
    check_name: str
    reproduced_issue: bool
    summary: str
    observed: dict[str, Any]


class CreateBranchInput(BaseModel):
    branch_name: str = Field(..., pattern=r"^fix/case-[a-z0-9][a-z0-9-]{1,60}$")


class CreateBranchOutput(BaseModel):
    branch_name: str
    status: str


class ApplyPatchInput(BaseModel):
    relative_path: str = Field(..., min_length=3, max_length=255)
    old_text: str | None = Field(default=None, description="Exact snippet to replace; omit when creating new test file")
    new_text: str = Field(..., min_length=1)
    hypothesis_note: str = Field(..., min_length=5, max_length=500)


class ApplyPatchOutput(BaseModel):
    file: str
    branch: str
    bytes_written: int
    attempt_number: int


class RunTestsInput(BaseModel):
    test_target: str | None = Field(default=None, description="Optional relative test path under tests/, defaults to full suite")


class RunTestsOutput(BaseModel):
    passed: bool
    returncode: int
    test_command: str
    attempt_number: int
    max_attempts: int
    output: str


class CreatePrInput(BaseModel):
    title: str = Field(..., min_length=5, max_length=255)
    root_cause_summary: str = Field(..., min_length=10, max_length=2000)
    supporting_evidence: list[str] = Field(default_factory=list)
    test_command: str = Field(default="pytest tests -v --tb=short")


class CreatePrOutput(BaseModel):
    pr_id: str
    branch_name: str
    status: str
    files_changed: list[str]
    test_passed: bool
    approval_request_id: str


class EscalateCaseInput(BaseModel):
    unresolved_reason: str = Field(..., min_length=10, max_length=2000)
    hypotheses_considered: list[str] = Field(default_factory=list)
    remaining_risks: list[str] = Field(default_factory=list)
    recommended_next_steps: list[str] = Field(default_factory=list)


class EscalateCaseOutput(BaseModel):
    ticket_key: str
    case_status: str
    patch_attempts_recorded: int
    dossier_summary: str


# ---------- Handlers ----------

def _handle_query_logs(args: QueryLogsInput, _ctx: ToolExecutionContext) -> dict[str, Any]:
    if not COLLECTOPS_LOG_PATH.exists():
        return {"count": 0, "logs": []}
    lines = COLLECTOPS_LOG_PATH.read_text(encoding="utf-8").splitlines()
    matched: list[dict[str, Any]] = []
    for line in lines:
        if not line.strip():
            continue
        entry = json.loads(line)
        if args.service and str(entry.get("service", "")).lower() != args.service.lower():
            continue
        if args.level and str(entry.get("level", "")).lower() != args.level.lower():
            continue
        if args.keyword and args.keyword.lower() not in line.lower():
            continue
        matched.append(entry)
    sliced = matched[-args.limit :]
    return {"count": len(sliced), "logs": sliced}


def _handle_call_api(args: CallApiInput, _ctx: ToolExecutionContext) -> dict[str, Any]:
    path = args.endpoint.strip()
    if not path.startswith("/sandbox-api/"):
        raise SandboxSecurityError("call_sandbox_api only permits relative '/sandbox-api/...' GET endpoints.")
    if path == "/sandbox-api/reset":
        raise SandboxSecurityError("Agent tools cannot invoke /sandbox-api/reset.")

    with TestClient(_SANDBOX_HTTP_APP) as client:
        resp = client.get(path, params=args.query_params)
    try:
        body = resp.json()
    except Exception:
        body = {"raw": resp.text[:2000]}
    return {"endpoint": path, "status_code": resp.status_code, "response": body}


def _handle_query_db(args: QueryDbInput, _ctx: ToolExecutionContext) -> dict[str, Any]:
    rows = execute_readonly_sandbox_sql(args.sql, max_rows=100)
    return {"row_count": len(rows), "rows": rows}


def _handle_search_code(args: SearchCodeInput, _ctx: ToolExecutionContext) -> dict[str, Any]:
    subdir = args.subdir.strip().strip("/\\")
    if subdir not in {"collectops", "tests"}:
        raise SandboxSecurityError("search_sandbox_code subdir must be 'collectops' or 'tests'.")
    root = get_sandbox_root()
    base = resolve_sandbox_path(subdir)
    regex = re.compile(args.pattern, re.IGNORECASE)
    matches: list[dict[str, Any]] = []

    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in FORBIDDEN_PATH_PARTS and not (Path(dirpath) / d).is_symlink()]
        for fn in sorted(filenames):
            if not fn.endswith(".py"):
                continue
            fp = Path(dirpath) / fn
            if fp.is_symlink():
                continue
            rel = fp.relative_to(root).as_posix()
            for idx, line in enumerate(fp.read_text(encoding="utf-8").splitlines(), start=1):
                if regex.search(line):
                    matches.append({"file": rel, "line_number": idx, "line": line.strip()[:220]})
                    if len(matches) >= 40:
                        return {"match_count": len(matches), "matches": matches}
    return {"match_count": len(matches), "matches": matches}


def _handle_read_file(args: ReadFileInput, _ctx: ToolExecutionContext) -> dict[str, Any]:
    resolved = resolve_sandbox_path(args.relative_path)
    lines = resolved.read_text(encoding="utf-8").splitlines()
    total = len(lines)
    start = max(1, args.start_line)
    end = min(total, args.end_line)
    numbered = "\n".join(f"{i}: {lines[i - 1]}" for i in range(start, end + 1))
    return {
        "relative_path": args.relative_path,
        "start_line": start,
        "end_line": end,
        "total_lines": total,
        "content": numbered,
    }


def _handle_reproduction(args: ReproductionInput, _ctx: ToolExecutionContext) -> dict[str, Any]:
    conn = get_ro_connection(settings.resolved_sandbox_db_path)
    try:
        if args.check_name == "dashboard_mumbai_reconciliation":
            importlib.reload(dashboard_svc)
            api_summary = dashboard_svc.get_dashboard_summary(region="MUMBAI", conn=conn)
            truth_row = conn.execute(
                """
                SELECT COUNT(*) AS cnt, COALESCE(SUM(amount_paise), 0) AS total_paise
                FROM payments
                WHERE team_region = 'MUMBAI'
                  AND status IN ('SETTLED', 'PENDING_SETTLEMENT')
                  AND date(datetime(collected_at_utc, '+5 hours', '+30 minutes')) = ?
                """,
                (api_summary["business_date_ist"],),
            ).fetchone()
            expected_inr = round(truth_row["total_paise"] / 100.0, 2)
            actual_inr = api_summary["total_collected_inr"]
            reproduced = abs(expected_inr - actual_inr) > 0.01
            return {
                "check_name": args.check_name,
                "reproduced_issue": reproduced,
                "summary": (
                    f"Mumbai API returned INR {actual_inr:,.2f} vs IST ground truth INR {expected_inr:,.2f} "
                    f"(variance INR {expected_inr - actual_inr:,.2f})."
                ),
                "observed": {
                    "actual_inr": actual_inr,
                    "expected_inr": expected_inr,
                    "business_date_ist": api_summary["business_date_ist"],
                    "query_date_used": api_summary["query_date_used"],
                },
            }

        if args.check_name == "dialer_after_7pm":
            importlib.reload(dialer_svc)
            res = dialer_svc.evaluate_call_allowed("19:15", conn=conn)
            return {
                "check_name": args.check_name,
                "reproduced_issue": not res["allowed"],
                "summary": f"Call at 19:15 returned allowed={res['allowed']} ({res.get('error_code')}): {res['reason']}",
                "observed": res,
            }

        if args.check_name == "whatsapp_partial_payment":
            importlib.reload(whatsapp_svc)
            res = whatsapp_svc.send_payment_confirmation("PAY-DEL-01", conn=conn)
            return {
                "check_name": args.check_name,
                "reproduced_issue": not res["sent"],
                "summary": f"Partial payment PAY-DEL-01 returned status={res['status']}: {res.get('reason', '')}",
                "observed": res,
            }

        if args.check_name == "custom_pytest":
            test_res = run_allowlisted_sandbox_command("pytest_run", test_target=args.test_target)
            return {
                "check_name": args.check_name,
                "reproduced_issue": test_res["returncode"] != 0,
                "summary": f"pytest exited with code {test_res['returncode']}",
                "observed": test_res,
            }

        raise ValueError(f"Unknown reproduction check: {args.check_name}")
    finally:
        conn.close()


def _handle_create_branch(args: CreateBranchInput, ctx: ToolExecutionContext) -> dict[str, Any]:
    res = run_allowlisted_sandbox_command("git_create_fix_branch", branch_name=args.branch_name)
    if res["returncode"] != 0:
        raise RuntimeError(f"Failed to create branch {args.branch_name}: {res['stderr']}")
    append_audit_event(
        ctx.db,
        case_id=ctx.case.id,
        actor_type="agent",
        actor_id=f"agent:{ctx.agent_run_id}",
        action="sandbox.branch_created",
        entity_type="git_branch",
        entity_id=args.branch_name,
        after={"branch_name": args.branch_name},
        reason="Created isolated fix/* branch in CollectOps sandbox",
    )
    ctx.db.flush()
    return {"branch_name": args.branch_name, "status": "checked_out"}


def _handle_apply_patch(args: ApplyPatchInput, ctx: ToolExecutionContext) -> dict[str, Any]:
    mem = ctx.db.get(CaseWorkingMemory, ctx.case.id)
    if not mem:
        mem = CaseWorkingMemory(case_id=ctx.case.id)
        ctx.db.add(mem)
        ctx.db.flush()

    if mem.fix_attempts_count >= settings.agent_max_fix_attempts:
        raise RuntimeError(
            f"Patch budget exhausted ({mem.fix_attempts_count}/{settings.agent_max_fix_attempts} failed attempts). "
            "Must escalate via escalate_case instead of patching further."
        )

    patch_res = patch_sandbox_file(
        args.relative_path,
        old_text=args.old_text,
        new_text=args.new_text,
    )
    attempt_num = mem.fix_attempts_count + 1

    append_audit_event(
        ctx.db,
        case_id=ctx.case.id,
        actor_type="agent",
        actor_id=f"agent:{ctx.agent_run_id}",
        action="sandbox.patch_applied",
        entity_type="sandbox_file",
        entity_id=patch_res["file"],
        after={
            "branch": patch_res["branch"],
            "attempt_number": attempt_num,
            "hypothesis_note": args.hypothesis_note,
        },
        reason=args.hypothesis_note,
    )
    ctx.db.flush()
    return {
        **patch_res,
        "attempt_number": attempt_num,
    }


def _handle_run_tests(args: RunTestsInput, ctx: ToolExecutionContext) -> dict[str, Any]:
    mem = ctx.db.get(CaseWorkingMemory, ctx.case.id)
    if not mem:
        mem = CaseWorkingMemory(case_id=ctx.case.id)
        ctx.db.add(mem)
        ctx.db.flush()

    res = run_allowlisted_sandbox_command("pytest_run", test_target=args.test_target)
    passed = res["returncode"] == 0
    combined_output = (res["stdout"] + "\n" + res["stderr"]).strip()[-3200:]
    test_cmd = f"pytest {args.test_target or 'tests'} -v --tb=short"

    mem.fix_attempts_count += 1
    attempt_num = mem.fix_attempts_count

    # Record failed test attempt as a PrProposal with status='failed_tests' for full traceability
    if not passed:
        branch_res = run_allowlisted_sandbox_command("git_current_branch")
        branch_name = branch_res["stdout"].strip() or "unknown"
        diff_res = run_allowlisted_sandbox_command("git_diff_main")
        files_res = run_allowlisted_sandbox_command("git_changed_files")
        changed_files = [f.strip() for f in files_res["stdout"].splitlines() if f.strip()]
        ctx.db.add(
            PrProposal(
                case_id=ctx.case.id,
                branch_name=branch_name,
                base_branch="main",
                title=f"Failed Fix Attempt #{attempt_num} ({ctx.case.case_key})",
                root_cause_summary=f"Automated test run failed on attempt #{attempt_num}.",
                diff_patch=diff_res["stdout"] or "(no diff)",
                files_changed_json=json.dumps(changed_files),
                test_command=test_cmd,
                test_passed=False,
                test_output=combined_output,
                attempt_number=attempt_num,
                status="failed_tests",
            )
        )

    append_audit_event(
        ctx.db,
        case_id=ctx.case.id,
        actor_type="agent",
        actor_id=f"agent:{ctx.agent_run_id}",
        action="sandbox.tests_executed",
        entity_type="pytest",
        entity_id=test_cmd,
        after={"passed": passed, "returncode": res["returncode"], "attempt_number": attempt_num},
        reason="Executed sandbox pytest suite",
    )
    ctx.db.flush()

    return {
        "passed": passed,
        "returncode": res["returncode"],
        "test_command": test_cmd,
        "attempt_number": attempt_num,
        "max_attempts": settings.agent_max_fix_attempts,
        "output": combined_output,
    }


def _handle_create_pr(args: CreatePrInput, ctx: ToolExecutionContext) -> dict[str, Any]:
    branch_res = run_allowlisted_sandbox_command("git_current_branch")
    branch_name = branch_res["stdout"].strip()
    if branch_name == "main":
        raise SandboxSecurityError("Cannot create PR proposal directly from 'main' branch.")

    # Verify tests actually pass right now before creating PR proposal!
    verify_res = run_allowlisted_sandbox_command("pytest_run")
    if verify_res["returncode"] != 0:
        raise RuntimeError(
            "Cannot create a mergeable PR proposal because sandbox pytest suite is currently failing. "
            "Investigate failure or escalate_case."
        )

    diff_res = run_allowlisted_sandbox_command("git_diff_main")
    diff_text = diff_res["stdout"].strip()
    if not diff_text:
        raise RuntimeError("No code differences detected against 'main'.")

    files_res = run_allowlisted_sandbox_command("git_changed_files")
    changed_files = [f.strip() for f in files_res["stdout"].splitlines() if f.strip()]

    commit_res = run_allowlisted_sandbox_command("git_commit_fix", commit_message=args.title)
    if commit_res["returncode"] != 0:
        raise RuntimeError(f"Failed to commit sandbox fix on {branch_name}: {commit_res['stderr']}")

    mem = ctx.db.get(CaseWorkingMemory, ctx.case.id)
    attempt_num = mem.fix_attempts_count if mem else 1

    pr = PrProposal(
        case_id=ctx.case.id,
        branch_name=branch_name,
        base_branch="main",
        title=args.title,
        root_cause_summary=args.root_cause_summary,
        diff_patch=diff_text,
        files_changed_json=json.dumps(changed_files),
        test_command=args.test_command,
        test_passed=True,
        test_output=(verify_res["stdout"] + "\n" + verify_res["stderr"]).strip()[-3500:],
        attempt_number=attempt_num,
        status="pending_review",
    )
    ctx.db.add(pr)
    ctx.db.flush()

    approval = ApprovalRequest(
        case_id=ctx.case.id,
        gate_type="merge_pr",
        target_entity_type="pr_proposal",
        target_entity_id=pr.id,
        required_role="engineer",
        summary=f"Approve & merge PR '{args.title}' ({branch_name}) into sandbox main",
        payload_json=json.dumps(
            {
                "pr_id": pr.id,
                "branch_name": branch_name,
                "files_changed": changed_files,
                "supporting_evidence": args.supporting_evidence,
            }
        ),
        status="pending",
    )
    ctx.db.add(approval)
    ctx.db.flush()

    ctx.case.status = "awaiting_human"
    ctx.case.updated_at = datetime.now(timezone.utc)

    # Notify engineers
    engineers = ctx.db.query(User).filter(User.role.in_(["engineer", "admin"])).all()
    for eng in engineers:
        ctx.db.add(
            Notification(
                user_id=eng.id,
                case_id=ctx.case.id,
                title=f"PR Review Required: {ctx.case.case_key}",
                body=f"{args.title} on branch {branch_name} passed all tests and awaits review.",
                channel="in_app",
            )
        )

    append_audit_event(
        ctx.db,
        case_id=ctx.case.id,
        actor_type="agent",
        actor_id=f"agent:{ctx.agent_run_id}",
        action="pr_proposal.created",
        entity_type="pr_proposal",
        entity_id=pr.id,
        after={
            "branch_name": branch_name,
            "files_changed": changed_files,
            "test_passed": True,
            "approval_id": approval.id,
        },
        reason=args.root_cause_summary,
    )
    ctx.db.flush()

    return {
        "pr_id": pr.id,
        "branch_name": branch_name,
        "status": pr.status,
        "files_changed": changed_files,
        "test_passed": True,
        "approval_request_id": approval.id,
    }


def _next_ticket_key(db) -> str:
    cnt = db.query(func.count(EngineeringTicket.id)).scalar() or 0
    num = 201 + cnt
    while db.query(EngineeringTicket).filter(EngineeringTicket.ticket_key == f"ENG-{num}").first():
        num += 1
    return f"ENG-{num}"


def _handle_escalate_case(args: EscalateCaseInput, ctx: ToolExecutionContext) -> dict[str, Any]:
    # Cleanly restore sandbox working tree to main so failed patch never pollutes main
    run_allowlisted_sandbox_command("git_reset_working_tree")
    run_allowlisted_sandbox_command("git_checkout_main")

    mem = ctx.db.get(CaseWorkingMemory, ctx.case.id)
    cls_rows = (
        ctx.db.query(ClassificationHistory)
        .filter(ClassificationHistory.case_id == ctx.case.id)
        .order_by(ClassificationHistory.version.asc())
        .all()
    )
    steps = (
        ctx.db.query(AgentStep)
        .filter(AgentStep.agent_run_id == ctx.agent_run_id)
        .order_by(AgentStep.step_index.asc())
        .all()
    )
    failed_prs = (
        ctx.db.query(PrProposal)
        .filter(PrProposal.case_id == ctx.case.id, PrProposal.status == "failed_tests")
        .order_by(PrProposal.attempt_number.asc())
        .all()
    )

    dossier = {
        "original_report": ctx.case.description,
        "case_key": ctx.case.case_key,
        "classification_history": [
            {
                "version": c.version,
                "category": c.new_category,
                "disposition": c.new_disposition,
                "confidence": c.confidence,
                "reasoning": c.reasoning,
            }
            for c in cls_rows
        ],
        "investigation_timeline": [
            {
                "step_index": s.step_index,
                "step_type": s.step_type,
                "tool_name": s.tool_name,
                "status": s.status,
                "latency_ms": s.latency_ms,
            }
            for s in steps
        ],
        "evidence_collected": json.loads(mem.known_facts_json) if mem else [],
        "hypotheses_considered": args.hypotheses_considered or (json.loads(mem.hypotheses_json) if mem else []),
        "unresolved_reason": args.unresolved_reason,
        "patch_attempts": [
            {
                "attempt_number": pr.attempt_number,
                "branch_name": pr.branch_name,
                "files_changed": json.loads(pr.files_changed_json),
                "diff_patch": pr.diff_patch,
                "test_command": pr.test_command,
                "test_passed": pr.test_passed,
                "test_output": pr.test_output,
            }
            for pr in failed_prs
        ],
        "remaining_risks": args.remaining_risks,
        "recommended_next_steps": args.recommended_next_steps,
    }

    ticket_key = _next_ticket_key(ctx.db)
    engineer = ctx.db.query(User).filter(User.role == "engineer").first()
    ticket = EngineeringTicket(
        case_id=ctx.case.id,
        ticket_key=ticket_key,
        title=f"[Escalation] {ctx.case.title}",
        description=args.unresolved_reason,
        ticket_type="escalation",
        priority="high",
        status="open",
        assignee_id=engineer.id if engineer else None,
        acceptance_criteria_json=json.dumps(args.recommended_next_steps),
        escalation_dossier_json=json.dumps(dossier),
    )
    ctx.db.add(ticket)

    ctx.case.status = "escalated"
    ctx.case.assigned_owner_id = engineer.id if engineer else None
    ctx.case.updated_at = datetime.now(timezone.utc)

    if engineer:
        ctx.db.add(
            Notification(
                user_id=engineer.id,
                case_id=ctx.case.id,
                title=f"Escalated Investigation: {ctx.case.case_key}",
                body=f"{ticket_key}: {args.unresolved_reason[:160]}",
                channel="in_app",
            )
        )

    append_audit_event(
        ctx.db,
        case_id=ctx.case.id,
        actor_type="agent",
        actor_id=f"agent:{ctx.agent_run_id}",
        action="case.escalated",
        entity_type="engineering_ticket",
        entity_id=ticket_key,
        after={
            "ticket_key": ticket_key,
            "patch_attempts": len(failed_prs),
            "unresolved_reason": args.unresolved_reason,
        },
        reason="Autonomous bug resolution stopped after exhausting safe patch attempts",
    )
    ctx.db.flush()

    return {
        "ticket_key": ticket_key,
        "case_status": "escalated",
        "patch_attempts_recorded": len(failed_prs),
        "dossier_summary": args.unresolved_reason,
    }


def register_sandbox_tools(registry: ToolRegistry) -> None:
    """Register all 11 controlled sandbox investigation & remediation tools."""
    specs = [
        ToolSpec(
            name="query_sandbox_logs",
            description="Query CollectOps structured JSON logs filtered by service, level, or keyword.",
            args_model=QueryLogsInput,
            output_model=QueryLogsOutput,
            handler=_handle_query_logs,
            allowed_roles=ALL_ROLES,
            category="read_only",
        ),
        ToolSpec(
            name="call_sandbox_api",
            description="Issue a read-only GET request to a CollectOps /sandbox-api/* endpoint.",
            args_model=CallApiInput,
            output_model=CallApiOutput,
            handler=_handle_call_api,
            allowed_roles=ALL_ROLES,
            category="read_only",
        ),
        ToolSpec(
            name="query_sandbox_db",
            description="Execute a validated read-only SELECT SQL query on collectops.db.",
            args_model=QueryDbInput,
            output_model=QueryDbOutput,
            handler=_handle_query_db,
            allowed_roles=ALL_ROLES,
            category="read_only",
        ),
        ToolSpec(
            name="search_sandbox_code",
            description="Search CollectOps Python source files inside collectops/ or tests/.",
            args_model=SearchCodeInput,
            output_model=SearchCodeOutput,
            handler=_handle_search_code,
            allowed_roles=ALL_ROLES,
            category="read_only",
        ),
        ToolSpec(
            name="read_sandbox_file",
            description="Read bounded line range of a canonicalized file inside sandbox_app/.",
            args_model=ReadFileInput,
            output_model=ReadFileOutput,
            handler=_handle_read_file,
            allowed_roles=ALL_ROLES,
            category="read_only",
        ),
        ToolSpec(
            name="run_reproduction_check",
            description="Run a non-destructive reproduction check against CollectOps services or tests.",
            args_model=ReproductionInput,
            output_model=ReproductionOutput,
            handler=_handle_reproduction,
            allowed_roles=ALL_ROLES,
            category="read_only",
        ),
        ToolSpec(
            name="create_sandbox_branch",
            description="Create and checkout an isolated fix/case-* Git branch in sandbox_app/.",
            args_model=CreateBranchInput,
            output_model=CreateBranchOutput,
            handler=_handle_create_branch,
            allowed_roles=ALL_ROLES,
            category="sandbox_write",
        ),
        ToolSpec(
            name="apply_sandbox_patch",
            description="Apply a focused patch inside sandbox_app/collectops or tests on a fix/* branch (max 2 attempts).",
            args_model=ApplyPatchInput,
            output_model=ApplyPatchOutput,
            handler=_handle_apply_patch,
            allowed_roles=ALL_ROLES,
            category="sandbox_write",
        ),
        ToolSpec(
            name="run_sandbox_tests",
            description="Run sandbox pytest suite via allowlisted runner (shell=False) and record pass/fail output.",
            args_model=RunTestsInput,
            output_model=RunTestsOutput,
            handler=_handle_run_tests,
            allowed_roles=ALL_ROLES,
            category="sandbox_write",
        ),
        ToolSpec(
            name="create_pull_request_proposal",
            description="Commit passing fix on fix/* branch, generate Git diff, and open HITL PR approval gate.",
            args_model=CreatePrInput,
            output_model=CreatePrOutput,
            handler=_handle_create_pr,
            allowed_roles=ALL_ROLES,
            category="governance_write",
        ),
        ToolSpec(
            name="escalate_case",
            description="Escalate unresolved bug with full investigation dossier, hypotheses, failed patches, and test outputs.",
            args_model=EscalateCaseInput,
            output_model=EscalateCaseOutput,
            handler=_handle_escalate_case,
            allowed_roles=ALL_ROLES,
            category="governance_write",
        ),
    ]
    for spec in specs:
        registry.register(spec)
