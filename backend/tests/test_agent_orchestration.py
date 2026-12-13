"""Tests for Hours 5-9: LLM Client, ReAct Orchestrator, ToolRegistry, Classification,
Reclassification, Cancellation, and Agent API RBAC.
"""

from pathlib import Path
import sys
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.orm import sessionmaker

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from backend.app.agent.orchestrator import AgentOrchestrator
from backend.app.agent.tool_registry import ToolExecutionContext, ToolRegistry, ToolSpec
from backend.app.auth.rbac import clear_revoked_tokens_for_tests
from backend.app.db.models import AgentRun, AgentStep, AuditEvent, Case, ClassificationHistory, User
from backend.app.db.seed import seed_platform_db
from backend.app.db.session import build_engine, get_db, init_platform_db
from backend.app.llm.client import LLMClient, LLMResponse, LLMTimeoutError, LLMToolCall
from backend.app.llm.pricing import redact_secrets
from backend.app.main import app


@pytest.fixture
def isolated_env(tmp_path):
    clear_revoked_tokens_for_tests()
    db_file = tmp_path / "test_hours5_9.db"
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


def test_llm_client_replay_mode_and_error_handling(monkeypatch):
    # Without keys, Replay Mode is clearly flagged
    client = LLMClient(provider="openai", openai_api_key="", gemini_api_key="")
    provider, is_replay = client.active_provider_mode()
    assert provider == "replay_mode"
    assert is_replay is True

    # Secret redaction removes sk- keys and Bearer tokens
    redacted = redact_secrets("Error calling API with sk-secret1234567890abcdef and Bearer tok_1234567890abcdef")
    assert "sk-secret" not in redacted
    assert "tok_12345" not in redacted
    assert "[REDACTED_SECRET]" in redacted

    # Configured OpenAI key that times out raises LLMTimeoutError cleanly after retries
    real_client = LLMClient(provider="openai", openai_api_key="sk-testdummy1234567890", max_retries=1)

    def _raise_timeout(*_args, **_kwargs):
        raise TimeoutError("timed out connecting to sk-testdummy1234567890")

    monkeypatch.setattr(real_client, "_call_openai", _raise_timeout)
    with pytest.raises(LLMTimeoutError) as exc_info:
        real_client.generate(messages=[{"role": "user", "content": "hi"}], tools=[])
    assert "sk-testdummy" not in str(exc_info.value)


def test_orchestrator_handles_llm_failure_safely(isolated_env, monkeypatch):
    client, LocalSession = isolated_env
    priya_hdrs = _login_headers(client, "priya.ops@collectops.local")
    c_res = client.post(
        "/api/cases",
        headers=priya_hdrs,
        json={"description": "Test LLM failure resilience"},
    )
    case_id = c_res.json()["case"]["id"]

    db = LocalSession()
    try:
        case = db.get(Case, case_id)
        user = db.get(User, "usr-priya-ops")
        failing_llm = LLMClient(provider="openai", openai_api_key="sk-fail1234567890", max_retries=0)
        monkeypatch.setattr(
            failing_llm,
            "_call_openai",
            lambda *a, **kw: (_ for _ in ()).throw(TimeoutError("upstream timeout")),
        )
        orch = AgentOrchestrator(llm_client=failing_llm)
        run, msg = orch.run_case_turn(db, case=case, acting_user=user)
        assert run.status == "failed"
        assert "timeout" in (run.error_message or "").lower()
        assert msg is not None and "failed safely" in msg.content.lower()

        steps = db.query(AgentStep).filter(AgentStep.agent_run_id == run.id).all()
        assert any(s.step_type == "error_recovery" and s.status == "error" for s in steps)
    finally:
        db.close()


def test_multi_turn_working_memory_and_non_redundancy(isolated_env):
    client, LocalSession = isolated_env
    priya_hdrs = _login_headers(client, "priya.ops@collectops.local")

    # Turn 1: Ambiguous bug report
    c_res = client.post(
        "/api/cases",
        headers=priya_hdrs,
        json={"description": "The collection dashboard is showing incorrect numbers.", "run_agent": True},
    )
    assert c_res.status_code == 201
    case_id = c_res.json()["case"]["id"]

    d1 = client.get(f"/api/cases/{case_id}", headers=priya_hdrs).json()
    assert d1["case"]["current_category"] == "bug"
    assert len(d1["messages"]) == 2
    assert d1["messages"][1]["metadata"]["is_replay_mode"] is True
    assert len(d1["working_memory"]["open_questions"]) == 2
    initial_sufficiency = d1["working_memory"]["sufficiency_score"]

    # Turn 2: User provides expected vs actual + Mumbai scope
    m_res = client.post(
        f"/api/cases/{case_id}/messages",
        headers=priya_hdrs,
        json={
            "content": "Mumbai today shows 4.2L instead of 5.8L in payment records.",
            "run_agent": True,
        },
    )
    assert m_res.status_code == 201

    d2 = client.get(f"/api/cases/{case_id}", headers=priya_hdrs).json()
    assert len(d2["messages"]) == 4
    assert d2["working_memory"]["sufficiency_score"] > initial_sufficiency
    assert len(d2["working_memory"]["known_facts"]) >= 2
    # Previously asked open questions should now be marked answered, not asked redundantly
    assert all(q["answered"] is True for q in d2["working_memory"]["open_questions"])
    assert len(d2["agent_runs"]) == 2


def test_classification_across_all_five_categories_and_reclassification(isolated_env):
    client, LocalSession = isolated_env
    pm_hdrs = _login_headers(client, "arjun.pm@collectops.local")

    prompts_expected = [
        ("The collection dashboard is showing incorrect numbers.", "bug", "needs_clarification"),
        ("We need an option to download reports for finance team.", "new_feature", "needs_clarification"),
        ("The existing dialer is very slow for Mumbai agents.", "enhancement", "needs_clarification"),
        ("The system is not allowing agents to call customers after 7 PM. Please fix this.", "config_or_ops", "intentional_compliance"),
    ]
    created_ids = []
    for text_val, exp_cat, exp_disp in prompts_expected:
        res = client.post(
            "/api/cases",
            headers=pm_hdrs,
            json={"description": text_val, "run_agent": True},
        )
        assert res.status_code == 201
        cid = res.json()["case"]["id"]
        created_ids.append(cid)
        detail = client.get(f"/api/cases/{cid}", headers=pm_hdrs).json()
        assert detail["case"]["current_category"] == exp_cat
        assert detail["case"]["current_disposition"] == exp_disp

    # 5th category: Duplicate request matching first bug report
    dup_res = client.post(
        "/api/cases",
        headers=pm_hdrs,
        json={"description": "The collection dashboard is showing incorrect numbers today.", "run_agent": True},
    )
    assert dup_res.status_code == 201
    dup_id = dup_res.json()["case"]["id"]
    dup_detail = client.get(f"/api/cases/{dup_id}", headers=pm_hdrs).json()
    assert dup_detail["case"]["current_category"] == "duplicate"

    # Reclassification test: vague report initially classified as bug -> new evidence triggers reclassification
    reclass_res = client.post(
        "/api/cases",
        headers=pm_hdrs,
        json={"description": "Agents cannot place outbound calls right now.", "run_agent": True},
    )
    rc_id = reclass_res.json()["case"]["id"]
    d_before = client.get(f"/api/cases/{rc_id}", headers=pm_hdrs).json()
    assert d_before["case"]["current_category"] == "bug"
    assert len(d_before["classification_history"]) == 1

    # New evidence arrives: 7 PM calling window compliance rule
    client.post(
        f"/api/cases/{rc_id}/messages",
        headers=pm_hdrs,
        json={"content": "Wait, it only blocks calls after 7 PM (19:00 calling window).", "run_agent": True},
    )
    d_after = client.get(f"/api/cases/{rc_id}", headers=pm_hdrs).json()
    assert d_after["case"]["current_category"] == "config_or_ops"
    assert d_after["case"]["current_disposition"] == "intentional_compliance"
    assert len(d_after["classification_history"]) == 2
    assert d_after["classification_history"][0]["previous_category"] == "bug"
    assert d_after["classification_history"][0]["new_category"] == "config_or_ops"


def test_tool_registry_rbac_bounded_steps_and_cancellation(isolated_env):
    client, LocalSession = isolated_env
    priya_hdrs = _login_headers(client, "priya.ops@collectops.local")
    c_res = client.post(
        "/api/cases",
        headers=priya_hdrs,
        json={"description": "Check bounded execution and RBAC"},
    )
    case_id = c_res.json()["case"]["id"]

    db = LocalSession()
    try:
        case = db.get(Case, case_id)
        requester = db.get(User, "usr-priya-ops")

        # 1. ToolRegistry RBAC blocks engineer-only tool when invoked for requester
        class DummyArgs(BaseModel):
            target: str

        reg = ToolRegistry()
        reg.register(
            ToolSpec(
                name="admin_only_tool",
                description="Restricted tool",
                args_model=DummyArgs,
                handler=lambda a, c: {"ok": True},
                allowed_roles=frozenset({"admin"}),
            )
        )
        t_ctx = ToolExecutionContext(db=db, user=requester, case=case, agent_run_id="run-rbac-test")
        t_status, t_out, _ = reg.execute(
            name="admin_only_tool",
            raw_args={"target": "x"},
            allowed_names=("admin_only_tool",),
            ctx=t_ctx,
        )
        assert t_status == "blocked_rbac"
        assert "Permission denied" in t_out["error"]

        # 2. Bounded max_steps terminates cleanly even if LLM keeps returning tool calls
        class InfiniteToolLLM(LLMClient):
            def generate(self, **kwargs):
                return LLMResponse(
                    content=None,
                    tool_calls=[LLMToolCall(id="t1", name="search_knowledge", arguments={"query": "dialer"})],
                    model_name="stub-loop",
                    provider="replay_mode",
                    is_replay_mode=True,
                )

        orch_bounded = AgentOrchestrator(llm_client=InfiniteToolLLM(), max_steps=2)
        run_b, msg_b = orch_bounded.run_case_turn(db, case=case, acting_user=requester)
        assert run_b.status == "completed"
        assert "step limit" in msg_b.content.lower()

        # 3. Cooperative cancellation via agent_runs.cancel_requested
        class CancellingLLM(LLMClient):
            def generate(self, **kwargs):
                # Simulate external cancellation arriving while LLM call is in flight
                run_row = db.query(AgentRun).filter(AgentRun.case_id == case.id).order_by(AgentRun.started_at.desc()).first()
                run_row.cancel_requested = True
                db.commit()
                return LLMResponse(
                    content=None,
                    tool_calls=[LLMToolCall(id="t2", name="search_knowledge", arguments={"query": "dialer"})],
                    model_name="stub-cancel",
                    provider="replay_mode",
                    is_replay_mode=True,
                )

        orch_cancel = AgentOrchestrator(llm_client=CancellingLLM(), max_steps=5)
        run_c, msg_c = orch_cancel.run_case_turn(db, case=case, acting_user=requester)
        assert run_c.status == "cancelled"
        assert run_c.cancel_requested is True
        assert msg_c is None
    finally:
        db.close()


def test_agent_endpoints_rbac_and_trace_retrieval(isolated_env):
    client, _ = isolated_env
    priya_hdrs = _login_headers(client, "priya.ops@collectops.local")
    vikram_hdrs = _login_headers(client, "vikram.risk@collectops.local")
    pm_hdrs = _login_headers(client, "arjun.pm@collectops.local")

    # Unauthenticated -> 401
    assert client.get("/api/agent/status").status_code == 401
    assert client.get("/api/agent/executions").status_code == 401
    assert client.post("/api/agent/run", json={"case_id": "x"}).status_code == 401

    # Priya creates case & runs agent via /api/agent/run
    case_id = client.post(
        "/api/cases",
        headers=priya_hdrs,
        json={"description": "Customers are not receiving WhatsApp messages."},
    ).json()["case"]["id"]

    run_res = client.post("/api/agent/run", headers=priya_hdrs, json={"case_id": case_id})
    assert run_res.status_code == 200
    run_id = run_res.json()["run"]["id"]
    assert len(run_res.json()["steps"]) >= 4

    # Vikram (non-participant requester) blocked from Priya's run/execution/cancel
    assert client.post("/api/agent/run", headers=vikram_hdrs, json={"case_id": case_id}).status_code == 403
    assert client.get(f"/api/agent/executions/{run_id}", headers=vikram_hdrs).status_code == 403
    assert client.post(f"/api/agent/executions/{run_id}/cancel", headers=vikram_hdrs).status_code == 403

    # PM can inspect execution trace & call cancel endpoint
    detail = client.get(f"/api/agent/executions/{run_id}", headers=pm_hdrs)
    assert detail.status_code == 200
    assert detail.json()["run"]["status"] == "completed"

    cancel_res = client.post(f"/api/agent/executions/{run_id}/cancel", headers=pm_hdrs)
    assert cancel_res.status_code == 200
    assert cancel_res.json()["run"]["cancel_requested"] is True
