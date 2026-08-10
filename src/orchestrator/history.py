"""History and audit models for EVA orchestration runs."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class OrchestrationRunStatus(str, Enum):
    """Lifecycle states for an orchestration run."""

    STARTED = "started"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True)
class OrchestrationEvent:
    """Ordered audit event for an orchestration run."""

    event_id: str
    run_id: str
    event_type: str
    created_at: str
    sequence: int
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OrchestrationRun:
    """Persisted summary of a unified EVA orchestration execution."""

    run_id: str
    request_text: str
    requested_operation: str | None
    selected_operation: str | None
    inferred: bool | None
    routing_reason: str | None
    workflow_name: str | None
    request_metadata: dict[str, Any]
    validation_requested: bool
    validation_id: str | None
    response_request_id: str | None
    source_ids: list[str]
    confidence_score: float | None
    status: OrchestrationRunStatus
    error_type: str | None
    error_message: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class RunCleanupResult:
    """Result of an explicit orchestration history cleanup request."""

    cutoff_timestamp: str
    statuses: list[str]
    dry_run: bool
    runs_matched: int
    runs_deleted: int
    events_deleted: int
