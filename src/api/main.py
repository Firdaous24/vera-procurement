"""FastAPI application entry point for EVA."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.integrations.gmail import GmailMaintenanceRuntime, GmailWatchConfigurationError

from .routes import get_gmail_watch_service, router

logger = logging.getLogger(__name__)


def _cors_origins() -> list[str]:
    configured = os.getenv(
        "EVA_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    )
    return [origin.strip() for origin in configured.split(",") if origin.strip()]


@asynccontextmanager
async def _lifespan(app: FastAPI):
    runtime: GmailMaintenanceRuntime | None = None
    if os.getenv("EVA_DISABLE_BACKGROUND_TASKS", "").strip().lower() not in {"1", "true", "yes", "on"}:
        try:
            config = GmailMaintenanceRuntime.config_from_env()
            runtime = GmailMaintenanceRuntime(
                service_factory=get_gmail_watch_service,
                config=config,
            )
            await runtime.start()
            app.state.gmail_maintenance_runtime = runtime
        except GmailWatchConfigurationError as exc:
            logger.warning("Gmail maintenance runtime disabled by invalid configuration: %s", exc)
    try:
        yield
    finally:
        if runtime is not None:
            await runtime.stop()


def create_app() -> FastAPI:
    """Create and configure the EVA FastAPI app."""

    app = FastAPI(
        title="EVA Procurement Assistant API",
        version="0.1.0",
        description="API layer for EVA without LangGraph or frontend UI.",
        lifespan=_lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "Accept",
            "X-EVA-User-Id",
            "X-EVA-User-Email",
            "X-EVA-Username",
            "X-EVA-Roles",
        ],
    )
    app.include_router(router)
    return app


app = create_app()
