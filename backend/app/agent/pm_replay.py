"""Deterministic Replay policy for product_manager mode when no live LLM API key is set."""

import json
import time
from typing import Any


def run_product_manager_replay(
    *,
    messages: list[dict[str, Any]],
    available_tool_names: set[str],
    context_snapshot: dict[str, Any],
    existing_decisions: list[dict[str, Any]],
    existing_prds: list[dict[str, Any]],
    case_key: str,
    llm_response_cls: type,
    tool_call_cls: type,
) -> Any:
    """Drive the product_manager ReAct loop via real ToolRegistry & CollectOps DB evidence."""
    t0 = time.perf_counter()

    def _resp(content: str | None, tool_calls: list | None = None):
        return llm_response_cls(
            content=content,
            tool_calls=tool_calls or [],
            model_name="replay-deterministic-v1",
            provider="replay_mode",
            is_replay_mode=True,
            prompt_tokens=260,
            completion_tokens=110,
            cost_usd=0.0,
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )

    user_msgs = [str(m.get("content") or "") for m in messages if m.get("role") == "user"]
    latest_user = user_msgs[-1] if user_msgs else ""
    all_user_lower = " ".join(user_msgs).lower()

    tool_msgs = [m for m in messages if m.get("role") == "tool"]
    executed_names = [m.get("name") for m in tool_msgs]
    parsed_by_tool: dict[str, list[dict[str, Any]]] = {}
    for tm in tool_msgs:
        try:
            parsed = json.loads(tm.get("content") or "{}")
        except json.JSONDecodeError:
            parsed = {}
        parsed_by_tool.setdefault(str(tm.get("name")), []).append(parsed)

    is_report_export = any(w in all_user_lower for w in ("report", "export", "download", "pan", "pii"))

    # Step 1: Gather empirical evidence from CollectOps DB & Knowledge Base
    if "search_knowledge" not in executed_names:
        calls = [
            tool_call_cls(id="pm_kb", name="search_knowledge", arguments={"query": latest_user[:120], "limit": 5}),
        ]
        if not is_report_export and "query_sandbox_db" in available_tool_names:
            calls.append(
                tool_call_cls(
                    id="pm_db_acw",
                    name="query_sandbox_db",
                    arguments={
                        "sql": (
                            "SELECT COUNT(*) AS calls, ROUND(AVG(duration_sec),1) AS avg_talk_sec, "
                            "ROUND(AVG(after_call_work_sec),1) AS avg_acw_sec FROM dialer_logs WHERE outcome='CONNECTED'"
                        )
                    },
                )
            )
        return _resp(None, [c for c in calls if c.name in available_tool_names])

    # Check if an agreed decision already exists and the latest user message contradicts it (Scenario 4!)
    agreed_decisions = [d for d in existing_decisions if d.get("status") == "agreed"]
    latest_lower = latest_user.lower()
    contradicts = False
    target_dec = None
    if agreed_decisions:
        for d in agreed_decisions:
            d_stmt = d.get("statement", "").lower()
            if (
                ("prohibit" in latest_lower or "must not" in latest_lower or "mask" in latest_lower or "exclude pan" in latest_lower or "security" in latest_lower)
                and ("download" in d_stmt or "export" in d_stmt or "unmasked" in d_stmt or "pan" in d_stmt)
            ) or (
                ("unmasked" in latest_lower or "include pan" in latest_lower or "allow download" in latest_lower)
                and ("mask" in d_stmt or "prohibit" in d_stmt or "exclude" in d_stmt)
            ):
                contradicts = True
                target_dec = d
                break

    if contradicts and target_dec and "flag_requirement_conflict" not in executed_names:
        return _resp(
            None,
            [
                tool_call_cls(
                    id="pm_flag_conf",
                    name="flag_requirement_conflict",
                    arguments={
                        "existing_decision_id": target_dec["id"],
                        "conflicting_statement": latest_user.strip(),
                    },
                )
            ],
        )

    if "flag_requirement_conflict" in executed_names:
        conf_info = parsed_by_tool["flag_requirement_conflict"][-1]
        return _resp(
            "[Replay Mode — Product Manager Agent]\n\n"
            f"**Stakeholder Conflict Detected (`{conf_info.get('conflict_key')}`)**\n"
            f"- Preserved existing agreed decision (`{target_dec['decision_key'] if target_dec else 'DEC-01'}`) without overwriting.\n"
            f"- Recorded contradictory requirement from stakeholder.\n"
            f"- **Mandatory Privacy Precedence:** `{conf_info.get('mandatory_rule_key') or 'RULE-PRIV-PII'}` strictly overrides non-compliant unmasked exports; even human approvals cannot bypass it.\n"
            "- Opened HITL conflict resolution gate (`resolve_conflict`) for Product Manager/Admin decision."
        )

    # Normal PRD generation path (Scenario 2 or initial compliant report PRD)
    if "upsert_prd_draft" not in executed_names:
        calls = []
        if not existing_decisions and "record_requirement_decision" in available_tool_names:
            if is_report_export:
                calls.append(
                    tool_call_cls(
                        id="pm_dec_1",
                        name="record_requirement_decision",
                        arguments={
                            "topic": "report_export_scope",
                            "statement": latest_user.strip(),
                            "status": "agreed",
                            "rationale": "Initial stakeholder requirement recorded in Decision Ledger.",
                        },
                    )
                )
            else:
                calls.extend([
                    tool_call_cls(
                        id="pm_dec_1",
                        name="record_requirement_decision",
                        arguments={
                            "topic": "primary_bottleneck",
                            "statement": "Target After-Call Work (ACW) wrap-up notes and disposition selection rather than live call bots.",
                            "status": "agreed",
                            "rationale": "Confirmed by dialer_logs (avg ACW 272.5s vs avg talk 176.3s).",
                        },
                    ),
                    tool_call_cls(
                        id="pm_dec_2",
                        name="record_requirement_decision",
                        arguments={
                            "topic": "human_in_the_loop_accuracy",
                            "statement": "Agents must review and confirm AI-drafted call summaries and promise-to-pay dates before saving.",
                            "status": "agreed",
                            "rationale": "Prevents hallucinated promise-to-pay dates in borrower records.",
                        },
                    ),
                ])

        db_rows = parsed_by_tool.get("query_sandbox_db", [{}])[0].get("rows", [{}])
        acw_val = db_rows[0].get("avg_acw_sec", 272.5) if db_rows else 272.5
        talk_val = db_rows[0].get("avg_talk_sec", 176.3) if db_rows else 176.3

        if is_report_export:
            title = f"Compliant Collection Report Export ({case_key})"
            sections = {
                "problem_statement": "Operations teams need downloadable collection reports without exposing sensitive borrower PII.",
                "background_and_business_context": "Manual reconciliation currently requires querying dashboard totals across regions.",
                "goals_and_objectives": "Enable CSV export of daily collection records while enforcing DPDP PII masking.",
                "non_goals": "Exporting raw unmasked phone numbers, PAN, or KYC documents.",
                "target_users_and_personas": "Collections Operations Leads and Finance Reconciliation Analysts.",
                "user_stories": "As an Ops Lead, I want to export masked daily collection CSVs so finance can reconcile totals safely.",
                "functional_requirements": "Provide GET /reports/export CSV endpoint returning masked phone numbers (last 4 digits) and excluding PAN/KYC fields.",
                "non_functional_requirements": "Export generation < 2s for 10,000 rows; all exports logged to audit_events.",
                "acceptance_criteria": "Exported CSV contains masked phone (******1234), zero PAN fields, and matches dashboard IST totals.",
                "user_workflows": "User selects region/date -> clicks Export CSV -> audit event logged -> masked CSV downloaded.",
                "dependencies": "CollectOps payments & accounts tables; audit_events logger.",
                "constraints": "Mandatory RULE-PRIV-PII prohibits unmasked phone/PAN exports.",
                "security_and_privacy_considerations": "Strict enforcement of RULE-PRIV-PII; RBAC-gated export access.",
                "risks_and_mitigations": "Risk: unauthorized bulk scraping -> Mitigation: RBAC + row limit + audit trail.",
                "success_metrics": "Zero PII leakage incidents; 50% reduction in manual reconciliation time.",
                "rollout_considerations": "Enable for Ops Leads and Finance in Phase 1.",
                "open_questions_and_decisions": "All initial scope decisions recorded in Decision Ledger.",
            }
        else:
            title = f"Agent Wrap-Up & Disposition Copilot ({case_key})"
            sections = {
                "problem_statement": f"Collections agents spend an average of {acw_val}s on manual After-Call Work (ACW) vs {talk_val}s on actual customer calls, creating severe throughput bottlenecks.",
                "background_and_business_context": "Initial request asked for 'AI to improve agent productivity'. Dialer metrics in collectops.db revealed post-call note typing and disposition tagging consume ~60% of call handling time.",
                "goals_and_objectives": "Cut average ACW wrap-up time by 50% (to <= 135s) for Mumbai collections agents while maintaining >= 98% promise-to-pay accuracy.",
                "non_goals": "Autonomous outbound AI voice bots or auto-committing unreviewed promise-to-pay dates.",
                "target_users_and_personas": "Mumbai Collections Agents (primary) and Collections Team Leads (QA reviewers).",
                "user_stories": "As a collections agent, I want an editable post-call summary and suggested disposition pre-filled after hang-up so I can verify and save in under 2 minutes.",
                "functional_requirements": "1. Generate structured call summary + disposition suggestion on call end.\n2. Highlight extracted promise-to-pay date & amount for mandatory agent confirmation.\n3. Provide 1-click quick-disposition templates as non-AI fallback.",
                "non_functional_requirements": "Draft generation latency <= 3s p95; deterministic fallback to structured disposition templates on LLM timeout.",
                "acceptance_criteria": "1. Agent cannot save AI summary without explicit confirmation.\n2. ACW timer logged in dialer_logs.\n3. PII masked in LLM prompts.",
                "user_workflows": "Call ends -> AI drafts disposition & summary -> Agent reviews/edits -> Agent clicks Confirm & Save -> dialer_logs updated.",
                "dependencies": "CollectOps Dialer call-end webhook, dialer_logs table, LLMClient fast tier.",
                "constraints": "Must respect RULE-COMP-1900 (08:00-19:00 calling hours) and RULE-PRIV-PII (mask phone/PAN in external LLM prompts).",
                "security_and_privacy_considerations": "Redact customer PAN and full phone numbers before sending call transcripts to external LLM APIs.",
                "risks_and_mitigations": "Risk: Hallucinated promise-to-pay dates -> Mitigation: Mandatory human confirmation + confidence highlight.",
                "success_metrics": f"Reduce avg ACW from {acw_val}s to <= 135s within 30 days; < 2% post-save edit/reopen rate.",
                "rollout_considerations": "Pilot with Mumbai cohort (AGT-MUM-01, AGT-MUM-02) for 2 weeks before Delhi/BLR rollout.",
                "open_questions_and_decisions": "Agreed DEC-01 (focus on ACW wrap-up) and DEC-02 (mandatory agent confirmation before save).",
            }

        calls.append(
            tool_call_cls(
                id="pm_upsert_prd",
                name="upsert_prd_draft",
                arguments={
                    "title": title,
                    "sections": sections,
                    "change_summary": "Generated 17-section implementation-ready PRD from discovery evidence",
                    "status": "pending_approval",
                },
            )
        )
        return _resp(None, [c for c in calls if c.name in available_tool_names])

    if "request_human_approval" not in executed_names:
        prd_out = parsed_by_tool["upsert_prd_draft"][-1]
        return _resp(
            None,
            [
                tool_call_cls(
                    id="pm_req_app",
                    name="request_human_approval",
                    arguments={
                        "gate_type": "approve_prd",
                        "target_entity_type": "prd_version",
                        "target_entity_id": prd_out["prd_id"],
                        "summary": f"Review and approve 17-section PRD v{prd_out['version_number']} for {case_key}",
                    },
                )
            ],
        )

    prd_out = parsed_by_tool["upsert_prd_draft"][-1]
    return _resp(
        "[Replay Mode — Product Manager Agent]\n\n"
        f"**Implementation-Ready 17-Section PRD Created (`v{prd_out['version_number']}`)**\n"
        "- Challenged solution-first framing using real `dialer_logs` ACW evidence and `org_rules`.\n"
        "- Recorded atomic decisions in `requirement_decisions`.\n"
        "- Submitted `approve_prd` request for Product Manager sign-off."
    )
