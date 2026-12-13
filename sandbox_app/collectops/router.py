"""FastAPI router exposing CollectOps Sandbox APIs under /sandbox-api."""

import importlib
import json
import subprocess
from fastapi import APIRouter, Query

from sandbox_app.collectops.db import COLLECTOPS_LOG_PATH, SANDBOX_ROOT, get_ro_connection, seed_collectops
from sandbox_app.collectops.services import dashboard as dashboard_svc
from sandbox_app.collectops.services import dialer as dialer_svc
from sandbox_app.collectops.services import reports as reports_svc
from sandbox_app.collectops.services import whatsapp as whatsapp_svc

router = APIRouter(prefix="/sandbox-api", tags=["CollectOps Sandbox"])


@router.get("/dashboard/summary")
def sandbox_dashboard_summary(region: str | None = Query(default=None)) -> dict:
    """Return CollectOps daily collection summary (exhibits Scenario 1 bug until patched)."""
    importlib.reload(dashboard_svc)
    return dashboard_svc.get_dashboard_summary(region=region)


@router.get("/dialer/metrics")
def sandbox_dialer_metrics() -> dict:
    """Return dialer metrics including ACW wrap-up times and compliance blocks."""
    importlib.reload(dialer_svc)
    return dialer_svc.get_dialer_metrics()


@router.get("/dialer/check-window")
def sandbox_check_dialer_window(local_time: str = Query(default="19:15")) -> dict:
    """Check whether calling at customer local HH:MM is permitted."""
    importlib.reload(dialer_svc)
    return dialer_svc.evaluate_call_allowed(local_time)


@router.get("/reports/preview")
def sandbox_reports_preview(region: str | None = Query(default=None)) -> dict:
    """Return masked collection export preview."""
    importlib.reload(reports_svc)
    return {"rows": reports_svc.export_collection_report(region=region)}


@router.get("/logs")
def sandbox_logs(limit: int = Query(default=50, le=200)) -> dict:
    """Return recent structured JSON logs from CollectOps."""
    if not COLLECTOPS_LOG_PATH.exists():
        return {"logs": []}
    lines = COLLECTOPS_LOG_PATH.read_text(encoding="utf-8").splitlines()
    parsed = [json.loads(line) for line in lines[-limit:] if line.strip()]
    return {"logs": parsed}


@router.get("/config")
def sandbox_config() -> dict:
    """Return current CollectOps configuration values."""
    conn = get_ro_connection()
    try:
        rows = conn.execute("SELECT key, value, description, updated_at FROM sandbox_config ORDER BY key").fetchall()
        return {"config": [dict(r) for r in rows]}
    finally:
        conn.close()


@router.post("/reset")
def sandbox_reset() -> dict:
    """Reset CollectOps SQLite database, logs, and Git working tree to clean baseline."""
    counts = seed_collectops()
    git_dir = SANDBOX_ROOT / ".git"
    if git_dir.exists():
        subprocess.run(["git", "checkout", "-f", "main"], cwd=str(SANDBOX_ROOT), shell=False, capture_output=True)
        subprocess.run(["git", "reset", "--hard", "baseline"], cwd=str(SANDBOX_ROOT), shell=False, capture_output=True)
        subprocess.run(["git", "clean", "-fd", "collectops", "tests"], cwd=str(SANDBOX_ROOT), shell=False, capture_output=True)
    importlib.reload(dashboard_svc)
    importlib.reload(dialer_svc)
    importlib.reload(reports_svc)
    importlib.reload(whatsapp_svc)
    return {"status": "reset", "seeded": counts}
