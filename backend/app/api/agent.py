"""Agent orchestration execution, trace retrieval, status, and cancellation endpoints."""

import json
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.agent.orchestrator import AgentOrchestrator
from backend.app.api.cases import _ensure_case_access, _user_can_access_case
from backend.app.auth.rbac import get_current_user
from backend.app.db.models import AgentRun, AgentStep, Case, User
from backend.app.db.session import append_audit_event, get_db
from backend.app.llm.client import LLMClient

router = APIRouter(prefix="/api/agent", tags=["Agent Orchestration"])


class RunAgentRequest(BaseModel):
    case_id: str
    conversation_id: str | None = None


def _serialize_run(run: AgentRun) -> dict:
    return {
        "id": run.id,
        "case_id": run.case_id,
        "conversation_id": run.conversation_id,
        "acting_user_id": run.acting_user_id,
        "mode_start": run.mode_start,
        "mode_end": run.mode_end,
        "model_tier": run.model_tier,
        "status": run.status,
        "cancel_requested": run.cancel_requested,
        "total_tokens": run.total_tokens,
        "total_cost_usd": run.total_cost_usd,
        "total_latency_ms": run.total_latency_ms,
        "error_message": run.error_message,
        "started_at": run.started_at.isoformat(),
        "ended_at": run.ended_at.isoformat() if run.ended_at else None,
    }


def _serialize_step(step: AgentStep) -> dict:
    return {
        "id": step.id,
        "step_index": step.step_index,
        "step_type": step.step_type,
        "model_name": step.model_name,
        "tool_name": step.tool_name,
        "input": json.loads(step.input_json) if step.input_json else {},
        "output": json.loads(step.output_json) if step.output_json else {},
        "prompt_tokens": step.prompt_tokens,
        "completion_tokens": step.completion_tokens,
        "cost_usd": step.cost_usd,
        "latency_ms": step.latency_ms,
        "status": step.status,
        "created_at": step.created_at.isoformat(),
    }


@router.get("/status")
def get_agent_runtime_status(current_user: User = Depends(get_current_user)) -> dict:
    """Return active LLM provider mode (Real LLM vs Replay Mode) without exposing secrets."""
    _ = current_user
    client = LLMClient()
    provider, is_replay = client.active_provider_mode()
    return {
        "provider": provider,
        "is_replay_mode": is_replay,
        "model_fast": client.select_model("fast"),
        "model_reasoning": client.select_model("reasoning"),
    }


@router.post("/run")
def trigger_agent_run(
    body: RunAgentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Execute one ReAct orchestration turn for an accessible case."""
    case = _ensure_case_access(db, body.case_id, current_user)
    orchestrator = AgentOrchestrator()
    run, agent_msg = orchestrator.run_case_turn(
        db,
        case=case,
        acting_user=current_user,
        conversation_id=body.conversation_id,
    )
    steps = (
        db.query(AgentStep)
        .filter(AgentStep.agent_run_id == run.id)
        .order_by(AgentStep.step_index.asc())
        .all()
    )
    return {
        "run": _serialize_run(run),
        "steps": [_serialize_step(s) for s in steps],
        "agent_message": (
            {
                "id": agent_msg.id,
                "content": agent_msg.content,
                "metadata": json.loads(agent_msg.metadata_json),
                "created_at": agent_msg.created_at.isoformat(),
            }
            if agent_msg
            else None
        ),
    }


@router.get("/executions")
def list_executions(
    case_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """List agent execution runs visible to the authenticated user."""
    query = db.query(AgentRun)
    if case_id:
        _ensure_case_access(db, case_id, current_user)
        query = query.filter(AgentRun.case_id == case_id)
    if status_filter:
        query = query.filter(AgentRun.status == status_filter)

    runs = query.order_by(AgentRun.started_at.desc()).limit(50).all()
    visible: list[dict] = []
    for r in runs:
        case = db.get(Case, r.case_id)
        if case and _user_can_access_case(db, case, current_user):
            visible.append(_serialize_run(r))
    return {"executions": visible}


@router.get("/executions/{run_id}")
def get_execution_detail(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Retrieve a specific agent run and all ordered execution steps."""
    run = db.get(AgentRun, run_id)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent execution not found.")
    _ensure_case_access(db, run.case_id, current_user)

    steps = (
        db.query(AgentStep)
        .filter(AgentStep.agent_run_id == run.id)
        .order_by(AgentStep.step_index.asc())
        .all()
    )
    return {
        "run": _serialize_run(run),
        "steps": [_serialize_step(s) for s in steps],
    }


@router.post("/executions/{run_id}/cancel")
def cancel_execution(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Request cooperative cancellation of an agent run via agent_runs.cancel_requested."""
    run = db.get(AgentRun, run_id)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent execution not found.")
    _ensure_case_access(db, run.case_id, current_user)

    run.cancel_requested = True
    if run.status == "running":
        run.status = "cancelled"
    append_audit_event(
        db,
        case_id=run.case_id,
        actor_type="user",
        actor_id=current_user.id,
        action="agent_run.cancel_requested",
        entity_type="agent_run",
        entity_id=run.id,
        after={"cancel_requested": True, "status": run.status},
        reason="User requested execution cancellation",
    )
    db.commit()
    return {"run": _serialize_run(run)}
