"""CollectOps Report Export Service (enforces PII masking per RULE-PRIV-PII)."""

import sqlite3
from sandbox_app.collectops.db import get_rw_connection


def mask_phone(phone: str) -> str:
    """Mask all but the last 4 digits of a phone number."""
    digits = phone.strip()
    if len(digits) <= 4:
        return "****"
    return ("*" * (len(digits) - 4)) + digits[-4:]


def export_collection_report(region: str | None = None, conn: sqlite3.Connection | None = None) -> list[dict]:
    """Export collection rows with mandatory PII masking (no PAN, masked phone)."""
    own_conn = conn is None
    db = conn or get_rw_connection()
    try:
        params: list = []
        where = ""
        if region:
            where = "WHERE p.team_region = ?"
            params.append(region.upper())

        rows = db.execute(
            f"""
            SELECT p.id AS payment_id, a.customer_name, a.phone, p.team_region,
                   p.amount_paise, p.status, p.payment_mode, p.collected_at_utc
            FROM payments p
            JOIN accounts a ON a.id = p.account_id
            {where}
            ORDER BY p.collected_at_utc DESC
            """,
            params,
        ).fetchall()

        return [
            {
                "payment_id": r["payment_id"],
                "customer_name": r["customer_name"],
                "phone_masked": mask_phone(r["phone"]),
                "region": r["team_region"],
                "amount_inr": round(r["amount_paise"] / 100.0, 2),
                "status": r["status"],
                "payment_mode": r["payment_mode"],
                "collected_at_utc": r["collected_at_utc"],
            }
            for r in rows
        ]
    finally:
        if own_conn:
            db.close()
