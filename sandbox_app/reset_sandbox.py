"""CLI helper to seed/reset CollectOps database and logs."""

from pathlib import Path
import sys

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from sandbox_app.collectops.db import seed_collectops


if __name__ == "__main__":
    counts = seed_collectops()
    print(f"CollectOps sandbox reset complete: {counts}")
