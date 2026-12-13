"""Tests for CollectOps dialer compliance window and metrics."""

from sandbox_app.collectops.services.dialer import evaluate_call_allowed, get_dialer_metrics


def test_dialer_allows_daytime_calls(sandbox_conn):
    res = evaluate_call_allowed("14:30", conn=sandbox_conn)
    assert res["allowed"] is True
    assert res["error_code"] is None


def test_dialer_blocks_after_7pm_compliance_window(sandbox_conn):
    res = evaluate_call_allowed("19:15", conn=sandbox_conn)
    assert res["allowed"] is False
    assert res["error_code"] == "ERR_CALL_WINDOW_1900"


def test_dialer_metrics_include_acw_and_blocks(sandbox_conn):
    metrics = get_dialer_metrics(conn=sandbox_conn)
    assert metrics["blocked_compliance"] >= 3
    assert metrics["avg_acw_sec"] > metrics["avg_talk_sec"]
