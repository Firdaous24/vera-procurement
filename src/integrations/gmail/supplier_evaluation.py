"""Deterministic evaluation of persisted Gmail supplier responses."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from src.integrations.gmail.durations import read_days, read_months
from src.integrations.gmail.models import (
    GmailSupplierEvaluationCriterionResult,
    GmailSupplierResponseEvaluation,
    GmailSupplierResponseExtraction,
    GmailSupplierResponseField,
)

DEFAULT_GMAIL_MAX_EVALUATION_CRITERIA = 50
DEFAULT_GMAIL_MAX_EVALUATION_EXPLANATION_CHARS = 500
MIN_GMAIL_MAX_EVALUATION_CRITERIA = 1
MAX_GMAIL_MAX_EVALUATION_CRITERIA = 100
MIN_GMAIL_MAX_EVALUATION_EXPLANATION_CHARS = 100
MAX_GMAIL_MAX_EVALUATION_EXPLANATION_CHARS = 2000

SUPPORTED_EVALUATION_STATUSES = {
    "completed",
    "completed_with_warnings",
    "failed_mandatory",
    "insufficient_data",
}
SUPPORTED_CRITERION_TYPES = {
    "numeric_lower_is_better",
    "numeric_higher_is_better",
    "presence_required",
    "exact_match",
    "allowed_values",
    "maximum_threshold",
    "minimum_threshold",
    "duration_lower_is_better",
}
SUPPORTED_CURRENCIES = {"EUR", "USD", "GBP", "MAD", "CHF"}
COMPUTED_CRITERIA_WITHOUT_FIELD = {"response_completeness"}
SAFE_IDENTIFIER_MAX_LENGTH = 80
MANDATORY_FIELD_IDENTIFIERS = {
    "total_price",
    "source_attachment_ids",
    "attachment_evidence_presence",
    "delivery_lead_time",
    "warranty",
    "payment_terms",
    "offer_validity",
    "currency",
    "incoterm",
    "country_of_origin",
}


class GmailSupplierEvaluationError(RuntimeError):
    """Raised when deterministic Gmail supplier evaluation fails safely."""


class GmailSupplierEvaluationConfigurationError(GmailSupplierEvaluationError):
    """Raised when Gmail supplier evaluation configuration is invalid."""


@dataclass(frozen=True)
class GmailSupplierEvaluationConfig:
    """Validated Gmail supplier evaluation runtime limits."""

    max_criteria: int = DEFAULT_GMAIL_MAX_EVALUATION_CRITERIA
    max_explanation_chars: int = DEFAULT_GMAIL_MAX_EVALUATION_EXPLANATION_CHARS


@dataclass(frozen=True)
class GmailEvaluationCriterion:
    """Configuration for one deterministic evaluation criterion."""

    criterion_id: str
    criterion_name: str
    criterion_type: str
    weight: float
    field_name: str | None = None
    mandatory: bool = False
    target_value: Any = None
    allowed_values: list[Any] = field(default_factory=list)
    maximum: float | None = None
    minimum: float | None = None


@dataclass(frozen=True)
class GmailSupplierEvaluationMatrix:
    """Evaluation matrix used for one deterministic evaluation run."""

    matrix_id: str
    matrix_version: str
    criteria: list[GmailEvaluationCriterion]
    parameters: dict[str, Any] = field(default_factory=dict)


class SupplierResponseEvaluationService:
    """Evaluate persisted Gmail supplier responses with deterministic criteria."""

    def __init__(
        self,
        config: GmailSupplierEvaluationConfig | None = None,
    ) -> None:
        self.config = config or GmailSupplierEvaluationConfig()

    @classmethod
    def from_env(cls) -> "SupplierResponseEvaluationService":
        """Create the evaluation service from environment configuration."""

        return cls(config_from_env())

    def evaluate(
        self,
        response: GmailSupplierResponseExtraction,
        parameters: dict[str, Any] | None = None,
    ) -> GmailSupplierResponseEvaluation:
        """Evaluate one persisted Gmail supplier response."""

        safe_parameters = _normalize_parameters(parameters or {})
        matrix = self._matrix_from_parameters(safe_parameters)
        config_hash = configuration_hash_for_matrix(matrix)
        evaluation_id = evaluation_id_for_response(
            response.response_id,
            matrix.matrix_id,
            matrix.matrix_version,
            config_hash,
        )
        now = datetime.now(UTC).isoformat()
        field_map = {item.field: item for item in response.extracted_fields}
        criterion_results = [
            self._evaluate_criterion(criterion, field_map, response)
            for criterion in matrix.criteria
        ]
        total_score = _finite_score(sum(item.score for item in criterion_results), "total_score")
        maximum_score = _finite_score(
            sum(item.maximum_score for item in criterion_results),
            "maximum_score",
        )
        normalized_score = (
            _finite_score(max(0.0, min(100.0, total_score / maximum_score * 100.0)), "normalized_score")
            if maximum_score > 0
            else 0.0
        )
        mandatory_failures = [
            item.criterion_id
            for item in criterion_results
            if item.mandatory and not item.passed
        ]
        missing_information = _dedupe(
            [
                item.evidence_field or item.criterion_id
                for item in criterion_results
                if item.raw_value is None
            ]
        )
        warnings = _dedupe(
            list(response.warnings)
            + [
                f"Mandatory criterion failed: {criterion_id}."
                for criterion_id in mandatory_failures
            ]
        )
        evaluation_status = _evaluation_status(
            mandatory_failures=mandatory_failures,
            missing_information=missing_information,
            warnings=warnings,
            criterion_results=criterion_results,
        )
        fields = {item.field: item.value for item in response.extracted_fields}
        return GmailSupplierResponseEvaluation(
            evaluation_id=evaluation_id,
            response_id=response.response_id,
            message_id=response.message_id,
            supplier_name=_str_or_none(fields.get("supplier_name")),
            supplier_email=_str_or_none(fields.get("supplier_email")),
            tender_reference=_str_or_none(fields.get("tender_reference")),
            criterion_results=criterion_results,
            total_score=total_score,
            maximum_score=maximum_score,
            normalized_score=normalized_score,
            mandatory_failures=mandatory_failures,
            missing_information=missing_information,
            warnings=warnings,
            evaluation_status=evaluation_status,
            matrix_id=matrix.matrix_id,
            matrix_version=matrix.matrix_version,
            configuration_hash=config_hash,
            evaluated_at=now,
            created_at=now,
            updated_at=now,
        )

    def _matrix_from_parameters(
        self,
        parameters: dict[str, Any],
    ) -> GmailSupplierEvaluationMatrix:
        matrix_id = _safe_identifier(
            parameters.get("matrix_id"),
            default="default_gmail_supplier_matrix",
            name="matrix_id",
        )
        matrix_version = _safe_identifier(
            parameters.get("matrix_version"),
            default="v1",
            name="matrix_version",
        )
        own_criteria = parameters.get("criteria")
        if own_criteria:
            # The matrix lists its own criteria: the usual ones would distort them.
            if not isinstance(own_criteria, list):
                raise GmailSupplierEvaluationConfigurationError("criteria must be a list.")
            criteria = [_criterion_from_mapping(item) for item in own_criteria]
        else:
            criteria = _default_criteria(parameters)
        default_ids = {criterion.criterion_id for criterion in criteria}
        weight_overrides = _weights(parameters.get("criterion_weights"))
        unknown_weight_ids = sorted(set(weight_overrides) - default_ids)
        if unknown_weight_ids:
            raise GmailSupplierEvaluationConfigurationError(
                f"Unknown criterion weight override ID: {unknown_weight_ids[0]}."
            )
        applied_weight_ids: set[str] = set()
        for criterion_id, weight in weight_overrides.items():
            criteria = [
                _replace_weight(criterion, criterion_id, weight)
                for criterion in criteria
            ]
            applied_weight_ids.add(criterion_id)
        if applied_weight_ids != set(weight_overrides):
            raise GmailSupplierEvaluationConfigurationError(
                "Not all criterion weight overrides were applied."
            )
        custom_criteria = parameters.get("custom_criteria") or []
        if custom_criteria:
            if not isinstance(custom_criteria, list):
                raise GmailSupplierEvaluationConfigurationError("custom_criteria must be a list.")
            criteria.extend(_criterion_from_mapping(item) for item in custom_criteria)
        _validate_matrix(criteria, self.config.max_criteria)
        return GmailSupplierEvaluationMatrix(
            matrix_id=matrix_id,
            matrix_version=matrix_version,
            criteria=criteria,
            parameters=parameters,
        )

    def _evaluate_criterion(
        self,
        criterion: GmailEvaluationCriterion,
        field_map: dict[str, GmailSupplierResponseField],
        response: GmailSupplierResponseExtraction,
    ) -> GmailSupplierEvaluationCriterionResult:
        if criterion.criterion_id == "response_completeness":
            return self._evaluate_completeness(criterion, response)
        field = field_map.get(criterion.field_name or criterion.criterion_id)
        raw_value = field.value if field else None
        score, passed, explanation = _score_value(criterion, raw_value)
        return GmailSupplierEvaluationCriterionResult(
            criterion_id=criterion.criterion_id,
            criterion_name=criterion.criterion_name,
            criterion_type=criterion.criterion_type,
            weight=criterion.weight,
            raw_value=raw_value,
            score=round(score, 2),
            maximum_score=criterion.weight,
            passed=passed,
            mandatory=criterion.mandatory,
            evidence_field=criterion.field_name,
            explanation=_sanitize_explanation(explanation, self.config.max_explanation_chars),
        )

    def _evaluate_completeness(
        self,
        criterion: GmailEvaluationCriterion,
        response: GmailSupplierResponseExtraction,
    ) -> GmailSupplierEvaluationCriterionResult:
        required = [
            "supplier_email",
            "tender_reference",
            "quotation_reference",
            "currency",
            "total_price",
            "delivery_lead_time",
            "warranty",
        ]
        missing = [item for item in required if item in response.missing_fields]
        ratio = (len(required) - len(missing)) / len(required)
        score = round(criterion.weight * ratio, 2)
        return GmailSupplierEvaluationCriterionResult(
            criterion_id=criterion.criterion_id,
            criterion_name=criterion.criterion_name,
            criterion_type=criterion.criterion_type,
            weight=criterion.weight,
            raw_value={"required": required, "missing": missing},
            score=score,
            maximum_score=criterion.weight,
            passed=not missing,
            mandatory=criterion.mandatory,
            evidence_field=None,
            explanation=_sanitize_explanation(
                "Response completeness is "
                f"{round(ratio * 100.0, 2)}%; missing: {', '.join(missing) or 'none'}.",
                self.config.max_explanation_chars,
            ),
        )


def config_from_env() -> GmailSupplierEvaluationConfig:
    """Load and validate Gmail supplier evaluation configuration."""

    return GmailSupplierEvaluationConfig(
        max_criteria=_int_from_env(
            "GMAIL_MAX_EVALUATION_CRITERIA",
            DEFAULT_GMAIL_MAX_EVALUATION_CRITERIA,
            MIN_GMAIL_MAX_EVALUATION_CRITERIA,
            MAX_GMAIL_MAX_EVALUATION_CRITERIA,
        ),
        max_explanation_chars=_int_from_env(
            "GMAIL_MAX_EVALUATION_EXPLANATION_CHARS",
            DEFAULT_GMAIL_MAX_EVALUATION_EXPLANATION_CHARS,
            MIN_GMAIL_MAX_EVALUATION_EXPLANATION_CHARS,
            MAX_GMAIL_MAX_EVALUATION_EXPLANATION_CHARS,
        ),
    )


def evaluation_id_for_response(
    response_id: str,
    matrix_id: str,
    matrix_version: str,
    configuration_hash: str,
) -> str:
    """Return a deterministic evaluation ID for one response and matrix config."""

    digest = hashlib.sha256(
        f"{response_id}:{matrix_id}:{matrix_version}:{configuration_hash}".encode("utf-8")
    ).hexdigest()[:24]
    return f"GSE-{digest}"


def configuration_hash_for_matrix(matrix: GmailSupplierEvaluationMatrix) -> str:
    """Return a stable hash for a matrix and its normalized parameters."""

    payload = {
        "matrix_id": matrix.matrix_id,
        "matrix_version": matrix.matrix_version,
        "criteria": [
            {
                "criterion_id": item.criterion_id,
                "criterion_name": item.criterion_name,
                "criterion_type": item.criterion_type,
                "weight": item.weight,
                "field_name": item.field_name,
                "mandatory": item.mandatory,
                "target_value": item.target_value,
                "allowed_values": item.allowed_values,
                "maximum": item.maximum,
                "minimum": item.minimum,
            }
            for item in matrix.criteria
        ],
        "parameters": matrix.parameters,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def gmail_supplier_response_evaluation_to_dict(
    evaluation: GmailSupplierResponseEvaluation,
) -> dict[str, Any]:
    """Serialize a Gmail supplier evaluation without secrets or bytes."""

    return {
        "evaluation_id": evaluation.evaluation_id,
        "response_id": evaluation.response_id,
        "message_id": evaluation.message_id,
        "supplier_name": evaluation.supplier_name,
        "supplier_email": evaluation.supplier_email,
        "tender_reference": evaluation.tender_reference,
        "criterion_results": [
            {
                "criterion_id": item.criterion_id,
                "criterion_name": item.criterion_name,
                "criterion_type": item.criterion_type,
                "weight": item.weight,
                "raw_value": item.raw_value,
                "score": item.score,
                "maximum_score": item.maximum_score,
                "passed": item.passed,
                "mandatory": item.mandatory,
                "evidence_field": item.evidence_field,
                "explanation": item.explanation,
            }
            for item in evaluation.criterion_results
        ],
        "total_score": evaluation.total_score,
        "maximum_score": evaluation.maximum_score,
        "normalized_score": evaluation.normalized_score,
        "mandatory_failures": list(evaluation.mandatory_failures),
        "missing_information": list(evaluation.missing_information),
        "warnings": list(evaluation.warnings),
        "evaluation_status": evaluation.evaluation_status,
        "matrix_id": evaluation.matrix_id,
        "matrix_version": evaluation.matrix_version,
        "configuration_hash": evaluation.configuration_hash,
        "evaluated_at": evaluation.evaluated_at,
        "created_at": evaluation.created_at,
        "updated_at": evaluation.updated_at,
    }


def _default_criteria(parameters: dict[str, Any]) -> list[GmailEvaluationCriterion]:
    budget = _optional_non_negative_float(parameters.get("budget"), "budget")
    maximum_price = _optional_non_negative_float(parameters.get("maximum_price"), "maximum_price")
    currency = _optional_currency(parameters.get("currency"))
    maximum_delivery_days = _optional_non_negative_float(
        parameters.get("maximum_delivery_days"),
        "maximum_delivery_days",
    )
    minimum_warranty_months = _optional_non_negative_float(
        parameters.get("minimum_warranty_months"),
        "minimum_warranty_months",
    )
    required_incoterms = _optional_string_list(parameters.get("required_incoterms"), uppercase=True)
    required_country = _str_or_none(parameters.get("required_country_of_origin"))
    mandatory_fields = set(_mandatory_fields(parameters.get("mandatory_fields")))

    price_maximum = maximum_price if maximum_price is not None else budget
    price_type = "maximum_threshold" if price_maximum is not None else "presence_required"
    criteria = [
        GmailEvaluationCriterion(
            "total_price",
            "Commercial price",
            price_type,
            35.0,
            field_name="total_price",
            mandatory="total_price" in mandatory_fields or price_maximum is not None,
            maximum=price_maximum,
        ),
        GmailEvaluationCriterion(
            "attachment_evidence_presence",
            "Attachment evidence presence",
            "presence_required",
            20.0,
            field_name="source_attachment_ids",
            mandatory=(
                "source_attachment_ids" in mandatory_fields
                or "attachment_evidence_presence" in mandatory_fields
            ),
        ),
        GmailEvaluationCriterion(
            "delivery_lead_time",
            "Delivery lead time",
            "duration_lower_is_better" if maximum_delivery_days is not None else "presence_required",
            15.0,
            field_name="delivery_lead_time",
            mandatory="delivery_lead_time" in mandatory_fields or maximum_delivery_days is not None,
            maximum=maximum_delivery_days,
        ),
        GmailEvaluationCriterion(
            "warranty",
            "Warranty",
            "minimum_threshold" if minimum_warranty_months is not None else "presence_required",
            10.0,
            field_name="warranty",
            mandatory="warranty" in mandatory_fields or minimum_warranty_months is not None,
            minimum=minimum_warranty_months,
        ),
        GmailEvaluationCriterion(
            "payment_terms",
            "Payment terms",
            "presence_required",
            5.0,
            field_name="payment_terms",
            mandatory="payment_terms" in mandatory_fields,
        ),
        GmailEvaluationCriterion(
            "offer_validity",
            "Offer validity",
            "presence_required",
            5.0,
            field_name="offer_validity",
            mandatory="offer_validity" in mandatory_fields,
        ),
        GmailEvaluationCriterion(
            "response_completeness",
            "Supplier completeness",
            "presence_required",
            10.0,
        ),
    ]
    if currency:
        criteria.append(
            GmailEvaluationCriterion(
                "currency",
                "Required currency",
                "exact_match",
                5.0,
                field_name="currency",
                mandatory=True,
                target_value=currency,
            )
        )
    if required_incoterms:
        criteria.append(
            GmailEvaluationCriterion(
                "incoterm",
                "Required Incoterm",
                "allowed_values",
                5.0,
                field_name="incoterm",
                mandatory=True,
                allowed_values=required_incoterms,
            )
        )
    if required_country:
        criteria.append(
            GmailEvaluationCriterion(
                "country_of_origin",
                "Required country of origin",
                "exact_match",
                5.0,
                field_name="country_of_origin",
                mandatory=True,
                target_value=required_country,
            )
        )
    return criteria


def _score_value(
    criterion: GmailEvaluationCriterion,
    raw_value: Any,
) -> tuple[float, bool, str]:
    if raw_value is None or raw_value == "" or raw_value == []:
        return 0.0, False, f"{criterion.criterion_name} is missing."
    if criterion.criterion_type == "presence_required":
        return criterion.weight, True, f"{criterion.criterion_name} is present."
    if criterion.criterion_type == "exact_match":
        passed = str(raw_value).strip().casefold() == str(criterion.target_value).strip().casefold()
        return (
            criterion.weight if passed else 0.0,
            passed,
            f"{criterion.criterion_name} {'matches' if passed else 'does not match'} the required value.",
        )
    if criterion.criterion_type == "allowed_values":
        allowed = {str(item).strip().casefold() for item in criterion.allowed_values}
        passed = str(raw_value).strip().casefold() in allowed
        return (
            criterion.weight if passed else 0.0,
            passed,
            f"{criterion.criterion_name} {'is' if passed else 'is not'} in the allowed values.",
        )
    if criterion.criterion_type in {"maximum_threshold", "numeric_lower_is_better"}:
        value = _numeric_value(raw_value)
        maximum = criterion.maximum
        if value is None or maximum is None:
            return 0.0, False, f"{criterion.criterion_name} cannot be compared safely."
        passed = value <= maximum
        score = criterion.weight if passed else 0.0
        return score, passed, f"{criterion.criterion_name} is {value}, maximum accepted is {maximum}."
    if criterion.criterion_type in {"minimum_threshold", "numeric_higher_is_better"}:
        # "3 ans" is 36 months, not 3.
        read = read_months if criterion.field_name == "warranty" else _numeric_value
        value = read(raw_value)
        minimum = criterion.minimum
        if value is None or minimum is None:
            return 0.0, False, f"{criterion.criterion_name} cannot be compared safely."
        passed = value >= minimum
        score = criterion.weight if passed else 0.0
        return score, passed, f"{criterion.criterion_name} is {value}, minimum required is {minimum}."
    if criterion.criterion_type == "duration_lower_is_better":
        days = read_days(raw_value)
        maximum = criterion.maximum
        if days is None or maximum is None:
            return 0.0, False, f"{criterion.criterion_name} cannot be compared safely."
        passed = days <= maximum
        return (
            criterion.weight if passed else 0.0,
            passed,
            f"{criterion.criterion_name} is {days} days, maximum accepted is {maximum} days.",
        )
    raise GmailSupplierEvaluationConfigurationError(
        f"Unsupported criterion type: {criterion.criterion_type}."
    )


def _criterion_from_mapping(data: Any) -> GmailEvaluationCriterion:
    if not isinstance(data, dict):
        raise GmailSupplierEvaluationConfigurationError("Each custom criterion must be an object.")
    return GmailEvaluationCriterion(
        criterion_id=_safe_identifier(data.get("criterion_id"), default=None, name="criterion_id"),
        criterion_name=_required_string(data.get("criterion_name"), "criterion_name"),
        criterion_type=_required_string(data.get("criterion_type"), "criterion_type"),
        weight=_positive_float(data.get("weight"), "weight"),
        field_name=_str_or_none(data.get("field_name")),
        mandatory=bool(data.get("mandatory", False)),
        target_value=data.get("target_value"),
        allowed_values=_allowed_values(data.get("allowed_values")),
        maximum=_optional_non_negative_float(data.get("maximum"), "maximum"),
        minimum=_optional_non_negative_float(data.get("minimum"), "minimum"),
    )


def _validate_matrix(criteria: list[GmailEvaluationCriterion], max_criteria: int) -> None:
    if not criteria:
        raise GmailSupplierEvaluationConfigurationError("At least one criterion is required.")
    if len(criteria) > max_criteria:
        raise GmailSupplierEvaluationConfigurationError(
            f"Evaluation matrix cannot exceed {max_criteria} criteria."
        )
    seen: set[str] = set()
    for criterion in criteria:
        if criterion.criterion_id in seen:
            raise GmailSupplierEvaluationConfigurationError(
                f"Duplicate criterion ID: {criterion.criterion_id}."
            )
        seen.add(criterion.criterion_id)
        if criterion.criterion_type not in SUPPORTED_CRITERION_TYPES:
            raise GmailSupplierEvaluationConfigurationError(
                f"Unsupported criterion type: {criterion.criterion_type}."
            )
        if criterion.weight <= 0:
            raise GmailSupplierEvaluationConfigurationError("Criterion weights must be positive.")
        _validate_criterion_shape(criterion)
    if sum(item.weight for item in criteria) <= 0:
        raise GmailSupplierEvaluationConfigurationError("Total criterion weight must be positive.")


def _validate_criterion_shape(criterion: GmailEvaluationCriterion) -> None:
    needs_field = criterion.criterion_id not in COMPUTED_CRITERIA_WITHOUT_FIELD
    if needs_field and not criterion.field_name:
        raise GmailSupplierEvaluationConfigurationError(
            f"{criterion.criterion_id} requires field_name."
        )
    if criterion.criterion_type == "maximum_threshold":
        if criterion.maximum is None:
            raise GmailSupplierEvaluationConfigurationError(
                f"{criterion.criterion_id} requires maximum."
            )
    elif criterion.criterion_type == "minimum_threshold":
        if criterion.minimum is None:
            raise GmailSupplierEvaluationConfigurationError(
                f"{criterion.criterion_id} requires minimum."
            )
    elif criterion.criterion_type == "numeric_lower_is_better":
        if criterion.maximum is None:
            raise GmailSupplierEvaluationConfigurationError(
                f"{criterion.criterion_id} requires maximum or an explicit numeric target."
            )
    elif criterion.criterion_type == "numeric_higher_is_better":
        if criterion.minimum is None:
            raise GmailSupplierEvaluationConfigurationError(
                f"{criterion.criterion_id} requires minimum or an explicit numeric target."
            )
    elif criterion.criterion_type == "duration_lower_is_better":
        if criterion.maximum is None:
            raise GmailSupplierEvaluationConfigurationError(
                f"{criterion.criterion_id} requires maximum."
            )
    elif criterion.criterion_type == "exact_match":
        if _str_or_none(criterion.target_value) is None:
            raise GmailSupplierEvaluationConfigurationError(
                f"{criterion.criterion_id} requires target_value."
            )
    elif criterion.criterion_type == "allowed_values":
        if not criterion.allowed_values:
            raise GmailSupplierEvaluationConfigurationError(
                f"{criterion.criterion_id} requires non-empty allowed_values."
            )
    elif criterion.criterion_type == "presence_required":
        return


def _evaluation_status(
    *,
    mandatory_failures: list[str],
    missing_information: list[str],
    warnings: list[str],
    criterion_results: list[GmailSupplierEvaluationCriterionResult],
) -> str:
    if mandatory_failures:
        return "failed_mandatory"
    if all(item.raw_value is None for item in criterion_results):
        return "insufficient_data"
    if missing_information or warnings:
        return "completed_with_warnings"
    return "completed"


def _normalize_parameters(parameters: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(parameters)
    if "currency" in normalized:
        normalized["currency"] = _optional_currency(normalized.get("currency"))
    if "required_incoterms" in normalized:
        normalized["required_incoterms"] = _optional_string_list(
            normalized.get("required_incoterms"),
            uppercase=True,
        )
    if "mandatory_fields" in normalized:
        normalized["mandatory_fields"] = _mandatory_fields(normalized.get("mandatory_fields"))
    return normalized


def _weights(value: Any) -> dict[str, float]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise GmailSupplierEvaluationConfigurationError("criterion_weights must be an object.")
    weights: dict[str, float] = {}
    for key, weight in value.items():
        criterion_id = _safe_identifier(key, default=None, name="criterion_id")
        if criterion_id in weights:
            raise GmailSupplierEvaluationConfigurationError(
                f"Duplicate criterion weight override ID: {criterion_id}."
            )
        weights[criterion_id] = _positive_float(weight, "weight")
    return weights


def _replace_weight(
    criterion: GmailEvaluationCriterion,
    criterion_id: str,
    weight: float,
) -> GmailEvaluationCriterion:
    if criterion.criterion_id != criterion_id:
        return criterion
    return GmailEvaluationCriterion(
        criterion_id=criterion.criterion_id,
        criterion_name=criterion.criterion_name,
        criterion_type=criterion.criterion_type,
        weight=weight,
        field_name=criterion.field_name,
        mandatory=criterion.mandatory,
        target_value=criterion.target_value,
        allowed_values=criterion.allowed_values,
        maximum=criterion.maximum,
        minimum=criterion.minimum,
    )


def _numeric_value(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    if isinstance(value, str):
        match = re.search(r"\d+(?:[.,]\d+)?", value)
        if match:
            parsed = float(match.group(0).replace(",", "."))
            return parsed if math.isfinite(parsed) else None
    return None


def _optional_currency(value: Any) -> str | None:
    currency = _str_or_none(value)
    if currency is None:
        return None
    token = currency.upper()
    if token not in SUPPORTED_CURRENCIES:
        raise GmailSupplierEvaluationConfigurationError(
            f"Unsupported currency: {currency}."
        )
    return token


def _optional_string_list(value: Any, *, uppercase: bool) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise GmailSupplierEvaluationConfigurationError("Expected a list of strings.")
    result: list[str] = []
    for item in value:
        text = _required_string(item, "list item")
        result.append(text.upper() if uppercase else text)
    return _dedupe(result)


def _mandatory_fields(value: Any) -> list[str]:
    fields = _optional_string_list(value, uppercase=False)
    unknown = sorted(set(fields) - MANDATORY_FIELD_IDENTIFIERS)
    if unknown:
        raise GmailSupplierEvaluationConfigurationError(
            f"Unknown mandatory field: {unknown[0]}."
        )
    return fields


def _allowed_values(value: Any) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise GmailSupplierEvaluationConfigurationError("allowed_values must be a list.")
    normalized: list[str] = []
    for item in value:
        normalized.append(_required_string(item, "allowed_values item"))
    return _dedupe(normalized)


def _optional_non_negative_float(value: Any, name: str) -> float | None:
    if value is None or value == "":
        return None
    parsed = _float(value, name)
    if parsed < 0:
        raise GmailSupplierEvaluationConfigurationError(f"{name} must be non-negative.")
    return parsed


def _positive_float(value: Any, name: str) -> float:
    parsed = _float(value, name)
    if parsed <= 0:
        raise GmailSupplierEvaluationConfigurationError(f"{name} must be positive.")
    return parsed


def _float(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise GmailSupplierEvaluationConfigurationError(f"{name} must be numeric.")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise GmailSupplierEvaluationConfigurationError(f"{name} must be numeric.") from exc
    if not math.isfinite(parsed):
        raise GmailSupplierEvaluationConfigurationError(f"{name} must be finite.")
    return parsed


def _required_string(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GmailSupplierEvaluationConfigurationError(f"{name} must be a non-empty string.")
    return value.strip()


def _safe_identifier(value: Any, *, default: str | None, name: str) -> str:
    if value is None:
        if default is None:
            raise GmailSupplierEvaluationConfigurationError(
                f"{name} must be a non-empty string."
            )
        value = default
    identifier = _required_string(value, name)
    if len(identifier) > SAFE_IDENTIFIER_MAX_LENGTH:
        raise GmailSupplierEvaluationConfigurationError(
            f"{name} must be {SAFE_IDENTIFIER_MAX_LENGTH} characters or fewer."
        )
    if re.search(r"[\x00-\x1f\x7f]", identifier):
        raise GmailSupplierEvaluationConfigurationError(
            f"{name} must not contain control characters."
        )
    return identifier


def _str_or_none(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _sanitize_explanation(value: str, max_chars: int) -> str:
    sanitized = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", value)
    sanitized = re.sub(r"\s+", " ", sanitized).strip()
    return sanitized[:max_chars]


def _finite_score(value: float, name: str) -> float:
    if not math.isfinite(value):
        raise GmailSupplierEvaluationConfigurationError(f"{name} must be finite.")
    return round(value, 2)


def _int_from_env(name: str, default: int, minimum: int, maximum: int) -> int:
    raw_value = os.getenv(name, str(default)).strip()
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise GmailSupplierEvaluationConfigurationError(
            f"{name} must be an integer between {minimum} and {maximum}."
        ) from exc
    if not minimum <= value <= maximum:
        raise GmailSupplierEvaluationConfigurationError(
            f"{name} must be between {minimum} and {maximum}."
        )
    return value


def _dedupe(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result
