"""Tests for CollectOps dashboard collection summary."""

from sandbox_app.collectops.services.dashboard import get_dashboard_summary


def test_dashboard_summary_structure(sandbox_conn):
    result = get_dashboard_summary(conn=sandbox_conn)
    assert result["timezone"] == "Asia/Kolkata"
    assert "by_region" in result
    assert result["total_collected_inr"] > 0


def test_dashboard_excludes_reversed_and_failed(sandbox_conn):
    blr = get_dashboard_summary(region="BLR", conn=sandbox_conn)
    assert blr["total_collected_inr"] == 100000.0
