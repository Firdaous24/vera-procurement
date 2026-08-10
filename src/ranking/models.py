"""Models for supplier ranking and award recommendation."""

from __future__ import annotations

from dataclasses import dataclass, field

from src.evaluation.models import SupplierEvaluationResult


@dataclass(frozen=True)
class RankedSupplier:
    """Ranked supplier evaluation entry."""

    position: int
    supplier_name: str | None
    supplier_email: str
    tender_reference: str | None
    overall_score: float
    compliance_score: float
    commercial_score: float
    technical_score: float
    is_tied: bool
    score_difference_from_leader: float
    evaluation: SupplierEvaluationResult


@dataclass(frozen=True)
class AwardRecommendation:
    """Rule-based award recommendation summary."""

    recommended_supplier_name: str | None
    recommended_supplier_email: str | None
    recommendation_summary: str
    decision_rationale: list[str]
    winning_supplier_strengths: list[str] = field(default_factory=list)
    winning_supplier_risks: list[str] = field(default_factory=list)
    human_validation_required: bool = True


@dataclass(frozen=True)
class SupplierRankingResult:
    """Complete ranking result for evaluated supplier responses."""

    ranking: list[RankedSupplier]
    best_supplier: RankedSupplier | None
    score_difference: float | None
    ties_detected: bool
    recommendation: AwardRecommendation
