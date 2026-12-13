"""CLI helper to initialize and seed ResolveAI platform database."""

from pathlib import Path
import sys

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from backend.app.db.session import SessionLocal, engine, init_platform_db
from backend.app.db.seed import seed_platform_db


if __name__ == "__main__":
    init_platform_db(engine)
    db = SessionLocal()
    try:
        counts = seed_platform_db(db)
        print(f"ResolveAI platform DB initialized & seeded: {counts}")
    finally:
        db.close()
