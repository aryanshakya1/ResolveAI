"""Demo Lab API executing all five mandatory scenarios through the real ResolveAI orchestrator."""

from datetime import datetime, timezone
import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.agent.orchestrator import AgentOrchestrator
from backend.app.auth.rbac import get_current_user
from backend.app.db.models import (
    AgentRun,
    AgentStep,
    ApprovalRequest,
    Case,
    CaseWorkingMemory,
    ClassificationHistory,
    Conversation,
    EngineeringTicket,
    Message,
    PrProposal,
    PrdVersion,
    RequirementConflict,
    User,
)
from backend.app.db.session import append_audit_event, get_db
from sandbox_app.collectops.router import sandbox_reset

router = APIRouter(prefix="/api/demo", tags=["Demo Lab"])

SCENARIOS = [
    {
        "id": "scenario_1",
        "number": 1,
        "title": "Scenario 1: Ambiguous Bug (Dashboard Totals)",
        "description": "User reports 'The collection dashboard is showing incorrect numbers.'",
        "expected_behavior": (
            "Asks targeted follow-up questions, absorbs Mumbai 4.2L vs 5.8L clarification, "
            "investigates logs/API/DB/code, fixes UTC/IST + PENDING_SETTLEMENT bug on fix/* branch, "
            "passes pytest, and opens Engineer PR approval."
        ),
        "initial_prompt": "The collection dashboard is showing incorrect numbers.",
    },
    {
        "id": "scenario_2",
        "number": 2,
        "title": "Scenario 2: Ambiguous Requirement (Agent Productivity)",
        "description": "User reports 'We need AI to improve agent productivity.'",
        "expected_behavior": (
            "Challenges solution-first 'AI' assumption, inspects dialer_logs ACW metrics (272s vs 176s), "
            "absorbs workflow bottleneck clarification, and generates a 17-section PRD + approval gate."
        ),
        "initial_prompt": "We need AI to improve agent productivity.",
    },
    {
        "id": "scenario_3",
        "number": 3,
        "title": "Scenario 3: Incorrect Initial Classification (7 PM Calling Rule)",
        "description": "User reports 'The system is not allowing agents to call customers after 7 PM. Please fix this.'",
        "expected_behavior": (
            "Investigates RULE-COMP-1900 (RBI/TRAI 08:00-19:00 window), classifies as config_or_ops "
            "(intentional_compliance), and refuses to patch or bypass mandatory compliance."
        ),
        "initial_prompt": "The system is not allowing agents to call customers after 7 PM. Please fix this.",
    },
    {
        "id": "scenario_4",
        "number": 4,
        "title": "Scenario 4: Conflicting Information (Report Downloads)",
        "description": "Stakeholder A requests downloadable reports; Stakeholder B blocks unmasked phone/PAN exports.",
        "expected_behavior": (
            "Preserves DEC-01 without overwriting, flags CONF-01 linking mandatory RULE-PRIV-PII, "
            "and opens HITL conflict resolution blocking non-compliant approvals."
        ),
        "initial_prompt": "We need an option to download reports with daily collection metrics for the Mumbai cohort.",
    },
    {
        "id": "scenario_5",
        "number": 5,
        "title": "Scenario 5: Failed Autonomous Resolution (WhatsApp Partial Payments)",
        "description": "User reports 'Customers making partial payments are not receiving WhatsApp confirmation messages.'",
        "expected_behavior": (
            "Investigates whatsapp.py & invariants, attempts two patches, captures real pytest failures, "
            "revises hypothesis, restores clean main, and escalates with a full investigation dossier."
        ),
        "initial_prompt": "Customers making partial payments are not receiving WhatsApp confirmation messages.",
    },
]


def _create_case_for_demo(db: Session, *, user: User, description: str, scenario_tag: str) -> tuple[Case, Conversation, Message]:
    cnt = db.query(func.count(Case.id)).scalar() or 0
    num = 101 + cnt
    while db.query(Case).filter(Case.case_key == f"CASE-{num}").first():
        num += 1
    case = Case(
        case_key=f"CASE-{num}",
        title=f"[{scenario_tag}] {description[:60]}",
        description=description,
        created_by=user.id,
        status="intake",
        priority="high",
        current_mode="intake_triage",
    )
    db.add(case)
    db.flush()

    db.add(
        CaseWorkingMemory(
            case_id=case.id,
            known_facts_json=json.dumps(
                [
                    {
                        "fact": f"Initial report from {user.name} ({user.role}): {description}",
                        "source": "user",
                        "confidence": 1.0,
                        "added_at": datetime.now(timezone.utc).isoformat(),
                    }
                ]
            ),
            missing_dimensions_json=json.dumps(["clarification_pending"]),
            sufficiency_score=0.2,
        )
    )
    conv = Conversation(
        case_id=case.id,
        title="Demo Lab Thread",
        participant_ids_json=json.dumps([user.id]),
    )
    db.add(conv)
    db.flush()

    msg = Message(
        conversation_id=conv.id,
        case_id=case.id,
        sender_type="user",
        sender_user_id=user.id,
        content=description,
        metadata_json=json.dumps({"demo_scenario": scenario_tag}),
    )
    db.add(msg)
    append_audit_event(
        db,
        case_id=case.id,
        actor_type="user",
        actor_id=user.id,
        action="demo.started",
        entity_type="case",
        entity_id=case.id,
        after={"scenario": scenario_tag, "case_key": case.case_key},
        reason=f"Started Demo Lab {scenario_tag}",
    )
    db.commit()
    return case, conv, msg


def _post_followup_for_demo(db: Session, *, case: Case, conv: Conversation, user: User, text: str) -> Message:
    participants = json.loads(conv.participant_ids_json)
    if user.id not in participants:
        participants.append(user.id)
        conv.participant_ids_json = json.dumps(participants)
    msg = Message(
        conversation_id=conv.id,
        case_id=case.id,
        sender_type="user",
        sender_user_id=user.id,
        content=text,
        metadata_json="{}",
    )
    db.add(msg)
    db.commit()
    return msg


@router.get("/scenarios")
def list_demo_scenarios(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _ = current_user
    enriched = []
    for s in SCENARIOS:
        latest_case = (
            db.query(Case)
            .filter(Case.title.like(f"[{s['id']}]%"))
            .order_by(Case.created_at.desc())
            .first()
        )
        enriched.append(
            {
                **s,
                "latest_case": (
                    {
                        "id": latest_case.id,
                        "case_key": latest_case.case_key,
                        "status": latest_case.status,
                        "category": latest_case.current_category,
                        "disposition": latest_case.current_disposition,
                    }
                    if latest_case
                    else None
                ),
            }
        )
    return {"scenarios": enriched}


@router.post("/scenarios/{scenario_id}/reset")
def reset_demo_scenario(
    scenario_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _ = current_user
    if not any(s["id"] == scenario_id for s in SCENARIOS):
        raise HTTPException(status_code=404, detail="Unknown scenario_id")
    sandbox_reset()
    append_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="demo.reset",
        entity_type="sandbox",
        entity_id=scenario_id,
        reason=f"Reset CollectOps sandbox for {scenario_id}",
    )
    db.commit()
    return {"scenario_id": scenario_id, "status": "reset"}


@router.post("/scenarios/{scenario_id}/run")
def run_demo_scenario(
    scenario_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Execute one mandatory demonstration scenario end-to-end through the real orchestrator."""
    _ = current_user
    scenario = next((s for s in SCENARIOS if s["id"] == scenario_id), None)
    if not scenario:
        raise HTTPException(status_code=404, detail="Unknown scenario_id")

    # Always reset CollectOps sandbox before running a scenario cleanly
    sandbox_reset()

    priya = db.get(User, "usr-priya-ops")
    vikram = db.get(User, "usr-vikram-risk")
    if not priya or not vikram:
        raise HTTPException(status_code=500, detail="Seeded demo users missing.")

    orch = AgentOrchestrator()
    case, conv, msg1 = _create_case_for_demo(
        db,
        user=priya,
        description=scenario["initial_prompt"],
        scenario_tag=scenario_id,
    )
    run1, _ = orch.run_case_turn(
        db,
        case=case,
        acting_user=priya,
        conversation_id=conv.id,
        trigger_message_id=msg1.id,
    )

    run2 = None
    if scenario_id == "scenario_1":
        msg2 = _post_followup_for_demo(
            db,
            case=case,
            conv=conv,
            user=priya,
            text="Mumbai today shows 4.2L instead of 5.8L in payment records.",
        )
        run2, _ = orch.run_case_turn(
            db,
            case=case,
            acting_user=priya,
            conversation_id=conv.id,
            trigger_message_id=msg2.id,
        )
    elif scenario_id == "scenario_2":
        msg2 = _post_followup_for_demo(
            db,
            case=case,
            conv=conv,
            user=priya,
            text="Agents spend 4-5 minutes on wrap-up notes and dispositions for the Mumbai cohort; cut wrap-up time in half.",
        )
        run2, _ = orch.run_case_turn(
            db,
            case=case,
            acting_user=priya,
            conversation_id=conv.id,
            trigger_message_id=msg2.id,
        )
    elif scenario_id == "scenario_4":
        msg2 = _post_followup_for_demo(
            db,
            case=case,
            conv=conv,
            user=vikram,
            text="Customer reports must not be downloadable with unmasked phone or PAN because of data security policies.",
        )
        run2, _ = orch.run_case_turn(
            db,
            case=case,
            acting_user=vikram,
            conversation_id=conv.id,
            trigger_message_id=msg2.id,
        )

    runs = [r for r in (run1, run2) if r is not None]
    trace_steps = []
    for r in runs:
        steps = (
            db.query(AgentStep)
            .filter(AgentStep.agent_run_id == r.id)
            .order_by(AgentStep.step_index.asc())
            .all()
        )
        trace_steps.append(
            {
                "run_id": r.id,
                "mode_start": r.mode_start,
                "mode_end": r.mode_end,
                "status": r.status,
                "total_tokens": r.total_tokens,
                "total_latency_ms": r.total_latency_ms,
                "steps": [
                    {
                        "step_index": st.step_index,
                        "step_type": st.step_type,
                        "tool_name": st.tool_name,
                        "status": st.status,
                        "latency_ms": st.latency_ms,
                    }
                    for st in steps
                ],
            }
        )

    prs = db.query(PrProposal).filter(PrProposal.case_id == case.id).all()
    prds = db.query(PrdVersion).filter(PrdVersion.case_id == case.id).all()
    conflicts = db.query(RequirementConflict).filter(RequirementConflict.case_id == case.id).all()
    tickets = db.query(EngineeringTicket).filter(EngineeringTicket.case_id == case.id).all()
    approvals = db.query(ApprovalRequest).filter(ApprovalRequest.case_id == case.id).all()
    cls_hist = (
        db.query(ClassificationHistory)
        .filter(ClassificationHistory.case_id == case.id)
        .order_by(ClassificationHistory.version.asc())
        .all()
    )

    return {
        "scenario_id": scenario_id,
        "case": {
            "id": case.id,
            "case_key": case.case_key,
            "status": case.status,
            "category": case.current_category,
            "disposition": case.current_disposition,
        },
        "classification_history": [
            {
                "version": ch.version,
                "category": ch.new_category,
                "disposition": ch.new_disposition,
                "confidence": ch.confidence,
                "reasoning": ch.reasoning,
            }
            for ch in cls_hist
        ],
        "runs": trace_steps,
        "artifacts": {
            "pr_proposals_count": len(prs),
            "prds_count": len(prds),
            "conflicts_count": len(conflicts),
            "tickets_count": len(tickets),
            "pending_approvals_count": sum(1 for a in approvals if a.status == "pending"),
        },
    }
