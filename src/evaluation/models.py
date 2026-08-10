"""Models for rule-based supplier response evaluation."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class EvaluationCriterionResult:
    """Result for a single evaluation criterion."""

    criterion: str
    passed: bool
    score: float
    weight: float
    reason: str


@dataclass(frozen=True)
class SupplierEvaluationResult:
    """Evaluation result for one supplier response draft."""

    message_id: str
    supplier_name: str | None
    supplier_email: str
    tender_reference: str | None
    technical_score: float
    commercial_score: float
    compliance_score: float
    overall_score: float
    criterion_results: list[EvaluationCriterionResult]
    strengths: list[str] = field(default_factory=list)
    weaknesses: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    recommendation_hint: str = ""


@dataclass(frozen=True)
class EvaluationSummary:
    """Summary for one or more supplier evaluation results."""

    results: list[SupplierEvaluationResult]
    average_overall_score: float
    best_supplier_name: str | None
    best_overall_score: float | None
