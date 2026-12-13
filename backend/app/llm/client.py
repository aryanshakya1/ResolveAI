"""Modular multi-provider LLM client (OpenAI, Gemini) with tiering, retry, fallback, and Replay Mode."""

from dataclasses import dataclass, field
import json
import re
import time
from typing import Any

from backend.app.agent.bug_replay import run_bug_investigator_replay
from backend.app.agent.pm_replay import run_product_manager_replay
from backend.app.config import settings
from backend.app.llm.pricing import estimate_cost_usd, redact_secrets


class LLMError(RuntimeError):
    """Base error for LLM provider failures."""


class LLMUnavailableError(LLMError):
    """Raised when provider is unreachable or misconfigured."""


class LLMTimeoutError(LLMError):
    """Raised when LLM requests time out after retries."""


class LLMProviderError(LLMError):
    """Raised when provider returns a non-recoverable API error."""


@dataclass
class LLMToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[LLMToolCall] = field(default_factory=list)
    model_name: str = ""
    provider: str = ""
    is_replay_mode: bool = False
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0


class LLMClient:
    """Provider-independent LLM gateway supporting model tiering and Replay Mode."""

    def __init__(
        self,
        *,
        provider: str | None = None,
        openai_api_key: str | None = None,
        gemini_api_key: str | None = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        self.provider = (provider or settings.llm_provider).lower().strip()
        self.openai_api_key = openai_api_key if openai_api_key is not None else settings.openai_api_key
        self.gemini_api_key = gemini_api_key if gemini_api_key is not None else settings.gemini_api_key
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

    def active_provider_mode(self) -> tuple[str, bool]:
        """Return (effective_provider, is_replay_mode)."""
        if self.provider == "mock":
            return "replay_mode", True
        if self.provider == "openai" and self.openai_api_key:
            return "openai", False
        if self.provider == "gemini" and self.gemini_api_key:
            return "gemini", False
        # Fallback to whichever key exists if configured, otherwise Replay Mode
        if self.openai_api_key:
            return "openai", False
        if self.gemini_api_key:
            return "gemini", False
        return "replay_mode", True

    def select_model(self, tier: str = "fast") -> str:
        effective, is_replay = self.active_provider_mode()
        if is_replay:
            return "replay-deterministic-v1"
        if effective == "gemini":
            return "gemini-2.5-flash" if tier == "fast" else "gemini-2.5-pro"
        return settings.model_fast if tier == "fast" else settings.model_reasoning

    def generate(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tier: str = "fast",
        context_snapshot: dict[str, Any] | None = None,
        mode_name: str = "intake_triage",
        case_key: str = "CASE-000",
    ) -> LLMResponse:
        """Execute a structured tool-capable LLM turn with retries and fallback."""
        effective_provider, is_replay = self.active_provider_mode()
        if is_replay:
            return self._run_replay_turn(
                messages=messages,
                tools=tools,
                context_snapshot=context_snapshot or {},
                mode_name=mode_name,
                case_key=case_key,
            )

        primary_model = self.select_model(tier)
        models_to_try = [primary_model]
        if settings.model_fallback and settings.model_fallback != primary_model and effective_provider == "openai":
            models_to_try.append(settings.model_fallback)

        last_err: Exception | None = None
        for model_name in models_to_try:
            for attempt in range(self.max_retries + 1):
                try:
                    if effective_provider == "openai":
                        return self._call_openai(model_name, messages, tools)
                    if effective_provider == "gemini":
                        return self._call_gemini(model_name, messages, tools)
                except TimeoutError as exc:
                    last_err = LLMTimeoutError(redact_secrets(f"LLM timeout on {model_name}: {exc}"))
                except LLMTimeoutError as exc:
                    last_err = exc
                except Exception as exc:
                    msg = redact_secrets(str(exc))
                    lowered = msg.lower()
                    if "timeout" in lowered or "timed out" in lowered:
                        last_err = LLMTimeoutError(f"LLM timeout on {model_name}: {msg}")
                    elif any(code in lowered for code in ("429", "rate limit", "500", "502", "503", "504", "connection")):
                        last_err = LLMUnavailableError(f"LLM transient error on {model_name}: {msg}")
                    else:
                        raise LLMProviderError(f"LLM provider error on {model_name}: {msg}") from exc

                if attempt < self.max_retries:
                    time.sleep(min(2.0, 0.4 * (2**attempt)))

        if isinstance(last_err, LLMError):
            raise last_err
        raise LLMUnavailableError("LLM provider unavailable after retries.")

    def _call_openai(
        self,
        model_name: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        from openai import APITimeoutError, OpenAI

        client = OpenAI(api_key=self.openai_api_key, timeout=self.timeout_seconds)
        t0 = time.perf_counter()
        try:
            kwargs: dict[str, Any] = {"model": model_name, "messages": messages}
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = "auto"
            resp = client.chat.completions.create(**kwargs)
        except APITimeoutError as exc:
            raise LLMTimeoutError(redact_secrets(str(exc))) from exc

        latency_ms = int((time.perf_counter() - t0) * 1000)
        choice = resp.choices[0].message
        parsed_calls: list[LLMToolCall] = []
        if choice.tool_calls:
            for tc in choice.tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {"_raw_invalid_json": tc.function.arguments}
                parsed_calls.append(LLMToolCall(id=tc.id, name=tc.function.name, arguments=args))

        usage = resp.usage
        pt = int(usage.prompt_tokens) if usage else 0
        ct = int(usage.completion_tokens) if usage else 0
        return LLMResponse(
            content=choice.content,
            tool_calls=parsed_calls,
            model_name=model_name,
            provider="openai",
            is_replay_mode=False,
            prompt_tokens=pt,
            completion_tokens=ct,
            cost_usd=estimate_cost_usd(model_name, pt, ct),
            latency_ms=latency_ms,
        )

    def _call_gemini(
        self,
        model_name: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.gemini_api_key)
        t0 = time.perf_counter()

        system_parts = [m["content"] for m in messages if m["role"] == "system" and m.get("content")]
        contents: list[Any] = []
        for m in messages:
            if m["role"] == "system":
                continue
            role = "model" if m["role"] == "assistant" else "user"
            text_val = m.get("content") or ""
            if m["role"] == "tool":
                text_val = f"Tool '{m.get('name', 'tool')}' output: {text_val}"
            if text_val:
                contents.append(types.Content(role=role, parts=[types.Part.from_text(text=text_val)]))

        decls = []
        for t in tools:
            fn = t.get("function", {})
            decls.append(
                types.FunctionDeclaration(
                    name=fn["name"],
                    description=fn.get("description", ""),
                    parameters_json_schema=fn.get("parameters", {"type": "object", "properties": {}}),
                )
            )
        config = types.GenerateContentConfig(
            system_instruction="\n\n".join(system_parts) if system_parts else None,
            tools=[types.Tool(function_declarations=decls)] if decls else None,
        )
        resp = client.models.generate_content(model=model_name, contents=contents, config=config)
        latency_ms = int((time.perf_counter() - t0) * 1000)

        parsed_calls: list[LLMToolCall] = []
        if resp.function_calls:
            for idx, fc in enumerate(resp.function_calls):
                parsed_calls.append(
                    LLMToolCall(
                        id=f"gem_call_{idx}",
                        name=fc.name,
                        arguments=dict(fc.args or {}),
                    )
                )

        usage = getattr(resp, "usage_metadata", None)
        pt = int(getattr(usage, "prompt_token_count", 0) or 0)
        ct = int(getattr(usage, "candidates_token_count", 0) or 0)
        return LLMResponse(
            content=getattr(resp, "text", None),
            tool_calls=parsed_calls,
            model_name=model_name,
            provider="gemini",
            is_replay_mode=False,
            prompt_tokens=pt,
            completion_tokens=ct,
            cost_usd=estimate_cost_usd(model_name, pt, ct),
            latency_ms=latency_ms,
        )

    def _run_replay_turn(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        context_snapshot: dict[str, Any],
        mode_name: str = "intake_triage",
        case_key: str = "CASE-000",
    ) -> LLMResponse:
        """Deterministic Replay Mode used ONLY when no live API key is configured.

        Emits real structured tool calls executed through ToolRegistry so the full
        ReAct loop, DB persistence, RBAC, and classification history run identically.
        """
        t0 = time.perf_counter()
        available_tool_names = {t["function"]["name"] for t in tools}

        if mode_name == "bug_investigator":
            return run_bug_investigator_replay(
                messages=messages,
                available_tool_names=available_tool_names,
                context_snapshot=context_snapshot,
                case_key=case_key,
                llm_response_cls=LLMResponse,
                tool_call_cls=LLMToolCall,
            )

        if mode_name == "product_manager":
            return run_product_manager_replay(
                messages=messages,
                available_tool_names=available_tool_names,
                context_snapshot=context_snapshot,
                existing_decisions=context_snapshot.get("existing_decisions", []),
                existing_prds=context_snapshot.get("existing_prds", []),
                case_key=case_key,
                llm_response_cls=LLMResponse,
                tool_call_cls=LLMToolCall,
            )

        user_msgs = [m["content"] for m in messages if m["role"] == "user" and m.get("content")]
        latest_user = user_msgs[-1] if user_msgs else ""
        all_user_text = " ".join(user_msgs).lower()

        tool_msgs = [m for m in messages if m["role"] == "tool"]
        executed_tools = {m.get("name") for m in tool_msgs}

        # Step 1: Gather knowledge & check duplicates before deciding
        if "search_knowledge" not in executed_tools and "search_knowledge" in available_tool_names:
            calls = [
                LLMToolCall(
                    id="replay_search_kb",
                    name="search_knowledge",
                    arguments={"query": latest_user[:120], "limit": 5},
                )
            ]
            if "find_similar_cases" in available_tool_names:
                calls.append(
                    LLMToolCall(
                        id="replay_find_dup",
                        name="find_similar_cases",
                        arguments={"query": latest_user[:120], "limit": 5},
                    )
                )
            return LLMResponse(
                content=None,
                tool_calls=calls,
                model_name="replay-deterministic-v1",
                provider="replay_mode",
                is_replay_mode=True,
                prompt_tokens=180,
                completion_tokens=45,
                cost_usd=0.0,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )

        # Inspect tool observations returned in previous ReAct step
        kb_data: dict[str, Any] = {}
        dup_data: dict[str, Any] = {}
        for tm in tool_msgs:
            try:
                parsed = json.loads(tm.get("content") or "{}")
            except json.JSONDecodeError:
                parsed = {}
            if tm.get("name") == "search_knowledge":
                kb_data = parsed
            elif tm.get("name") == "find_similar_cases":
                dup_data = parsed

        # Step 2: Update working memory & classification based on accumulated context + evidence
        if "update_case_classification" not in executed_tools and "update_case_classification" in available_tool_names:
            analysis = _analyze_intake_for_replay(
                all_user_text=all_user_text,
                latest_user=latest_user,
                context_snapshot=context_snapshot,
                kb_data=kb_data,
                dup_data=dup_data,
            )
            calls: list[LLMToolCall] = []
            if "update_working_memory" in available_tool_names:
                calls.append(
                    LLMToolCall(
                        id="replay_update_mem",
                        name="update_working_memory",
                        arguments={
                            "new_facts": analysis["new_facts"],
                            "answered_question_keywords": analysis["answered_keywords"],
                            "new_open_questions": analysis["open_questions"],
                            "new_assumptions": analysis["assumptions"],
                            "missing_dimensions": analysis["missing_dimensions"],
                            "sufficiency_score": analysis["sufficiency_score"],
                        },
                    )
                )
            calls.append(
                LLMToolCall(
                    id="replay_classify",
                    name="update_case_classification",
                    arguments={
                        "category": analysis["category"],
                        "disposition": analysis["disposition"],
                        "confidence": analysis["confidence"],
                        "reasoning": analysis["reasoning"],
                        "evidence_refs": analysis["evidence_refs"],
                        "duplicate_of_case_id": analysis.get("duplicate_of_case_id"),
                        "next_recommended_action": analysis["next_action"],
                    },
                )
            )
            return LLMResponse(
                content=None,
                tool_calls=calls,
                model_name="replay-deterministic-v1",
                provider="replay_mode",
                is_replay_mode=True,
                prompt_tokens=260,
                completion_tokens=90,
                cost_usd=0.0,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )

        # Step 3: Compose grounded response after classification & memory persistence
        analysis = _analyze_intake_for_replay(
            all_user_text=all_user_text,
            latest_user=latest_user,
            context_snapshot=context_snapshot,
            kb_data=kb_data,
            dup_data=dup_data,
        )
        lines = [
            f"[Replay Mode — No external LLM API key configured; executed via real ReAct ToolRegistry]",
            "",
            f"**Understanding & Classification:** `{analysis['category']}` "
            f"(disposition: `{analysis['disposition']}`, confidence: `{analysis['confidence']:.2f}`)",
            f"**Reasoning:** {analysis['reasoning']}",
        ]
        if analysis["evidence_refs"]:
            lines.append(f"**Evidence Checked:** {', '.join(analysis['evidence_refs'])}")
        if analysis["open_questions"]:
            lines.append("")
            lines.append("**Follow-up Questions to Proceed:**")
            for idx, q in enumerate(analysis["open_questions"], 1):
                lines.append(f"{idx}. {q}")
        lines.append("")
        lines.append(f"**Next Recommended Action:** {analysis['next_action']}")

        return LLMResponse(
            content="\n".join(lines),
            tool_calls=[],
            model_name="replay-deterministic-v1",
            provider="replay_mode",
            is_replay_mode=True,
            prompt_tokens=210,
            completion_tokens=110,
            cost_usd=0.0,
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )


def _analyze_intake_for_replay(
    *,
    all_user_text: str,
    latest_user: str,
    context_snapshot: dict[str, Any],
    kb_data: dict[str, Any],
    dup_data: dict[str, Any],
) -> dict[str, Any]:
    """Derive non-redundant questions, classification, and evidence from live DB/KB observations."""
    existing_facts = context_snapshot.get("known_facts", [])
    existing_fact_text = " ".join(f.get("fact", "").lower() for f in existing_facts)
    combined = f"{existing_fact_text} {all_user_text}"

    evidence_refs: list[str] = []
    matching_rules = kb_data.get("org_rules", [])
    matching_kb = kb_data.get("knowledge_items", [])
    for r in matching_rules:
        evidence_refs.append(f"{r.get('rule_key')}: {r.get('title')}")
    for k in matching_kb[:2]:
        evidence_refs.append(f"KB({k.get('kind')}): {k.get('title')}")

    similar_cases = dup_data.get("similar_cases", [])
    top_dup = similar_cases[0] if similar_cases else None

    new_facts = [{"fact": latest_user.strip(), "source": "user", "confidence": 1.0}]
    answered_keywords: list[str] = []
    open_questions: list[str] = []
    assumptions: list[dict[str, str]] = []
    missing_dimensions: list[str] = []

    # Detect category dynamically from combined context + DB knowledge
    if top_dup and top_dup.get("similarity_score", 0) >= 0.75:
        return {
            "category": "duplicate",
            "disposition": "standard",
            "confidence": 0.88,
            "reasoning": (
                f"Request closely matches existing case {top_dup['case_key']} "
                f"('{top_dup['title']}')."
            ),
            "evidence_refs": evidence_refs + [f"Similar case: {top_dup['case_key']}"],
            "duplicate_of_case_id": top_dup["id"],
            "new_facts": new_facts,
            "answered_keywords": ["scope"],
            "open_questions": [
                f"Should this be linked directly to existing {top_dup['case_key']} or does it affect a separate scenario?"
            ],
            "assumptions": [],
            "missing_dimensions": ["duplicate_confirmation"],
            "sufficiency_score": 0.75,
            "next_action": f"Link or consolidate with {top_dup['case_key']} (pending confirmation).",
        }

    # Configuration / compliance detection (e.g., 7 PM rule)
    if any(w in combined for w in ("7 pm", "7pm", "19:00", "after hours", "calling window", "compliance", "setting", "config", "permission")):
        # Check if user originally framed it as broken ("not allowing", "fix this")
        has_compliance_rule = any(r.get("rule_key") == "RULE-COMP-1900" for r in matching_rules)
        if has_compliance_rule or "19:00" in str(matching_rules):
            return {
                "category": "config_or_ops",
                "disposition": "intentional_compliance",
                "confidence": 0.94,
                "reasoning": (
                    "Initial framing sounded like a broken feature, but org rule RULE-COMP-1900 "
                    "(RBI/TRAI Fair Practices 08:00–19:00 window) confirms blocking calls after 7 PM "
                    "is an intentional compliance restriction, not a software bug."
                ),
                "evidence_refs": evidence_refs,
                "new_facts": new_facts,
                "answered_keywords": ["policy_check"],
                "open_questions": (
                    []
                    if "timezone" in combined
                    else ["Are affected customers in a different timezone from the agent's branch, or was a callback explicitly requested?"]
                ),
                "assumptions": [
                    {
                        "assumption": "User assumed 7 PM block is a bug to remove.",
                        "status": "refuted",
                        "evidence": "RULE-COMP-1900 mandatory compliance window 08:00-19:00",
                    }
                ],
                "missing_dimensions": [] if "timezone" in combined else ["timezone_mismatch_check"],
                "sufficiency_score": 0.9,
                "next_action": "Enforce mandatory compliance rule (cannot bypass); verify only if customer timezone mapping is misconfigured.",
            }
        return {
            "category": "config_or_ops",
            "disposition": "needs_clarification",
            "confidence": 0.72,
            "reasoning": "Request appears related to operational settings, permissions, or business rules.",
            "evidence_refs": evidence_refs,
            "new_facts": new_facts,
            "answered_keywords": [],
            "open_questions": ["Which team, region, or configuration setting is affected?"],
            "assumptions": [],
            "missing_dimensions": ["affected_scope"],
            "sufficiency_score": 0.5,
            "next_action": "Inspect sandbox_config and org_rules for the affected module.",
        }

    # Enhancement vs New Feature detection
    if any(
        re.search(rf"\b{re.escape(w)}\b", combined)
        for w in (
            "improve",
            "faster",
            "slow",
            "enhance",
            "enhancement",
            "productivity",
            "ai",
            "automate",
            "new feature",
            "download report",
            "download reports",
            "export",
            "add option",
        )
    ):
        is_enhancement = any(w in combined for w in ("slow", "faster", "existing", "current", "enhance", "better"))
        category = "enhancement" if is_enhancement else "new_feature"

        if not any(w in combined for w in ("wrap-up", "wrap up", "notes", "acw", "disposition", "metric", "columns", "sla", "target", "cut ")):
            open_questions.append("Which specific workflow bottleneck or metric are you trying to improve (e.g., after-call wrap-up time, dialer wait, or manual reporting)?")
            missing_dimensions.append("target_metric_and_pain_point")
        else:
            answered_keywords.append("bottleneck")

        if not any(w in combined for w in ("cohort", "mumbai", "target", "measurable")):
            open_questions.append("Which user cohort or team is impacted, and what measurable target defines success?")
            missing_dimensions.append("affected_users")
        else:
            answered_keywords.append("cohort")

        sufficiency = 0.85 if not open_questions else 0.45
        return {
            "category": category,
            "disposition": "standard" if sufficiency >= 0.7 else "needs_clarification",
            "confidence": 0.84 if sufficiency >= 0.7 else 0.65,
            "reasoning": (
                f"Classified as {category}. Separated proposed solution from underlying business workflow pain points "
                "to avoid unsupported assumptions."
            ),
            "evidence_refs": evidence_refs,
            "new_facts": new_facts,
            "answered_keywords": answered_keywords,
            "open_questions": open_questions,
            "assumptions": [
                {
                    "assumption": "Proposed solution (e.g., AI) requires validation against actual workflow bottlenecks.",
                    "status": "challenged" if open_questions else "confirmed",
                }
            ],
            "missing_dimensions": missing_dimensions,
            "sufficiency_score": sufficiency,
            "next_action": (
                "Proceed to Product Manager discovery & PRD generation (Hours 14-17)."
                if sufficiency >= 0.7
                else "Await clarification on workflow pain points and target success metrics."
            ),
        }

    # Default Bug / Discrepancy path
    has_scope = any(w in combined for w in ("mumbai", "delhi", "blr", "payment", "pending", "4.2", "5.8", "partial", "whatsapp", "agent"))
    has_expected_vs_actual = any(w in combined for w in ("instead of", "expected", "actual", "reconciliation", "payment records", "4.2", "5.8", "not receiving"))

    if not has_expected_vs_actual:
        open_questions.append("What is the expected value or behavior compared to what is currently displayed?")
        missing_dimensions.append("expected_vs_actual")
    else:
        answered_keywords.append("expected")

    if not has_scope:
        open_questions.append("Which region, date range, or specific records/payments are affected?")
        missing_dimensions.append("affected_scope")
    else:
        answered_keywords.append("region")

    sufficiency = 0.85 if not open_questions else (0.55 if len(open_questions) == 1 else 0.35)
    return {
        "category": "bug",
        "disposition": "standard" if sufficiency >= 0.7 else "needs_clarification",
        "confidence": 0.90 if sufficiency >= 0.7 else 0.68,
        "reasoning": (
            "Reported discrepancy or malfunctioning behavior in an existing capability "
            "(dashboard calculation, notifications, or dialer)."
        ),
        "evidence_refs": evidence_refs,
        "new_facts": new_facts,
        "answered_keywords": answered_keywords,
        "open_questions": open_questions,
        "assumptions": [],
        "missing_dimensions": missing_dimensions,
        "sufficiency_score": sufficiency,
        "next_action": (
            "Sufficient context collected; ready for Bug Investigation Agent (Hours 9-14)."
            if sufficiency >= 0.7
            else "Collect missing scope / expected-vs-actual details before root-cause investigation."
        ),
    }
