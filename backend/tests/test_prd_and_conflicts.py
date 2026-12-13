"""Tests for Hours 14-17: PM Discovery, 17-Section PRD, Versioning, Diffs, Comments,
Stakeholder Conflict Resolution, and Non-Bypassable Privacy Precedence.
"""

from pathlib import Path
import sys
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from backend.app.auth.rbac import clear_revoked_tokens_for_tests
from backend.app.db.models import AuditEvent
from backend.app.db.seed import seed_platform_db
from backend.app.db.session import build_engine, get_db, init_platform_db
from backend.app.main import app
from backend.app.services.prd_engine import PRD_SECTIONS


@pytest.fixture
def isolated_env(tmp_path):
    clear_revoked_tokens_for_tests()
    db_file = tmp_path / "test_hours14_17.db"
    eng = build_engine(db_file)
    init_platform_db(eng)
    LocalSession = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    seed_db = LocalSession()
    seed_platform_db(seed_db)
    seed_db.close()

    def _override_get_db():
        db = LocalSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as client:
            client.post("/sandbox-api/reset")
            yield client, LocalSession
            client.post("/sandbox-api/reset")
    finally:
        app.dependency_overrides.clear()
        clear_revoked_tokens_for_tests()
        eng.dispose()


def _login_headers(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_scenario_2_pm_discovery_17_section_prd_edit_diff_comments_and_approval(isolated_env):
    client, LocalSession = isolated_env
    priya_hdrs = _login_headers(client, "priya.ops@collectops.local")
    pm_hdrs = _login_headers(client, "arjun.pm@collectops.local")

    # Turn 1: Ambiguous product request -> challenges assumption & asks follow-up
    c_res = client.post(
        "/api/cases",
        headers=priya_hdrs,
        json={"description": "We need AI to improve agent productivity.", "run_agent": True},
    )
    assert c_res.status_code == 201
    case_id = c_res.json()["case"]["id"]

    # Turn 2: Clarifies ACW wrap-up bottleneck + Mumbai cohort -> hands off to PM agent & generates 17-section PRD
    m_res = client.post(
        f"/api/cases/{case_id}/messages",
        headers=priya_hdrs,
        json={
            "content": "Agents spend 4-5 minutes on wrap-up notes and dispositions for the Mumbai cohort; cut wrap-up time in half.",
            "run_agent": True,
        },
    )
    assert m_res.status_code == 201

    prd_bundle = client.get(f"/api/cases/{case_id}/prds", headers=pm_hdrs).json()
    assert len(prd_bundle["prds"]) == 1
    prd_v1 = prd_bundle["prds"][0]
    assert prd_v1["version_number"] == 1
    assert prd_v1["status"] == "pending_approval"
    for sec in PRD_SECTIONS:
        assert sec in prd_v1["sections"]
        assert prd_v1["sections"][sec]
    assert len(prd_bundle["decisions"]) >= 2

    # Edit PRD as PM -> creates v2 while preserving v1
    updated_sections = dict(prd_v1["sections"])
    updated_sections["rollout_considerations"] = "Pilot with 10 Mumbai agents in Week 1, then expand to Delhi."
    edit_res = client.patch(
        f"/api/cases/{case_id}/prds",
        headers=pm_hdrs,
        json={
            "title": prd_v1["title"],
            "sections": updated_sections,
            "change_summary": "Clarified Mumbai Week 1 pilot rollout cohort",
        },
    )
    assert edit_res.status_code == 200
    prd_v2 = edit_res.json()["prd"]
    assert prd_v2["version_number"] == 2

    # Diff between v1 and v2 detects exact changed section
    diff_res = client.get(
        f"/api/prds/{prd_v2['id']}/diff?other_id={prd_v1['id']}",
        headers=pm_hdrs,
    ).json()
    changed = [s for s in diff_res["sections"] if s["changed"]]
    assert len(changed) == 1
    assert changed[0]["section"] == "rollout_considerations"

    # Stakeholder comment on PRD v2
    cm_res = client.post(
        f"/api/prds/{prd_v2['id']}/comments",
        headers=priya_hdrs,
        json={"section": "rollout_considerations", "comment_text": "10 Mumbai agents works for Ops."},
    )
    assert cm_res.status_code == 201

    # RBAC: requester CANNOT approve PRD
    assert (
        client.post(f"/api/prds/{prd_v2['id']}/approve", headers=priya_hdrs, json={"comment": "Self approve"}).status_code
        == 403
    )

    # PM approves PRD -> creates ENG-* ticket & audit event
    app_res = client.post(
        f"/api/prds/{prd_v2['id']}/approve",
        headers=pm_hdrs,
        json={"comment": "Approved for sprint delivery"},
    )
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "approved"
    assert len(app_res.json()["tickets_created"]) == 1

    db = LocalSession()
    try:
        actions = [ev.action for ev in db.query(AuditEvent).filter(AuditEvent.case_id == case_id).all()]
        assert "prd.version_created" in actions
        assert "prd.comment_added" in actions
        assert "prd.approved" in actions
        assert "ticket.created_from_prd" in actions
    finally:
        db.close()


def test_scenario_4_conflict_preservation_and_non_bypassable_privacy_rules(isolated_env):
    client, LocalSession = isolated_env
    priya_hdrs = _login_headers(client, "priya.ops@collectops.local")
    vikram_hdrs = _login_headers(client, "vikram.risk@collectops.local")
    pm_hdrs = _login_headers(client, "arjun.pm@collectops.local")
    admin_hdrs = _login_headers(client, "kavita.admin@collectops.local")

    # Stakeholder A (Priya) requests downloadable collection reports
    c_res = client.post(
        "/api/cases",
        headers=priya_hdrs,
        json={
            "description": "We need an option to download reports with daily collection metrics for the Mumbai cohort.",
            "run_agent": True,
        },
    )
    assert c_res.status_code == 201
    case_id = c_res.json()["case"]["id"]

    # Add Stakeholder B (Vikram, Risk/Compliance) to case
    part_res = client.post(
        f"/api/cases/{case_id}/participants",
        headers=pm_hdrs,
        json={"user_id": "usr-vikram-risk"},
    )
    assert part_res.status_code == 200

    # Stakeholder B provides contradictory requirement citing security/privacy
    m_res = client.post(
        f"/api/cases/{case_id}/messages",
        headers=vikram_hdrs,
        json={
            "content": "Customer reports must not be downloadable with unmasked phone or PAN because of data security policies.",
            "run_agent": True,
        },
    )
    assert m_res.status_code == 201

    prds_after_conflict = client.get(f"/api/cases/{case_id}/prds", headers=pm_hdrs).json()
    assert len(prds_after_conflict["conflicts"]) == 1
    conflict = prds_after_conflict["conflicts"][0]
    assert conflict["status"] == "open"
    assert conflict["analysis"]["mandatory_rule_key"] == "RULE-PRIV-PII"

    # Original agreed decision is preserved (marked conflicted, NOT deleted/overwritten)
    assert len(prds_after_conflict["decisions"]) == 1
    assert "download reports" in prds_after_conflict["decisions"][0]["statement"].lower()

    # PRD edits & approvals are blocked while conflict is open
    assert (
        client.patch(
            f"/api/cases/{case_id}/prds",
            headers=pm_hdrs,
            json={
                "title": "Blocked edit",
                "sections": prds_after_conflict["prds"][0]["sections"],
                "change_summary": "Should block",
            },
        ).status_code
        == 409
    )

    approvals = client.get("/api/approvals?status=pending", headers=pm_hdrs).json()["approvals"]
    conflict_ap = next(a for a in approvals if a["gate_type"] == "resolve_conflict")

    # Even an ADMIN cannot approve a privacy-violating resolution (unmasked PAN/phone)!
    bypass_res = client.post(
        f"/api/approvals/{conflict_ap['id']}/approve",
        headers=admin_hdrs,
        json={
            "resolution_type": "compromise",
            "resolution_note": "Allow export with unmasked PAN and raw phone numbers for ops.",
        },
    )
    assert bypass_res.status_code == 403
    assert "RULE-PRIV-PII" in bypass_res.json()["detail"]

    # Compliant resolution succeeds -> supersedes old decision, creates new agreed decision & PRD v2
    ok_res = client.post(
        f"/api/approvals/{conflict_ap['id']}/approve",
        headers=pm_hdrs,
        json={
            "resolution_type": "compromise",
            "resolution_note": "Allow CSV download with masked phone numbers (last 4 digits) and exclude PAN/KYC per RULE-PRIV-PII.",
        },
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["conflict_status"] == "resolved_compromise"

    final_bundle = client.get(f"/api/cases/{case_id}/prds", headers=pm_hdrs).json()
    assert len(final_bundle["prds"]) == 2  # PRD v1 preserved, PRD v2 generated!
    assert final_bundle["prds"][0]["version_number"] == 2
    assert len(final_bundle["decisions"]) == 2  # DEC-01 superseded, DEC-02 agreed

    db = LocalSession()
    try:
        actions = [ev.action for ev in db.query(AuditEvent).filter(AuditEvent.case_id == case_id).all()]
        assert "conflict.flagged" in actions
        assert "compliance.bypass_blocked" in actions
        assert "conflict.resolved" in actions
    finally:
        db.close()
