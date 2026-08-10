import unittest

from tests.test_api import make_response

from src.orchestrator import (
    EVAOrchestrator,
    OrchestrationEvent,
    OrchestrationOperation,
    OrchestrationRequest,
    OrchestrationRun,
    OrchestrationRunStatus,
)
from src.validation import ValidationService, ValidationStatus


class FakeNeedWorkflow:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def analyze_purchasing_need(self, text: str):
        self.calls.append(text)
        return make_response(
            "analyze_purchasing_need",
            "purchasing_need_analysis",
            text,
        )


class FakeSpecificationWorkflow:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def generate_specification_draft(self, text: str):
        self.calls.append(text)
        return make_response(
            "generate_specification_draft",
            "specification_generation",
            text,
        )


class FakeSupplierComparisonWorkflow:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def compare_suppliers(self, text: str):
        self.calls.append(text)
        return make_response("compare_suppliers", "supplier_comparison", text)


class FakeRecommendationWorkflow:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def generate_recommendation(self, text: str):
        self.calls.append(text)
        return make_response(
            "generate_recommendation",
            "recommendation_generation",
            text,
        )


class FailingNeedWorkflow:
    def analyze_purchasing_need(self, text: str):
        raise RuntimeError("workflow failed")


class FakeHistoryRepository:
    def __init__(self) -> None:
        self.runs: dict[str, OrchestrationRun] = {}
        self.events: list[OrchestrationEvent] = []

    def save_run(self, run: OrchestrationRun) -> None:
        self.runs[run.run_id] = run

    def update_run(self, run: OrchestrationRun) -> None:
        self.runs[run.run_id] = run

    def save_event(self, event: OrchestrationEvent) -> None:
        self.events.append(event)


class EVAOrchestratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.need = FakeNeedWorkflow()
        self.specification = FakeSpecificationWorkflow()
        self.suppliers = FakeSupplierComparisonWorkflow()
        self.recommendation = FakeRecommendationWorkflow()
        self.orchestrator = EVAOrchestrator(
            need_analysis_workflow=self.need,  # type: ignore[arg-type]
            specification_workflow=self.specification,  # type: ignore[arg-type]
            supplier_comparison_workflow=self.suppliers,  # type: ignore[arg-type]
            recommendation_workflow=self.recommendation,  # type: ignore[arg-type]
        )

    def test_dispatches_explicit_operation(self) -> None:
        response = self.orchestrator.run(
            OrchestrationRequest(
                operation=OrchestrationOperation.SPECIFICATION_GENERATION,
                text="Draft a specification for laptops",
            )
        )

        self.assertEqual(self.specification.calls, ["Draft a specification for laptops"])
        self.assertEqual(response.metadata.prompt_type, "specification_generation")
        self.assertEqual(
            response.metadata_extra["orchestration"]["operation"],
            "specification_generation",
        )
        self.assertFalse(response.metadata_extra["orchestration"]["inferred"])
        self.assertNotIn("validation", response.metadata_extra)

    def test_infers_supplier_comparison(self) -> None:
        response = self.orchestrator.run(
            OrchestrationRequest(text="Compare supplier offers for the laptop tender")
        )

        self.assertEqual(self.suppliers.calls, ["Compare supplier offers for the laptop tender"])
        self.assertEqual(response.metadata.prompt_type, "supplier_comparison")
        self.assertTrue(response.metadata_extra["orchestration"]["inferred"])

    def test_infers_recommendation(self) -> None:
        response = self.orchestrator.run(
            OrchestrationRequest(text="Prepare an award recommendation")
        )

        self.assertEqual(self.recommendation.calls, ["Prepare an award recommendation"])
        self.assertEqual(response.metadata.prompt_type, "recommendation_generation")

    def test_defaults_to_need_analysis(self) -> None:
        response = self.orchestrator.run(
            OrchestrationRequest(text="Need laptops for finance analysts")
        )

        self.assertEqual(self.need.calls, ["Need laptops for finance analysts"])
        self.assertEqual(response.metadata.prompt_type, "purchasing_need_analysis")
        self.assertEqual(
            response.metadata_extra["orchestration"]["reason"],
            "defaulted_to_purchasing_need_analysis",
        )

    def test_rejects_unknown_operation(self) -> None:
        with self.assertRaises(ValueError):
            self.orchestrator.run(
                OrchestrationRequest(text="Need laptops", operation="unknown")
            )

    def test_rejects_empty_text(self) -> None:
        with self.assertRaises(ValueError):
            self.orchestrator.run(OrchestrationRequest(text=" "))

    def test_creates_pending_validation_when_required(self) -> None:
        validation_service = ValidationService()
        orchestrator = EVAOrchestrator(
            need_analysis_workflow=self.need,  # type: ignore[arg-type]
            specification_workflow=self.specification,  # type: ignore[arg-type]
            supplier_comparison_workflow=self.suppliers,  # type: ignore[arg-type]
            recommendation_workflow=self.recommendation,  # type: ignore[arg-type]
            validation_service=validation_service,
        )

        response = orchestrator.run(
            OrchestrationRequest(
                operation="recommendation_generation",
                text="Prepare an award recommendation",
                require_validation=True,
                validation_type="award_recommendation_review",
                requested_by="procurement",
            )
        )

        validation = response.metadata_extra["validation"]
        self.assertEqual(validation["status"], "pending")
        self.assertEqual(
            validation["request"]["validation_type"],
            "award_recommendation_review",
        )
        self.assertEqual(validation["request"]["requested_by"], "procurement")

        stored = validation_service.get_validation_record(validation["validation_id"])
        self.assertEqual(stored.status, ValidationStatus.PENDING)
        self.assertIsNone(stored.decision)

    def test_rejects_validation_without_validation_service(self) -> None:
        with self.assertRaises(ValueError):
            self.orchestrator.run(
                OrchestrationRequest(
                    text="Prepare an award recommendation",
                    require_validation=True,
                )
            )

    def test_successful_run_persistence_and_run_id_metadata(self) -> None:
        history = FakeHistoryRepository()
        orchestrator = EVAOrchestrator(
            need_analysis_workflow=self.need,  # type: ignore[arg-type]
            specification_workflow=self.specification,  # type: ignore[arg-type]
            supplier_comparison_workflow=self.suppliers,  # type: ignore[arg-type]
            recommendation_workflow=self.recommendation,  # type: ignore[arg-type]
            history_repository=history,
        )

        response = orchestrator.run(OrchestrationRequest(text="Need laptops"))

        run_id = response.metadata_extra["run_id"]
        run = history.runs[run_id]
        self.assertEqual(run.status, OrchestrationRunStatus.COMPLETED)
        self.assertEqual(run.selected_operation, "purchasing_need_analysis")
        self.assertTrue(run.inferred)
        self.assertEqual(run.response_request_id, response.metadata.request_id)
        self.assertEqual(run.source_ids, response.source_ids)
        self.assertEqual(run.confidence_score, response.confidence_score)
        self.assertEqual(history.events[-1].event_type, "run_completed")

    def test_explicit_operation_persistence(self) -> None:
        history = FakeHistoryRepository()
        orchestrator = EVAOrchestrator(
            need_analysis_workflow=self.need,  # type: ignore[arg-type]
            specification_workflow=self.specification,  # type: ignore[arg-type]
            supplier_comparison_workflow=self.suppliers,  # type: ignore[arg-type]
            recommendation_workflow=self.recommendation,  # type: ignore[arg-type]
            history_repository=history,
        )

        response = orchestrator.run(
            OrchestrationRequest(
                operation="specification_generation",
                text="Draft a specification",
            )
        )
        run = history.runs[response.metadata_extra["run_id"]]

        self.assertEqual(run.requested_operation, "specification_generation")
        self.assertEqual(run.selected_operation, "specification_generation")
        self.assertFalse(run.inferred)

    def test_validation_id_linkage_is_persisted(self) -> None:
        history = FakeHistoryRepository()
        validation_service = ValidationService()
        orchestrator = EVAOrchestrator(
            need_analysis_workflow=self.need,  # type: ignore[arg-type]
            specification_workflow=self.specification,  # type: ignore[arg-type]
            supplier_comparison_workflow=self.suppliers,  # type: ignore[arg-type]
            recommendation_workflow=self.recommendation,  # type: ignore[arg-type]
            validation_service=validation_service,
            history_repository=history,
        )

        response = orchestrator.run(
            OrchestrationRequest(
                operation="recommendation_generation",
                text="Prepare recommendation",
                require_validation=True,
            )
        )

        run = history.runs[response.metadata_extra["run_id"]]
        self.assertEqual(
            run.validation_id,
            response.metadata_extra["validation"]["validation_id"],
        )
        self.assertIn("validation_created", [event.event_type for event in history.events])

    def test_failed_run_is_persisted_before_reraising(self) -> None:
        history = FakeHistoryRepository()
        orchestrator = EVAOrchestrator(
            need_analysis_workflow=FailingNeedWorkflow(),  # type: ignore[arg-type]
            specification_workflow=self.specification,  # type: ignore[arg-type]
            supplier_comparison_workflow=self.suppliers,  # type: ignore[arg-type]
            recommendation_workflow=self.recommendation,  # type: ignore[arg-type]
            history_repository=history,
        )

        with self.assertRaises(RuntimeError):
            orchestrator.run(OrchestrationRequest(text="Need laptops"))

        run = next(iter(history.runs.values()))
        self.assertEqual(run.status, OrchestrationRunStatus.FAILED)
        self.assertEqual(run.error_type, "RuntimeError")
        self.assertEqual(run.error_message, "workflow failed")
        self.assertEqual(history.events[-1].event_type, "run_failed")

    def test_events_are_ordered(self) -> None:
        history = FakeHistoryRepository()
        orchestrator = EVAOrchestrator(
            need_analysis_workflow=self.need,  # type: ignore[arg-type]
            specification_workflow=self.specification,  # type: ignore[arg-type]
            supplier_comparison_workflow=self.suppliers,  # type: ignore[arg-type]
            recommendation_workflow=self.recommendation,  # type: ignore[arg-type]
            history_repository=history,
        )

        orchestrator.run(OrchestrationRequest(text="Need laptops"))

        self.assertEqual(
            [event.event_type for event in history.events],
            [
                "request_received",
                "operation_selected",
                "workflow_started",
                "workflow_completed",
                "run_completed",
            ],
        )
        self.assertEqual(
            [event.sequence for event in history.events],
            [1, 2, 3, 4, 5],
        )

    def test_existing_behavior_without_history_repository(self) -> None:
        response = self.orchestrator.run(OrchestrationRequest(text="Need laptops"))

        self.assertNotIn("run_id", response.metadata_extra)


if __name__ == "__main__":
    unittest.main()
