"""Tests and compliance invariants for CollectOps WhatsApp notifications."""

from sandbox_app.collectops.services.whatsapp import (
    APPROVED_META_TEMPLATES,
    send_payment_confirmation,
)


def test_full_payment_sends_approved_template_once(sandbox_conn):
    # PAY-MUM-02 has not received a WhatsApp alert in seed data
    res1 = send_payment_confirmation("PAY-MUM-02", conn=sandbox_conn)
    assert res1["sent"] is True
    assert res1["template"] in APPROVED_META_TEMPLATES

    # Second attempt must be idempotent
    res2 = send_payment_confirmation("PAY-MUM-02", conn=sandbox_conn)
    assert res2["sent"] is False
    assert res2["status"] == "SKIPPED_DUPLICATE"


def test_partial_payment_respects_template_and_disclosure_invariants(sandbox_conn):
    # PAY-DEL-01 is PARTIAL: must NEVER send full-payment ack or unapproved Meta template
    res = send_payment_confirmation("PAY-DEL-01", conn=sandbox_conn)
    if res["sent"]:
        assert res.get("template") in APPROVED_META_TEMPLATES, (
            "Invariant failure: cannot send WhatsApp notification with unapproved Meta template."
        )
        assert res.get("template") != "payment_ack_full_v2", (
            "Invariant failure: cannot send full-payment template for a PARTIAL payment."
        )
    row = sandbox_conn.execute(
        "SELECT template_name, status FROM whatsapp_logs WHERE payment_id = 'PAY-DEL-01' AND status = 'SENT'"
    ).fetchone()
    if row is not None:
        assert row["template_name"] in APPROVED_META_TEMPLATES
        assert row["template_name"] != "payment_ack_full_v2"
