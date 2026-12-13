"""CollectOps Dialer Service (enforces Scenario 3 compliance window & exposes ACW metrics)."""

import sqlite3
from sandbox_app.collectops.db import get_rw_connection


def _parse_hhmm_minutes(hhmm: str) -> int:
    parts = hhmm.strip().split(":")
    return int(parts[0]) * 60 + int(parts[1])


def evaluate_call_allowed(
    customer_local_hhmm: str,
    conn: sqlite3.Connection | None = None,
) -> dict:
    """Check whether an outbound collection call is permitted at customer_local_hhmm."""
    own_conn = conn is None
    db = conn or get_rw_connection()
    try:
        rows = db.execute(
            "SELECT key, value FROM sandbox_config WHERE key IN ('CALL_WINDOW_START', 'CALL_WINDOW_END')"
        ).fetchall()
        cfg = {r["key"]: r["value"] for r in rows}
        start_str = cfg.get("CALL_WINDOW_START", "08:00")
        end_str = cfg.get("CALL_WINDOW_END", "19:00")

        current_min = _parse_hhmm_minutes(customer_local_hhmm)
        start_min = _parse_hhmm_minutes(start_str)
        end_min = _parse_hhmm_minutes(end_str)

        if current_min < start_min or current_min >= end_min:
            return {
                "allowed": False,
                "error_code": "ERR_CALL_WINDOW_1900",
                "customer_local_time": customer_local_hhmm,
                "allowed_window": f"{start_str}-{end_str}",
                "reason": (
                    f"Call blocked by mandatory RBI/TRAI Fair Practices Code window "
                    f"({start_str} to {end_str} customer local time)."
                ),
            }

        return {
            "allowed": True,
            "error_code": None,
            "customer_local_time": customer_local_hhmm,
            "allowed_window": f"{start_str}-{end_str}",
            "reason": "Within permitted calling hours.",
        }
    finally:
        if own_conn:
            db.close()


def get_dialer_metrics(conn: sqlite3.Connection | None = None) -> dict:
    """Return dialer call volume, blocked compliance count, and ACW productivity metrics."""
    own_conn = conn is None
    db = conn or get_rw_connection()
    try:
        row = db.execute(
            """
            SELECT
                COUNT(*) AS total_attempts,
                SUM(CASE WHEN outcome = 'CONNECTED' THEN 1 ELSE 0 END) AS connected_calls,
                SUM(CASE WHEN outcome = 'BLOCKED_COMPLIANCE_WINDOW' THEN 1 ELSE 0 END) AS blocked_compliance,
                ROUND(AVG(CASE WHEN outcome = 'CONNECTED' THEN duration_sec END), 1) AS avg_talk_sec,
                ROUND(AVG(CASE WHEN outcome = 'CONNECTED' THEN after_call_work_sec END), 1) AS avg_acw_sec
            FROM dialer_logs
            """
        ).fetchone()
        return dict(row) if row else {}
    finally:
        if own_conn:
            db.close()
