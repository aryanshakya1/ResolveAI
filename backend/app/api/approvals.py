"""Unified Human-in-the-Loop (HITL) Approval & Conflict Resolution endpoints."""

from datetime import datetime, timezone
import json
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.api.cases import _user_can_access_case
from backend.app.api.investigations import PrDecisionRequest, approve_and_merge_pr, reject_pr
from backend.app.api.prds import ApprovePrdRequest, approve_prd
from backend.app.auth.rbac import get_current_user
from backend.app.db.models import (
    ApprovalRequest,
    Case,
    PrdVersion,
    RequirementConflict,
    RequirementDecision,
    User,
)
from backend.app.db.session import append_audit_event, get_db
from backend.app.services.prd_engine import (
    create_prd_version,
    resolve_conflict_decision,
)

router = APIRouter(prefix="/api/approvals", tags=["Approvals & Conflicts"])


class ApprovalActionRequest(BaseModel):
    comment: str | None = Field(default=None, max_length=1000)
    resolution_type: str | None = Field(default=None, description="keep_existing | adopt_new | compromise")
    resolution_note: str | None = Field(default=None, max_length=1500)


@router.get("")
def list_approvals(
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """List HITL approval gates across accessible cases, enriched with conflict/PR/PRD context."""
    q = db.query(ApprovalRequest)
    if status_filter:
        q = q.filter(ApprovalRequest.status == status_filter)
    rows = q.order_by(ApprovalRequest.created_at.desc()).all()

    users = {u.id: u for u in db.query(User).all()}
    items = []
    for ap in rows:
        case = db.get(Case, ap.case_id)
        if not case or not _user_can_access_case(db, case, current_user):
            continue

        extra: dict = {}
        if ap.target_entity_type == "requirement_conflict":
            cf = db.get(RequirementConflict, ap.target_entity_id)
            if cf:
                dec = db.get(RequirementDecision, cf.existing_decision_id)
                extra["conflict"] = {
                    "id": cf.id,
                    "conflict_key": cf.conflict_key,
                    "status": cf.status,
                    "existing_decision_key": dec.decision_key if dec else None,
                    "existing_statement": dec.statement if dec else None,
                    "existing_stakeholder": users[dec.stakeholder_id].name if dec and dec.stakeholder_id in users else None,
                    "conflicting_statement": cf.conflicting_statement,
                    "conflicting_stakeholder": users[cf.conflicting_stakeholder_id].name
                    if cf.conflicting_stakeholder_id in users
                    else cf.conflicting_stakeholder_id,
                    "analysis": json.loads(cf.analysis_and_options_json),
                    "resolution_note": cf.resolution_note,
                }

        items.append(
            {
                "id": ap.id,
                "case_id": ap.case_id,
                "case_key": case.case_key,
                "case_title": case.title,
                "gate_type": ap.gate_type,
                "target_entity_type": ap.target_entity_type,
                "target_entity_id": ap.target_entity_id,
                "required_role": ap.required_role,
                "summary": ap.summary,
                "status": ap.status,
                "decided_by_name": users[ap.decided_by].name if ap.decided_by and ap.decided_by in users else None,
                "decision_note": ap.decision_note,
                "created_at": ap.created_at.isoformat(),
                **extra,
            }
        )
    return {"approvals": items}


@router.post("/{approval_id}/approve")
def approve_gate(
    approval_id: str,
    body: ApprovalActionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Execute an authorized HITL approval (enforcing RBAC and mandatory privacy precedence)."""
    ap = db.get(ApprovalRequest, approval_id)
    if not ap:
        raise HTTPException(status_code=404, detail="Approval request not found.")
    if ap.status != "pending":
        raise HTTPException(status_code=400, detail=f"Approval is already '{ap.status}'.")

    # Enforce required role (admin may act on PM/config approvals, engineer/admin on PRs)
    if current_user.role != ap.required_role and current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{current_user.role}' cannot approve '{ap.gate_type}' (requires '{ap.required_role}').",
        )

    if ap.gate_type == "merge_pr":
        return approve_and_merge_pr(
            ap.target_entity_id,
            PrDecisionRequest(comment=body.comment),
            current_user=current_user,
            db=db,
        )

    if ap.gate_type == "approve_prd":
        return approve_prd(
            ap.target_entity_id,
            ApprovePrdRequest(comment=body.comment),
            current_user=current_user,
            db=db,
        )

    if ap.gate_type == "resolve_conflict":
        cf = db.get(RequirementConflict, ap.target_entity_id)
        if not cf:
            raise HTTPException(status_code=404, detail="Conflict record not found.")
        res_type = body.resolution_type or "compromise"
        res_note = (body.resolution_note or body.comment or "").strip()
        if not res_note:
            raise HTTPException(status_code=400, detail="resolution_note is required to resolve a conflict.")

        try:
            final_dec = resolve_conflict_decision(
                db,
                conflict=cf,
                resolution_type=res_type,
                resolution_note=res_note,
                decided_by=current_user,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        now = datetime.now(timezone.utc)
        ap.status = "approved"
        ap.decided_by = current_user.id
        ap.decision_note = res_note
        ap.decided_at = now

        case = db.get(Case, ap.case_id)
        if case:
            case.status = "pm_discovery"
            case.updated_at = now
            # If a prior PRD existed, issue a new compliant PRD version reflecting resolved decision
            latest_prd = (
                db.query(PrdVersion)
                .filter(PrdVersion.case_id == case.id)
                .order_by(PrdVersion.version_number.desc())
                .first()
            )
            if latest_prd:
                sections = json.loads(latest_prd.content_json)
                sections["functional_requirements"] = (
                    f"{sections.get('functional_requirements', '')}\n\n"
                    f"[Resolved {cf.conflict_key} -> {final_dec.decision_key}]: {final_dec.statement}"
                ).strip()
                sections["open_questions_and_decisions"] = (
                    f"{sections.get('open_questions_and_decisions', '')}\n"
                    f"- {final_dec.decision_key}: {final_dec.statement}"
                ).strip()
                create_prd_version(
                    db,
                    case=case,
                    title=latest_prd.title,
                    sections=sections,
                    created_by=current_user.id,
                    change_summary=f"Resolved {cf.conflict_key} ({res_type}): {res_note}",
                    status="pending_approval",
                )

        db.commit()
        return {
            "approval_id": ap.id,
            "status": "approved",
            "conflict_status": cf.status,
            "final_decision_key": final_dec.decision_key,
        }

    ap.status = "approved"
    ap.decided_by = current_user.id
    ap.decision_note = body.comment or "Approved"
    ap.decided_at = datetime.now(timezone.utc)
    append_audit_event(
        db,
        case_id=ap.case_id,
        actor_type="user",
        actor_id=current_user.id,
        action="approval.approved",
        entity_type="approval_request",
        entity_id=ap.id,
        reason=ap.decision_note,
    )
    db.commit()
    return {"approval_id": ap.id, "status": "approved"}


@router.post("/{approval_id}/reject")
def reject_gate(
    approval_id: str,
    body: ApprovalActionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Reject a pending HITL approval request (RBAC enforced)."""
    ap = db.get(ApprovalRequest, approval_id)
    if not ap:
        raise HTTPException(status_code=404, detail="Approval request not found.")
    if ap.status != "pending":
        raise HTTPException(status_code=400, detail=f"Approval is already '{ap.status}'.")

    if current_user.role != ap.required_role and current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{current_user.role}' cannot reject '{ap.gate_type}'.",
        )

    if ap.gate_type == "merge_pr":
        return reject_pr(
            ap.target_entity_id,
            PrDecisionRequest(comment=body.comment),
            current_user=current_user,
            db=db,
        )

    now = datetime.now(timezone.utc)
    ap.status = "rejected"
    ap.decided_by = current_user.id
    ap.decision_note = body.comment or "Rejected"
    ap.decided_at = now

    if ap.gate_type == "resolve_conflict":
        cf = db.get(RequirementConflict, ap.target_entity_id)
        if cf:
            cf.status = "rejected"
            cf.resolution_note = ap.decision_note
            cf.resolved_by = current_user.id
            cf.resolved_at = now

    append_audit_event(
        db,
        case_id=ap.case_id,
        actor_type="user",
        actor_id=current_user.id,
        action="approval.rejected",
        entity_type="approval_request",
        entity_id=ap.id,
        reason=ap.decision_note,
    )
    db.commit()
    return {"approval_id": ap.id, "status": "rejected"}
