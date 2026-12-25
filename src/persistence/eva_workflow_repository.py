"""SQLite repository for central EVA shared-state workflows."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

from src.orchestrator import (
    EVAAgentExecutionEvent,
    EVASharedState,
    EVAWorkflowStage,
    EVAWorkflowStatus,
)

from .database import EVADatabase


class SQLiteEVAWorkflowRepository:
    """Persist central EVA shared state and immutable node execution events."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    def save_state(self, state: EVASharedState) -> EVASharedState:
        """Insert or update shared state while preserving the original creation time."""

        existing = self.get_state(state.workflow_id)
        canonical = state
        if existing is not None:
            canonical = replace(state, created_at=existing.created_at)
        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT INTO eva_workflow_states (
                    workflow_id,
                    status,
                    current_stage,
                    state_json,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(workflow_id) DO UPDATE SET
                    status = excluded.status,
                    current_stage = excluded.current_stage,
                    state_json = excluded.state_json,
                    updated_at = excluded.updated_at
                """,
                (
                    canonical.workflow_id,
                    canonical.status.value,
                    canonical.current_stage.value if canonical.current_stage else None,
                    json.dumps(_state_to_data(canonical), sort_keys=True),
                    canonical.created_at,
                    canonical.updated_at,
                ),
            )
            connection.commit()
        finally:
            connection.close()
        return canonical

    def get_state(self, workflow_id: str) -> EVASharedState | None:
        """Return one workflow shared state."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT *
                FROM eva_workflow_states
                WHERE workflow_id = ?
                """,
                (workflow_id,),
            ).fetchone()
        finally:
            connection.close()
        return _state_from_row(row) if row is not None else None

    def list_unfinished(self) -> list[EVASharedState]:
        """Return the states whose status says that a stage is running."""

        return self._list("WHERE status IN ('started', 'running')", ())

    def list_states(
        self, *, limit: int = 50, offset: int = 0, status: str | None = None
    ) -> list[EVASharedState]:
        """Return persisted states ordered newest first."""

        return self._list(
            "WHERE (? IS NULL OR status = ?) ORDER BY updated_at DESC, workflow_id LIMIT ? OFFSET ?",
            (status, status, limit, offset),
        )

    def _list(self, clause: str, parameters: tuple[Any, ...]) -> list[EVASharedState]:
        connection = self._database.connect()
        try:
            rows = connection.execute(
                f"SELECT * FROM eva_workflow_states {clause}",
                parameters,
            ).fetchall()
        finally:
            connection.close()
        return [_state_from_row(row) for row in rows]

    def save_event(self, event: EVAAgentExecutionEvent) -> None:
        """Persist one immutable execution event."""

        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT OR IGNORE INTO eva_workflow_events (
                    event_id,
                    workflow_id,
                    agent_name,
                    stage,
                    status,
                    sequence,
                    started_at,
                    completed_at,
                    input_reference_ids_json,
                    output_reference_ids_json,
                    warnings_json,
                    errors_json,
                    human_action_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.workflow_id,
                    event.agent_name,
                    event.stage,
                    event.status,
                    event.sequence,
                    event.started_at,
                    event.completed_at,
                    json.dumps(event.input_reference_ids, sort_keys=True),
                    json.dumps(event.output_reference_ids, sort_keys=True),
                    json.dumps(event.warnings, sort_keys=True),
                    json.dumps(event.errors, sort_keys=True),
                    json.dumps(event.human_action, sort_keys=True),
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def get_events(self, workflow_id: str) -> list[EVAAgentExecutionEvent]:
        """Return ordered execution events for a workflow."""

        connection = self._database.connect()
        try:
            rows = connection.execute(
                """
                SELECT *
                FROM eva_workflow_events
                WHERE workflow_id = ?
                ORDER BY sequence ASC, started_at ASC, event_id ASC
                """,
                (workflow_id,),
            ).fetchall()
        finally:
            connection.close()
        return [_event_from_row(row) for row in rows]

    def next_sequence(self, workflow_id: str) -> int:
        """Return the next event sequence for the workflow."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT coalesce(max(sequence), 0) + 1 AS next_sequence
                FROM eva_workflow_events
                WHERE workflow_id = ?
                """,
                (workflow_id,),
            ).fetchone()
        finally:
            connection.close()
        return int(row["next_sequence"])


def eva_workflow_state_to_dict(state: EVASharedState) -> dict[str, Any]:
    """Convert a workflow state to a JSON-friendly dictionary."""

    return _state_to_data(state)


def eva_workflow_event_to_dict(event: EVAAgentExecutionEvent) -> dict[str, Any]:
    """Convert a workflow event to a JSON-friendly dictionary."""

    return {
        "event_id": event.event_id,
        "workflow_id": event.workflow_id,
        "agent_name": event.agent_name,
        "stage": event.stage,
        "status": event.status,
        "sequence": event.sequence,
        "started_at": event.started_at,
        "completed_at": event.completed_at,
        "input_reference_ids": dict(event.input_reference_ids),
        "output_reference_ids": dict(event.output_reference_ids),
        "warnings": list(event.warnings),
        "errors": list(event.errors),
        "human_action": event.human_action,
    }


def _state_to_data(state: EVASharedState) -> dict[str, Any]:
    return {
        "workflow_id": state.workflow_id,
        "procurement_project_id": state.procurement_project_id,
        "request_id": state.request_id,
        "need_profile_id": state.need_profile_id,
        "requirements_id": state.requirements_id,
        "specification_document_id": state.specification_document_id,
        "tender_reference": state.tender_reference,
        "tender_metadata": dict(state.tender_metadata),
        "gmail_processing_run_id": state.gmail_processing_run_id,
        "supplier_response_ids": list(state.supplier_response_ids),
        "unresolved_supplier_response_ids": list(state.unresolved_supplier_response_ids),
        "evaluation_ids": list(state.evaluation_ids),
        "comparison_id": state.comparison_id,
        "recommendation_id": state.recommendation_id,
        "human_validation_id": state.human_validation_id,
        "human_validation_status": state.human_validation_status,
        "current_stage": state.current_stage.value if state.current_stage else None,
        "status": state.status.value,
        "warnings": list(state.warnings),
        "errors": list(state.errors),
        "audit_trace_ids": list(state.audit_trace_ids),
        "metadata": dict(state.metadata),
        "created_at": state.created_at,
        "updated_at": state.updated_at,
    }


def _state_from_row(row: Any) -> EVASharedState:
    data = json.loads(row["state_json"])
    return EVASharedState(
        workflow_id=data["workflow_id"],
        procurement_project_id=data.get("procurement_project_id"),
        request_id=data.get("request_id"),
        need_profile_id=data.get("need_profile_id"),
        requirements_id=data.get("requirements_id"),
        specification_document_id=data.get("specification_document_id"),
        tender_reference=data.get("tender_reference"),
        tender_metadata=dict(data.get("tender_metadata", {})),
        gmail_processing_run_id=data.get("gmail_processing_run_id"),
        supplier_response_ids=list(data.get("supplier_response_ids", [])),
        unresolved_supplier_response_ids=list(data.get("unresolved_supplier_response_ids", [])),
        evaluation_ids=list(data.get("evaluation_ids", [])),
        comparison_id=data.get("comparison_id"),
        recommendation_id=data.get("recommendation_id"),
        human_validation_id=data.get("human_validation_id"),
        human_validation_status=data.get("human_validation_status"),
        current_stage=(
            EVAWorkflowStage(data["current_stage"])
            if data.get("current_stage")
            else None
        ),
        status=EVAWorkflowStatus(data.get("status", row["status"])),
        warnings=list(data.get("warnings", [])),
        errors=list(data.get("errors", [])),
        audit_trace_ids=list(data.get("audit_trace_ids", [])),
        metadata=dict(data.get("metadata", {})),
        created_at=data.get("created_at") or row["created_at"],
        updated_at=data.get("updated_at") or row["updated_at"],
    )


def _event_from_row(row: Any) -> EVAAgentExecutionEvent:
    return EVAAgentExecutionEvent(
        event_id=row["event_id"],
        workflow_id=row["workflow_id"],
        agent_name=row["agent_name"],
        stage=row["stage"],
        status=row["status"],
        sequence=int(row["sequence"]),
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        input_reference_ids=json.loads(row["input_reference_ids_json"]),
        output_reference_ids=json.loads(row["output_reference_ids_json"]),
        warnings=list(json.loads(row["warnings_json"])),
        errors=list(json.loads(row["errors_json"])),
        human_action=json.loads(row["human_action_json"]),
    )
