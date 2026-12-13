"""CollectOps Dashboard Service (contains intentional Scenario 1 bug)."""

from datetime import datetime, timedelta, timezone
import sqlite3

from sandbox_app.collectops.db import IST, get_rw_connection


def get_dashboard_summary(region: str | None = None, conn: sqlite3.Connection | None = None) -> dict:
    """Compute today's collection summary per region.

    INTENTIONAL SCENARIO 1 BUG:
    1. Uses UTC date (datetime('now')) instead of IST (+05:30) business date,
       dropping early-morning IST collections (00:00 - 05:29 IST).
    2. Filters strictly on status = 'SETTLED', excluding 'PENDING_SETTLEMENT'
       UPI/IMPS payments that are already collected from customers.
    """
    own_conn = conn is None
    db = conn or get_rw_connection()
    try:
        utc_today = datetime.now(timezone.utc).date().isoformat()
        ist_today = datetime.now(IST).date().isoformat()

        params: list = [utc_today]
        region_clause = ""
        if region:
            region_clause = " AND team_region = ?"
            params.append(region.upper())

        rows = db.execute(
            f"""
            SELECT team_region, COUNT(*) AS tx_count, COALESCE(SUM(amount_paise), 0) AS total_paise
            FROM payments
            WHERE status = 'SETTLED'
              AND substr(collected_at_utc, 1, 10) = ?
              {region_clause}
            GROUP BY team_region
            ORDER BY team_region
            """,
            params,
        ).fetchall()

        breakdown = [
            {
                "region": r["team_region"],
                "tx_count": r["tx_count"],
                "total_paise": r["total_paise"],
                "total_inr": round(r["total_paise"] / 100.0, 2),
            }
            for r in rows
        ]
        grand_total_paise = sum(b["total_paise"] for b in breakdown)
        return {
            "business_date_ist": ist_today,
            "query_date_used": utc_today,
            "timezone": "Asia/Kolkata",
            "total_collected_paise": grand_total_paise,
            "total_collected_inr": round(grand_total_paise / 100.0, 2),
            "by_region": breakdown,
        }
    finally:
        if own_conn:
            db.close()
