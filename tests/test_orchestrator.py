import gc
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch

from tests.test_api import make_response

from src.ai_brain import EnterpriseAIBrainService
from src.procurement import (
    ProcurementAnswerUpdate,
    ProcurementCheckpointConfirmation,
    ProcurementSessionCreate,
    ProcurementSessionService,
)
from src.procurement.session_service import CORE_QUESTION_QUEUE
from src.orchestrator import (
    CentralEVAOrchestrator,
    EVAOrchestrator,
    EVASharedState,
    EVAWorkflowBusyError,
    EVAWorkflowStage,
    EVAWorkflowStageError,
    EVAWorkflowStatus,
    OrchestrationEvent,
    OrchestrationOperation,
    OrchestrationRequest,
    OrchestrationRun,
    OrchestrationRunStatus,
)
from src.integrations.gmail import (
    AwardRecommendationService,
    GmailInboxProcessingMessageResult,
    GmailInboxProcessingRun,
    GmailSupplierEmailClassification,
    GmailSupplierEvaluationCriterionResult,
    GmailSupplierResponseExtraction,
    GmailSupplierResponseField,
    GmailSupplierResponseEvaluation,
    SupplierResponseEvaluationService,
    SupplierComparisonService,
)
from src.orchestrator.agents import (
    HumanValidationAgent,
    RecommendationAgent,
    SupplierComparisonAgent,
)
from src.persistence import (
    EVADatabase,
    SQLiteAISpecificationRepository,
    SQLiteEVAWorkflowRepository,
    SQLiteGmailAwardRecommendationRepository,
    SQLiteGmailInboxProcessingRepository,
    SQLiteGmailSupplierComparisonRepository,
    SQLiteGmailSupplierEvaluationRepository,
    SQLiteGmailSupplierResponseRepository,
    SQLiteProcurementSessionRepository,
    SQLiteSupplierPipelineRepository,
    SQLiteValidationRepository,
)
from src.tender import TenderResolutionService
from src.validation import ValidationDecision, ValidationService, ValidationStatus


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


class FakeMatrixResolver:
    def __init__(self, matrix: dict[str, object] | None) -> None:
        self.matrix = matrix

    def get_evaluation_matrix(self, tender_reference: str):
        return self.matrix


class CountingAgent:
    def __init__(self, name: str, **updates) -> None:
        self.name = name
        self.calls = 0
        self.updates = updates

    def execute(self, state):
        self.calls += 1
        return replace(state, **self.updates)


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


class CentralEVAOrchestratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = EVADatabase(f"{self.tempdir.name}/eva.db")
        self.repository = SQLiteEVAWorkflowRepository(self.database)
        self.validation_service = ValidationService()

    def tearDown(self) -> None:
        gc.collect()
        self.tempdir.cleanup()

    def _gmail_orchestrator(self) -> CentralEVAOrchestrator:
        evaluation_repository = SQLiteGmailSupplierEvaluationRepository(self.database)
        comparison_repository = SQLiteGmailSupplierComparisonRepository(self.database)
        recommendation_repository = SQLiteGmailAwardRecommendationRepository(self.database)
        return CentralEVAOrchestrator(
            repository=self.repository,
            validation_service=self.validation_service,
            agents={
                **orchestrator_agents_for_test(),
                EVAWorkflowStage.SUPPLIER_COMPARISON: SupplierComparisonAgent(
                    comparison_service=SupplierComparisonService(),
                    evaluation_repository=evaluation_repository,
                    comparison_repository=comparison_repository,
                ),
                EVAWorkflowStage.RECOMMENDATION: RecommendationAgent(
                    comparison_service=SupplierComparisonService(),
                    recommendation_service=AwardRecommendationService(),
                    evaluation_repository=evaluation_repository,
                    comparison_repository=comparison_repository,
                    recommendation_repository=recommendation_repository,
                ),
                EVAWorkflowStage.HUMAN_VALIDATION: HumanValidationAgent(self.validation_service),
            },
        )

    def _real_orchestrator(self) -> CentralEVAOrchestrator:
        specification_repository = SQLiteAISpecificationRepository(self.database)
        tender_repository = SQLiteSupplierPipelineRepository(self.database)
        evaluation_repository = SQLiteGmailSupplierEvaluationRepository(self.database)
        comparison_repository = SQLiteGmailSupplierComparisonRepository(self.database)
        recommendation_repository = SQLiteGmailAwardRecommendationRepository(self.database)
        validation_repository = SQLiteValidationRepository(self.database)
        validation_service = ValidationService(validation_repository)
        self.validation_service = validation_service
        return CentralEVAOrchestrator(
            repository=self.repository,
            validation_service=validation_service,
            agents=orchestrator_agents_for_test(
                procurement_session_service=self._procurement_session_service(),
                specification_service=EnterpriseAIBrainService(
                    specification_repository=specification_repository
                ),
                specification_repository=specification_repository,
                tender_repository=tender_repository,
                gmail_processing_repository=SQLiteGmailInboxProcessingRepository(self.database),
                response_repository=SQLiteGmailSupplierResponseRepository(self.database),
                tender_resolution_service=TenderResolutionService(tender_repository),
                evaluation_service=SupplierResponseEvaluationService(),
                evaluation_repository=evaluation_repository,
                comparison_service=SupplierComparisonService(),
                comparison_repository=comparison_repository,
                recommendation_service=AwardRecommendationService(),
                recommendation_repository=recommendation_repository,
                validation_service=validation_service,
            ),
        )

    def _procurement_session_service(self) -> ProcurementSessionService:
        return ProcurementSessionService(SQLiteProcurementSessionRepository(self.database))

    def _ready_procurement_session(
        self,
        *,
        tender_reference: str = "RFP-CENTRAL-E2E",
    ) -> str:
        service = self._procurement_session_service()
        result = service.create_session(
            ProcurementSessionCreate(
                user_id="procurement",
                tender_reference=tender_reference,
            )
        )
        session = result.session
        for question_id in CORE_QUESTION_QUEUE:
            answer = (
                f"{question_id}: procurement need for cybersecurity monitoring, "
                "service coverage, commercial terms, delivery timeline, security, "
                "operations, risks, and supplier evaluation weights."
            )
            result = service.submit_answer(
                session.session_id,
                ProcurementAnswerUpdate(
                    expected_revision=result.session.revision_number,
                    changed_question_id=question_id,
                    answer=answer,
                    idempotency_key=f"{session.session_id}:{question_id}",
                    user_id="procurement",
                ),
            )
        for checkpoint in result.session.validation_checkpoints:
            result = service.confirm_checkpoint(
                session.session_id,
                ProcurementCheckpointConfirmation(
                    checkpoint_id=checkpoint.checkpoint_id,
                    expected_revision=result.session.revision_number,
                    confirmed_by="procurement_manager",
                    comments="Approved for deterministic workflow test.",
                    idempotency_key=f"{session.session_id}:checkpoint:{checkpoint.checkpoint_id}",
                ),
            )
        self.assertTrue(result.session.generation_allowed)
        return session.session_id

    def _save_gmail_processing_run(
        self,
        *,
        tender_reference: str,
        response_count: int = 2,
    ) -> str:
        response_repository = SQLiteGmailSupplierResponseRepository(self.database)
        message_results: list[GmailInboxProcessingMessageResult] = []
        run_id = f"GIP-RUN-{tender_reference}"
        for index in range(1, response_count + 1):
            response = _central_test_response(index, tender_reference=tender_reference)
            response_repository.save_response(response)
            message_results.append(
                GmailInboxProcessingMessageResult(
                    processing_message_id=f"{run_id}:message:{index}",
                    processing_run_id=run_id,
                    processing_identity=f"gmail-message:{response.message_id}",
                    message_id=response.message_id,
                    processing_status="completed",
                    completed_stages=["classification", "supplier_response_extraction"],
                    skipped_stages=[],
                    failed_stage=None,
                    response_id=response.response_id,
                    evaluation_id=None,
                    tender_reference=tender_reference,
                    warnings=[],
                    safe_error=None,
                    started_at="2026-08-11T00:00:00+00:00",
                    completed_at="2026-08-11T00:00:01+00:00",
                    created_at="2026-08-11T00:00:00+00:00",
                    updated_at="2026-08-11T00:00:01+00:00",
                )
            )
        SQLiteGmailInboxProcessingRepository(self.database).save_run(
            GmailInboxProcessingRun(
                processing_run_id=run_id,
                request={"source": "test_fixture", "tender_reference": tender_reference},
                processing_status="completed",
                requested_message_count=response_count,
                discovered_message_count=response_count,
                processed_message_count=response_count,
                skipped_message_count=0,
                failed_message_count=0,
                dry_run=False,
                message_results=message_results,
                tender_results=[],
                run_warnings=[],
                started_at="2026-08-11T00:00:00+00:00",
                completed_at="2026-08-11T00:00:01+00:00",
                created_at="2026-08-11T00:00:00+00:00",
                updated_at="2026-08-11T00:00:01+00:00",
            )
        )
        return run_id

    def _real_matrix(self) -> dict[str, object]:
        return {
            "matrix_id": "matrix-central-e2e",
            "matrix_version": "v1",
            "budget": 50000,
            "currency": "MAD",
            "maximum_delivery_days": 30,
            "minimum_warranty_months": 12,
            "mandatory_fields": ["currency", "total_price"],
        }

    def _save_evaluations(self, count: int, *, tender_reference: str = "RFP-CENTRAL") -> list[str]:
        response_repository = SQLiteGmailSupplierResponseRepository(self.database)
        repository = SQLiteGmailSupplierEvaluationRepository(self.database)
        ids: list[str] = []
        for index in range(1, count + 1):
            evaluation = _central_test_evaluation(index, tender_reference=tender_reference)
            response_repository.save_response(
                _central_test_response(index, tender_reference=tender_reference)
            )
            repository.save_evaluation(evaluation)
            ids.append(evaluation.evaluation_id)
        return ids

    def _save_state_after_evaluation(self, evaluation_ids: list[str]) -> EVASharedState:
        state = EVASharedState(
            workflow_id=f"EVA-WF-TEST-{len(self.repository.list_states()) + 1}",
            tender_reference="RFP-CENTRAL",
            evaluation_ids=list(evaluation_ids),
            current_stage=EVAWorkflowStage.SUPPLIER_EVALUATION,
            status=EVAWorkflowStatus.RUNNING,
            metadata={"evaluation_matrix": {"matrix_id": "matrix-central"}},
            created_at="2026-08-11T00:00:00+00:00",
            updated_at="2026-08-11T00:00:00+00:00",
        )
        return self.repository.save_state(state)

    def test_full_transition_order_stops_at_human_validation(self) -> None:
        orchestrator = CentralEVAOrchestrator(repository=self.repository)

        state = orchestrator.start(
            tender_reference="RFP-CENTRAL",
            metadata={"evaluation_matrix": {"matrix_id": "m1"}},
        )
        events = [
            event
            for event in self.repository.get_events(state.workflow_id)
            if event.status == "completed"
        ]

        self.assertEqual(state.status, EVAWorkflowStatus.BLOCKED)
        self.assertEqual(
            [event.stage for event in events],
            [
                "need_analysis",
                "knowledge_retrieval",
                "specification_drafting",
                "tender_support",
                "mailbox_intake",
                "supplier_response_extraction",
                "supplier_evaluation",
                "recommendation",
            ],
        )
        self.assertIsNone(state.human_validation_id)
        self.assertIn("No valid supplier evaluations", " ".join(state.warnings))

    def test_resume_from_persisted_state(self) -> None:
        orchestrator = CentralEVAOrchestrator(repository=self.repository)
        state = orchestrator.start(
            tender_reference="RFP-CENTRAL",
            metadata={"evaluation_matrix": {"matrix_id": "m1"}},
            run_until_checkpoint=False,
        )
        reconstructed = CentralEVAOrchestrator(repository=SQLiteEVAWorkflowRepository(self.database))

        resumed = reconstructed.resume(state.workflow_id)

        self.assertEqual(resumed.status, EVAWorkflowStatus.BLOCKED)
        self.assertGreater(len(reconstructed.get_events(state.workflow_id)), 0)

    def test_unresolved_tender_stops_before_evaluation(self) -> None:
        evaluation_agent = CountingAgent("supplier_evaluation_agent")
        orchestrator = CentralEVAOrchestrator(
            repository=self.repository,
            agents={
                **orchestrator_agents_for_test(),
                EVAWorkflowStage.SUPPLIER_RESPONSE_EXTRACTION: CountingAgent(
                    "supplier_response_extraction_agent",
                    unresolved_supplier_response_ids=["RESP-1"],
                    status=EVAWorkflowStatus.AWAITING_TENDER_ASSIGNMENT,
                ),
                EVAWorkflowStage.SUPPLIER_EVALUATION: evaluation_agent,
            },
        )

        state = orchestrator.start(
            tender_reference="RFP-CENTRAL",
            metadata={"evaluation_matrix": {"matrix_id": "m1"}},
        )

        self.assertEqual(state.status, EVAWorkflowStatus.AWAITING_TENDER_ASSIGNMENT)
        self.assertEqual(evaluation_agent.calls, 0)

    def test_clearing_unresolved_supplier_responses_cannot_bypass_assignment(self) -> None:
        evaluation_agent = CountingAgent(
            "supplier_evaluation_agent",
            evaluation_ids=["EVAL-1"],
        )
        orchestrator = CentralEVAOrchestrator(
            repository=self.repository,
            agents={
                **orchestrator_agents_for_test(),
                EVAWorkflowStage.SUPPLIER_RESPONSE_EXTRACTION: CountingAgent(
                    "supplier_response_extraction_agent",
                    unresolved_supplier_response_ids=["RESP-1"],
                    status=EVAWorkflowStatus.AWAITING_TENDER_ASSIGNMENT,
                ),
                EVAWorkflowStage.SUPPLIER_EVALUATION: evaluation_agent,
            },
        )
        state = orchestrator.start(
            tender_reference="RFP-CENTRAL",
            metadata={"evaluation_matrix": {"matrix_id": "m1"}},
        )

        resumed = orchestrator.resume(
            state.workflow_id,
            updates={"unresolved_supplier_response_ids": []},
            human_action={"type": "manual_tender_assignment", "response_id": "RESP-1"},
        )

        self.assertEqual(evaluation_agent.calls, 0)
        self.assertEqual(resumed.status, EVAWorkflowStatus.AWAITING_TENDER_ASSIGNMENT)
        self.assertEqual(resumed.unresolved_supplier_response_ids, ["RESP-1"])

    def test_missing_evaluation_matrix_creates_checkpoint(self) -> None:
        orchestrator = CentralEVAOrchestrator(repository=self.repository)

        state = orchestrator.start(tender_reference="RFP-CENTRAL")

        self.assertEqual(state.status, EVAWorkflowStatus.AWAITING_EVALUATION_MATRIX)

    def test_valid_matrix_allows_evaluation(self) -> None:
        evaluation_agent = CountingAgent(
            "supplier_evaluation_agent",
            evaluation_ids=["EVAL-1", "EVAL-2"],
        )
        orchestrator = CentralEVAOrchestrator(
            repository=self.repository,
            agents={
                **orchestrator_agents_for_test(),
                EVAWorkflowStage.SUPPLIER_EVALUATION: evaluation_agent,
            },
        )

        state = orchestrator.start(
            tender_reference="RFP-CENTRAL",
            metadata={"evaluation_matrix": {"matrix_id": "m1"}},
        )

        self.assertEqual(evaluation_agent.calls, 1)
        self.assertIn("EVAL-1", state.evaluation_ids)

    def test_recommendation_requires_human_validation_and_no_auto_award(self) -> None:
        orchestrator = self._gmail_orchestrator()
        evaluation_ids = self._save_evaluations(1)
        state = self._save_state_after_evaluation(evaluation_ids)

        state = orchestrator.run_until_checkpoint(state.workflow_id)

        self.assertEqual(state.status, EVAWorkflowStatus.AWAITING_AWARD_VALIDATION)
        self.assertTrue(state.recommendation_id)
        self.assertTrue(state.human_validation_id)
        self.assertNotEqual(state.status, EVAWorkflowStatus.COMPLETED)
        self.assertNotIn("award_decision_id", state.metadata)

    def test_cannot_complete_by_posting_human_validation_status_approved(self) -> None:
        orchestrator = self._gmail_orchestrator()
        state = orchestrator.run_until_checkpoint(
            self._save_state_after_evaluation(self._save_evaluations(1)).workflow_id
        )

        resumed = orchestrator.resume(
            state.workflow_id,
            updates={"human_validation_status": "approved"},
        )

        self.assertEqual(resumed.status, EVAWorkflowStatus.AWAITING_AWARD_VALIDATION)
        self.assertEqual(resumed.human_validation_status, "pending")

    def test_pending_persisted_validation_stays_pending(self) -> None:
        orchestrator = self._gmail_orchestrator()
        state = orchestrator.run_until_checkpoint(
            self._save_state_after_evaluation(self._save_evaluations(1)).workflow_id
        )

        resumed = orchestrator.resume(state.workflow_id)

        self.assertEqual(resumed.status, EVAWorkflowStatus.AWAITING_AWARD_VALIDATION)
        self.assertEqual(resumed.human_validation_status, "pending")

    def test_approved_persisted_validation_completes_without_award(self) -> None:
        orchestrator = self._gmail_orchestrator()
        state = orchestrator.run_until_checkpoint(
            self._save_state_after_evaluation(self._save_evaluations(1)).workflow_id
        )
        self.validation_service.update_validation_decision(
            state.human_validation_id,
            ValidationDecision(
                status=ValidationStatus.APPROVED,
                decided_by="procurement_manager",
            ),
        )

        completed = orchestrator.resume(state.workflow_id)

        self.assertEqual(completed.status, EVAWorkflowStatus.COMPLETED)
        self.assertNotIn("award_decision_id", completed.metadata)

    def test_rejected_persisted_validation_does_not_complete(self) -> None:
        orchestrator = self._gmail_orchestrator()
        state = orchestrator.run_until_checkpoint(
            self._save_state_after_evaluation(self._save_evaluations(1)).workflow_id
        )
        self.validation_service.update_validation_decision(
            state.human_validation_id,
            ValidationDecision(
                status=ValidationStatus.REJECTED,
                decided_by="procurement_manager",
                comments="Offer incomplete.",
            ),
        )

        blocked = orchestrator.resume(state.workflow_id)

        self.assertEqual(blocked.status, EVAWorkflowStatus.BLOCKED)
        self.assertIn("rejected", " ".join(blocked.warnings))

    def test_missing_validation_record_blocks_safely(self) -> None:
        orchestrator = CentralEVAOrchestrator(
            repository=self.repository,
            validation_service=self.validation_service,
        )
        state = self._save_state_after_evaluation(["EVAL-1"])
        state = self.repository.save_state(
            replace(
                state,
                current_stage=EVAWorkflowStage.HUMAN_VALIDATION,
                status=EVAWorkflowStatus.AWAITING_AWARD_VALIDATION,
                human_validation_id="missing-validation",
            )
        )

        blocked = orchestrator.resume(state.workflow_id)

        self.assertEqual(blocked.status, EVAWorkflowStatus.BLOCKED)
        self.assertIn("validation record is missing", " ".join(blocked.warnings))

    def test_arbitrary_trusted_ids_cannot_be_injected_through_resume(self) -> None:
        orchestrator = CentralEVAOrchestrator(repository=self.repository)
        state = orchestrator.start(run_until_checkpoint=False)

        resumed = orchestrator.resume(
            state.workflow_id,
            updates={
                "evaluation_ids": ["EVAL-INJECTED"],
                "comparison_id": "COMP-INJECTED",
                "recommendation_id": "REC-INJECTED",
                "human_validation_id": "VAL-INJECTED",
                "human_validation_status": "approved",
            },
        )

        self.assertEqual(resumed.evaluation_ids, [])
        self.assertIsNone(resumed.comparison_id)
        self.assertIsNone(resumed.recommendation_id)
        self.assertIsNone(resumed.human_validation_id)
        self.assertIsNone(resumed.human_validation_status)

    def test_zero_evaluations_cannot_produce_supported_recommendation(self) -> None:
        orchestrator = self._gmail_orchestrator()
        state = self._save_state_after_evaluation([])

        blocked = orchestrator.run_until_checkpoint(state.workflow_id)

        self.assertEqual(blocked.status, EVAWorkflowStatus.BLOCKED)
        self.assertIsNone(blocked.recommendation_id)
        self.assertIn("No valid supplier evaluations", " ".join(blocked.warnings))

    def test_one_supplier_persists_insufficient_data_decision_support(self) -> None:
        orchestrator = self._gmail_orchestrator()
        state = self._save_state_after_evaluation(self._save_evaluations(1))

        result = orchestrator.run_until_checkpoint(state.workflow_id)
        recommendation = SQLiteGmailAwardRecommendationRepository(
            self.database
        ).get_recommendation(result.recommendation_id)

        self.assertEqual(result.status, EVAWorkflowStatus.AWAITING_AWARD_VALIDATION)
        self.assertIsNotNone(result.comparison_id)
        self.assertIsNotNone(recommendation)
        self.assertEqual(recommendation.recommendation_status, "insufficient_data")
        self.assertIsNone(recommendation.recommended_supplier)

    def test_two_suppliers_follow_comparison_then_recommendation(self) -> None:
        orchestrator = self._gmail_orchestrator()
        state = self._save_state_after_evaluation(self._save_evaluations(2))

        result = orchestrator.run_until_checkpoint(state.workflow_id)
        events = [
            event.stage
            for event in orchestrator.get_events(result.workflow_id)
            if event.status == "completed"
        ]

        self.assertEqual(result.status, EVAWorkflowStatus.AWAITING_AWARD_VALIDATION)
        self.assertIn("supplier_comparison", events)
        self.assertIn("recommendation", events)
        self.assertTrue(result.comparison_id)
        self.assertTrue(result.recommendation_id)

    def test_human_validation_targets_actual_recommendation_reference(self) -> None:
        orchestrator = self._gmail_orchestrator()
        state = self._save_state_after_evaluation(self._save_evaluations(1))

        result = orchestrator.run_until_checkpoint(state.workflow_id)
        validation = self.validation_service.get_validation_record(result.human_validation_id)

        self.assertEqual(validation.request.target_id, result.recommendation_id)

    def test_duplicate_agent_execution_is_idempotent_at_checkpoint(self) -> None:
        orchestrator = self._gmail_orchestrator()
        state = orchestrator.run_until_checkpoint(
            self._save_state_after_evaluation(self._save_evaluations(1)).workflow_id
        )
        event_count = len(orchestrator.get_events(state.workflow_id))

        resumed = orchestrator.resume(state.workflow_id)

        self.assertEqual(resumed.status, state.status)
        self.assertEqual(len(orchestrator.get_events(state.workflow_id)), event_count)

    def test_audit_trail_records_node_transitions(self) -> None:
        orchestrator = self._gmail_orchestrator()

        state = orchestrator.run_until_checkpoint(
            self._save_state_after_evaluation(self._save_evaluations(1)).workflow_id
        )
        events = orchestrator.get_events(state.workflow_id)

        self.assertEqual([event.sequence for event in events], list(range(1, len(events) + 1)))
        self.assertIn("recommendation_agent", {event.agent_name for event in events})
        self.assertIn("human_validation_agent", {event.agent_name for event in events})

    def test_real_procurement_session_generates_specification_and_tender_registry_record(self) -> None:
        tender_reference = "RFP-CENTRAL-GENERATED"
        session_id = self._ready_procurement_session(tender_reference=tender_reference)
        orchestrator = self._real_orchestrator()

        state = orchestrator.start(
            procurement_project_id=session_id,
            metadata={"evaluation_matrix": self._real_matrix()},
        )

        self.assertEqual(state.status, EVAWorkflowStatus.BLOCKED)
        self.assertTrue(state.specification_document_id)
        self.assertEqual(state.tender_reference, tender_reference)
        tender_repository = SQLiteSupplierPipelineRepository(self.database)
        self.assertEqual(tender_repository.count_runs(tender_reference=tender_reference), 1)
        matrix = TenderResolutionService(tender_repository).get_evaluation_matrix(tender_reference)
        self.assertEqual(matrix["matrix_id"], "matrix-central-e2e")
        self.assertEqual(SQLiteAISpecificationRepository(self.database).list_runs(session_id=session_id)[0].generation_id, state.specification_document_id)

    def test_real_persisted_gmail_run_reaches_human_validation_with_recommendation(self) -> None:
        tender_reference = "RFP-CENTRAL-FULL"
        session_id = self._ready_procurement_session(tender_reference=tender_reference)
        processing_run_id = self._save_gmail_processing_run(tender_reference=tender_reference)
        orchestrator = self._real_orchestrator()

        state = orchestrator.start(
            procurement_project_id=session_id,
            metadata={
                "evaluation_matrix": self._real_matrix(),
                "gmail_processing_run_id": processing_run_id,
            },
        )

        self.assertEqual(state.status, EVAWorkflowStatus.AWAITING_AWARD_VALIDATION)
        self.assertEqual(state.gmail_processing_run_id, processing_run_id)
        self.assertEqual(len(state.supplier_response_ids), 2)
        self.assertEqual(len(state.evaluation_ids), 2)
        self.assertTrue(state.comparison_id)
        self.assertTrue(state.recommendation_id)
        validation = self.validation_service.get_validation_record(state.human_validation_id)
        self.assertEqual(validation.request.target_id, state.recommendation_id)
        self.validation_service.update_validation_decision(
            state.human_validation_id,
            ValidationDecision(status=ValidationStatus.APPROVED, decided_by="manager"),
        )

        completed = orchestrator.resume(state.workflow_id)

        self.assertEqual(completed.status, EVAWorkflowStatus.COMPLETED)
        self.assertNotIn("award_decision_id", completed.metadata)

    def test_real_workflow_resume_reuses_domain_records_without_duplicates(self) -> None:
        tender_reference = "RFP-CENTRAL-IDEMPOTENT"
        session_id = self._ready_procurement_session(tender_reference=tender_reference)
        processing_run_id = self._save_gmail_processing_run(tender_reference=tender_reference)
        orchestrator = self._real_orchestrator()
        state = orchestrator.start(
            procurement_project_id=session_id,
            metadata={
                "evaluation_matrix": self._real_matrix(),
                "gmail_processing_run_id": processing_run_id,
            },
        )
        counts = _domain_counts(self.database, tender_reference)

        resumed = orchestrator.resume(state.workflow_id)
        second_counts = _domain_counts(self.database, tender_reference)

        self.assertEqual(resumed.status, EVAWorkflowStatus.AWAITING_AWARD_VALIDATION)
        self.assertEqual(second_counts, counts)
        self.assertEqual(resumed.specification_document_id, state.specification_document_id)
        self.assertEqual(resumed.evaluation_ids, state.evaluation_ids)
        self.assertEqual(resumed.comparison_id, state.comparison_id)
        self.assertEqual(resumed.recommendation_id, state.recommendation_id)

    # A workflow goes on after a stop, a failure or a missing piece.

    def _stages(self, workflow_id: str, status: str) -> list[str]:
        return [
            event.stage
            for event in self.repository.get_events(workflow_id)
            if event.status == status
        ]

    def _orchestrator(self, **agents) -> CentralEVAOrchestrator:
        return CentralEVAOrchestrator(
            repository=self.repository,
            validation_service=self.validation_service,
            agents={
                **orchestrator_agents_for_test(),
                **{EVAWorkflowStage[name.upper()]: agent for name, agent in agents.items()},
            },
        )

    def test_a_matrix_added_later_lets_the_workflow_go_on(self) -> None:
        evaluation = CountingAgent("supplier_evaluation_agent", evaluation_ids=["E1", "E2"])
        orchestrator = self._orchestrator(
            human_validation=HumanValidationAgent(self.validation_service)
        )
        state = orchestrator.start(tender_reference="RFP-CENTRAL")
        self.assertEqual(state.status, EVAWorkflowStatus.AWAITING_EVALUATION_MATRIX)
        self.assertEqual(
            orchestrator.resume(state.workflow_id).status,
            EVAWorkflowStatus.AWAITING_EVALUATION_MATRIX,
        )

        orchestrator.agents[EVAWorkflowStage.SUPPLIER_EVALUATION] = evaluation
        resumed = orchestrator.resume(
            state.workflow_id, updates={"metadata": {"evaluation_matrix": {"matrix_id": "m1"}}}
        )

        self.assertEqual(evaluation.calls, 1)
        self.assertEqual(resumed.status, EVAWorkflowStatus.AWAITING_AWARD_VALIDATION)
        self.assertEqual(self._stages(state.workflow_id, "completed").count("need_analysis"), 1)

    def test_a_failed_stage_is_tried_again_without_the_earlier_ones(self) -> None:
        class FailsOnce(CountingAgent):
            def execute(self, state):
                state = super().execute(state)
                if self.calls == 1:
                    raise ConnectionError("secret address")
                return state

        intake = CountingAgent("mailbox_intake_agent")
        extraction = FailsOnce("supplier_response_extraction_agent")
        orchestrator = self._orchestrator(
            mailbox_intake=intake, supplier_response_extraction=extraction
        )

        with self.assertRaises(EVAWorkflowStageError) as raised:
            orchestrator.start(tender_reference="RFP-CENTRAL")
        failed = orchestrator.get_state(raised.exception.workflow_id)
        self.assertEqual(failed.status, EVAWorkflowStatus.FAILED)
        self.assertEqual(failed.errors, ["ConnectionError"])

        resumed = orchestrator.resume(failed.workflow_id)

        self.assertEqual(resumed.status, EVAWorkflowStatus.AWAITING_EVALUATION_MATRIX)
        self.assertEqual(resumed.errors, [])
        self.assertEqual((intake.calls, extraction.calls), (1, 2))
        self.assertEqual(
            self._stages(failed.workflow_id, "failed"), ["supplier_response_extraction"]
        )

    def test_a_blocked_recommendation_reads_the_offers_again(self) -> None:
        orchestrator = self._orchestrator(
            human_validation=HumanValidationAgent(self.validation_service)
        )
        state = orchestrator.start(
            tender_reference="RFP-CENTRAL", metadata={"evaluation_matrix": {"matrix_id": "m1"}}
        )
        self.assertEqual(state.status, EVAWorkflowStatus.BLOCKED)

        orchestrator.agents[EVAWorkflowStage.SUPPLIER_EVALUATION] = CountingAgent(
            "supplier_evaluation_agent", evaluation_ids=["E1", "E2"]
        )
        resumed = orchestrator.resume(state.workflow_id)

        self.assertEqual(resumed.status, EVAWorkflowStatus.AWAITING_AWARD_VALIDATION)
        self.assertEqual(resumed.warnings, [])

    def test_only_a_workflow_that_was_running_is_marked_interrupted(self) -> None:
        class ServerStops(BaseException):
            pass

        class Stops(CountingAgent):
            def execute(self, state):
                raise ServerStops

        intake = CountingAgent("mailbox_intake_agent")
        orchestrator = self._orchestrator(
            mailbox_intake=intake, supplier_response_extraction=Stops("x")
        )
        with self.assertRaises(ServerStops):
            orchestrator.start(tender_reference="RFP-RUNNING")
        with self.assertRaises(ServerStops):
            self._orchestrator(need_analysis=Stops("x")).start(tender_reference="RFP-FIRST")
        waiting = orchestrator.start(tender_reference="RFP-NEW", run_until_checkpoint=False)
        ids = {item.tender_reference: item.workflow_id for item in self.repository.list_states()}

        restarted = self._orchestrator(mailbox_intake=intake)
        self.assertEqual(restarted.interrupt_running_workflows(), 2)
        self.assertEqual(restarted.interrupt_running_workflows(), 0)

        self.assertEqual(
            {item.workflow_id for item in self.repository.list_states(status="interrupted")},
            {ids["RFP-RUNNING"], ids["RFP-FIRST"]},
        )
        self.assertEqual(
            restarted.get_state(waiting.workflow_id).status, EVAWorkflowStatus.STARTED
        )
        for reference in ("RFP-RUNNING", "RFP-FIRST"):
            self.assertEqual(
                restarted.resume(ids[reference]).status,
                EVAWorkflowStatus.AWAITING_EVALUATION_MATRIX,
            )
        # Once for the first workflow, before the stop; once for the second.
        self.assertEqual(intake.calls, 2)

    def test_a_running_workflow_cannot_be_resumed_twice_at_once(self) -> None:
        test = self
        seen: list[str] = []

        class ResumesItself(CountingAgent):
            def execute(self, state):
                with test.assertRaises(EVAWorkflowBusyError):
                    orchestrator.resume(state.workflow_id)
                seen.append(state.workflow_id)
                return state

        orchestrator = self._orchestrator(mailbox_intake=ResumesItself("x"))
        orchestrator.start(tender_reference="RFP-CENTRAL")

        self.assertEqual(len(seen), 1)

    def test_a_stop_before_the_request_number_is_stored_adds_no_second_request(self) -> None:
        state = self._save_state_after_evaluation(self._save_evaluations(2))
        orchestrator = self._gmail_orchestrator()
        first = orchestrator.resume(state.workflow_id)
        # The state as it was before the last stage was stored.
        self.repository.save_state(
            replace(
                first,
                human_validation_id=None,
                human_validation_status=None,
                current_stage=EVAWorkflowStage.RECOMMENDATION,
                status=EVAWorkflowStatus.INTERRUPTED,
            )
        )

        again = orchestrator.resume(state.workflow_id)

        self.assertEqual(again.human_validation_id, first.human_validation_id)
        self.assertEqual(again.recommendation_id, first.recommendation_id)

    def test_a_stop_in_the_middle_of_the_tender_record_is_repaired(self) -> None:
        reference = "RFP-CENTRAL-HALF"
        session_id = self._ready_procurement_session(tender_reference=reference)
        orchestrator = self._real_orchestrator()
        tenders = SQLiteSupplierPipelineRepository(self.database)
        with patch.object(
            SQLiteSupplierPipelineRepository, "save_event", side_effect=OSError("disk")
        ):
            with self.assertRaises(EVAWorkflowStageError) as raised:
                orchestrator.start(
                    procurement_project_id=session_id,
                    metadata={"evaluation_matrix": self._real_matrix()},
                )
        run = tenders.list_runs()[0]
        self.assertEqual(tenders.get_events(run.pipeline_run_id), [])

        orchestrator.resume(raised.exception.workflow_id)

        self.assertEqual(len(tenders.list_runs()), 1)
        self.assertEqual(
            [event.event_type for event in tenders.get_events(run.pipeline_run_id)],
            ["generated_tender_saved", "generated_specification_snapshot"],
        )


def orchestrator_agents_for_test(**dependencies):
    from src.orchestrator import default_agents

    return default_agents(**dependencies)


def _domain_counts(database: EVADatabase, tender_reference: str) -> dict[str, int]:
    with database.connect() as connection:
        validation_count = connection.execute(
            """
            SELECT COUNT(*) AS count
            FROM validation_records
            WHERE request_json LIKE ?
            """,
            (f"%{tender_reference}%",),
        ).fetchone()["count"]
        specification_count = connection.execute(
            """
            SELECT COUNT(*) AS count
            FROM ai_specification_runs
            WHERE tender_reference = ?
            """,
            (tender_reference,),
        ).fetchone()["count"]
    return {
        "specifications": int(specification_count),
        "tender_pipeline_runs": SQLiteSupplierPipelineRepository(database).count_runs(
            tender_reference=tender_reference
        ),
        "supplier_responses": SQLiteGmailSupplierResponseRepository(database).count_responses(
            tender_reference=tender_reference
        ),
        "evaluations": SQLiteGmailSupplierEvaluationRepository(database).count_evaluations(
            tender_reference=tender_reference
        ),
        "comparisons": SQLiteGmailSupplierComparisonRepository(database).count_comparisons(
            tender_reference=tender_reference
        ),
        "recommendations": SQLiteGmailAwardRecommendationRepository(database).count_recommendations(
            tender_reference=tender_reference
        ),
        "validations": int(validation_count),
    }


def _central_test_evaluation(
    index: int,
    *,
    tender_reference: str = "RFP-CENTRAL",
) -> GmailSupplierResponseEvaluation:
    score = 90.0 - index
    return GmailSupplierResponseEvaluation(
        evaluation_id=f"EVAL-CENTRAL-{index}",
        response_id=f"RESP-CENTRAL-{index}",
        message_id=f"MSG-CENTRAL-{index}",
        supplier_name=f"Supplier {index}",
        supplier_email=f"supplier{index}@example.com",
        tender_reference=tender_reference,
        criterion_results=[
            GmailSupplierEvaluationCriterionResult(
                criterion_id="response_completeness",
                criterion_name="Response completeness",
                criterion_type="presence_required",
                weight=100.0,
                raw_value=True,
                score=score,
                maximum_score=100.0,
                passed=True,
                mandatory=False,
                evidence_field="source_attachment_ids",
                explanation="Complete deterministic test response.",
            )
        ],
        total_score=score,
        maximum_score=100.0,
        normalized_score=score,
        mandatory_failures=[],
        missing_information=[],
        warnings=[],
        evaluation_status="completed",
        matrix_id="matrix-central",
        matrix_version="v1",
        configuration_hash="config-central",
        evaluated_at="2026-08-11T00:00:00+00:00",
        created_at="2026-08-11T00:00:00+00:00",
        updated_at="2026-08-11T00:00:00+00:00",
    )


def _central_test_response(
    index: int,
    *,
    tender_reference: str = "RFP-CENTRAL",
) -> GmailSupplierResponseExtraction:
    price = 10000.0 + (index * 1000.0)
    return GmailSupplierResponseExtraction(
        response_id=f"RESP-CENTRAL-{index}",
        message_id=f"MSG-CENTRAL-{index}",
        supplier_classification=GmailSupplierEmailClassification(
            message_id=f"MSG-CENTRAL-{index}",
            is_supplier_email=True,
            confidence=0.9,
            matched_rules=["test_fixture"],
            matched_keywords=["offer"],
        ),
        extracted_fields=[
            GmailSupplierResponseField(
                field="supplier_name",
                value=f"Supplier {index}",
                confidence=0.95,
                source_type="message_body",
                source_attachment_id=None,
                evidence=f"Supplier {index}",
            ),
            GmailSupplierResponseField(
                field="supplier_email",
                value=f"supplier{index}@example.com",
                confidence=0.95,
                source_type="message_body",
                source_attachment_id=None,
                evidence=f"supplier{index}@example.com",
            ),
            GmailSupplierResponseField(
                field="tender_reference",
                value=tender_reference,
                confidence=1.0,
                source_type="message_body",
                source_attachment_id=None,
                evidence=tender_reference,
            ),
            GmailSupplierResponseField(
                field="quotation_reference",
                value=f"QUO-{index}",
                confidence=0.9,
                source_type="attachment",
                source_attachment_id=f"ATT-CENTRAL-{index}",
                evidence=f"Quotation QUO-{index}",
            ),
            GmailSupplierResponseField(
                field="currency",
                value="MAD",
                confidence=0.9,
                source_type="attachment",
                source_attachment_id=f"ATT-CENTRAL-{index}",
                evidence=f"Total: {price} MAD",
            ),
            GmailSupplierResponseField(
                field="total_price",
                value=price,
                confidence=0.9,
                source_type="attachment",
                source_attachment_id=f"ATT-CENTRAL-{index}",
                evidence=f"Total: {price} MAD",
            ),
            GmailSupplierResponseField(
                field="delivery_lead_time",
                value=10 + index,
                confidence=0.85,
                source_type="attachment",
                source_attachment_id=f"ATT-CENTRAL-{index}",
                evidence="Delivery within two weeks.",
            ),
            GmailSupplierResponseField(
                field="warranty",
                value="24 months",
                confidence=0.85,
                source_type="attachment",
                source_attachment_id=f"ATT-CENTRAL-{index}",
                evidence="Warranty: 24 months.",
            ),
        ],
        missing_fields=[],
        warnings=[],
        extraction_status="completed",
        created_at="2026-08-11T00:00:00+00:00",
        source_message_id=f"MSG-CENTRAL-{index}",
        source_attachment_ids=[f"ATT-CENTRAL-{index}"],
        tender_resolution_status="resolved",
        resolved_tender_reference=tender_reference,
        tender_resolution_evidence=["Test fixture resolved tender."],
    )


if __name__ == "__main__":
    unittest.main()
