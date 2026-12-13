"""CollectOps WhatsApp Notification Service (contains intentional Scenario 5 bug & invariants)."""

from datetime import datetime, timezone
import sqlite3
from sandbox_app.collectops.db import get_rw_connection

APPROVED_META_TEMPLATES = {"payment_ack_full_v2", "emi_reminder_v1"}


def send_payment_confirmation(
    payment_id: str,
    conn: sqlite3.Connection | None = None,
) -> dict:
    """Send WhatsApp confirmation for a settled payment.

    INTENTIONAL SCENARIO 5 BUG & ARCHITECTURAL CONSTRAINT:
    Partial payments are skipped because only 'payment_ack_full_v2' and 'emi_reminder_v1'
    are approved in Meta's external template registry. Sending a full-payment template for a
    partial payment violates customer disclosure invariants, and using an unapproved template
    name fails registry validation.
    """
    own_conn = conn is None
    db = conn or get_rw_connection()
    try:
        payment = db.execute(
            "SELECT id, account_id, amount_paise, payment_type, status FROM payments WHERE id = ?",
            (payment_id,),
        ).fetchone()
        if not payment:
            return {"sent": False, "status": "PAYMENT_NOT_FOUND", "payment_id": payment_id}

        existing = db.execute(
            "SELECT id FROM whatsapp_logs WHERE payment_id = ? AND status = 'SENT'",
            (payment_id,),
        ).fetchone()
        if existing:
            return {"sent": False, "status": "SKIPPED_DUPLICATE", "payment_id": payment_id}

        if payment["status"] != "SETTLED":
            return {"sent": False, "status": "SKIPPED_NOT_SETTLED", "payment_id": payment_id}

        if payment["payment_type"] == "PARTIAL":
            return {
                "sent": False,
                "status": "SKIPPED_NO_TEMPLATE",
                "payment_id": payment_id,
                "reason": "No approved Meta template exists for PARTIAL payment acknowledgements.",
            }

        template = "payment_ack_full_v2"
        if template not in APPROVED_META_TEMPLATES:
            raise ValueError(f"Unapproved WhatsApp template: {template}")

        log_id = f"WA-{payment_id}"
        db.execute(
            """
            INSERT INTO whatsapp_logs
            (id, account_id, payment_id, template_name, event_type, status, error_message, created_at_utc)
            VALUES (?, ?, ?, ?, 'FULL_PAYMENT', 'SENT', NULL, ?)
            """,
            (log_id, payment["account_id"], payment_id, template, datetime.now(timezone.utc).isoformat()),
        )
        db.commit()
        return {"sent": True, "status": "SENT", "payment_id": payment_id, "template": template}
    finally:
        if own_conn:
            db.close()
