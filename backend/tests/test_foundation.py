"""Foundation verification tests for Hours 0-2: DB, WAL, FTS5, Audit triggers,
Sandbox security guardrails, and CollectOps endpoints.
"""

from pathlib import Path
import sys
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from backend.app.db.models import AuditEvent
from backend.app.db.session import SessionLocal, append_audit_event, build_engine, init_platform_db
from backend.app.db.seed import seed_platform_db
from backend.app.main import app
from backend.app.sandbox_security import (
    SandboxSecurityError,
    execute_readonly_sandbox_sql,
    resolve_sandbox_path,
    run_allowlisted_sandbox_command,
    validate_readonly_sql,
)


def test_platform_db_wal_fts5_seed_and_append_only_audit(tmp_path):
    db_file = tmp_path / "test_platform.db"
    eng = build_engine(db_file)
    init_platform_db(eng)

    with eng.connect() as conn:
        mode = conn.execute(text("PRAGMA journal_mode;")).scalar()
        assert mode.lower() == "wal"

        fts = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_fts';")
        ).scalar()
        assert fts == "knowledge_fts"

    from sqlalchemy.orm import sessionmaker

    Local = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    db = Local()
    try:
        counts1 = seed_platform_db(db)
        assert counts1["users"] == 5
        assert counts1["org_rules"] == 3
        assert counts1["knowledge_items"] == 4

        # Idempotent second run
        counts2 = seed_platform_db(db)
        assert counts2 == {"users": 0, "org_rules": 0, "knowledge_items": 0}

        # FTS5 search matches seeded knowledge
        hits = db.execute(
            text("SELECT item_id FROM knowledge_fts WHERE knowledge_fts MATCH 'dialer';")
        ).fetchall()
        assert len(hits) >= 1

        # Append-only audit trigger blocks UPDATE and DELETE
        ev = db.query(AuditEvent).first()
        assert ev is not None
        with pytest.raises((OperationalError, IntegrityError), match="append-only"):
            db.execute(
                text("UPDATE audit_events SET action = 'tampered' WHERE id = :id"),
                {"id": ev.id},
            )
            db.commit()
        db.rollback()

        with pytest.raises((OperationalError, IntegrityError), match="append-only"):
            db.execute(
                text("DELETE FROM audit_events WHERE id = :id"),
                {"id": ev.id},
            )
            db.commit()
        db.rollback()
    finally:
        db.close()
        eng.dispose()


def test_sandbox_path_canonicalisation_and_symlink_protection(monkeypatch):
    # Valid sandbox file
    p = resolve_sandbox_path("collectops/services/dashboard.py")
    assert p.name == "dashboard.py"

    # Forbidden traversal / absolute / internal paths
    for bad in [
        "../backend/app/main.py",
        ".git/config",
        ".env",
        "collectops.db",
        str(WORKSPACE_ROOT / "README.md"),
    ]:
        with pytest.raises(SandboxSecurityError):
            resolve_sandbox_path(bad)

    # Symlink rejection verification
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "dashboard.py")
    with pytest.raises(SandboxSecurityError, match="Symlink access is forbidden"):
        resolve_sandbox_path("collectops/services/dashboard.py")


def test_sandbox_sql_guardrails():
    assert validate_readonly_sql("SELECT id, status FROM payments;") == "SELECT id, status FROM payments"
    for bad_sql in [
        "DELETE FROM payments",
        "SELECT * FROM payments; DROP TABLE accounts",
        "SELECT * FROM payments -- comment",
        "PRAGMA table_info(payments)",
        "INSERT INTO sandbox_config VALUES ('a','b','c','d')",
    ]:
        with pytest.raises(SandboxSecurityError):
            validate_readonly_sql(bad_sql)


def test_sandbox_command_allowlist():
    with pytest.raises(SandboxSecurityError):
        run_allowlisted_sandbox_command("rm_rf_everything")

    with pytest.raises(SandboxSecurityError):
        run_allowlisted_sandbox_command("git_create_fix_branch", branch_name="main")

    branch = run_allowlisted_sandbox_command("git_current_branch")
    assert branch["returncode"] == 0
    assert branch["stdout"].strip() == "main"

    pytest_res = run_allowlisted_sandbox_command("pytest_run", test_target="tests/test_dialer.py")
    assert pytest_res["returncode"] == 0


def test_fastapi_health_and_sandbox_endpoints():
    with TestClient(app) as client:
        h = client.get("/health")
        assert h.status_code == 200
        body = h.json()
        assert body["status"] == "ok"
        assert body["journal_mode"].lower() == "wal"
        assert body["fts5_ready"] is True
        assert body["sandbox_db_ready"] is True

        reset = client.post("/sandbox-api/reset")
        assert reset.status_code == 200

        # Verify Scenario 1 intentional bug (Mumbai shows 420000 instead of 580000)
        dash = client.get("/sandbox-api/dashboard/summary?region=MUMBAI")
        assert dash.status_code == 200
        assert dash.json()["total_collected_inr"] == 420000.0

        # Verify Scenario 3 compliance block
        dialer = client.get("/sandbox-api/dialer/check-window?local_time=19:15")
        assert dialer.status_code == 200
        assert dialer.json()["allowed"] is False
        assert dialer.json()["error_code"] == "ERR_CALL_WINDOW_1900"

        # Verify read-only SQL helper on collectops.db
        rows = execute_readonly_sandbox_sql(
            "SELECT COUNT(*) AS cnt FROM payments WHERE team_region = 'MUMBAI' AND status IN ('SETTLED', 'PENDING_SETTLEMENT')"
        )
        assert rows[0]["cnt"] >= 4
