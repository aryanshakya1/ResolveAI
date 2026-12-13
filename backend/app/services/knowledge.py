"""Knowledge Management Service using SQLite FTS5 (BM25), metadata filtering,
organisation rules, and persistent human feedback (no vector DB, no auto-training).
"""

from datetime import datetime, timezone
import json
import re
from typing import Any
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.db.models import FeedbackEvent, KnowledgeItem, OrgRule, User
from backend.app.db.seed import sync_knowledge_fts
from backend.app.db.session import append_audit_event


def _tokenize(val: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9_]+", val.lower()) if len(t) >= 2]


def search_knowledge_items(
    db: Session,
    *,
    query: str | None = None,
    kind: str | None = None,
    status: str | None = None,
    tag: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Search knowledge items via SQLite FTS5 BM25 + metadata filters and return matching org_rules."""
    items: list[KnowledgeItem] = []

    if query and query.strip():
        tokens = _tokenize(query)
        fts_expr = " OR ".join(tokens[:10])
        if fts_expr:
            rows = db.execute(
                text(
                    """
                    SELECT k.id
                    FROM knowledge_fts
                    JOIN knowledge_items k ON k.id = knowledge_fts.item_id
                    WHERE knowledge_fts MATCH :expr
                    ORDER BY bm25(knowledge_fts) ASC, k.trust_score DESC
                    LIMIT :lim
                    """
                ),
                {"expr": fts_expr, "lim": limit},
            ).fetchall()
            ids = [r.id for r in rows]
            if ids:
                fetched = {k.id: k for k in db.query(KnowledgeItem).filter(KnowledgeItem.id.in_(ids)).all()}
                items = [fetched[i] for i in ids if i in fetched]
    else:
        items = db.query(KnowledgeItem).order_by(KnowledgeItem.updated_at.desc()).limit(limit).all()

    filtered: list[KnowledgeItem] = []
    for k in items:
        if kind and k.kind != kind:
            continue
        if status and k.status != status:
            continue
        tags = json.loads(k.domain_tags_json)
        if tag and tag.lower() not in [t.lower() for t in tags]:
            continue
        filtered.append(k)

    # Mandatory org rules are always included when active; also include matching advisory rules
    rules_q = db.query(OrgRule).filter(OrgRule.is_active.is_(True)).order_by(OrgRule.rule_key)
    all_rules = rules_q.all()
    q_tokens = set(_tokenize(query or ""))
    matched_rules: list[OrgRule] = []
    for r in all_rules:
        r_tags = set(t.lower() for t in json.loads(r.domain_tags_json))
        r_tokens = set(_tokenize(f"{r.title} {r.rule_text}"))
        if r.enforcement_level == "mandatory" or not q_tokens or (q_tokens & (r_tags | r_tokens)):
            matched_rules.append(r)

    return {
        "items": filtered,
        "org_rules": matched_rules,
    }


def create_knowledge_item(
    db: Session,
    *,
    kind: str,
    title: str,
    content: str,
    domain_tags: list[str],
    actor: User,
    status: str = "active",
    source_case_id: str | None = None,
    trust_score: float = 1.0,
) -> KnowledgeItem:
    item = KnowledgeItem(
        kind=kind,
        title=title.strip(),
        content=content.strip(),
        domain_tags_json=json.dumps([t.strip().lower() for t in domain_tags if t.strip()]),
        source_case_id=source_case_id,
        status=status,
        trust_score=trust_score,
    )
    db.add(item)
    db.flush()
    sync_knowledge_fts(db, item)

    append_audit_event(
        db,
        case_id=source_case_id,
        actor_type="user",
        actor_id=actor.id,
        action="knowledge.created",
        entity_type="knowledge_item",
        entity_id=item.id,
        after={"kind": kind, "title": item.title, "status": status},
        reason="Knowledge item created",
    )
    db.flush()
    return item


def update_knowledge_item(
    db: Session,
    *,
    item: KnowledgeItem,
    actor: User,
    title: str | None = None,
    content: str | None = None,
    domain_tags: list[str] | None = None,
    status: str | None = None,
    superseded_by_id: str | None = None,
) -> KnowledgeItem:
    before = {"status": item.status, "title": item.title}
    if title is not None:
        item.title = title.strip()
    if content is not None:
        item.content = content.strip()
    if domain_tags is not None:
        item.domain_tags_json = json.dumps([t.strip().lower() for t in domain_tags if t.strip()])
    if status is not None:
        item.status = status
    if superseded_by_id is not None:
        item.superseded_by_id = superseded_by_id
    item.updated_at = datetime.now(timezone.utc)
    db.flush()
    sync_knowledge_fts(db, item)

    append_audit_event(
        db,
        case_id=item.source_case_id,
        actor_type="user",
        actor_id=actor.id,
        action="knowledge.updated",
        entity_type="knowledge_item",
        entity_id=item.id,
        before=before,
        after={"status": item.status, "title": item.title, "superseded_by_id": item.superseded_by_id},
        reason="Knowledge item updated",
    )
    db.flush()
    return item


def record_human_feedback(
    db: Session,
    *,
    case_id: str,
    target_type: str,
    target_id: str,
    is_correct: bool,
    feedback_label: str,
    correction_note: str,
    submitted_by: User,
    agent_run_id: str | None = None,
) -> FeedbackEvent:
    """Persist human feedback and optionally generate a persistent human_correction knowledge item.

    Never automatically fine-tunes or retrains any model.
    """
    generated_kb_id: str | None = None

    if target_type == "knowledge_item":
        linked_kb = db.get(KnowledgeItem, target_id)
        if linked_kb:
            delta = 0.05 if is_correct else -0.25
            linked_kb.trust_score = max(0.1, min(1.5, round(linked_kb.trust_score + delta, 2)))
            linked_kb.updated_at = datetime.now(timezone.utc)

    if not is_correct or feedback_label in {"incorrect_classification", "incorrect_rca", "correction"}:
        kb_item = create_knowledge_item(
            db,
            kind="human_correction",
            title=f"Human Correction ({feedback_label}) on {target_type}",
            content=correction_note.strip(),
            domain_tags=[target_type, feedback_label, "human_correction"],
            actor=submitted_by,
            status="active",
            source_case_id=case_id,
            trust_score=1.2,
        )
        generated_kb_id = kb_item.id

    ev = FeedbackEvent(
        case_id=case_id,
        agent_run_id=agent_run_id,
        target_type=target_type,
        target_id=target_id,
        submitted_by=submitted_by.id,
        is_correct=is_correct,
        feedback_label=feedback_label,
        correction_note=correction_note.strip(),
        generated_knowledge_id=generated_kb_id,
    )
    db.add(ev)
    db.flush()

    append_audit_event(
        db,
        case_id=case_id,
        actor_type="user",
        actor_id=submitted_by.id,
        action="feedback.recorded",
        entity_type="feedback_event",
        entity_id=ev.id,
        after={
            "target_type": target_type,
            "is_correct": is_correct,
            "feedback_label": feedback_label,
            "generated_knowledge_id": generated_kb_id,
        },
        reason=correction_note,
    )
    db.flush()
    return ev
