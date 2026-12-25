"""FastAPI application entry point for VERA."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse

from src.ai_brain import SpecificationSubmittedError
from src.auth.dependencies import CSRF_HEADER, allowed_origins, get_current_principal
from src.orchestrator import CentralEVAOrchestrator
from src.integrations.gmail import GmailMaintenanceRuntime, GmailWatchConfigurationError

from .protection import RequestProtectionMiddleware
from .auth_routes import auth_router, public_auth_router
from .dependencies import (
    align_stored_actions,
    encrypt_stored_secrets,
    get_ai_specification_repository,
    get_eva_workflow_repository,
    get_gmail_watch_service,
)
from .routes import public_router, router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    # No job survives a restart: say so, and let the buyer continue it.
    get_ai_specification_repository().interrupt_active_jobs(datetime.now(UTC).isoformat())
    interrupted = CentralEVAOrchestrator(
        repository=get_eva_workflow_repository()
    ).interrupt_running_workflows()
    if interrupted:
        logger.warning("%s workflow(s) were interrupted by the last stop", interrupted)
    encrypt_stored_secrets()
    # Close the actions that older versions left open after the work was done.
    align_stored_actions()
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
    """Create and configure the VERA FastAPI app."""

    app = FastAPI(
        title="VERA Procurement Assistant API",
        version="0.1.0",
        description="API layer for VERA without LangGraph or frontend UI.",
        lifespan=_lifespan,
        openapi_url=None,  # Served below, for signed-in users only.
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "Accept",
            CSRF_HEADER,
        ],
    )

    app.add_middleware(RequestProtectionMiddleware)

    @app.exception_handler(SpecificationSubmittedError)
    async def submitted(_request: Request, exc: SpecificationSubmittedError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    app.include_router(public_auth_router)
    app.include_router(auth_router)
    app.include_router(public_router)
    app.include_router(router)
    _add_documentation_routes(app)
    return app


def _add_documentation_routes(app: FastAPI) -> None:
    """Expose the API description to signed-in users only."""

    signed_in = [Depends(get_current_principal)]

    @app.get("/openapi.json", include_in_schema=False, dependencies=signed_in)
    def openapi_schema() -> dict[str, Any]:
        return app.openapi()

    @app.get("/docs", include_in_schema=False, dependencies=signed_in)
    def swagger_ui() -> HTMLResponse:
        return get_swagger_ui_html(openapi_url="/openapi.json", title=app.title)


app = create_app()
