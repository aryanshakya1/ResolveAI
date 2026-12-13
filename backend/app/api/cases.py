"""Case / Request management, conversation messages, and structured context endpoints."""

from datetime import datetime, timezone
import json
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from backend.app.agent.orchestrator import AgentOrchestrator
from backend.app.auth.rbac import get_current_user, require_roles
from backend.app.db.models import (
    AgentRun,
    AgentStep,
    ApprovalRequest,
    AuditEvent,
    Case,
    CaseWorkingMemory,
    ClassificationHistory,
    Conversation,
    EngineeringTicket,
    Message,
    PrProposal,
    PrdVersion,
    RequirementConflict,
    RequirementDecision,
    User,
)
from backend.app.db.session import append_audit_event, get_db

router = APIRouter(prefix="/api/cases", tags=["Cases & Requests"])

VALID_STATUSES = {
    "intake",
    "investigating",
    "pm_discovery",
    "awaiting_human",
    "in_delivery",
    "awaiting_validation",
    "resolved",
    "reopened",
    "escalated",
    "closed",
}
VALID_PRIORITIES = {"low", "medium", "high", "critical"}
VALID_CATEGORIES = {"bug", "new_feature", "enhancement", "config_or_ops", "duplicate"}
VALID_DISPOSITIONS = {"standard", "intentional_compliance", "needs_clarification", "wont_fix"}


class CreateCaseRequest(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    description: str = Field(..., min_length=3, max_length=5000)
    priority: str = Field(default="medium")
    run_agent: bool = False


class UpdateCaseRequest(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    status: str | None = None
    priority: str | None = None
    assigned_owner_id: str | None = None
    current_category: str | None = None
    current_disposition: str | None = None


class PostMessageRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=5000)
    conversation_id: str | None = None
    run_agent: bool = False


class UpdateContextRequest(BaseModel):
    known_facts: list[dict] | None = None
    assumptions: list[dict] | None = None
    open_questions: list[dict] | None = None
    hypotheses: list[dict] | None = None
    missing_dimensions: list[str] | None = None
    sufficiency_score: float | None = Field(default=None, ge=0.0, le=1.0)


class AddParticipantRequest(BaseModel):
    user_id: str


def _next_case_key(db: Session) -> str:
    count = db.query(func.count(Case.id)).scalar() or 0
    candidate_num = 101 + count
    while db.query(Case).filter(Case.case_key == f"CASE-{candidate_num}").first() is not None:
        candidate_num += 1
    return f"CASE-{candidate_num}"


def _derive_title(description: str) -> str:
    first_line = description.strip().splitlines()[0].strip()
    if len(first_line) <= 72:
        return first_line
    return first_line[:69].rstrip() + "..."


def _user_can_access_case(db: Session, case: Case, user: User) -> bool:
    if user.role in {"product_manager", "engineer", "admin"}:
        return True
    if case.created_by == user.id or case.assigned_owner_id == user.id:
        return True
    convs = db.query(Conversation).filter(Conversation.case_id == case.id).all()
    for c in convs:
        if user.id in json.loads(c.participant_ids_json):
            return True
    return False


def _ensure_case_access(db: Session, case_id: str, user: User) -> Case:
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found.")
    if not _user_can_access_case(db, case, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this case.",
        )
    return case


def _serialize_case_summary(case: Case, user_map: dict[str, User]) -> dict:
    creator = user_map.get(case.created_by)
    owner = user_map.get(case.assigned_owner_id) if case.assigned_owner_id else None
    return {
        "id": case.id,
        "case_key": case.case_key,
        "title": case.title,
        "description": case.description,
        "status": case.status,
        "current_category": case.current_category,
        "current_disposition": case.current_disposition,
        "priority": case.priority,
        "current_mode": case.current_mode,
        "created_by": case.created_by,
        "created_by_name": creator.name if creator else case.created_by,
        "assigned_owner_id": case.assigned_owner_id,
        "assigned_owner_name": owner.name if owner else None,
        "created_at": case.created_at.isoformat(),
        "updated_at": case.updated_at.isoformat(),
    }


def _serialize_working_memory(mem: CaseWorkingMemory | None) -> dict:
    if not mem:
        return {
            "known_facts": [],
            "assumptions": [],
            "open_questions": [],
            "hypotheses": [],
            "missing_dimensions": [],
            "sufficiency_score": 0.0,
            "fix_attempts_count": 0,
            "updated_at": None,
        }
    return {
        "known_facts": json.loads(mem.known_facts_json),
        "assumptions": json.loads(mem.assumptions_json),
        "open_questions": json.loads(mem.open_questions_json),
        "hypotheses": json.loads(mem.hypotheses_json),
        "missing_dimensions": json.loads(mem.missing_dimensions_json),
        "sufficiency_score": mem.sufficiency_score,
        "fix_attempts_count": mem.fix_attempts_count,
        "updated_at": mem.updated_at.isoformat(),
    }


@router.get("")
def list_cases(
    status_filter: str | None = Query(default=None, alias="status"),
    category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """List cases visible to the authenticated user."""
    query = db.query(Case)
    if status_filter:
        query = query.filter(Case.status == status_filter)
    if category:
        query = query.filter(Case.current_category == category)
    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Case.case_key.ilike(pattern),
                Case.title.ilike(pattern),
                Case.description.ilike(pattern),
            )
        )

    cases = query.order_by(Case.updated_at.desc()).all()
    visible = [c for c in cases if _user_can_access_case(db, c, current_user)]
    users = {u.id: u for u in db.query(User).all()}
    return {"cases": [_serialize_case_summary(c, users) for c in visible]}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_case(
    body: CreateCaseRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Create a new problem/request case with initial conversation and working memory."""
    if body.priority not in VALID_PRIORITIES:
        raise HTTPException(status_code=400, detail=f"Invalid priority: {body.priority}")

    case_key = _next_case_key(db)
    title = body.title.strip() if body.title and body.title.strip() else _derive_title(body.description)

    case = Case(
        case_key=case_key,
        title=title,
        description=body.description.strip(),
        created_by=current_user.id,
        status="intake",
        priority=body.priority,
        current_mode="intake_triage",
    )
    db.add(case)
    db.flush()

    memory = CaseWorkingMemory(
        case_id=case.id,
        known_facts_json=json.dumps(
            [
                {
                    "fact": f"Initial report from {current_user.name} ({current_user.role}): {case.description}",
                    "source": "user",
                    "confidence": 1.0,
                    "added_at": datetime.now(timezone.utc).isoformat(),
                }
            ]
        ),
        missing_dimensions_json=json.dumps(["clarification_pending"]),
        sufficiency_score=0.2,
    )
    db.add(memory)

    conv = Conversation(
        case_id=case.id,
        title="Primary Intake Thread",
        participant_ids_json=json.dumps([current_user.id]),
    )
    db.add(conv)
    db.flush()

    msg = Message(
        conversation_id=conv.id,
        case_id=case.id,
        sender_type="user",
        sender_user_id=current_user.id,
        content=case.description,
        metadata_json=json.dumps({"initial_intake": True}),
    )
    db.add(msg)

    append_audit_event(
        db,
        case_id=case.id,
        actor_type="user",
        actor_id=current_user.id,
        action="case.created",
        entity_type="case",
        entity_id=case.id,
        after={"case_key": case.case_key, "status": case.status, "priority": case.priority},
        reason="User submitted natural-language request",
    )
    db.commit()

    agent_run_summary = None
    if body.run_agent:
        run, _ = AgentOrchestrator().run_case_turn(
            db,
            case=case,
            acting_user=current_user,
            conversation_id=conv.id,
            trigger_message_id=msg.id,
        )
        agent_run_summary = {"id": run.id, "status": run.status, "total_tokens": run.total_tokens}

    users = {u.id: u for u in db.query(User).all()}
    return {
        "case": _serialize_case_summary(case, users),
        "conversation_id": conv.id,
        "agent_run": agent_run_summary,
    }


@router.get("/{case_id}")
def get_case_detail(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return full case dossier, conversation history, context, and audit timeline."""
    case = _ensure_case_access(db, case_id, current_user)
    users = {u.id: u for u in db.query(User).all()}

    mem = db.get(CaseWorkingMemory, case.id)
    convs = db.query(Conversation).filter(Conversation.case_id == case.id).order_by(Conversation.created_at).all()
    msgs = db.query(Message).filter(Message.case_id == case.id).order_by(Message.created_at).all()
    cls_hist = (
        db.query(ClassificationHistory)
        .filter(ClassificationHistory.case_id == case.id)
        .order_by(ClassificationHistory.version.desc())
        .all()
    )
    audits = (
        db.query(AuditEvent)
        .filter(AuditEvent.case_id == case.id)
        .order_by(AuditEvent.created_at.desc())
        .all()
    )
    approvals = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.case_id == case.id)
        .order_by(ApprovalRequest.created_at.desc())
        .all()
    )
    tickets = (
        db.query(EngineeringTicket)
        .filter(EngineeringTicket.case_id == case.id)
        .order_by(EngineeringTicket.created_at.desc())
        .all()
    )
    pr_rows = (
        db.query(PrProposal)
        .filter(PrProposal.case_id == case.id)
        .order_by(PrProposal.created_at.desc())
        .all()
    )
    prd_rows = (
        db.query(PrdVersion)
        .filter(PrdVersion.case_id == case.id)
        .order_by(PrdVersion.version_number.desc())
        .all()
    )
    decisions = (
        db.query(RequirementDecision)
        .filter(RequirementDecision.case_id == case.id)
        .order_by(RequirementDecision.created_at)
        .all()
    )
    conflicts = (
        db.query(RequirementConflict)
        .filter(RequirementConflict.case_id == case.id)
        .order_by(RequirementConflict.created_at.desc())
        .all()
    )
    runs = (
        db.query(AgentRun)
        .filter(AgentRun.case_id == case.id)
        .order_by(AgentRun.started_at.desc())
        .limit(10)
        .all()
    )
    serialized_runs = []
    for r in runs:
        steps = (
            db.query(AgentStep)
            .filter(AgentStep.agent_run_id == r.id)
            .order_by(AgentStep.step_index.asc())
            .all()
        )
        serialized_runs.append(
            {
                "id": r.id,
                "mode_start": r.mode_start,
                "mode_end": r.mode_end,
                "model_tier": r.model_tier,
                "status": r.status,
                "total_tokens": r.total_tokens,
                "total_cost_usd": r.total_cost_usd,
                "total_latency_ms": r.total_latency_ms,
                "error_message": r.error_message,
                "started_at": r.started_at.isoformat(),
                "steps": [
                    {
                        "id": s.id,
                        "step_index": s.step_index,
                        "step_type": s.step_type,
                        "model_name": s.model_name,
                        "tool_name": s.tool_name,
                        "input": json.loads(s.input_json) if s.input_json else {},
                        "output": json.loads(s.output_json) if s.output_json else {},
                        "latency_ms": s.latency_ms,
                        "status": s.status,
                    }
                    for s in steps
                ],
            }
        )

    can_view_tech_details = current_user.role in {"engineer", "admin"}

    return {
        "case": _serialize_case_summary(case, users),
        "working_memory": _serialize_working_memory(mem),
        "conversations": [
            {
                "id": c.id,
                "title": c.title,
                "participant_ids": json.loads(c.participant_ids_json),
                "created_at": c.created_at.isoformat(),
            }
            for c in convs
        ],
        "messages": [
            {
                "id": m.id,
                "conversation_id": m.conversation_id,
                "sender_type": m.sender_type,
                "sender_user_id": m.sender_user_id,
                "sender_name": (users[m.sender_user_id].name if m.sender_user_id in users else "ResolveAI")
                if m.sender_type == "user"
                else "ResolveAI Agent",
                "sender_role": users[m.sender_user_id].role if m.sender_user_id in users else "agent",
                "content": m.content,
                "metadata": json.loads(m.metadata_json),
                "created_at": m.created_at.isoformat(),
            }
            for m in msgs
        ],
        "classification_history": [
            {
                "id": ch.id,
                "version": ch.version,
                "previous_category": ch.previous_category,
                "new_category": ch.new_category,
                "previous_disposition": ch.previous_disposition,
                "new_disposition": ch.new_disposition,
                "confidence": ch.confidence,
                "reasoning": ch.reasoning,
                "evidence_refs": json.loads(ch.evidence_refs_json),
                "triggered_by": ch.triggered_by,
                "created_at": ch.created_at.isoformat(),
            }
            for ch in cls_hist
        ],
        "audit_timeline": [
            {
                "id": a.id,
                "actor_type": a.actor_type,
                "actor_id": a.actor_id,
                "actor_name": users[a.actor_id].name if a.actor_id in users else a.actor_id,
                "action": a.action,
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "before": json.loads(a.before_json) if a.before_json else None,
                "after": json.loads(a.after_json) if a.after_json else None,
                "reason": a.reason,
                "created_at": a.created_at.isoformat(),
            }
            for a in audits
        ],
        "approvals": [
            {
                "id": ap.id,
                "gate_type": ap.gate_type,
                "required_role": ap.required_role,
                "summary": ap.summary,
                "status": ap.status,
                "created_at": ap.created_at.isoformat(),
            }
            for ap in approvals
        ],
        "tickets": [
            {
                "id": t.id,
                "ticket_key": t.ticket_key,
                "title": t.title,
                "ticket_type": t.ticket_type,
                "priority": t.priority,
                "status": t.status,
                "escalation_dossier": json.loads(t.escalation_dossier_json) if t.escalation_dossier_json else None,
                "created_at": t.created_at.isoformat(),
            }
            for t in tickets
        ],
        "pr_proposals": [
            {
                "id": pr.id,
                "branch_name": pr.branch_name,
                "title": pr.title,
                "root_cause_summary": pr.root_cause_summary,
                "files_changed": json.loads(pr.files_changed_json),
                "test_command": pr.test_command,
                "test_passed": pr.test_passed,
                "attempt_number": pr.attempt_number,
                "status": pr.status,
                "review_comment": pr.review_comment,
                "diff_patch": pr.diff_patch if can_view_tech_details else "[Restricted to Engineer/Admin]",
                "test_output": pr.test_output if can_view_tech_details else ("Tests passed" if pr.test_passed else "Tests failed"),
                "created_at": pr.created_at.isoformat(),
            }
            for pr in pr_rows
        ],
        "prds": [
            {
                "id": p.id,
                "version_number": p.version_number,
                "title": p.title,
                "status": p.status,
                "created_at": p.created_at.isoformat(),
            }
            for p in prd_rows
        ],
        "decisions_count": len(decisions),
        "open_conflicts_count": sum(1 for cf in conflicts if cf.status == "open"),
        "agent_runs": serialized_runs,
    }


@router.patch("/{case_id}")
def update_case(
    case_id: str,
    body: UpdateCaseRequest,
    current_user: User = Depends(require_roles("product_manager", "engineer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    """Update case status, priority, classification, or owner (PM/Engineer/Admin only)."""
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found.")

    before = {
        "title": case.title,
        "status": case.status,
        "priority": case.priority,
        "assigned_owner_id": case.assigned_owner_id,
        "current_category": case.current_category,
        "current_disposition": case.current_disposition,
    }

    if body.title is not None:
        case.title = body.title.strip()
    if body.status is not None:
        if body.status not in VALID_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid status: {body.status}")
        case.status = body.status
    if body.priority is not None:
        if body.priority not in VALID_PRIORITIES:
            raise HTTPException(status_code=400, detail=f"Invalid priority: {body.priority}")
        case.priority = body.priority
    if body.assigned_owner_id is not None:
        if body.assigned_owner_id == "":
            case.assigned_owner_id = None
        else:
            owner = db.get(User, body.assigned_owner_id)
            if not owner:
                raise HTTPException(status_code=400, detail="Assigned owner user not found.")
            case.assigned_owner_id = owner.id
    if body.current_category is not None:
        if body.current_category not in VALID_CATEGORIES:
            raise HTTPException(status_code=400, detail=f"Invalid category: {body.current_category}")
        case.current_category = body.current_category
    if body.current_disposition is not None:
        if body.current_disposition not in VALID_DISPOSITIONS:
            raise HTTPException(status_code=400, detail=f"Invalid disposition: {body.current_disposition}")
        case.current_disposition = body.current_disposition

    case.updated_at = datetime.now(timezone.utc)
    after = {
        "title": case.title,
        "status": case.status,
        "priority": case.priority,
        "assigned_owner_id": case.assigned_owner_id,
        "current_category": case.current_category,
        "current_disposition": case.current_disposition,
    }

    append_audit_event(
        db,
        case_id=case.id,
        actor_type="user",
        actor_id=current_user.id,
        action="case.updated",
        entity_type="case",
        entity_id=case.id,
        before=before,
        after=after,
        reason="Authorized case metadata/ownership update",
    )
    db.commit()

    users = {u.id: u for u in db.query(User).all()}
    return {"case": _serialize_case_summary(case, users)}


@router.get("/{case_id}/messages")
def get_case_messages(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Retrieve all conversation messages for a case."""
    case = _ensure_case_access(db, case_id, current_user)
    users = {u.id: u for u in db.query(User).all()}
    msgs = db.query(Message).filter(Message.case_id == case.id).order_by(Message.created_at).all()
    return {
        "messages": [
            {
                "id": m.id,
                "conversation_id": m.conversation_id,
                "sender_type": m.sender_type,
                "sender_user_id": m.sender_user_id,
                "sender_name": (users[m.sender_user_id].name if m.sender_user_id in users else "ResolveAI")
                if m.sender_type == "user"
                else "ResolveAI Agent",
                "sender_role": users[m.sender_user_id].role if m.sender_user_id in users else "agent",
                "content": m.content,
                "metadata": json.loads(m.metadata_json),
                "created_at": m.created_at.isoformat(),
            }
            for m in msgs
        ]
    }


@router.post("/{case_id}/messages", status_code=status.HTTP_201_CREATED)
def post_case_message(
    case_id: str,
    body: PostMessageRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Persist a user message to the case conversation (AI orchestration wired in Hours 5-9)."""
    case = _ensure_case_access(db, case_id, current_user)

    conv: Conversation | None = None
    if body.conversation_id:
        conv = (
            db.query(Conversation)
            .filter(Conversation.id == body.conversation_id, Conversation.case_id == case.id)
            .first()
        )
    if not conv:
        conv = (
            db.query(Conversation)
            .filter(Conversation.case_id == case.id)
            .order_by(Conversation.created_at)
            .first()
        )
    if not conv:
        conv = Conversation(
            case_id=case.id,
            title="Primary Intake Thread",
            participant_ids_json=json.dumps([current_user.id]),
        )
        db.add(conv)
        db.flush()

    participants = json.loads(conv.participant_ids_json)
    if current_user.id not in participants:
        participants.append(current_user.id)
        conv.participant_ids_json = json.dumps(participants)

    msg = Message(
        conversation_id=conv.id,
        case_id=case.id,
        sender_type="user",
        sender_user_id=current_user.id,
        content=body.content.strip(),
        metadata_json="{}",
    )
    db.add(msg)
    case.updated_at = datetime.now(timezone.utc)

    append_audit_event(
        db,
        case_id=case.id,
        actor_type="user",
        actor_id=current_user.id,
        action="message.posted",
        entity_type="message",
        entity_id=msg.id if msg.id else "pending",
        after={"conversation_id": conv.id, "length": len(msg.content)},
        reason="User posted message to case thread",
    )
    db.commit()
    db.refresh(msg)

    agent_msg_out = None
    agent_run_out = None
    if body.run_agent:
        run, agent_msg = AgentOrchestrator().run_case_turn(
            db,
            case=case,
            acting_user=current_user,
            conversation_id=conv.id,
            trigger_message_id=msg.id,
        )
        agent_run_out = {"id": run.id, "status": run.status, "total_tokens": run.total_tokens}
        if agent_msg:
            agent_msg_out = {
                "id": agent_msg.id,
                "conversation_id": agent_msg.conversation_id,
                "sender_type": agent_msg.sender_type,
                "sender_name": "ResolveAI Agent",
                "sender_role": "agent",
                "content": agent_msg.content,
                "metadata": json.loads(agent_msg.metadata_json),
                "created_at": agent_msg.created_at.isoformat(),
            }

    return {
        "message": {
            "id": msg.id,
            "conversation_id": msg.conversation_id,
            "sender_type": msg.sender_type,
            "sender_user_id": msg.sender_user_id,
            "sender_name": current_user.name,
            "sender_role": current_user.role,
            "content": msg.content,
            "metadata": {},
            "created_at": msg.created_at.isoformat(),
        },
        "agent_message": agent_msg_out,
        "agent_run": agent_run_out,
    }


@router.get("/{case_id}/context")
def get_case_context(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return structured working memory / context for a case."""
    case = _ensure_case_access(db, case_id, current_user)
    mem = db.get(CaseWorkingMemory, case.id)
    return {"case_id": case.id, "working_memory": _serialize_working_memory(mem)}


@router.patch("/{case_id}/context")
def update_case_context(
    case_id: str,
    body: UpdateContextRequest,
    current_user: User = Depends(require_roles("product_manager", "engineer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    """Update structured working memory fields for a case."""
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found.")
    mem = db.get(CaseWorkingMemory, case.id)
    if not mem:
        mem = CaseWorkingMemory(case_id=case.id)
        db.add(mem)

    before = _serialize_working_memory(mem)
    if body.known_facts is not None:
        mem.known_facts_json = json.dumps(body.known_facts)
    if body.assumptions is not None:
        mem.assumptions_json = json.dumps(body.assumptions)
    if body.open_questions is not None:
        mem.open_questions_json = json.dumps(body.open_questions)
    if body.hypotheses is not None:
        mem.hypotheses_json = json.dumps(body.hypotheses)
    if body.missing_dimensions is not None:
        mem.missing_dimensions_json = json.dumps(body.missing_dimensions)
    if body.sufficiency_score is not None:
        mem.sufficiency_score = body.sufficiency_score

    mem.updated_at = datetime.now(timezone.utc)
    append_audit_event(
        db,
        case_id=case.id,
        actor_type="user",
        actor_id=current_user.id,
        action="context.updated",
        entity_type="case_working_memory",
        entity_id=case.id,
        before={"sufficiency_score": before["sufficiency_score"]},
        after={"sufficiency_score": mem.sufficiency_score},
        reason="Authorized structured context update",
    )
    db.commit()
    return {"case_id": case.id, "working_memory": _serialize_working_memory(mem)}


@router.post("/{case_id}/participants")
def add_case_participant(
    case_id: str,
    body: AddParticipantRequest,
    current_user: User = Depends(require_roles("product_manager", "engineer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    """Invite an additional stakeholder (e.g., Risk/Compliance) to collaborate on a case."""
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found.")
    target_user = db.get(User, body.user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="Target user not found.")
    conv = (
        db.query(Conversation)
        .filter(Conversation.case_id == case.id)
        .order_by(Conversation.created_at.asc())
        .first()
    )
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    participants = json.loads(conv.participant_ids_json)
    if target_user.id not in participants:
        participants.append(target_user.id)
        conv.participant_ids_json = json.dumps(participants)
        append_audit_event(
            db,
            case_id=case.id,
            actor_type="user",
            actor_id=current_user.id,
            action="case.participant_added",
            entity_type="conversation",
            entity_id=conv.id,
            after={"participant_id": target_user.id, "role": target_user.role},
            reason="Added stakeholder to case conversation",
        )
        db.commit()
    return {"conversation_id": conv.id, "participants": participants}
