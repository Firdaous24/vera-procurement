"""SQLite repository for managed tender action audit events."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from typing import Any

from src.tender import TenderActionAuditEvent, TenderActionAuditTimeline

from .database import EVADatabase


class SQLiteTenderActionAuditRepository:
    """Persist immutable audit events for managed tender actions."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    def save_event(self, event: TenderActionAuditEvent) -> None:
        """Append one audit event."""

        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT INTO tender_action_audit_events (
                    audit_event_id,
                    action_id,
                    tender_reference,
                    event_type,
                    performed_by,
                    performed_role,
                    created_at,
                    sequence,
                    payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.audit_event_id,
                    event.action_id,
                    event.tender_reference,
                    event.event_type,
                    event.performed_by,
                    event.performed_role,
                    event.created_at,
                    event.sequence,
                    json.dumps(event.payload, sort_keys=True),
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def append_event(
        self,
        *,
        audit_event_id: str,
        action_id: str,
        tender_reference: str,
        event_type: str,
        performed_by: str | None,
        performed_role: str | None,
        created_at: str,
        payload: dict[str, Any],
    ) -> TenderActionAuditEvent:
        """Atomically allocate sequence and append one audit event."""

        connection = self._database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT coalesce(max(sequence), 0) + 1 AS sequence
                FROM tender_action_audit_events
                WHERE action_id = ?
                """,
                (action_id,),
            ).fetchone()
            event = TenderActionAuditEvent(
                audit_event_id=audit_event_id,
                action_id=action_id,
                tender_reference=tender_reference,
                event_type=event_type,
                performed_by=performed_by,
                performed_role=performed_role,
                created_at=created_at,
                sequence=int(row["sequence"]),
                payload=payload,
            )
            connection.execute(
                """
                INSERT INTO tender_action_audit_events (
                    audit_event_id,
                    action_id,
                    tender_reference,
                    event_type,
                    performed_by,
                    performed_role,
                    created_at,
                    sequence,
                    payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.audit_event_id,
                    event.action_id,
                    event.tender_reference,
                    event.event_type,
                    event.performed_by,
                    event.performed_role,
                    event.created_at,
                    event.sequence,
                    json.dumps(event.payload, sort_keys=True),
                ),
            )
            connection.commit()
        except sqlite3.Error:
            connection.rollback()
            raise
        finally:
            connection.close()
        return event

    def get_action_timeline(self, action_id: str) -> TenderActionAuditTimeline | None:
        """Return an ordered audit timeline for one action."""

        events = self.list(action_id=action_id)
        if not events:
            return None
        return TenderActionAuditTimeline(
            action_id=action_id,
            tender_reference=events[0].tender_reference,
            events=events,
        )

    def get_tender_timeline(self, tender_reference: str) -> list[TenderActionAuditTimeline]:
        """Return ordered audit timelines for all actions in one tender."""

        events = self.list(tender_reference=tender_reference)
        grouped: dict[str, list[TenderActionAuditEvent]] = {}
        for event in events:
            grouped.setdefault(event.action_id, []).append(event)
        return [
            TenderActionAuditTimeline(
                action_id=action_id,
                tender_reference=tender_reference,
                events=grouped[action_id],
            )
            for action_id in sorted(grouped)
        ]

    def next_sequence(self, action_id: str) -> int:
        """Return the next audit sequence for an action."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT coalesce(max(sequence), 0) + 1 AS sequence
                FROM tender_action_audit_events
                WHERE action_id = ?
                """,
                (action_id,),
            ).fetchone()
        finally:
            connection.close()
        return int(row["sequence"])

    def count(
        self,
        *,
        action_id: str | None = None,
        tender_reference: str | None = None,
        event_type: str | None = None,
    ) -> int:
        """Count audit events."""

        where, params = _filters(
            action_id=action_id,
            tender_reference=tender_reference,
            event_type=event_type,
        )
        connection = self._database.connect()
        try:
            row = connection.execute(
                f"SELECT count(*) AS count FROM tender_action_audit_events {where}",
                params,
            ).fetchone()
        finally:
            connection.close()
        return int(row["count"])

    def list(
        self,
        *,
        action_id: str | None = None,
        tender_reference: str | None = None,
        event_type: str | None = None,
    ) -> list[TenderActionAuditEvent]:
        """Return ordered audit events."""

        where, params = _filters(
            action_id=action_id,
            tender_reference=tender_reference,
            event_type=event_type,
        )
        connection = self._database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT *
                FROM tender_action_audit_events
                {where}
                ORDER BY sequence ASC, created_at ASC, audit_event_id ASC
                """,
                params,
            ).fetchall()
        finally:
            connection.close()
        return [_event_from_row(row) for row in rows]


def tender_action_audit_event_to_dict(event: TenderActionAuditEvent) -> dict[str, Any]:
    """Convert an audit event to a JSON-friendly dict."""

    return asdict(event)


def tender_action_audit_timeline_to_dict(
    timeline: TenderActionAuditTimeline,
) -> dict[str, Any]:
    """Convert an audit timeline to a JSON-friendly dict."""

    return {
        "action_id": timeline.action_id,
        "tender_reference": timeline.tender_reference,
        "events": [
            tender_action_audit_event_to_dict(event)
            for event in timeline.events
        ],
    }


def _event_from_row(row: Any) -> TenderActionAuditEvent:
    return TenderActionAuditEvent(
        audit_event_id=row["audit_event_id"],
        action_id=row["action_id"],
        tender_reference=row["tender_reference"],
        event_type=row["event_type"],
        performed_by=row["performed_by"],
        performed_role=row["performed_role"],
        created_at=row["created_at"],
        sequence=int(row["sequence"]),
        payload=json.loads(row["payload_json"]),
    )


def _filters(
    *,
    action_id: str | None = None,
    tender_reference: str | None = None,
    event_type: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    clauses: list[str] = []
    params: list[Any] = []
    if action_id is not None:
        clauses.append("action_id = ?")
        params.append(action_id)
    if tender_reference is not None:
        clauses.append("tender_reference = ?")
        params.append(tender_reference)
    if event_type is not None:
        clauses.append("event_type = ?")
        params.append(event_type)
    if not clauses:
        return "", ()
    return " WHERE " + " AND ".join(clauses), tuple(params)
