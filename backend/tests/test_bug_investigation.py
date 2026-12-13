"""Tests for Hours 9-14: 11 Sandbox Tools, Security Guardrails, Autonomous Bug Resolution,
Retry-then-Pass, Two-Failure Escalation, PR Approval/Merge, and Compliance/Privacy Preservation.
"""

from pathlib import Path
import subprocess
import sys
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from backend.app.agent.orchestrator import AgentOrchestrator
from backend.app.agent.tool_registry import ToolExecutionContext
from backend.app.agent.tools import build_default_tool_registry
from backend.app.auth.rbac import clear_revoked_tokens_for_tests
from backend.app.db.models import Case, EngineeringTicket, PrProposal, User
from backend.app.db.seed import seed_platform_db
from backend.app.db.session import build_engine, get_db, init_platform_db
from backend.app.llm.client import LLMClient, LLMResponse, LLMToolCall
from backend.app.main import app
from backend.app.sandbox_security import SandboxSecurityError, run_allowlisted_sandbox_command


@pytest.fixture
def isolated_env(tmp_path):
    clear_revoked_tokens_for_tests()
    db_file = tmp_path / "test_hours9_14.db"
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


def test_all_sandbox_tools_independently_and_security_guards(isolated_env, monkeypatch):
    client, LocalSession = isolated_env
    priya_hdrs = _login_headers(client, "priya.ops@collectops.local")
    case_id = client.post(
        "/api/cases",
        headers=priya_hdrs,
        json={"description": "Test individual sandbox tools"},
    ).json()["case"]["id"]

    db = LocalSession()
    try:
        case = db.get(Case, case_id)
        eng_user = db.get(User, "usr-rohan-eng")
        reg = build_default_tool_registry()
        ctx = ToolExecutionContext(db=db, user=eng_user, case=case, agent_run_id="unit-tools")
        all_names = tuple(reg._tools.keys())

        # 1. query_sandbox_logs
        st, out, _ = reg.execute(name="query_sandbox_logs", raw_args={"service": "dashboard"}, allowed_names=all_names, ctx=ctx)
        assert st == "ok" and out["count"] >= 1

        # 2. call_sandbox_api (and reject /reset or external paths)
        st, out, _ = reg.execute(name="call_sandbox_api", raw_args={"endpoint": "/sandbox-api/dashboard/summary", "query_params": {"region": "MUMBAI"}}, allowed_names=all_names, ctx=ctx)
        assert st == "ok" and out["response"]["total_collected_inr"] == 420000.0
        st_bad, _, _ = reg.execute(name="call_sandbox_api", raw_args={"endpoint": "/sandbox-api/reset"}, allowed_names=all_names, ctx=ctx)
        assert st_bad == "error"

        # 3. query_sandbox_db (and reject SQL mutation)
        st, out, _ = reg.execute(name="query_sandbox_db", raw_args={"sql": "SELECT key, value FROM sandbox_config"}, allowed_names=all_names, ctx=ctx)
        assert st == "ok" and out["row_count"] >= 4
        st_sql_bad, _, _ = reg.execute(name="query_sandbox_db", raw_args={"sql": "DROP TABLE payments"}, allowed_names=all_names, ctx=ctx)
        assert st_sql_bad == "error"

        # 4. search_sandbox_code
        st, out, _ = reg.execute(name="search_sandbox_code", raw_args={"pattern": "PENDING_SETTLEMENT", "subdir": "collectops"}, allowed_names=all_names, ctx=ctx)
        assert st == "ok" and out["match_count"] >= 0

        # 5. read_sandbox_file (and reject traversal / symlink)
        st, out, _ = reg.execute(name="read_sandbox_file", raw_args={"relative_path": "collectops/services/dashboard.py", "start_line": 1, "end_line": 25}, allowed_names=all_names, ctx=ctx)
        assert st == "ok" and "get_dashboard_summary" in out["content"]
        st_trav, _, _ = reg.execute(name="read_sandbox_file", raw_args={"relative_path": "../backend/app/main.py"}, allowed_names=all_names, ctx=ctx)
        assert st_trav == "error"

        # 6. run_reproduction_check
        st, out, _ = reg.execute(name="run_reproduction_check", raw_args={"check_name": "dashboard_mumbai_reconciliation"}, allowed_names=all_names, ctx=ctx)
        assert st == "ok" and out["reproduced_issue"] is True

        # 7. create_sandbox_branch (rejects non-fix/* branch)
        st_bad_br, _, _ = reg.execute(name="create_sandbox_branch", raw_args={"branch_name": "main"}, allowed_names=all_names, ctx=ctx)
        assert st_bad_br == "error"
        st, out, _ = reg.execute(name="create_sandbox_branch", raw_args={"branch_name": "fix/case-unit-test"}, allowed_names=all_names, ctx=ctx)
        assert st == "ok" and out["branch_name"] == "fix/case-unit-test"

        # 8. apply_sandbox_patch & 9. run_sandbox_tests & 10. create_pull_request_proposal
        st, out, _ = reg.execute(
            name="apply_sandbox_patch",
            raw_args={
                "relative_path": "tests/test_dashboard.py",
                "old_text": '    assert blr["total_collected_inr"] == 100000.0',
                "new_text": '    assert blr["total_collected_inr"] == 100000.0\n    assert blr["timezone"] == "Asia/Kolkata"',
                "hypothesis_note": "Unit test patch",
            },
            allowed_names=all_names,
            ctx=ctx,
        )
        assert st == "ok" and out["attempt_number"] == 1

        st, out, _ = reg.execute(name="run_sandbox_tests", raw_args={"test_target": "tests/test_dashboard.py"}, allowed_names=all_names, ctx=ctx)
        assert st == "ok" and out["passed"] is True

        st, out, _ = reg.execute(
            name="create_pull_request_proposal",
            raw_args={
                "title": "Add timezone assertion",
                "root_cause_summary": "Verified dashboard timezone output.",
                "supporting_evidence": ["test_dashboard.py"],
            },
            allowed_names=all_names,
            ctx=ctx,
        )
        assert st == "ok" and out["test_passed"] is True and out["status"] == "pending_review"

        # 11. escalate_case
        st, out, _ = reg.execute(
            name="escalate_case",
            raw_args={
                "unresolved_reason": "Simulated escalation test",
                "recommended_next_steps": ["Inspect production logs"],
            },
            allowed_names=all_names,
            ctx=ctx,
        )
        assert st == "ok" and out["case_status"] == "escalated"

        # Timeout guard test on allowlisted subprocess runner
        monkeypatch.setattr(
            subprocess,
            "run",
            lambda *a, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd="pytest", timeout=1)),
        )
        with pytest.raises(subprocess.TimeoutExpired):
            run_allowlisted_sandbox_command("pytest_run", timeout_seconds=1)
    finally:
        db.close()


def test_scenario_1_dashboard_bug_resolution_and_authorized_pr_merge(isolated_env):
    client, _ = isolated_env
    priya_hdrs = _login_headers(client, "priya.ops@collectops.local")
    eng_hdrs = _login_headers(client, "rohan.eng@collectops.local")

    # Turn 1: Ambiguous bug report -> intake asks clarifying questions
    c_res = client.post(
        "/api/cases",
        headers=priya_hdrs,
        json={"description": "The collection dashboard is showing incorrect numbers.", "run_agent": True},
    )
    case_id = c_res.json()["case"]["id"]

    # Turn 2: User clarifies Mumbai 4.2L vs 5.8L -> autonomous investigation + patch + pytest + PR proposal
    m_res = client.post(
        f"/api/cases/{case_id}/messages",
        headers=priya_hdrs,
        json={"content": "Mumbai today shows 4.2L instead of 5.8L in payment records.", "run_agent": True},
    )
    assert m_res.status_code == 201

    detail = client.get(f"/api/cases/{case_id}", headers=eng_hdrs).json()
    assert detail["case"]["status"] == "awaiting_human"
    assert len(detail["pr_proposals"]) == 1
    pr = detail["pr_proposals"][0]
    assert pr["test_passed"] is True
    assert pr["status"] == "pending_review"
    assert "PENDING_SETTLEMENT" in pr["diff_patch"]

    # RBAC: requester (Priya) CANNOT approve/merge PR!
    forbidden = client.post(
        f"/api/investigations/pr/{pr['id']}/approve-merge",
        headers=priya_hdrs,
        json={"comment": "Trying to self-merge"},
    )
    assert forbidden.status_code == 403

    # Engineer approves & merges PR into sandbox main
    merged = client.post(
        f"/api/investigations/pr/{pr['id']}/approve-merge",
        headers=eng_hdrs,
        json={"comment": "Diff and regression test look solid."},
    )
    assert merged.status_code == 200
    assert merged.json()["status"] == "merged"
    assert merged.json()["case_status"] == "resolved"

    # Verify live CollectOps dashboard endpoint now returns corrected INR 580,000.0!
    after_dash = client.get("/sandbox-api/dashboard/summary?region=MUMBAI").json()
    assert after_dash["total_collected_inr"] == 580000.0


def test_scenario_3_compliance_and_non_bug_scenarios_not_patched(isolated_env):
    client, _ = isolated_env
    pm_hdrs = _login_headers(client, "arjun.pm@collectops.local")

    # Scenario 3: 7 PM calling restriction -> investigated, reclassified, NOT patched
    s3_id = client.post(
        "/api/cases",
        headers=pm_hdrs,
        json={"description": "The system is not allowing agents to call customers after 7 PM. Please fix this.", "run_agent": True},
    ).json()["case"]["id"]
    s3_detail = client.get(f"/api/cases/{s3_id}", headers=pm_hdrs).json()
    assert s3_detail["case"]["current_category"] == "config_or_ops"
    assert s3_detail["case"]["current_disposition"] == "intentional_compliance"
    assert len(s3_detail["pr_proposals"]) == 0

    # Scenario 2: Agent productivity -> stays in product_manager mode, never patched as bug
    s2_id = client.post(
        "/api/cases",
        headers=pm_hdrs,
        json={"description": "We need AI to improve agent productivity.", "run_agent": True},
    ).json()["case"]["id"]
    s2_detail = client.get(f"/api/cases/{s2_id}", headers=pm_hdrs).json()
    assert s2_detail["case"]["current_category"] == "new_feature"
    assert len(s2_detail["pr_proposals"]) == 0


def test_first_attempt_failure_followed_by_successful_retry(isolated_env):
    client, LocalSession = isolated_env
    eng_hdrs = _login_headers(client, "rohan.eng@collectops.local")
    case_id = client.post(
        "/api/cases",
        headers=eng_hdrs,
        json={"description": "Fix BLR dashboard assertion"},
    ).json()["case"]["id"]

    db = LocalSession()
    try:
        case = db.get(Case, case_id)
        case.current_category = "bug"
        case.current_mode = "bug_investigator"
        case.status = "investigating"
        db.commit()

        user = db.get(User, "usr-rohan-eng")

        class RetrySuccessLLM(LLMClient):
            def __init__(self):
                super().__init__(provider="mock")
                self.turn = 0

            def generate(self, **kwargs):
                self.turn += 1
                if self.turn == 1:
                    return LLMResponse(
                        content=None,
                        tool_calls=[
                            LLMToolCall(id="r1", name="create_sandbox_branch", arguments={"branch_name": "fix/case-retry-pass"}),
                            LLMToolCall(
                                id="r2",
                                name="apply_sandbox_patch",
                                arguments={
                                    "relative_path": "tests/test_dashboard.py",
                                    "old_text": '    assert blr["total_collected_inr"] == 100000.0',
                                    "new_text": '    assert blr["total_collected_inr"] == 999999.0',
                                    "hypothesis_note": "Attempt 1: test intentional wrong expectation",
                                },
                            ),
                            LLMToolCall(id="r3", name="run_sandbox_tests", arguments={"test_target": "tests/test_dashboard.py"}),
                        ],
                        model_name="stub-retry",
                        provider="replay_mode",
                        is_replay_mode=True,
                    )
                if self.turn == 2:
                    return LLMResponse(
                        content=None,
                        tool_calls=[
                            LLMToolCall(
                                id="r4",
                                name="apply_sandbox_patch",
                                arguments={
                                    "relative_path": "tests/test_dashboard.py",
                                    "old_text": '    assert blr["total_collected_inr"] == 999999.0',
                                    "new_text": '    assert blr["total_collected_inr"] == 100000.0\n    assert blr["timezone"] == "Asia/Kolkata"',
                                    "hypothesis_note": "Attempt 2: fix assertion after reading pytest failure",
                                },
                            ),
                            LLMToolCall(id="r5", name="run_sandbox_tests", arguments={"test_target": "tests/test_dashboard.py"}),
                        ],
                        model_name="stub-retry",
                        provider="replay_mode",
                        is_replay_mode=True,
                    )
                if self.turn == 3:
                    return LLMResponse(
                        content=None,
                        tool_calls=[
                            LLMToolCall(
                                id="r6",
                                name="create_pull_request_proposal",
                                arguments={
                                    "title": "Fix test after retry",
                                    "root_cause_summary": "Corrected expectation on attempt 2 and verified passing tests.",
                                },
                            )
                        ],
                        model_name="stub-retry",
                        provider="replay_mode",
                        is_replay_mode=True,
                    )
                return LLMResponse(
                    content="Succeeded on Attempt 2 and opened PR for review.",
                    tool_calls=[],
                    model_name="stub-retry",
                    provider="replay_mode",
                    is_replay_mode=True,
                )

        orch = AgentOrchestrator(llm_client=RetrySuccessLLM())
        run, _ = orch.run_case_turn(db, case=case, acting_user=user)
        assert run.status == "awaiting_human"

        prs = db.query(PrProposal).filter(PrProposal.case_id == case.id).order_by(PrProposal.attempt_number).all()
        assert len(prs) == 2
        assert prs[0].status == "failed_tests" and prs[0].test_passed is False
        assert prs[1].status == "pending_review" and prs[1].test_passed is True
    finally:
        db.close()


def test_scenario_5_two_failed_attempts_escalate_with_dossier(isolated_env):
    client, _ = isolated_env
    priya_hdrs = _login_headers(client, "priya.ops@collectops.local")
    eng_hdrs = _login_headers(client, "rohan.eng@collectops.local")

    res = client.post(
        "/api/cases",
        headers=priya_hdrs,
        json={
            "description": "Customers making partial payments are not receiving WhatsApp confirmation messages.",
            "run_agent": True,
        },
    )
    assert res.status_code == 201
    case_id = res.json()["case"]["id"]

    inv = client.get(f"/api/investigations/{case_id}", headers=eng_hdrs).json()
    assert inv["case_status"] == "escalated"

    failed_prs = [p for p in inv["pr_proposals"] if p["status"] == "failed_tests"]
    assert len(failed_prs) == 2
    assert all(p["test_passed"] is False for p in failed_prs)

    escalations = [t for t in inv["escalation_tickets"] if t["ticket_type"] == "escalation"]
    assert len(escalations) == 1
    dossier = escalations[0]["dossier"]
    assert dossier is not None
    assert len(dossier["patch_attempts"]) == 2
    assert "APPROVED_META_TEMPLATES" in dossier["unresolved_reason"]
    assert len(dossier["recommended_next_steps"]) >= 1
