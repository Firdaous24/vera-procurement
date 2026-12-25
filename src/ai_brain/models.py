"""Enterprise AI procurement brain models."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class SpecificationSectionType(str, Enum):
    PROJECT_CONTEXT = "project_context"
    BUSINESS_NEED = "business_need"
    FUNCTIONAL_REQUIREMENTS = "functional_requirements"
    TECHNICAL_REQUIREMENTS = "technical_requirements"
    SECURITY = "security"
    ACCEPTANCE_CRITERIA = "acceptance_criteria"
    EVALUATION = "evaluation"
    COMMERCIAL_CLAUSES = "commercial_clauses"
    ANNEXES = "annexes"


SECTION_TITLES: dict[SpecificationSectionType, str] = {
    SpecificationSectionType.PROJECT_CONTEXT: "Contexte du projet",
    SpecificationSectionType.BUSINESS_NEED: "Besoin et périmètre",
    SpecificationSectionType.FUNCTIONAL_REQUIREMENTS: "Exigences fonctionnelles",
    SpecificationSectionType.TECHNICAL_REQUIREMENTS: "Exigences techniques",
    SpecificationSectionType.SECURITY: "Sécurité et conformité",
    SpecificationSectionType.ACCEPTANCE_CRITERIA: "Exécution et réception",
    SpecificationSectionType.EVALUATION: "Évaluation des offres",
    SpecificationSectionType.COMMERCIAL_CLAUSES: "Conditions commerciales",
    SpecificationSectionType.ANNEXES: "Annexes : exploitation, support et risques",
}


class EvidenceReference(BaseModel):
    evidence_id: str
    source_id: str
    source_type: str
    source_title: str
    retrieval_score: float = Field(ge=0, le=1)
    evidence_summary: str
    confidence: float = Field(ge=0, le=1)


class EvidenceAwareParagraph(BaseModel):
    paragraph_id: str
    text: str
    evidence_ids: list[str] = Field(default_factory=list)
    evidence_source_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.75, ge=0, le=1)
    # ai: written by the AI. answers: the buyer's answers, copied because the AI
    # could not write the passage. missing: no information. user: corrected by hand.
    origin: Literal["ai", "answers", "missing", "user"] = "ai"
    needs_review: bool = False
    # The words of an AI passage that commit to nothing, such as "etc.".
    vague_terms: list[str] = Field(default_factory=list)


class DynamicPrompt(BaseModel):
    prompt_id: str
    agent_name: str
    section_type: str | None = None
    system_prompt: str
    user_prompt: str
    evidence_ids: list[str] = Field(default_factory=list)
    prompt_size: int
    created_at: str


class SectionReview(BaseModel):
    review_id: str
    section_type: SpecificationSectionType
    quality_score: int = Field(ge=0, le=100)
    issues: list[str] = Field(default_factory=list)
    critic_issues: list["CriticIssue"] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    rewrite_required: bool = False
    reviewer: str = "ai_procurement_critic"
    confidence: float = Field(default=0.75, ge=0, le=1)


class SpecificationSectionDraft(BaseModel):
    section_id: str
    section_type: SpecificationSectionType
    title: str
    paragraphs: list[EvidenceAwareParagraph] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    evidence_source_ids: list[str] = Field(default_factory=list)
    assumptions_used: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    review: SectionReview | None = None
    generation_passes: int = 1
    confidence: float = Field(default=0.75, ge=0, le=1)


class AIQualityScore(BaseModel):
    dimension: str
    score: int = Field(ge=0, le=100)
    explanation: str


class AIQualityDashboard(BaseModel):
    session_id: str
    scores: list[AIQualityScore]
    overall_score: int = Field(ge=0, le=100)
    generated_at: str


class MultiPassSpecification(BaseModel):
    session_id: str
    tender_reference: str
    title: str = ""
    generation_id: str | None = None
    version_number: int | None = None
    status: str = "generated"
    generated_at: str
    sections: list[SpecificationSectionDraft]
    quality_dashboard: AIQualityDashboard
    evidence: list[EvidenceReference]
    global_review: "GlobalSpecificationReview | None" = None
    metrics: dict[str, Any] = Field(default_factory=dict)


class GeneratedParagraphPayload(BaseModel):
    text: str
    evidence_source_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.75, ge=0, le=1)


class GeneratedSectionPayload(BaseModel):
    section_type: SpecificationSectionType
    title: str
    paragraphs: list[GeneratedParagraphPayload] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    evidence_source_ids: list[str] = Field(default_factory=list)
    assumptions_used: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.75, ge=0, le=1)
    unresolved_questions: list[str] = Field(default_factory=list)


class CriticIssue(BaseModel):
    code: str
    severity: str = "medium"
    message: str
    paragraph_id: str | None = None
    recommended_fix: str = ""


class StructuredCriticPayload(BaseModel):
    quality_score: int = Field(ge=0, le=100)
    rewrite_required: bool
    issues: list[CriticIssue] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.75, ge=0, le=1)


class GlobalSpecificationIssue(BaseModel):
    code: str
    severity: str = "medium"
    message: str
    section_types: list[SpecificationSectionType] = Field(default_factory=list)
    recommended_fix: str = ""


class GlobalSpecificationReview(BaseModel):
    review_id: str
    quality_score: int = Field(ge=0, le=100)
    ready_for_approval: bool
    issues: list[GlobalSpecificationIssue] = Field(default_factory=list)
    created_at: str


class AISpecificationRunStatus(str, Enum):
    IN_PROGRESS = "in_progress"
    GENERATED = "generated"
    REVIEW_REQUIRED = "review_required"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
    FAILED = "failed"


class AIGenerationJobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    REVIEWING = "reviewing"
    REWRITING = "rewriting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    PAUSED = "paused"
    INTERRUPTED = "interrupted"


class AIGenerationJob(BaseModel):
    job_id: str
    generation_id: str
    session_id: str
    status: AIGenerationJobStatus
    current_section: str | None = None
    completed_sections: int = 0
    total_sections: int
    progress_percent: int = Field(default=0, ge=0, le=100)
    started_at: str | None = None
    updated_at: str
    completed_at: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    retry_count: int = 0
    cancellation_requested: bool = False
    last_successful_step: str | None = None
    specification: MultiPassSpecification | None = None


class SpecificationNotReadyError(RuntimeError):
    """Raised when a version cannot be submitted. The message says why."""


class SpecificationSubmittedError(RuntimeError):
    """Raised when the text cannot change because a decision is expected on it."""

    def __init__(self) -> None:
        super().__init__(
            "Une version attend une décision. Le document ne peut pas changer avant."
        )


class AISpecificationRun(BaseModel):
    generation_id: str
    session_id: str
    tender_reference: str
    session_revision: int
    status: AISpecificationRunStatus
    generation_passes: int
    model: str | None = None
    provider: str | None = None
    fallback_used: bool
    overall_quality_score: int | None = None
    version_number: int
    parent_generation_id: str | None = None
    change_summary: str = ""
    generated_by: str | None = None
    created_at: str
    completed_at: str | None = None
    # Written only by the submission and by its decision.
    validation_id: str | None = None
    submitted_at: str | None = None
    submitted_by_name: str | None = None
    approved_by_user_id: str | None = None
    approved_by_name: str | None = None
    approved_at: str | None = None
    specification: MultiPassSpecification | None = None


class PassageChange(BaseModel):
    """What the buyer decided about one passage."""

    paragraph_id: str
    action: Literal["keep", "correct", "remove"]
    text: str = Field(default="", max_length=20_000)


class SectionReviewDecision(str, Enum):
    APPROVE = "approve"
    REQUEST_CHANGES = "request_changes"
    REJECT = "reject"


class AISectionReviewRecord(BaseModel):
    decision_id: str
    generation_id: str
    section_id: str
    reviewer_id: str
    decision: SectionReviewDecision
    comments: str = ""
    reviewed_at: str
    specification_version: int


class ExplanationResult(BaseModel):
    session_id: str
    object_type: str
    object_id: str
    explanation: str
    evidence: list[EvidenceReference]
    confidence: float = Field(ge=0, le=1)


class ProcurementLearningObject(BaseModel):
    learning_id: str
    session_id: str
    tender_reference: str
    learning_type: str
    title: str
    summary: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    status: str = "pending_review"
    confidence: float = Field(default=0.75, ge=0, le=1)
    source_session_id: str | None = None
    approved_by: str | None = None
    approved_at: str | None = None
    rejection_reason: str | None = None
    version: int = 1
    quality_score: int | None = Field(default=None, ge=0, le=100)
    allowed_for_retrieval: bool = False
    created_at: str


class EnterpriseReport(BaseModel):
    generated_at: str
    average_procurement_readiness: float
    total_sessions: int
    most_common_blockers: dict[str, int]
    most_common_risks: dict[str, int]
    most_recommended_clauses: dict[str, int]
    graphrag_usage: dict[str, int]
    fallback_usage: dict[str, int]
    success_rate: float


class ExecutionMetric(BaseModel):
    metric_id: str
    session_id: str
    generation_id: str | None = None
    execution_id: str | None = None
    agent_name: str
    node_name: str
    provider: str | None = None
    model: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    duration_ms: int
    status: str
    fallback_used: bool
    retrieval_source_count: int
    prompt_size: int
    response_size: int
    retry_count: int = 0
    validation_error_count: int = 0
    token_usage: dict[str, Any] = Field(default_factory=dict)
    cost_estimate: float | None = None
    error_code: str | None = None
    created_at: str


def multi_pass_specification_to_dict(value: MultiPassSpecification) -> dict[str, Any]:
    return value.model_dump(mode="json")


def explanation_result_to_dict(value: ExplanationResult) -> dict[str, Any]:
    return value.model_dump(mode="json")


def quality_dashboard_to_dict(value: AIQualityDashboard) -> dict[str, Any]:
    return value.model_dump(mode="json")


def enterprise_report_to_dict(value: EnterpriseReport) -> dict[str, Any]:
    return value.model_dump(mode="json")
