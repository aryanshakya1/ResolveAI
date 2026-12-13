"""Working memory loader, thread context builder, and non-redundant memory merger."""

from datetime import datetime, timezone
import json
from typing import Any
from sqlalchemy.orm import Session

from backend.app.db.models import (
    Case,
    CaseWorkingMemory,
    ClassificationHistory,
    Conversation,
    Message,
    OrgRule,
    PrdVersion,
    RequirementDecision,
)


def load_case_context(db: Session, case_id: str, max_recent_messages: int = 12) -> dict[str, Any]:
    """Load structured working memory, bounded conversation history, classification history, and org rules."""
    case = db.get(Case, case_id)
    if not case:
        raise ValueError(f"Case {case_id} not found")

    mem = db.get(CaseWorkingMemory, case.id)
    if not mem:
        mem = CaseWorkingMemory(case_id=case.id)
        db.add(mem)
        db.flush()

    msgs = (
        db.query(Message)
        .filter(Message.case_id == case.id)
        .order_by(Message.created_at.asc())
        .all()
    )
    older_msgs = msgs[:-max_recent_messages] if len(msgs) > max_recent_messages else []
    recent_msgs = msgs[-max_recent_messages:]

    conv = (
        db.query(Conversation)
        .filter(Conversation.case_id == case.id)
        .order_by(Conversation.created_at.asc())
        .first()
    )
    rolling_summary = conv.rolling_summary if conv else None
    if older_msgs and not rolling_summary:
        rolling_summary = "; ".join(
            f"{m.sender_type}: {m.content[:100]}" for m in older_msgs[-6:]
        )

    cls_hist = (
        db.query(ClassificationHistory)
        .filter(ClassificationHistory.case_id == case.id)
        .order_by(ClassificationHistory.version.desc())
        .limit(5)
        .all()
    )
    active_rules = db.query(OrgRule).filter(OrgRule.is_active.is_(True)).all()
    decisions = (
        db.query(RequirementDecision)
        .filter(RequirementDecision.case_id == case.id)
        .order_by(RequirementDecision.created_at.asc())
        .all()
    )
    prds = (
        db.query(PrdVersion)
        .filter(PrdVersion.case_id == case.id)
        .order_by(PrdVersion.version_number.desc())
        .all()
    )

    return {
        "case": case,
        "memory_row": mem,
        "memory": {
            "known_facts": json.loads(mem.known_facts_json),
            "assumptions": json.loads(mem.assumptions_json),
            "open_questions": json.loads(mem.open_questions_json),
            "hypotheses": json.loads(mem.hypotheses_json),
            "missing_dimensions": json.loads(mem.missing_dimensions_json),
            "sufficiency_score": mem.sufficiency_score,
            "fix_attempts_count": mem.fix_attempts_count,
            "existing_decisions": [
                {
                    "id": d.id,
                    "decision_key": d.decision_key,
                    "topic": d.topic,
                    "statement": d.statement,
                    "status": d.status,
                }
                for d in decisions
            ],
            "existing_prds": [
                {"id": p.id, "version_number": p.version_number, "status": p.status}
                for p in prds
            ],
        },
        "rolling_summary": rolling_summary,
        "recent_messages": recent_msgs,
        "classification_history": cls_hist,
        "org_rules": active_rules,
    }


def merge_working_memory(
    mem: CaseWorkingMemory,
    *,
    new_facts: list[dict[str, Any]] | None = None,
    answered_question_keywords: list[str] | None = None,
    new_open_questions: list[str] | None = None,
    new_assumptions: list[dict[str, Any]] | None = None,
    new_hypotheses: list[dict[str, Any]] | None = None,
    missing_dimensions: list[str] | None = None,
    sufficiency_score: float | None = None,
) -> dict[str, Any]:
    """Merge new observations into working memory without losing prior facts or repeating questions."""
    known_facts: list[dict[str, Any]] = json.loads(mem.known_facts_json)
    existing_fact_texts = {f.get("fact", "").strip().lower() for f in known_facts}
    now_iso = datetime.now(timezone.utc).isoformat()

    for f in new_facts or []:
        text = str(f.get("fact", "")).strip()
        if text and text.lower() not in existing_fact_texts:
            known_facts.append(
                {
                    "fact": text,
                    "source": f.get("source", "user"),
                    "confidence": float(f.get("confidence", 1.0)),
                    "added_at": now_iso,
                }
            )
            existing_fact_texts.add(text.lower())

    open_questions: list[dict[str, Any]] = json.loads(mem.open_questions_json)
    kw_list = [k.strip().lower() for k in (answered_question_keywords or []) if k.strip()]
    if kw_list:
        for q in open_questions:
            q_text = q.get("question", "").lower()
            if any(kw in q_text for kw in kw_list):
                q["answered"] = True

    existing_q_texts = {q.get("question", "").strip().lower() for q in open_questions}
    for q_text in new_open_questions or []:
        cleaned = q_text.strip()
        if cleaned and cleaned.lower() not in existing_q_texts:
            open_questions.append(
                {
                    "id": f"Q-{len(open_questions) + 1}",
                    "question": cleaned,
                    "asked_at": now_iso,
                    "answered": False,
                }
            )
            existing_q_texts.add(cleaned.lower())

    assumptions: list[dict[str, Any]] = json.loads(mem.assumptions_json)
    existing_assump = {a.get("assumption", "").strip().lower(): a for a in assumptions}
    for a in new_assumptions or []:
        key = str(a.get("assumption", "")).strip().lower()
        if not key:
            continue
        if key in existing_assump:
            existing_assump[key].update(a)
        else:
            assumptions.append(a)
            existing_assump[key] = a

    hypotheses: list[dict[str, Any]] = json.loads(mem.hypotheses_json)
    existing_hyp = {h.get("hypothesis", "").strip().lower(): h for h in hypotheses}
    for h in new_hypotheses or []:
        key = str(h.get("hypothesis", "")).strip().lower()
        if not key:
            continue
        if key in existing_hyp:
            existing_hyp[key].update(h)
        else:
            hypotheses.append(h)
            existing_hyp[key] = h

    mem.known_facts_json = json.dumps(known_facts)
    mem.open_questions_json = json.dumps(open_questions)
    mem.assumptions_json = json.dumps(assumptions)
    mem.hypotheses_json = json.dumps(hypotheses)

    if missing_dimensions is not None:
        mem.missing_dimensions_json = json.dumps(missing_dimensions)
    if sufficiency_score is not None:
        mem.sufficiency_score = max(0.0, min(1.0, float(sufficiency_score)))
    mem.updated_at = datetime.now(timezone.utc)

    return {
        "known_facts_count": len(known_facts),
        "open_questions_unanswered": sum(1 for q in open_questions if not q.get("answered")),
        "sufficiency_score": mem.sufficiency_score,
    }
