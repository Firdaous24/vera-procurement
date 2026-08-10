"""Deterministic comparison and ranking of persisted Gmail supplier evaluations."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime
from typing import Any

from src.integrations.gmail.models import (
    GmailRankedSupplier,
    GmailSupplierComparison,
    GmailSupplierEvaluationCriterionResult,
    GmailSupplierResponseEvaluation,
)
from src.integrations.gmail.supplier_evaluation import SUPPORTED_EVALUATION_STATUSES


PRICE_WARNING = (
    "Price comparison was skipped because supplier prices or currencies are missing, "
    "invalid, or not comparable."
)


class GmailSupplierComparisonError(RuntimeError):
    """Raised when Gmail supplier comparison cannot be completed safely."""


class GmailSupplierComparisonValidationError(GmailSupplierComparisonError):
    """Raised when a comparison request is invalid."""


class SupplierComparisonService:
    """Compare persisted Gmail supplier evaluations deterministically."""

    def compare(
        self,
        evaluations: list[GmailSupplierResponseEvaluation],
        *,
        tender_reference: str | None = None,
        requested_evaluation_ids: list[str] | None = None,
    ) -> GmailSupplierComparison:
        """Compare one or more persisted evaluations without external calls."""

        if not evaluations:
            raise GmailSupplierComparisonValidationError(
                "At least one persisted supplier evaluation is required."
            )
        _validate_evaluations(
            evaluations,
            requested_tender_reference=tender_reference,
            requested_evaluation_ids=requested_evaluation_ids,
        )

        evaluation_ids = [item.evaluation_id for item in evaluations]
        evaluation_source_hash = evaluation_source_hash_for_evaluations(evaluations)
        resolved_tender = tender_reference or _common_tender_reference(evaluations)
        warnings = _comparison_warnings(evaluations)
        price_comparable = _price_comparable(evaluations)
        ranked_inputs = sorted(
            evaluations,
            key=lambda item: _ranking_key(item, price_comparable=price_comparable),
        )
        ranked_suppliers = [
            _ranked_supplier(index + 1, evaluation)
            for index, evaluation in enumerate(ranked_inputs)
        ]
        winner = ranked_suppliers[0] if ranked_suppliers else None
        now = datetime.now(UTC).isoformat()
        canonical_ids = sorted(evaluation_ids)
        comparison_id = comparison_id_for_inputs(
            tender_reference=resolved_tender,
            evaluation_ids=canonical_ids,
            evaluation_source_hash=evaluation_source_hash,
        )
        return GmailSupplierComparison(
            comparison_id=comparison_id,
            tender_reference=resolved_tender,
            evaluation_ids=canonical_ids,
            evaluation_source_hash=evaluation_source_hash,
            ranked_suppliers=ranked_suppliers,
            winner=winner,
            ranking_reason=_ranking_reason(price_comparable),
            comparison_warnings=warnings,
            comparison_timestamp=now,
            created_at=now,
            updated_at=now,
        )


def comparison_id_for_inputs(
    *,
    tender_reference: str | None,
    evaluation_ids: list[str],
    evaluation_source_hash: str | None = None,
) -> str:
    """Return a deterministic comparison ID for tender/evaluation inputs."""

    payload = {
        "tender_reference": tender_reference,
        "evaluation_ids": sorted(evaluation_ids),
        "evaluation_source_hash": evaluation_source_hash,
    }
    digest = hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()[:24]
    return f"GSC-{digest}"


def gmail_supplier_comparison_to_dict(comparison: GmailSupplierComparison) -> dict[str, Any]:
    """Serialize a Gmail supplier comparison without secrets or bytes."""

    return {
        "comparison_id": comparison.comparison_id,
        "tender_reference": comparison.tender_reference,
        "evaluation_ids": list(comparison.evaluation_ids),
        "evaluation_source_hash": comparison.evaluation_source_hash,
        "ranked_suppliers": [
            gmail_ranked_supplier_to_dict(item)
            for item in comparison.ranked_suppliers
        ],
        "winner": (
            gmail_ranked_supplier_to_dict(comparison.winner)
            if comparison.winner is not None
            else None
        ),
        "ranking_reason": comparison.ranking_reason,
        "comparison_warnings": list(comparison.comparison_warnings),
        "comparison_timestamp": comparison.comparison_timestamp,
        "created_at": comparison.created_at,
        "updated_at": comparison.updated_at,
    }


def evaluation_source_hash_for_evaluations(
    evaluations: list[GmailSupplierResponseEvaluation],
) -> str:
    """Hash the exact evaluation source state used for deterministic ranking."""

    payload = [
        {
            "evaluation_id": evaluation.evaluation_id,
            "response_id": evaluation.response_id,
            "tender_reference": evaluation.tender_reference,
            "supplier_name": _trimmed(evaluation.supplier_name),
            "supplier_email": _trimmed(evaluation.supplier_email),
            "evaluation_status": evaluation.evaluation_status,
            "normalized_score": evaluation.normalized_score,
            "mandatory_failures": sorted(evaluation.mandatory_failures),
            "matrix_id": evaluation.matrix_id,
            "matrix_version": evaluation.matrix_version,
            "configuration_hash": evaluation.configuration_hash,
            "ranking_criteria": [
                {
                    "criterion_id": criterion.criterion_id,
                    "evidence_field": criterion.evidence_field,
                    "raw_value": criterion.raw_value,
                    "score": criterion.score,
                    "passed": criterion.passed,
                    "mandatory": criterion.mandatory,
                }
                for criterion in sorted(
                    evaluation.criterion_results,
                    key=lambda item: (
                        item.criterion_id,
                        item.evidence_field or "",
                    ),
                )
            ],
        }
        for evaluation in sorted(evaluations, key=lambda item: item.evaluation_id)
    ]
    return _canonical_hash(payload)


def gmail_ranked_supplier_to_dict(item: GmailRankedSupplier) -> dict[str, Any]:
    """Serialize one ranked supplier."""

    return {
        "rank": item.rank,
        "evaluation_id": item.evaluation_id,
        "response_id": item.response_id,
        "supplier_name": item.supplier_name,
        "supplier_email": item.supplier_email,
        "normalized_score": item.normalized_score,
        "mandatory_failure_count": item.mandatory_failure_count,
        "total_price": item.total_price,
        "currency": item.currency,
        "delivery_days": item.delivery_days,
        "warranty_months": item.warranty_months,
        "response_completeness_score": item.response_completeness_score,
        "ranking_reason": item.ranking_reason,
    }


def _ranking_key(
    evaluation: GmailSupplierResponseEvaluation,
    *,
    price_comparable: bool,
) -> tuple[Any, ...]:
    mandatory_failure_count = len(evaluation.mandatory_failures)
    total_price = _valid_price(_field_value(evaluation, "total_price"))
    delivery_days = _delivery_days(_field_value(evaluation, "delivery_lead_time"))
    warranty_months = _number_from_any(_field_value(evaluation, "warranty"))
    completeness = _criterion_score(evaluation, "response_completeness")
    return (
        1 if mandatory_failure_count else 0,
        mandatory_failure_count,
        -_finite(evaluation.normalized_score),
        total_price if price_comparable and total_price is not None else 0.0,
        delivery_days if delivery_days is not None else math.inf,
        -(warranty_months if warranty_months is not None else -math.inf),
        -(completeness if completeness is not None else -math.inf),
        (evaluation.supplier_email or "").casefold(),
        (evaluation.supplier_name or "").casefold(),
        evaluation.evaluation_id,
    )


def _ranked_supplier(
    rank: int,
    evaluation: GmailSupplierResponseEvaluation,
) -> GmailRankedSupplier:
    total_price = _valid_price(_field_value(evaluation, "total_price"))
    currency = _field_value(evaluation, "currency")
    delivery_days = _delivery_days(_field_value(evaluation, "delivery_lead_time"))
    warranty_months = _number_from_any(_field_value(evaluation, "warranty"))
    completeness = _criterion_score(evaluation, "response_completeness")
    reason = (
        f"Ranked #{rank} by mandatory failures, normalized score, "
        "price when comparable, delivery, warranty, completeness, and stable supplier ID."
    )
    return GmailRankedSupplier(
        rank=rank,
        evaluation_id=evaluation.evaluation_id,
        response_id=evaluation.response_id,
        supplier_name=evaluation.supplier_name,
        supplier_email=evaluation.supplier_email,
        normalized_score=evaluation.normalized_score,
        mandatory_failure_count=len(evaluation.mandatory_failures),
        total_price=total_price,
        currency=str(currency).upper() if isinstance(currency, str) and currency else None,
        delivery_days=delivery_days,
        warranty_months=warranty_months,
        response_completeness_score=completeness,
        ranking_reason=reason,
    )


def _comparison_warnings(evaluations: list[GmailSupplierResponseEvaluation]) -> list[str]:
    warnings: list[str] = []
    if len(evaluations) <= 1:
        warnings.append("Only one supplier evaluation was available; ranking is informational only.")
    if len(evaluations) > 1 and not _price_comparable(evaluations):
        warnings.append(PRICE_WARNING)
    if any(_delivery_days(_field_value(item, "delivery_lead_time")) is None for item in evaluations):
        warnings.append("Delivery tie-break was limited because at least one delivery value is missing.")
    if any(_number_from_any(_field_value(item, "warranty")) is None for item in evaluations):
        warnings.append("Warranty tie-break was limited because at least one warranty value is missing.")
    return _dedupe(warnings)


def _price_comparable(evaluations: list[GmailSupplierResponseEvaluation]) -> bool:
    if len(evaluations) <= 1:
        return False
    prices = [_valid_price(_field_value(item, "total_price")) for item in evaluations]
    currencies = [
        str(_field_value(item, "currency")).upper()
        for item in evaluations
        if _field_value(item, "currency")
    ]
    return (
        all(price is not None for price in prices)
        and len(currencies) == len(evaluations)
        and len(set(currencies)) == 1
    )


def _validate_evaluations(
    evaluations: list[GmailSupplierResponseEvaluation],
    *,
    requested_tender_reference: str | None,
    requested_evaluation_ids: list[str] | None,
) -> None:
    evaluation_ids = [item.evaluation_id for item in evaluations]
    if len(evaluation_ids) != len(set(evaluation_ids)):
        raise GmailSupplierComparisonValidationError("Duplicate evaluation IDs are not allowed.")
    if requested_evaluation_ids and len(requested_evaluation_ids) != len(set(requested_evaluation_ids)):
        raise GmailSupplierComparisonValidationError("Duplicate evaluation IDs are not allowed.")
    for evaluation in evaluations:
        if not evaluation.evaluation_id:
            raise GmailSupplierComparisonValidationError("Evaluation ID is required for comparison.")
        if not evaluation.response_id:
            raise GmailSupplierComparisonValidationError("Response ID is required for comparison.")
    response_ids = [item.response_id for item in evaluations]
    if len(response_ids) != len(set(response_ids)):
        raise GmailSupplierComparisonValidationError(
            "Each supplier response may be represented by only one evaluation."
        )
    _validate_matrix_compatibility(evaluations)
    _validate_tender_consistency(evaluations, requested_tender_reference=requested_tender_reference)
    _validate_evaluation_integrity(evaluations)


def _validate_matrix_compatibility(evaluations: list[GmailSupplierResponseEvaluation]) -> None:
    signatures = {
        (item.matrix_id, item.matrix_version, item.configuration_hash)
        for item in evaluations
    }
    if len(signatures) > 1:
        raise GmailSupplierComparisonValidationError(
            "Selected evaluations use different matrix configurations and cannot be compared."
        )


def _validate_tender_consistency(
    evaluations: list[GmailSupplierResponseEvaluation],
    *,
    requested_tender_reference: str | None,
) -> None:
    missing_tender_ids = [item.evaluation_id for item in evaluations if not item.tender_reference]
    if missing_tender_ids:
        raise GmailSupplierComparisonValidationError(
            "Selected evaluations must include a tender_reference before comparison."
        )
    references = {item.tender_reference for item in evaluations}
    if len(references) > 1:
        raise GmailSupplierComparisonValidationError(
            "Selected evaluations belong to different tenders and cannot be compared."
        )
    if requested_tender_reference and references and requested_tender_reference not in references:
        raise GmailSupplierComparisonValidationError(
            "Requested tender_reference does not match selected evaluations."
        )


def _validate_evaluation_integrity(evaluations: list[GmailSupplierResponseEvaluation]) -> None:
    for evaluation in evaluations:
        if evaluation.evaluation_status not in SUPPORTED_EVALUATION_STATUSES:
            raise GmailSupplierComparisonValidationError(
                f"Unsupported evaluation status for comparison: {evaluation.evaluation_status}."
            )
        if not math.isfinite(evaluation.normalized_score) or not 0 <= evaluation.normalized_score <= 100:
            raise GmailSupplierComparisonValidationError(
                "Evaluation normalized_score must be finite and between 0 and 100."
            )
        price = _field_value(evaluation, "total_price")
        if price is not None and _valid_price(price) is None:
            raise GmailSupplierComparisonValidationError(
                "Evaluation total_price must be finite and non-negative when present."
            )
        delivery = _field_value(evaluation, "delivery_lead_time")
        delivery_days = _delivery_days(delivery)
        if delivery is not None and (delivery_days is None or delivery_days < 0):
            raise GmailSupplierComparisonValidationError(
                "Evaluation delivery value must be finite and non-negative when present."
            )
        warranty = _field_value(evaluation, "warranty")
        warranty_months = _number_from_any(warranty)
        if warranty is not None and (warranty_months is None or warranty_months < 0):
            raise GmailSupplierComparisonValidationError(
                "Evaluation warranty value must be finite and non-negative when present."
            )
        completeness = _criterion_score(evaluation, "response_completeness")
        if completeness is not None and not math.isfinite(completeness):
            raise GmailSupplierComparisonValidationError(
                "Evaluation response completeness score must be finite when present."
            )


def _ranking_reason(price_comparable: bool) -> str:
    price = "including comparable price" if price_comparable else "excluding price when not comparable"
    return (
        "Suppliers are ranked by mandatory-failure status first, then mandatory-failure count, "
        f"normalized score, {price}, delivery lead time, warranty, response completeness, "
        "and stable deterministic tie-breakers."
    )


def _common_tender_reference(evaluations: list[GmailSupplierResponseEvaluation]) -> str | None:
    references = {
        item.tender_reference
        for item in evaluations
        if item.tender_reference
    }
    return next(iter(references)) if len(references) == 1 else None


def _field_value(
    evaluation: GmailSupplierResponseEvaluation,
    field_name: str,
) -> Any:
    for criterion in evaluation.criterion_results:
        if criterion.evidence_field == field_name or criterion.criterion_id == field_name:
            return criterion.raw_value
    return None


def _criterion_score(
    evaluation: GmailSupplierResponseEvaluation,
    criterion_id: str,
) -> float | None:
    for criterion in evaluation.criterion_results:
        if criterion.criterion_id == criterion_id:
            return criterion.score
    return None


def _delivery_days(value: Any) -> float | None:
    if isinstance(value, dict):
        amount = _number_from_any(value.get("value"))
        unit = str(value.get("unit", "days")).lower()
        if amount is None:
            return None
        if "week" in unit:
            return amount * 7
        if "month" in unit:
            return amount * 30
        return amount
    return _number_from_any(value)


def _number_from_any(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    if isinstance(value, str):
        digits = "".join(ch if ch.isdigit() or ch in ".,-" else " " for ch in value)
        for token in digits.split():
            try:
                parsed = float(token.replace(",", "."))
            except ValueError:
                continue
            if math.isfinite(parsed):
                return parsed
    return None


def _valid_price(value: Any) -> float | None:
    price = _number_from_any(value)
    if price is None or price < 0:
        return None
    return price


def _canonical_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def _trimmed(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    return trimmed or None


def _finite(value: float) -> float:
    return value if math.isfinite(value) else 0.0


def _dedupe(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result
