"""Rule-based supplier response evaluation service."""

from __future__ import annotations

import logging

from src.supplier_response.models import SupplierResponseDraft

from .models import (
    EvaluationCriterionResult,
    EvaluationSummary,
    SupplierEvaluationResult,
)

logger = logging.getLogger(__name__)


class SupplierEvaluationService:
    """Evaluate supplier response drafts with transparent rule-based criteria."""

    def evaluate(self, draft: SupplierResponseDraft) -> SupplierEvaluationResult:
        """Evaluate a single supplier response draft."""

        criteria = [
            _criterion(
                "price_availability",
                draft.commercial_info.proposed_price is not None,
                0.2,
                "Proposed price is available.",
                "Proposed price is missing.",
            ),
            _criterion(
                "currency_availability",
                draft.commercial_info.currency is not None,
                0.1,
                "Currency is available.",
                "Currency is missing.",
            ),
            _criterion(
                "delivery_time_availability",
                draft.commercial_info.delivery_time is not None,
                0.15,
                "Delivery time is available.",
                "Delivery time is missing.",
            ),
            _criterion(
                "warranty_availability",
                draft.commercial_info.warranty is not None,
                0.15,
                "Warranty information is available.",
                "Warranty information is missing.",
            ),
            _criterion(
                "attachments_availability",
                bool(draft.technical_info.attachment_filenames),
                0.2,
                "Supplier provided attachments.",
                "No attachments were detected.",
            ),
            _missing_information_criterion(draft),
            _confidence_criterion(draft),
        ]

        commercial_score = _weighted_score(criteria[:4])
        technical_score = _weighted_score([criteria[4], criteria[6]])
        compliance_score = _weighted_score([criteria[5], criteria[6]])
        overall_score = _weighted_score(criteria)
        strengths = _strengths(draft, criteria)
        weaknesses = _weaknesses(draft, criteria)
        risks = _risks(draft, criteria)

        result = SupplierEvaluationResult(
            message_id=draft.message_id,
            supplier_name=draft.supplier_name,
            supplier_email=draft.supplier_email,
            tender_reference=draft.tender_reference,
            technical_score=technical_score,
            commercial_score=commercial_score,
            compliance_score=compliance_score,
            overall_score=overall_score,
            criterion_results=criteria,
            strengths=strengths,
            weaknesses=weaknesses,
            risks=risks,
            recommendation_hint=_recommendation_hint(overall_score, risks),
        )
        logger.info(
            "Evaluated supplier response message_id=%s overall_score=%s",
            draft.message_id,
            overall_score,
        )
        return result

    def summarize(
        self,
        drafts: list[SupplierResponseDraft],
    ) -> EvaluationSummary:
        """Evaluate multiple drafts and return an aggregate summary."""

        results = [self.evaluate(draft) for draft in drafts]
        if not results:
            return EvaluationSummary(
                results=[],
                average_overall_score=0.0,
                best_supplier_name=None,
                best_overall_score=None,
            )
        best = max(results, key=lambda item: item.overall_score)
        average = round(
            sum(item.overall_score for item in results) / len(results),
            2,
        )
        return EvaluationSummary(
            results=results,
            average_overall_score=average,
            best_supplier_name=best.supplier_name,
            best_overall_score=best.overall_score,
        )


def _criterion(
    name: str,
    passed: bool,
    weight: float,
    pass_reason: str,
    fail_reason: str,
) -> EvaluationCriterionResult:
    return EvaluationCriterionResult(
        criterion=name,
        passed=passed,
        score=100.0 if passed else 0.0,
        weight=weight,
        reason=pass_reason if passed else fail_reason,
    )


def _missing_information_criterion(
    draft: SupplierResponseDraft,
) -> EvaluationCriterionResult:
    missing_count = len(draft.missing_information)
    score = max(0.0, 100.0 - missing_count * 15.0)
    return EvaluationCriterionResult(
        criterion="missing_information_penalty",
        passed=missing_count == 0,
        score=score,
        weight=0.1,
        reason=(
            "No key information is missing."
            if missing_count == 0
            else f"{missing_count} key field(s) are missing."
        ),
    )


def _confidence_criterion(draft: SupplierResponseDraft) -> EvaluationCriterionResult:
    score = round(max(0.0, min(1.0, draft.confidence_score)) * 100.0, 2)
    return EvaluationCriterionResult(
        criterion="extraction_confidence",
        passed=score >= 70.0,
        score=score,
        weight=0.1,
        reason=f"Extraction confidence is {score}%.",
    )


def _weighted_score(criteria: list[EvaluationCriterionResult]) -> float:
    total_weight = sum(item.weight for item in criteria)
    if total_weight == 0:
        return 0.0
    score = sum(item.score * item.weight for item in criteria) / total_weight
    return round(score, 2)


def _strengths(
    draft: SupplierResponseDraft,
    criteria: list[EvaluationCriterionResult],
) -> list[str]:
    strengths = [item.reason for item in criteria if item.passed]
    if draft.technical_info.technical_documents:
        strengths.append("Technical document appears to be included.")
    if draft.technical_info.financial_documents:
        strengths.append("Financial document appears to be included.")
    return strengths


def _weaknesses(
    draft: SupplierResponseDraft,
    criteria: list[EvaluationCriterionResult],
) -> list[str]:
    weaknesses = [item.reason for item in criteria if not item.passed]
    weaknesses.extend(
        f"Missing field: {field_name}." for field_name in draft.missing_information
    )
    return weaknesses


def _risks(
    draft: SupplierResponseDraft,
    criteria: list[EvaluationCriterionResult],
) -> list[str]:
    risks: list[str] = []
    if draft.commercial_info.proposed_price is None:
        risks.append("Commercial comparison risk because price is missing.")
    if draft.commercial_info.currency is None:
        risks.append("Financial normalization risk because currency is missing.")
    if not draft.technical_info.attachment_filenames:
        risks.append("Compliance risk because no response attachments were detected.")
    if draft.confidence_score < 0.7:
        risks.append("Review risk because extraction confidence is below 70%.")
    if any(item.criterion == "missing_information_penalty" and not item.passed for item in criteria):
        risks.append("Clarification may be required before evaluation can be finalized.")
    return risks


def _recommendation_hint(overall_score: float, risks: list[str]) -> str:
    if overall_score >= 85 and not risks:
        return "Strong candidate for detailed evaluation."
    if overall_score >= 70:
        return "Potentially acceptable; review listed risks before shortlisting."
    if overall_score >= 50:
        return "Incomplete or moderate response; clarification is recommended."
    return "High-risk response; do not recommend without substantial clarification."
