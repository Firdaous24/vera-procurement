"""SQLite repository for Gmail inbox processing runs."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from src.integrations.gmail import (
    GmailInboxProcessingMessageResult,
    GmailInboxProcessingRun,
    GmailInboxProcessingStage,
    GmailInboxProcessingTenderResult,
    gmail_inbox_processing_message_to_dict,
    gmail_inbox_processing_run_to_dict,
    gmail_inbox_processing_stage_to_dict,
)
from src.persistence.database import EVADatabase


class SQLiteGmailInboxProcessingRepository:
    """Persist Gmail inbox processing runs, messages, and stages."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def save_run(self, run: GmailInboxProcessingRun) -> GmailInboxProcessingRun:
        """Insert or update one processing run."""

        now = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            existing = connection.execute(
                """
                SELECT created_at
                FROM gmail_inbox_processing_runs
                WHERE processing_run_id = ?
                """,
                (run.processing_run_id,),
            ).fetchone()
            created_at = existing["created_at"] if existing else run.created_at
            canonical = replace(run, created_at=created_at, updated_at=now)
            payload = gmail_inbox_processing_run_to_dict(canonical)
            connection.execute(
                """
                INSERT INTO gmail_inbox_processing_runs (
                    processing_run_id,
                    request_json,
                    processing_status,
                    requested_message_count,
                    discovered_message_count,
                    processed_message_count,
                    skipped_message_count,
                    failed_message_count,
                    dry_run,
                    result_json,
                    started_at,
                    completed_at,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(processing_run_id) DO UPDATE SET
                    request_json = excluded.request_json,
                    processing_status = excluded.processing_status,
                    requested_message_count = excluded.requested_message_count,
                    discovered_message_count = excluded.discovered_message_count,
                    processed_message_count = excluded.processed_message_count,
                    skipped_message_count = excluded.skipped_message_count,
                    failed_message_count = excluded.failed_message_count,
                    dry_run = excluded.dry_run,
                    result_json = excluded.result_json,
                    started_at = excluded.started_at,
                    completed_at = excluded.completed_at,
                    updated_at = excluded.updated_at
                """,
                (
                    canonical.processing_run_id,
                    json.dumps(canonical.request, sort_keys=True),
                    canonical.processing_status,
                    canonical.requested_message_count,
                    canonical.discovered_message_count,
                    canonical.processed_message_count,
                    canonical.skipped_message_count,
                    canonical.failed_message_count,
                    int(canonical.dry_run),
                    json.dumps(payload, sort_keys=True),
                    canonical.started_at,
                    canonical.completed_at,
                    canonical.created_at,
                    canonical.updated_at,
                ),
            )
        persisted = self.get_run(run.processing_run_id)
        if persisted is None:
            raise RuntimeError("Persisted Gmail inbox processing run could not be reloaded.")
        return persisted

    def get_run(self, processing_run_id: str) -> GmailInboxProcessingRun | None:
        """Return one run by ID."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT result_json
                FROM gmail_inbox_processing_runs
                WHERE processing_run_id = ?
                """,
                (processing_run_id,),
            ).fetchone()
        return _row_to_run(row)

    def list_runs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        processing_status: str | None = None,
        tender_reference: str | None = None,
    ) -> list[GmailInboxProcessingRun]:
        """List runs with optional filters."""

        where, params = _run_filters(
            processing_status=processing_status,
            tender_reference=tender_reference,
        )
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT result_json
                FROM gmail_inbox_processing_runs
                {where}
                ORDER BY updated_at DESC, processing_run_id DESC
                LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
        return [run for run in (_row_to_run(row) for row in rows) if run is not None]

    def count_runs(
        self,
        *,
        processing_status: str | None = None,
        tender_reference: str | None = None,
    ) -> int:
        """Count runs with optional filters."""

        where, params = _run_filters(
            processing_status=processing_status,
            tender_reference=tender_reference,
        )
        with self.database.connect() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) AS count FROM gmail_inbox_processing_runs {where}",
                tuple(params),
            ).fetchone()
        return int(row["count"])

    def save_message(
        self,
        message: GmailInboxProcessingMessageResult,
    ) -> GmailInboxProcessingMessageResult:
        """Insert or update one message result."""

        now = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            existing = connection.execute(
                """
                SELECT created_at
                FROM gmail_inbox_processing_messages
                WHERE processing_message_id = ?
                """,
                (message.processing_message_id,),
            ).fetchone()
            created_at = existing["created_at"] if existing else message.created_at
            canonical = replace(message, created_at=created_at, updated_at=now)
            payload = gmail_inbox_processing_message_to_dict(canonical)
            connection.execute(
                """
                INSERT INTO gmail_inbox_processing_messages (
                    processing_message_id,
                    processing_run_id,
                    processing_identity,
                    message_id,
                    processing_status,
                    response_id,
                    evaluation_id,
                    tender_reference,
                    safe_error,
                    result_json,
                    started_at,
                    completed_at,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(processing_message_id) DO UPDATE SET
                    processing_run_id = excluded.processing_run_id,
                    processing_identity = excluded.processing_identity,
                    message_id = excluded.message_id,
                    processing_status = excluded.processing_status,
                    response_id = excluded.response_id,
                    evaluation_id = excluded.evaluation_id,
                    tender_reference = excluded.tender_reference,
                    safe_error = excluded.safe_error,
                    result_json = excluded.result_json,
                    started_at = excluded.started_at,
                    completed_at = excluded.completed_at,
                    updated_at = excluded.updated_at
                """,
                (
                    canonical.processing_message_id,
                    canonical.processing_run_id,
                    canonical.processing_identity,
                    canonical.message_id,
                    canonical.processing_status,
                    canonical.response_id,
                    canonical.evaluation_id,
                    canonical.tender_reference,
                    canonical.safe_error,
                    json.dumps(payload, sort_keys=True),
                    canonical.started_at,
                    canonical.completed_at,
                    canonical.created_at,
                    canonical.updated_at,
                ),
            )
        persisted = self.get_message(message.processing_message_id)
        if persisted is None:
            raise RuntimeError("Persisted Gmail inbox processing message could not be reloaded.")
        return persisted

    def get_message(
        self,
        processing_message_id: str,
    ) -> GmailInboxProcessingMessageResult | None:
        """Return one message result by processing ID."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT result_json
                FROM gmail_inbox_processing_messages
                WHERE processing_message_id = ?
                """,
                (processing_message_id,),
            ).fetchone()
        return _row_to_message(row)

    def get_latest_message_by_identity(
        self,
        processing_identity: str,
    ) -> GmailInboxProcessingMessageResult | None:
        """Return latest message result for a deterministic identity."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT result_json
                FROM gmail_inbox_processing_messages
                WHERE processing_identity = ?
                ORDER BY updated_at DESC, processing_message_id DESC
                LIMIT 1
                """,
                (processing_identity,),
            ).fetchone()
        return _row_to_message(row)

    def list_messages_by_message_id(
        self,
        message_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[GmailInboxProcessingMessageResult]:
        """List processing history for a Gmail message ID."""

        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT result_json
                FROM gmail_inbox_processing_messages
                WHERE message_id = ?
                ORDER BY updated_at DESC, processing_message_id DESC
                LIMIT ? OFFSET ?
                """,
                (message_id, limit, offset),
            ).fetchall()
        return [
            message
            for message in (_row_to_message(row) for row in rows)
            if message is not None
        ]

    def count_messages_by_message_id(self, message_id: str) -> int:
        """Count processing history records for a Gmail message ID."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM gmail_inbox_processing_messages
                WHERE message_id = ?
                """,
                (message_id,),
            ).fetchone()
        return int(row["count"])

    def save_stage(self, stage: GmailInboxProcessingStage) -> GmailInboxProcessingStage:
        """Insert one immutable stage record."""

        with self.database.connect() as connection:
            payload = gmail_inbox_processing_stage_to_dict(stage)
            connection.execute(
                """
                INSERT INTO gmail_inbox_processing_stages (
                    processing_stage_id,
                    processing_message_id,
                    stage_name,
                    stage_status,
                    warning_count,
                    safe_error,
                    started_at,
                    completed_at,
                    stage_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stage.processing_stage_id,
                    stage.processing_message_id,
                    stage.stage_name,
                    stage.stage_status,
                    stage.warning_count,
                    stage.safe_error,
                    stage.started_at,
                    stage.completed_at,
                    json.dumps(payload, sort_keys=True),
                ),
            )
        return stage

    def list_stages_for_message(
        self,
        processing_message_id: str,
    ) -> list[GmailInboxProcessingStage]:
        """List stages for a processing message in deterministic order."""

        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT stage_json
                FROM gmail_inbox_processing_stages
                WHERE processing_message_id = ?
                ORDER BY started_at ASC, processing_stage_id ASC
                """,
                (processing_message_id,),
            ).fetchall()
        return [stage for stage in (_row_to_stage(row) for row in rows) if stage is not None]


def _run_filters(
    *,
    processing_status: str | None,
    tender_reference: str | None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if processing_status:
        clauses.append("processing_status = ?")
        params.append(processing_status)
    if tender_reference:
        clauses.append(
            """
            EXISTS (
                SELECT 1
                FROM gmail_inbox_processing_messages m
                WHERE m.processing_run_id = gmail_inbox_processing_runs.processing_run_id
                  AND m.tender_reference = ?
            )
            """
        )
        params.append(tender_reference)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


def _row_to_run(row: Any) -> GmailInboxProcessingRun | None:
    if row is None:
        return None
    data = json.loads(row["result_json"])
    return GmailInboxProcessingRun(
        processing_run_id=data["processing_run_id"],
        request=dict(data["request"]),
        processing_status=data["processing_status"],
        requested_message_count=data["requested_message_count"],
        discovered_message_count=data["discovered_message_count"],
        processed_message_count=data["processed_message_count"],
        skipped_message_count=data["skipped_message_count"],
        failed_message_count=data["failed_message_count"],
        dry_run=data["dry_run"],
        message_results=[_message_from_dict(item) for item in data["message_results"]],
        tender_results=[_tender_from_dict(item) for item in data["tender_results"]],
        run_warnings=list(data["run_warnings"]),
        started_at=data["started_at"],
        completed_at=data["completed_at"],
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )


def _row_to_message(row: Any) -> GmailInboxProcessingMessageResult | None:
    if row is None:
        return None
    return _message_from_dict(json.loads(row["result_json"]))


def _row_to_stage(row: Any) -> GmailInboxProcessingStage | None:
    if row is None:
        return None
    data = json.loads(row["stage_json"])
    return GmailInboxProcessingStage(
        processing_stage_id=data["processing_stage_id"],
        processing_message_id=data["processing_message_id"],
        stage_name=data["stage_name"],
        stage_status=data["stage_status"],
        warning_count=data["warning_count"],
        safe_error=data["safe_error"],
        started_at=data["started_at"],
        completed_at=data["completed_at"],
    )


def _message_from_dict(data: dict[str, Any]) -> GmailInboxProcessingMessageResult:
    return GmailInboxProcessingMessageResult(
        processing_message_id=data["processing_message_id"],
        processing_run_id=data["processing_run_id"],
        processing_identity=data.get("processing_identity", ""),
        message_id=data["message_id"],
        processing_status=data["processing_status"],
        completed_stages=list(data["completed_stages"]),
        skipped_stages=list(data["skipped_stages"]),
        failed_stage=data["failed_stage"],
        response_id=data["response_id"],
        evaluation_id=data["evaluation_id"],
        tender_reference=data["tender_reference"],
        warnings=list(data["warnings"]),
        safe_error=data["safe_error"],
        started_at=data["started_at"],
        completed_at=data["completed_at"],
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )


def _tender_from_dict(data: dict[str, Any]) -> GmailInboxProcessingTenderResult:
    return GmailInboxProcessingTenderResult(
        tender_reference=data["tender_reference"],
        evaluation_ids=list(data["evaluation_ids"]),
        comparison_id=data["comparison_id"],
        recommendation_id=data["recommendation_id"],
        recommendation_status=data["recommendation_status"],
        warnings=list(data["warnings"]),
        safe_error=data["safe_error"],
    )
