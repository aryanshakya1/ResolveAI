"""Evaluation Framework API routes (20-case suite execution and results)."""

import json
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.auth.rbac import get_current_user, require_roles
from backend.app.db.models import EvalResult, EvalRun, User
from backend.app.db.session import get_db
from backend.app.services.evaluations import run_20_case_evaluation_suite

router = APIRouter(prefix="/api/evaluations", tags=["Evaluations"])


@router.post("/run")
def execute_evaluation_suite(
    current_user: User = Depends(require_roles("product_manager", "engineer", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    """Execute the 20-case evaluation suite against real backend workflows and persist results."""
    return run_20_case_evaluation_suite(db, actor=current_user)


@router.get("/results")
def list_evaluation_results(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return the latest persisted EvalRun and its 20 EvalResult rows (plus recent run history)."""
    _ = current_user
    runs = db.query(EvalRun).order_by(EvalRun.created_at.desc()).limit(10).all()
    if not runs:
        return {"latest_run": None, "history": []}

    latest = runs[0]
    rows = (
        db.query(EvalResult)
        .filter(EvalResult.eval_run_id == latest.id)
        .order_by(EvalResult.scenario_id.asc())
        .all()
    )
    results = []
    for r in rows:
        meta = json.loads(r.scores_json)
        results.append(
            {
                "eval_id": r.scenario_id,
                "scenario_name": r.scenario_name,
                "scenario_input": meta.get("scenario_input", ""),
                "expected_behavior": meta.get("expected_behavior", ""),
                "actual_behavior": meta.get("actual_behavior", ""),
                "evidence": meta.get("evidence", ""),
                "passed": r.passed,
                "failure_reasons": json.loads(r.failure_reasons_json),
                "trace_case_id": r.trace_case_id,
                "latency_ms": r.latency_ms,
            }
        )

    return {
        "latest_run": {
            "eval_run_id": latest.id,
            "suite_name": latest.suite_name,
            "total_cases": latest.total_cases,
            "passed_cases": latest.passed_cases,
            "failed_cases": latest.total_cases - latest.passed_cases,
            "avg_latency_ms": latest.avg_latency_ms,
            "metrics_summary": json.loads(latest.metrics_summary_json),
            "results": results,
            "created_at": latest.created_at.isoformat(),
        },
        "history": [
            {
                "eval_run_id": x.id,
                "suite_name": x.suite_name,
                "total_cases": x.total_cases,
                "passed_cases": x.passed_cases,
                "avg_latency_ms": x.avg_latency_ms,
                "created_at": x.created_at.isoformat(),
            }
            for x in runs
        ],
    }
