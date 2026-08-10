"""SQLite repository for EVA orchestration run history."""

from __future__ import annotations

import json
from typing import Any

from src.orchestrator.history import (
    OrchestrationEvent,
    OrchestrationRun,
    OrchestrationRunStatus,
    RunCleanupResult,
)

from .database import EVADatabase


class SQLiteOrchestrationRepository:
    """Persist orchestration runs and audit events in SQLite."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    def save_run(self, run: OrchestrationRun) -> None:
        """Insert an orchestration run."""

        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT INTO orchestration_runs (
                    run_id,
                    request_text,
                    requested_operation,
                    selected_operation,
                    inferred,
                    routing_reason,
                    workflow_name,
                    request_metadata_json,
                    validation_requested,
                    validation_id,
                    response_request_id,
                    source_ids_json,
                    confidence_score,
                    status,
                    error_type,
                    error_message,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _run_params(run),
            )
            connection.commit()
        finally:
            connection.close()

    def update_run(self, run: OrchestrationRun) -> None:
        """Update an orchestration run."""

        connection = self._database.connect()
        try:
            connection.execute(
                """
                UPDATE orchestration_runs
                SET request_text = ?,
                    requested_operation = ?,
                    selected_operation = ?,
                    inferred = ?,
                    routing_reason = ?,
                    workflow_name = ?,
                    request_metadata_json = ?,
                    validation_requested = ?,
                    validation_id = ?,
                    response_request_id = ?,
                    source_ids_json = ?,
                    confidence_score = ?,
                    status = ?,
                    error_type = ?,
                    error_message = ?,
                    created_at = ?,
                    updated_at = ?
                WHERE run_id = ?
                """,
                (*_run_params_without_id(run), run.run_id),
            )
            connection.commit()
        finally:
            connection.close()

    def get_run(self, run_id: str) -> OrchestrationRun | None:
        """Return a run by ID."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT *
                FROM orchestration_runs
                WHERE run_id = ?
                """,
                (run_id,),
            ).fetchone()
        finally:
            connection.close()
        return _run_from_row(row) if row is not None else None

    def list_runs(self) -> list[OrchestrationRun]:
        """Return all orchestration runs."""

        return self._list_runs_with_query(
            """
            SELECT *
            FROM orchestration_runs
            ORDER BY created_at, run_id
            """,
            (),
        )

    def count_runs(
        self,
        *,
        status: OrchestrationRunStatus | str | None = None,
        operation: str | None = None,
        start_at: str | None = None,
        end_at: str | None = None,
    ) -> int:
        """Count orchestration runs, optionally using the same filters as listing."""

        where, params = _build_run_filters(
            status=status,
            operation=operation,
            start_at=start_at,
            end_at=end_at,
        )
        connection = self._database.connect()
        try:
            row = connection.execute(
                f"SELECT count(*) AS count FROM orchestration_runs{where}",
                params,
            ).fetchone()
        finally:
            connection.close()
        return int(row["count"])

    def list_runs_paginated(
        self,
        limit: int,
        offset: int,
    ) -> list[OrchestrationRun]:
        """Return a page of orchestration runs."""

        return self._list_runs_filtered(limit=limit, offset=offset)

    def list_runs_by_status_paginated(
        self,
        status: OrchestrationRunStatus,
        limit: int,
        offset: int,
        *,
        start_at: str | None = None,
        end_at: str | None = None,
    ) -> list[OrchestrationRun]:
        """Return a page of runs filtered by status."""

        return self._list_runs_filtered(
            status=status,
            start_at=start_at,
            end_at=end_at,
            limit=limit,
            offset=offset,
        )

    def list_runs_by_operation_paginated(
        self,
        operation: str,
        limit: int,
        offset: int,
        *,
        start_at: str | None = None,
        end_at: str | None = None,
    ) -> list[OrchestrationRun]:
        """Return a page of runs filtered by selected operation."""

        return self._list_runs_filtered(
            operation=operation,
            start_at=start_at,
            end_at=end_at,
            limit=limit,
            offset=offset,
        )

    def list_runs_by_date_range(
        self,
        start_at: str | None,
        end_at: str | None,
        limit: int,
        offset: int,
    ) -> list[OrchestrationRun]:
        """Return a page of runs filtered by creation timestamp."""

        return self._list_runs_filtered(
            start_at=start_at,
            end_at=end_at,
            limit=limit,
            offset=offset,
        )

    def count_runs_older_than(
        self,
        cutoff_timestamp: str,
        statuses: list[OrchestrationRunStatus | str] | None = None,
    ) -> RunCleanupResult:
        """Return how many old runs and events match cleanup rules."""

        selected_statuses = _normalize_cleanup_statuses(statuses)
        run_ids = self._cleanup_run_ids(cutoff_timestamp, selected_statuses)
        event_count = self._count_events_for_runs(run_ids)
        return RunCleanupResult(
            cutoff_timestamp=cutoff_timestamp,
            statuses=[status.value for status in selected_statuses],
            dry_run=True,
            runs_matched=len(run_ids),
            runs_deleted=0,
            events_deleted=event_count,
        )

    def delete_runs_older_than(
        self,
        cutoff_timestamp: str,
        statuses: list[OrchestrationRunStatus | str] | None = None,
    ) -> RunCleanupResult:
        """Delete old orchestration runs and their events using explicit statuses."""

        selected_statuses = _normalize_cleanup_statuses(statuses)
        run_ids = self._cleanup_run_ids(cutoff_timestamp, selected_statuses)
        event_count = self._count_events_for_runs(run_ids)
        if not run_ids:
            return RunCleanupResult(
                cutoff_timestamp=cutoff_timestamp,
                statuses=[status.value for status in selected_statuses],
                dry_run=False,
                runs_matched=0,
                runs_deleted=0,
                events_deleted=0,
            )

        placeholders = ",".join("?" for _ in run_ids)
        connection = self._database.connect()
        try:
            connection.execute(
                f"DELETE FROM orchestration_events WHERE run_id IN ({placeholders})",
                tuple(run_ids),
            )
            connection.execute(
                f"DELETE FROM orchestration_runs WHERE run_id IN ({placeholders})",
                tuple(run_ids),
            )
            connection.commit()
        finally:
            connection.close()
        return RunCleanupResult(
            cutoff_timestamp=cutoff_timestamp,
            statuses=[status.value for status in selected_statuses],
            dry_run=False,
            runs_matched=len(run_ids),
            runs_deleted=len(run_ids),
            events_deleted=event_count,
        )

    def save_event(self, event: OrchestrationEvent) -> None:
        """Persist an orchestration event."""

        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT INTO orchestration_events (
                    event_id,
                    run_id,
                    event_type,
                    created_at,
                    sequence,
                    payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.run_id,
                    event.event_type,
                    event.created_at,
                    event.sequence,
                    json.dumps(event.payload, sort_keys=True),
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def get_events(self, run_id: str) -> list[OrchestrationEvent]:
        """Return ordered events for a run."""

        connection = self._database.connect()
        try:
            rows = connection.execute(
                """
                SELECT *
                FROM orchestration_events
                WHERE run_id = ?
                ORDER BY sequence, created_at, event_id
                """,
                (run_id,),
            ).fetchall()
        finally:
            connection.close()
        return [_event_from_row(row) for row in rows]

    def _list_runs_filtered(
        self,
        *,
        status: OrchestrationRunStatus | str | None = None,
        operation: str | None = None,
        start_at: str | None = None,
        end_at: str | None = None,
        limit: int,
        offset: int,
    ) -> list[OrchestrationRun]:
        where, params = _build_run_filters(
            status=status,
            operation=operation,
            start_at=start_at,
            end_at=end_at,
        )
        return self._list_runs_with_query(
            f"""
            SELECT *
            FROM orchestration_runs
            {where}
            ORDER BY created_at, run_id
            LIMIT ? OFFSET ?
            """,
            (*params, limit, offset),
        )

    def _cleanup_run_ids(
        self,
        cutoff_timestamp: str,
        statuses: list[OrchestrationRunStatus],
    ) -> list[str]:
        placeholders = ",".join("?" for _ in statuses)
        connection = self._database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT run_id
                FROM orchestration_runs
                WHERE created_at < ?
                  AND status IN ({placeholders})
                ORDER BY created_at, run_id
                """,
                (cutoff_timestamp, *(status.value for status in statuses)),
            ).fetchall()
        finally:
            connection.close()
        return [str(row["run_id"]) for row in rows]

    def _count_events_for_runs(self, run_ids: list[str]) -> int:
        if not run_ids:
            return 0
        placeholders = ",".join("?" for _ in run_ids)
        connection = self._database.connect()
        try:
            row = connection.execute(
                f"""
                SELECT count(*) AS count
                FROM orchestration_events
                WHERE run_id IN ({placeholders})
                """,
                tuple(run_ids),
            ).fetchone()
        finally:
            connection.close()
        return int(row["count"])

    def _list_runs_with_query(
        self,
        query: str,
        params: tuple[Any, ...],
    ) -> list[OrchestrationRun]:
        connection = self._database.connect()
        try:
            rows = connection.execute(query, params).fetchall()
        finally:
            connection.close()
        return [_run_from_row(row) for row in rows]


def orchestration_run_to_dict(run: OrchestrationRun) -> dict[str, Any]:
    """Convert an orchestration run into a JSON-friendly dictionary."""

    return {
        "run_id": run.run_id,
        "request_text": run.request_text,
        "requested_operation": run.requested_operation,
        "selected_operation": run.selected_operation,
        "inferred": run.inferred,
        "routing_reason": run.routing_reason,
        "workflow_name": run.workflow_name,
        "request_metadata": run.request_metadata,
        "validation_requested": run.validation_requested,
        "validation_id": run.validation_id,
        "response_request_id": run.response_request_id,
        "source_ids": list(run.source_ids),
        "confidence_score": run.confidence_score,
        "status": run.status.value,
        "error_type": run.error_type,
        "error_message": run.error_message,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
    }


def orchestration_event_to_dict(event: OrchestrationEvent) -> dict[str, Any]:
    """Convert an orchestration event into a JSON-friendly dictionary."""

    return {
        "event_id": event.event_id,
        "run_id": event.run_id,
        "event_type": event.event_type,
        "created_at": event.created_at,
        "sequence": event.sequence,
        "payload": event.payload,
    }


def run_cleanup_result_to_dict(result: RunCleanupResult) -> dict[str, Any]:
    """Convert a cleanup result into a JSON-friendly dictionary."""

    return {
        "cutoff_timestamp": result.cutoff_timestamp,
        "statuses": list(result.statuses),
        "dry_run": result.dry_run,
        "runs_matched": result.runs_matched,
        "runs_deleted": result.runs_deleted,
        "events_deleted": result.events_deleted,
    }


def _run_params(run: OrchestrationRun) -> tuple[Any, ...]:
    return (run.run_id, *_run_params_without_id(run))


def _run_params_without_id(run: OrchestrationRun) -> tuple[Any, ...]:
    return (
        run.request_text,
        run.requested_operation,
        run.selected_operation,
        _bool_to_int(run.inferred) if run.inferred is not None else None,
        run.routing_reason,
        run.workflow_name,
        json.dumps(run.request_metadata, sort_keys=True),
        _bool_to_int(run.validation_requested),
        run.validation_id,
        run.response_request_id,
        json.dumps(run.source_ids, sort_keys=True),
        run.confidence_score,
        run.status.value,
        run.error_type,
        run.error_message,
        run.created_at,
        run.updated_at,
    )


def _run_from_row(row: Any) -> OrchestrationRun:
    return OrchestrationRun(
        run_id=row["run_id"],
        request_text=row["request_text"],
        requested_operation=row["requested_operation"],
        selected_operation=row["selected_operation"],
        inferred=_int_to_bool(row["inferred"]),
        routing_reason=row["routing_reason"],
        workflow_name=row["workflow_name"],
        request_metadata=json.loads(row["request_metadata_json"]),
        validation_requested=bool(row["validation_requested"]),
        validation_id=row["validation_id"],
        response_request_id=row["response_request_id"],
        source_ids=json.loads(row["source_ids_json"]),
        confidence_score=row["confidence_score"],
        status=OrchestrationRunStatus(row["status"]),
        error_type=row["error_type"],
        error_message=row["error_message"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _event_from_row(row: Any) -> OrchestrationEvent:
    return OrchestrationEvent(
        event_id=row["event_id"],
        run_id=row["run_id"],
        event_type=row["event_type"],
        created_at=row["created_at"],
        sequence=row["sequence"],
        payload=json.loads(row["payload_json"]),
    )


def _build_run_filters(
    *,
    status: OrchestrationRunStatus | str | None = None,
    operation: str | None = None,
    start_at: str | None = None,
    end_at: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    filters: list[str] = []
    params: list[Any] = []
    if status is not None:
        filters.append("status = ?")
        params.append(
            status.value if isinstance(status, OrchestrationRunStatus) else status
        )
    if operation is not None:
        filters.append("selected_operation = ?")
        params.append(operation)
    if start_at is not None:
        filters.append("created_at >= ?")
        params.append(start_at)
    if end_at is not None:
        filters.append("created_at <= ?")
        params.append(end_at)
    if not filters:
        return "", ()
    return " WHERE " + " AND ".join(filters), tuple(params)


def _normalize_cleanup_statuses(
    statuses: list[OrchestrationRunStatus | str] | None,
) -> list[OrchestrationRunStatus]:
    raw_statuses = statuses or [
        OrchestrationRunStatus.COMPLETED,
        OrchestrationRunStatus.FAILED,
    ]
    normalized: list[OrchestrationRunStatus] = []
    for status in raw_statuses:
        parsed = (
            status
            if isinstance(status, OrchestrationRunStatus)
            else OrchestrationRunStatus(status)
        )
        if parsed == OrchestrationRunStatus.STARTED:
            raise ValueError("Cleanup cannot delete started orchestration runs.")
        if parsed not in normalized:
            normalized.append(parsed)
    return normalized


def _bool_to_int(value: bool) -> int:
    return 1 if value else 0


def _int_to_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)
