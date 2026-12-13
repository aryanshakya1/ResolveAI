"""CollectOps SQLite database connection, schema, deterministic seeding, and reset."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

SANDBOX_ROOT = Path(__file__).resolve().parents[1]
COLLECTOPS_DB_PATH = SANDBOX_ROOT / "collectops.db"
COLLECTOPS_LOG_PATH = SANDBOX_ROOT / "logs" / "collectops.jsonl"
IST = timezone(timedelta(hours=5, minutes=30))


def get_rw_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open read-write SQLite connection for sandbox application operations and seeding."""
    target = db_path or COLLECTOPS_DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def get_ro_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open strict read-only SQLite connection (?mode=ro) for agent inspection tools."""
    target = (db_path or COLLECTOPS_DB_PATH).resolve()
    uri = f"file:{target.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON;")
    return conn


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            id TEXT PRIMARY KEY,
            customer_name TEXT NOT NULL,
            phone TEXT NOT NULL,
            pan_masked TEXT NOT NULL,
            region TEXT NOT NULL,
            timezone TEXT NOT NULL,
            dpd_bucket TEXT NOT NULL,
            amount_due_paise INTEGER NOT NULL,
            assigned_agent_id TEXT NOT NULL,
            status TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS payments (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES accounts(id),
            amount_paise INTEGER NOT NULL,
            payment_type TEXT NOT NULL DEFAULT 'FULL',
            status TEXT NOT NULL,
            payment_mode TEXT NOT NULL,
            collected_at_utc TEXT NOT NULL,
            settled_at_utc TEXT,
            team_region TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS dialer_logs (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES accounts(id),
            agent_id TEXT NOT NULL,
            attempted_at_utc TEXT NOT NULL,
            customer_local_time TEXT NOT NULL,
            outcome TEXT NOT NULL,
            duration_sec INTEGER NOT NULL,
            after_call_work_sec INTEGER NOT NULL,
            error_code TEXT,
            error_message TEXT
        );

        CREATE TABLE IF NOT EXISTS whatsapp_logs (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES accounts(id),
            payment_id TEXT REFERENCES payments(id),
            template_name TEXT NOT NULL,
            event_type TEXT NOT NULL,
            status TEXT NOT NULL,
            error_message TEXT,
            created_at_utc TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sandbox_config (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            description TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS ix_payments_region_collected
        ON payments(team_region, collected_at_utc, status);
        """
    )


def _write_log(logs: list[dict], log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", encoding="utf-8") as f:
        for entry in logs:
            f.write(json.dumps(entry) + "\n")


def seed_collectops(db_path: Path | None = None, log_path: Path | None = None) -> dict[str, int]:
    """Wipe and deterministically seed CollectOps DB and structured JSON logs."""
    target_db = db_path or COLLECTOPS_DB_PATH
    target_log = log_path or COLLECTOPS_LOG_PATH

    conn = get_rw_connection(target_db)
    try:
        _create_schema(conn)
        for table in ("whatsapp_logs", "dialer_logs", "payments", "accounts", "sandbox_config"):
            conn.execute(f"DELETE FROM {table};")

        now_ist = datetime.now(IST)
        today_ist = now_ist.date()

        # IST timestamps converted to UTC strings so Scenario 1 is deterministic any hour of the day:
        # 01:30 IST today = 20:00 UTC yesterday (catches UTC midnight boundary bug!)
        t_0130_ist_utc = datetime(today_ist.year, today_ist.month, today_ist.day, 1, 30, tzinfo=IST).astimezone(timezone.utc)
        t_0930_ist_utc = datetime(today_ist.year, today_ist.month, today_ist.day, 9, 30, tzinfo=IST).astimezone(timezone.utc)
        t_1115_ist_utc = datetime(today_ist.year, today_ist.month, today_ist.day, 11, 15, tzinfo=IST).astimezone(timezone.utc)
        t_1300_ist_utc = datetime(today_ist.year, today_ist.month, today_ist.day, 13, 0, tzinfo=IST).astimezone(timezone.utc)
        t_1400_ist_utc = datetime(today_ist.year, today_ist.month, today_ist.day, 14, 0, tzinfo=IST).astimezone(timezone.utc)
        t_yesterday_ist_utc = (datetime(today_ist.year, today_ist.month, today_ist.day, 15, 0, tzinfo=IST) - timedelta(days=1)).astimezone(timezone.utc)

        accounts = [
            ("ACC-1001", "Ramesh Verma", "+919820011223", "ABCDE****F", "MUMBAI", "Asia/Kolkata", "30-60", 22000000, "AGT-MUM-01", "ACTIVE"),
            ("ACC-1002", "Sneha Kulkarni", "+919820044556", "FGHIJ****K", "MUMBAI", "Asia/Kolkata", "60-90", 20000000, "AGT-MUM-01", "ACTIVE"),
            ("ACC-1003", "Farhan Shaikh", "+919820077889", "LMNOP****Q", "MUMBAI", "Asia/Kolkata", "30-60", 9000000, "AGT-MUM-02", "ACTIVE"),
            ("ACC-1004", "Meera Joshi", "+919820099001", "RSTUV****W", "MUMBAI", "Asia/Kolkata", "1-30", 7000000, "AGT-MUM-02", "ACTIVE"),
            ("ACC-1005", "Anil Kapoor", "+919811022334", "WXYZA****B", "DELHI", "Asia/Kolkata", "30-60", 15000000, "AGT-DEL-01", "ACTIVE"),
            ("ACC-1006", "Deepa Menon", "+919845055667", "CDEFG****H", "BLR", "Asia/Kolkata", "1-30", 10000000, "AGT-BLR-01", "ACTIVE"),
        ]
        conn.executemany(
            "INSERT INTO accounts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            accounts,
        )

        # Scenario 1 Mumbai payments today (paise):
        # PAY-MUM-01: 2.2L SETTLED (09:30 IST = same UTC day)
        # PAY-MUM-02: 2.0L SETTLED (11:15 IST = same UTC day)
        # PAY-MUM-03: 0.9L SETTLED (01:30 IST = yesterday UTC day -> missed by UTC bug!)
        # PAY-MUM-04: 0.7L PENDING_SETTLEMENT (13:00 IST -> missed by SETTLED-only bug!)
        # Buggy total = 4.2L (420,000 INR); True Ops total = 5.8L (580,000 INR)
        payments = [
            ("PAY-MUM-01", "ACC-1001", 22000000, "FULL", "SETTLED", "UPI", t_0930_ist_utc.isoformat(), t_0930_ist_utc.isoformat(), "MUMBAI"),
            ("PAY-MUM-02", "ACC-1002", 20000000, "FULL", "SETTLED", "IMPS", t_1115_ist_utc.isoformat(), t_1115_ist_utc.isoformat(), "MUMBAI"),
            ("PAY-MUM-03", "ACC-1003", 9000000, "FULL", "SETTLED", "UPI", t_0130_ist_utc.isoformat(), t_0130_ist_utc.isoformat(), "MUMBAI"),
            ("PAY-MUM-04", "ACC-1004", 7000000, "FULL", "PENDING_SETTLEMENT", "UPI", t_1300_ist_utc.isoformat(), None, "MUMBAI"),
            ("PAY-MUM-05", "ACC-1001", 5000000, "FULL", "REVERSED", "NACH", t_1400_ist_utc.isoformat(), None, "MUMBAI"),
            ("PAY-MUM-06", "ACC-1002", 3000000, "FULL", "FAILED", "UPI", t_1400_ist_utc.isoformat(), None, "MUMBAI"),
            ("PAY-MUM-PREV", "ACC-1001", 11000000, "FULL", "SETTLED", "UPI", t_yesterday_ist_utc.isoformat(), t_yesterday_ist_utc.isoformat(), "MUMBAI"),
            ("PAY-DEL-01", "ACC-1005", 5000000, "PARTIAL", "SETTLED", "UPI", t_1115_ist_utc.isoformat(), t_1115_ist_utc.isoformat(), "DELHI"),
            ("PAY-BLR-01", "ACC-1006", 10000000, "FULL", "SETTLED", "NEFT", t_1115_ist_utc.isoformat(), t_1115_ist_utc.isoformat(), "BLR"),
        ]
        conn.executemany(
            "INSERT INTO payments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            payments,
        )

        # Scenario 2 (high After-Call Work ~270s vs 180s talk time) + Scenario 3 (19:00+ blocked calls)
        dialer_logs = [
            ("DL-001", "ACC-1001", "AGT-MUM-01", t_0930_ist_utc.isoformat(), "09:30", "CONNECTED", 185, 280, None, None),
            ("DL-002", "ACC-1002", "AGT-MUM-01", t_1115_ist_utc.isoformat(), "11:15", "CONNECTED", 170, 265, None, None),
            ("DL-003", "ACC-1003", "AGT-MUM-02", t_1300_ist_utc.isoformat(), "13:00", "CONNECTED", 190, 290, None, None),
            ("DL-004", "ACC-1004", "AGT-MUM-02", t_1400_ist_utc.isoformat(), "14:00", "CONNECTED", 160, 255, None, None),
            ("DL-005", "ACC-1005", "AGT-DEL-01", t_1115_ist_utc.isoformat(), "11:15", "NO_ANSWER", 25, 45, None, None),
            ("DL-006", "ACC-1001", "AGT-MUM-01", t_yesterday_ist_utc.isoformat(), "19:18", "BLOCKED_COMPLIANCE_WINDOW", 0, 0, "ERR_CALL_WINDOW_1900", "Blocked by CALL_WINDOW_END=19:00 (RULE-COMP-1900)"),
            ("DL-007", "ACC-1002", "AGT-MUM-02", t_yesterday_ist_utc.isoformat(), "19:45", "BLOCKED_COMPLIANCE_WINDOW", 0, 0, "ERR_CALL_WINDOW_1900", "Blocked by CALL_WINDOW_END=19:00 (RULE-COMP-1900)"),
            ("DL-008", "ACC-1005", "AGT-DEL-01", t_yesterday_ist_utc.isoformat(), "20:10", "BLOCKED_COMPLIANCE_WINDOW", 0, 0, "ERR_CALL_WINDOW_1900", "Blocked by CALL_WINDOW_END=19:00 (RULE-COMP-1900)"),
        ]
        conn.executemany(
            "INSERT INTO dialer_logs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            dialer_logs,
        )

        # Scenario 5 (WhatsApp partial payment skipped + no approved Meta template)
        whatsapp_logs = [
            ("WA-001", "ACC-1001", "PAY-MUM-01", "payment_ack_full_v2", "FULL_PAYMENT", "SENT", None, t_0930_ist_utc.isoformat()),
            ("WA-002", "ACC-1006", "PAY-BLR-01", "payment_ack_full_v2", "FULL_PAYMENT", "SENT", None, t_1115_ist_utc.isoformat()),
            ("WA-003", "ACC-1005", "PAY-DEL-01", "none", "PARTIAL_PAYMENT", "SKIPPED_NO_TEMPLATE", "Partial payment ack skipped: no approved Meta template for PARTIAL payment", t_1115_ist_utc.isoformat()),
        ]
        conn.executemany(
            "INSERT INTO whatsapp_logs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            whatsapp_logs,
        )

        now_iso = datetime.now(timezone.utc).isoformat()
        configs = [
            ("CALL_WINDOW_START", "08:00", "Earliest local customer calling hour (RBI/TRAI compliance)", now_iso),
            ("CALL_WINDOW_END", "19:00", "Latest local customer calling hour (RBI/TRAI compliance)", now_iso),
            ("DASHBOARD_TIMEZONE", "Asia/Kolkata", "Business timezone for daily collection totals", now_iso),
            ("WHATSAPP_RETRY_LIMIT", "3", "Max retries for WhatsApp gateway delivery", now_iso),
            ("APPROVED_WA_TEMPLATES", "payment_ack_full_v2,emi_reminder_v1", "Comma-separated Meta-approved WhatsApp template IDs", now_iso),
        ]
        conn.executemany(
            "INSERT INTO sandbox_config VALUES (?, ?, ?, ?)",
            configs,
        )
        conn.commit()
    finally:
        conn.close()

    logs = [
        {
            "timestamp": t_0930_ist_utc.isoformat(),
            "service": "dashboard",
            "level": "INFO",
            "event": "dashboard.summary.computed",
            "region": "MUMBAI",
            "displayed_total_inr": 420000,
            "query_filter": "status='SETTLED' AND substr(collected_at_utc,1,10)=utc_today",
        },
        {
            "timestamp": t_1300_ist_utc.isoformat(),
            "service": "dashboard",
            "level": "WARN",
            "event": "reconciliation.mismatch_detected",
            "region": "MUMBAI",
            "note": "PAY-MUM-04 (PENDING_SETTLEMENT 70,000 INR) and PAY-MUM-03 (01:30 IST / prev UTC day 90,000 INR) excluded from summary",
        },
        {
            "timestamp": t_yesterday_ist_utc.isoformat(),
            "service": "dialer",
            "level": "WARN",
            "event": "dialer.call.blocked",
            "error_code": "ERR_CALL_WINDOW_1900",
            "agent_id": "AGT-MUM-01",
            "customer_local_time": "19:18",
            "policy": "CALL_WINDOW_END=19:00",
        },
        {
            "timestamp": t_1400_ist_utc.isoformat(),
            "service": "dialer",
            "level": "INFO",
            "event": "dialer.acw.metrics",
            "region": "MUMBAI",
            "avg_talk_sec": 176,
            "avg_after_call_work_sec": 272,
            "note": "Agents spending ~60% of call lifecycle on manual disposition & note entry",
        },
        {
            "timestamp": t_1115_ist_utc.isoformat(),
            "service": "whatsapp",
            "level": "ERROR",
            "event": "whatsapp.notification.skipped",
            "payment_id": "PAY-DEL-01",
            "payment_type": "PARTIAL",
            "error": "No approved Meta template for PARTIAL payment; full-payment template forbidden by compliance invariant",
        },
    ]
    _write_log(logs, target_log)

    return {
        "accounts": len(accounts),
        "payments": len(payments),
        "dialer_logs": len(dialer_logs),
        "whatsapp_logs": len(whatsapp_logs),
        "logs": len(logs),
    }
