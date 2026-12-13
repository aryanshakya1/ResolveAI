"""SQLite WAL session management, FTS5 virtual table, and append-only audit triggers."""

from collections.abc import Generator
import json
from pathlib import Path
import sqlite3
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import settings
from backend.app.db.models import AuditEvent, Base


def _configure_sqlite_pragma(dbapi_conn: sqlite3.Connection, _connection_record: object) -> None:
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.execute("PRAGMA busy_timeout=5000;")
    cursor.execute("PRAGMA synchronous=NORMAL;")
    cursor.close()


def build_engine(db_path: Path | None = None) -> Engine:
    """Create a SQLAlchemy engine targeting SQLite in WAL mode."""
    target = db_path or settings.resolved_platform_db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    eng = create_engine(
        f"sqlite:///{target.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    event.listen(eng, "connect", _configure_sqlite_pragma)
    return eng


engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_platform_db(target_engine: Engine | None = None) -> None:
    """Create all tables, FTS5 virtual table, and append-only audit_events triggers."""
    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    with eng.begin() as conn:
        conn.execute(
            text(
                "CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts "
                "USING fts5(item_id UNINDEXED, title, content, tags);"
            )
        )
        conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS trg_audit_events_no_update
                BEFORE UPDATE ON audit_events
                BEGIN
                    SELECT RAISE(ABORT, 'audit_events is append-only');
                END;
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS trg_audit_events_no_delete
                BEFORE DELETE ON audit_events
                BEGIN
                    SELECT RAISE(ABORT, 'audit_events is append-only');
                END;
                """
            )
        )


def append_audit_event(
    db: Session,
    *,
    actor_type: str,
    actor_id: str,
    action: str,
    entity_type: str,
    entity_id: str,
    case_id: str | None = None,
    before: dict | list | None = None,
    after: dict | list | None = None,
    reason: str | None = None,
) -> AuditEvent:
    """Insert-only helper for writing immutable audit records."""
    record = AuditEvent(
        case_id=case_id,
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before_json=json.dumps(before) if before is not None else None,
        after_json=json.dumps(after) if after is not None else None,
        reason=reason,
    )
    db.add(record)
    return record


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
