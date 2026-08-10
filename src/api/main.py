"""FastAPI application entry point for EVA."""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .routes import router


def _cors_origins() -> list[str]:
    configured = os.getenv(
        "EVA_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    )
    return [origin.strip() for origin in configured.split(",") if origin.strip()]


def create_app() -> FastAPI:
    """Create and configure the EVA FastAPI app."""

    app = FastAPI(
        title="EVA Procurement Assistant API",
        version="0.1.0",
        description="API layer for EVA without LangGraph or frontend UI.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
    )
    app.include_router(router)
    return app


app = create_app()
