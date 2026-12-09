"""FastAPI entrypoint (stateless web server; mounts API routers BEFORE SPA fallback)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.bootstrap import ensure_bootstrap
from app.config import get_settings
from app.database import SessionLocal
from app.errors import register_exception_handlers
from app.features.accounts.router import accounts_router, projects_router
from app.features.apps.router import router as apps_router
from app.features.apps.scheduler import start_standalone_token_keeper, stop_standalone_token_keeper
from app.features.auth.router import router as auth_router
from app.features.automation.router import router as automation_router
from app.features.crm.router import router as crm_router
from app.features.effect.router import router as effect_router
from app.features.funnel.router import capi_router, funnel_router, leads_router, webhooks_router
from app.features.history.router import router as history_router
from app.features.materials.router import router as materials_router
from app.features.sync.router import reports_router, sync_router, system_router
from app.version import APP_VERSION


@asynccontextmanager
async def lifespan(_app: FastAPI):
    with SessionLocal() as db:
        ensure_bootstrap(db)
    start_standalone_token_keeper()
    try:
        yield
    finally:
        stop_standalone_token_keeper()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_display_name,
        version=APP_VERSION,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)

    # 注册全部 /api/v1/* 业务路由（严禁被 SPA catch-all 抢占）
    app.include_router(system_router)
    app.include_router(auth_router)
    app.include_router(apps_router)
    app.include_router(accounts_router)
    app.include_router(projects_router)
    app.include_router(sync_router)
    app.include_router(reports_router)
    app.include_router(effect_router)
    app.include_router(crm_router)
    app.include_router(funnel_router)
    app.include_router(leads_router)
    app.include_router(capi_router)
    app.include_router(webhooks_router)
    app.include_router(materials_router)
    app.include_router(automation_router)
    app.include_router(history_router)

    # 挂载前端构建产物（Handbook 02 §2 & 03 §3.2）
    static_dir = Path(__file__).resolve().parent / "static"
    assets_dir = static_dir / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="static-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="API endpoint not found")
        candidate = static_dir / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        index_file = static_dir / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file))
        return {"service": settings.app_display_name, "version": APP_VERSION, "docs": "/docs"}

    return app


app = create_app()
