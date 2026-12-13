"""Real database-computed dashboard overview metrics and activity feed."""

import json
from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.auth.rbac import get_current_user
from backend.app.db.models import (
    AgentRun,
    ApprovalRequest,
    AuditEvent,
    Case,
    PrdVersion,
    User,
)
from backend.app.db.session import get_db

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])


@router.get("/overview")
def get_dashboard_overview(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Compute all overview statistics, distributions, and feeds strictly from SQLite records."""
    users = {u.id: u for u in db.query(User).all()}

    total_requests = db.query(func.count(Case.id)).scalar() or 0
    open_bugs = (
        db.query(func.count(Case.id))
        .filter(
            Case.current_category == "bug",
            ~Case.status.in_(["resolved", "closed"]),
        )
        .scalar()
        or 0
    )
    active_prds = (
        db.query(func.count(func.distinct(PrdVersion.case_id)))
        .filter(PrdVersion.status.in_(["draft", "pending_approval", "approved", "conflicted"]))
        .scalar()
        or 0
    )
    resolved_cases = (
        db.query(Case)
        .filter(Case.status.in_(["resolved", "closed"]))
        .order_by(Case.updated_at.desc())
        .all()
    )
    resolved_autonomously = sum(1 for c in resolved_cases if c.assigned_owner_id is None)

    pending_approvals = (
        db.query(func.count(ApprovalRequest.id))
        .filter(ApprovalRequest.status == "pending")
        .scalar()
        or 0
    )
    escalated_issues = (
        db.query(func.count(Case.id))
        .filter(Case.status == "escalated")
        .scalar()
        or 0
    )

    avg_resolution_hours: float | None = None
    if resolved_cases:
        durations_hours = [
            max(0.0, (c.updated_at - c.created_at).total_seconds() / 3600.0)
            for c in resolved_cases
            if c.updated_at and c.created_at
        ]
        if durations_hours:
            avg_resolution_hours = round(sum(durations_hours) / len(durations_hours), 2)

    finished_runs = db.query(AgentRun).filter(AgentRun.status != "running").all()
    ai_success_rate: float | None = None
    if finished_runs:
        succeeded = sum(1 for r in finished_runs if r.status in {"completed", "awaiting_human"})
        ai_success_rate = round((succeeded / len(finished_runs)) * 100.0, 1)

    status_rows = db.query(Case.status, func.count(Case.id)).group_by(Case.status).all()
    status_distribution = [{"status": s, "count": cnt} for s, cnt in status_rows]

    category_rows = (
        db.query(Case.current_category, func.count(Case.id))
        .group_by(Case.current_category)
        .all()
    )
    category_distribution = [
        {"category": cat or "unclassified", "count": cnt} for cat, cnt in category_rows
    ]

    recent_audit = (
        db.query(AuditEvent)
        .order_by(AuditEvent.created_at.desc())
        .limit(10)
        .all()
    )
    pending_approval_rows = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.status == "pending")
        .order_by(ApprovalRequest.created_at.desc())
        .limit(10)
        .all()
    )
    recent_runs = (
        db.query(AgentRun)
        .order_by(AgentRun.started_at.desc())
        .limit(10)
        .all()
    )

    return {
        "viewer_role": current_user.role,
        "kpis": {
            "total_requests": total_requests,
            "open_bugs": open_bugs,
            "active_prds": active_prds,
            "resolved_autonomously": resolved_autonomously,
            "pending_approvals": pending_approvals,
            "escalated_issues": escalated_issues,
            "avg_resolution_hours": avg_resolution_hours,
            "ai_success_rate": ai_success_rate,
        },
        "status_distribution": status_distribution,
        "category_distribution": category_distribution,
        "recent_activity": [
            {
                "id": ev.id,
                "case_id": ev.case_id,
                "actor_type": ev.actor_type,
                "actor_name": users[ev.actor_id].name if ev.actor_id in users else ev.actor_id,
                "action": ev.action,
                "entity_type": ev.entity_type,
                "reason": ev.reason,
                "created_at": ev.created_at.isoformat(),
            }
            for ev in recent_audit
        ],
        "recently_resolved": [
            {
                "id": c.id,
                "case_key": c.case_key,
                "title": c.title,
                "current_category": c.current_category,
                "status": c.status,
                "updated_at": c.updated_at.isoformat(),
            }
            for c in resolved_cases[:5]
        ],
        "pending_actions": [
            {
                "id": ap.id,
                "case_id": ap.case_id,
                "gate_type": ap.gate_type,
                "required_role": ap.required_role,
                "summary": ap.summary,
                "created_at": ap.created_at.isoformat(),
            }
            for ap in pending_approval_rows
        ],
        "agent_executions": [
            {
                "id": r.id,
                "case_id": r.case_id,
                "mode_start": r.mode_start,
                "mode_end": r.mode_end,
                "model_tier": r.model_tier,
                "status": r.status,
                "total_tokens": r.total_tokens,
                "total_cost_usd": r.total_cost_usd,
                "total_latency_ms": r.total_latency_ms,
                "started_at": r.started_at.isoformat(),
            }
            for r in recent_runs
        ],
    }
