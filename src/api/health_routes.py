"""State of the server and of its connections."""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends

from src.auth import Permission, require_permission
from src.persistence import EVADatabase, PersistenceError

from .dependencies import get_connection_states, get_eva_database
from .schemas import EVAAPIResponse, HealthResponse

# Reachable without a session: see routes.py.
public_router = APIRouter()
router = APIRouter()


@public_router.get("/health", response_model=HealthResponse)
def health(database: EVADatabase = Depends(get_eva_database)) -> HealthResponse:
    """Return a lightweight API health response."""

    persistence = _persistence_health(database)
    status = "ok" if persistence["status"] == "ok" else "degraded"
    return HealthResponse(
        status=status,
        service="eva-api",
        persistence=persistence,
        neo4j={"status": "not_checked"},
        configuration=_configuration_readiness(),
    )


@router.get(
    "/integrations/status",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def read_connection_states(
    connections: list[dict[str, Any]] = Depends(get_connection_states),
) -> EVAAPIResponse:
    """Return the state of Gmail, the writing assistant and Microsoft 365."""

    return EVAAPIResponse(status="ok", data={"connections": connections})


def _persistence_health(database: Any) -> dict[str, Any]:
    try:
        healthy = database.health_check()
    except PersistenceError as exc:
        return {
            "status": "unavailable",
            "error": str(exc),
        }
    return {
        "status": "ok" if healthy else "unavailable",
    }


def _configuration_readiness() -> dict[str, Any]:
    """Return non-secret runtime readiness for real Gmail/PubSub smoke tests."""

    gmail_oauth_required = [
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "GMAIL_OAUTH_REDIRECT_URI",
    ]
    gmail_watch_required = [
        "GMAIL_PUBSUB_TOPIC_NAME",
        "GMAIL_PUBSUB_SUBSCRIPTION_NAME",
        "GMAIL_PUBSUB_WEBHOOK_URL",
    ]
    pubsub_oidc_required = [
        "GMAIL_PUBSUB_OIDC_AUDIENCE",
        "GMAIL_PUBSUB_PUSH_SERVICE_ACCOUNT_EMAIL",
    ]
    application_required = [
        "EVA_DATABASE_PATH",
        "EVA_CORS_ORIGINS",
    ]
    oauth_missing = _missing_env(gmail_oauth_required)
    watch_missing = _missing_env(gmail_watch_required)
    oidc_missing = _missing_env(pubsub_oidc_required)
    app_missing = _missing_env(application_required)
    background_disabled = _truthy_env("EVA_DISABLE_BACKGROUND_TASKS")
    return {
        "gmail_oauth": _readiness_status(oauth_missing),
        "gmail_watch": _readiness_status(watch_missing),
        "pubsub": _readiness_status(watch_missing),
        "oidc": _readiness_status(oidc_missing),
        "background_maintenance": "disabled" if background_disabled else "enabled",
        "application": _readiness_status(app_missing),
        "frontend": {
            "status": "ready"
            if os.getenv("VITE_EVA_API_BASE_URL", "").strip()
            else "local_default",
        },
        "missing": {
            "gmail_oauth": oauth_missing,
            "gmail_watch": watch_missing,
            "pubsub": watch_missing,
            "oidc": oidc_missing,
            "application": app_missing,
        },
    }


def _missing_env(names: list[str]) -> list[str]:
    return [name for name in names if not os.getenv(name, "").strip()]


def _readiness_status(missing: list[str]) -> str:
    return "ready" if not missing else "missing_configuration"


def _truthy_env(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}
