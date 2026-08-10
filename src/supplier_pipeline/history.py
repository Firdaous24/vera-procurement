"""History and audit models for supplier pipeline executions."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class SupplierPipelineRunStatus(str, Enum):
    """Lifecycle states for a supplier pipeline run."""

    STARTED = "started"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True)
class SupplierPipelineEvent:
    """Ordered audit event for a supplier pipeline run."""

    event_id: str
    pipeline_run_id: str
    event_type: str
    created_at: str
    sequence: int
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SupplierPipelineRun:
    """Persisted summary of a supplier pipeline execution."""

    pipeline_run_id: str
    email_count: int
    procurement_email_count: int
    detected_submission_count: int
    ignored_email_count: int
    supplier_count: int
    best_supplier_name: str | None
    best_supplier_email: str | None
    tender_reference: str | None
    ranking_snapshot: dict[str, Any] | None
    award_recommendation_snapshot: dict[str, Any] | None
    validation_requested: bool
    validation_id: str | None
    status: SupplierPipelineRunStatus
    error_type: str | None
    error_message: str | None
    created_at: str
    updated_at: str
