"""Pydantic-validated ToolRegistry with dual-layer RBAC and output bounding."""

from dataclasses import dataclass
import json
import time
from typing import Any, Callable
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from backend.app.db.models import Case, User
from backend.app.db.session import append_audit_event


@dataclass
class ToolExecutionContext:
    """Runtime dependencies injected into tool handlers."""

    db: Session
    user: User
    case: Case
    agent_run_id: str


@dataclass(frozen=True)
class ToolSpec:
    """Definition of an agent-callable backend tool."""

    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[BaseModel, ToolExecutionContext], dict[str, Any]]
    allowed_roles: frozenset[str]
    category: str = "read_only"
    max_output_chars: int = 4000
    output_model: type[BaseModel] | None = None


class ToolRegistry:
    """Central registry enforcing schema validation, RBAC, allowlists, and output truncation."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def to_openai_tools(self, allowed_names: tuple[str, ...], user_role: str) -> list[dict[str, Any]]:
        """Export OpenAI/Gemini compatible tool schemas for tools permitted to the user's role."""
        exported: list[dict[str, Any]] = []
        for name in allowed_names:
            spec = self._tools.get(name)
            if not spec:
                continue
            if user_role not in spec.allowed_roles:
                continue
            schema = spec.args_model.model_json_schema()
            schema.pop("title", None)
            exported.append(
                {
                    "type": "function",
                    "function": {
                        "name": spec.name,
                        "description": spec.description,
                        "parameters": schema,
                    },
                }
            )
        return exported

    def execute(
        self,
        *,
        name: str,
        raw_args: dict[str, Any],
        allowed_names: tuple[str, ...],
        ctx: ToolExecutionContext,
    ) -> tuple[str, dict[str, Any], int]:
        """Validate, RBAC-check, execute, and bound tool output."""
        t0 = time.perf_counter()

        if name not in allowed_names or name not in self._tools:
            return (
                "error",
                {"error": f"Tool '{name}' is not permitted in the current agent mode."},
                int((time.perf_counter() - t0) * 1000),
            )

        spec = self._tools[name]
        if ctx.user.role not in spec.allowed_roles:
            append_audit_event(
                ctx.db,
                case_id=ctx.case.id,
                actor_type="agent",
                actor_id=f"agent:{ctx.agent_run_id}",
                action="tool.blocked_rbac",
                entity_type="tool",
                entity_id=name,
                after={"acting_user_role": ctx.user.role, "allowed_roles": sorted(spec.allowed_roles)},
                reason=f"Tool '{name}' blocked by RBAC for role '{ctx.user.role}'",
            )
            ctx.db.flush()
            return (
                "blocked_rbac",
                {"error": f"Permission denied: role '{ctx.user.role}' cannot invoke '{name}'."},
                int((time.perf_counter() - t0) * 1000),
            )

        if "_raw_invalid_json" in raw_args:
            return (
                "error",
                {"error": f"Malformed JSON arguments for tool '{name}'. Provide valid JSON object."},
                int((time.perf_counter() - t0) * 1000),
            )

        try:
            validated_args = spec.args_model(**raw_args)
        except ValidationError as exc:
            return (
                "error",
                {"error": f"Argument validation failed for '{name}': {exc.errors()}"},
                int((time.perf_counter() - t0) * 1000),
            )

        try:
            result = spec.handler(validated_args, ctx)
            if spec.output_model is not None:
                result = spec.output_model(**result).model_dump()
            serialized = json.dumps(result)
            if len(serialized) > spec.max_output_chars:
                result = {
                    "truncated": True,
                    "preview": serialized[: spec.max_output_chars],
                }
            return ("ok", result, int((time.perf_counter() - t0) * 1000))
        except Exception as exc:
            return (
                "error",
                {"error": f"Tool '{name}' execution failed: {exc}"},
                int((time.perf_counter() - t0) * 1000),
            )
