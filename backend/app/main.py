"""FastAPI entrypoint for ResolveAI platform and mounted CollectOps sandbox."""

import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from backend.app.api.agent import router as agent_router
from backend.app.api.approvals import router as approvals_router
from backend.app.api.auth import router as auth_router
from backend.app.api.cases import router as cases_router
from backend.app.api.dashboard import router as dashboard_router
from backend.app.api.demo import router as demo_router
from backend.app.api.evaluations import router as evaluations_router
from backend.app.api.investigations import router as investigations_router
from backend.app.api.knowledge import router as knowledge_router
from backend.app.api.ownership import router as ownership_router
from backend.app.api.prds import router as prds_router
from backend.app.config import settings
from backend.app.db.session import SessionLocal, engine, init_platform_db
from backend.app.db.seed import seed_platform_db
from backend.app.services.followups import scheduler_background_loop
from sandbox_app.collectops.db import COLLECTOPS_DB_PATH, seed_collectops
from sandbox_app.collectops.router import router as sandbox_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize platform/sandbox SQLite databases and 15s follow-up scheduler."""
    init_platform_db(engine)
    db = SessionLocal()
    try:
        seed_platform_db(db)
    finally:
        db.close()

    if not settings.resolved_sandbox_db_path.exists():
        seed_collectops(db_path=settings.resolved_sandbox_db_path)

    stop_event = asyncio.Event()
    scheduler_task = asyncio.create_task(scheduler_background_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        await scheduler_task


app = FastAPI(
    title="ResolveAI — Autonomous Product & Engineering Agent",
    version="0.1.0",
    description="Hours 0–2 Foundation API and CollectOps Sandbox",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(cases_router)
app.include_router(dashboard_router)
app.include_router(agent_router)
app.include_router(investigations_router)
app.include_router(prds_router)
app.include_router(approvals_router)
app.include_router(knowledge_router)
app.include_router(ownership_router)
app.include_router(demo_router)
app.include_router(evaluations_router)
app.include_router(sandbox_router)


@app.get("/health")
def health() -> dict:
    """Verify platform DB (WAL mode) and CollectOps sandbox availability."""
    with engine.connect() as conn:
        journal_mode = conn.execute(text("PRAGMA journal_mode;")).scalar()
        fts_exists = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_fts';")
        ).scalar()

    return {
        "status": "ok",
        "platform_db": str(settings.resolved_platform_db_path),
        "journal_mode": journal_mode,
        "fts5_ready": bool(fts_exists),
        "sandbox_db_ready": COLLECTOPS_DB_PATH.exists(),
    }
