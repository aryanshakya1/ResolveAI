"""PRD management, 17-section editing, versioning, diffs, stakeholder comments, and approval APIs."""

from datetime import datetime, timezone
import json
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.api.cases import _ensure_case_access, _user_can_access_case
from backend.app.auth.rbac import get_current_user, require_roles
from backend.app.db.models import (
    ApprovalRequest,
    Case,
    Notification,
    PrdComment,
    PrdVersion,
    RequirementConflict,
    RequirementDecision,
    User,
)
from backend.app.db.session import append_audit_event, get_db
from backend.app.services.prd_engine import (
    PRD_SECTIONS,
    SECTION_LABELS,
    check_mandatory_org_rules,
    compute_prd_diff,
    create_prd_version,
    create_tickets_for_approved_prd,
)

router = APIRouter(prefix="/api", tags=["PRDs & Decisions"])


class EditPrdRequest(BaseModel):
    title: str = Field(..., min_length=4, max_length=255)
    sections: dict[str, str]
    change_summary: str = Field(..., min_length=3, max_length=500)


class AddCommentRequest(BaseModel):
    section: str = Field(default="general", max_length=80)
    comment_text: str = Field(..., min_length=1, max_length=2000)


class ApprovePrdRequest(BaseModel):
    comment: str | None = Field(default=None, max_length=1000)


def _serialize_prd(prd: PrdVersion, users: dict[str, User], comments: list[PrdComment]) -> dict:
    return {
        "id": prd.id,
        "case_id": prd.case_id,
        "version_number": prd.version_number,
        "title": prd.title,
        "status": prd.status,
        "sections": json.loads(prd.content_json),
        "markdown_rendered": prd.markdown_rendered,
        "change_summary": prd.change_summary,
        "created_by": prd.created_by,
        "created_by_name": users[prd.created_by].name if prd.created_by in users else prd.created_by,
        "approved_by": prd.approved_by,
        "approved_by_name": users[prd.approved_by].name if prd.approved_by and prd.approved_by in users else None,
        "approved_at": prd.approved_at.isoformat() if prd.approved_at else None,
        "created_at": prd.created_at.isoformat(),
        "comments": [
            {
                "id": cm.id,
                "author_id": cm.author_id,
                "author_name": users[cm.author_id].name if cm.author_id in users else cm.author_id,
                "author_role": users[cm.author_id].role if cm.author_id in users else "user",
                "section": cm.section,
                "comment_text": cm.comment_text,
                "created_at": cm.created_at.isoformat(),
            }
            for cm in comments
        ],
    }


@router.get("/prds/sections-schema")
def get_prd_sections_schema(current_user: User = Depends(get_current_user)) -> dict:
    _ = current_user
    return {
        "sections": [{"key": k, "label": SECTION_LABELS[k]} for k in PRD_SECTIONS],
    }


@router.get("/prds")
def list_prds(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """List latest PRDs across accessible cases."""
    prds = db.query(PrdVersion).order_by(PrdVersion.created_at.desc()).all()
    users = {u.id: u for u in db.query(User).all()}
    items = []
    for p in prds:
        case = db.get(Case, p.case_id)
        if case and _user_can_access_case(db, case, current_user):
            comments = db.query(PrdComment).filter(PrdComment.prd_version_id == p.id).order_by(PrdComment.created_at).all()
            items.append(_serialize_prd(p, users, comments))
    return {"prds": items}


@router.get("/cases/{case_id}/prds")
def get_case_prds(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return all PRD versions, comments, requirement decisions, and conflicts for a case."""
    case = _ensure_case_access(db, case_id, current_user)
    users = {u.id: u for u in db.query(User).all()}
    prds = (
        db.query(PrdVersion)
        .filter(PrdVersion.case_id == case.id)
        .order_by(PrdVersion.version_number.desc())
        .all()
    )
    decisions = (
        db.query(RequirementDecision)
        .filter(RequirementDecision.case_id == case.id)
        .order_by(RequirementDecision.created_at.asc())
        .all()
    )
    conflicts = (
        db.query(RequirementConflict)
        .filter(RequirementConflict.case_id == case.id)
        .order_by(RequirementConflict.created_at.desc())
        .all()
    )

    prd_list = []
    for p in prds:
        comments = db.query(PrdComment).filter(PrdComment.prd_version_id == p.id).order_by(PrdComment.created_at).all()
        prd_list.append(_serialize_prd(p, users, comments))

    return {
        "case_id": case.id,
        "prds": prd_list,
        "decisions": [
            {
                "id": d.id,
                "decision_key": d.decision_key,
                "topic": d.topic,
                "statement": d.statement,
                "stakeholder_id": d.stakeholder_id,
                "stakeholder_name": users[d.stakeholder_id].name if d.stakeholder_id in users else d.stakeholder_id,
                "status": d.status,
                "rationale": d.rationale,
                "created_at": d.created_at.isoformat(),
            }
            for d in decisions
        ],
        "conflicts": [
            {
                "id": cf.id,
                "conflict_key": cf.conflict_key,
                "existing_decision_id": cf.existing_decision_id,
                "conflicting_stakeholder_id": cf.conflicting_stakeholder_id,
                "conflicting_stakeholder_name": users[cf.conflicting_stakeholder_id].name
                if cf.conflicting_stakeholder_id in users
                else cf.conflicting_stakeholder_id,
                "conflicting_statement": cf.conflicting_statement,
                "analysis": json.loads(cf.analysis_and_options_json),
                "status": cf.status,
                "resolution_note": cf.resolution_note,
                "resolved_at": cf.resolved_at.isoformat() if cf.resolved_at else None,
                "created_at": cf.created_at.isoformat(),
            }
            for cf in conflicts
        ],
    }


@router.get("/prds/{prd_id}/versions")
def get_prd_versions(
    prd_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    prd = db.get(PrdVersion, prd_id)
    if not prd:
        raise HTTPException(status_code=404, detail="PRD not found.")
    _ensure_case_access(db, prd.case_id, current_user)
    users = {u.id: u for u in db.query(User).all()}
    versions = (
        db.query(PrdVersion)
        .filter(PrdVersion.case_id == prd.case_id)
        .order_by(PrdVersion.version_number.desc())
        .all()
    )
    return {
        "versions": [
            _serialize_prd(
                v,
                users,
                db.query(PrdComment).filter(PrdComment.prd_version_id == v.id).order_by(PrdComment.created_at).all(),
            )
            for v in versions
        ]
    }


@router.get("/prds/{prd_id}/diff")
def diff_prd_versions(
    prd_id: str,
    other_id: str = Query(..., description="Older PRD version ID to compare against"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    v_new = db.get(PrdVersion, prd_id)
    v_old = db.get(PrdVersion, other_id)
    if not v_new or not v_old or v_new.case_id != v_old.case_id:
        raise HTTPException(status_code=404, detail="PRD versions not found for comparison.")
    _ensure_case_access(db, v_new.case_id, current_user)
    return {
        "old_version": v_old.version_number,
        "new_version": v_new.version_number,
        "sections": compute_prd_diff(v_old, v_new),
    }


@router.patch("/cases/{case_id}/prds")
def edit_prd_create_version(
    case_id: str,
    body: EditPrdRequest,
    current_user: User = Depends(require_roles("product_manager", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    """Create a new versioned PRD snapshot from PM/Admin edits without overwriting history."""
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found.")

    open_conflicts = (
        db.query(RequirementConflict)
        .filter(RequirementConflict.case_id == case.id, RequirementConflict.status == "open")
        .count()
    )
    if open_conflicts > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot edit PRD while open stakeholder conflicts exist. Resolve conflicts first.",
        )

    try:
        prd = create_prd_version(
            db,
            case=case,
            title=body.title,
            sections=body.sections,
            created_by=current_user.id,
            change_summary=body.change_summary,
            status="pending_approval",
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    db.commit()
    users = {u.id: u for u in db.query(User).all()}
    return {"prd": _serialize_prd(prd, users, [])}


@router.post("/prds/{prd_id}/comments", status_code=status.HTTP_201_CREATED)
def add_prd_comment(
    prd_id: str,
    body: AddCommentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    prd = db.get(PrdVersion, prd_id)
    if not prd:
        raise HTTPException(status_code=404, detail="PRD not found.")
    _ensure_case_access(db, prd.case_id, current_user)

    comment = PrdComment(
        prd_version_id=prd.id,
        case_id=prd.case_id,
        author_id=current_user.id,
        section=body.section.strip() or "general",
        comment_text=body.comment_text.strip(),
    )
    db.add(comment)
    db.flush()
    append_audit_event(
        db,
        case_id=prd.case_id,
        actor_type="user",
        actor_id=current_user.id,
        action="prd.comment_added",
        entity_type="prd_comment",
        entity_id=comment.id,
        after={"prd_version": prd.version_number, "section": comment.section},
        reason="Stakeholder commented on PRD",
    )
    db.commit()
    return {
        "comment": {
            "id": comment.id,
            "author_id": current_user.id,
            "author_name": current_user.name,
            "author_role": current_user.role,
            "section": comment.section,
            "comment_text": comment.comment_text,
            "created_at": comment.created_at.isoformat(),
        }
    }


@router.post("/prds/{prd_id}/approve")
def approve_prd(
    prd_id: str,
    body: ApprovePrdRequest,
    current_user: User = Depends(require_roles("product_manager", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    """Approve a PRD version (blocked if open conflicts or mandatory privacy violations exist)."""
    prd = db.get(PrdVersion, prd_id)
    if not prd:
        raise HTTPException(status_code=404, detail="PRD not found.")

    open_conflicts = (
        db.query(RequirementConflict)
        .filter(RequirementConflict.case_id == prd.case_id, RequirementConflict.status == "open")
        .count()
    )
    if open_conflicts > 0:
        raise HTTPException(status_code=409, detail="Resolve open stakeholder conflicts before approving PRD.")

    violates, _rule, reason = check_mandatory_org_rules(db, prd.markdown_rendered)
    if violates:
        append_audit_event(
            db,
            case_id=prd.case_id,
            actor_type="user",
            actor_id=current_user.id,
            action="compliance.bypass_blocked",
            entity_type="prd_version",
            entity_id=prd.id,
            reason=reason,
        )
        db.commit()
        raise HTTPException(status_code=403, detail=reason)

    now = datetime.now(timezone.utc)
    prd.status = "approved"
    prd.approved_by = current_user.id
    prd.approved_at = now

    ap = (
        db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.target_entity_type == "prd_version",
            ApprovalRequest.target_entity_id == prd.id,
            ApprovalRequest.status == "pending",
        )
        .first()
    )
    if ap:
        ap.status = "approved"
        ap.decided_by = current_user.id
        ap.decision_note = body.comment or "PRD approved"
        ap.decided_at = now

    case = db.get(Case, prd.case_id)
    tickets = create_tickets_for_approved_prd(db, case=case, prd=prd, approved_by=current_user)
    case.status = "in_delivery"
    case.updated_at = now

    db.add(
        Notification(
            user_id=case.created_by,
            case_id=case.id,
            title=f"PRD v{prd.version_number} Approved: {case.case_key}",
            body=f"Approved by {current_user.name}; created ticket {tickets[0].ticket_key}.",
            channel="in_app",
        )
    )

    append_audit_event(
        db,
        case_id=case.id,
        actor_type="user",
        actor_id=current_user.id,
        action="prd.approved",
        entity_type="prd_version",
        entity_id=prd.id,
        after={"version_number": prd.version_number, "tickets": [t.ticket_key for t in tickets]},
        reason=body.comment or "PRD approved by Product Manager",
    )
    db.commit()
    return {
        "prd_id": prd.id,
        "status": prd.status,
        "tickets_created": [t.ticket_key for t in tickets],
    }
