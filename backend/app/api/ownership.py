"""Ownership, Ticket Blockers, Follow-up Scheduler, Notifications & Post-Delivery Validation APIs."""

from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.api.cases import _ensure_case_access
from backend.app.auth.rbac import get_current_user, require_roles
from backend.app.config import settings
from backend.app.db.models import (
    Case,
    EngineeringTicket,
    FollowupJob,
    Notification,
    User,
)
from backend.app.db.session import append_audit_event, get_db
from backend.app.services.followups import (
    run_due_followup_jobs,
    schedule_followup_job,
    validate_case_delivery,
)

router = APIRouter(prefix="/api", tags=["Ownership & Follow-ups"])


class AssignCaseRequest(BaseModel):
    owner_user_id: str


class UpdateTicketRequest(BaseModel):
    status: str | None = None
    blocker_reason: str | None = None
    assignee_id: str | None = None


class ScheduleFollowupRequest(BaseModel):
    case_id: str
    job_type: str = Field(..., description="nudge_approval | check_blocker | requester_update | post_delivery_validation")
    target_user_id: str | None = None
    ticket_id: str | None = None
    approval_id: str | None = None
    due_in_seconds: int = Field(default=0, ge=0, le=86400)


class ValidateDeliveryRequest(BaseModel):
    confirmed: bool
    feedback_note: str = Field(..., min_length=3, max_length=2000)


@router.get("/ownership/overview")
def get_ownership_overview(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return owned/overdue cases, tickets with blockers, follow-up jobs, and user notifications."""
    users = {u.id: u for u in db.query(User).all()}
    now = datetime.now(timezone.utc)

    cases = db.query(Case).order_by(Case.updated_at.desc()).all()
    if current_user.role == "requester":
        cases = [c for c in cases if c.created_by == current_user.id]

    case_items = []
    for c in cases:
        updated = c.updated_at if c.updated_at.tzinfo else c.updated_at.replace(tzinfo=timezone.utc)
        is_overdue = c.status not in {"resolved", "closed"} and (now - updated) > timedelta(hours=24)
        case_items.append(
            {
                "id": c.id,
                "case_key": c.case_key,
                "title": c.title,
                "status": c.status,
                "priority": c.priority,
                "assigned_owner_id": c.assigned_owner_id,
                "assigned_owner_name": users[c.assigned_owner_id].name if c.assigned_owner_id in users else None,
                "created_by_name": users[c.created_by].name if c.created_by in users else c.created_by,
                "is_overdue": is_overdue,
                "updated_at": c.updated_at.isoformat(),
            }
        )

    tickets = db.query(EngineeringTicket).order_by(EngineeringTicket.updated_at.desc()).all()
    jobs = db.query(FollowupJob).order_by(FollowupJob.created_at.desc()).limit(40).all()
    notifs = (
        db.query(Notification)
        .filter(Notification.user_id == current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(30)
        .all()
    )

    return {
        "scheduler_interval_seconds": settings.scheduler_poll_interval_seconds,
        "cases": case_items,
        "tickets": [
            {
                "id": t.id,
                "case_id": t.case_id,
                "ticket_key": t.ticket_key,
                "title": t.title,
                "ticket_type": t.ticket_type,
                "priority": t.priority,
                "status": t.status,
                "blocker_reason": t.blocker_reason,
                "assignee_name": users[t.assignee_id].name if t.assignee_id in users else None,
            }
            for t in tickets
        ],
        "followup_jobs": [
            {
                "id": j.id,
                "case_id": j.case_id,
                "job_type": j.job_type,
                "status": j.status,
                "result_note": j.result_note,
                "scheduled_for": j.scheduled_for.isoformat(),
                "executed_at": j.executed_at.isoformat() if j.executed_at else None,
            }
            for j in jobs
        ],
        "notifications": [
            {
                "id": n.id,
                "case_id": n.case_id,
                "title": n.title,
                "body": n.body,
                "channel": f"{n.channel} (simulated_internal)",
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat(),
            }
            for n in notifs
        ],
    }


@router.post("/cases/{case_id}/assign")
def assign_case_owner(
    case_id: str,
    body: AssignCaseRequest,
    current_user: User = Depends(require_roles("product_manager", "engineer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found.")
    owner = db.get(User, body.owner_user_id)
    if not owner:
        raise HTTPException(status_code=404, detail="Target owner user not found.")

    prev_owner = case.assigned_owner_id
    case.assigned_owner_id = owner.id
    case.updated_at = datetime.now(timezone.utc)

    db.add(
        Notification(
            user_id=owner.id,
            case_id=case.id,
            title=f"[Simulated Internal Assignment] {case.case_key}",
            body=f"Assigned to you by {current_user.name}: {case.title}",
            channel="in_app",
        )
    )
    append_audit_event(
        db,
        case_id=case.id,
        actor_type="user",
        actor_id=current_user.id,
        action="case.assigned",
        entity_type="case",
        entity_id=case.id,
        before={"assigned_owner_id": prev_owner},
        after={"assigned_owner_id": owner.id},
        reason=f"Assigned ownership to {owner.name}",
    )
    db.commit()
    return {"case_id": case.id, "assigned_owner_id": owner.id, "assigned_owner_name": owner.name}


@router.patch("/ownership/tickets/{ticket_id}")
def update_ticket_status(
    ticket_id: str,
    body: UpdateTicketRequest,
    current_user: User = Depends(require_roles("product_manager", "engineer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    tk = db.get(EngineeringTicket, ticket_id)
    if not tk:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    before = {"status": tk.status, "blocker_reason": tk.blocker_reason}
    if body.status is not None:
        tk.status = body.status
    if body.blocker_reason is not None:
        tk.blocker_reason = body.blocker_reason
    if body.assignee_id is not None:
        tk.assignee_id = body.assignee_id or None
    tk.updated_at = datetime.now(timezone.utc)

    if tk.status == "blocked":
        schedule_followup_job(
            db,
            case_id=tk.case_id,
            job_type="check_blocker",
            ticket_id=tk.id,
            target_user_id=tk.assignee_id,
        )

    append_audit_event(
        db,
        case_id=tk.case_id,
        actor_type="user",
        actor_id=current_user.id,
        action="ticket.updated",
        entity_type="engineering_ticket",
        entity_id=tk.ticket_key,
        before=before,
        after={"status": tk.status, "blocker_reason": tk.blocker_reason},
        reason="Ticket ownership/status updated",
    )
    db.commit()
    return {"ticket_key": tk.ticket_key, "status": tk.status}


@router.post("/ownership/followups", status_code=status.HTTP_201_CREATED)
def create_followup_endpoint(
    body: ScheduleFollowupRequest,
    current_user: User = Depends(require_roles("product_manager", "engineer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    _ = current_user
    if not db.get(Case, body.case_id):
        raise HTTPException(status_code=404, detail="Case not found.")
    sched_time = datetime.now(timezone.utc) + timedelta(seconds=body.due_in_seconds)
    job, created = schedule_followup_job(
        db,
        case_id=body.case_id,
        job_type=body.job_type,
        target_user_id=body.target_user_id,
        scheduled_for=sched_time,
        ticket_id=body.ticket_id,
        approval_id=body.approval_id,
    )
    db.commit()
    return {"job_id": job.id, "created": created, "duplicate_prevented": not created}


@router.post("/ownership/scheduler/run")
def trigger_scheduler_manually(
    current_user: User = Depends(require_roles("product_manager", "engineer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    """Manually trigger due follow-up jobs immediately (for live demos and tests)."""
    _ = current_user
    return run_due_followup_jobs(db)


@router.post("/ownership/notifications/{notif_id}/read")
def mark_notification_read(
    notif_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    notif = db.get(Notification, notif_id)
    if not notif or notif.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Notification not found.")
    notif.is_read = True
    db.commit()
    return {"id": notif.id, "is_read": True}


@router.post("/cases/{case_id}/validate-delivery")
def validate_delivery_endpoint(
    case_id: str,
    body: ValidateDeliveryRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Post-delivery validation: confirm fix (closed) or reopen if issue persists."""
    case = _ensure_case_access(db, case_id, current_user)
    if current_user.id != case.created_by and current_user.role not in {"product_manager", "admin"}:
        raise HTTPException(status_code=403, detail="Only original requester or PM/Admin can validate delivery.")
    try:
        return validate_case_delivery(
            db,
            case=case,
            actor=current_user,
            confirmed=body.confirmed,
            feedback_note=body.feedback_note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
