"""Audit support for Microsoft 365 integrations."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from src.integrations.microsoft365.models import (
    ExternalAuditEvent,
    ExternalAuditEventType,
)
from src.persistence.database import EVADatabase


def utc_now() -> str:
    """Return a UTC ISO-8601 timestamp."""

    return datetime.now(UTC).isoformat()


class SQLiteExternalAuditRepository:
    """Persist immutable external integration audit events."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def save_event(self, event: ExternalAuditEvent) -> None:
        connection = self.database.connect()
        try:
            connection.execute(
                """
                INSERT INTO external_integration_audit_events (
                    audit_event_id,
                    event_type,
                    tender_reference,
                    actor,
                    created_at,
                    target,
                    status,
                    payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.audit_event_id,
                    event.event_type.value,
                    event.tender_reference,
                    event.actor,
                    event.created_at,
                    event.target,
                    event.status,
                    json.dumps(event.payload, sort_keys=True),
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def list_events(
        self,
        *,
        tender_reference: str | None = None,
        event_type: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ExternalAuditEvent]:
        clauses: list[str] = []
        params: list[Any] = []
        if tender_reference:
            clauses.append("tender_reference = ?")
            params.append(tender_reference)
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        connection = self.database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT *
                FROM external_integration_audit_events
                {where}
                ORDER BY created_at DESC, audit_event_id ASC
                LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
        finally:
            connection.close()
        return [_event_from_row(row) for row in rows]

    def count(self) -> int:
        connection = self.database.connect()
        try:
            row = connection.execute(
                "SELECT COUNT(*) AS count FROM external_integration_audit_events"
            ).fetchone()
        finally:
            connection.close()
        return int(row["count"])


class ExternalAuditService:
    """Append auditable Microsoft 365 integration events."""

    def __init__(self, repository: SQLiteExternalAuditRepository | None = None) -> None:
        self.repository = repository
        self.events: list[ExternalAuditEvent] = []

    def append(
        self,
        event_type: ExternalAuditEventType,
        *,
        target: str,
        status: str = "completed",
        tender_reference: str | None = None,
        actor: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> ExternalAuditEvent:
        event = ExternalAuditEvent(
            audit_event_id=str(uuid.uuid4()),
            event_type=event_type,
            tender_reference=tender_reference,
            actor=actor,
            created_at=utc_now(),
            target=target,
            status=status,
            payload=payload or {},
        )
        if self.repository is None:
            self.events.append(event)
        else:
            self.repository.save_event(event)
        return event

    def list_events(
        self,
        *,
        tender_reference: str | None = None,
        event_type: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ExternalAuditEvent]:
        if self.repository is not None:
            return self.repository.list_events(
                tender_reference=tender_reference,
                event_type=event_type,
                limit=limit,
                offset=offset,
            )
        events = self.events
        if tender_reference:
            events = [event for event in events if event.tender_reference == tender_reference]
        if event_type:
            events = [event for event in events if event.event_type.value == event_type]
        return sorted(events, key=lambda event: (event.created_at, event.audit_event_id), reverse=True)[
            offset : offset + limit
        ]


def external_audit_event_to_dict(event: ExternalAuditEvent) -> dict[str, Any]:
    """Serialize an external audit event."""

    data = asdict(event)
    data["event_type"] = event.event_type.value
    return data


def _event_from_row(row: Any) -> ExternalAuditEvent:
    return ExternalAuditEvent(
        audit_event_id=row["audit_event_id"],
        event_type=ExternalAuditEventType(row["event_type"]),
        tender_reference=row["tender_reference"],
        actor=row["actor"],
        created_at=row["created_at"],
        target=row["target"],
        status=row["status"],
        payload=json.loads(row["payload_json"] or "{}"),
    )
