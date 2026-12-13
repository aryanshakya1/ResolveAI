"""Core Hours 5-9 agent tools: Knowledge search, Duplicate detection, Context & Classification."""

import json
import re
from typing import Any, Literal
from pydantic import BaseModel, Field
from sqlalchemy import text

from backend.app.agent.context import merge_working_memory
from backend.app.agent.pm_tools import register_pm_tools
from backend.app.agent.sandbox_tools import register_sandbox_tools
from backend.app.agent.tool_registry import ToolExecutionContext, ToolRegistry, ToolSpec
from backend.app.db.models import (
    Case,
    CaseWorkingMemory,
    ClassificationHistory,
    KnowledgeItem,
    OrgRule,
)
from backend.app.db.session import append_audit_event

ALL_ROLES = frozenset({"requester", "product_manager", "engineer", "admin"})


class SearchKnowledgeArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=300)
    limit: int = Field(default=5, ge=1, le=15)


class FindSimilarCasesArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=300)
    limit: int = Field(default=5, ge=1, le=10)


class UpdateWorkingMemoryArgs(BaseModel):
    new_facts: list[dict[str, Any]] = Field(default_factory=list)
    answered_question_keywords: list[str] = Field(default_factory=list)
    new_open_questions: list[str] = Field(default_factory=list)
    new_assumptions: list[dict[str, Any]] = Field(default_factory=list)
    new_hypotheses: list[dict[str, Any]] = Field(default_factory=list)
    missing_dimensions: list[str] | None = None
    sufficiency_score: float | None = Field(default=None, ge=0.0, le=1.0)


class UpdateClassificationArgs(BaseModel):
    category: Literal["bug", "new_feature", "enhancement", "config_or_ops", "duplicate"]
    disposition: Literal["standard", "intentional_compliance", "needs_clarification", "wont_fix"] = "standard"
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning: str = Field(..., min_length=5, max_length=2000)
    evidence_refs: list[str] = Field(default_factory=list)
    duplicate_of_case_id: str | None = None
    next_recommended_action: str | None = None


def _tokenize(text_val: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9_]+", text_val.lower()) if len(t) >= 2]


def _handle_search_knowledge(args: SearchKnowledgeArgs, ctx: ToolExecutionContext) -> dict[str, Any]:
    tokens = _tokenize(args.query)
    fts_expr = " OR ".join(tokens[:8]) if tokens else ""

    kb_results: list[dict[str, Any]] = []
    if fts_expr:
        rows = ctx.db.execute(
            text(
                """
                SELECT k.id, k.kind, k.title, k.content, k.domain_tags_json, k.status, k.trust_score,
                       bm25(knowledge_fts) AS rank
                FROM knowledge_fts
                JOIN knowledge_items k ON k.id = knowledge_fts.item_id
                WHERE knowledge_fts MATCH :expr
                  AND k.status = 'active'
                ORDER BY rank ASC, k.trust_score DESC
                LIMIT :lim
                """
            ),
            {"expr": fts_expr, "lim": args.limit},
        ).fetchall()
        for r in rows:
            kb_results.append(
                {
                    "id": r.id,
                    "kind": r.kind,
                    "title": r.title,
                    "content": r.content,
                    "tags": json.loads(r.domain_tags_json),
                    "trust_score": r.trust_score,
                }
            )

    # Always inspect active org_rules matching query tokens or mandatory compliance rules
    all_rules = ctx.db.query(OrgRule).filter(OrgRule.is_active.is_(True)).all()
    matched_rules: list[dict[str, Any]] = []
    token_set = set(tokens)
    for rule in all_rules:
        tags = set(json.loads(rule.domain_tags_json))
        rule_tokens = set(_tokenize(f"{rule.title} {rule.rule_text}"))
        overlap = token_set & (tags | rule_tokens)
        if overlap or rule.enforcement_level == "mandatory":
            matched_rules.append(
                {
                    "id": rule.id,
                    "rule_key": rule.rule_key,
                    "category": rule.category,
                    "title": rule.title,
                    "rule_text": rule.rule_text,
                    "enforcement_level": rule.enforcement_level,
                    "matched_terms": sorted(overlap),
                }
            )

    return {
        "query": args.query,
        "knowledge_items": kb_results,
        "org_rules": matched_rules,
    }


def _handle_find_similar_cases(args: FindSimilarCasesArgs, ctx: ToolExecutionContext) -> dict[str, Any]:
    q_tokens = set(_tokenize(args.query))
    if not q_tokens:
        return {"similar_cases": []}

    other_cases = ctx.db.query(Case).filter(Case.id != ctx.case.id).all()
    scored: list[dict[str, Any]] = []
    for c in other_cases:
        c_tokens = set(_tokenize(f"{c.title} {c.description}"))
        if not c_tokens:
            continue
        union = q_tokens | c_tokens
        jaccard = len(q_tokens & c_tokens) / len(union)
        if jaccard >= 0.25:
            scored.append(
                {
                    "id": c.id,
                    "case_key": c.case_key,
                    "title": c.title,
                    "status": c.status,
                    "category": c.current_category,
                    "similarity_score": round(jaccard, 3),
                }
            )

    scored.sort(key=lambda x: x["similarity_score"], reverse=True)
    return {"similar_cases": scored[: args.limit]}


def _handle_update_working_memory(args: UpdateWorkingMemoryArgs, ctx: ToolExecutionContext) -> dict[str, Any]:
    mem = ctx.db.get(CaseWorkingMemory, ctx.case.id)
    if not mem:
        mem = CaseWorkingMemory(case_id=ctx.case.id)
        ctx.db.add(mem)
        ctx.db.flush()

    summary = merge_working_memory(
        mem,
        new_facts=args.new_facts,
        answered_question_keywords=args.answered_question_keywords,
        new_open_questions=args.new_open_questions,
        new_assumptions=args.new_assumptions,
        new_hypotheses=args.new_hypotheses,
        missing_dimensions=args.missing_dimensions,
        sufficiency_score=args.sufficiency_score,
    )
    append_audit_event(
        ctx.db,
        case_id=ctx.case.id,
        actor_type="agent",
        actor_id=f"agent:{ctx.agent_run_id}",
        action="context.updated_by_agent",
        entity_type="case_working_memory",
        entity_id=ctx.case.id,
        after=summary,
        reason="Agent updated structured working memory",
    )
    ctx.db.flush()
    return {"status": "updated", **summary}


def _handle_update_classification(args: UpdateClassificationArgs, ctx: ToolExecutionContext) -> dict[str, Any]:
    prev_cat = ctx.case.current_category
    prev_disp = ctx.case.current_disposition

    latest_ver = (
        ctx.db.query(ClassificationHistory)
        .filter(ClassificationHistory.case_id == ctx.case.id)
        .order_by(ClassificationHistory.version.desc())
        .first()
    )
    next_version = (latest_ver.version + 1) if latest_ver else 1

    hist = ClassificationHistory(
        case_id=ctx.case.id,
        version=next_version,
        previous_category=prev_cat,
        new_category=args.category,
        previous_disposition=prev_disp,
        new_disposition=args.disposition,
        confidence=args.confidence,
        reasoning=args.reasoning,
        evidence_refs_json=json.dumps(args.evidence_refs),
        triggered_by="agent",
    )
    ctx.db.add(hist)

    ctx.case.current_category = args.category
    ctx.case.current_disposition = args.disposition
    if args.category == "duplicate" and args.duplicate_of_case_id:
        dup_target = ctx.db.get(Case, args.duplicate_of_case_id)
        if dup_target:
            ctx.case.duplicate_of_case_id = dup_target.id

    if args.disposition == "intentional_compliance":
        ctx.case.status = "resolved"
        ctx.case.current_mode = "intake_triage"
    elif args.disposition == "needs_clarification":
        ctx.case.status = "intake"
        ctx.case.current_mode = "intake_triage"
    elif args.category == "bug":
        ctx.case.current_mode = "bug_investigator"
        if args.confidence >= 0.75 and args.disposition == "standard":
            ctx.case.status = "investigating"
    elif args.category in {"new_feature", "enhancement"}:
        ctx.case.current_mode = "product_manager"
        if args.confidence >= 0.75 and args.disposition == "standard":
            ctx.case.status = "pm_discovery"

    append_audit_event(
        ctx.db,
        case_id=ctx.case.id,
        actor_type="agent",
        actor_id=f"agent:{ctx.agent_run_id}",
        action="classification.updated" if prev_cat is None else "classification.reclassified",
        entity_type="case",
        entity_id=ctx.case.id,
        before={"category": prev_cat, "disposition": prev_disp},
        after={
            "version": next_version,
            "category": args.category,
            "disposition": args.disposition,
            "confidence": args.confidence,
            "next_recommended_action": args.next_recommended_action,
        },
        reason=args.reasoning,
    )
    ctx.db.flush()

    return {
        "version": next_version,
        "previous_category": prev_cat,
        "new_category": args.category,
        "new_disposition": args.disposition,
        "confidence": args.confidence,
        "reclassified": prev_cat is not None and (prev_cat != args.category or prev_disp != args.disposition),
    }


def build_default_tool_registry() -> ToolRegistry:
    """Create and register all Hours 5-14 controlled tools."""
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="search_knowledge",
            description="Search active knowledge items (FTS5) and mandatory organization compliance/business rules.",
            args_model=SearchKnowledgeArgs,
            handler=_handle_search_knowledge,
            allowed_roles=ALL_ROLES,
            category="read_only",
        )
    )
    registry.register(
        ToolSpec(
            name="find_similar_cases",
            description="Find similar existing cases to detect duplicate or recurring requests.",
            args_model=FindSimilarCasesArgs,
            handler=_handle_find_similar_cases,
            allowed_roles=ALL_ROLES,
            category="read_only",
        )
    )
    registry.register(
        ToolSpec(
            name="update_working_memory",
            description="Persist extracted facts, answered/open questions, assumptions, and sufficiency score.",
            args_model=UpdateWorkingMemoryArgs,
            handler=_handle_update_working_memory,
            allowed_roles=ALL_ROLES,
            category="governance_write",
        )
    )
    registry.register(
        ToolSpec(
            name="update_case_classification",
            description="Set or revise case classification across bug, new_feature, enhancement, config_or_ops, or duplicate.",
            args_model=UpdateClassificationArgs,
            handler=_handle_update_classification,
            allowed_roles=ALL_ROLES,
            category="governance_write",
        )
    )
    register_sandbox_tools(registry)
    register_pm_tools(registry)
    return registry
