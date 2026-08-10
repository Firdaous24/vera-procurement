"""Models for the EVA orchestration layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class OrchestrationOperation(str, Enum):
    """Supported high-level EVA orchestration operations."""

    PURCHASING_NEED_ANALYSIS = "purchasing_need_analysis"
    SPECIFICATION_GENERATION = "specification_generation"
    SUPPLIER_COMPARISON = "supplier_comparison"
    RECOMMENDATION_GENERATION = "recommendation_generation"


OPERATION_ALIASES = {
    "analyze_purchasing_need": OrchestrationOperation.PURCHASING_NEED_ANALYSIS,
    "need_analysis": OrchestrationOperation.PURCHASING_NEED_ANALYSIS,
    "purchasing_need_analysis": OrchestrationOperation.PURCHASING_NEED_ANALYSIS,
    "generate_specification": OrchestrationOperation.SPECIFICATION_GENERATION,
    "generate_specification_draft": OrchestrationOperation.SPECIFICATION_GENERATION,
    "specification_generation": OrchestrationOperation.SPECIFICATION_GENERATION,
    "compare_suppliers": OrchestrationOperation.SUPPLIER_COMPARISON,
    "supplier_comparison": OrchestrationOperation.SUPPLIER_COMPARISON,
    "generate_recommendation": OrchestrationOperation.RECOMMENDATION_GENERATION,
    "recommendation_generation": OrchestrationOperation.RECOMMENDATION_GENERATION,
}


def normalize_orchestration_operation(
    operation: OrchestrationOperation | str,
) -> OrchestrationOperation:
    """Normalize public operation names and aliases to an orchestration operation."""

    if isinstance(operation, OrchestrationOperation):
        return operation
    normalized = operation.strip().lower().replace("-", "_")
    try:
        return OPERATION_ALIASES[normalized]
    except KeyError as exc:
        raise ValueError(f"Unsupported operation: {operation}") from exc


@dataclass(frozen=True)
class OrchestrationRequest:
    """Request accepted by the EVA orchestrator."""

    text: str
    operation: OrchestrationOperation | str | None = None
    require_validation: bool = False
    validation_type: str | None = None
    requested_by: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OrchestrationDecision:
    """Routing decision made before workflow dispatch."""

    operation: OrchestrationOperation
    inferred: bool
    reason: str
