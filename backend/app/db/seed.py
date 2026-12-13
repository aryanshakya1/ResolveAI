"""Deterministic seed data for ResolveAI platform users, org rules, and knowledge base."""

import json
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.db.models import KnowledgeItem, OrgRule, User
from backend.app.db.session import append_audit_event


SEED_USERS = [
    {
        "id": "usr-priya-ops",
        "name": "Priya Sharma",
        "email": "priya.ops@collectops.local",
        "role": "requester",
        "team": "collections_ops",
    },
    {
        "id": "usr-vikram-risk",
        "name": "Vikram Iyer",
        "email": "vikram.risk@collectops.local",
        "role": "requester",
        "team": "risk_compliance",
    },
    {
        "id": "usr-arjun-pm",
        "name": "Arjun Mehta",
        "email": "arjun.pm@collectops.local",
        "role": "product_manager",
        "team": "product",
    },
    {
        "id": "usr-rohan-eng",
        "name": "Rohan Nair",
        "email": "rohan.eng@collectops.local",
        "role": "engineer",
        "team": "platform_eng",
    },
    {
        "id": "usr-kavita-admin",
        "name": "Kavita Rao",
        "email": "kavita.admin@collectops.local",
        "role": "admin",
        "team": "compliance_admin",
    },
]

SEED_ORG_RULES = [
    {
        "id": "rule-comp-1900",
        "rule_key": "RULE-COMP-1900",
        "category": "compliance",
        "title": "RBI/TRAI Collection Calling Window (08:00 - 19:00)",
        "rule_text": (
            "Collection calls to customers are strictly prohibited between 19:00 (7 PM) and 08:00 (8 AM) "
            "customer local time. Enforced via CALL_WINDOW_START=08:00 and CALL_WINDOW_END=19:00."
        ),
        "enforcement_level": "mandatory",
        "domain_tags": ["dialer", "calling_hours", "7pm", "19:00", "compliance", "rbi", "trai"],
    },
    {
        "id": "rule-priv-pii",
        "rule_key": "RULE-PRIV-PII",
        "category": "security",
        "title": "DPDP Customer PII Masking in Exports & Reports",
        "rule_text": (
            "Customer data exports and downloadable reports must mask phone numbers (last 4 digits only) "
            "and must never expose unmasked PAN or KYC identifiers. Mandatory privacy control."
        ),
        "enforcement_level": "mandatory",
        "domain_tags": ["reports", "export", "csv", "pii", "pan", "phone", "privacy", "security"],
    },
    {
        "id": "rule-sla-recon",
        "rule_key": "RULE-SLA-ESC",
        "category": "business_logic",
        "title": "Collection Dashboard Reconciliation Definition",
        "rule_text": (
            "Daily collection totals must be aggregated in IST (Asia/Kolkata, +05:30) and include both "
            "SETTLED and PENDING_SETTLEMENT payments (excluding FAILED and REVERSED)."
        ),
        "enforcement_level": "advisory",
        "domain_tags": ["dashboard", "collections", "payments", "ist", "reconciliation", "settled"],
    },
]

SEED_KNOWLEDGE_ITEMS = [
    {
        "id": "kb-doc-dialer-acw",
        "kind": "product_doc",
        "title": "CollectOps Dialer & After-Call Work (ACW) Workflow",
        "content": (
            "Collection agents handle outbound borrower calls via CollectOps Dialer. After each connected call, "
            "agents manually log call disposition, promise-to-pay dates, and free-text notes (After-Call Work). "
            "Compliance requires customer local-time calling windows between 08:00 and 19:00."
        ),
        "domain_tags": ["dialer", "productivity", "acw", "wrap_up", "agents"],
        "status": "active",
        "trust_score": 1.0,
    },
    {
        "id": "kb-bug-whatsapp-template",
        "kind": "resolved_bug",
        "title": "Resolved Bug: WhatsApp Payment Ack Skipped on Retry Timeout",
        "content": (
            "Previously, full payment WhatsApp acknowledgements failed when template parameters exceeded 60 chars. "
            "Fixed in whatsapp.py by truncating customer_name. Note: WhatsApp Business API requires pre-approved "
            "Meta template IDs and strict single-notification idempotency per payment_id."
        ),
        "domain_tags": ["whatsapp", "notifications", "payments", "idempotency", "template"],
        "status": "active",
        "trust_score": 1.0,
    },
    {
        "id": "kb-prd-upi-recon",
        "kind": "historical_prd",
        "title": "Historical PRD: Real-Time UPI Settlement Status Tracking",
        "content": (
            "Introduced PENDING_SETTLEMENT status for UPI/IMPS collections so ops teams see collected funds "
            "immediately before T+1 bank settlement. Excluded REVERSED and FAILED transactions from totals."
        ),
        "domain_tags": ["payments", "dashboard", "upi", "pending_settlement", "collections"],
        "status": "active",
        "trust_score": 1.0,
    },
    {
        "id": "kb-old-dashboard-utc",
        "kind": "product_doc",
        "title": "Legacy 2024 Dashboard Spec (Superseded)",
        "content": (
            "Legacy v1 collection dashboard aggregated only SETTLED rows using UTC midnight cutoffs. "
            "Superseded in 2025 by IST (+05:30) reconciliation including PENDING_SETTLEMENT."
        ),
        "domain_tags": ["dashboard", "utc", "legacy"],
        "status": "superseded",
        "trust_score": 0.4,
    },
]


def sync_knowledge_fts(db: Session, item: KnowledgeItem) -> None:
    """Keep knowledge_fts virtual table synchronized for a knowledge item."""
    db.execute(text("DELETE FROM knowledge_fts WHERE item_id = :item_id"), {"item_id": item.id})
    tags_str = " ".join(json.loads(item.domain_tags_json))
    db.execute(
        text(
            "INSERT INTO knowledge_fts (item_id, title, content, tags) "
            "VALUES (:item_id, :title, :content, :tags)"
        ),
        {
            "item_id": item.id,
            "title": item.title,
            "content": item.content,
            "tags": tags_str,
        },
    )


def seed_platform_db(db: Session) -> dict[str, int]:
    """Idempotently seed users, org rules, and knowledge items into resolveai.db."""
    created_counts = {"users": 0, "org_rules": 0, "knowledge_items": 0}

    for u in SEED_USERS:
        if not db.get(User, u["id"]):
            db.add(User(**u))
            created_counts["users"] += 1

    db.flush()

    for r in SEED_ORG_RULES:
        if not db.get(OrgRule, r["id"]):
            db.add(
                OrgRule(
                    id=r["id"],
                    rule_key=r["rule_key"],
                    category=r["category"],
                    title=r["title"],
                    rule_text=r["rule_text"],
                    enforcement_level=r["enforcement_level"],
                    domain_tags_json=json.dumps(r["domain_tags"]),
                    is_active=True,
                    created_by="usr-kavita-admin",
                )
            )
            created_counts["org_rules"] += 1

    for k in SEED_KNOWLEDGE_ITEMS:
        existing = db.get(KnowledgeItem, k["id"])
        if not existing:
            item = KnowledgeItem(
                id=k["id"],
                kind=k["kind"],
                title=k["title"],
                content=k["content"],
                domain_tags_json=json.dumps(k["domain_tags"]),
                status=k["status"],
                trust_score=k["trust_score"],
            )
            db.add(item)
            db.flush()
            sync_knowledge_fts(db, item)
            created_counts["knowledge_items"] += 1

    if any(created_counts.values()):
        append_audit_event(
            db,
            actor_type="system",
            actor_id="seed_platform_db",
            action="platform.seeded",
            entity_type="system",
            entity_id="resolveai",
            after=created_counts,
            reason="Initial deterministic platform seed",
        )

    db.commit()
    return created_counts
