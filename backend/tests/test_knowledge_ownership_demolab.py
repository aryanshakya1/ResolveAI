"""Tests for Hours 17-20: Knowledge Base (FTS5), Org Rules, Feedback, Ownership,
Follow-up Scheduler, Notifications, Post-Delivery Validation, and 5-Scenario Demo Lab.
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
from backend.app.db.models import AuditEvent, Case, KnowledgeItem, PrProposal
from backend.app.db.seed import seed_platform_db
from backend.app.db.session import build_engine, get_db, init_platform_db
from backend.app.main import app


@pytest.fixture
def isolated_env(tmp_path):
    clear_revoked_tokens_for_tests()
    db_file = tmp_path / "test_hours17_20.db"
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
    assert res.status_code == 200, res.text
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_knowledge_fts5_search_rules_rbac_and_feedback(isolated_env):
    client, LocalSession = isolated_env
    req_headers = _login_headers(client, "priya.ops@collectops.local")
    pm_headers = _login_headers(client, "arjun.pm@collectops.local")
    admin_headers = _login_headers(client, "kavita.admin@collectops.local")

    # 1. FTS5 search + metadata/status filtering
    res_search = client.get("/api/knowledge", params={"q": "WhatsApp"}, headers=req_headers)
    assert res_search.status_code == 200, res_search.text
    items = res_search.json()["items"]
    assert any("WhatsApp" in i["title"] or "whatsapp" in i["content"].lower() for i in items)

    res_superseded = client.get("/api/knowledge", params={"status": "superseded"}, headers=req_headers)
    assert res_superseded.status_code == 200
    assert any(i["status"] == "superseded" for i in res_superseded.json()["items"])

    # 2. Requester cannot create/edit knowledge items (403); PM can create & archive
    res_forbidden = client.post(
        "/api/knowledge",
        json={
            "kind": "runbook",
            "title": "Unauthorized KB",
            "content": "Should be blocked for requester role.",
            "domain_tags": ["ops"],
        },
        headers=req_headers,
    )
    assert res_forbidden.status_code == 403

    res_create = client.post(
        "/api/knowledge",
        json={
            "kind": "runbook",
            "title": "UPI Reconciliation Runbook",
            "content": "Verify PENDING_SETTLEMENT rows before daily dashboard rollup.",
            "domain_tags": ["dashboard", "upi"],
        },
        headers=pm_headers,
    )
    assert res_create.status_code == 201, res_create.text
    kb_id = res_create.json()["item"]["id"]

    res_patch = client.patch(
        f"/api/knowledge/{kb_id}",
        json={"status": "archived"},
        headers=pm_headers,
    )
    assert res_patch.status_code == 200, res_patch.text
    assert res_patch.json()["item"]["status"] == "archived"

    # 3. Mandatory org rules retrieval & Admin-only rule mutations
    res_rules = client.get("/api/knowledge/rules", headers=req_headers)
    assert res_rules.status_code == 200
    rule_keys = {r["rule_key"] for r in res_rules.json()["rules"]}
    assert {"RULE-COMP-1900", "RULE-PRIV-PII"}.issubset(rule_keys)

    res_rule_forbidden = client.post(
        "/api/knowledge/rules",
        json={
            "rule_key": "RULE-TEST-001",
            "category": "security",
            "title": "PM cannot create rule",
            "rule_text": "Only Admin can manage organisation rules.",
            "enforcement_level": "mandatory",
            "domain_tags": ["security"],
        },
        headers=pm_headers,
    )
    assert res_rule_forbidden.status_code == 403

    res_rule_admin = client.post(
        "/api/knowledge/rules",
        json={
            "rule_key": "RULE-TEST-001",
            "category": "security",
            "title": "Admin Rule Created",
            "rule_text": "Audit trails must never be disabled in any environment.",
            "enforcement_level": "mandatory",
            "domain_tags": ["audit"],
        },
        headers=admin_headers,
    )
    assert res_rule_admin.status_code in (200, 201), res_rule_admin.text
    new_rule_id = res_rule_admin.json()["rule"]["id"]

    res_rule_update = client.patch(
        f"/api/knowledge/rules/{new_rule_id}",
        json={"is_active": False},
        headers=admin_headers,
    )
    assert res_rule_update.status_code == 200, res_rule_update.text
    assert res_rule_update.json()["rule"]["is_active"] is False

    # 4. Human feedback persistence creates a human_correction KnowledgeItem (no auto-retraining)
    case_res = client.post(
        "/api/cases",
        json={"description": "Dashboard total mismatch for Mumbai.", "priority": "high"},
        headers=req_headers,
    )
    assert case_res.status_code == 201, case_res.text
    case_id = case_res.json()["case"]["id"]

    fb_res = client.post(
        "/api/knowledge/feedback",
        json={
            "case_id": case_id,
            "target_type": "classification",
            "target_id": case_id,
            "is_correct": False,
            "feedback_label": "incorrect_classification",
            "correction_note": "Confirmed UTC cutoff bug in dashboard aggregation, not a feature request.",
        },
        headers=pm_headers,
    )
    assert fb_res.status_code == 201, fb_res.text
    fb_data = fb_res.json()["feedback"]
    assert fb_data["feedback_label"] == "incorrect_classification"
    assert fb_data["generated_knowledge_id"] is not None

    with LocalSession() as db:
        corr = db.query(KnowledgeItem).filter(KnowledgeItem.id == fb_data["generated_knowledge_id"]).first()
        assert corr is not None
        assert corr.kind == "human_correction"
        assert "UTC cutoff" in corr.content


def test_ownership_scheduler_notifications_and_duplicate_prevention(isolated_env):
    client, _ = isolated_env
    req_headers = _login_headers(client, "priya.ops@collectops.local")
    pm_headers = _login_headers(client, "arjun.pm@collectops.local")
    eng_headers = _login_headers(client, "rohan.eng@collectops.local")

    case_res = client.post(
        "/api/cases",
        json={"description": "Investigate slow dialer API response times.", "priority": "high"},
        headers=req_headers,
    )
    assert case_res.status_code == 201, case_res.text
    case_id = case_res.json()["case"]["id"]

    # Requester cannot assign case owner (403); PM can assign Engineer
    assign_forbidden = client.post(
        f"/api/cases/{case_id}/assign",
        json={"owner_user_id": "usr-rohan-eng"},
        headers=req_headers,
    )
    assert assign_forbidden.status_code == 403

    assign_ok = client.post(
        f"/api/cases/{case_id}/assign",
        json={"owner_user_id": "usr-rohan-eng"},
        headers=pm_headers,
    )
    assert assign_ok.status_code == 200, assign_ok.text
    assert assign_ok.json()["assigned_owner_id"] == "usr-rohan-eng"

    # Schedule follow-up due immediately; second identical schedule prevents duplicate
    job1 = client.post(
        "/api/ownership/followups",
        json={
            "case_id": case_id,
            "job_type": "nudge_approval",
            "target_user_id": "usr-rohan-eng",
            "due_in_seconds": 0,
        },
        headers=pm_headers,
    )
    assert job1.status_code == 201, job1.text
    assert job1.json()["duplicate_prevented"] is False

    job2 = client.post(
        "/api/ownership/followups",
        json={
            "case_id": case_id,
            "job_type": "nudge_approval",
            "target_user_id": "usr-rohan-eng",
            "due_in_seconds": 0,
        },
        headers=pm_headers,
    )
    assert job2.status_code == 201, job2.text
    assert job2.json()["duplicate_prevented"] is True
    assert job2.json()["job_id"] == job1.json()["job_id"]

    # Manual scheduler trigger executes due jobs & creates simulated internal notification
    sched_res = client.post("/api/ownership/scheduler/run", headers=pm_headers)
    assert sched_res.status_code == 200, sched_res.text
    assert sched_res.json()["executed"] >= 1
    assert sched_res.json()["notifications_created"] >= 1

    # Engineer sees simulated internal notification and marks it read
    overview_res = client.get("/api/ownership/overview", headers=eng_headers)
    assert overview_res.status_code == 200, overview_res.text
    notifs = overview_res.json()["notifications"]
    assert len(notifs) >= 1
    notif_id = notifs[0]["id"]

    read_res = client.post(f"/api/ownership/notifications/{notif_id}/read", headers=eng_headers)
    assert read_res.status_code == 200, read_res.text
    assert read_res.json()["is_read"] is True


def test_post_delivery_validation_confirm_and_reopen(isolated_env):
    client, LocalSession = isolated_env
    req_headers = _login_headers(client, "priya.ops@collectops.local")

    # Create two resolved cases directly to test both Confirm->Closed and Reject->Reopened
    c1 = client.post(
        "/api/cases",
        json={"description": "Confirmed dashboard fix test case.", "priority": "medium"},
        headers=req_headers,
    ).json()["case"]["id"]
    c2 = client.post(
        "/api/cases",
        json={"description": "Reopened dashboard fix test case.", "priority": "high"},
        headers=req_headers,
    ).json()["case"]["id"]

    with LocalSession() as db:
        for cid in (c1, c2):
            row = db.query(Case).filter(Case.id == cid).first()
            row.status = "resolved"
        db.add(
            PrProposal(
                case_id=c2,
                branch_name="fix/test-preserved-pr",
                title="Preserved PR before reopen",
                root_cause_summary="UTC cutoff mismatch in dashboard aggregation",
                diff_patch="--- a/x.py\n+++ b/x.py\n",
                files_changed_json='["sandbox_app/collectops/dashboard.py"]',
                test_command="pytest sandbox_app/tests/test_dashboard.py",
                test_passed=True,
                test_output="2 passed",
                status="merged",
                reviewed_by="usr-rohan-eng",
            )
        )
        db.commit()

    # 1. Confirm fix -> closed
    res_confirm = client.post(
        f"/api/cases/{c1}/validate-delivery",
        json={"confirmed": True, "feedback_note": "Mumbai totals match ledger now."},
        headers=req_headers,
    )
    assert res_confirm.status_code == 200, res_confirm.text
    assert res_confirm.json()["case_status"] == "closed"

    # 2. Report issue persists -> reopened, preserves PR history & records audit event
    res_reopen = client.post(
        f"/api/cases/{c2}/validate-delivery",
        json={"confirmed": False, "feedback_note": "Mismatch still occurs for late-night UPI settlements."},
        headers=req_headers,
    )
    assert res_reopen.status_code == 200, res_reopen.text
    assert res_reopen.json()["case_status"] == "reopened"

    with LocalSession() as db:
        preserved_pr = db.query(PrProposal).filter(PrProposal.case_id == c2).first()
        assert preserved_pr is not None
        assert preserved_pr.status == "merged"
        reopen_audit = (
            db.query(AuditEvent)
            .filter(AuditEvent.entity_id == c2, AuditEvent.action == "case.reopened")
            .first()
        )
        assert reopen_audit is not None


@pytest.mark.parametrize(
    "scenario_id,expected_category",
    [
        ("scenario_1", "bug"),
        ("scenario_2", "new_feature"),
        ("scenario_3", "config_or_ops"),
        ("scenario_4", "new_feature"),
        ("scenario_5", "bug"),
    ],
)
def test_demo_lab_all_five_scenarios_real_orchestration(isolated_env, scenario_id, expected_category):
    client, _ = isolated_env
    pm_headers = _login_headers(client, "arjun.pm@collectops.local")

    # List scenarios
    list_res = client.get("/api/demo/scenarios", headers=pm_headers)
    assert list_res.status_code == 200
    assert len(list_res.json()["scenarios"]) == 5

    # Reset before running
    reset_res = client.post(f"/api/demo/scenarios/{scenario_id}/reset", headers=pm_headers)
    assert reset_res.status_code == 200

    # Execute through real orchestrator
    run_res = client.post(f"/api/demo/scenarios/{scenario_id}/run", headers=pm_headers)
    assert run_res.status_code == 200, run_res.text
    data = run_res.json()

    assert data["scenario_id"] == scenario_id
    assert data["case"]["id"]
    assert data["case"]["category"] == expected_category
    assert len(data["runs"]) >= 1
    assert data["runs"][0]["status"] in {"completed", "awaiting_human"}

    if scenario_id == "scenario_1":
        assert data["artifacts"]["pr_proposals_count"] >= 1
        assert data["artifacts"]["pending_approvals_count"] >= 1
    elif scenario_id == "scenario_2":
        assert data["artifacts"]["prds_count"] >= 1
    elif scenario_id == "scenario_3":
        assert data["artifacts"]["pr_proposals_count"] == 0
        assert data["case"]["status"] == "resolved"
    elif scenario_id == "scenario_4":
        assert data["artifacts"]["conflicts_count"] >= 1
    elif scenario_id == "scenario_5":
        assert data["artifacts"]["tickets_count"] >= 1
        assert data["case"]["status"] == "escalated"
