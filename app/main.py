"""FastAPI application entry point for TeamDesk API."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, status
from fastapi.responses import JSONResponse

from app import __version__
from app.api.v1.activities import router as activities_router
from app.api.v1.auth import router as auth_router
from app.api.v1.memberships import router as memberships_router
from app.api.v1.tasks import router as tasks_router
from app.api.v1.workspaces import router as workspaces_router
from app.core.config import Settings, get_settings
from app.core.database import check_database_health
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure a FastAPI application instance."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        logger.info("Starting %s v%s (env=%s)", cfg.app_name, __version__, cfg.app_env)
        yield
        logger.info("Shutting down %s", cfg.app_name)

    app = FastAPI(
        title=cfg.app_name,
        version=__version__,
        debug=cfg.app_debug,
        description="Role-based workspace and task management backend API.",
        lifespan=lifespan,
    )

    register_exception_handlers(app)
    app.include_router(auth_router, prefix=cfg.api_v1_prefix)
    app.include_router(workspaces_router, prefix=cfg.api_v1_prefix)
    app.include_router(memberships_router, prefix=cfg.api_v1_prefix)
    app.include_router(tasks_router, prefix=cfg.api_v1_prefix)
    app.include_router(activities_router, prefix=cfg.api_v1_prefix)

    @app.get(
        "/health",
        tags=["health"],
        summary="Check application and database health",
    )
    def health_check() -> JSONResponse:
        db_ok = check_database_health()
        payload = {
            "status": "ok" if db_ok else "degraded",
            "service": cfg.app_name,
            "version": __version__,
            "environment": cfg.app_env,
            "database": "connected" if db_ok else "unreachable",
        }
        code = status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(status_code=code, content=payload)

    return app


app = create_app()
