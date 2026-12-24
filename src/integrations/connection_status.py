"""State of the outside services, read from what really happened.

No secret is read or returned: only the names of missing settings, dates and
states. Nothing here calls an outside service, so "configured" never means
"verified".
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from src.persistence.database import EVADatabase

GMAIL_SETTINGS = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GMAIL_OAUTH_REDIRECT_URI")
MICROSOFT_SETTINGS = ("MICROSOFT_TENANT_ID", "MICROSOFT_CLIENT_ID", "MICROSOFT_CLIENT_SECRET")


def read_connections(
    database: EVADatabase,
    environment: Mapping[str, str],
    *,
    writer_available: Callable[[], bool],
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return Gmail, the writing assistant and Microsoft 365, in this order."""

    moment = now or datetime.now(UTC)
    connection = database.connect()
    try:

        def first(sql: str) -> dict[str, Any]:
            row = connection.execute(sql).fetchone()
            return dict(row) if row else {}

        account = first(
            "SELECT created_at, updated_at FROM gmail_oauth_tokens ORDER BY updated_at DESC LIMIT 1"
        )
        watch = first(
            "SELECT email_address, expiration, active FROM gmail_watch_states"
            " ORDER BY updated_at DESC LIMIT 1"
        )
        reading = first(
            "SELECT processing_status, started_at FROM gmail_inbox_processing_runs"
            " WHERE dry_run = 0 ORDER BY started_at DESC LIMIT 1"
        )
        writing = first(
            "SELECT started_at, fallback_used, provider FROM ai_execution_metrics"
            " ORDER BY started_at DESC LIMIT 1"
        )
        office = first(
            "SELECT updated_at FROM microsoft365_configurations WHERE config_id = 'default'"
        )
        office_use = first(
            "SELECT created_at, status FROM external_integration_audit_events"
            " WHERE event_type NOT IN ('config_updated', 'scheduler_execution')"
            " ORDER BY created_at DESC LIMIT 1"
        )
    finally:
        connection.close()
    return [
        _gmail(_missing(GMAIL_SETTINGS, environment), account, watch, reading, moment),
        _writer(environment, writer_available(), writing),
        _microsoft(_missing(MICROSOFT_SETTINGS, environment), office, office_use),
    ]


def _gmail(
    missing: list[str],
    account: dict[str, Any],
    watch: dict[str, Any],
    reading: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    expiration = _moment(watch.get("expiration"))
    since = None
    if missing:
        state = "not_configured"
    elif not account:
        state = "not_connected"
    elif reading.get("processing_status") == "failed" and reading["started_at"] > account["updated_at"]:
        state, since = "interrupted", reading["started_at"]
    elif watch.get("active") and expiration is not None and expiration <= now:
        state, since = "interrupted", expiration.isoformat()
    elif watch.get("active"):
        state = "connected"
    else:
        state = "connected_manual"
    return _state(
        "gmail",
        state,
        missing=missing,
        account=watch.get("email_address"),
        last_activity_at=reading.get("started_at"),
        since=since,
    )


def _writer(
    environment: Mapping[str, str], available: bool, last: dict[str, Any]
) -> dict[str, Any]:
    # Without a usable model, texts come from fixed rules and must say so.
    return _state(
        "writing",
        "configured" if available else "simulated",
        missing=[] if environment.get("LLM_PROVIDER", "").strip() else ["LLM_PROVIDER"],
        last_activity_at=last.get("started_at"),
        last_was_fallback=bool(last["fallback_used"]) if last else None,
    )


def _microsoft(
    missing: list[str], configuration: dict[str, Any], last: dict[str, Any]
) -> dict[str, Any]:
    if missing:
        state = "not_configured"
    elif last.get("status") == "failed":
        state = "interrupted"
    else:
        state = "configured"
    return _state(
        "microsoft365",
        state,
        missing=missing,
        settings_saved_at=configuration.get("updated_at"),
        last_activity_at=last.get("created_at"),
        since=last.get("created_at") if state == "interrupted" else None,
    )


def _state(service: str, state: str, **values: Any) -> dict[str, Any]:
    return {
        "service": service,
        "state": state,
        "account": None,
        "last_activity_at": None,
        "since": None,
        **values,
    }


def _missing(names: tuple[str, ...], environment: Mapping[str, str]) -> list[str]:
    return [name for name in names if not environment.get(name, "").strip()]


def _moment(value: Any) -> datetime | None:
    """Read a date stored as ISO text or as milliseconds, the way Gmail sends it."""

    text = str(value or "").strip()
    try:
        if text.isdigit():
            return datetime.fromtimestamp(int(text) / 1000, UTC)
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
