"""Tests for Hours 2-5: Signed Bearer auth, RBAC, Case CRUD, Context, and DB-driven Dashboard."""

from pathlib import Path
import sys
import time
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from backend.app.auth.rbac import clear_revoked_tokens_for_tests, create_session_token
from backend.app.db.models import ApprovalRequest, AuditEvent, Case, User
from backend.app.db.seed import seed_platform_db
from backend.app.db.session import build_engine, get_db, init_platform_db
from backend.app.main import app


@pytest.fixture
def isolated_client(tmp_path):
    """Provide a FastAPI TestClient backed by a fresh temporary SQLite platform DB."""
    clear_revoked_tokens_for_tests()
    db_file = tmp_path / "test_hours2_5.db"
    eng = build_engine(db_file)
    init_platform_db(eng)
    LocalSession = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    seed_session = LocalSession()
    seed_platform_db(seed_session)
    seed_session.close()

    def _override_get_db():
        db = LocalSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as client:
            yield client, LocalSession
    finally:
        app.dependency_overrides.clear()
        clear_revoked_tokens_for_tests()
        eng.dispose()


def _login_headers(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email})
    assert res.status_code == 200
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_auth_rejects_missing_token_tampered_token_expired_token_and_x_user_id(isolated_client):
    client, LocalSession = isolated_client

    # No auth -> 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/cases").status_code == 401
    assert client.get("/api/dashboard/overview").status_code == 401

    # Raw X-User-Id header MUST NOT grant access
    assert client.get("/api/auth/me", headers={"X-User-Id": "usr-kavita-admin"}).status_code == 401
    assert client.get("/api/cases", headers={"X-User-Id": "usr-kavita-admin"}).status_code == 401

    # Tampered token -> 401
    hdrs = _login_headers(client, "priya.ops@collectops.local")
    bad_token = hdrs["Authorization"] + "tamper"
    assert client.get("/api/auth/me", headers={"Authorization": bad_token}).status_code == 401

    # Expired token -> 401
    db = LocalSession()
    user = db.get(User, "usr-priya-ops")
    db.close()
    expired_tok, _ = create_session_token(user, ttl_seconds=-10)
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_tok}"}).status_code
        == 401
    )


def test_login_me_and_logout_revocation(isolated_client):
    client, _ = isolated_client

    hdrs = _login_headers(client, "arjun.pm@collectops.local")
    me = client.get("/api/auth/me", headers=hdrs)
    assert me.status_code == 200
    assert me.json()["role"] == "product_manager"

    out = client.post("/api/auth/logout", headers=hdrs)
    assert out.status_code == 200

    # Revoked token must fail
    assert client.get("/api/auth/me", headers=hdrs).status_code == 401


def test_case_lifecycle_and_rbac_isolation(isolated_client):
    client, LocalSession = isolated_client
    priya_hdrs = _login_headers(client, "priya.ops@collectops.local")
    vikram_hdrs = _login_headers(client, "vikram.risk@collectops.local")
    pm_hdrs = _login_headers(client, "arjun.pm@collectops.local")

    # Priya creates a request
    create_res = client.post(
        "/api/cases",
        headers=priya_hdrs,
        json={"description": "The collection dashboard is showing incorrect numbers.", "priority": "high"},
    )
    assert create_res.status_code == 201
    case_id = create_res.json()["case"]["id"]
    assert create_res.json()["case"]["case_key"].startswith("CASE-")

    # Priya posts follow-up message
    msg_res = client.post(
        f"/api/cases/{case_id}/messages",
        headers=priya_hdrs,
        json={"content": "Specifically Mumbai today shows 4.2L instead of 5.8L."},
    )
    assert msg_res.status_code == 201

    # Vikram (another requester not in thread) cannot view Priya's case
    assert client.get(f"/api/cases/{case_id}", headers=vikram_hdrs).status_code == 403
    assert len(client.get("/api/cases", headers=vikram_hdrs).json()["cases"]) == 0

    # Priya cannot mutate status/ownership via PATCH
    assert (
        client.patch(f"/api/cases/{case_id}", headers=priya_hdrs, json={"status": "closed"}).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/cases/{case_id}/context",
            headers=priya_hdrs,
            json={"sufficiency_score": 0.9},
        ).status_code
        == 403
    )

    # PM CAN view, update classification/status, and update structured context
    pm_detail = client.get(f"/api/cases/{case_id}", headers=pm_hdrs)
    assert pm_detail.status_code == 200
    assert len(pm_detail.json()["messages"]) == 2

    upd = client.patch(
        f"/api/cases/{case_id}",
        headers=pm_hdrs,
        json={"status": "investigating", "current_category": "bug"},
    )
    assert upd.status_code == 200
    assert upd.json()["case"]["status"] == "investigating"
    assert upd.json()["case"]["current_category"] == "bug"

    ctx_upd = client.patch(
        f"/api/cases/{case_id}/context",
        headers=pm_hdrs,
        json={"missing_dimensions": ["payment_settlement_status"], "sufficiency_score": 0.65},
    )
    assert ctx_upd.status_code == 200
    assert ctx_upd.json()["working_memory"]["sufficiency_score"] == 0.65

    # Verify audit events persisted
    db = LocalSession()
    try:
        actions = [
            ev.action
            for ev in db.query(AuditEvent).filter(AuditEvent.case_id == case_id).all()
        ]
        assert "case.created" in actions
        assert "message.posted" in actions
        assert "case.updated" in actions
        assert "context.updated" in actions
    finally:
        db.close()


def test_dashboard_overview_calculated_from_database(isolated_client):
    client, LocalSession = isolated_client
    pm_hdrs = _login_headers(client, "arjun.pm@collectops.local")

    # Empty state first
    empty = client.get("/api/dashboard/overview", headers=pm_hdrs).json()
    assert empty["kpis"]["total_requests"] == 0
    assert empty["kpis"]["open_bugs"] == 0
    assert empty["kpis"]["avg_resolution_hours"] is None
    assert empty["kpis"]["ai_success_rate"] is None
    assert empty["status_distribution"] == []

    # Create 2 cases: 1 open bug, 1 resolved autonomously
    c1 = client.post(
        "/api/cases",
        headers=pm_hdrs,
        json={"description": "Bug 1: dashboard wrong", "priority": "high"},
    ).json()["case"]["id"]
    c2 = client.post(
        "/api/cases",
        headers=pm_hdrs,
        json={"description": "Bug 2: fixed autonomously", "priority": "medium"},
    ).json()["case"]["id"]

    client.patch(f"/api/cases/{c1}", headers=pm_hdrs, json={"current_category": "bug", "status": "investigating"})
    client.patch(f"/api/cases/{c2}", headers=pm_hdrs, json={"current_category": "bug", "status": "resolved"})

    db = LocalSession()
    try:
        db.add(
            ApprovalRequest(
                case_id=c1,
                gate_type="merge_pr",
                target_entity_type="pr_proposal",
                target_entity_id="pr-1",
                required_role="engineer",
                summary="Review dashboard patch",
                status="pending",
            )
        )
        db.commit()
    finally:
        db.close()

    after = client.get("/api/dashboard/overview", headers=pm_hdrs).json()
    assert after["kpis"]["total_requests"] == 2
    assert after["kpis"]["open_bugs"] == 1
    assert after["kpis"]["resolved_autonomously"] == 1
    assert after["kpis"]["pending_approvals"] == 1
    assert after["kpis"]["avg_resolution_hours"] is not None
    assert len(after["recently_resolved"]) == 1
    assert len(after["pending_actions"]) == 1
