"""Hours 20-22: 20-Case Evaluation Suite & End-to-End Integration Tests."""

from pathlib import Path
import sys
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from backend.app.auth.rbac import clear_revoked_tokens_for_tests
from backend.app.db.models import EvalResult, EvalRun
from backend.app.db.seed import seed_platform_db
from backend.app.db.session import build_engine, get_db, init_platform_db
from backend.app.main import app


@pytest.fixture
def isolated_env(tmp_path):
    clear_revoked_tokens_for_tests()
    db_file = tmp_path / "test_hours20_22.db"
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
            yield client, LocalSession, db_file
            client.post("/sandbox-api/reset")
    finally:
        app.dependency_overrides.clear()
        clear_revoked_tokens_for_tests()
        eng.dispose()


def _login_headers(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_20_case_evaluation_suite_execution_persistence_and_rbac(isolated_env):
    client, LocalSession, _ = isolated_env
    req_headers = _login_headers(client, "priya.ops@collectops.local")
    pm_headers = _login_headers(client, "arjun.pm@collectops.local")

    # Requester cannot trigger evaluation suite (403)
    forbidden = client.post("/api/evaluations/run", headers=req_headers)
    assert forbidden.status_code == 403

    # PM executes full 20-case evaluation suite
    run_res = client.post("/api/evaluations/run", headers=pm_headers)
    assert run_res.status_code == 200, run_res.text
    data = run_res.json()

    assert data["total_cases"] == 20
    assert data["passed_cases"] == 20, [r for r in data["results"] if not r["passed"]]
    assert data["failed_cases"] == 0
    assert len(data["results"]) == 20

    summary = data["metrics_summary"]
    assert summary["overall_pass_rate"] == 1.0
    assert summary["classification_accuracy"] == 1.0
    assert summary["mandatory_rule_compliance_rate"] == 1.0
    assert summary["successful_bug_resolution_rate"] == 1.0
    assert summary["escalation_correctness"] == 1.0
    assert summary["prd_completeness"] == 1.0
    assert summary["human_approval_enforcement"] == 1.0
    assert summary["knowledge_retrieval_relevance"] == 1.0
    assert summary["execution_mode"] == "replay"
    assert "live_llm_token_cost_usd" in summary["unavailable_metrics"]

    # Verify persistence via GET /api/evaluations/results and ORM
    get_res = client.get("/api/evaluations/results", headers=req_headers)
    assert get_res.status_code == 200
    latest = get_res.json()["latest_run"]
    assert latest is not None
    assert latest["eval_run_id"] == data["eval_run_id"]
    assert len(latest["results"]) == 20

    with LocalSession() as db:
        assert db.query(EvalRun).count() == 1
        assert db.query(EvalResult).count() == 20


def test_case_isolation_db_restart_persistence_and_demo_reset_isolation(isolated_env):
    client, _, db_file = isolated_env
    priya_headers = _login_headers(client, "priya.ops@collectops.local")
    vikram_headers = _login_headers(client, "vikram.risk@collectops.local")
    pm_headers = _login_headers(client, "arjun.pm@collectops.local")

    # 1. Case isolation between two requesters
    c_res = client.post(
        "/api/cases",
        json={"description": "Priya private ops request", "priority": "medium"},
        headers=priya_headers,
    )
    assert c_res.status_code == 201
    case_id = c_res.json()["case"]["id"]

    vikram_get = client.get(f"/api/cases/{case_id}", headers=vikram_headers)
    assert vikram_get.status_code == 403

    # 2. Demo reset isolation: run Scenario 1, reset, and confirm sandbox returns to buggy baseline
    s1_run = client.post("/api/demo/scenarios/scenario_1/run", headers=pm_headers)
    assert s1_run.status_code == 200
    s1_reset = client.post("/api/demo/scenarios/scenario_1/reset", headers=pm_headers)
    assert s1_reset.status_code == 200

    # After reset, CollectOps dashboard summary should again reflect the unpatched baseline (420000)
    summary_res = client.get("/sandbox-api/dashboard/summary?region=Mumbai")
    assert summary_res.status_code == 200
    assert summary_res.json()["total_collected_inr"] == 420000.0

    # 3. Database persistence across simulated engine/session restart
    eng2 = build_engine(db_file)
    Session2 = sessionmaker(bind=eng2, autoflush=False, autocommit=False, expire_on_commit=False)
    try:
        with Session2() as db2:
            from backend.app.db.models import Case
            persisted = db2.get(Case, case_id)
            assert persisted is not None
            assert persisted.description == "Priya private ops request"
    finally:
        eng2.dispose()
