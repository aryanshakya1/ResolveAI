"""Ownership follow-up scheduler (15s polling), internal notifications, and post-delivery validation."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.db.models import (
    ApprovalRequest,
    Case,
    CaseWorkingMemory,
    EngineeringTicket,
    FollowupJob,
    Notification,
    User,
)
from backend.app.db.session import SessionLocal, append_audit_event


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def schedule_followup_job(
    db: Session,
    *,
    case_id: str,
    job_type: str,
    target_user_id: str | None = None,
    scheduled_for: datetime | None = None,
    ticket_id: str | None = None,
    approval_id: str | None = None,
) -> tuple[FollowupJob, bool]:
    """Schedule a follow-up job while preventing duplicate pending reminders."""
    existing_q = db.query(FollowupJob).filter(
        FollowupJob.case_id == case_id,
        FollowupJob.job_type == job_type,
        FollowupJob.status == "pending",
    )
    if approval_id:
        existing_q = existing_q.filter(FollowupJob.approval_id == approval_id)
    if ticket_id:
        existing_q = existing_q.filter(FollowupJob.ticket_id == ticket_id)

    existing = existing_q.first()
    if existing:
        return existing, False

    job = FollowupJob(
        case_id=case_id,
        ticket_id=ticket_id,
        approval_id=approval_id,
        job_type=job_type,
        target_user_id=target_user_id,
        scheduled_for=scheduled_for or datetime.now(timezone.utc),
        status="pending",
    )
    db.add(job)
    db.flush()
    return job, True


def run_due_followup_jobs(db: Session, *, now: datetime | None = None) -> dict:
    """Execute all due follow-up jobs and emit simulated internal notifications."""
    ref_now = _as_utc(now or datetime.now(timezone.utc))
    due_jobs = (
        db.query(FollowupJob)
        .filter(FollowupJob.status == "pending")
        .order_by(FollowupJob.scheduled_for.asc())
        .all()
    )

    executed_count = 0
    notifications_sent = 0

    for job in due_jobs:
        if _as_utc(job.scheduled_for) > ref_now:
            continue

        case = db.get(Case, job.case_id)
        if not case:
            job.status = "cancelled"
            job.result_note = "Case no longer exists"
            job.executed_at = ref_now
            continue

        recipient_id = job.target_user_id or case.assigned_owner_id or case.created_by
        notif_title = f"[Simulated Internal Reminder] {case.case_key}: {job.job_type}"
        notif_body = f"Follow-up for '{case.title}' (status: {case.status})."

        if job.job_type == "nudge_approval" and job.approval_id:
            ap = db.get(ApprovalRequest, job.approval_id)
            if not ap or ap.status != "pending":
                job.status = "cancelled"
                job.result_note = "Approval already decided"
                job.executed_at = ref_now
                continue
            approver = db.query(User).filter(User.role == ap.required_role).first()
            recipient_id = job.target_user_id or (approver.id if approver else recipient_id)
            notif_title = f"[Simulated Internal Reminder] Pending {ap.gate_type}: {case.case_key}"
            notif_body = f"Reminder: '{ap.summary}' is awaiting {ap.required_role} review."
        elif job.job_type == "check_blocker" and job.ticket_id:
            tk = db.get(EngineeringTicket, job.ticket_id)
            if tk:
                notif_title = f"[Simulated Internal Reminder] Blocker Check {tk.ticket_key}"
                notif_body = f"Ticket {tk.ticket_key} ({tk.status}): {tk.blocker_reason or 'Check progress'}"
        elif job.job_type == "post_delivery_validation":
            recipient_id = case.created_by
            notif_title = f"[Simulated Internal Reminder] Confirm Fix: {case.case_key}"
            notif_body = f"Please validate whether '{case.title}' resolved the issue or reopen it."

        db.add(
            Notification(
                user_id=recipient_id,
                case_id=case.id,
                title=notif_title,
                body=notif_body,
                channel="in_app",
            )
        )
        notifications_sent += 1

        job.status = "executed"
        job.result_note = f"Internal notification queued for {recipient_id}"
        job.executed_at = ref_now
        executed_count += 1

        append_audit_event(
            db,
            case_id=case.id,
            actor_type="scheduler",
            actor_id="followup_scheduler",
            action="followup.executed",
            entity_type="followup_job",
            entity_id=job.id,
            after={"job_type": job.job_type, "recipient_id": recipient_id, "simulated_internal": True},
            reason=notif_body,
        )

    db.commit()
    return {"executed": executed_count, "notifications_created": notifications_sent}


def validate_case_delivery(
    db: Session,
    *,
    case: Case,
    actor: User,
    confirmed: bool,
    feedback_note: str,
) -> dict:
    """Confirm resolution (closed) or reopen case when issue persists, preserving resolution history."""
    if case.status not in {"resolved", "awaiting_validation"}:
        raise ValueError(f"Case must be 'resolved' or 'awaiting_validation' to validate (current: '{case.status}').")

    now = datetime.now(timezone.utc)
    tickets = db.query(EngineeringTicket).filter(EngineeringTicket.case_id == case.id).all()

    if confirmed:
        case.status = "closed"
        case.updated_at = now
        for t in tickets:
            if t.status in {"open", "in_progress", "awaiting_validation"}:
                t.status = "done"
                t.updated_at = now

        append_audit_event(
            db,
            case_id=case.id,
            actor_type="user",
            actor_id=actor.id,
            action="delivery.validated",
            entity_type="case",
            entity_id=case.id,
            before={"status": "resolved"},
            after={"status": "closed"},
            reason=feedback_note,
        )
        db.commit()
        return {"case_status": "closed", "reopened": False, "note": feedback_note}

    # Issue persisted -> reopen case and tickets while preserving prior PR/PRD history
    prev_status = case.status
    case.status = "reopened"
    case.updated_at = now
    for t in tickets:
        t.status = "reopened"
        t.blocker_reason = f"Reopened during post-delivery validation: {feedback_note}"
        t.updated_at = now

    mem = db.get(CaseWorkingMemory, case.id)
    if mem:
        facts = json.loads(mem.known_facts_json)
        facts.append(
            {
                "fact": f"Post-delivery validation failed ({actor.name}): {feedback_note}",
                "source": "requester_validation",
                "confidence": 1.0,
                "added_at": now.isoformat(),
            }
        )
        mem.known_facts_json = json.dumps(facts)
        mem.updated_at = now

    engineer = db.query(User).filter(User.role == "engineer").first()
    notify_id = case.assigned_owner_id or (engineer.id if engineer else case.created_by)
    db.add(
        Notification(
            user_id=notify_id,
            case_id=case.id,
            title=f"[Simulated Internal Alert] Case Reopened: {case.case_key}",
            body=f"{actor.name} reported issue persists: {feedback_note}",
            channel="in_app",
        )
    )

    append_audit_event(
        db,
        case_id=case.id,
        actor_type="user",
        actor_id=actor.id,
        action="case.reopened",
        entity_type="case",
        entity_id=case.id,
        before={"status": prev_status},
        after={"status": "reopened"},
        reason=feedback_note,
    )
    db.commit()
    return {"case_status": "reopened", "reopened": True, "note": feedback_note}


async def scheduler_background_loop(stop_event: asyncio.Event) -> None:
    """Background asyncio scheduler polling followup_jobs every 15 seconds."""
    interval = max(5, settings.scheduler_poll_interval_seconds)
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
            break
        except asyncio.TimeoutError:
            db = SessionLocal()
            try:
                run_due_followup_jobs(db)
            except Exception:
                db.rollback()
            finally:
                db.close()
