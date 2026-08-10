"""Deterministic Gmail supplier award recommendation from persisted records."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime
from typing import Any

from src.integrations.gmail.models import (
    GmailAwardRecommendation,
    GmailRankedSupplier,
    GmailSupplierComparison,
    GmailSupplierResponseEvaluation,
)
from src.integrations.gmail.supplier_comparison import (
    evaluation_source_hash_for_evaluations,
    gmail_ranked_supplier_to_dict,
)
from src.integrations.gmail.supplier_evaluation import SUPPORTED_EVALUATION_STATUSES


AWARD_RECOMMENDATION_CONFIGURATION_VERSION = "v1"
SUPPORTED_RECOMMENDATION_STATUSES = {
    "supported",
    "supported_with_warnings",
    "blocked",
    "insufficient_data",
}
RECOMMENDABLE_EVALUATION_STATUSES = {"completed", "completed_with_warnings"}


class GmailAwardRecommendationError(RuntimeError):
    """Raised when Gmail award recommendation cannot be completed safely."""


class GmailAwardRecommendationValidationError(GmailAwardRecommendationError):
    """Raised when recommendation input is invalid."""


class AwardRecommendationService:
    """Generate deterministic decision-support recommendations."""

    def recommend(
        self,
        comparison: GmailSupplierComparison,
        evaluations: list[GmailSupplierResponseEvaluation],
    ) -> GmailAwardRecommendation:
        """Build a recommendation from one persisted comparison and evaluations."""

        _validate_comparison(comparison)
        evaluation_by_id = _evaluations_by_id(evaluations)
        _validate_evaluation_set(comparison, evaluation_by_id)
        evaluation_source_hash = evaluation_source_hash_for_evaluations(evaluations)
        if comparison.evaluation_source_hash != evaluation_source_hash:
            raise GmailAwardRecommendationValidationError(
                "Comparison evaluation source state is stale; regenerate the comparison before recommendation."
            )
        _validate_ranked_suppliers(comparison, evaluation_by_id)
        blocked_reasons = _blocked_reasons(comparison, evaluation_by_id)
        rank_one = _rank_one_supplier(comparison)
        rank_one_evaluation = evaluation_by_id.get(rank_one.evaluation_id) if rank_one else None
        warnings = _recommendation_warnings(comparison, rank_one_evaluation)
        recommended_supplier = None
        recommended_evaluation_id = None
        reasons: list[str] = []
        if (
            not blocked_reasons
            and len(comparison.ranked_suppliers) > 1
            and rank_one is not None
            and rank_one_evaluation is not None
        ):
            recommended_supplier = (
                _trimmed(rank_one_evaluation.supplier_name)
                or _trimmed(rank_one_evaluation.supplier_email)
            )
            recommended_evaluation_id = rank_one.evaluation_id
            reasons = [
                "The supplier is ranked first in the deterministic comparison.",
                "The supplier has no mandatory evaluation failures.",
                "The linked evaluation status allows decision-support recommendation.",
            ]
        status = _recommendation_status(
            blocked_reasons=blocked_reasons,
            warnings=warnings,
            rank_one=rank_one,
        )
        now = datetime.now(UTC).isoformat()
        return GmailAwardRecommendation(
            recommendation_id=recommendation_id_for_comparison(
                comparison.comparison_id,
                comparison_content_hash=_comparison_content_hash(comparison),
                evaluation_set_content_hash=evaluation_source_hash,
            ),
            comparison_id=comparison.comparison_id,
            tender_reference=comparison.tender_reference,
            recommended_supplier=recommended_supplier,
            recommended_evaluation_id=recommended_evaluation_id,
            recommendation_status=status,
            recommendation_summary=_summary(status, recommended_supplier, blocked_reasons),
            recommendation_reasons=reasons,
            recommendation_warnings=warnings,
            blocked_reasons=blocked_reasons,
            requires_human_validation=True,
            created_at=now,
            updated_at=now,
        )


def recommendation_id_for_comparison(
    comparison_id: str,
    *,
    comparison_content_hash: str | None = None,
    evaluation_set_content_hash: str | None = None,
) -> str:
    """Return a deterministic recommendation ID for a comparison/configuration."""

    digest = hashlib.sha256(
        json.dumps(
            {
                "comparison_id": comparison_id,
                "configuration_version": AWARD_RECOMMENDATION_CONFIGURATION_VERSION,
                "comparison_content_hash": comparison_content_hash,
                "evaluation_set_content_hash": evaluation_set_content_hash,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]
    return f"GAR-{digest}"


def gmail_award_recommendation_to_dict(
    recommendation: GmailAwardRecommendation,
) -> dict[str, Any]:
    """Serialize a Gmail award recommendation without secrets or documents."""

    return {
        "recommendation_id": recommendation.recommendation_id,
        "comparison_id": recommendation.comparison_id,
        "tender_reference": recommendation.tender_reference,
        "recommended_supplier": recommendation.recommended_supplier,
        "recommended_evaluation_id": recommendation.recommended_evaluation_id,
        "recommendation_status": recommendation.recommendation_status,
        "recommendation_summary": recommendation.recommendation_summary,
        "recommendation_reasons": list(recommendation.recommendation_reasons),
        "recommendation_warnings": list(recommendation.recommendation_warnings),
        "blocked_reasons": list(recommendation.blocked_reasons),
        "requires_human_validation": True,
        "created_at": recommendation.created_at,
        "updated_at": recommendation.updated_at,
    }


def _validate_comparison(comparison: GmailSupplierComparison) -> None:
    if not comparison.comparison_id:
        raise GmailAwardRecommendationValidationError("Comparison ID is required.")
    if not comparison.tender_reference:
        raise GmailAwardRecommendationValidationError("Comparison tender_reference is required.")
    if not comparison.evaluation_source_hash:
        raise GmailAwardRecommendationValidationError(
            "Comparison evaluation source hash is missing; regenerate the comparison before recommendation."
        )
    if not comparison.evaluation_ids:
        raise GmailAwardRecommendationValidationError("Comparison evaluation IDs are required.")
    if any(not _trimmed(evaluation_id) for evaluation_id in comparison.evaluation_ids):
        raise GmailAwardRecommendationValidationError("Comparison evaluation IDs must be non-empty.")
    if len(comparison.evaluation_ids) != len(set(comparison.evaluation_ids)):
        raise GmailAwardRecommendationValidationError("Comparison contains duplicate evaluation IDs.")
    if not comparison.ranked_suppliers:
        raise GmailAwardRecommendationValidationError("Comparison has no ranked suppliers.")
    ranks = [item.rank for item in comparison.ranked_suppliers]
    if any(not isinstance(rank, int) or rank <= 0 for rank in ranks):
        raise GmailAwardRecommendationValidationError("Comparison ranks must be positive integers.")
    if len(ranks) != len(set(ranks)):
        raise GmailAwardRecommendationValidationError("Comparison contains duplicate ranks.")
    if sorted(ranks) != list(range(1, len(ranks) + 1)):
        raise GmailAwardRecommendationValidationError(
            "Comparison ranks must be consecutive integers starting at 1."
        )
    ranked_evaluation_ids = [item.evaluation_id for item in comparison.ranked_suppliers]
    if any(not _trimmed(evaluation_id) for evaluation_id in ranked_evaluation_ids):
        raise GmailAwardRecommendationValidationError("Ranked supplier evaluation IDs must be non-empty.")
    if set(ranked_evaluation_ids) != set(comparison.evaluation_ids):
        raise GmailAwardRecommendationValidationError(
            "Ranked supplier evaluation IDs must match comparison evaluation IDs."
        )
    ranked_response_ids = [item.response_id for item in comparison.ranked_suppliers]
    if any(not _trimmed(response_id) for response_id in ranked_response_ids):
        raise GmailAwardRecommendationValidationError("Ranked supplier response IDs must be non-empty.")
    if len(ranked_response_ids) != len(set(ranked_response_ids)):
        raise GmailAwardRecommendationValidationError(
            "Comparison contains duplicate ranked supplier response IDs."
        )
    for item in comparison.ranked_suppliers:
        if (
            not math.isfinite(item.normalized_score)
            or not 0 <= item.normalized_score <= 100
        ):
            raise GmailAwardRecommendationValidationError(
                "Ranked supplier normalized scores must be finite and between 0 and 100."
            )
        if not isinstance(item.mandatory_failure_count, int) or item.mandatory_failure_count < 0:
            raise GmailAwardRecommendationValidationError(
                "Ranked supplier mandatory failure counts must be non-negative integers."
            )
    rank_one_count = sum(1 for item in comparison.ranked_suppliers if item.rank == 1)
    if rank_one_count > 1:
        raise GmailAwardRecommendationValidationError("Comparison contains multiple rank 1 suppliers.")
    if rank_one_count == 0:
        raise GmailAwardRecommendationValidationError("Comparison does not contain a rank 1 supplier.")
    if comparison.winner is None:
        raise GmailAwardRecommendationValidationError("Comparison is missing the first-ranked supplier.")
    if comparison.winner.rank != 1:
        raise GmailAwardRecommendationValidationError("Comparison winner is not ranked first.")
    rank_one = _rank_one_supplier(comparison)
    if rank_one is None or gmail_ranked_supplier_to_dict(rank_one) != gmail_ranked_supplier_to_dict(comparison.winner):
        raise GmailAwardRecommendationValidationError(
            "Comparison winner does not match the first-ranked supplier."
        )


def _evaluations_by_id(
    evaluations: list[GmailSupplierResponseEvaluation],
) -> dict[str, GmailSupplierResponseEvaluation]:
    result: dict[str, GmailSupplierResponseEvaluation] = {}
    for evaluation in evaluations:
        if not evaluation.evaluation_id:
            raise GmailAwardRecommendationValidationError("Evaluation ID is required.")
        if evaluation.evaluation_id in result:
            raise GmailAwardRecommendationValidationError("Duplicate evaluations are not allowed.")
        result[evaluation.evaluation_id] = evaluation
    return result


def _validate_evaluation_set(
    comparison: GmailSupplierComparison,
    evaluation_by_id: dict[str, GmailSupplierResponseEvaluation],
) -> None:
    comparison_ids = set(comparison.evaluation_ids)
    evaluation_ids = set(evaluation_by_id)
    if evaluation_ids != comparison_ids:
        raise GmailAwardRecommendationValidationError(
            "Provided evaluations must exactly match comparison evaluation IDs."
        )
    response_ids = [item.response_id for item in evaluation_by_id.values()]
    if len(response_ids) != len(set(response_ids)):
        raise GmailAwardRecommendationValidationError("Duplicate response IDs are not allowed.")
    signatures = {
        (item.matrix_id, item.matrix_version, item.configuration_hash)
        for item in evaluation_by_id.values()
    }
    if len(signatures) != 1:
        raise GmailAwardRecommendationValidationError(
            "Comparison evaluations must use the same matrix configuration."
        )
    for evaluation in evaluation_by_id.values():
        if not _trimmed(evaluation.matrix_id):
            raise GmailAwardRecommendationValidationError("Evaluation matrix_id is required.")
        if not _trimmed(evaluation.matrix_version):
            raise GmailAwardRecommendationValidationError("Evaluation matrix_version is required.")
        if not _trimmed(evaluation.configuration_hash):
            raise GmailAwardRecommendationValidationError("Evaluation configuration_hash is required.")
        if not evaluation.response_id:
            raise GmailAwardRecommendationValidationError("Response ID is required.")
        if evaluation.tender_reference != comparison.tender_reference:
            raise GmailAwardRecommendationValidationError(
                "Evaluation tender_reference must match the comparison tender_reference."
            )
        if evaluation.evaluation_status not in SUPPORTED_EVALUATION_STATUSES:
            raise GmailAwardRecommendationValidationError(
                "Unsupported evaluation status in comparison."
            )
        if (
            not isinstance(evaluation.normalized_score, (int, float))
            or isinstance(evaluation.normalized_score, bool)
            or not math.isfinite(float(evaluation.normalized_score))
            or not 0 <= float(evaluation.normalized_score) <= 100
        ):
            raise GmailAwardRecommendationValidationError(
                "Evaluation normalized_score must be finite and between 0 and 100."
            )
        if not isinstance(evaluation.mandatory_failures, list):
            raise GmailAwardRecommendationValidationError(
                "Evaluation mandatory_failures must be a list."
            )
        normalized_failures = [_trimmed(item) for item in evaluation.mandatory_failures]
        if any(not item for item in normalized_failures):
            raise GmailAwardRecommendationValidationError(
                "Evaluation mandatory_failures must contain non-empty identifiers."
            )
        if len(normalized_failures) != len(set(normalized_failures)):
            raise GmailAwardRecommendationValidationError(
                "Evaluation mandatory_failures must not contain duplicates."
            )


def _validate_ranked_suppliers(
    comparison: GmailSupplierComparison,
    evaluation_by_id: dict[str, GmailSupplierResponseEvaluation],
) -> None:
    for ranked in comparison.ranked_suppliers:
        evaluation = evaluation_by_id.get(ranked.evaluation_id)
        if evaluation is None:
            raise GmailAwardRecommendationValidationError(
                "Ranked supplier evaluation is missing."
            )
        if ranked.response_id != evaluation.response_id:
            raise GmailAwardRecommendationValidationError(
                "Ranked supplier response ID does not match its evaluation."
            )
        if not math.isclose(
            ranked.normalized_score,
            evaluation.normalized_score,
            rel_tol=0.0,
            abs_tol=1e-9,
        ):
            raise GmailAwardRecommendationValidationError(
                "Ranked supplier score does not match its evaluation."
            )
        if ranked.mandatory_failure_count != len(evaluation.mandatory_failures):
            raise GmailAwardRecommendationValidationError(
                "Ranked supplier mandatory failure count does not match its evaluation."
            )
        _validate_identity_field(
            ranked_value=ranked.supplier_email,
            evaluation_value=evaluation.supplier_email,
            field_name="email",
        )
        _validate_identity_field(
            ranked_value=ranked.supplier_name,
            evaluation_value=evaluation.supplier_name,
            field_name="name",
        )
        if evaluation.tender_reference != comparison.tender_reference:
            raise GmailAwardRecommendationValidationError(
                "Ranked supplier tender context does not match the comparison."
            )


def _blocked_reasons(
    comparison: GmailSupplierComparison,
    evaluation_by_id: dict[str, GmailSupplierResponseEvaluation],
) -> list[str]:
    reasons: list[str] = []
    missing = [
        evaluation_id
        for evaluation_id in comparison.evaluation_ids
        if evaluation_id not in evaluation_by_id
    ]
    if missing:
        raise GmailAwardRecommendationValidationError(
            "One or more comparison evaluations are missing."
        )
    if len(comparison.ranked_suppliers) <= 1:
        reasons.append("Competitive comparison requires at least two supplier evaluations.")
    rank_one = _rank_one_supplier(comparison)
    if rank_one is None:
        reasons.append("No first-ranked supplier is available.")
        return _dedupe(reasons)
    evaluation = evaluation_by_id.get(rank_one.evaluation_id)
    if evaluation is None:
        raise GmailAwardRecommendationValidationError(
            "The first-ranked supplier evaluation is missing."
        )
    if rank_one.mandatory_failure_count > 0 or evaluation.mandatory_failures:
        reasons.append("The first-ranked supplier has mandatory evaluation failures.")
    if evaluation.evaluation_status not in RECOMMENDABLE_EVALUATION_STATUSES:
        reasons.append(
            "The first-ranked supplier evaluation status does not allow recommendation."
        )
    if not evaluation or not (
        _trimmed(evaluation.supplier_name) or _trimmed(evaluation.supplier_email)
    ):
        reasons.append("The first-ranked supplier identity is missing.")
    return _dedupe(reasons)


def _recommendation_status(
    *,
    blocked_reasons: list[str],
    warnings: list[str],
    rank_one: GmailRankedSupplier | None,
) -> str:
    if any("Competitive comparison requires" in reason for reason in blocked_reasons):
        return "insufficient_data"
    if blocked_reasons:
        return "blocked"
    if rank_one is None:
        return "insufficient_data"
    if warnings:
        return "supported_with_warnings"
    return "supported"


def _recommendation_warnings(
    comparison: GmailSupplierComparison,
    rank_one_evaluation: GmailSupplierResponseEvaluation | None,
) -> list[str]:
    warnings = [_safe_warning(warning) for warning in comparison.comparison_warnings]
    if rank_one_evaluation is not None and (
        rank_one_evaluation.evaluation_status == "completed_with_warnings"
        or rank_one_evaluation.warnings
    ):
        warnings.extend(_safe_warning(warning) for warning in rank_one_evaluation.warnings)
        if rank_one_evaluation.evaluation_status == "completed_with_warnings":
            warnings.append("The recommended supplier evaluation completed with warnings.")
    return _dedupe([warning for warning in warnings if warning])


def _summary(
    status: str,
    recommended_supplier: str | None,
    blocked_reasons: list[str],
) -> str:
    if status == "blocked":
        return "No supplier recommendation was produced because blocking conditions were detected."
    if status == "insufficient_data":
        return "No supplier recommendation was produced because competitive comparison data is insufficient."
    supplier = recommended_supplier or "the first-ranked supplier"
    return (
        f"{supplier} is recommended for human review based on deterministic "
        "comparison signals. This is not an award decision."
    )


def _rank_one_supplier(comparison: GmailSupplierComparison) -> GmailRankedSupplier | None:
    for supplier in comparison.ranked_suppliers:
        if supplier.rank == 1:
            return supplier
    return None


def _comparison_content_hash(comparison: GmailSupplierComparison) -> str:
    payload = {
        "comparison_id": comparison.comparison_id,
        "tender_reference": comparison.tender_reference,
        "evaluation_ids": sorted(comparison.evaluation_ids),
        "ranked_suppliers": [
            gmail_ranked_supplier_to_dict(item)
            for item in sorted(comparison.ranked_suppliers, key=lambda ranked: ranked.rank)
        ],
        "winner": (
            gmail_ranked_supplier_to_dict(comparison.winner)
            if comparison.winner is not None
            else None
        ),
        "ranking_reason": comparison.ranking_reason,
        "comparison_warnings": sorted(set(comparison.comparison_warnings)),
    }
    return _canonical_hash(payload)


def _canonical_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def _validate_identity_field(
    *,
    ranked_value: str | None,
    evaluation_value: str | None,
    field_name: str,
) -> None:
    ranked_normalized = _normalize_identity(ranked_value)
    evaluation_normalized = _normalize_identity(evaluation_value)
    if bool(ranked_normalized) != bool(evaluation_normalized):
        raise GmailAwardRecommendationValidationError(
            f"Ranked supplier {field_name} presence does not match its evaluation."
        )
    if ranked_normalized and ranked_normalized != evaluation_normalized:
        raise GmailAwardRecommendationValidationError(
            f"Ranked supplier {field_name} does not match its evaluation."
        )


def _normalize_identity(value: str | None) -> str | None:
    trimmed = _trimmed(value)
    return trimmed.casefold() if trimmed else None


def _trimmed(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    return trimmed or None


def _safe_warning(value: str) -> str:
    text = "".join(ch if ch.isprintable() else " " for ch in str(value)).strip()
    return " ".join(text.split())


def _dedupe(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result
