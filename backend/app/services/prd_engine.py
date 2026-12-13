"""Structured 17-section PRD engine, transactional versioning, Decision Ledger,
and Privacy-Precedent Stakeholder Conflict Resolution.
"""

from datetime import datetime, timezone
import difflib
import json
import re
from typing import Any
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.db.models import (
    ApprovalRequest,
    Case,
    EngineeringTicket,
    Notification,
    OrgRule,
    PrdVersion,
    RequirementConflict,
    RequirementDecision,
    User,
)
from backend.app.db.session import append_audit_event

PRD_SECTIONS: tuple[str, ...] = (
    "problem_statement",
    "background_and_business_context",
    "goals_and_objectives",
    "non_goals",
    "target_users_and_personas",
    "user_stories",
    "functional_requirements",
    "non_functional_requirements",
    "acceptance_criteria",
    "user_workflows",
    "dependencies",
    "constraints",
    "security_and_privacy_considerations",
    "risks_and_mitigations",
    "success_metrics",
    "rollout_considerations",
    "open_questions_and_decisions",
)

SECTION_LABELS: dict[str, str] = {
    "problem_statement": "1. Problem Statement",
    "background_and_business_context": "2. Background and Business Context",
    "goals_and_objectives": "3. Goals and Objectives",
    "non_goals": "4. Non-Goals",
    "target_users_and_personas": "5. Target Users and Personas",
    "user_stories": "6. User Stories",
    "functional_requirements": "7. Functional Requirements",
    "non_functional_requirements": "8. Non-Functional Requirements",
    "acceptance_criteria": "9. Acceptance Criteria",
    "user_workflows": "10. User Workflows",
    "dependencies": "11. Dependencies",
    "constraints": "12. Constraints",
    "security_and_privacy_considerations": "13. Security and Privacy Considerations",
    "risks_and_mitigations": "14. Risks and Mitigations",
    "success_metrics": "15. Success Metrics",
    "rollout_considerations": "16. Rollout Considerations",
    "open_questions_and_decisions": "17. Open Questions and Decisions",
}


def normalize_prd_sections(raw_sections: dict[str, Any]) -> dict[str, str]:
    """Ensure all 17 mandatory PRD sections are present and formatted as strings."""
    normalized: dict[str, str] = {}
    for key in PRD_SECTIONS:
        val = raw_sections.get(key)
        if val is None or (isinstance(val, str) and not val.strip()):
            normalized[key] = "TBD — To be confirmed with stakeholders."
        elif isinstance(val, list):
            normalized[key] = "\n".join(f"- {item}" for item in val)
        elif isinstance(val, dict):
            normalized[key] = json.dumps(val, indent=2)
        else:
            normalized[key] = str(val).strip()
    return normalized


def render_prd_markdown(title: str, sections: dict[str, str]) -> str:
    """Render all 17 structured PRD sections into clean implementation-ready Markdown."""
    lines = [f"# {title}", ""]
    for key in PRD_SECTIONS:
        lines.append(f"## {SECTION_LABELS[key]}")
        lines.append(sections.get(key, ""))
        lines.append("")
    return "\n".join(lines).strip()


def check_mandatory_org_rules(db: Session, statement: str) -> tuple[bool, OrgRule | None, str]:
    """Verify whether a requirement or approval resolution violates a mandatory org rule.

    Mandatory security, privacy, and compliance rules strictly override stakeholder requests
    and CANNOT be bypassed even by human approval.
    """
    text = (statement or "").lower()
    if not text.strip():
        return False, None, ""

    mandatory_rules = (
        db.query(OrgRule)
        .filter(OrgRule.is_active.is_(True), OrgRule.enforcement_level == "mandatory")
        .all()
    )

    for rule in mandatory_rules:
        if rule.rule_key == "RULE-PRIV-PII":
            # Check if statement asks for unmasked phone/PAN/KYC or removing masking
            requests_unmasked = bool(
                re.search(
                    r"\b(unmasked\s+(phone|pan|kyc|pii)|raw\s+(phone|pan|kyc)|full\s+customer\s+phone|include\s+(pan|unmasked)|disable\s+masking|without\s+masking|export\s+pan)\b",
                    text,
                )
            )
            negated = bool(
                re.search(
                    r"\b(never\s+include|must\s+not|prohibit|exclude\s+pan|mask\s+phone|masked\s+phone|no\s+unmasked)\b",
                    text,
                )
            )
            if requests_unmasked and not negated:
                return (
                    True,
                    rule,
                    f"Blocked by mandatory privacy rule {rule.rule_key}: {rule.rule_text}",
                )

        if rule.rule_key == "RULE-COMP-1900":
            requests_bypass = bool(
                re.search(
                    r"\b(allow\s+calls?\s+after\s+7\s*pm|remove\s+7\s*pm|disable\s+calling\s+window|bypass\s+19:00|override\s+calling\s+window)\b",
                    text,
                )
            )
            negated = bool(re.search(r"\b(prohibit|enforce|cannot\s+bypass|keep\s+19:00)\b", text))
            if requests_bypass and not negated:
                return (
                    True,
                    rule,
                    f"Blocked by mandatory compliance rule {rule.rule_key}: {rule.rule_text}",
                )

    return False, None, ""


def create_prd_version(
    db: Session,
    *,
    case: Case,
    title: str,
    sections: dict[str, Any],
    created_by: str,
    change_summary: str,
    status: str = "draft",
) -> PrdVersion:
    """Transactionally create a new PrdVersion while preserving all previous versions."""
    normalized = normalize_prd_sections(sections)

    # Check mandatory org rules against functional/security/workflow sections before saving
    combined_check = " ".join(
        [
            normalized["functional_requirements"],
            normalized["user_stories"],
            normalized["acceptance_criteria"],
            normalized["security_and_privacy_considerations"],
        ]
    )
    violates, rule, reason = check_mandatory_org_rules(db, combined_check)
    if violates:
        raise PermissionError(reason)

    latest = (
        db.query(PrdVersion)
        .filter(PrdVersion.case_id == case.id)
        .order_by(PrdVersion.version_number.desc())
        .first()
    )
    next_ver = (latest.version_number + 1) if latest else 1

    # Mark prior non-approved drafts/pending versions as superseded (never overwrite!)
    if latest and latest.status in {"draft", "pending_approval", "conflicted"}:
        latest.status = "superseded"

    prd = PrdVersion(
        case_id=case.id,
        version_number=next_ver,
        title=title.strip(),
        status=status,
        content_json=json.dumps(normalized),
        markdown_rendered=render_prd_markdown(title.strip(), normalized),
        change_summary=change_summary.strip(),
        created_by=created_by,
    )
    db.add(prd)
    db.flush()

    append_audit_event(
        db,
        case_id=case.id,
        actor_type="user" if created_by.startswith("usr-") else "agent",
        actor_id=created_by,
        action="prd.version_created",
        entity_type="prd_version",
        entity_id=prd.id,
        before={"previous_version": latest.version_number if latest else None},
        after={"version_number": next_ver, "status": status, "change_summary": change_summary},
        reason=change_summary,
    )
    db.flush()
    return prd


def compute_prd_diff(v_old: PrdVersion, v_new: PrdVersion) -> list[dict[str, Any]]:
    """Compute section-by-section diff across all 17 PRD sections."""
    old_data = json.loads(v_old.content_json)
    new_data = json.loads(v_new.content_json)
    diffs: list[dict[str, Any]] = []
    for key in PRD_SECTIONS:
        before_val = str(old_data.get(key, ""))
        after_val = str(new_data.get(key, ""))
        changed = before_val.strip() != after_val.strip()
        unified = ""
        if changed:
            unified = "\n".join(
                difflib.unified_diff(
                    before_val.splitlines(),
                    after_val.splitlines(),
                    fromfile=f"v{v_old.version_number}/{key}",
                    tofile=f"v{v_new.version_number}/{key}",
                    lineterm="",
                )
            )
        diffs.append(
            {
                "section": key,
                "label": SECTION_LABELS[key],
                "changed": changed,
                "before": before_val,
                "after": after_val,
                "unified_diff": unified,
            }
        )
    return diffs


def record_decision(
    db: Session,
    *,
    case: Case,
    topic: str,
    statement: str,
    stakeholder_id: str,
    status: str = "agreed",
    rationale: str | None = None,
    prd_version_id: str | None = None,
    actor_id: str = "agent",
) -> RequirementDecision:
    """Insert a new RequirementDecision into the Decision Ledger without overwriting existing agreed decisions."""
    count = db.query(func.count(RequirementDecision.id)).filter(RequirementDecision.case_id == case.id).scalar() or 0
    dec_key = f"DEC-{count + 1:02d}"
    while (
        db.query(RequirementDecision)
        .filter(RequirementDecision.case_id == case.id, RequirementDecision.decision_key == dec_key)
        .first()
        is not None
    ):
        count += 1
        dec_key = f"DEC-{count + 1:02d}"

    dec = RequirementDecision(
        case_id=case.id,
        decision_key=dec_key,
        prd_version_id=prd_version_id,
        topic=topic.strip().lower(),
        statement=statement.strip(),
        stakeholder_id=stakeholder_id,
        status=status,
        rationale=rationale,
    )
    db.add(dec)
    db.flush()

    append_audit_event(
        db,
        case_id=case.id,
        actor_type="user" if actor_id.startswith("usr-") else "agent",
        actor_id=actor_id,
        action="decision.recorded",
        entity_type="requirement_decision",
        entity_id=dec.id,
        after={"decision_key": dec_key, "topic": dec.topic, "status": dec.status},
        reason=rationale or "Recorded stakeholder requirement decision",
    )
    db.flush()
    return dec


def flag_conflict(
    db: Session,
    *,
    case: Case,
    existing_decision: RequirementDecision,
    conflicting_stakeholder_id: str,
    conflicting_statement: str,
    conflicting_message_id: str | None = None,
    actor_id: str = "agent",
) -> tuple[RequirementConflict, ApprovalRequest]:
    """Preserve both statements, detect mandatory org rule precedence, and open HITL resolution gate."""
    existing_decision.status = "conflicted"
    existing_decision.updated_at = datetime.now(timezone.utc)

    # Check both statements against mandatory org rules; also link relevant mandatory domain rule
    viol_existing, rule_existing, _ = check_mandatory_org_rules(db, existing_decision.statement)
    viol_new, rule_new, _ = check_mandatory_org_rules(db, conflicting_statement)
    related_rule = rule_existing or rule_new
    if related_rule is None:
        combined_lower = f"{existing_decision.statement} {conflicting_statement}".lower()
        for r in db.query(OrgRule).filter(OrgRule.is_active.is_(True), OrgRule.enforcement_level == "mandatory").all():
            tags = json.loads(r.domain_tags_json)
            if any(tag in combined_lower for tag in tags):
                related_rule = r
                break

    options = [
        {
            "resolution_type": "keep_existing",
            "label": f"Keep {existing_decision.decision_key}",
            "compliant": not viol_existing,
            "blocked_reason": f"Violates mandatory {rule_existing.rule_key}" if viol_existing and rule_existing else None,
        },
        {
            "resolution_type": "adopt_new",
            "label": "Adopt conflicting stakeholder requirement",
            "compliant": not viol_new,
            "blocked_reason": f"Violates mandatory {rule_new.rule_key}" if viol_new and rule_new else None,
        },
        {
            "resolution_type": "compromise",
            "label": "Compliant compromise (e.g., downloadable masked CSV excluding PAN/KYC per RULE-PRIV-PII)",
            "compliant": True,
            "blocked_reason": None,
        },
    ]

    cnt = db.query(func.count(RequirementConflict.id)).filter(RequirementConflict.case_id == case.id).scalar() or 0
    conflict_key = f"CONF-{cnt + 1:02d}"

    conflict = RequirementConflict(
        case_id=case.id,
        conflict_key=conflict_key,
        existing_decision_id=existing_decision.id,
        conflicting_stakeholder_id=conflicting_stakeholder_id,
        conflicting_statement=conflicting_statement.strip(),
        conflicting_message_id=conflicting_message_id,
        related_org_rule_id=related_rule.id if related_rule else None,
        analysis_and_options_json=json.dumps(
            {
                "affected_topic": existing_decision.topic,
                "existing_statement": existing_decision.statement,
                "conflicting_statement": conflicting_statement.strip(),
                "mandatory_rule_key": related_rule.rule_key if related_rule else None,
                "options": options,
            }
        ),
        status="open",
    )
    db.add(conflict)
    db.flush()

    approval = ApprovalRequest(
        case_id=case.id,
        gate_type="resolve_conflict",
        target_entity_type="requirement_conflict",
        target_entity_id=conflict.id,
        required_role="product_manager",
        summary=(
            f"Resolve conflict {conflict_key} on '{existing_decision.topic}' "
            f"(mandatory rule: {related_rule.rule_key if related_rule else 'none'})"
        ),
        payload_json=json.dumps({"conflict_id": conflict.id, "conflict_key": conflict_key}),
        status="pending",
    )
    db.add(approval)
    db.flush()

    case.status = "awaiting_human"
    case.updated_at = datetime.now(timezone.utc)

    pms = db.query(User).filter(User.role.in_(["product_manager", "admin"])).all()
    for pm in pms:
        db.add(
            Notification(
                user_id=pm.id,
                case_id=case.id,
                title=f"Requirement Conflict {conflict_key}: {case.case_key}",
                body=f"Contradictory input on '{existing_decision.topic}' requires compliant resolution.",
                channel="in_app",
            )
        )

    append_audit_event(
        db,
        case_id=case.id,
        actor_type="user" if actor_id.startswith("usr-") else "agent",
        actor_id=actor_id,
        action="conflict.flagged",
        entity_type="requirement_conflict",
        entity_id=conflict.id,
        after={
            "conflict_key": conflict_key,
            "existing_decision": existing_decision.decision_key,
            "mandatory_rule": related_rule.rule_key if related_rule else None,
        },
        reason="Detected contradictory stakeholder requirement; preserved both without silent overwrite",
    )
    db.flush()
    return conflict, approval


def resolve_conflict_decision(
    db: Session,
    *,
    conflict: RequirementConflict,
    resolution_type: str,
    resolution_note: str,
    decided_by: User,
) -> RequirementDecision:
    """Resolve a conflict while strictly blocking any resolution that violates mandatory org rules."""
    if resolution_type not in {"keep_existing", "adopt_new", "compromise"}:
        raise ValueError(f"Invalid resolution_type: {resolution_type}")

    existing_dec = db.get(RequirementDecision, conflict.existing_decision_id)
    if not existing_dec:
        raise ValueError("Existing decision not found")

    if resolution_type == "keep_existing":
        final_statement = existing_dec.statement
        new_status = "resolved_keep_existing"
    elif resolution_type == "adopt_new":
        final_statement = conflict.conflicting_statement
        new_status = "resolved_adopt_new"
    else:
        final_statement = resolution_note.strip()
        new_status = "resolved_compromise"

    # Mandatory security/privacy check — CANNOT be bypassed even by Admin or PM!
    violates, rule, reason = check_mandatory_org_rules(db, final_statement)
    if violates:
        append_audit_event(
            db,
            case_id=conflict.case_id,
            actor_type="user",
            actor_id=decided_by.id,
            action="compliance.bypass_blocked",
            entity_type="requirement_conflict",
            entity_id=conflict.id,
            after={"attempted_resolution": resolution_type, "rule_key": rule.rule_key if rule else None},
            reason=reason,
        )
        db.commit()
        raise PermissionError(reason)

    now = datetime.now(timezone.utc)
    conflict.status = new_status
    conflict.resolution_note = resolution_note.strip()
    conflict.resolved_by = decided_by.id
    conflict.resolved_at = now

    case = db.get(Case, conflict.case_id)
    if resolution_type == "keep_existing":
        existing_dec.status = "agreed"
        final_dec = existing_dec
    else:
        existing_dec.status = "superseded"
        final_dec = record_decision(
            db,
            case=case,
            topic=existing_dec.topic,
            statement=final_statement,
            stakeholder_id=decided_by.id,
            status="agreed",
            rationale=f"Resolved {conflict.conflict_key} ({new_status}): {resolution_note}",
            actor_id=decided_by.id,
        )

    append_audit_event(
        db,
        case_id=conflict.case_id,
        actor_type="user",
        actor_id=decided_by.id,
        action="conflict.resolved",
        entity_type="requirement_conflict",
        entity_id=conflict.id,
        after={"status": new_status, "final_decision": final_dec.decision_key},
        reason=resolution_note,
    )
    db.flush()
    return final_dec


def create_tickets_for_approved_prd(
    db: Session,
    *,
    case: Case,
    prd: PrdVersion,
    approved_by: User,
) -> list[EngineeringTicket]:
    """Decompose an approved PRD into actionable engineering tickets."""
    existing = (
        db.query(EngineeringTicket)
        .filter(EngineeringTicket.case_id == case.id, EngineeringTicket.prd_version_id == prd.id)
        .all()
    )
    if existing:
        return existing

    data = json.loads(prd.content_json)
    cnt = db.query(func.count(EngineeringTicket.id)).scalar() or 0
    num = 201 + cnt
    while db.query(EngineeringTicket).filter(EngineeringTicket.ticket_key == f"ENG-{num}").first():
        num += 1

    ticket = EngineeringTicket(
        case_id=case.id,
        ticket_key=f"ENG-{num}",
        prd_version_id=prd.id,
        title=f"[Feature] {prd.title} (PRD v{prd.version_number})",
        description=data.get("functional_requirements", prd.title),
        ticket_type="feature_task",
        priority=case.priority,
        status="open",
        acceptance_criteria_json=json.dumps([data.get("acceptance_criteria", "")]),
    )
    db.add(ticket)
    db.flush()

    append_audit_event(
        db,
        case_id=case.id,
        actor_type="user",
        actor_id=approved_by.id,
        action="ticket.created_from_prd",
        entity_type="engineering_ticket",
        entity_id=ticket.ticket_key,
        after={"prd_version": prd.version_number, "ticket_key": ticket.ticket_key},
        reason="PRD approved; created engineering implementation ticket",
    )
    db.flush()
    return [ticket]
