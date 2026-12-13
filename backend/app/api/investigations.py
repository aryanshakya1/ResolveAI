"""Bug investigation, PR proposal review, authorized merge, and escalation dossier endpoints."""

from datetime import datetime, timezone
import json
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.api.cases import _ensure_case_access
from backend.app.auth.rbac import get_current_user, require_roles
from backend.app.db.models import (
    ApprovalRequest,
    Case,
    EngineeringTicket,
    Notification,
    PrProposal,
    User,
)
from backend.app.db.session import append_audit_event, get_db
from backend.app.sandbox_security import run_allowlisted_sandbox_command

router = APIRouter(prefix="/api/investigations", tags=["Bug Investigations & PRs"])


class PrDecisionRequest(BaseModel):
    comment: str | None = Field(default=None, max_length=1000)


@router.get("/{case_id}")
def get_case_investigation(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return PR proposals, test results, approvals, and escalation dossiers for a case."""
    case = _ensure_case_access(db, case_id, current_user)
    can_view_diff = current_user.role in {"engineer", "admin"}

    prs = (
        db.query(PrProposal)
        .filter(PrProposal.case_id == case.id)
        .order_by(PrProposal.created_at.desc())
        .all()
    )
    tickets = (
        db.query(EngineeringTicket)
        .filter(EngineeringTicket.case_id == case.id)
        .order_by(EngineeringTicket.created_at.desc())
        .all()
    )
    approvals = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.case_id == case.id)
        .order_by(ApprovalRequest.created_at.desc())
        .all()
    )

    return {
        "case_id": case.id,
        "case_status": case.status,
        "pr_proposals": [
            {
                "id": pr.id,
                "branch_name": pr.branch_name,
                "base_branch": pr.base_branch,
                "title": pr.title,
                "root_cause_summary": pr.root_cause_summary,
                "files_changed": json.loads(pr.files_changed_json),
                "diff_patch": pr.diff_patch if can_view_diff else "[Code diff visible to Engineer/Admin]",
                "test_command": pr.test_command,
                "test_passed": pr.test_passed,
                "test_output": pr.test_output if can_view_diff else ("Tests passed" if pr.test_passed else "Tests failed"),
                "attempt_number": pr.attempt_number,
                "status": pr.status,
                "review_comment": pr.review_comment,
                "created_at": pr.created_at.isoformat(),
            }
            for pr in prs
        ],
        "escalation_tickets": [
            {
                "id": t.id,
                "ticket_key": t.ticket_key,
                "title": t.title,
                "ticket_type": t.ticket_type,
                "priority": t.priority,
                "status": t.status,
                "dossier": json.loads(t.escalation_dossier_json) if t.escalation_dossier_json else None,
                "created_at": t.created_at.isoformat(),
            }
            for t in tickets
        ],
        "approvals": [
            {
                "id": ap.id,
                "gate_type": ap.gate_type,
                "target_entity_id": ap.target_entity_id,
                "required_role": ap.required_role,
                "summary": ap.summary,
                "status": ap.status,
                "decision_note": ap.decision_note,
                "created_at": ap.created_at.isoformat(),
            }
            for ap in approvals
        ],
    }


@router.post("/pr/{pr_id}/approve-merge")
def approve_and_merge_pr(
    pr_id: str,
    body: PrDecisionRequest,
    current_user: User = Depends(require_roles("engineer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    """Authorized Engineer/Admin approval merging a passing sandbox fix/* branch into main."""
    pr = db.get(PrProposal, pr_id)
    if not pr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PR proposal not found.")
    if pr.status != "pending_review":
        raise HTTPException(status_code=400, detail=f"PR is in '{pr.status}' state, not pending_review.")
    if not pr.test_passed:
        raise HTTPException(status_code=400, detail="Cannot merge a PR proposal whose tests failed.")

    merge_res = run_allowlisted_sandbox_command("git_merge_fix_branch", branch_name=pr.branch_name)
    if merge_res["returncode"] != 0:
        raise HTTPException(status_code=500, detail=f"Git merge failed: {merge_res['stderr']}")

    now = datetime.now(timezone.utc)
    pr.status = "merged"
    pr.reviewed_by = current_user.id
    pr.review_comment = body.comment or "Approved and merged into sandbox main"
    pr.updated_at = now

    approval = (
        db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.target_entity_type == "pr_proposal",
            ApprovalRequest.target_entity_id == pr.id,
            ApprovalRequest.status == "pending",
        )
        .first()
    )
    if approval:
        approval.status = "approved"
        approval.decided_by = current_user.id
        approval.decision_note = pr.review_comment
        approval.decided_at = now

    case = db.get(Case, pr.case_id)
    if case:
        case.status = "resolved"
        case.updated_at = now
        db.add(
            Notification(
                user_id=case.created_by,
                case_id=case.id,
                title=f"Fix Merged: {case.case_key}",
                body=f"{current_user.name} approved and merged {pr.branch_name}.",
                channel="in_app",
            )
        )

    append_audit_event(
        db,
        case_id=pr.case_id,
        actor_type="user",
        actor_id=current_user.id,
        action="pr.approved_and_merged",
        entity_type="pr_proposal",
        entity_id=pr.id,
        before={"status": "pending_review"},
        after={"status": "merged", "branch_name": pr.branch_name},
        reason=pr.review_comment,
    )
    db.commit()

    return {"pr_id": pr.id, "status": pr.status, "case_status": case.status if case else None}


@router.post("/pr/{pr_id}/reject")
def reject_pr(
    pr_id: str,
    body: PrDecisionRequest,
    current_user: User = Depends(require_roles("engineer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    """Authorized Engineer/Admin rejection of a sandbox PR proposal."""
    pr = db.get(PrProposal, pr_id)
    if not pr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PR proposal not found.")
    if pr.status != "pending_review":
        raise HTTPException(status_code=400, detail=f"PR is in '{pr.status}' state.")

    now = datetime.now(timezone.utc)
    pr.status = "rejected"
    pr.reviewed_by = current_user.id
    pr.review_comment = body.comment or "Rejected during engineering review"
    pr.updated_at = now

    approval = (
        db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.target_entity_type == "pr_proposal",
            ApprovalRequest.target_entity_id == pr.id,
            ApprovalRequest.status == "pending",
        )
        .first()
    )
    if approval:
        approval.status = "rejected"
        approval.decided_by = current_user.id
        approval.decision_note = pr.review_comment
        approval.decided_at = now

    run_allowlisted_sandbox_command("git_checkout_main")
    append_audit_event(
        db,
        case_id=pr.case_id,
        actor_type="user",
        actor_id=current_user.id,
        action="pr.rejected",
        entity_type="pr_proposal",
        entity_id=pr.id,
        before={"status": "pending_review"},
        after={"status": "rejected"},
        reason=pr.review_comment,
    )
    db.commit()

    return {"pr_id": pr.id, "status": pr.status}
