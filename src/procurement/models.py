"""Typed procurement session models for backend-owned discovery workflows."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class ProcurementSessionStatus(str, Enum):
    ACTIVE = "active"
    REVIEW_READY = "review_ready"
    GENERATION_READY = "generation_ready"
    GENERATED = "generated"
    BLOCKED = "blocked"
    FAILED = "failed"


class ProcurementReviewStatus(str, Enum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    PASSED = "passed"


class ProcurementRequirementStatus(str, Enum):
    DRAFT = "draft"
    CONFIRMED = "confirmed"
    MODIFIED = "modified"
    SUPERSEDED = "superseded"
    REJECTED = "rejected"


class ProcurementRiskStatus(str, Enum):
    IDENTIFIED = "identified"
    ACCEPTED = "accepted"
    MITIGATED = "mitigated"
    CLOSED = "closed"
    SUPERSEDED = "superseded"


class ValidationCheckpointStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    NOT_REQUIRED = "not_required"


class ProcurementAnswer(BaseModel):
    value: str = ""
    skipped: bool = False
    # Typed value behind the text (amount, date, quantities per site...).
    data: dict[str, Any] | None = None


class ProcurementEvidence(BaseModel):
    evidence_id: str
    session_id: str
    source_id: str
    source_type: str
    source_title: str
    retrieval_score: float = Field(default=0.0, ge=0, le=1)
    evidence_summary: str
    agent_name: str
    generated_at: str
    confidence: float = Field(default=0.0, ge=0, le=1)
    related_object_type: str
    related_object_id: str


class ProcurementRequirement(BaseModel):
    requirement_id: str
    session_id: str
    title: str
    statement: str
    category: str
    priority: Literal["critical", "high", "medium", "low"] = "high"
    mandatory: bool = True
    status: ProcurementRequirementStatus = ProcurementRequirementStatus.DRAFT
    source_question_ids: list[str] = Field(default_factory=list)
    evidence_source_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.75, ge=0, le=1)
    revision: int = 1
    created_by_agent: str = "requirement_writer"
    created_at: str
    updated_at: str


class ProcurementRisk(BaseModel):
    risk_id: str
    session_id: str
    category: str
    title: str
    description: str
    cause: str
    consequence: str
    probability: Literal["low", "medium", "high"] = "medium"
    impact: Literal["low", "medium", "high"] = "medium"
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    mitigation: str
    owner: str = "Procurement team"
    status: ProcurementRiskStatus = ProcurementRiskStatus.IDENTIFIED
    source_question_ids: list[str] = Field(default_factory=list)
    evidence_source_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.75, ge=0, le=1)
    revision: int = 1
    created_at: str
    updated_at: str


class ProcurementAssumption(BaseModel):
    assumption_id: str
    statement: str
    validation_needed: bool = True
    confidence: float = Field(default=0.7, ge=0, le=1)


class ProcurementClause(BaseModel):
    clause_id: str
    clause: str
    rationale: str
    category: str = "administrative"
    confidence: float = Field(default=0.75, ge=0, le=1)
    evidence_source_ids: list[str] = Field(default_factory=list)


class ProcurementContradiction(BaseModel):
    contradiction_id: str
    title: str
    description: str
    severity: Literal["low", "medium", "high"] = "medium"
    related_question_ids: list[str] = Field(default_factory=list)


class QualityScore(BaseModel):
    section_id: str
    label: str
    score: int = Field(ge=0, le=100)
    missing: list[str] = Field(default_factory=list)


class GenerationBlocker(BaseModel):
    code: str
    message: str
    related_question_id: str | None = None


class GenerationGate(BaseModel):
    generation_allowed: bool
    blocking_reasons: list[GenerationBlocker] = Field(default_factory=list)


class ValidationCheckpoint(BaseModel):
    checkpoint_id: str
    status: ValidationCheckpointStatus = ValidationCheckpointStatus.PENDING
    blocking: bool = True
    confirmed_by: str | None = None
    confirmed_at: str | None = None
    revision: int | None = None
    comments: str = ""


class ProcurementSession(BaseModel):
    session_id: str
    user_id: str = "local_user"
    tender_reference: str
    status: ProcurementSessionStatus = ProcurementSessionStatus.ACTIVE
    current_stage: str = "not_started"
    procurement_category: str = "unknown"
    procurement_complexity: Literal["low", "medium", "high"] = "medium"
    answered_questions: dict[str, ProcurementAnswer] = Field(default_factory=dict)
    skipped_questions: list[str] = Field(default_factory=list)
    question_queue: list[str] = Field(default_factory=list)
    business_context: str = ""
    current_situation: str = ""
    scope: str = ""
    functional_requirements: str = ""
    technical_requirements: str = ""
    security_requirements: str = ""
    operational_requirements: str = ""
    commercial_requirements: str = ""
    execution_plan: str = ""
    supplier_evaluation: str = ""
    requirements: list[ProcurementRequirement] = Field(default_factory=list)
    risks: list[ProcurementRisk] = Field(default_factory=list)
    assumptions: list[ProcurementAssumption] = Field(default_factory=list)
    clauses: list[ProcurementClause] = Field(default_factory=list)
    contradictions: list[ProcurementContradiction] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    evidence: list[ProcurementEvidence] = Field(default_factory=list)
    quality_scores: list[QualityScore] = Field(default_factory=list)
    readiness: int = Field(default=0, ge=0, le=100)
    review_status: ProcurementReviewStatus = ProcurementReviewStatus.NOT_STARTED
    generation_allowed: bool = False
    generation_gate: GenerationGate = Field(
        default_factory=lambda: GenerationGate(generation_allowed=False)
    )
    validation_checkpoints: list[ValidationCheckpoint] = Field(default_factory=list)
    revision_number: int = 1
    created_at: str
    updated_at: str
    created_by: str | None = None
    last_modified_by: str | None = None
    last_agent_outputs: dict[str, Any] = Field(default_factory=dict)


class ProcurementAuditEvent(BaseModel):
    event_id: str
    session_id: str
    event_type: str
    actor: str | None = None
    timestamp: str
    revision: int
    summary: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    sequence: int


class ProcurementTimeline(BaseModel):
    session_id: str
    events: list[ProcurementAuditEvent]


class ProcurementSessionCreate(BaseModel):
    user_id: str | None = None
    tender_reference: str | None = None
    created_by: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = None


class ProcurementAnswerInput(BaseModel):
    question_id: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_]+$")
    answer: str = Field(default="", max_length=20_000)
    skipped: bool = False
    data: dict[str, Any] | None = None


class ProcurementAnswersUpdate(BaseModel):
    """Several answers saved together: either all of them are stored, or none."""

    expected_revision: int
    answers: list[ProcurementAnswerInput] = Field(min_length=1, max_length=100)
    idempotency_key: str | None = None
    user_id: str | None = None


class ProcurementDraft(BaseModel):
    """Short description of an interview its author can resume."""

    session_id: str
    tender_reference: str
    title: str
    answered_count: int
    updated_at: str


class ProcurementAnswerUpdate(BaseModel):
    expected_revision: int
    changed_question_id: str
    answer: str = ""
    data: dict[str, Any] | None = None
    action: Literal["answer_submitted", "answer_edited"] = "answer_submitted"
    idempotency_key: str | None = None
    user_id: str | None = None


class ProcurementSkipRequest(BaseModel):
    expected_revision: int
    question_id: str
    idempotency_key: str | None = None
    user_id: str | None = None


class ProcurementCheckpointConfirmation(BaseModel):
    checkpoint_id: str
    expected_revision: int
    confirmed_by: str
    comments: str = ""
    idempotency_key: str | None = None


class ProcurementRetryRequest(BaseModel):
    expected_revision: int
    idempotency_key: str | None = None
    user_id: str | None = None


class ProcurementSessionResult(BaseModel):
    session: ProcurementSession
    next_question_id: str | None = None
    next_question: str | None = None
    agents_run: list[str] = Field(default_factory=list)
    audit_events: list[ProcurementAuditEvent] = Field(default_factory=list)


class ProcurementGenerationResult(BaseModel):
    session: ProcurementSession
    generation_allowed: bool
    blocking_reasons: list[GenerationBlocker] = Field(default_factory=list)
    specification: dict[str, Any] | None = None


def procurement_session_to_dict(session: ProcurementSession) -> dict[str, Any]:
    return session.model_dump(mode="json")


def procurement_event_to_dict(event: ProcurementAuditEvent) -> dict[str, Any]:
    return event.model_dump(mode="json")


def procurement_timeline_to_dict(timeline: ProcurementTimeline) -> dict[str, Any]:
    return timeline.model_dump(mode="json")


def procurement_result_to_dict(result: ProcurementSessionResult) -> dict[str, Any]:
    return result.model_dump(mode="json")


def procurement_generation_result_to_dict(
    result: ProcurementGenerationResult,
) -> dict[str, Any]:
    return result.model_dump(mode="json")
