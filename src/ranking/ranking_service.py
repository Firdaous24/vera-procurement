"""Rule-based supplier ranking and award recommendation service."""

from __future__ import annotations

import logging

from src.evaluation.models import SupplierEvaluationResult

from .models import AwardRecommendation, RankedSupplier, SupplierRankingResult

logger = logging.getLogger(__name__)


class SupplierRankingService:
    """Rank evaluated supplier responses using deterministic score ordering."""

    def rank(
        self,
        evaluations: list[SupplierEvaluationResult],
    ) -> SupplierRankingResult:
        """Rank supplier evaluations and produce an award recommendation."""

        sorted_evaluations = sorted(evaluations, key=_sort_key, reverse=True)
        if not sorted_evaluations:
            return SupplierRankingResult(
                ranking=[],
                best_supplier=None,
                score_difference=None,
                ties_detected=False,
                recommendation=AwardRecommendation(
                    recommended_supplier_name=None,
                    recommended_supplier_email=None,
                    recommendation_summary="No supplier responses were available to rank.",
                    decision_rationale=["No evaluated supplier responses were provided."],
                ),
            )

        ties_detected = _has_ties(sorted_evaluations)
        ranking = [
            RankedSupplier(
                position=index + 1,
                supplier_name=item.supplier_name,
                supplier_email=item.supplier_email,
                tender_reference=item.tender_reference,
                overall_score=item.overall_score,
                compliance_score=item.compliance_score,
                commercial_score=item.commercial_score,
                technical_score=item.technical_score,
                is_tied=_is_tied_at_position(index, sorted_evaluations),
                score_difference_from_leader=round(
                    sorted_evaluations[0].overall_score - item.overall_score,
                    2,
                ),
                evaluation=item,
            )
            for index, item in enumerate(sorted_evaluations)
        ]
        score_difference = _score_difference_between_top_two(ranking)
        recommendation = _recommend(ranking[0], score_difference, ties_detected)
        logger.info(
            "Ranked suppliers count=%s best_supplier=%s overall_score=%s",
            len(ranking),
            ranking[0].supplier_name,
            ranking[0].overall_score,
        )
        return SupplierRankingResult(
            ranking=ranking,
            best_supplier=ranking[0],
            score_difference=score_difference,
            ties_detected=ties_detected,
            recommendation=recommendation,
        )


def _sort_key(item: SupplierEvaluationResult) -> tuple[float, float, float, float]:
    return (
        item.overall_score,
        item.compliance_score,
        item.commercial_score,
        item.technical_score,
    )


def _has_ties(items: list[SupplierEvaluationResult]) -> bool:
    seen: set[tuple[float, float, float, float]] = set()
    for item in items:
        key = _sort_key(item)
        if key in seen:
            return True
        seen.add(key)
    return False


def _is_tied_with_previous(
    current: SupplierEvaluationResult,
    previous: SupplierEvaluationResult,
) -> bool:
    return _sort_key(current) == _sort_key(previous)


def _is_tied_at_position(
    index: int,
    items: list[SupplierEvaluationResult],
) -> bool:
    current = items[index]
    previous_tied = index > 0 and _is_tied_with_previous(current, items[index - 1])
    next_tied = index < len(items) - 1 and _sort_key(current) == _sort_key(
        items[index + 1]
    )
    return previous_tied or next_tied


def _score_difference_between_top_two(
    ranking: list[RankedSupplier],
) -> float | None:
    if len(ranking) < 2:
        return None
    return round(ranking[0].overall_score - ranking[1].overall_score, 2)


def _recommend(
    winner: RankedSupplier,
    score_difference: float | None,
    ties_detected: bool,
) -> AwardRecommendation:
    rationale = [
        (
            "Supplier ranked first by overall score, then compliance, commercial, "
            "and technical score."
        ),
        f"Winning overall score: {winner.overall_score}.",
    ]
    if score_difference is not None:
        rationale.append(f"Score difference from second-ranked supplier: {score_difference}.")
    if ties_detected:
        rationale.append("At least one tie was detected and requires human review.")
    if winner.evaluation.risks:
        rationale.append("Winning supplier has risks that must be reviewed before award.")

    summary = (
        f"Recommend {winner.supplier_name or winner.supplier_email} for shortlist review."
    )
    if ties_detected and winner.is_tied:
        summary = (
            f"{winner.supplier_name or winner.supplier_email} is tied for first place; "
            "human review is required before recommendation."
        )
    elif winner.evaluation.risks:
        summary = (
            f"{winner.supplier_name or winner.supplier_email} ranks first, but risks "
            "must be resolved before award."
        )

    return AwardRecommendation(
        recommended_supplier_name=winner.supplier_name,
        recommended_supplier_email=winner.supplier_email,
        recommendation_summary=summary,
        decision_rationale=rationale,
        winning_supplier_strengths=list(winner.evaluation.strengths),
        winning_supplier_risks=list(winner.evaluation.risks),
        human_validation_required=True,
    )
