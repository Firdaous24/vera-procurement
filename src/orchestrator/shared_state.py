"""Shared state for the central EVA multi-agent orchestration layer."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class EVAWorkflowStage(str, Enum):
    """Canonical stages used by the central EVA orchestrator."""

    NEED_ANALYSIS = "need_analysis"
    KNOWLEDGE_RETRIEVAL = "knowledge_retrieval"
    SPECIFICATION_DRAFTING = "specification_drafting"
    TENDER_SUPPORT = "tender_support"
    MAILBOX_INTAKE = "mailbox_intake"
    SUPPLIER_RESPONSE_EXTRACTION = "supplier_response_extraction"
    SUPPLIER_EVALUATION = "supplier_evaluation"
    SUPPLIER_COMPARISON = "supplier_comparison"
    RECOMMENDATION = "recommendation"
    HUMAN_VALIDATION = "human_validation"
    COMPLETED = "completed"


class EVAWorkflowStatus(str, Enum):
    """Persisted workflow lifecycle status."""

    STARTED = "started"
    RUNNING = "running"
    AWAITING_TENDER_ASSIGNMENT = "awaiting_tender_assignment"
    AWAITING_EVALUATION_MATRIX = "awaiting_evaluation_matrix"
    AWAITING_SUPPLIER_VALIDATION = "awaiting_supplier_validation"
    AWAITING_AWARD_VALIDATION = "awaiting_award_validation"
    COMPLETED = "completed"
    BLOCKED = "blocked"
    FAILED = "failed"
    # The server stopped while a stage was running.
    INTERRUPTED = "interrupted"


@dataclass(frozen=True)
class EVASharedState:
    """Serializable shared workflow state carrying stable references only."""

    workflow_id: str
    procurement_project_id: str | None = None
    request_id: str | None = None
    need_profile_id: str | None = None
    requirements_id: str | None = None
    specification_document_id: str | None = None
    tender_reference: str | None = None
    tender_metadata: dict[str, Any] = field(default_factory=dict)
    gmail_processing_run_id: str | None = None
    supplier_response_ids: list[str] = field(default_factory=list)
    unresolved_supplier_response_ids: list[str] = field(default_factory=list)
    evaluation_ids: list[str] = field(default_factory=list)
    comparison_id: str | None = None
    recommendation_id: str | None = None
    human_validation_id: str | None = None
    human_validation_status: str | None = None
    current_stage: EVAWorkflowStage | None = None
    status: EVAWorkflowStatus = EVAWorkflowStatus.STARTED
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    audit_trace_ids: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True)
class EVAAgentExecutionEvent:
    """Append-only execution record for one central orchestrator agent/node."""

    event_id: str
    workflow_id: str
    agent_name: str
    stage: str
    status: str
    sequence: int
    started_at: str
    completed_at: str | None = None
    input_reference_ids: dict[str, Any] = field(default_factory=dict)
    output_reference_ids: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    human_action: dict[str, Any] | None = None


def eva_shared_state_to_dict(state: EVASharedState) -> dict[str, Any]:
    """Serialize shared state into a JSON-friendly dictionary."""

    data = asdict(state)
    data["current_stage"] = state.current_stage.value if state.current_stage else None
    data["status"] = state.status.value
    return data


def eva_agent_execution_event_to_dict(
    event: EVAAgentExecutionEvent,
) -> dict[str, Any]:
    """Serialize one agent execution event."""

    return asdict(event)
