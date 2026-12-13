"""Controlled Product Manager, PRD, Decision Ledger, Conflict, and Approval Tools."""

from datetime import datetime, timezone
import json
from typing import Any, Literal
from pydantic import BaseModel, Field
from sqlalchemy import func

from backend.app.agent.tool_registry import ToolExecutionContext, ToolRegistry, ToolSpec
from backend.app.db.models import (
    ApprovalRequest,
    EngineeringTicket,
    Notification,
    PrdVersion,
    RequirementConflict,
    RequirementDecision,
    User,
)
from backend.app.db.session import append_audit_event
from backend.app.services.prd_engine import (
    PRD_SECTIONS,
    check_mandatory_org_rules,
    create_prd_version,
    flag_conflict,
    record_decision,
)

ALL_ROLES = frozenset({"requester", "product_manager", "engineer", "admin"})
PM_OR_ADMIN = frozenset({"product_manager", "admin"})


class RecordDecisionInput(BaseModel):
    topic: str = Field(..., min_length=2, max_length=120)
    statement: str = Field(..., min_length=5, max_length=1500)
    stakeholder_id: str | None = Field(default=None)
    status: Literal["proposed", "agreed"] = "agreed"
    rationale: str | None = Field(default=None, max_length=500)


class RecordDecisionOutput(BaseModel):
    decision_id: str
    decision_key: str
    topic: str
    status: str


class FlagConflictInput(BaseModel):
    existing_decision_id: str
    conflicting_statement: str = Field(..., min_length=5, max_length=1500)
    conflicting_stakeholder_id: str | None = None


class FlagConflictOutput(BaseModel):
    conflict_id: str
    conflict_key: str
    approval_request_id: str
    mandatory_rule_key: str | None


class UpsertPrdInput(BaseModel):
    title: str = Field(..., min_length=4, max_length=255)
    sections: dict[str, Any]
    change_summary: str = Field(default="Initial structured PRD draft", min_length=4, max_length=500)
    status: Literal["draft", "pending_approval"] = "pending_approval"


class UpsertPrdOutput(BaseModel):
    prd_id: str
    version_number: int
    status: str
    sections_count: int


class RequestApprovalInput(BaseModel):
    gate_type: Literal["approve_prd", "resolve_conflict", "config_change"]
    target_entity_type: str
    target_entity_id: str
    summary: str = Field(..., min_length=5, max_length=500)


class RequestApprovalOutput(BaseModel):
    approval_id: str
    gate_type: str
    required_role: str
    status: str


class CreateTicketInput(BaseModel):
    title: str = Field(..., min_length=5, max_length=255)
    description: str = Field(..., min_length=5, max_length=2000)
    acceptance_criteria: list[str] = Field(default_factory=list)
    priority: Literal["low", "medium", "high", "critical"] = "medium"


class CreateTicketOutput(BaseModel):
    ticket_key: str
    status: str


def _handle_record_decision(args: RecordDecisionInput, ctx: ToolExecutionContext) -> dict[str, Any]:
    stakeholder_id = args.stakeholder_id or ctx.user.id
    if not ctx.db.get(User, stakeholder_id):
        stakeholder_id = ctx.case.created_by

    violates, rule, reason = check_mandatory_org_rules(ctx.db, args.statement)
    if violates and args.status == "agreed":
        # Do not record a rule-violating statement as agreed; flag or block!
        raise PermissionError(reason)

    # Never silently overwrite an existing agreed decision on the same topic
    existing_agreed = (
        ctx.db.query(RequirementDecision)
        .filter(
            RequirementDecision.case_id == ctx.case.id,
            RequirementDecision.topic == args.topic.strip().lower(),
            RequirementDecision.status == "agreed",
        )
        .first()
    )
    if existing_agreed and existing_agreed.statement.strip().lower() != args.statement.strip().lower():
        raise ValueError(
            f"An agreed decision ({existing_agreed.decision_key}) already exists for topic '{args.topic}'. "
            "Use flag_requirement_conflict instead of overwriting it."
        )

    dec = record_decision(
        ctx.db,
        case=ctx.case,
        topic=args.topic,
        statement=args.statement,
        stakeholder_id=stakeholder_id,
        status=args.status,
        rationale=args.rationale,
        actor_id=f"agent:{ctx.agent_run_id}",
    )
    return {
        "decision_id": dec.id,
        "decision_key": dec.decision_key,
        "topic": dec.topic,
        "status": dec.status,
    }


def _handle_flag_conflict(args: FlagConflictInput, ctx: ToolExecutionContext) -> dict[str, Any]:
    existing_dec = ctx.db.get(RequirementDecision, args.existing_decision_id)
    if not existing_dec or existing_dec.case_id != ctx.case.id:
        raise ValueError("Existing RequirementDecision not found on this case.")

    stakeholder_id = args.conflicting_stakeholder_id or ctx.user.id
    if not ctx.db.get(User, stakeholder_id):
        stakeholder_id = ctx.user.id

    conflict, approval = flag_conflict(
        ctx.db,
        case=ctx.case,
        existing_decision=existing_dec,
        conflicting_stakeholder_id=stakeholder_id,
        conflicting_statement=args.conflicting_statement,
        actor_id=f"agent:{ctx.agent_run_id}",
    )
    analysis = json.loads(conflict.analysis_and_options_json)
    return {
        "conflict_id": conflict.id,
        "conflict_key": conflict.conflict_key,
        "approval_request_id": approval.id,
        "mandatory_rule_key": analysis.get("mandatory_rule_key"),
    }


def _handle_upsert_prd(args: UpsertPrdInput, ctx: ToolExecutionContext) -> dict[str, Any]:
    open_conflicts = (
        ctx.db.query(RequirementConflict)
        .filter(RequirementConflict.case_id == ctx.case.id, RequirementConflict.status == "open")
        .count()
    )
    if open_conflicts > 0:
        raise ValueError(
            "Cannot update PRD while open stakeholder conflicts exist. Resolve conflicts first."
        )

    prd = create_prd_version(
        ctx.db,
        case=ctx.case,
        title=args.title,
        sections=args.sections,
        created_by=f"agent:{ctx.agent_run_id}",
        change_summary=args.change_summary,
        status=args.status,
    )
    if args.status == "pending_approval":
        ctx.case.status = "awaiting_human"
        ctx.case.updated_at = datetime.now(timezone.utc)
    return {
        "prd_id": prd.id,
        "version_number": prd.version_number,
        "status": prd.status,
        "sections_count": len(PRD_SECTIONS),
    }


def _handle_request_approval(args: RequestApprovalInput, ctx: ToolExecutionContext) -> dict[str, Any]:
    required_role = "admin" if args.gate_type == "config_change" else "product_manager"
    existing = (
        ctx.db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.case_id == ctx.case.id,
            ApprovalRequest.gate_type == args.gate_type,
            ApprovalRequest.target_entity_id == args.target_entity_id,
            ApprovalRequest.status == "pending",
        )
        .first()
    )
    if existing:
        return {
            "approval_id": existing.id,
            "gate_type": existing.gate_type,
            "required_role": existing.required_role,
            "status": existing.status,
        }

    ap = ApprovalRequest(
        case_id=ctx.case.id,
        gate_type=args.gate_type,
        target_entity_type=args.target_entity_type,
        target_entity_id=args.target_entity_id,
        required_role=required_role,
        summary=args.summary,
        status="pending",
    )
    ctx.db.add(ap)
    ctx.db.flush()

    ctx.case.status = "awaiting_human"
    ctx.case.updated_at = datetime.now(timezone.utc)

    approvers = ctx.db.query(User).filter(User.role.in_([required_role, "admin"])).all()
    for u in approvers:
        ctx.db.add(
            Notification(
                user_id=u.id,
                case_id=ctx.case.id,
                title=f"Approval Needed ({args.gate_type}): {ctx.case.case_key}",
                body=args.summary,
                channel="in_app",
            )
        )

    append_audit_event(
        ctx.db,
        case_id=ctx.case.id,
        actor_type="agent",
        actor_id=f"agent:{ctx.agent_run_id}",
        action="approval.requested",
        entity_type="approval_request",
        entity_id=ap.id,
        after={"gate_type": args.gate_type, "required_role": required_role},
        reason=args.summary,
    )
    ctx.db.flush()
    return {
        "approval_id": ap.id,
        "gate_type": ap.gate_type,
        "required_role": ap.required_role,
        "status": ap.status,
    }


def _handle_create_ticket(args: CreateTicketInput, ctx: ToolExecutionContext) -> dict[str, Any]:
    cnt = ctx.db.query(func.count(EngineeringTicket.id)).scalar() or 0
    num = 201 + cnt
    while ctx.db.query(EngineeringTicket).filter(EngineeringTicket.ticket_key == f"ENG-{num}").first():
        num += 1
    ticket_key = f"ENG-{num}"
    ticket = EngineeringTicket(
        case_id=ctx.case.id,
        ticket_key=ticket_key,
        title=args.title,
        description=args.description,
        ticket_type="feature_task",
        priority=args.priority,
        status="open",
        acceptance_criteria_json=json.dumps(args.acceptance_criteria),
    )
    ctx.db.add(ticket)
    ctx.db.flush()
    append_audit_event(
        ctx.db,
        case_id=ctx.case.id,
        actor_type="agent",
        actor_id=f"agent:{ctx.agent_run_id}",
        action="ticket.created",
        entity_type="engineering_ticket",
        entity_id=ticket_key,
        after={"title": args.title, "priority": args.priority},
        reason="Created actionable engineering ticket",
    )
    ctx.db.flush()
    return {"ticket_key": ticket_key, "status": "open"}


def register_pm_tools(registry: ToolRegistry) -> None:
    """Register all Hours 14-17 Product Manager & Governance tools."""
    specs = [
        ToolSpec(
            name="record_requirement_decision",
            description="Record an atomic requirement decision in the Decision Ledger without overwriting existing agreed decisions.",
            args_model=RecordDecisionInput,
            output_model=RecordDecisionOutput,
            handler=_handle_record_decision,
            allowed_roles=ALL_ROLES,
            category="governance_write",
        ),
        ToolSpec(
            name="flag_requirement_conflict",
            description="Flag a stakeholder contradiction against an agreed decision, preserving both and opening HITL resolution.",
            args_model=FlagConflictInput,
            output_model=FlagConflictOutput,
            handler=_handle_flag_conflict,
            allowed_roles=ALL_ROLES,
            category="governance_write",
        ),
        ToolSpec(
            name="upsert_prd_draft",
            description="Create a versioned 17-section PRD snapshot (blocked if open conflicts or mandatory rule violations exist).",
            args_model=UpsertPrdInput,
            output_model=UpsertPrdOutput,
            handler=_handle_upsert_prd,
            allowed_roles=ALL_ROLES,
            category="governance_write",
        ),
        ToolSpec(
            name="request_human_approval",
            description="Open a typed HITL approval gate (approve_prd, resolve_conflict, config_change).",
            args_model=RequestApprovalInput,
            output_model=RequestApprovalOutput,
            handler=_handle_request_approval,
            allowed_roles=ALL_ROLES,
            category="hitl_gated",
        ),
        ToolSpec(
            name="create_engineering_ticket",
            description="Create an actionable engineering ticket (PM/Engineer/Admin only).",
            args_model=CreateTicketInput,
            output_model=CreateTicketOutput,
            handler=_handle_create_ticket,
            allowed_roles=frozenset({"product_manager", "engineer", "admin"}),
            category="governance_write",
        ),
    ]
    for spec in specs:
        registry.register(spec)
