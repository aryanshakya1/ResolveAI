"""Knowledge Base (FTS5), Organisation Rules, and Human Feedback APIs."""

from datetime import datetime, timezone
import json
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.auth.rbac import get_current_user, require_roles
from backend.app.db.models import FeedbackEvent, KnowledgeItem, OrgRule, User
from backend.app.db.session import append_audit_event, get_db
from backend.app.services.knowledge import (
    create_knowledge_item,
    record_human_feedback,
    search_knowledge_items,
    update_knowledge_item,
)

router = APIRouter(prefix="/api/knowledge", tags=["Knowledge & Rules"])


class CreateKnowledgeRequest(BaseModel):
    kind: str = Field(..., description="resolved_bug | product_doc | historical_prd | human_correction | runbook")
    title: str = Field(..., min_length=3, max_length=255)
    content: str = Field(..., min_length=5, max_length=8000)
    domain_tags: list[str] = Field(default_factory=list)
    status: str = Field(default="active")


class UpdateKnowledgeRequest(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    content: str | None = Field(default=None, min_length=5, max_length=8000)
    domain_tags: list[str] | None = None
    status: str | None = None
    superseded_by_id: str | None = None


class CreateRuleRequest(BaseModel):
    rule_key: str = Field(..., min_length=3, max_length=40)
    category: str = Field(..., description="compliance | business_logic | security | sla")
    title: str = Field(..., min_length=3, max_length=255)
    rule_text: str = Field(..., min_length=5, max_length=2000)
    enforcement_level: str = Field(default="mandatory", description="mandatory | advisory")
    domain_tags: list[str] = Field(default_factory=list)


class UpdateRuleRequest(BaseModel):
    title: str | None = None
    rule_text: str | None = None
    enforcement_level: str | None = None
    is_active: bool | None = None


class SubmitFeedbackRequest(BaseModel):
    case_id: str
    agent_run_id: str | None = None
    target_type: str = Field(default="classification")
    target_id: str
    is_correct: bool
    feedback_label: str = Field(
        default="correction",
        description="correct_decision | incorrect_classification | incorrect_rca | useful_recommendation | not_useful | correction",
    )
    correction_note: str = Field(..., min_length=2, max_length=2000)


def _serialize_kb(k: KnowledgeItem) -> dict:
    return {
        "id": k.id,
        "kind": k.kind,
        "title": k.title,
        "content": k.content,
        "domain_tags": json.loads(k.domain_tags_json),
        "source_case_id": k.source_case_id,
        "status": k.status,
        "superseded_by_id": k.superseded_by_id,
        "trust_score": k.trust_score,
        "created_at": k.created_at.isoformat(),
        "updated_at": k.updated_at.isoformat(),
    }


def _serialize_rule(r: OrgRule) -> dict:
    return {
        "id": r.id,
        "rule_key": r.rule_key,
        "category": r.category,
        "title": r.title,
        "rule_text": r.rule_text,
        "enforcement_level": r.enforcement_level,
        "domain_tags": json.loads(r.domain_tags_json),
        "is_active": r.is_active,
        "updated_at": r.updated_at.isoformat(),
    }


@router.get("")
def list_or_search_knowledge(
    q: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    tag: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _ = current_user
    res = search_knowledge_items(
        db,
        query=q,
        kind=kind,
        status=status_filter,
        tag=tag,
    )
    return {
        "items": [_serialize_kb(k) for k in res["items"]],
        "org_rules": [_serialize_rule(r) for r in res["org_rules"]],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_kb_endpoint(
    body: CreateKnowledgeRequest,
    current_user: User = Depends(require_roles("product_manager", "engineer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    if body.status not in {"active", "superseded", "archived", "deprecated"}:
        raise HTTPException(status_code=400, detail=f"Invalid knowledge status: {body.status}")
    item = create_knowledge_item(
        db,
        kind=body.kind,
        title=body.title,
        content=body.content,
        domain_tags=body.domain_tags,
        actor=current_user,
        status=body.status,
    )
    db.commit()
    return {"item": _serialize_kb(item)}


@router.patch("/{item_id}")
def update_kb_endpoint(
    item_id: str,
    body: UpdateKnowledgeRequest,
    current_user: User = Depends(require_roles("product_manager", "engineer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    item = db.get(KnowledgeItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Knowledge item not found.")
    if body.status and body.status not in {"active", "superseded", "archived", "deprecated"}:
        raise HTTPException(status_code=400, detail=f"Invalid knowledge status: {body.status}")
    updated = update_knowledge_item(
        db,
        item=item,
        actor=current_user,
        title=body.title,
        content=body.content,
        domain_tags=body.domain_tags,
        status=body.status,
        superseded_by_id=body.superseded_by_id,
    )
    db.commit()
    return {"item": _serialize_kb(updated)}


@router.get("/rules")
def list_org_rules(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _ = current_user
    rules = db.query(OrgRule).order_by(OrgRule.enforcement_level.desc(), OrgRule.rule_key).all()
    return {"rules": [_serialize_rule(r) for r in rules]}


@router.post("/rules", status_code=status.HTTP_201_CREATED)
def create_org_rule(
    body: CreateRuleRequest,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> dict:
    if db.query(OrgRule).filter(OrgRule.rule_key == body.rule_key).first():
        raise HTTPException(status_code=409, detail="Rule key already exists.")
    rule = OrgRule(
        rule_key=body.rule_key.strip().upper(),
        category=body.category,
        title=body.title.strip(),
        rule_text=body.rule_text.strip(),
        enforcement_level=body.enforcement_level,
        domain_tags_json=json.dumps([t.strip().lower() for t in body.domain_tags]),
        is_active=True,
        created_by=current_user.id,
    )
    db.add(rule)
    db.flush()
    append_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="org_rule.created",
        entity_type="org_rule",
        entity_id=rule.id,
        after={"rule_key": rule.rule_key, "enforcement_level": rule.enforcement_level},
        reason="Admin added organization rule",
    )
    db.commit()
    return {"rule": _serialize_rule(rule)}


@router.patch("/rules/{rule_id}")
def update_org_rule(
    rule_id: str,
    body: UpdateRuleRequest,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> dict:
    rule = db.get(OrgRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Org rule not found.")
    before = {"enforcement_level": rule.enforcement_level, "is_active": rule.is_active}
    if body.title is not None:
        rule.title = body.title.strip()
    if body.rule_text is not None:
        rule.rule_text = body.rule_text.strip()
    if body.enforcement_level is not None:
        rule.enforcement_level = body.enforcement_level
    if body.is_active is not None:
        rule.is_active = body.is_active
    rule.updated_at = datetime.now(timezone.utc)
    append_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="org_rule.updated",
        entity_type="org_rule",
        entity_id=rule.id,
        before=before,
        after={"enforcement_level": rule.enforcement_level, "is_active": rule.is_active},
        reason="Admin updated organization rule",
    )
    db.commit()
    return {"rule": _serialize_rule(rule)}


@router.get("/feedback")
def list_feedback(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _ = current_user
    users = {u.id: u for u in db.query(User).all()}
    rows = db.query(FeedbackEvent).order_by(FeedbackEvent.created_at.desc()).limit(50).all()
    return {
        "feedback": [
            {
                "id": f.id,
                "case_id": f.case_id,
                "target_type": f.target_type,
                "target_id": f.target_id,
                "is_correct": f.is_correct,
                "feedback_label": f.feedback_label,
                "correction_note": f.correction_note,
                "generated_knowledge_id": f.generated_knowledge_id,
                "submitted_by_name": users[f.submitted_by].name if f.submitted_by in users else f.submitted_by,
                "created_at": f.created_at.isoformat(),
            }
            for f in rows
        ]
    }


@router.post("/feedback", status_code=status.HTTP_201_CREATED)
def submit_feedback(
    body: SubmitFeedbackRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    ev = record_human_feedback(
        db,
        case_id=body.case_id,
        agent_run_id=body.agent_run_id,
        target_type=body.target_type,
        target_id=body.target_id,
        is_correct=body.is_correct,
        feedback_label=body.feedback_label,
        correction_note=body.correction_note,
        submitted_by=current_user,
    )
    db.commit()
    return {
        "feedback": {
            "id": ev.id,
            "is_correct": ev.is_correct,
            "feedback_label": ev.feedback_label,
            "generated_knowledge_id": ev.generated_knowledge_id,
        }
    }
