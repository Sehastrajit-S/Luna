import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse

from server.config import settings
from server.models.database import init_db, Base, engine
from server.services.activity.activity_tracker import Activity
from server.services.scheduler import luna_scheduler
from server.routers import chat, memory, calendar, system, voice as voice_router, spotify as spotify_router, state as state_router, sleep as sleep_router, luna as luna_router, agent as agent_router, channels as channels_router, admin as admin_router, workspace_integrations as workspace_integrations_router
from server.routers.proactive import router as proactive_router
from server.routers.hud import router as hud_router
from server.routers.engine import router as engine_router
from server.routers.coding import router as coding_router
from server.routers.observe import router as observe_router
from server.routers.health_integrations import router as health_router
from server.routers.skills import router as skills_router
from server.routers.files import router as files_router
from server.routers.settings import router as settings_router
from server.apps.remote.router import router as remote_router
from server.routers.library import router as library_router
from server.apps.meetings.router import router as meetings_router
from server.apps.news.router import router as news_router
from server.routers.site_view import router as site_view_router
from server.routers.shopping import router as shopping_router
from server.apps.budget.router import router as budget_router
from server.apps.tasks.router import router as tasks_router
from server.apps.projects.router import router as projects_router
from server.apps.notes.router import router as notes_router
from server.routers.apps import router as apps_router
from server.routers.plugins import router as plugins_router
from server.routers.knowledge import router as knowledge_router
from server.routers.vision import router as vision_router
from server.apps.deskspace.router import router as deskspace_router
from server.routers.geo import router as geo_router
from server.routers.channel_access import router as channel_access_router
from server.middleware.rate_limit import RateLimitMiddleware
from server.middleware.logging_middleware import RequestIDMiddleware
from server.core.logging import configure_logging
from server.core.access import RemoteAccessMiddleware
from server.runtime.processes.registry import start_lifecycle_processes, stop_lifecycle_processes
from server.services.diagnostics.telemetry import tracer
from server.models.database import SessionLocal

# Configure structured logging before anything else logs
configure_logging()
from server.services.diagnostics import self_health  # noqa: E402
self_health.install()      # every ERROR from here on is a self-health signal


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Init DB (creates all tables including Activity)
    Base.metadata.create_all(bind=engine)
    init_db()
    # Temporary chats don't survive a restart.
    from server.services.conversation.conversations import purge_temporary
    with SessionLocal() as _db:
        purge_temporary(_db)
    # Local access token for settings writes (read by the desktop app's main process).
    from server.services.persistence.settings_store import local_api_token
    local_api_token()
    tracer.init(SessionLocal)
    # Test/eval instances run without reminders, check-ins and other jobs that
    # would notify the real user.
    jobs = settings.background_jobs_enabled
    if jobs:
        luna_scheduler.start()
        start_lifecycle_processes()
    from server.runtime import local_models
    await local_models.start_if_installed()
    selector_task = None
    health_task = None
    if jobs and settings.self_health_enabled:
        import asyncio
        health_task = asyncio.create_task(self_health.run_forever())
    from server.services.llm import selector
    if selector.enabled():
        import asyncio
        await selector.select_now()
        selector_task = asyncio.create_task(selector.run_forever())
    # Library: notes edited while Luna was down are re-synced; waiting passages get embedded.
    library_task = None
    try:
        from server.services.knowledge import ingest as _library_ingest
        with SessionLocal() as _db:
            _library_ingest.sync_all_notes(_db)
    except Exception as e:  # noqa: BLE001 — the library must never stop Luna starting
        logging.getLogger(__name__).warning("Library notes sync failed: %s", e)
    if jobs:
        import asyncio
        from server.services.knowledge import search as _library_search
        library_task = asyncio.create_task(_library_search.run_forever())
    roadmap_task = None
    if jobs:
        import asyncio
        from server.apps.projects import roadmaps as _roadmaps
        roadmap_task = asyncio.create_task(_roadmaps.keep_synced())
    signal_task = None
    from server.services.channels import signal_poller
    if jobs and signal_poller.configured():
        import asyncio
        signal_task = asyncio.create_task(signal_poller.run_forever())
    # Laya (fast intent and feeling reader) sets itself up and starts in the background; test instances skip it.
    from server.runtime.laya import supervisor as laya
    if jobs:
        laya.start()
    yield
    if selector_task is not None:
        selector_task.cancel()
    if health_task is not None:
        health_task.cancel()
    if signal_task is not None:
        signal_task.cancel()
    if roadmap_task is not None:
        roadmap_task.cancel()
    if library_task is not None:
        library_task.cancel()
    await tracer.flush()
    from server.services.browser import luna_browser
    luna_browser.close()       # Luna's own browser, if it was started
    laya.stop()
    await local_models.stop()
    from server.services.browser import site_view
    await site_view.shutdown()   # the one behind the page panel
    if jobs:
        luna_scheduler.stop()
        stop_lifecycle_processes()


app = FastAPI(
    title="L.U.N.A.",
    description="Large Unified Nexus Mind AI",
    version="1.0.0",
    lifespan=lifespan,
)

@app.middleware("http")
async def refuse_eval_traffic(request, call_next):
    """Eval scripts tag their requests; only the eval backend (tests/evals/run.py) accepts them, so test
    sentences never become the real user's memories."""
    if request.headers.get("x-luna-eval") and not settings.accept_eval_traffic:
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=409, content={"detail": {
            "kind": "eval_on_live", "message": "This is the live Luna. Run evals with: python -m tests.evals.run"}})
    return await call_next(request)


# Middleware order matters: outermost (first added) wraps everything.
# RequestID → RateLimit → CORS → route handler
app.add_middleware(RequestIDMiddleware)
app.add_middleware(RateLimitMiddleware)
# Remote requests (via Tailscale or another proxy) need the access token.
# Added before CORS so CORS wraps it and 401s still carry CORS headers.
app.add_middleware(RemoteAccessMiddleware, require_token_on_lan=settings.require_token_on_lan)

# ── CORS ──────────────────────────────────────────────────────────────────────
# allow_origins=["*"] + allow_credentials=True is invalid per the CORS spec
# and creates CSRF exposure when JWT auth is active.  Use an explicit origin list.
_DEFAULT_ORIGINS = [
    # Electron loads the desktop renderer from file://, which browsers expose
    # to the API as the opaque `null` origin.
    "null",
    "http://localhost:5173",
    "http://localhost:8899",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:8899",
    # Mobile app WebViews (Capacitor on Android and iOS).
    "https://localhost",
    "capacitor://localhost",
]
_configured_origins = (
    [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    if settings.cors_origins
    else _DEFAULT_ORIGINS
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_configured_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-Voice-Emotion",
        "X-Volume",
        "X-Speech-Speed",
        "X-Speech-Duration",
        "X-Luna-Token",
    ],
)


# Routers
app.include_router(chat.router)
app.include_router(memory.router)
app.include_router(calendar.router)
app.include_router(system.router)
app.include_router(voice_router.router)
app.include_router(spotify_router.router)
app.include_router(state_router.router)
app.include_router(sleep_router.router)
app.include_router(luna_router.router)
app.include_router(agent_router.router)
app.include_router(channels_router.router)
app.include_router(channel_access_router)
app.include_router(admin_router.router)
app.include_router(workspace_integrations_router.router)
app.include_router(observe_router)
app.include_router(health_router)
app.include_router(coding_router)
app.include_router(proactive_router)
app.include_router(skills_router)
app.include_router(files_router)
app.include_router(settings_router)
app.include_router(remote_router)
app.include_router(library_router)
app.include_router(meetings_router)
app.include_router(news_router)
app.include_router(site_view_router)
app.include_router(shopping_router)
app.include_router(budget_router)
app.include_router(tasks_router)
app.include_router(projects_router)
app.include_router(notes_router)
app.include_router(apps_router)
app.include_router(plugins_router)
app.include_router(knowledge_router)
app.include_router(vision_router)
app.include_router(deskspace_router)
app.include_router(geo_router)
app.include_router(hud_router)
app.include_router(engine_router)
if os.environ.get("LUNA_EVAL_MODE") == "1":           # simulated time, for tests/evals only
    from server.routers.eval_clock import router as eval_clock_router  # noqa: E402
    app.include_router(eval_clock_router)

# Serve Office Add-in static files at /addin/office/
office_addin_dir = Path(__file__).parent.parent / "external_apps" / "office"
if office_addin_dir.exists():
    app.mount("/addin/office", StaticFiles(directory=str(office_addin_dir)), name="office-addin")

class _RevalidatedStaticFiles(StaticFiles):
    """UI files without version hashes: browsers must check for a newer copy on
    every load (a 304 when unchanged). Without this, phones guessed a cache
    lifetime and mixed an old styles.css with a new news.js after an update."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response


# Serve the browser UI: the desktop app's renderer, so web and desktop are one UI.
# The renderer links its images as ../../resources/…, which resolves to /resources/.
web_ui_dir = Path(settings.web_ui_dir)
frontend_dist = Path(settings.frontend_dist)
if (web_ui_dir / "index.html").exists():
    web_ui_resources = Path(settings.web_ui_resources)
    if web_ui_resources.exists():
        app.mount("/resources", _RevalidatedStaticFiles(directory=str(web_ui_resources)), name="web-ui-resources")

    app.mount("/", _RevalidatedStaticFiles(directory=str(web_ui_dir), html=True), name="web-ui")
# Fallback: React frontend (production build)
elif frontend_dist.exists():
    app.mount("/assets", StaticFiles(directory=str(frontend_dist / "assets")), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        index = frontend_dist / "index.html"
        if index.exists():
            return FileResponse(str(index))
        return {"detail": "Frontend not built. Run: cd frontend && npm run build"}
