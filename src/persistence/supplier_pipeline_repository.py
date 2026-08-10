"""SQLite repository for supplier pipeline execution history."""

from __future__ import annotations

import json
from typing import Any

from src.supplier_pipeline import (
    SupplierPipelineEvent,
    SupplierPipelineRun,
    SupplierPipelineRunStatus,
)

from .database import EVADatabase


class SQLiteSupplierPipelineRepository:
    """Persist supplier pipeline runs and audit events in SQLite."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    def save_run(self, run: SupplierPipelineRun) -> None:
        """Insert a supplier pipeline run."""

        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT INTO supplier_pipeline_runs (
                    pipeline_run_id,
                    email_count,
                    procurement_email_count,
                    detected_submission_count,
                    ignored_email_count,
                    supplier_count,
                    best_supplier_name,
                    best_supplier_email,
                    tender_reference,
                    ranking_snapshot_json,
                    award_recommendation_snapshot_json,
                    validation_requested,
                    validation_id,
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

    def update_run(self, run: SupplierPipelineRun) -> None:
        """Update a supplier pipeline run."""

        connection = self._database.connect()
        try:
            connection.execute(
                """
                UPDATE supplier_pipeline_runs
                SET email_count = ?,
                    procurement_email_count = ?,
                    detected_submission_count = ?,
                    ignored_email_count = ?,
                    supplier_count = ?,
                    best_supplier_name = ?,
                    best_supplier_email = ?,
                    tender_reference = ?,
                    ranking_snapshot_json = ?,
                    award_recommendation_snapshot_json = ?,
                    validation_requested = ?,
                    validation_id = ?,
                    status = ?,
                    error_type = ?,
                    error_message = ?,
                    created_at = ?,
                    updated_at = ?
                WHERE pipeline_run_id = ?
                """,
                (*_run_params_without_id(run), run.pipeline_run_id),
            )
            connection.commit()
        finally:
            connection.close()

    def get_run(self, pipeline_run_id: str) -> SupplierPipelineRun | None:
        """Return a supplier pipeline run by ID."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT *
                FROM supplier_pipeline_runs
                WHERE pipeline_run_id = ?
                """,
                (pipeline_run_id,),
            ).fetchone()
        finally:
            connection.close()
        return _run_from_row(row) if row is not None else None

    def list_runs(self) -> list[SupplierPipelineRun]:
        """Return all supplier pipeline runs."""

        return self._list_runs_with_query(
            """
            SELECT *
            FROM supplier_pipeline_runs
            ORDER BY created_at, pipeline_run_id
            """,
            (),
        )

    def list_runs_paginated(
        self,
        limit: int,
        offset: int,
    ) -> list[SupplierPipelineRun]:
        """Return a page of supplier pipeline runs."""

        return self._list_runs_filtered(limit=limit, offset=offset)

    def count_runs(
        self,
        *,
        status: SupplierPipelineRunStatus | str | None = None,
        tender_reference: str | None = None,
    ) -> int:
        """Count supplier pipeline runs, optionally with filters."""

        where, params = _build_run_filters(
            status=status,
            tender_reference=tender_reference,
        )
        connection = self._database.connect()
        try:
            row = connection.execute(
                f"SELECT count(*) AS count FROM supplier_pipeline_runs{where}",
                params,
            ).fetchone()
        finally:
            connection.close()
        return int(row["count"])

    def count_distinct_tender_references(
        self,
        *,
        search: str | None = None,
        start_at: str | None = None,
        end_at: str | None = None,
    ) -> int:
        """Count distinct tender references known from pipeline runs."""

        where, params = _build_tender_reference_filters(
            search=search,
            start_at=start_at,
            end_at=end_at,
        )
        connection = self._database.connect()
        try:
            row = connection.execute(
                f"""
                SELECT count(*) AS count
                FROM (
                    SELECT tender_reference
                    FROM supplier_pipeline_runs
                    {where}
                    GROUP BY tender_reference
                )
                """,
                params,
            ).fetchone()
        finally:
            connection.close()
        return int(row["count"])

    def list_distinct_tender_references(
        self,
        limit: int,
        offset: int,
        *,
        search: str | None = None,
    ) -> list[str]:
        """Return distinct tender references ordered by latest update."""

        return self._list_distinct_tender_references(
            limit=limit,
            offset=offset,
            search=search,
        )

    def list_distinct_tender_references_by_date_range(
        self,
        start_at: str | None,
        end_at: str | None,
        limit: int,
        offset: int,
        *,
        search: str | None = None,
    ) -> list[str]:
        """Return distinct tender references with runs in a date range."""

        return self._list_distinct_tender_references(
            limit=limit,
            offset=offset,
            search=search,
            start_at=start_at,
            end_at=end_at,
        )

    def total_supplier_responses(self) -> int:
        """Return the total supplier response count across pipeline runs."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT coalesce(sum(supplier_count), 0) AS total
                FROM supplier_pipeline_runs
                """
            ).fetchone()
        finally:
            connection.close()
        return int(row["total"])

    def list_runs_by_status_paginated(
        self,
        status: SupplierPipelineRunStatus,
        limit: int,
        offset: int,
    ) -> list[SupplierPipelineRun]:
        """Return a page of supplier pipeline runs filtered by status."""

        return self._list_runs_filtered(status=status, limit=limit, offset=offset)

    def list_runs_by_tender_reference_paginated(
        self,
        tender_reference: str,
        limit: int,
        offset: int,
    ) -> list[SupplierPipelineRun]:
        """Return a page of supplier pipeline runs filtered by tender reference."""

        return self._list_runs_filtered(
            tender_reference=tender_reference,
            limit=limit,
            offset=offset,
        )

    def list_runs_by_tender_reference_newest(
        self,
        tender_reference: str,
    ) -> list[SupplierPipelineRun]:
        """Return supplier pipeline runs for a tender, newest first."""

        return self._list_runs_with_query(
            """
            SELECT *
            FROM supplier_pipeline_runs
            WHERE tender_reference = ?
            ORDER BY updated_at DESC, created_at DESC, pipeline_run_id DESC
            """,
            (tender_reference,),
        )

    def get_latest_run_by_tender_reference(
        self,
        tender_reference: str,
    ) -> SupplierPipelineRun | None:
        """Return the newest supplier pipeline run for a tender."""

        runs = self.list_runs_by_tender_reference_newest(tender_reference)
        return runs[0] if runs else None

    def _list_distinct_tender_references(
        self,
        *,
        limit: int,
        offset: int,
        search: str | None = None,
        start_at: str | None = None,
        end_at: str | None = None,
    ) -> list[str]:
        where, params = _build_tender_reference_filters(
            search=search,
            start_at=start_at,
            end_at=end_at,
        )
        connection = self._database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT tender_reference, max(updated_at) AS latest_updated_at
                FROM supplier_pipeline_runs
                {where}
                GROUP BY tender_reference
                ORDER BY latest_updated_at DESC, tender_reference
                LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
        finally:
            connection.close()
        return [str(row["tender_reference"]) for row in rows]

    def save_event(self, event: SupplierPipelineEvent) -> None:
        """Persist a supplier pipeline audit event."""

        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT INTO supplier_pipeline_events (
                    event_id,
                    pipeline_run_id,
                    event_type,
                    created_at,
                    sequence,
                    payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.pipeline_run_id,
                    event.event_type,
                    event.created_at,
                    event.sequence,
                    json.dumps(event.payload, sort_keys=True),
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def get_events(self, pipeline_run_id: str) -> list[SupplierPipelineEvent]:
        """Return ordered audit events for a supplier pipeline run."""

        connection = self._database.connect()
        try:
            rows = connection.execute(
                """
                SELECT *
                FROM supplier_pipeline_events
                WHERE pipeline_run_id = ?
                ORDER BY sequence, created_at, event_id
                """,
                (pipeline_run_id,),
            ).fetchall()
        finally:
            connection.close()
        return [_event_from_row(row) for row in rows]

    def _list_runs_filtered(
        self,
        *,
        status: SupplierPipelineRunStatus | str | None = None,
        tender_reference: str | None = None,
        limit: int,
        offset: int,
    ) -> list[SupplierPipelineRun]:
        where, params = _build_run_filters(
            status=status,
            tender_reference=tender_reference,
        )
        return self._list_runs_with_query(
            f"""
            SELECT *
            FROM supplier_pipeline_runs
            {where}
            ORDER BY created_at, pipeline_run_id
            LIMIT ? OFFSET ?
            """,
            (*params, limit, offset),
        )

    def _list_runs_with_query(
        self,
        query: str,
        params: tuple[Any, ...],
    ) -> list[SupplierPipelineRun]:
        connection = self._database.connect()
        try:
            rows = connection.execute(query, params).fetchall()
        finally:
            connection.close()
        return [_run_from_row(row) for row in rows]


def supplier_pipeline_run_to_dict(run: SupplierPipelineRun) -> dict[str, Any]:
    """Convert a supplier pipeline run into a JSON-friendly dictionary."""

    return {
        "pipeline_run_id": run.pipeline_run_id,
        "email_count": run.email_count,
        "procurement_email_count": run.procurement_email_count,
        "detected_submission_count": run.detected_submission_count,
        "ignored_email_count": run.ignored_email_count,
        "supplier_count": run.supplier_count,
        "best_supplier_name": run.best_supplier_name,
        "best_supplier_email": run.best_supplier_email,
        "tender_reference": run.tender_reference,
        "ranking_snapshot": run.ranking_snapshot,
        "award_recommendation_snapshot": run.award_recommendation_snapshot,
        "validation_requested": run.validation_requested,
        "validation_id": run.validation_id,
        "status": run.status.value,
        "error_type": run.error_type,
        "error_message": run.error_message,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
    }


def supplier_pipeline_event_to_dict(
    event: SupplierPipelineEvent,
) -> dict[str, Any]:
    """Convert a supplier pipeline event into a JSON-friendly dictionary."""

    return {
        "event_id": event.event_id,
        "pipeline_run_id": event.pipeline_run_id,
        "event_type": event.event_type,
        "created_at": event.created_at,
        "sequence": event.sequence,
        "payload": event.payload,
    }


def _run_params(run: SupplierPipelineRun) -> tuple[Any, ...]:
    return (run.pipeline_run_id, *_run_params_without_id(run))


def _run_params_without_id(run: SupplierPipelineRun) -> tuple[Any, ...]:
    return (
        run.email_count,
        run.procurement_email_count,
        run.detected_submission_count,
        run.ignored_email_count,
        run.supplier_count,
        run.best_supplier_name,
        run.best_supplier_email,
        run.tender_reference,
        _json_or_none(run.ranking_snapshot),
        _json_or_none(run.award_recommendation_snapshot),
        _bool_to_int(run.validation_requested),
        run.validation_id,
        run.status.value,
        run.error_type,
        run.error_message,
        run.created_at,
        run.updated_at,
    )


def _run_from_row(row: Any) -> SupplierPipelineRun:
    return SupplierPipelineRun(
        pipeline_run_id=row["pipeline_run_id"],
        email_count=row["email_count"],
        procurement_email_count=row["procurement_email_count"],
        detected_submission_count=row["detected_submission_count"],
        ignored_email_count=row["ignored_email_count"],
        supplier_count=row["supplier_count"],
        best_supplier_name=row["best_supplier_name"],
        best_supplier_email=row["best_supplier_email"],
        tender_reference=row["tender_reference"],
        ranking_snapshot=_json_loads_or_none(row["ranking_snapshot_json"]),
        award_recommendation_snapshot=_json_loads_or_none(
            row["award_recommendation_snapshot_json"]
        ),
        validation_requested=bool(row["validation_requested"]),
        validation_id=row["validation_id"],
        status=SupplierPipelineRunStatus(row["status"]),
        error_type=row["error_type"],
        error_message=row["error_message"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _event_from_row(row: Any) -> SupplierPipelineEvent:
    return SupplierPipelineEvent(
        event_id=row["event_id"],
        pipeline_run_id=row["pipeline_run_id"],
        event_type=row["event_type"],
        created_at=row["created_at"],
        sequence=row["sequence"],
        payload=json.loads(row["payload_json"]),
    )


def _build_run_filters(
    *,
    status: SupplierPipelineRunStatus | str | None = None,
    tender_reference: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    filters: list[str] = []
    params: list[Any] = []
    if status is not None:
        filters.append("status = ?")
        params.append(
            status.value if isinstance(status, SupplierPipelineRunStatus) else status
        )
    if tender_reference is not None:
        filters.append("tender_reference = ?")
        params.append(tender_reference)
    if not filters:
        return "", ()
    return " WHERE " + " AND ".join(filters), tuple(params)


def _build_tender_reference_filters(
    *,
    search: str | None = None,
    start_at: str | None = None,
    end_at: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    filters = ["tender_reference IS NOT NULL", "trim(tender_reference) != ''"]
    params: list[Any] = []
    if search:
        filters.append("lower(tender_reference) LIKE ?")
        params.append(f"%{search.strip().lower()}%")
    if start_at is not None:
        filters.append("updated_at >= ?")
        params.append(start_at)
    if end_at is not None:
        filters.append("updated_at <= ?")
        params.append(end_at)
    return " WHERE " + " AND ".join(filters), tuple(params)


def _json_or_none(value: dict[str, Any] | None) -> str | None:
    if value is None:
        return None
    return json.dumps(value, sort_keys=True)


def _json_loads_or_none(value: str | None) -> dict[str, Any] | None:
    if value is None:
        return None
    return json.loads(value)


def _bool_to_int(value: bool) -> int:
    return 1 if value else 0
