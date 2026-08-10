"""Rule-based orchestration for EVA LangGraph workflows."""

from __future__ import annotations

import logging
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Protocol

from src.services.models import EVAResponse
from src.validation import ValidationRequest, ValidationService
from src.workflows import (
    EVARecommendationWorkflow,
    EVAPurchasingNeedWorkflow,
    EVASpecificationGenerationWorkflow,
    EVASupplierComparisonWorkflow,
)

from .history import OrchestrationEvent, OrchestrationRun, OrchestrationRunStatus
from .models import (
    OrchestrationDecision,
    OrchestrationOperation,
    OrchestrationRequest,
    normalize_orchestration_operation,
)

logger = logging.getLogger(__name__)


class OrchestrationHistoryRepository(Protocol):
    """Persistence boundary for orchestration history."""

    def save_run(self, run: OrchestrationRun) -> None:
        """Persist a new run."""

    def update_run(self, run: OrchestrationRun) -> None:
        """Update a run."""

    def save_event(self, event: OrchestrationEvent) -> None:
        """Persist a run event."""


class EVAOrchestrator:
    """Single entry point that routes user requests to EVA workflows."""

    def __init__(
        self,
        *,
        need_analysis_workflow: EVAPurchasingNeedWorkflow,
        specification_workflow: EVASpecificationGenerationWorkflow,
        supplier_comparison_workflow: EVASupplierComparisonWorkflow,
        recommendation_workflow: EVARecommendationWorkflow,
        validation_service: ValidationService | None = None,
        history_repository: OrchestrationHistoryRepository | None = None,
    ) -> None:
        self.need_analysis_workflow = need_analysis_workflow
        self.specification_workflow = specification_workflow
        self.supplier_comparison_workflow = supplier_comparison_workflow
        self.recommendation_workflow = recommendation_workflow
        self.validation_service = validation_service
        self.history_repository = history_repository

    def run(self, request: OrchestrationRequest) -> EVAResponse:
        """Route a request to the selected workflow and return its EVA response."""

        if not request.text or not request.text.strip():
            raise ValueError("text must not be empty")

        tracker = _RunTracker(self.history_repository, request)
        tracker.event(
            "request_received",
            {
                "requested_operation": _operation_value(request.operation),
                "validation_requested": request.require_validation,
            },
        )
        try:
            decision = self.determine_operation(request)
            workflow_name = _workflow_name(decision.operation)
            tracker.mark_routed(decision, workflow_name)
            tracker.event(
                "operation_selected",
                {
                    "selected_operation": decision.operation.value,
                    "inferred": decision.inferred,
                    "reason": decision.reason,
                },
            )
            logger.info(
                "Orchestrator dispatch operation=%s inferred=%s reason=%s",
                decision.operation.value,
                decision.inferred,
                decision.reason,
            )
            tracker.event(
                "workflow_started",
                {
                    "workflow_name": workflow_name,
                    "operation": decision.operation.value,
                },
            )
            response = self._dispatch(decision.operation, request.text.strip())
            tracker.event(
                "workflow_completed",
                {
                    "response_request_id": response.metadata.request_id,
                    "source_count": len(response.source_ids),
                    "confidence_score": response.confidence_score,
                },
            )
            response = self._with_orchestration_metadata(response, decision)
            if request.require_validation:
                response = self._with_validation(response, request, decision)
                validation_id = response.metadata_extra["validation"]["validation_id"]
                tracker.mark_validation_created(validation_id)
            if tracker.enabled:
                response = _with_run_id(response, tracker.run_id)
            tracker.complete(response)
            return response
        except Exception as exc:
            tracker.fail(exc)
            raise

    def determine_operation(
        self,
        request: OrchestrationRequest,
    ) -> OrchestrationDecision:
        """Determine the workflow operation using explicit or rule-based routing."""

        if request.operation is not None:
            operation = normalize_orchestration_operation(request.operation)
            return OrchestrationDecision(
                operation=operation,
                inferred=False,
                reason="operation_provided",
            )
        return self._infer_operation(request.text)

    def _dispatch(
        self,
        operation: OrchestrationOperation,
        text: str,
    ) -> EVAResponse:
        if operation == OrchestrationOperation.PURCHASING_NEED_ANALYSIS:
            return self.need_analysis_workflow.analyze_purchasing_need(text)
        if operation == OrchestrationOperation.SPECIFICATION_GENERATION:
            return self.specification_workflow.generate_specification_draft(text)
        if operation == OrchestrationOperation.SUPPLIER_COMPARISON:
            return self.supplier_comparison_workflow.compare_suppliers(text)
        if operation == OrchestrationOperation.RECOMMENDATION_GENERATION:
            return self.recommendation_workflow.generate_recommendation(text)
        raise ValueError(f"Unsupported operation: {operation}")

    def _infer_operation(self, text: str) -> OrchestrationDecision:
        normalized = text.lower()

        if _contains_any(
            normalized,
            ("recommend", "recommendation", "award", "select supplier", "decision"),
        ):
            return OrchestrationDecision(
                operation=OrchestrationOperation.RECOMMENDATION_GENERATION,
                inferred=True,
                reason="matched_recommendation_keywords",
            )
        if _contains_any(
            normalized,
            ("compare", "comparison", "rank suppliers", "supplier offers", "offers"),
        ):
            return OrchestrationDecision(
                operation=OrchestrationOperation.SUPPLIER_COMPARISON,
                inferred=True,
                reason="matched_supplier_comparison_keywords",
            )
        if _contains_any(
            normalized,
            ("specification", "specifications", "rfp", "rfq", "scope of work"),
        ):
            return OrchestrationDecision(
                operation=OrchestrationOperation.SPECIFICATION_GENERATION,
                inferred=True,
                reason="matched_specification_keywords",
            )
        return OrchestrationDecision(
            operation=OrchestrationOperation.PURCHASING_NEED_ANALYSIS,
            inferred=True,
            reason="defaulted_to_purchasing_need_analysis",
        )

    @staticmethod
    def _with_orchestration_metadata(
        response: EVAResponse,
        decision: OrchestrationDecision,
    ) -> EVAResponse:
        return EVAResponse(
            metadata=response.metadata,
            generated_text=response.generated_text,
            llm_response=response.llm_response,
            context_package=response.context_package,
            prompt_package=response.prompt_package,
            source_ids=response.source_ids,
            confidence_score=response.confidence_score,
            warnings=response.warnings,
            metadata_extra={
                **response.metadata_extra,
                "orchestration": {
                    "operation": decision.operation.value,
                    "inferred": decision.inferred,
                    "reason": decision.reason,
                },
            },
        )

    def _with_validation(
        self,
        response: EVAResponse,
        request: OrchestrationRequest,
        decision: OrchestrationDecision,
    ) -> EVAResponse:
        if self.validation_service is None:
            raise ValueError(
                "validation_service is required when validation is requested"
            )

        validation_type = request.validation_type or decision.operation.value
        record = self.validation_service.create_validation_record(
            ValidationRequest(
                target_id=response.metadata.request_id,
                validation_type=validation_type,
                requested_by=request.requested_by,
                summary=f"Human validation required for {decision.operation.value}.",
                eva_response=_response_validation_snapshot(response),
                metadata={
                    **request.metadata,
                    "orchestration_operation": decision.operation.value,
                    "orchestration_inferred": decision.inferred,
                },
            )
        )
        return self.validation_service.attach_validation_to_response(response, record)


def _contains_any(text: str, needles: tuple[str, ...]) -> bool:
    return any(needle in text for needle in needles)


def _response_validation_snapshot(response: EVAResponse) -> dict[str, object]:
    return {
        "request_id": response.metadata.request_id,
        "operation": response.metadata.operation,
        "prompt_type": response.metadata.prompt_type,
        "generated_text": response.generated_text,
        "source_ids": list(response.source_ids),
        "confidence_score": response.confidence_score,
        "metadata_extra": dict(response.metadata_extra),
    }


def _workflow_name(operation: OrchestrationOperation) -> str:
    return {
        OrchestrationOperation.PURCHASING_NEED_ANALYSIS: "EVAPurchasingNeedWorkflow",
        OrchestrationOperation.SPECIFICATION_GENERATION: (
            "EVASpecificationGenerationWorkflow"
        ),
        OrchestrationOperation.SUPPLIER_COMPARISON: "EVASupplierComparisonWorkflow",
        OrchestrationOperation.RECOMMENDATION_GENERATION: "EVARecommendationWorkflow",
    }[operation]


def _operation_value(operation: OrchestrationOperation | str | None) -> str | None:
    if operation is None:
        return None
    if isinstance(operation, OrchestrationOperation):
        return operation.value
    return str(operation)


def _with_run_id(response: EVAResponse, run_id: str) -> EVAResponse:
    return EVAResponse(
        metadata=response.metadata,
        generated_text=response.generated_text,
        llm_response=response.llm_response,
        context_package=response.context_package,
        prompt_package=response.prompt_package,
        source_ids=response.source_ids,
        confidence_score=response.confidence_score,
        warnings=response.warnings,
        metadata_extra={**response.metadata_extra, "run_id": run_id},
    )


class _RunTracker:
    def __init__(
        self,
        repository: OrchestrationHistoryRepository | None,
        request: OrchestrationRequest,
    ) -> None:
        self.repository = repository
        self.run_id = str(uuid.uuid4())
        self.sequence = 0
        now = _utc_now()
        self.run = OrchestrationRun(
            run_id=self.run_id,
            request_text=request.text,
            requested_operation=_operation_value(request.operation),
            selected_operation=None,
            inferred=None,
            routing_reason=None,
            workflow_name=None,
            request_metadata=dict(request.metadata),
            validation_requested=request.require_validation,
            validation_id=None,
            response_request_id=None,
            source_ids=[],
            confidence_score=None,
            status=OrchestrationRunStatus.STARTED,
            error_type=None,
            error_message=None,
            created_at=now,
            updated_at=now,
        )
        if self.repository is not None:
            self.repository.save_run(self.run)

    @property
    def enabled(self) -> bool:
        return self.repository is not None

    def mark_routed(
        self,
        decision: OrchestrationDecision,
        workflow_name: str,
    ) -> None:
        self.run = replace(
            self.run,
            selected_operation=decision.operation.value,
            inferred=decision.inferred,
            routing_reason=decision.reason,
            workflow_name=workflow_name,
            updated_at=_utc_now(),
        )
        self._update()

    def mark_validation_created(self, validation_id: str) -> None:
        self.run = replace(
            self.run,
            validation_id=validation_id,
            updated_at=_utc_now(),
        )
        self._update()
        self.event("validation_created", {"validation_id": validation_id})

    def complete(self, response: EVAResponse) -> None:
        self.run = replace(
            self.run,
            response_request_id=response.metadata.request_id,
            source_ids=list(response.source_ids),
            confidence_score=response.confidence_score,
            status=OrchestrationRunStatus.COMPLETED,
            updated_at=_utc_now(),
        )
        self._update()
        self.event(
            "run_completed",
            {
                "response_request_id": response.metadata.request_id,
                "validation_id": self.run.validation_id,
            },
        )

    def fail(self, exc: Exception) -> None:
        self.run = replace(
            self.run,
            status=OrchestrationRunStatus.FAILED,
            error_type=type(exc).__name__,
            error_message=str(exc),
            updated_at=_utc_now(),
        )
        self._update()
        self.event(
            "run_failed",
            {
                "error_type": type(exc).__name__,
                "error_message": str(exc),
            },
        )

    def event(self, event_type: str, payload: dict[str, object]) -> None:
        if self.repository is None:
            return
        self.sequence += 1
        self.repository.save_event(
            OrchestrationEvent(
                event_id=str(uuid.uuid4()),
                run_id=self.run_id,
                event_type=event_type,
                created_at=_utc_now(),
                sequence=self.sequence,
                payload=dict(payload),
            )
        )

    def _update(self) -> None:
        if self.repository is not None:
            self.repository.update_run(self.run)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
