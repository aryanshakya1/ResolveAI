"""Custom Python ReAct Agent Orchestrator with persistent state, bounded steps, and cancellation."""

from datetime import datetime, timezone
import json
import time
from typing import Any
from sqlalchemy.orm import Session

from backend.app.agent.context import load_case_context
from backend.app.agent.profiles import get_profile
from backend.app.agent.tool_registry import ToolExecutionContext, ToolRegistry
from backend.app.agent.tools import build_default_tool_registry
from backend.app.config import settings
from backend.app.db.models import AgentRun, AgentStep, Case, Conversation, Message, User
from backend.app.db.session import append_audit_event
from backend.app.llm.client import LLMClient, LLMError
from backend.app.llm.pricing import redact_secrets


class AgentOrchestrator:
    """Executes bounded, inspectable ReAct turns over a persistent case context."""

    def __init__(
        self,
        *,
        llm_client: LLMClient | None = None,
        registry: ToolRegistry | None = None,
        max_steps: int | None = None,
    ) -> None:
        self.llm_client = llm_client or LLMClient()
        self.registry = registry or build_default_tool_registry()
        self.max_steps_override = max_steps

    def run_case_turn(
        self,
        db: Session,
        *,
        case: Case,
        acting_user: User,
        conversation_id: str | None = None,
        trigger_message_id: str | None = None,
    ) -> tuple[AgentRun, Message | None]:
        """Run one ReAct orchestration turn for a case and persist all telemetry."""
        t_run_start = time.perf_counter()
        profile = get_profile(case.current_mode)
        effective_max_steps = self.max_steps_override or min(profile.max_steps, settings.agent_max_steps)

        conv = None
        if conversation_id:
            conv = db.get(Conversation, conversation_id)
        if not conv:
            conv = (
                db.query(Conversation)
                .filter(Conversation.case_id == case.id)
                .order_by(Conversation.created_at.asc())
                .first()
            )

        run = AgentRun(
            case_id=case.id,
            conversation_id=conv.id if conv else None,
            trigger_message_id=trigger_message_id,
            acting_user_id=acting_user.id,
            mode_start=profile.name,
            model_tier=profile.model_tier,
            status="running",
        )
        db.add(run)
        db.flush()

        append_audit_event(
            db,
            case_id=case.id,
            actor_type="agent",
            actor_id=f"agent:{run.id}",
            action="agent_run.started",
            entity_type="agent_run",
            entity_id=run.id,
            after={"mode": profile.name, "acting_user_role": acting_user.role},
            reason="Agent orchestration turn started",
        )
        db.commit()

        ctx_bundle = load_case_context(db, case.id)
        system_prompt = self._build_system_prompt(profile.system_prompt, ctx_bundle)
        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        if ctx_bundle["rolling_summary"]:
            messages.append(
                {
                    "role": "system",
                    "content": f"Summary of earlier conversation turns: {ctx_bundle['rolling_summary']}",
                }
            )
        for m in ctx_bundle["recent_messages"]:
            role = "assistant" if m.sender_type == "agent" else "user"
            messages.append({"role": role, "content": m.content})

        openai_tools = self.registry.to_openai_tools(profile.allowed_tools, acting_user.role)
        tool_ctx = ToolExecutionContext(db=db, user=acting_user, case=case, agent_run_id=run.id)

        step_index = 0
        tools_used: list[str] = []
        last_provider = "replay_mode"
        last_model = "replay-deterministic-v1"
        last_is_replay = True

        iterations = 0
        while iterations < effective_max_steps:
            iterations += 1
            # Check cooperative cancellation before each step
            db.refresh(run)
            if run.cancel_requested:
                return self._finalize_cancelled(db, run, step_index + 1, t_run_start)

            if run.total_tokens >= settings.agent_max_tokens_per_turn:
                break

            step_index += 1
            try:
                resp = self.llm_client.generate(
                    messages=messages,
                    tools=openai_tools,
                    tier=profile.model_tier,
                    context_snapshot=ctx_bundle["memory"],
                    mode_name=profile.name,
                    case_key=case.case_key,
                )
            except LLMError as exc:
                safe_err = redact_secrets(str(exc))
                db.add(
                    AgentStep(
                        agent_run_id=run.id,
                        step_index=step_index,
                        step_type="error_recovery",
                        model_name=self.llm_client.select_model(profile.model_tier),
                        input_json=json.dumps({"message_count": len(messages)}),
                        output_json=json.dumps({"error": safe_err}),
                        status="error",
                    )
                )
                run.status = "failed"
                run.error_message = safe_err
                run.ended_at = datetime.now(timezone.utc)
                run.total_latency_ms = int((time.perf_counter() - t_run_start) * 1000)

                err_msg = Message(
                    conversation_id=conv.id if conv else "",
                    case_id=case.id,
                    sender_type="system",
                    content=f"Agent execution failed safely: {safe_err}",
                    metadata_json=json.dumps({"agent_run_id": run.id, "error": True}),
                )
                if conv:
                    db.add(err_msg)
                append_audit_event(
                    db,
                    case_id=case.id,
                    actor_type="agent",
                    actor_id=f"agent:{run.id}",
                    action="agent_run.failed",
                    entity_type="agent_run",
                    entity_id=run.id,
                    after={"error": safe_err},
                    reason="LLM provider error handled safely",
                )
                db.commit()
                return run, (err_msg if conv else None)

            last_provider = resp.provider
            last_model = resp.model_name
            last_is_replay = resp.is_replay_mode

            run.total_tokens += resp.prompt_tokens + resp.completion_tokens
            run.total_cost_usd = round(run.total_cost_usd + resp.cost_usd, 6)

            db.add(
                AgentStep(
                    agent_run_id=run.id,
                    step_index=step_index,
                    step_type="llm_call",
                    model_name=resp.model_name,
                    input_json=json.dumps(
                        {
                            "provider": resp.provider,
                            "is_replay_mode": resp.is_replay_mode,
                            "messages_count": len(messages),
                        }
                    ),
                    output_json=json.dumps(
                        {
                            "has_content": bool(resp.content),
                            "tool_calls": [tc.name for tc in resp.tool_calls],
                        }
                    ),
                    prompt_tokens=resp.prompt_tokens,
                    completion_tokens=resp.completion_tokens,
                    cost_usd=resp.cost_usd,
                    latency_ms=resp.latency_ms,
                    status="ok",
                )
            )
            db.commit()

            if resp.tool_calls:
                messages.append(
                    {
                        "role": "assistant",
                        "content": resp.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {
                                    "name": tc.name,
                                    "arguments": json.dumps(tc.arguments),
                                },
                            }
                            for tc in resp.tool_calls
                        ],
                    }
                )

                for tc in resp.tool_calls:
                    db.refresh(run)
                    if run.cancel_requested:
                        return self._finalize_cancelled(db, run, step_index + 1, t_run_start)

                    step_index += 1
                    tool_status, tool_out, tool_latency = self.registry.execute(
                        name=tc.name,
                        raw_args=tc.arguments,
                        allowed_names=profile.allowed_tools,
                        ctx=tool_ctx,
                    )
                    tools_used.append(tc.name)

                    db.add(
                        AgentStep(
                            agent_run_id=run.id,
                            step_index=step_index,
                            step_type="tool_call",
                            tool_name=tc.name,
                            input_json=json.dumps(tc.arguments),
                            output_json=json.dumps(tool_out),
                            latency_ms=tool_latency,
                            status=tool_status,
                        )
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "name": tc.name,
                            "content": json.dumps(tool_out),
                        }
                    )
                # Refresh working memory snapshot after tool updates
                ctx_bundle = load_case_context(db, case.id)
                db.commit()
                continue

            # Dynamic mode handoff: if intake_triage confirmed a bug or product requirement
            # with sufficient context, seamlessly transition into bug_investigator or product_manager.
            if (
                profile.name == "intake_triage"
                and (
                    (case.current_mode == "bug_investigator" and case.status == "investigating")
                    or (case.current_mode == "product_manager" and case.status == "pm_discovery")
                )
                and self.max_steps_override is None
            ):
                target_mode = case.current_mode
                step_index += 1
                profile = get_profile(target_mode)
                effective_max_steps = iterations + profile.max_steps
                openai_tools = self.registry.to_openai_tools(profile.allowed_tools, acting_user.role)
                ctx_bundle = load_case_context(db, case.id)
                system_prompt = self._build_system_prompt(profile.system_prompt, ctx_bundle)
                messages = [{"role": "system", "content": system_prompt}]
                for m in ctx_bundle["recent_messages"]:
                    role = "assistant" if m.sender_type == "agent" else "user"
                    messages.append({"role": role, "content": m.content})
                db.add(
                    AgentStep(
                        agent_run_id=run.id,
                        step_index=step_index,
                        step_type="state_transition",
                        input_json=json.dumps({"from_mode": "intake_triage"}),
                        output_json=json.dumps({"to_mode": target_mode}),
                        status="ok",
                    )
                )
                db.commit()
                continue

            # Final natural-language response from agent
            final_text = (resp.content or "").strip() or "Context updated."
            agent_msg = None
            if conv:
                agent_msg = Message(
                    conversation_id=conv.id,
                    case_id=case.id,
                    sender_type="agent",
                    content=final_text,
                    metadata_json=json.dumps(
                        {
                            "agent_run_id": run.id,
                            "provider": last_provider,
                            "model_name": last_model,
                            "is_replay_mode": last_is_replay,
                            "tools_used": tools_used,
                            "category": case.current_category,
                            "disposition": case.current_disposition,
                        }
                    ),
                )
                db.add(agent_msg)

            case.updated_at = datetime.now(timezone.utc)
            run.status = "awaiting_human" if case.status == "awaiting_human" else "completed"
            run.mode_end = case.current_mode
            run.ended_at = datetime.now(timezone.utc)
            run.total_latency_ms = int((time.perf_counter() - t_run_start) * 1000)

            append_audit_event(
                db,
                case_id=case.id,
                actor_type="agent",
                actor_id=f"agent:{run.id}",
                action="agent_run.completed",
                entity_type="agent_run",
                entity_id=run.id,
                after={
                    "provider": last_provider,
                    "is_replay_mode": last_is_replay,
                    "tools_used": tools_used,
                    "category": case.current_category,
                    "total_tokens": run.total_tokens,
                },
                reason="Agent orchestration turn completed",
            )
            db.commit()
            if agent_msg:
                db.refresh(agent_msg)
            return run, agent_msg

        # Bounded step/token cap reached without terminal text response
        fallback_text = (
            f"Reached execution step limit ({effective_max_steps} steps). "
            f"Tools executed: {', '.join(tools_used) or 'none'}. "
            f"Current classification: {case.current_category or 'unclassified'}."
        )
        agent_msg = None
        if conv:
            agent_msg = Message(
                conversation_id=conv.id,
                case_id=case.id,
                sender_type="agent",
                content=fallback_text,
                metadata_json=json.dumps(
                    {
                        "agent_run_id": run.id,
                        "provider": last_provider,
                        "model_name": last_model,
                        "is_replay_mode": last_is_replay,
                        "tools_used": tools_used,
                        "step_limit_reached": True,
                    }
                ),
            )
            db.add(agent_msg)

        run.status = "completed"
        run.mode_end = case.current_mode
        run.ended_at = datetime.now(timezone.utc)
        run.total_latency_ms = int((time.perf_counter() - t_run_start) * 1000)
        append_audit_event(
            db,
            case_id=case.id,
            actor_type="agent",
            actor_id=f"agent:{run.id}",
            action="agent_run.step_limit_reached",
            entity_type="agent_run",
            entity_id=run.id,
            after={"max_steps": effective_max_steps, "tools_used": tools_used},
            reason="Bounded step/token cap terminated loop safely",
        )
        db.commit()
        if agent_msg:
            db.refresh(agent_msg)
        return run, agent_msg

    def _finalize_cancelled(
        self,
        db: Session,
        run: AgentRun,
        next_step_idx: int,
        t_run_start: float,
    ) -> tuple[AgentRun, None]:
        db.add(
            AgentStep(
                agent_run_id=run.id,
                step_index=next_step_idx,
                step_type="state_transition",
                output_json=json.dumps({"cancelled": True}),
                status="ok",
            )
        )
        run.status = "cancelled"
        run.ended_at = datetime.now(timezone.utc)
        run.total_latency_ms = int((time.perf_counter() - t_run_start) * 1000)
        append_audit_event(
            db,
            case_id=run.case_id,
            actor_type="agent",
            actor_id=f"agent:{run.id}",
            action="agent_run.cancelled",
            entity_type="agent_run",
            entity_id=run.id,
            reason="Cooperative cancellation honored via agent_runs.cancel_requested",
        )
        db.commit()
        return run, None

    @staticmethod
    def _build_system_prompt(base_prompt: str, ctx_bundle: dict[str, Any]) -> str:
        case = ctx_bundle["case"]
        mem = ctx_bundle["memory"]
        rules_text = "\n".join(
            f"- [{r.enforcement_level.upper()}] {r.rule_key}: {r.rule_text}"
            for r in ctx_bundle["org_rules"]
        )
        cls_text = "\n".join(
            f"- v{c.version}: {c.new_category} ({c.new_disposition}, conf={c.confidence}) — {c.reasoning}"
            for c in ctx_bundle["classification_history"]
        )
        return (
            f"{base_prompt}\n\n"
            f"### Current Case\n"
            f"- Key: {case.case_key}\n"
            f"- Title: {case.title}\n"
            f"- Status: {case.status} | Category: {case.current_category} | Disposition: {case.current_disposition}\n\n"
            f"### Structured Working Memory\n{json.dumps(mem, indent=2)}\n\n"
            f"### Classification History\n{cls_text or 'None yet'}\n\n"
            f"### Mandatory & Advisory Organization Rules\n{rules_text or 'None'}"
        )
