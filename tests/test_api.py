import gc
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from src.ai_brain import EnterpriseAIBrainService
from src.api.main import create_app
from src.api.dependencies import (
    get_central_eva_orchestrator,
    get_eva_database,
    get_eva_orchestrator,
    get_eva_service,
    get_eva_workflow_repository,
    get_gmail_supplier_response_repository,
    get_offer_scoring_service,
    get_orchestration_history_repository,
    get_optional_need_analysis_workflow,
    get_optional_recommendation_workflow,
    get_optional_specification_workflow,
    get_optional_supplier_comparison_workflow,
    get_supplier_award_decision_service,
    get_supplier_pipeline_history_repository,
    get_tender_action_dashboard_service,
    get_tender_action_analytics_service,
    get_tender_action_audit_service,
    get_tender_action_report_service,
    get_tender_action_reminder_service,
    get_tender_sla_service,
    get_supplier_response_extraction_service,
    get_tender_action_management_service,
    get_tender_action_queue_service,
    get_tender_lifecycle_service,
    get_tender_registry_service,
    get_validation_service,
)
from src.decision import SupplierAwardDecisionService
from src.llm import LLMTimeoutError
from src.llm.models import LLMResponse
from src.persistence import (
    EVADatabase,
    PersistenceError,
    SQLiteAISpecificationRepository,
    SQLiteAwardDecisionRepository,
    SQLiteEVAWorkflowRepository,
    SQLiteGmailSupplierResponseRepository,
    SQLiteOrchestrationRepository,
    SQLiteProcurementSessionRepository,
    SQLiteSupplierPipelineRepository,
    SQLiteTenderActionAuditRepository,
    SQLiteTenderActionRepository,
    SQLiteTenderActionReminderRepository,
    SQLiteTenderSLARepository,
)
from src.orchestrator import (
    CentralEVAOrchestrator,
    EVAOrchestrator,
    EVAWorkflowStage,
    EVAWorkflowStatus,
    OrchestrationEvent,
    OrchestrationRun,
    OrchestrationRunStatus,
)
from src.persistence.offer_score_repository import SQLiteOfferScoreRepository
from src.persistence.tender_facts_repository import SQLiteTenderFactsRepository
from src.procurement import ProcurementSessionService
from src.tender.offer_scoring_service import OfferScoringService
from src.rag.models import (
    ContextPackage,
    ContextSection,
    PromptMetadata,
    PromptPackage,
    RetrievedEntity,
)
from src.services.models import EVARequestMetadata, EVAResponse
from src.supplier_pipeline import (
    SupplierPipelineEvent,
    SupplierPipelineRun,
    SupplierPipelineRunStatus,
)
from src.tender import (
    TenderActionPriority,
    TenderActionRecord,
    TenderActionSLA,
    TenderActionState,
    TenderActionType,
    TenderActionDashboardService,
    TenderActionAnalyticsService,
    TenderActionAuditService,
    TenderActionManagementService,
    TenderActionQueueService,
    TenderActionReportService,
    TenderActionReminderService,
    TenderSLAService,
    TenderSLAStatus,
    TenderLifecycleStatus,
    TenderLifecycleService,
    TenderRegistryService,
)
from src.validation import ValidationService
from tests.auth_helpers import HEADER, install_test_auth
from tests.test_enterprise_ai_brain import session_with_answers


AUTH_HEADERS = {HEADER: "manager"}

REVIEWER_HEADERS = {HEADER: "validator"}

PROCUREMENT_USER_HEADERS = {HEADER: "buyer"}

SECOND_MANAGER_HEADERS = {HEADER: "manager-two"}


class FakeEVAService:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def analyze_purchasing_need(self, text: str) -> EVAResponse:
        self.calls.append(("analyze_purchasing_need", text))
        return make_response("analyze_purchasing_need", "purchasing_need_analysis", text)

    def generate_specification_draft(self, text: str) -> EVAResponse:
        self.calls.append(("generate_specification_draft", text))
        return make_response(
            "generate_specification_draft",
            "specification_generation",
            text,
        )

    def compare_suppliers(self, text: str) -> EVAResponse:
        self.calls.append(("compare_suppliers", text))
        return make_response("compare_suppliers", "supplier_comparison", text)

    def generate_recommendation(self, text: str) -> EVAResponse:
        self.calls.append(("generate_recommendation", text))
        return make_response(
            "generate_recommendation",
            "recommendation_generation",
            text,
        )


class ErrorEVAService(FakeEVAService):
    def analyze_purchasing_need(self, text: str) -> EVAResponse:
        raise ValueError("input_text must not be empty")


class TimeoutEVAService(FakeEVAService):
    def analyze_purchasing_need(self, text: str) -> EVAResponse:
        raise LLMTimeoutError("timeout")


class FakeNeedAnalysisWorkflow:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def analyze_purchasing_need(self, text: str) -> EVAResponse:
        self.calls.append(("workflow_analyze_purchasing_need", text))
        response = make_response(
            "analyze_purchasing_need",
            "purchasing_need_analysis",
            text,
        )
        return EVAResponse(
            metadata=response.metadata,
            generated_text="Mock response from LangGraph workflow",
            llm_response=response.llm_response,
            context_package=response.context_package,
            prompt_package=response.prompt_package,
            source_ids=response.source_ids,
            confidence_score=response.confidence_score,
            metadata_extra={"workflow": "purchasing_need_analysis"},
        )


class FakeSpecificationWorkflow:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def generate_specification_draft(self, text: str) -> EVAResponse:
        self.calls.append(("workflow_generate_specification_draft", text))
        response = make_response(
            "generate_specification_draft",
            "specification_generation",
            text,
        )
        return EVAResponse(
            metadata=response.metadata,
            generated_text="Mock response from specification workflow",
            llm_response=response.llm_response,
            context_package=response.context_package,
            prompt_package=response.prompt_package,
            source_ids=response.source_ids,
            confidence_score=response.confidence_score,
            metadata_extra={"workflow": "specification_generation"},
        )


class FakeSupplierComparisonWorkflow:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def compare_suppliers(self, text: str) -> EVAResponse:
        self.calls.append(("workflow_compare_suppliers", text))
        response = make_response(
            "compare_suppliers",
            "supplier_comparison",
            text,
        )
        return EVAResponse(
            metadata=response.metadata,
            generated_text="Mock response from supplier comparison workflow",
            llm_response=response.llm_response,
            context_package=response.context_package,
            prompt_package=response.prompt_package,
            source_ids=response.source_ids,
            confidence_score=response.confidence_score,
            metadata_extra={"workflow": "supplier_comparison"},
        )


class FakeRecommendationWorkflow:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def generate_recommendation(self, text: str) -> EVAResponse:
        self.calls.append(("workflow_generate_recommendation", text))
        response = make_response(
            "generate_recommendation",
            "recommendation_generation",
            text,
        )
        return EVAResponse(
            metadata=response.metadata,
            generated_text="Mock response from recommendation workflow",
            llm_response=response.llm_response,
            context_package=response.context_package,
            prompt_package=response.prompt_package,
            source_ids=response.source_ids,
            confidence_score=response.confidence_score,
            metadata_extra={"workflow": "recommendation_generation"},
        )


class FakeOrchestrator:
    def __init__(self) -> None:
        self.calls: list[tuple[str | None, str]] = []

    def run(self, request) -> EVAResponse:
        self.calls.append((request.operation, request.text))
        if request.operation == "specification_generation":
            return make_response(
                "generate_specification_draft",
                "specification_generation",
                request.text,
            )
        if "compare" in request.text.lower():
            return make_response(
                "compare_suppliers",
                "supplier_comparison",
                request.text,
            )
        return make_response(
            "analyze_purchasing_need",
            "purchasing_need_analysis",
            request.text,
        )


def make_response(operation: str, prompt_type: str, text: str) -> EVAResponse:
    entity = RetrievedEntity(
        entity_id="PN_API",
        entity_type="PurchasingNeed",
        source_path="kb/demo.json",
        raw_data={"title": text},
        relevance_score=0.9,
        match_reasons=["api_test"],
    )
    context = ContextPackage(
        query=text,
        sections=[
            ContextSection(
                name="purchasing_need",
                title="Purchasing Need",
                entities=[entity],
                source_ids=["PN_API"],
                confidence_score=0.9,
            )
        ],
        evidence_paths=[],
        supporting_evidence=["API test evidence"],
        source_ids=["PN_API"],
        confidence_score=0.9,
        total_entities=1,
    )
    prompt = PromptPackage(
        metadata=PromptMetadata(
            version="v1-test",
            prompt_type=prompt_type,
            generated_at="2026-07-03T00:00:00+00:00",
        ),
        system_instructions="system",
        retrieved_context="context",
        evidence="evidence",
        constraints="constraints",
        expected_output_format="format",
        full_prompt="full prompt",
        source_ids=["PN_API"],
        confidence_score=0.9,
    )
    llm = LLMResponse(
        generated_text=f"Mock response for {operation}",
        provider="mock",
        model="mock-model",
        usage={"total_tokens": 0},
        latency=0.0,
        timestamp="2026-07-03T00:00:00+00:00",
    )
    return EVAResponse(
        metadata=EVARequestMetadata(
            request_id="REQ_API",
            operation=operation,
            created_at="2026-07-03T00:00:00+00:00",
            input_text=text,
            retrieval_method="fake",
            prompt_type=prompt_type,
        ),
        generated_text=llm.generated_text,
        llm_response=llm,
        context_package=context,
        prompt_package=prompt,
        source_ids=["PN_API"],
        confidence_score=0.9,
    )


class APITests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.service = FakeEVAService()
        self.validation_service = ValidationService()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = str(Path(self.temp_dir.name) / "eva-api-test.db")
        self.decision_service = SupplierAwardDecisionService(
            self.validation_service,
            self._award_decision_repository(),
            supplier_pipeline_repository=self._supplier_pipeline_history_repository(),
        )
        self.app.dependency_overrides[get_eva_service] = lambda: self.service
        install_test_auth(self.app)
        self.app.dependency_overrides[get_eva_database] = lambda: EVADatabase(
            self.database_path
        )
        self.app.dependency_overrides[get_orchestration_history_repository] = (
            lambda: self._history_repository()
        )
        self.app.dependency_overrides[get_central_eva_orchestrator] = (
            lambda: CentralEVAOrchestrator(repository=self._eva_workflow_repository())
        )
        self.app.dependency_overrides[get_supplier_pipeline_history_repository] = (
            lambda: self._supplier_pipeline_history_repository()
        )
        self.app.dependency_overrides[get_gmail_supplier_response_repository] = (
            lambda: SQLiteGmailSupplierResponseRepository(EVADatabase(self.database_path))
        )
        self.app.dependency_overrides[get_offer_scoring_service] = lambda: OfferScoringService(
            SQLiteOfferScoreRepository(EVADatabase(self.database_path)),
            response_repository=SQLiteGmailSupplierResponseRepository(
                EVADatabase(self.database_path)
            ),
            facts_repository=SQLiteTenderFactsRepository(EVADatabase(self.database_path)),
            validation_service=self.validation_service,
            award_repository=self._award_decision_repository(),
        )
        self.app.dependency_overrides[get_optional_need_analysis_workflow] = lambda: None
        self.app.dependency_overrides[get_optional_specification_workflow] = lambda: None
        self.app.dependency_overrides[get_optional_supplier_comparison_workflow] = (
            lambda: None
        )
        self.app.dependency_overrides[get_optional_recommendation_workflow] = (
            lambda: None
        )
        self.app.dependency_overrides[get_validation_service] = (
            lambda: self.validation_service
        )
        self.app.dependency_overrides[get_supplier_award_decision_service] = (
            lambda: self.decision_service
        )
        self.app.dependency_overrides[get_tender_lifecycle_service] = (
            lambda: TenderLifecycleService(
                self._supplier_pipeline_history_repository(),
                self._award_decision_repository(),
                self.validation_service,
            )
        )
        self.app.dependency_overrides[get_tender_registry_service] = (
            lambda: TenderRegistryService(
                self._supplier_pipeline_history_repository(),
                TenderLifecycleService(
                    self._supplier_pipeline_history_repository(),
                    self._award_decision_repository(),
                    self.validation_service,
                ),
            )
        )
        self.app.dependency_overrides[get_tender_action_queue_service] = (
            lambda: TenderActionQueueService(
                TenderRegistryService(
                    self._supplier_pipeline_history_repository(),
                    TenderLifecycleService(
                        self._supplier_pipeline_history_repository(),
                        self._award_decision_repository(),
                        self.validation_service,
                    ),
                )
            )
        )
        self.app.dependency_overrides[get_tender_action_management_service] = (
            lambda: TenderActionManagementService(
                TenderActionQueueService(
                    TenderRegistryService(
                        self._supplier_pipeline_history_repository(),
                        TenderLifecycleService(
                            self._supplier_pipeline_history_repository(),
                            self._award_decision_repository(),
                            self.validation_service,
                        ),
                    )
                ),
                SQLiteTenderActionRepository(EVADatabase(self.database_path)),
                TenderActionAuditService(
                    SQLiteTenderActionAuditRepository(EVADatabase(self.database_path))
                ),
                TenderSLAService(
                    SQLiteTenderActionRepository(EVADatabase(self.database_path)),
                    SQLiteTenderSLARepository(EVADatabase(self.database_path)),
                    audit_service=TenderActionAuditService(
                        SQLiteTenderActionAuditRepository(
                            EVADatabase(self.database_path)
                        )
                    ),
                ),
            )
        )
        self.app.dependency_overrides[get_tender_action_dashboard_service] = (
            lambda: TenderActionDashboardService(
                SQLiteTenderActionRepository(EVADatabase(self.database_path)),
            )
        )
        self.app.dependency_overrides[get_tender_action_analytics_service] = (
            lambda: TenderActionAnalyticsService(
                SQLiteTenderActionRepository(EVADatabase(self.database_path)),
                SQLiteTenderActionReminderRepository(EVADatabase(self.database_path)),
            )
        )
        self.app.dependency_overrides[get_tender_action_audit_service] = (
            lambda: TenderActionAuditService(
                SQLiteTenderActionAuditRepository(EVADatabase(self.database_path))
            )
        )
        self.app.dependency_overrides[get_tender_action_report_service] = (
            lambda: TenderActionReportService(
                TenderActionDashboardService(
                    SQLiteTenderActionRepository(EVADatabase(self.database_path)),
                )
            )
        )
        self.app.dependency_overrides[get_tender_action_reminder_service] = (
            lambda: TenderActionReminderService(
                SQLiteTenderActionRepository(EVADatabase(self.database_path)),
                SQLiteTenderActionReminderRepository(EVADatabase(self.database_path)),
                TenderActionAuditService(
                    SQLiteTenderActionAuditRepository(EVADatabase(self.database_path))
                ),
            )
        )
        self.app.dependency_overrides[get_tender_sla_service] = (
            lambda: TenderSLAService(
                SQLiteTenderActionRepository(EVADatabase(self.database_path)),
                SQLiteTenderSLARepository(EVADatabase(self.database_path)),
                audit_service=TenderActionAuditService(
                    SQLiteTenderActionAuditRepository(EVADatabase(self.database_path))
                ),
            )
        )
        self.orchestrator = FakeOrchestrator()
        self.app.dependency_overrides[get_eva_orchestrator] = (
            lambda: self.orchestrator
        )
        self.client = TestClient(self.app)
        self.client.headers.update(AUTH_HEADERS)

    def tearDown(self) -> None:
        gc.collect()  # Windows keeps the files of open connections.
        self.app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def test_health(self) -> None:
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["service"], "eva-api")
        self.assertEqual(payload["persistence"]["status"], "ok")
        self.assertNotIn("database_path", payload["persistence"])
        self.assertEqual(payload["neo4j"]["status"], "not_checked")
        self.assertIn("configuration", payload)
        self.assertIn("gmail_oauth", payload["configuration"])

    def test_health_reports_unavailable_persistence(self) -> None:
        class UnavailableDatabase:
            database_path = "unavailable.db"

            def health_check(self) -> bool:
                raise PersistenceError("SQLite health check failed: test")

        self.app.dependency_overrides[get_eva_database] = lambda: UnavailableDatabase()

        response = self.client.get("/health")
        payload = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["status"], "degraded")
        self.assertEqual(payload["persistence"]["status"], "unavailable")
        self.assertNotIn("database_path", payload["persistence"])
        self.assertIn("SQLite health check failed", payload["persistence"]["error"])

    def test_health_configuration_readiness_is_non_secret(self) -> None:
        with patch.dict(
            os.environ,
            {
                "GOOGLE_CLIENT_ID": "client-id",
                "GOOGLE_CLIENT_SECRET": "super-secret",
                "GMAIL_OAUTH_REDIRECT_URI": "http://localhost:8000/integrations/gmail/oauth/callback",
                "GMAIL_PUBSUB_TOPIC_NAME": "projects/demo/topics/eva",
                "GMAIL_PUBSUB_SUBSCRIPTION_NAME": "projects/demo/subscriptions/eva",
                "GMAIL_PUBSUB_WEBHOOK_URL": "https://eva.example/integrations/gmail/pubsub/notifications",
                "EVA_DATABASE_PATH": self.database_path,
                "EVA_CORS_ORIGINS": "http://localhost:5173",
                "EVA_DISABLE_BACKGROUND_TASKS": "true",
            },
            clear=False,
        ):
            response = self.client.get("/health")

        payload = response.json()
        configuration = payload["configuration"]
        serialized = json.dumps(configuration)
        self.assertEqual(configuration["gmail_oauth"], "ready")
        self.assertEqual(configuration["gmail_watch"], "ready")
        self.assertEqual(configuration["pubsub"], "ready")
        self.assertEqual(configuration["oidc"], "missing_configuration")
        self.assertEqual(configuration["background_maintenance"], "disabled")
        self.assertNotIn("super-secret", serialized)
        self.assertIn("GMAIL_PUBSUB_OIDC_AUDIENCE", configuration["missing"]["oidc"])

    def test_analyze_need_endpoint(self) -> None:
        with patch.dict(os.environ, {"USE_LANGGRAPH_WORKFLOW": "false"}):
            response = self.client.post("/eva/analyze-need", json={"text": "Need laptops"})

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(
            payload["data"]["metadata"]["operation"],
            "analyze_purchasing_need",
        )
        self.assertEqual(payload["data"]["generated_text"], "Mock response for analyze_purchasing_need")
        self.assertEqual(self.service.calls, [("analyze_purchasing_need", "Need laptops")])

    def test_analyze_need_endpoint_uses_langgraph_when_enabled(self) -> None:
        workflow = FakeNeedAnalysisWorkflow()
        self.app.dependency_overrides[get_optional_need_analysis_workflow] = lambda: workflow

        with patch.dict(os.environ, {"USE_LANGGRAPH_WORKFLOW": "true"}):
            response = self.client.post("/eva/analyze-need", json={"text": "Need laptops"})

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(
            payload["data"]["generated_text"],
            "Mock response from LangGraph workflow",
        )
        self.assertEqual(
            workflow.calls,
            [("workflow_analyze_purchasing_need", "Need laptops")],
        )
        self.assertEqual(self.service.calls, [])

    def test_generate_specification_endpoint(self) -> None:
        with patch.dict(os.environ, {"USE_LANGGRAPH_SPECIFICATION_WORKFLOW": "false"}):
            response = self.client.post(
                "/eva/generate-specification",
                json={"text": "Need laptops"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["data"]["metadata"]["prompt_type"],
            "specification_generation",
        )
        self.assertEqual(
            self.service.calls,
            [("generate_specification_draft", "Need laptops")],
        )

    def test_generate_specification_endpoint_uses_langgraph_when_enabled(self) -> None:
        workflow = FakeSpecificationWorkflow()
        self.app.dependency_overrides[get_optional_specification_workflow] = (
            lambda: workflow
        )

        with patch.dict(os.environ, {"USE_LANGGRAPH_SPECIFICATION_WORKFLOW": "true"}):
            response = self.client.post(
                "/eva/generate-specification",
                json={"text": "Need laptops"},
            )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            payload["data"]["generated_text"],
            "Mock response from specification workflow",
        )
        self.assertEqual(
            workflow.calls,
            [("workflow_generate_specification_draft", "Need laptops")],
        )
        self.assertEqual(self.service.calls, [])

    def test_generated_specification_can_be_saved_as_tender(self) -> None:
        database = get_eva_database()
        sessions = ProcurementSessionService(SQLiteProcurementSessionRepository(database))
        session = session_with_answers(
            sessions, user_id="manager-1", tender_reference="RFP-2026-GEN"
        )
        specification = EnterpriseAIBrainService(
            specification_repository=SQLiteAISpecificationRepository(database)
        ).generate_specification(session)
        response = self.client.post(
            "/tenders/generated-specification",
            json={
                "session_id": session.session_id,
                "generation_id": specification.generation_id,
            },
        )
        payload = response.json()["data"]

        registry = self.client.get("/tenders?search=RFP-2026-GEN")
        dashboard = self.client.get("/tenders/actions/managed/dashboard")
        audit = self.client.get("/tenders/RFP-2026-GEN/audit")
        events = self.client.get(
            f"/supplier/pipeline-runs/{payload['pipeline_run_id']}/events"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["tender_reference"], "RFP-2026-GEN")
        self.assertTrue(payload["pipeline_run_id"])
        self.assertGreaterEqual(payload["synced_action_count"], 1)
        self.assertEqual(registry.status_code, 200)
        self.assertEqual(
            registry.json()["data"]["tenders"][0]["tender_reference"],
            "RFP-2026-GEN",
        )
        self.assertEqual(dashboard.status_code, 200)
        self.assertGreaterEqual(dashboard.json()["data"]["total_managed_actions"], 1)
        self.assertEqual(audit.status_code, 200)
        self.assertTrue(audit.json()["data"]["timelines"])
        self.assertEqual(events.status_code, 200)
        self.assertIn(
            "generated_specification_snapshot",
            [event["event_type"] for event in events.json()["data"]["events"]],
        )

    def test_compare_suppliers_endpoint(self) -> None:
        with patch.dict(
            os.environ,
            {"USE_LANGGRAPH_SUPPLIER_COMPARISON_WORKFLOW": "false"},
        ):
            response = self.client.post(
                "/eva/compare-suppliers",
                json={"text": "Tender for laptops"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["data"]["metadata"]["prompt_type"],
            "supplier_comparison",
        )
        self.assertEqual(
            self.service.calls,
            [("compare_suppliers", "Tender for laptops")],
        )

    def test_compare_suppliers_endpoint_uses_langgraph_when_enabled(self) -> None:
        workflow = FakeSupplierComparisonWorkflow()
        self.app.dependency_overrides[get_optional_supplier_comparison_workflow] = (
            lambda: workflow
        )

        with patch.dict(
            os.environ,
            {"USE_LANGGRAPH_SUPPLIER_COMPARISON_WORKFLOW": "true"},
        ):
            response = self.client.post(
                "/eva/compare-suppliers",
                json={"text": "Tender for laptops"},
            )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            payload["data"]["generated_text"],
            "Mock response from supplier comparison workflow",
        )
        self.assertEqual(
            workflow.calls,
            [("workflow_compare_suppliers", "Tender for laptops")],
        )
        self.assertEqual(self.service.calls, [])

    def test_generate_recommendation_endpoint(self) -> None:
        with patch.dict(
            os.environ,
            {"USE_LANGGRAPH_RECOMMENDATION_WORKFLOW": "false"},
        ):
            response = self.client.post(
                "/eva/generate-recommendation",
                json={"text": "Tender for laptops"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["data"]["metadata"]["prompt_type"],
            "recommendation_generation",
        )
        self.assertEqual(
            self.service.calls,
            [("generate_recommendation", "Tender for laptops")],
        )

    def test_generate_recommendation_endpoint_uses_langgraph_when_enabled(self) -> None:
        workflow = FakeRecommendationWorkflow()
        self.app.dependency_overrides[get_optional_recommendation_workflow] = (
            lambda: workflow
        )

        with patch.dict(
            os.environ,
            {"USE_LANGGRAPH_RECOMMENDATION_WORKFLOW": "true"},
        ):
            response = self.client.post(
                "/eva/generate-recommendation",
                json={"text": "Tender for laptops"},
            )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            payload["data"]["generated_text"],
            "Mock response from recommendation workflow",
        )
        self.assertEqual(
            workflow.calls,
            [("workflow_generate_recommendation", "Tender for laptops")],
        )
        self.assertEqual(self.service.calls, [])

    def test_eva_run_endpoint_routes_explicit_operation(self) -> None:
        response = self.client.post(
            "/eva/run",
            json={
                "operation": "specification_generation",
                "text": "Draft a specification for laptops",
            },
        )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            payload["data"]["metadata"]["prompt_type"],
            "specification_generation",
        )
        self.assertEqual(
            self.orchestrator.calls,
            [("specification_generation", "Draft a specification for laptops")],
        )

    def test_eva_run_endpoint_allows_inferred_operation(self) -> None:
        response = self.client.post(
            "/eva/run",
            json={"text": "Compare supplier offers for laptop tender"},
        )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            payload["data"]["metadata"]["prompt_type"],
            "supplier_comparison",
        )
        self.assertEqual(
            self.orchestrator.calls,
            [(None, "Compare supplier offers for laptop tender")],
        )

    def test_eva_run_endpoint_can_require_validation(self) -> None:
        orchestrator = EVAOrchestrator(
            need_analysis_workflow=FakeNeedAnalysisWorkflow(),  # type: ignore[arg-type]
            specification_workflow=FakeSpecificationWorkflow(),  # type: ignore[arg-type]
            supplier_comparison_workflow=FakeSupplierComparisonWorkflow(),  # type: ignore[arg-type]
            recommendation_workflow=FakeRecommendationWorkflow(),  # type: ignore[arg-type]
            validation_service=self.validation_service,
        )
        self.app.dependency_overrides[get_eva_orchestrator] = lambda: orchestrator

        response = self.client.post(
            "/eva/run",
            json={
                "operation": "recommendation_generation",
                "text": "Prepare an award recommendation",
                "require_validation": True,
                "validation_type": "award_recommendation_review",
                "requested_by": "procurement",
            },
        )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        validation = payload["data"]["metadata_extra"]["validation"]
        self.assertEqual(validation["status"], "pending")
        self.assertEqual(
            validation["request"]["validation_type"],
            "award_recommendation_review",
        )

        validation_id = validation["validation_id"]
        stored = self.client.get(f"/validation/{validation_id}")
        self.assertEqual(stored.status_code, 200)
        self.assertEqual(stored.json()["data"]["status"], "pending")
        self.assertIsNone(stored.json()["data"]["decision"])

    def test_eva_run_endpoint_with_history_attaches_run_id(self) -> None:
        orchestrator = EVAOrchestrator(
            need_analysis_workflow=FakeNeedAnalysisWorkflow(),  # type: ignore[arg-type]
            specification_workflow=FakeSpecificationWorkflow(),  # type: ignore[arg-type]
            supplier_comparison_workflow=FakeSupplierComparisonWorkflow(),  # type: ignore[arg-type]
            recommendation_workflow=FakeRecommendationWorkflow(),  # type: ignore[arg-type]
            validation_service=self.validation_service,
            history_repository=self._history_repository(),
        )
        self.app.dependency_overrides[get_eva_orchestrator] = lambda: orchestrator

        response = self.client.post(
            "/eva/run",
            json={"text": "Compare supplier offers for laptop tender"},
        )

        payload = response.json()
        run_id = payload["data"]["metadata_extra"]["run_id"]
        self.assertEqual(response.status_code, 200)
        self.assertTrue(run_id)
        stored = self.client.get(f"/eva/runs/{run_id}")
        self.assertEqual(stored.status_code, 200)
        self.assertEqual(stored.json()["data"]["status"], "completed")
        self.assertEqual(
            stored.json()["data"]["selected_operation"],
            "supplier_comparison",
        )

    def test_central_eva_workflow_api_start_resume_and_events(self) -> None:
        started = self.client.post(
            "/eva/workflows",
            json={
                "tender_reference": "RFP-CENTRAL",
                "metadata": {"evaluation_matrix": {"matrix_id": "m1"}},
            },
        )

        self.assertEqual(started.status_code, 200)
        workflow_id = started.json()["data"]["workflow_id"]
        self.assertEqual(started.json()["data"]["status"], "blocked")

        fetched = self.client.get(f"/eva/workflows/{workflow_id}")
        events = self.client.get(f"/eva/workflows/{workflow_id}/events")
        resumed = self.client.post(
            f"/eva/workflows/{workflow_id}/resume",
            json={"updates": {"human_validation_status": "approved"}},
        )

        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(events.status_code, 200)
        self.assertGreater(len(events.json()["data"]["events"]), 0)
        self.assertEqual(resumed.status_code, 200)
        self.assertEqual(resumed.json()["data"]["status"], "blocked")
        self.assertNotIn("award_decision_id", resumed.json()["data"]["metadata"])

    def test_workflow_resume_records_authenticated_actor_only(self) -> None:
        started = self.client.post(
            "/eva/workflows",
            json={
                "tender_reference": "RFP-AUTH",
                "metadata": {"evaluation_matrix": {"matrix_id": "m1"}},
            },
        )
        workflow_id = started.json()["data"]["workflow_id"]

        resumed = self.client.post(
            f"/eva/workflows/{workflow_id}/resume",
            json={
                "updates": {
                    "human_validation_status": "approved",
                    "comparison_id": "GC-FORGED",
                    "recommendation_id": "GAR-FORGED",
                    "evaluation_ids": ["GE-FORGED"],
                },
                "human_action": {
                    "action": "review",
                    "performed_by": "attacker@example.test",
                },
            },
        )
        events = self.client.get(f"/eva/workflows/{workflow_id}/events")

        self.assertEqual(resumed.status_code, 200)
        self.assertEqual(resumed.json()["data"]["status"], "blocked")
        human_events = [
            event
            for event in events.json()["data"]["events"]
            if event["status"] == "human_action"
        ]
        self.assertEqual(len(human_events), 1)
        self.assertEqual(
            human_events[0]["human_action"]["performed_by"],
            "procurement.manager@example.test",
        )
        self.assertNotIn("attacker@example.test", json.dumps(human_events[0]))

    def test_a_failed_workflow_names_its_stage_without_the_technical_error(self) -> None:
        orchestrator = self.app.dependency_overrides[get_central_eva_orchestrator]()
        agent = orchestrator.agents[EVAWorkflowStage.MAILBOX_INTAKE]
        self.app.dependency_overrides[get_central_eva_orchestrator] = lambda: orchestrator
        with patch.object(agent, "execute", side_effect=OSError("C:/secret")):
            failed = self.client.post("/eva/workflows", json={"tender_reference": "RFP-F"})

        self.assertEqual(failed.status_code, 500)
        self.assertRegex(
            failed.json()["detail"], r"^Workflow \S+ stopped at mailbox_intake\. It can be resumed\.$"
        )
        workflow_id = failed.json()["detail"].split()[1]
        resumed = self.client.post(f"/eva/workflows/{workflow_id}/resume", json={})
        self.assertEqual(resumed.json()["data"]["status"], "awaiting_evaluation_matrix")

    def test_a_workflow_goes_on_when_gmail_is_not_configured(self) -> None:
        missing = HTTPException(status_code=500, detail="Missing Gmail OAuth configuration")
        with patch(
            "src.api.dependencies.get_gmail_inbox_processing_service", side_effect=missing
        ), patch("src.api.dependencies.get_eva_workflow_repository", self._eva_workflow_repository):
            state = get_central_eva_orchestrator().start(tender_reference="RFP-G")

        self.assertEqual(state.status, EVAWorkflowStatus.BLOCKED)  # Unknown tender.

    def test_the_workflows_can_be_listed_by_status(self) -> None:
        self.app.dependency_overrides[get_eva_workflow_repository] = self._eva_workflow_repository
        self.client.post("/eva/workflows", json={"tender_reference": "RFP-L"})
        waiting = self.client.get(
            "/eva/workflows", params={"status": "awaiting_evaluation_matrix"}
        ).json()["data"]["workflows"]
        interrupted = self.client.get("/eva/workflows", params={"status": "interrupted"})

        self.assertEqual([item["tender_reference"] for item in waiting], ["RFP-L"])
        self.assertEqual(interrupted.json()["data"]["workflows"], [])

    def test_central_eva_workflow_api_missing_workflow_returns_404(self) -> None:
        state = self.client.get("/eva/workflows/missing")
        events = self.client.get("/eva/workflows/missing/events")
        resumed = self.client.post(
            "/eva/workflows/missing/resume",
            json={"updates": {}},
        )

        self.assertEqual(state.status_code, 404)
        self.assertEqual(events.status_code, 404)
        self.assertEqual(resumed.status_code, 404)

    def test_eva_run_history_endpoints(self) -> None:
        orchestrator = EVAOrchestrator(
            need_analysis_workflow=FakeNeedAnalysisWorkflow(),  # type: ignore[arg-type]
            specification_workflow=FakeSpecificationWorkflow(),  # type: ignore[arg-type]
            supplier_comparison_workflow=FakeSupplierComparisonWorkflow(),  # type: ignore[arg-type]
            recommendation_workflow=FakeRecommendationWorkflow(),  # type: ignore[arg-type]
            validation_service=self.validation_service,
            history_repository=self._history_repository(),
        )
        self.app.dependency_overrides[get_eva_orchestrator] = lambda: orchestrator
        created = self.client.post(
            "/eva/run",
            json={
                "operation": "specification_generation",
                "text": "Draft a laptop specification",
            },
        )
        run_id = created.json()["data"]["metadata_extra"]["run_id"]

        all_runs = self.client.get("/eva/runs")
        by_status = self.client.get("/eva/runs?status=completed")
        by_operation = self.client.get("/eva/runs?operation=specification_generation")
        events = self.client.get(f"/eva/runs/{run_id}/events")

        self.assertEqual(all_runs.status_code, 200)
        self.assertEqual(len(all_runs.json()["data"]["runs"]), 1)
        self.assertEqual(by_status.status_code, 200)
        self.assertEqual(by_operation.status_code, 200)
        self.assertEqual(
            by_operation.json()["data"]["runs"][0]["selected_operation"],
            "specification_generation",
        )
        self.assertEqual(events.status_code, 200)
        self.assertEqual(
            [event["event_type"] for event in events.json()["data"]["events"]],
            [
                "request_received",
                "operation_selected",
                "workflow_started",
                "workflow_completed",
                "run_completed",
            ],
        )
        self.assertEqual(all_runs.json()["data"]["pagination"]["total"], 1)
        self.assertFalse(all_runs.json()["data"]["pagination"]["has_more"])

    def test_eva_run_history_pagination_and_filters(self) -> None:
        repository = self._history_repository()
        repository.save_run(
            _api_orchestration_run(
                "RUN-001",
                OrchestrationRunStatus.COMPLETED,
                "supplier_comparison",
                "2026-07-10T00:00:00+00:00",
            )
        )
        repository.save_run(
            _api_orchestration_run(
                "RUN-002",
                OrchestrationRunStatus.COMPLETED,
                "recommendation_generation",
                "2026-07-11T00:00:00+00:00",
            )
        )
        repository.save_run(
            _api_orchestration_run(
                "RUN-003",
                OrchestrationRunStatus.FAILED,
                "supplier_comparison",
                "2026-07-12T00:00:00+00:00",
            )
        )

        page = self.client.get("/eva/runs?limit=2&offset=1")
        by_status = self.client.get("/eva/runs?status=completed&limit=10")
        by_operation = self.client.get("/eva/runs?operation=supplier_comparison")
        by_date = self.client.get(
            "/eva/runs?start_at=2026-07-11T00:00:00Z"
            "&end_at=2026-07-12T23:59:59Z"
        )

        self.assertEqual(page.status_code, 200)
        self.assertEqual(
            [run["run_id"] for run in page.json()["data"]["runs"]],
            ["RUN-002", "RUN-003"],
        )
        self.assertEqual(
            page.json()["data"]["pagination"],
            {
                "limit": 2,
                "offset": 1,
                "returned": 2,
                "total": 3,
                "has_more": False,
            },
        )
        self.assertEqual(
            [run["run_id"] for run in by_status.json()["data"]["runs"]],
            ["RUN-001", "RUN-002"],
        )
        self.assertEqual(
            [run["run_id"] for run in by_operation.json()["data"]["runs"]],
            ["RUN-001", "RUN-003"],
        )
        self.assertEqual(
            [run["run_id"] for run in by_date.json()["data"]["runs"]],
            ["RUN-002", "RUN-003"],
        )

    def test_eva_run_history_validation_errors(self) -> None:
        cases = [
            "/eva/runs?limit=0",
            "/eva/runs?limit=201",
            "/eva/runs?offset=-1",
            "/eva/runs?status=completed&operation=supplier_comparison",
            "/eva/runs?start_at=not-a-date",
            (
                "/eva/runs?start_at=2026-07-13T00:00:00Z"
                "&end_at=2026-07-12T00:00:00Z"
            ),
        ]

        for path in cases:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 400)

    def test_eva_run_history_endpoint_errors(self) -> None:
        invalid_status = self.client.get("/eva/runs?status=unknown")
        invalid_operation = self.client.get("/eva/runs?operation=unknown")
        missing_run = self.client.get("/eva/runs/missing")
        missing_events = self.client.get("/eva/runs/missing/events")

        self.assertEqual(invalid_status.status_code, 400)
        self.assertEqual(invalid_operation.status_code, 400)
        self.assertEqual(missing_run.status_code, 404)
        self.assertEqual(missing_events.status_code, 404)

    def test_eva_run_cleanup_dry_run_and_delete(self) -> None:
        repository = self._history_repository()
        repository.save_run(
            _api_orchestration_run(
                "RUN-OLD",
                OrchestrationRunStatus.COMPLETED,
                "supplier_comparison",
                "2026-01-01T00:00:00+00:00",
            )
        )
        repository.save_run(
            _api_orchestration_run(
                "RUN-STARTED",
                OrchestrationRunStatus.STARTED,
                "supplier_comparison",
                "2026-01-01T00:00:00+00:00",
            )
        )
        repository.save_event(_api_orchestration_event("RUN-OLD", 1))
        repository.save_event(_api_orchestration_event("RUN-STARTED", 1))

        dry_run = self.client.post(
            "/eva/runs/cleanup",
            json={
                "older_than_days": 1,
                "statuses": ["completed", "failed"],
                "dry_run": True,
            },
        )
        after_dry_run = self.client.get("/eva/runs?limit=10")
        deleted = self.client.post(
            "/eva/runs/cleanup",
            json={
                "older_than_days": 1,
                "statuses": ["completed", "failed"],
                "dry_run": False,
            },
        )

        self.assertEqual(dry_run.status_code, 200)
        self.assertTrue(dry_run.json()["data"]["dry_run"])
        self.assertEqual(dry_run.json()["data"]["runs_matched"], 1)
        self.assertEqual(dry_run.json()["data"]["events_deleted"], 1)
        self.assertEqual(after_dry_run.json()["data"]["pagination"]["total"], 2)
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json()["data"]["runs_deleted"], 1)
        self.assertEqual(self.client.get("/eva/runs/RUN-OLD").status_code, 404)
        self.assertEqual(self.client.get("/eva/runs/RUN-STARTED").status_code, 200)
        self.assertEqual(
            self.client.get("/eva/runs/RUN-OLD/events").status_code,
            404,
        )

    def test_eva_run_cleanup_validation_errors(self) -> None:
        cases = [
            {"older_than_days": 0, "statuses": ["completed"], "dry_run": True},
            {"older_than_days": 90, "statuses": ["started"], "dry_run": True},
            {"older_than_days": 90, "statuses": ["unknown"], "dry_run": True},
        ]

        for payload in cases:
            with self.subTest(payload=payload):
                response = self.client.post("/eva/runs/cleanup", json=payload)
                self.assertEqual(response.status_code, 400)

    def test_supplier_pipeline_endpoint(self) -> None:
        response = self.client.post(
            "/supplier/pipeline",
            json={
                "emails": [
                    {
                        "message_id": "MSG-001",
                        "sender": "Acme Cloud <sales@acme-cloud.com>",
                        "recipients": ["procurement@example.com"],
                        "subject": "Technical and financial offer for RFP-2026-IT",
                        "body": (
                            "Our total proposed price is 48,500 USD. Delivery time "
                            "is 14 days. Warranty period: 36 months."
                        ),
                        "attachments": [
                            {
                                "filename": "Acme_Technical_Offer_RFP-2026-IT.pdf",
                                "content_type": "application/pdf",
                                "size_bytes": 2048,
                            },
                            {
                                "filename": "Acme_Financial_Offer_RFP-2026-IT.xlsx",
                                "content_type": (
                                    "application/vnd.openxmlformats-officedocument."
                                    "spreadsheetml.sheet"
                                ),
                                "size_bytes": 1024,
                            },
                        ],
                    }
                ]
            },
        )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["data"]["pipeline_run_id"])
        self.assertEqual(
            payload["data"]["mailbox_intake"]["procurement_email_count"],
            1,
        )
        self.assertEqual(
            payload["data"]["mailbox_intake"]["detected_submission_count"],
            1,
        )
        pipeline_item = payload["data"]["supplier_pipeline"][0]
        self.assertEqual(
            pipeline_item["response_draft"]["supplier_name"],
            "Acme Cloud",
        )
        self.assertEqual(
            pipeline_item["response_draft"]["commercial_info"]["proposed_price"],
            48500.0,
        )
        self.assertEqual(
            pipeline_item["evaluation"]["recommendation_hint"],
            "Strong candidate for detailed evaluation.",
        )
        self.assertEqual(
            payload["data"]["ranking_result"]["best_supplier"]["supplier_name"],
            "Acme Cloud",
        )
        self.assertEqual(
            payload["data"]["award_recommendation"]["recommended_supplier_name"],
            "Acme Cloud",
        )
        self.assertNotIn("validation", payload["data"])
        stored = self.client.get(
            f"/supplier/pipeline-runs/{payload['data']['pipeline_run_id']}"
        )
        self.assertEqual(stored.status_code, 200)
        self.assertEqual(stored.json()["data"]["status"], "completed")
        self.assertEqual(stored.json()["data"]["detected_submission_count"], 1)
        self.assertEqual(
            stored.json()["data"]["best_supplier_name"],
            "Acme Cloud",
        )

    def test_supplier_pipeline_history_events_are_ordered(self) -> None:
        created = self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email(), _incomplete_supplier_email()]},
        )
        pipeline_run_id = created.json()["data"]["pipeline_run_id"]

        response = self.client.get(f"/supplier/pipeline-runs/{pipeline_run_id}/events")
        event_types = [
            event["event_type"] for event in response.json()["data"]["events"]
        ]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(event_types[0], "pipeline_received")
        self.assertIn("mailbox_scan_completed", event_types)
        self.assertEqual(event_types.count("submission_detected"), 2)
        self.assertEqual(event_types.count("extraction_completed"), 2)
        self.assertEqual(event_types.count("evaluation_completed"), 2)
        self.assertIn("ranking_completed", event_types)
        self.assertEqual(event_types[-1], "pipeline_completed")

    def test_supplier_pipeline_validation_id_is_linked_to_history(self) -> None:
        response = self.client.post(
            "/supplier/pipeline",
            json={
                "emails": [_complete_supplier_email()],
                "require_validation": True,
                "requested_by": "procurement",
            },
        )

        payload = response.json()["data"]
        run = self.client.get(f"/supplier/pipeline-runs/{payload['pipeline_run_id']}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            run.json()["data"]["validation_id"],
            payload["validation"]["validation_id"],
        )
        self.assertTrue(run.json()["data"]["validation_requested"])

    def test_supplier_pipeline_history_endpoints_with_filters(self) -> None:
        repository = self._supplier_pipeline_history_repository()
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-001",
                SupplierPipelineRunStatus.COMPLETED,
                "RFP-2026-IT",
                "2026-07-13T00:00:01+00:00",
            )
        )
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-002",
                SupplierPipelineRunStatus.FAILED,
                "RFP-2026-FAC",
                "2026-07-13T00:00:02+00:00",
            )
        )
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-003",
                SupplierPipelineRunStatus.COMPLETED,
                "RFP-2026-IT",
                "2026-07-13T00:00:03+00:00",
            )
        )
        repository.save_event(_api_supplier_pipeline_event("PIPE-001", 1))

        page = self.client.get("/supplier/pipeline-runs?limit=2&offset=1")
        by_status = self.client.get("/supplier/pipeline-runs?status=completed")
        by_tender = self.client.get(
            "/supplier/pipeline-runs?tender_reference=RFP-2026-IT"
        )
        events = self.client.get("/supplier/pipeline-runs/PIPE-001/events")

        self.assertEqual(page.status_code, 200)
        self.assertEqual(
            [run["pipeline_run_id"] for run in page.json()["data"]["runs"]],
            ["PIPE-002", "PIPE-003"],
        )
        self.assertEqual(page.json()["data"]["pagination"]["total"], 3)
        self.assertEqual(
            [run["pipeline_run_id"] for run in by_status.json()["data"]["runs"]],
            ["PIPE-001", "PIPE-003"],
        )
        self.assertEqual(
            [run["pipeline_run_id"] for run in by_tender.json()["data"]["runs"]],
            ["PIPE-001", "PIPE-003"],
        )
        self.assertEqual(events.status_code, 200)
        self.assertEqual(
            events.json()["data"]["events"][0]["event_type"],
            "pipeline_received",
        )

    def test_supplier_pipeline_history_endpoint_errors(self) -> None:
        cases = [
            "/supplier/pipeline-runs?status=unknown",
            "/supplier/pipeline-runs?limit=0",
            "/supplier/pipeline-runs?limit=201",
            "/supplier/pipeline-runs?offset=-1",
            "/supplier/pipeline-runs?status=completed&tender_reference=RFP-2026-IT",
        ]

        for path in cases:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 400)
        self.assertEqual(
            self.client.get("/supplier/pipeline-runs/missing").status_code,
            404,
        )
        self.assertEqual(
            self.client.get("/supplier/pipeline-runs/missing/events").status_code,
            404,
        )

    def test_supplier_pipeline_failed_run_is_persisted(self) -> None:
        class FailingExtractionService:
            def extract(self, *args, **kwargs):
                raise RuntimeError("extraction failed")

        self.app.dependency_overrides[get_supplier_response_extraction_service] = (
            lambda: FailingExtractionService()
        )

        with self.assertRaises(RuntimeError):
            self.client.post(
                "/supplier/pipeline",
                json={"emails": [_complete_supplier_email()]},
            )

        runs = self._supplier_pipeline_history_repository().list_runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0].status, SupplierPipelineRunStatus.FAILED)
        self.assertEqual(runs[0].error_type, "RuntimeError")
        events = self._supplier_pipeline_history_repository().get_events(
            runs[0].pipeline_run_id
        )
        self.assertEqual(events[-1].event_type, "pipeline_failed")

    def test_supplier_pipeline_still_works_without_history_repository(self) -> None:
        self.app.dependency_overrides[get_supplier_pipeline_history_repository] = (
            lambda: None
        )

        response = self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()]},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["data"]["pipeline_run_id"])

    def test_supplier_pipeline_ranks_multiple_suppliers(self) -> None:
        response = self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email(), _incomplete_supplier_email()]},
        )

        payload = response.json()
        ranking = payload["data"]["ranking_result"]["ranking"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            payload["data"]["mailbox_intake"]["detected_submission_count"],
            2,
        )
        self.assertEqual(len(payload["data"]["supplier_pipeline"]), 2)
        self.assertEqual(len(ranking), 2)
        self.assertEqual(ranking[0]["supplier_name"], "Acme Cloud")
        self.assertEqual(ranking[0]["position"], 1)
        self.assertEqual(ranking[1]["supplier_name"], "Bravo IT")
        self.assertGreater(
            ranking[0]["overall_score"],
            ranking[1]["overall_score"],
        )

    def test_supplier_pipeline_selects_best_supplier(self) -> None:
        response = self.client.post(
            "/supplier/pipeline",
            json={"emails": [_incomplete_supplier_email(), _complete_supplier_email()]},
        )

        payload = response.json()
        recommendation = payload["data"]["award_recommendation"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            payload["data"]["ranking_result"]["best_supplier"]["supplier_name"],
            "Acme Cloud",
        )
        self.assertEqual(
            recommendation["recommended_supplier_name"],
            "Acme Cloud",
        )
        self.assertTrue(recommendation["human_validation_required"])

    def test_supplier_pipeline_with_validation_creates_pending_record(self) -> None:
        response = self.client.post(
            "/supplier/pipeline",
            json={
                "emails": [_complete_supplier_email(), _incomplete_supplier_email()],
                "require_validation": True,
                "requested_by": "procurement",
            },
        )

        payload = response.json()
        validation = payload["data"]["validation"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(validation["status"], "pending")
        self.assertEqual(
            validation["request"]["validation_type"],
            "supplier_award_recommendation",
        )
        self.assertEqual(
            validation["request"]["requested_by"],
            "procurement.manager@example.test",
        )
        self.assertEqual(
            validation["request"]["target_id"],
            "supplier:Acme Cloud",
        )
        self.assertEqual(
            validation["request"]["eva_response"]["award_recommendation"][
                "recommended_supplier_name"
            ],
            "Acme Cloud",
        )
        self.assertIsNone(validation["decision"])

    def test_supplier_pipeline_validation_record_can_be_retrieved(self) -> None:
        created = self.client.post(
            "/supplier/pipeline",
            json={
                "emails": [_complete_supplier_email()],
                "require_validation": True,
                "validation_type": "supplier_award_committee_review",
                "requested_by": "buyer",
            },
        )
        validation_id = created.json()["data"]["validation"]["validation_id"]

        response = self.client.get(f"/validation/{validation_id}")
        payload = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["data"]["validation_id"], validation_id)
        self.assertEqual(payload["data"]["status"], "pending")
        self.assertEqual(
            payload["data"]["request"]["validation_type"],
            "supplier_award_committee_review",
        )
        self.assertIsNone(payload["data"]["decision"])

    def test_supplier_pipeline_trace_before_validation(self) -> None:
        created = self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()]},
        )
        pipeline_run_id = created.json()["data"]["pipeline_run_id"]

        response = self.client.get(f"/supplier/pipeline-runs/{pipeline_run_id}/trace")
        payload = response.json()["data"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            payload["supplier_pipeline_run"]["pipeline_run_id"],
            pipeline_run_id,
        )
        self.assertIsNone(payload["validation_record"])
        self.assertIsNone(payload["validation_decision"])
        self.assertIsNone(payload["final_award_decision"])
        self.assertEqual(
            payload["award_recommendation_snapshot"]["recommended_supplier_name"],
            "Acme Cloud",
        )

    def test_supplier_pipeline_trace_with_pending_validation(self) -> None:
        created = self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        pipeline_run_id = created.json()["data"]["pipeline_run_id"]
        validation_id = created.json()["data"]["validation"]["validation_id"]

        response = self.client.get(f"/supplier/pipeline-runs/{pipeline_run_id}/trace")
        payload = response.json()["data"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["validation_record"]["validation_id"], validation_id)
        self.assertEqual(payload["validation_record"]["status"], "pending")
        self.assertIsNone(payload["validation_decision"])
        self.assertIsNone(payload["final_award_decision"])

    def test_tender_registry_empty(self) -> None:
        response = self.client.get("/tenders")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["tenders"], [])
        self.assertEqual(response.json()["data"]["pagination"]["total"], 0)

    def test_tender_registry_multiple_tenders_and_pagination(self) -> None:
        repository = self._supplier_pipeline_history_repository()
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-001",
                SupplierPipelineRunStatus.COMPLETED,
                "RFP-2026-IT",
                "2026-07-13T00:00:01+00:00",
            )
        )
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-002",
                SupplierPipelineRunStatus.FAILED,
                "RFP-2026-FAC",
                "2026-07-14T00:00:01+00:00",
            )
        )

        response = self.client.get("/tenders?limit=1&offset=0")
        payload = response.json()["data"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(payload["tenders"]), 1)
        self.assertEqual(payload["tenders"][0]["tender_reference"], "RFP-2026-FAC")
        self.assertEqual(payload["pagination"]["total"], 2)
        self.assertTrue(payload["pagination"]["has_more"])

    def test_tender_registry_filters(self) -> None:
        repository = self._supplier_pipeline_history_repository()
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-001",
                SupplierPipelineRunStatus.COMPLETED,
                "RFP-2026-IT",
                "2026-07-13T00:00:01+00:00",
            )
        )
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-002",
                SupplierPipelineRunStatus.FAILED,
                "RFP-2026-FAC",
                "2026-07-14T00:00:01+00:00",
            )
        )

        by_status = self.client.get("/tenders?lifecycle_status=failed")
        by_search = self.client.get("/tenders?search=fac")
        by_date = self.client.get(
            "/tenders?start_at=2026-07-14T00:00:00Z"
        )

        self.assertEqual(
            [item["tender_reference"] for item in by_status.json()["data"]["tenders"]],
            ["RFP-2026-FAC"],
        )
        self.assertEqual(
            [item["tender_reference"] for item in by_search.json()["data"]["tenders"]],
            ["RFP-2026-FAC"],
        )
        self.assertEqual(
            [item["tender_reference"] for item in by_date.json()["data"]["tenders"]],
            ["RFP-2026-FAC"],
        )

    def test_tender_registry_invalid_filters(self) -> None:
        cases = [
            "/tenders?lifecycle_status=unknown",
            "/tenders?limit=0",
            "/tenders?limit=201",
            "/tenders?offset=-1",
            "/tenders?start_at=invalid",
            (
                "/tenders?start_at=2026-07-15T00:00:00+00:00"
                "&end_at=2026-07-14T00:00:00+00:00"
            ),
        ]

        for path in cases:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 400)

    def test_tender_portfolio_summary(self) -> None:
        repository = self._supplier_pipeline_history_repository()
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-001",
                SupplierPipelineRunStatus.COMPLETED,
                "RFP-2026-IT",
                "2026-07-13T00:00:01+00:00",
            )
        )
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-002",
                SupplierPipelineRunStatus.FAILED,
                "RFP-2026-FAC",
                "2026-07-14T00:00:01+00:00",
            )
        )

        response = self.client.get("/tenders/summary")
        payload = response.json()["data"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["total_tenders"], 2)
        self.assertEqual(payload["counts_by_lifecycle_status"]["failed"], 1)
        self.assertEqual(
            payload["counts_by_lifecycle_status"]["recommendation_ready"],
            1,
        )
        self.assertEqual(payload["failed_tenders"], 1)
        self.assertEqual(payload["total_pipeline_runs"], 2)
        self.assertEqual(payload["total_supplier_responses"], 4)

    def test_tender_action_queue_empty(self) -> None:
        response = self.client.get("/tenders/actions")
        summary = self.client.get("/tenders/actions/summary")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["actions"], [])
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.json()["data"]["total_actions"], 0)

    def test_tender_action_queue_endpoint_filters_and_summary(self) -> None:
        pending = self.client.post(
            "/supplier/pipeline",
            headers=SECOND_MANAGER_HEADERS,
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        pending_validation_id = pending.json()["data"]["validation"]["validation_id"]
        self.client.post(
            f"/validation/{pending_validation_id}/decision",
            json={
                "status": "changes_requested",
                "decided_by": "procurement_manager",
                "comments": "Clarify warranty.",
            },
        )
        repository = self._supplier_pipeline_history_repository()
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-FAILED",
                SupplierPipelineRunStatus.FAILED,
                "RFP-2026-FAC",
                "2026-07-14T00:00:01+00:00",
            )
        )
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-STARTED",
                SupplierPipelineRunStatus.STARTED,
                "RFP-2026-HR",
                "2026-07-15T00:00:01+00:00",
            )
        )
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-WARN",
                SupplierPipelineRunStatus.COMPLETED,
                "RFP-2026-WARN",
                "2026-07-16T00:00:01+00:00",
                validation_id="VAL-MISSING",
            )
        )

        response = self.client.get("/tenders/actions")
        by_type = self.client.get(
            "/tenders/actions?action_type=investigate_failed_pipeline"
        )
        by_priority = self.client.get("/tenders/actions?priority=critical")
        by_status = self.client.get("/tenders/actions?lifecycle_status=failed")
        search = self.client.get("/tenders/actions?search=hr")
        page = self.client.get("/tenders/actions?limit=2&offset=1")
        summary = self.client.get("/tenders/actions/summary")

        actions = response.json()["data"]["actions"]
        self.assertEqual(response.status_code, 200)
        self.assertEqual(actions[0]["priority"], "critical")
        self.assertEqual(actions[0]["action_type"], "investigate_failed_pipeline")
        self.assertEqual(by_type.json()["data"]["pagination"]["total"], 1)
        self.assertEqual(by_priority.json()["data"]["pagination"]["total"], 1)
        self.assertEqual(by_status.json()["data"]["actions"][0]["tender_reference"], "RFP-2026-FAC")
        self.assertEqual(search.json()["data"]["actions"][0]["action_type"], "resume_started_pipeline")
        self.assertEqual(page.json()["data"]["pagination"]["returned"], 2)
        self.assertGreaterEqual(summary.json()["data"]["total_actions"], 4)
        self.assertEqual(summary.json()["data"]["failed_tenders"], 1)
        self.assertEqual(summary.json()["data"]["tenders_with_warnings"], 1)

    def test_tender_action_queue_invalid_filters(self) -> None:
        cases = [
            "/tenders/actions?action_type=unknown",
            "/tenders/actions?priority=urgent",
            "/tenders/actions?lifecycle_status=unknown",
            "/tenders/actions?limit=0",
            "/tenders/actions?limit=201",
            "/tenders/actions?offset=-1",
        ]

        for path in cases:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 400)

    def test_managed_tender_action_sync_and_listing(self) -> None:
        self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )

        synced = self.client.post("/tenders/actions/sync")
        listed = self.client.get("/tenders/actions/managed?state=open")

        self.assertEqual(synced.status_code, 200)
        self.assertEqual(len(synced.json()["data"]["actions"]), 1)
        self.assertEqual(synced.json()["data"]["actions"][0]["state"], "open")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["data"]["pagination"]["total"], 1)
        listed_action = listed.json()["data"]["actions"][0]
        self.assertIn("sla_status", listed_action)
        self.assertIn("escalation_level", listed_action)
        self.assertIn("due_at", listed_action)

    def test_managed_tender_action_listing_uses_bulk_sla_lookup_once(self) -> None:
        repository = self._tender_action_repository()
        first = _api_tender_action_record(
            "RFP-2026-IT:review_validation",
            metadata={"due_at": "2026-07-30T10:00:00+00:00"},
        )
        second = _api_tender_action_record("RFP-2026-FAC:review_validation")
        repository.save(first)
        repository.save(second)
        counting_sla_service = _CountingAPIService(
            {
                first.action_id: _api_tender_sla(first.action_id),
            }
        )
        self.app.dependency_overrides[get_tender_sla_service] = (
            lambda: counting_sla_service
        )

        response = self.client.get("/tenders/actions/managed?limit=20")

        actions = response.json()["data"]["actions"]
        by_id = {action["action_id"]: action for action in actions}
        self.assertEqual(response.status_code, 200)
        self.assertEqual(counting_sla_service.get_many_calls, 1)
        self.assertEqual(counting_sla_service.get_sla_calls, 0)
        self.assertEqual(by_id[first.action_id]["sla_status"], "warning")
        self.assertEqual(by_id[first.action_id]["escalation_level"], 1)
        self.assertEqual(
            by_id[first.action_id]["due_at"],
            "2026-07-31T10:00:00+00:00",
        )
        self.assertIsNone(by_id[second.action_id]["sla_status"])
        self.assertIsNone(by_id[second.action_id]["escalation_level"])
        self.assertIsNone(by_id[second.action_id]["due_at"])

    def test_managed_tender_action_listing_uses_due_at_fallback_without_sla(self) -> None:
        action = _api_tender_action_record(
            "RFP-2026-IT:review_validation",
            metadata={"due_at": "2026-07-30T10:00:00+00:00"},
        )
        self._tender_action_repository().save(action)
        counting_sla_service = _CountingAPIService({})
        self.app.dependency_overrides[get_tender_sla_service] = (
            lambda: counting_sla_service
        )

        response = self.client.get("/tenders/actions/managed")

        payload = response.json()["data"]["actions"][0]
        self.assertEqual(counting_sla_service.get_many_calls, 1)
        self.assertIsNone(payload["sla_status"])
        self.assertIsNone(payload["escalation_level"])
        self.assertEqual(payload["due_at"], "2026-07-30T10:00:00+00:00")

    def test_managed_tender_action_empty_listing_uses_safe_bulk_sla_lookup(self) -> None:
        counting_sla_service = _CountingAPIService({})
        self.app.dependency_overrides[get_tender_sla_service] = (
            lambda: counting_sla_service
        )

        response = self.client.get("/tenders/actions/managed")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["actions"], [])
        self.assertEqual(counting_sla_service.get_many_calls, 1)
        self.assertEqual(counting_sla_service.get_sla_calls, 0)

    def test_managed_tender_action_dashboard(self) -> None:
        self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        action = self.client.post("/tenders/actions/sync").json()["data"]["actions"][0]
        repository = self._tender_action_repository()
        record = repository.get(action["action_id"])
        repository.save(
            replace(
                record,
                assigned_to="buyer_1",
                assigned_role="buyer",
                metadata={**record.metadata, "due_at": "2099-07-16T00:00:00+00:00"},
            )
        )

        response = self.client.get("/tenders/actions/managed/dashboard")
        payload = response.json()["data"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["total_managed_actions"], 1)
        self.assertEqual(payload["open_actions"], 1)
        self.assertEqual(payload["actions_by_priority"]["high"], 1)
        self.assertEqual(payload["actions_by_assignee"]["buyer_1"], 1)
        self.assertEqual(payload["actions_by_role"]["buyer"], 1)
        self.assertEqual(payload["actions_by_tender"]["RFP-2026-IT"], 1)
        self.assertEqual(payload["upcoming_due_actions"][0]["action_id"], action["action_id"])

    def test_managed_tender_action_report_json_and_csv(self) -> None:
        self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        action = self.client.post("/tenders/actions/sync").json()["data"]["actions"][0]
        repository = self._tender_action_repository()
        record = repository.get(action["action_id"])
        repository.save(
            replace(
                record,
                assigned_to="buyer_1",
                assigned_role="buyer",
                metadata={**record.metadata, "due_at": "2099-07-16T00:00:00+00:00"},
            )
        )

        json_response = self.client.get("/tenders/actions/managed/report?format=json")
        csv_response = self.client.get("/tenders/actions/managed/report?format=csv")
        after = self.client.get("/tenders/actions/managed")

        json_payload = json_response.json()["data"]
        self.assertEqual(json_response.status_code, 200)
        self.assertIn("application/json", json_response.headers["content-type"])
        self.assertEqual(json_payload["dashboard_summary"]["total_managed_actions"], 1)
        self.assertEqual(json_payload["priority_summary"]["high"], 1)
        self.assertEqual(json_payload["assignee_summary"]["buyer_1"], 1)
        self.assertEqual(
            json_payload["upcoming_due_actions"][0]["action_id"],
            action["action_id"],
        )
        self.assertEqual(csv_response.status_code, 200)
        self.assertIn("text/csv", csv_response.headers["content-type"])
        self.assertIn("dashboard_summary,total_managed_actions,1", csv_response.text)
        self.assertIn(action["action_id"], csv_response.text)
        self.assertEqual(after.json()["data"]["pagination"]["total"], 1)

    def test_managed_tender_action_report_empty_and_invalid_format(self) -> None:
        response = self.client.get("/tenders/actions/managed/report")
        invalid = self.client.get("/tenders/actions/managed/report?format=xml")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["data"]["dashboard_summary"]["total_managed_actions"],
            0,
        )
        self.assertEqual(response.json()["data"]["upcoming_due_actions"], [])
        self.assertEqual(invalid.status_code, 400)

    def test_managed_tender_action_reminder_api_flow(self) -> None:
        action_id = self._create_due_managed_action(
            due_at="2099-07-16T00:00:00+00:00",
            assigned_to="buyer_1",
            assigned_role="buyer",
        )

        sync = self.client.post(
            "/tenders/actions/managed/reminders/sync",
            json={"upcoming_window_hours": 999999},
        )
        reminder = sync.json()["data"]["reminders"][0]
        reminder_id = reminder["reminder_id"]
        listed = self.client.get(
            "/tenders/actions/managed/reminders"
            "?state=active&reminder_type=upcoming_due"
            "&tender_reference=RFP-2026-IT&assigned_to=buyer_1&assigned_role=buyer"
        )
        fetched = self.client.get(
            f"/tenders/actions/managed/reminders/{reminder_id}"
        )
        acknowledged = self.client.post(
            f"/tenders/actions/managed/reminders/{reminder_id}/acknowledge",
            json={"acknowledged_by": "buyer_1"},
        )
        repeated = self.client.post(
            f"/tenders/actions/managed/reminders/{reminder_id}/acknowledge",
            json={"acknowledged_by": "buyer_1"},
        )
        conflict = self.client.post(
            f"/tenders/actions/managed/reminders/{reminder_id}/acknowledge",
            json={"acknowledged_by": "buyer_2"},
            headers=SECOND_MANAGER_HEADERS,
        )
        events = self.client.get(
            f"/tenders/actions/managed/reminders/{reminder_id}/events"
        )

        self.assertEqual(sync.status_code, 200)
        self.assertEqual(sync.json()["data"]["created"], 1)
        self.assertEqual(reminder["action_id"], action_id)
        self.assertEqual(listed.json()["data"]["pagination"]["total"], 1)
        self.assertEqual(fetched.json()["data"]["reminder_id"], reminder_id)
        self.assertEqual(acknowledged.json()["data"]["state"], "acknowledged")
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(
            [event["event_type"] for event in events.json()["data"]["events"]],
            ["reminder_created", "reminder_acknowledged"],
        )

    def test_managed_tender_action_reminder_dismiss_and_errors(self) -> None:
        self._create_due_managed_action(due_at="2000-01-01T00:00:00+00:00")
        reminder_id = self.client.post(
            "/tenders/actions/managed/reminders/sync",
            json={"upcoming_window_hours": 24},
        ).json()["data"]["reminders"][0]["reminder_id"]

        dismissed = self.client.post(
            f"/tenders/actions/managed/reminders/{reminder_id}/dismiss",
            json={"dismissed_by": "manager_1", "reason": "No longer needed."},
        )
        after_sync = self.client.post(
            "/tenders/actions/managed/reminders/sync",
            json={"upcoming_window_hours": 24},
        )
        missing = self.client.get("/tenders/actions/managed/reminders/missing")
        invalid_filter = self.client.get(
            "/tenders/actions/managed/reminders?state=bad"
        )
        invalid_sync = self.client.post(
            "/tenders/actions/managed/reminders/sync",
            json={"upcoming_window_hours": -1},
        )

        self.assertEqual(dismissed.status_code, 200)
        self.assertEqual(dismissed.json()["data"]["state"], "dismissed")
        self.assertEqual(
            dismissed.json()["data"]["dismissal_reason"],
            "No longer needed.",
        )
        self.assertEqual(after_sync.json()["data"]["reminders"][0]["state"], "dismissed")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(invalid_filter.status_code, 400)
        self.assertEqual(invalid_sync.status_code, 400)

    def test_managed_tender_action_sla_api_flow(self) -> None:
        action_id = self._create_due_managed_action(
            due_at="2000-01-01T00:00:00+00:00",
            assigned_to="buyer_1",
            assigned_role="buyer",
        )

        listed = self.client.get(
            "/tenders/actions/managed/sla"
            "?overdue_only=true&tender_reference=RFP-2026-IT"
            "&priority=high&assigned_to=buyer_1&assigned_role=buyer"
        )
        fetched = self.client.get(f"/tenders/actions/managed/{action_id}/sla")
        escalations = self.client.get(
            f"/tenders/actions/managed/{action_id}/sla/escalations"
        )
        audit = self.client.get(f"/tenders/actions/managed/{action_id}/audit")
        invalid_status = self.client.get("/tenders/actions/managed/sla?status=bad")
        invalid_flags = self.client.get(
            "/tenders/actions/managed/sla?overdue_only=true&warning_only=true"
        )

        payload = listed.json()["data"]
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(payload["pagination"]["total"], 1)
        self.assertEqual(payload["slas"][0]["status"], "breached")
        self.assertEqual(payload["summary"]["breached"], 1)
        self.assertEqual(fetched.json()["data"]["action_id"], action_id)
        self.assertEqual(
            escalations.json()["data"]["escalations"][0]["new_level"],
            1,
        )
        self.assertIn(
            "sla_escalated",
            [event["event_type"] for event in audit.json()["data"]["events"]],
        )
        self.assertEqual(invalid_status.status_code, 400)
        self.assertEqual(invalid_flags.status_code, 400)

    def test_managed_tender_action_analytics_success_and_filters(self) -> None:
        self._create_due_managed_action(
            due_at="2000-01-01T00:00:00+00:00",
            assigned_to="buyer_1",
            assigned_role="buyer",
        )
        self.client.post(
            "/tenders/actions/managed/reminders/sync",
            json={"upcoming_window_hours": 24},
        )

        response = self.client.get("/tenders/actions/managed/analytics")
        filtered = self.client.get(
            "/tenders/actions/managed/analytics"
            "?state=open&priority=high&action_type=review_validation"
            "&assigned_to=buyer_1&assigned_role=buyer&tender_reference=RFP-2026-IT"
        )

        payload = response.json()["data"]
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["summary"]["total_actions"], 1)
        self.assertEqual(payload["summary"]["overdue_actions"], 1)
        self.assertEqual(payload["summary"]["active_reminders"], 1)
        self.assertEqual(payload["by_assignee"][0]["key"], "buyer_1")
        self.assertEqual(filtered.json()["data"]["summary"]["total_actions"], 1)

    def test_managed_tender_action_analytics_empty_and_invalid_filters(self) -> None:
        empty = self.client.get("/tenders/actions/managed/analytics")
        bad_state = self.client.get("/tenders/actions/managed/analytics?state=bad")
        bad_priority = self.client.get("/tenders/actions/managed/analytics?priority=bad")
        bad_type = self.client.get(
            "/tenders/actions/managed/analytics?action_type=bad"
        )
        bad_window = self.client.get(
            "/tenders/actions/managed/analytics?upcoming_window_hours=-1"
        )
        bad_range = self.client.get(
            "/tenders/actions/managed/analytics"
            "?created_from=2026-07-16T00:00:00Z"
            "&created_to=2026-07-15T00:00:00Z"
        )

        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.json()["data"]["summary"]["total_actions"], 0)
        self.assertEqual(bad_state.status_code, 400)
        self.assertEqual(bad_priority.status_code, 400)
        self.assertEqual(bad_type.status_code, 400)
        self.assertEqual(bad_window.status_code, 422)
        self.assertEqual(bad_range.status_code, 400)

    def test_managed_tender_action_analytics_trends(self) -> None:
        self._create_due_managed_action(due_at="2000-01-01T00:00:00+00:00")

        response = self.client.get(
            "/tenders/actions/managed/analytics/trends"
            "?start_date=2026-07-19&end_date=2026-07-21"
        )
        invalid_range = self.client.get(
            "/tenders/actions/managed/analytics/trends"
            "?start_date=2026-07-21&end_date=2026-07-19"
        )
        invalid_interval = self.client.get(
            "/tenders/actions/managed/analytics/trends"
            "?start_date=2026-07-19&end_date=2026-07-21&interval=week"
        )

        payload = response.json()["data"]
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(payload["points"]), 3)
        self.assertEqual(payload["points"][0]["date"], "2026-07-19")
        self.assertEqual(invalid_range.status_code, 400)
        self.assertEqual(invalid_interval.status_code, 400)

    def test_managed_tender_action_assignment_acknowledgement_and_events(self) -> None:
        self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        action_id = self.client.post("/tenders/actions/sync").json()["data"]["actions"][0][
            "action_id"
        ]

        assigned = self.client.post(
            f"/tenders/actions/managed/{action_id}/assign",
            json={"assigned_to": "buyer_1"},
        )
        acknowledged = self.client.post(
            f"/tenders/actions/managed/{action_id}/acknowledge",
            json={"acknowledged_by": "buyer_1"},
        )
        repeated = self.client.post(
            f"/tenders/actions/managed/{action_id}/acknowledge",
            json={"acknowledged_by": "buyer_1"},
        )
        conflict = self.client.post(
            f"/tenders/actions/managed/{action_id}/acknowledge",
            json={"acknowledged_by": "buyer_2"},
            headers=SECOND_MANAGER_HEADERS,
        )
        events = self.client.get(f"/tenders/actions/managed/{action_id}/events")

        self.assertEqual(assigned.status_code, 200)
        self.assertEqual(assigned.json()["data"]["assigned_to"], "buyer_1")
        self.assertEqual(acknowledged.status_code, 200)
        self.assertEqual(acknowledged.json()["data"]["state"], "acknowledged")
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(
            [event["event_type"] for event in events.json()["data"]["events"]],
            ["action_created", "action_assigned", "action_acknowledged"],
        )

    def test_managed_tender_action_audit_endpoints(self) -> None:
        self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        action_id = self.client.post("/tenders/actions/sync").json()["data"]["actions"][0][
            "action_id"
        ]
        self.client.post(
            f"/tenders/actions/managed/{action_id}/assign",
            json={"assigned_to": "buyer_1", "assigned_role": "buyer"},
        )
        self.client.post(
            f"/tenders/actions/managed/{action_id}/acknowledge",
            json={"acknowledged_by": "buyer_1"},
        )
        action_audit = self.client.get(f"/tenders/actions/managed/{action_id}/audit")
        tender_audit = self.client.get("/tenders/RFP-2026-IT/audit")

        self.assertEqual(action_audit.status_code, 200)
        self.assertEqual(action_audit.json()["data"]["action_id"], action_id)
        self.assertEqual(
            [event["event_type"] for event in action_audit.json()["data"]["events"]],
            [
                "action_generated",
                "sla_created",
                "action_assigned",
                "action_acknowledged",
                "state_changed",
            ],
        )
        self.assertEqual(tender_audit.status_code, 200)
        self.assertEqual(tender_audit.json()["data"]["tender_reference"], "RFP-2026-IT")
        self.assertEqual(len(tender_audit.json()["data"]["timelines"]), 1)

    def test_managed_tender_action_audit_404_and_empty_existing_action(self) -> None:
        self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        action = self.client.post("/tenders/actions/sync").json()["data"]["actions"][0]
        # Store a managed action directly without an audit event.
        repository = self._tender_action_repository()
        record = repository.get(action["action_id"])
        repository.save(replace(record, action_id="RFP-2026-IT:no_audit"))

        empty = self.client.get("/tenders/actions/managed/RFP-2026-IT:no_audit/audit")
        tender_audit = self.client.get("/tenders/RFP-2026-IT/audit")
        missing_action = self.client.get("/tenders/actions/managed/missing/audit")
        missing_tender = self.client.get("/tenders/RFP-MISSING/audit")

        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.json()["data"]["events"], [])
        no_audit_timeline = [
            timeline
            for timeline in tender_audit.json()["data"]["timelines"]
            if timeline["action_id"] == "RFP-2026-IT:no_audit"
        ][0]
        self.assertEqual(no_audit_timeline["events"], [])
        self.assertEqual(missing_action.status_code, 404)
        self.assertEqual(missing_tender.status_code, 404)

    def test_managed_tender_action_start_resolve_dismiss_reopen_and_errors(self) -> None:
        self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        action_id = self.client.post("/tenders/actions/sync").json()["data"]["actions"][0][
            "action_id"
        ]

        started = self.client.post(f"/tenders/actions/managed/{action_id}/start")
        resolved = self.client.post(
            f"/tenders/actions/managed/{action_id}/resolve",
            json={"resolution_note": "Handled."},
        )
        invalid_start = self.client.post(f"/tenders/actions/managed/{action_id}/start")
        invalid_assign = self.client.post(
            f"/tenders/actions/managed/{action_id}/assign",
            json={"assigned_to": "buyer_1"},
        )
        reopened = self.client.post(f"/tenders/actions/managed/{action_id}/reopen")
        dismissed = self.client.post(
            f"/tenders/actions/managed/{action_id}/dismiss",
            json={"resolution_note": "Dismissed."},
        )
        missing = self.client.get("/tenders/actions/managed/missing")

        self.assertEqual(started.status_code, 200)
        self.assertEqual(started.json()["data"]["state"], "in_progress")
        self.assertEqual(resolved.status_code, 200)
        self.assertEqual(resolved.json()["data"]["state"], "resolved")
        self.assertEqual(invalid_start.status_code, 400)
        self.assertEqual(invalid_assign.status_code, 400)
        self.assertEqual(reopened.json()["data"]["state"], "open")
        self.assertEqual(dismissed.json()["data"]["state"], "dismissed")
        self.assertEqual(missing.status_code, 404)

    def test_managed_tender_action_filters_and_pagination_errors(self) -> None:
        self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        action_id = self.client.post("/tenders/actions/sync").json()["data"]["actions"][0][
            "action_id"
        ]
        self.client.post(
            f"/tenders/actions/managed/{action_id}/assign",
            json={"assigned_role": "buyer"},
        )

        by_role = self.client.get("/tenders/actions/managed?assigned_role=buyer")
        by_type = self.client.get(
            "/tenders/actions/managed?action_type=review_validation"
        )
        by_priority = self.client.get("/tenders/actions/managed?priority=high")
        bad = [
            "/tenders/actions/managed?state=bad",
            "/tenders/actions/managed?priority=bad",
            "/tenders/actions/managed?action_type=bad",
            "/tenders/actions/managed?limit=0",
            "/tenders/actions/managed?offset=-1",
        ]

        self.assertEqual(by_role.json()["data"]["pagination"]["total"], 1)
        self.assertEqual(by_type.json()["data"]["pagination"]["total"], 1)
        self.assertEqual(by_priority.json()["data"]["pagination"]["total"], 1)
        for path in bad:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 400)

    def test_tender_lifecycle_without_data_returns_404(self) -> None:
        response = self.client.get("/tenders/RFP-MISSING/lifecycle")

        self.assertEqual(response.status_code, 404)

    def test_tender_lifecycle_completed_pipeline_without_validation(self) -> None:
        repository = self._supplier_pipeline_history_repository()
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-001",
                SupplierPipelineRunStatus.COMPLETED,
                "RFP-2026-IT",
                "2026-07-13T00:00:01+00:00",
            )
        )

        response = self.client.get("/tenders/RFP-2026-IT/lifecycle")
        payload = response.json()["data"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["tender_reference"], "RFP-2026-IT")
        self.assertEqual(payload["lifecycle_status"], "recommendation_ready")
        self.assertEqual(payload["latest_pipeline_run_id"], "PIPE-001")
        self.assertEqual(payload["pipeline_run_count"], 1)

    def test_tender_lifecycle_pending_validation(self) -> None:
        created = self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )

        response = self.client.get("/tenders/RFP-2026-IT/lifecycle")
        payload = response.json()["data"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["lifecycle_status"], "pending_validation")
        self.assertEqual(
            payload["validation_id"],
            created.json()["data"]["validation"]["validation_id"],
        )
        self.assertEqual(payload["validation_status"], "pending")

    def test_tender_lifecycle_awarded_and_trace(self) -> None:
        created = self.client.post(
            "/supplier/pipeline",
            headers=SECOND_MANAGER_HEADERS,
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        pipeline_run_id = created.json()["data"]["pipeline_run_id"]
        validation_id = created.json()["data"]["validation"]["validation_id"]
        self.client.post(
            f"/validation/{validation_id}/decision",
            json={
                "status": "approved",
                "decided_by": "procurement_manager",
                "comments": "Approved.",
            },
        )
        decision = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(
                validation_id=validation_id,
                pipeline_run_id=pipeline_run_id,
            ),
        )

        lifecycle = self.client.get("/tenders/RFP-2026-IT/lifecycle")
        trace = self.client.get("/tenders/RFP-2026-IT/trace")

        self.assertEqual(decision.status_code, 200)
        self.assertEqual(lifecycle.status_code, 200)
        self.assertEqual(
            lifecycle.json()["data"]["lifecycle_status"],
            "awarded",
        )
        self.assertEqual(
            lifecycle.json()["data"]["final_decision_id"],
            decision.json()["data"]["decision_id"],
        )
        self.assertEqual(trace.status_code, 200)
        self.assertEqual(
            trace.json()["data"]["summary"]["lifecycle_status"],
            "awarded",
        )
        self.assertEqual(
            trace.json()["data"]["final_decision"]["pipeline_run_id"],
            pipeline_run_id,
        )
        self.assertTrue(trace.json()["data"]["pipeline_events"])

    def test_tender_lifecycle_uses_latest_pipeline_run(self) -> None:
        repository = self._supplier_pipeline_history_repository()
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-OLD",
                SupplierPipelineRunStatus.COMPLETED,
                "RFP-2026-IT",
                "2026-07-13T00:00:01+00:00",
            )
        )
        repository.save_run(
            _api_supplier_pipeline_run(
                "PIPE-NEW",
                SupplierPipelineRunStatus.STARTED,
                "RFP-2026-IT",
                "2026-07-14T00:00:01+00:00",
            )
        )

        response = self.client.get("/tenders/RFP-2026-IT/lifecycle")
        payload = response.json()["data"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["latest_pipeline_run_id"], "PIPE-NEW")
        self.assertEqual(payload["lifecycle_status"], "intake_started")
        self.assertEqual(payload["pipeline_run_count"], 2)

    def test_supplier_pipeline_validation_does_not_auto_approve_or_reject(self) -> None:
        response = self.client.post(
            "/supplier/pipeline",
            json={
                "emails": [_complete_supplier_email()],
                "require_validation": True,
            },
        )

        validation = response.json()["data"]["validation"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(validation["status"], "pending")
        self.assertIsNone(validation["decision"])
        self.assertNotIn(validation["status"], {"approved", "rejected"})

    def test_supplier_pipeline_detects_ranking_ties(self) -> None:
        response = self.client.post(
            "/supplier/pipeline",
            json={
                "emails": [
                    _complete_supplier_email(
                        message_id="MSG-ACME",
                        sender="Acme Cloud <sales@acme-cloud.com>",
                    ),
                    _complete_supplier_email(
                        message_id="MSG-DELTA",
                        sender="Delta Systems <bid@delta-systems.com>",
                    ),
                ]
            },
        )

        payload = response.json()
        ranking_result = payload["data"]["ranking_result"]

        self.assertEqual(response.status_code, 200)
        self.assertTrue(ranking_result["ties_detected"])
        self.assertTrue(ranking_result["ranking"][0]["is_tied"])
        self.assertTrue(ranking_result["ranking"][1]["is_tied"])
        self.assertEqual(ranking_result["score_difference"], 0.0)

    def test_supplier_pipeline_returns_empty_ranking_without_submissions(self) -> None:
        response = self.client.post(
            "/supplier/pipeline",
            json={
                "emails": [
                    {
                        "message_id": "MSG-CLARIFICATION",
                        "sender": "Acme Cloud <sales@acme-cloud.com>",
                        "recipients": ["procurement@example.com"],
                        "subject": "Clarification question for RFP-2026-IT",
                        "body": "Could you confirm the expected delivery location?",
                    }
                ]
            },
        )

        payload = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            payload["data"]["mailbox_intake"]["procurement_email_count"],
            1,
        )
        self.assertEqual(
            payload["data"]["mailbox_intake"]["detected_submission_count"],
            0,
        )
        self.assertEqual(payload["data"]["supplier_pipeline"], [])
        self.assertEqual(payload["data"]["ranking_result"]["ranking"], [])
        self.assertIsNone(payload["data"]["ranking_result"]["best_supplier"])
        self.assertIsNone(
            payload["data"]["award_recommendation"]["recommended_supplier_name"]
        )

    def test_supplier_pipeline_can_request_validation_without_submissions(self) -> None:
        response = self.client.post(
            "/supplier/pipeline",
            json={
                "emails": [
                    {
                        "message_id": "MSG-CLARIFICATION",
                        "sender": "Acme Cloud <sales@acme-cloud.com>",
                        "recipients": ["procurement@example.com"],
                        "subject": "Clarification question for RFP-2026-IT",
                        "body": "Could you confirm the expected delivery location?",
                    }
                ],
                "require_validation": True,
            },
        )

        payload = response.json()
        validation = payload["data"]["validation"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["data"]["supplier_pipeline"], [])
        self.assertEqual(payload["data"]["ranking_result"]["ranking"], [])
        self.assertEqual(validation["status"], "pending")
        self.assertEqual(
            validation["request"]["target_id"],
            "supplier_pipeline:no_detected_submissions",
        )
        self.assertIsNone(validation["decision"])

    def test_supplier_pipeline_ignores_non_procurement_email(self) -> None:
        response = self.client.post(
            "/supplier/pipeline",
            json={
                "emails": [
                    {
                        "message_id": "MSG-NEWS",
                        "sender": "events@example.com",
                        "recipients": ["procurement@example.com"],
                        "subject": "Newsletter: industry webinar",
                        "body": "Join our webinar next week.",
                    }
                ]
            },
        )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            payload["data"]["mailbox_intake"]["procurement_email_count"],
            0,
        )
        self.assertEqual(
            payload["data"]["mailbox_intake"]["ignored_email_count"],
            1,
        )
        self.assertEqual(payload["data"]["supplier_pipeline"], [])
        self.assertEqual(payload["data"]["ranking_result"]["ranking"], [])

    def test_validation_error_for_missing_text(self) -> None:
        response = self.client.post("/eva/analyze-need", json={})

        self.assertEqual(response.status_code, 422)

    def test_service_value_error_returns_400(self) -> None:
        self.app.dependency_overrides[get_eva_service] = lambda: ErrorEVAService()

        response = self.client.post("/eva/analyze-need", json={"text": " "})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "input_text must not be empty")

    def test_llm_timeout_returns_clean_504(self) -> None:
        self.app.dependency_overrides[get_eva_service] = lambda: TimeoutEVAService()

        response = self.client.post("/eva/analyze-need", json={"text": "Need laptops"})

        self.assertEqual(response.status_code, 504)
        self.assertIn("NVIDIA LLM request timed out", response.json()["detail"])
        self.assertNotIn("Traceback", response.text)

    def test_create_validation_request_endpoint(self) -> None:
        response = self.client.post(
            "/validation/request",
            json={
                "target_id": "REQ_API",
                "validation_type": "recommendation_generation",
                "requested_by": "procurement",
                "summary": "Validate recommendation before award.",
                "metadata": {"workflow": "recommendation_generation"},
            },
        )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["status"], "pending")
        self.assertEqual(payload["data"]["request"]["target_id"], "REQ_API")
        self.assertEqual(
            payload["data"]["request"]["requested_by"],
            "procurement.manager@example.test",
        )

    def test_sensitive_validation_route_requires_authentication(self) -> None:
        anonymous_client = TestClient(self.app)

        response = anonymous_client.post(
            "/validation/request",
            json={
                "target_id": "REQ_API",
                "validation_type": "recommendation_generation",
                "requested_by": "procurement",
                "summary": "Validate recommendation before award.",
            },
        )

        self.assertEqual(response.status_code, 401)

    def test_anonymous_user_never_becomes_admin(self) -> None:
        anonymous_client = TestClient(self.app)

        response = anonymous_client.post(
            "/eva/runs/cleanup",
            json={"older_than_days": 90, "statuses": ["completed"], "dry_run": True},
        )

        self.assertEqual(response.status_code, 401)

    def test_procurement_user_cannot_submit_validation_decision(self) -> None:
        created = self.client.post(
            "/validation/request",
            json={
                "target_id": "REQ_API",
                "validation_type": "recommendation_generation",
            },
        )
        validation_id = created.json()["data"]["validation_id"]

        response = self.client.post(
            f"/validation/{validation_id}/decision",
            json={
                "status": "approved",
                "decided_by": "procurement_user",
                "comments": "Looks acceptable.",
            },
            headers=PROCUREMENT_USER_HEADERS,
        )

        self.assertEqual(response.status_code, 403)

    def test_reviewer_decision_ignores_body_impersonation(self) -> None:
        created = self.client.post(
            "/validation/request",
            json={
                "target_id": "REQ_API",
                "validation_type": "recommendation_generation",
            },
        )
        validation_id = created.json()["data"]["validation_id"]

        response = self.client.post(
            f"/validation/{validation_id}/decision",
            json={
                "status": "approved",
                "decided_by": "attacker@example.test",
                "comments": "Approved after review.",
            },
            headers=REVIEWER_HEADERS,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["data"]["decision"]["decided_by"],
            "procurement.reviewer@example.test",
        )

    def test_update_validation_decision_endpoint(self) -> None:
        created = self.client.post(
            "/validation/request",
            headers=SECOND_MANAGER_HEADERS,
            json={
                "target_id": "REQ_API",
                "validation_type": "recommendation_generation",
            },
        )
        validation_id = created.json()["data"]["validation_id"]

        response = self.client.post(
            f"/validation/{validation_id}/decision",
            json={
                "status": "changes_requested",
                "decided_by": "procurement_manager",
                "comments": "Clarify implementation risk before award.",
                "changes_requested": ["Add risk mitigation conditions."],
            },
        )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["data"]["status"], "changes_requested")
        self.assertEqual(
            payload["data"]["decision"]["decided_by"],
            "procurement.manager@example.test",
        )

    def test_get_validation_record_endpoint(self) -> None:
        created = self.client.post(
            "/validation/request",
            json={
                "target_id": "REQ_API",
                "validation_type": "recommendation_generation",
            },
        )
        validation_id = created.json()["data"]["validation_id"]

        response = self.client.get(f"/validation/{validation_id}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["validation_id"], validation_id)

    def test_validation_decision_rejects_invalid_status(self) -> None:
        created = self.client.post(
            "/validation/request",
            json={
                "target_id": "REQ_API",
                "validation_type": "recommendation_generation",
            },
        )
        validation_id = created.json()["data"]["validation_id"]

        response = self.client.post(
            f"/validation/{validation_id}/decision",
            json={"status": "auto_approved", "decided_by": "procurement_manager"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Invalid validation status", response.json()["detail"])

    def test_validation_record_not_found_returns_404(self) -> None:
        response = self.client.get("/validation/missing")

        self.assertEqual(response.status_code, 404)

    def test_supplier_award_decision_endpoint_requires_approved_validation(self) -> None:
        created = self.client.post(
            "/validation/request",
            headers=SECOND_MANAGER_HEADERS,
            json={
                "target_id": "supplier:Acme Cloud",
                "validation_type": "supplier_award_recommendation",
                "eva_response": _validation_snapshot(),
            },
        )
        validation_id = created.json()["data"]["validation_id"]

        response = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(validation_id=validation_id),
        )

        self.assertEqual(response.status_code, 409)
        self.assertIn("requires approved validation", response.json()["detail"])

    def test_supplier_award_decision_endpoint_records_approved_decision(self) -> None:
        validation_id = self._create_approved_validation()

        response = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(validation_id=validation_id),
        )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["validation_id"], validation_id)
        self.assertEqual(payload["data"]["decision_status"], "awarded")
        self.assertEqual(payload["data"]["selected_supplier_name"], "Acme Cloud")
        self.assertEqual(
            payload["data"]["validation_snapshot"]["status"],
            "approved",
        )
        self.assertEqual(
            payload["data"]["recommendation_snapshot"]["recommended_supplier_name"],
            "Acme Cloud",
        )

    def test_supplier_award_decision_links_to_pipeline_run(self) -> None:
        created = self.client.post(
            "/supplier/pipeline",
            headers=SECOND_MANAGER_HEADERS,
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        pipeline_run_id = created.json()["data"]["pipeline_run_id"]
        validation_id = created.json()["data"]["validation"]["validation_id"]
        self.client.post(
            f"/validation/{validation_id}/decision",
            json={
                "status": "approved",
                "decided_by": "procurement_manager",
                "comments": "Approved.",
            },
        )

        response = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(
                validation_id=validation_id,
                pipeline_run_id=pipeline_run_id,
            ),
        )
        by_pipeline = self.client.get(
            f"/supplier/award-decisions/by-pipeline-run/{pipeline_run_id}"
        )
        trace = self.client.get(f"/supplier/pipeline-runs/{pipeline_run_id}/trace")
        run = self.client.get(f"/supplier/pipeline-runs/{pipeline_run_id}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["pipeline_run_id"], pipeline_run_id)
        self.assertEqual(by_pipeline.status_code, 200)
        self.assertEqual(by_pipeline.json()["data"], response.json()["data"])
        self.assertEqual(
            trace.json()["data"]["final_award_decision"]["pipeline_run_id"],
            pipeline_run_id,
        )
        self.assertEqual(
            trace.json()["data"]["validation_decision"]["status"],
            "approved",
        )
        self.assertEqual(
            run.json()["data"]["final_decision_id"],
            response.json()["data"]["decision_id"],
        )
        self.assertEqual(run.json()["data"]["final_decision_status"], "awarded")

    def test_supplier_award_decision_pipeline_retry_is_idempotent(self) -> None:
        created = self.client.post(
            "/supplier/pipeline",
            headers=SECOND_MANAGER_HEADERS,
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        pipeline_run_id = created.json()["data"]["pipeline_run_id"]
        validation_id = created.json()["data"]["validation"]["validation_id"]
        self.client.post(
            f"/validation/{validation_id}/decision",
            json={"status": "approved", "decided_by": "manager"},
        )
        request = _award_decision_payload(
            validation_id=validation_id,
            pipeline_run_id=pipeline_run_id,
        )

        first = self.client.post("/supplier/award-decision", json=request)
        second = self.client.post("/supplier/award-decision", json=request)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            second.json()["data"]["decision_id"],
            first.json()["data"]["decision_id"],
        )

    def test_supplier_award_decision_mismatched_pipeline_is_blocked(self) -> None:
        first = self.client.post(
            "/supplier/pipeline",
            headers=SECOND_MANAGER_HEADERS,
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        second = self.client.post(
            "/supplier/pipeline",
            headers=SECOND_MANAGER_HEADERS,
            json={
                "emails": [
                    _complete_supplier_email(
                        message_id="MSG-DELTA",
                        sender="Delta Systems <bid@delta-systems.com>",
                    )
                ],
                "require_validation": True,
            },
        )
        validation_id = first.json()["data"]["validation"]["validation_id"]
        wrong_pipeline_run_id = second.json()["data"]["pipeline_run_id"]
        self.client.post(
            f"/validation/{validation_id}/decision",
            json={"status": "approved", "decided_by": "manager"},
        )

        response = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(
                validation_id=validation_id,
                pipeline_run_id=wrong_pipeline_run_id,
            ),
        )

        self.assertEqual(response.status_code, 409)
        self.assertIn("does not belong", response.json()["detail"])

    def test_supplier_award_decision_missing_pipeline_returns_400(self) -> None:
        created = self.client.post(
            "/supplier/pipeline",
            headers=SECOND_MANAGER_HEADERS,
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        validation_id = created.json()["data"]["validation"]["validation_id"]
        self.client.post(
            f"/validation/{validation_id}/decision",
            json={"status": "approved", "decided_by": "manager"},
        )

        response = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(
                validation_id=validation_id,
                pipeline_run_id="missing-pipeline",
            ),
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Supplier pipeline run not found", response.json()["detail"])

    def test_supplier_award_decision_by_pipeline_not_found_returns_404(self) -> None:
        response = self.client.get("/supplier/award-decisions/by-pipeline-run/missing")

        self.assertEqual(response.status_code, 404)

    def test_supplier_award_decision_endpoint_allows_different_supplier(self) -> None:
        validation_id = self._create_approved_validation()

        response = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(
                validation_id=validation_id,
                selected_supplier_name="Bravo IT",
                selected_supplier_email="bid@bravo-it.com",
            ),
        )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["data"]["selected_supplier_name"], "Bravo IT")
        self.assertEqual(
            payload["data"]["recommendation_snapshot"]["recommended_supplier_name"],
            "Acme Cloud",
        )

    def test_supplier_award_decision_retrieval_and_listing_endpoints(self) -> None:
        validation_id = self._create_approved_validation()
        created = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(validation_id=validation_id),
        )
        decision_id = created.json()["data"]["decision_id"]

        fetched = self.client.get(f"/supplier/award-decisions/{decision_id}")
        listed = self.client.get("/supplier/award-decisions")

        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["data"]["decision_id"], decision_id)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(
            listed.json()["data"]["decisions"][0]["decision_id"],
            decision_id,
        )

    def test_supplier_award_decision_exact_retry_returns_existing_record(self) -> None:
        validation_id = self._create_approved_validation()
        request = _award_decision_payload(validation_id=validation_id)

        first = self.client.post("/supplier/award-decision", json=request)
        second = self.client.post("/supplier/award-decision", json=request)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            second.json()["data"]["decision_id"],
            first.json()["data"]["decision_id"],
        )

    def test_supplier_award_decision_conflicting_duplicate_returns_409(self) -> None:
        validation_id = self._create_approved_validation()
        self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(validation_id=validation_id),
        )

        response = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(
                validation_id=validation_id,
                selected_supplier_name="Bravo IT",
                selected_supplier_email="bid@bravo-it.com",
            ),
        )

        self.assertEqual(response.status_code, 409)
        self.assertIn("already exists", response.json()["detail"])

    def test_supplier_award_decision_awarded_requires_supplier_details(self) -> None:
        validation_id = self._create_approved_validation()

        response = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(
                validation_id=validation_id,
                selected_supplier_name=None,
                selected_supplier_email=None,
            ),
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("requires supplier field", response.json()["detail"])

    def test_supplier_award_decision_cancelled_can_omit_supplier_details(self) -> None:
        validation_id = self._create_approved_validation()

        response = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(
                validation_id=validation_id,
                selected_supplier_name=None,
                selected_supplier_email=None,
                decision_status="cancelled",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["data"]["selected_supplier_name"])
        self.assertEqual(response.json()["data"]["decision_status"], "cancelled")

    def test_supplier_award_decision_lookup_by_validation_id_endpoint(self) -> None:
        validation_id = self._create_approved_validation()
        created = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(validation_id=validation_id),
        )

        response = self.client.get(
            f"/supplier/award-decisions/by-validation/{validation_id}"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["data"]["decision_id"],
            created.json()["data"]["decision_id"],
        )

    def test_supplier_award_decision_by_validation_not_found_returns_404(self) -> None:
        response = self.client.get("/supplier/award-decisions/by-validation/missing")

        self.assertEqual(response.status_code, 404)

    def test_supplier_award_decision_list_filters_by_tender_reference(self) -> None:
        first_validation = self._create_approved_validation(tender_reference="RFP-A")
        second_validation = self._create_approved_validation(tender_reference="RFP-B")
        first = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(
                validation_id=first_validation,
                tender_reference="ignored",
            ),
        )
        self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(
                validation_id=second_validation,
                tender_reference="ignored",
            ),
        )

        response = self.client.get("/supplier/award-decisions?tender_reference=RFP-A")

        self.assertEqual(response.status_code, 200)
        decisions = response.json()["data"]["decisions"]
        self.assertEqual(len(decisions), 1)
        self.assertEqual(
            decisions[0]["decision_id"],
            first.json()["data"]["decision_id"],
        )
        self.assertEqual(decisions[0]["tender_reference"], "RFP-A")

    def test_supplier_award_decision_missing_validation_returns_404(self) -> None:
        response = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(validation_id="missing"),
        )

        self.assertEqual(response.status_code, 404)
        self.assertIn("Validation record not found", response.json()["detail"])

    def test_supplier_award_decision_invalid_status_returns_400(self) -> None:
        validation_id = self._create_approved_validation()

        response = self.client.post(
            "/supplier/award-decision",
            json=_award_decision_payload(
                validation_id=validation_id,
                decision_status="auto_awarded",
            ),
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Invalid decision_status", response.json()["detail"])

    def test_supplier_award_decision_not_found_returns_404(self) -> None:
        response = self.client.get("/supplier/award-decisions/missing")

        self.assertEqual(response.status_code, 404)

    def _create_approved_validation(self, tender_reference: str = "RFP-2026-IT") -> str:
        created = self.client.post(
            "/validation/request",
            headers=SECOND_MANAGER_HEADERS,
            json={
                "target_id": "supplier:Acme Cloud",
                "validation_type": "supplier_award_recommendation",
                "eva_response": _validation_snapshot(tender_reference=tender_reference),
            },
        )
        validation_id = created.json()["data"]["validation_id"]
        approved = self.client.post(
            f"/validation/{validation_id}/decision",
            json={
                "status": "approved",
                "decided_by": "procurement_manager",
                "comments": "Approved for final award decision.",
            },
        )
        self.assertEqual(approved.status_code, 200)
        return validation_id

    def _history_repository(self) -> SQLiteOrchestrationRepository:
        return SQLiteOrchestrationRepository(EVADatabase(self.database_path))

    def _eva_workflow_repository(self) -> SQLiteEVAWorkflowRepository:
        return SQLiteEVAWorkflowRepository(EVADatabase(self.database_path))

    def _supplier_pipeline_history_repository(self) -> SQLiteSupplierPipelineRepository:
        return SQLiteSupplierPipelineRepository(EVADatabase(self.database_path))

    def _award_decision_repository(self) -> SQLiteAwardDecisionRepository:
        return SQLiteAwardDecisionRepository(EVADatabase(self.database_path))

    def _tender_action_repository(self) -> SQLiteTenderActionRepository:
        return SQLiteTenderActionRepository(EVADatabase(self.database_path))

    def _create_due_managed_action(
        self,
        *,
        due_at: str,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
    ) -> str:
        self.client.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        action = self.client.post("/tenders/actions/sync").json()["data"]["actions"][0]
        repository = self._tender_action_repository()
        record = repository.get(action["action_id"])
        repository.save(
            replace(
                record,
                assigned_to=assigned_to,
                assigned_role=assigned_role,
                metadata={**record.metadata, "due_at": due_at},
            )
        )
        return action["action_id"]


def _api_orchestration_run(
    run_id: str,
    status: OrchestrationRunStatus,
    selected_operation: str,
    created_at: str,
) -> OrchestrationRun:
    return OrchestrationRun(
        run_id=run_id,
        request_text="API test run",
        requested_operation=None,
        selected_operation=selected_operation,
        inferred=True,
        routing_reason="api_test",
        workflow_name="FakeWorkflow",
        request_metadata={},
        validation_requested=False,
        validation_id=None,
        response_request_id="REQ_API",
        source_ids=["PN_API"],
        confidence_score=0.9,
        status=status,
        error_type="RuntimeError" if status == OrchestrationRunStatus.FAILED else None,
        error_message="failed" if status == OrchestrationRunStatus.FAILED else None,
        created_at=created_at,
        updated_at=created_at,
    )


def _api_orchestration_event(run_id: str, sequence: int) -> OrchestrationEvent:
    return OrchestrationEvent(
        event_id=f"EVT-{run_id}-{sequence}",
        run_id=run_id,
        event_type="request_received",
        created_at="2026-01-01T00:00:00+00:00",
        sequence=sequence,
        payload={"test": True},
    )


def _api_supplier_pipeline_run(
    pipeline_run_id: str,
    status: SupplierPipelineRunStatus,
    tender_reference: str,
    created_at: str,
    *,
    supplier_count: int = 2,
    ranking_snapshot: dict | None = None,
    award_recommendation_snapshot: dict | None = None,
    validation_id: str | None = None,
) -> SupplierPipelineRun:
    return SupplierPipelineRun(
        pipeline_run_id=pipeline_run_id,
        email_count=2,
        procurement_email_count=2,
        detected_submission_count=2,
        ignored_email_count=0,
        supplier_count=supplier_count,
        best_supplier_name="Acme Cloud",
        best_supplier_email="sales@acme-cloud.com",
        tender_reference=tender_reference,
        ranking_snapshot=(
            {"best_supplier": {"supplier_name": "Acme Cloud"}}
            if ranking_snapshot is None
            else ranking_snapshot
        ),
        award_recommendation_snapshot=(
            {"recommended_supplier_name": "Acme Cloud"}
            if award_recommendation_snapshot is None
            else award_recommendation_snapshot
        ),
        validation_requested=validation_id is not None,
        validation_id=validation_id,
        status=status,
        error_type="RuntimeError" if status == SupplierPipelineRunStatus.FAILED else None,
        error_message="failed" if status == SupplierPipelineRunStatus.FAILED else None,
        created_at=created_at,
        updated_at=created_at,
    )


def _api_supplier_pipeline_event(
    pipeline_run_id: str,
    sequence: int,
) -> SupplierPipelineEvent:
    return SupplierPipelineEvent(
        event_id=f"PIPE-EVT-{pipeline_run_id}-{sequence}",
        pipeline_run_id=pipeline_run_id,
        event_type="pipeline_received",
        created_at="2026-07-13T00:00:00+00:00",
        sequence=sequence,
        payload={"test": True},
    )


def _complete_supplier_email(
    *,
    message_id: str = "MSG-ACME",
    sender: str = "Acme Cloud <sales@acme-cloud.com>",
) -> dict:
    return {
        "message_id": message_id,
        "sender": sender,
        "recipients": ["procurement@example.com"],
        "subject": "Technical and financial offer for RFP-2026-IT",
        "body": (
            "Our total proposed price is 48,500 USD. Delivery time is 14 days. "
            "Warranty period: 36 months."
        ),
        "attachments": [
            {
                "filename": f"{message_id}_Technical_Offer_RFP-2026-IT.pdf",
                "content_type": "application/pdf",
                "size_bytes": 2048,
            },
            {
                "filename": f"{message_id}_Financial_Offer_RFP-2026-IT.xlsx",
                "content_type": (
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                ),
                "size_bytes": 1024,
            },
        ],
    }


def _incomplete_supplier_email() -> dict:
    return {
        "message_id": "MSG-BRAVO",
        "sender": "Bravo IT <bid@bravo-it.com>",
        "recipients": ["procurement@example.com"],
        "subject": "Commercial offer for RFP-2026-IT",
        "body": "Our total proposed price is 52,000 USD.",
        "attachments": [
            {
                "filename": "Bravo_Commercial_Offer_RFP-2026-IT.pdf",
                "content_type": "application/pdf",
                "size_bytes": 1536,
            }
        ],
    }


def _validation_snapshot(tender_reference: str = "RFP-2026-IT") -> dict:
    return {
        "ranking_result": {
            "best_supplier": {
                "supplier_name": "Acme Cloud",
                "supplier_email": "sales@acme-cloud.com",
                "tender_reference": tender_reference,
                "overall_score": 100.0,
            }
        },
        "award_recommendation": {
            "recommended_supplier_name": "Acme Cloud",
            "recommended_supplier_email": "sales@acme-cloud.com",
            "human_validation_required": True,
        },
    }


def _award_decision_payload(
    *,
    validation_id: str,
    pipeline_run_id: str | None = None,
    selected_supplier_name: str | None = "Acme Cloud",
    selected_supplier_email: str | None = "sales@acme-cloud.com",
    tender_reference: str | None = "RFP-2026-IT",
    decision_status: str = "awarded",
) -> dict:
    payload = {
        "validation_id": validation_id,
        "selected_supplier_name": selected_supplier_name,
        "selected_supplier_email": selected_supplier_email,
        "tender_reference": tender_reference,
        "decided_by": "procurement_director",
        "decision_status": decision_status,
        "comments": "Final decision recorded after human validation.",
        "metadata": {"committee": "procurement"},
    }
    if pipeline_run_id is not None:
        payload["pipeline_run_id"] = pipeline_run_id
    return payload


def _api_tender_action_record(
    action_id: str,
    *,
    metadata: dict | None = None,
) -> TenderActionRecord:
    tender_reference = action_id.split(":", 1)[0]
    return TenderActionRecord(
        action_id=action_id,
        tender_reference=tender_reference,
        action_type=TenderActionType.REVIEW_VALIDATION,
        priority=TenderActionPriority.HIGH,
        lifecycle_status=TenderLifecycleStatus.PENDING_VALIDATION,
        state=TenderActionState.OPEN,
        assigned_to=None,
        assigned_role=None,
        acknowledged_by=None,
        acknowledged_at=None,
        resolution_note="",
        created_at="2026-07-22T10:00:00+00:00",
        updated_at="2026-07-22T10:00:00+00:00",
        source_pipeline_run_id=None,
        validation_id=None,
        metadata=metadata or {},
    )


def _api_tender_sla(action_id: str) -> TenderActionSLA:
    return TenderActionSLA(
        action_id=action_id,
        tender_reference=action_id.split(":", 1)[0],
        priority=TenderActionPriority.HIGH,
        action_type=TenderActionType.REVIEW_VALIDATION,
        sla_policy_id="SLA_DEFAULT_HIGH",
        created_at="2026-07-22T10:00:00+00:00",
        due_at="2026-07-31T10:00:00+00:00",
        status=TenderSLAStatus.WARNING,
        breached_at=None,
        completed_at=None,
        remaining_seconds=3600,
        elapsed_seconds=3600,
        escalation_level=1,
    )


class _CountingAPIService:
    def __init__(self, records: dict[str, TenderActionSLA]) -> None:
        self.records = records
        self.get_many_calls = 0
        self.get_sla_calls = 0

    def get_many_slas(self, action_ids: list[str]) -> dict[str, TenderActionSLA]:
        self.get_many_calls += 1
        return {
            action_id: self.records[action_id]
            for action_id in action_ids
            if action_id in self.records
        }

    def get_sla(self, action_id: str):
        self.get_sla_calls += 1
        return self.records.get(action_id)


if __name__ == "__main__":
    unittest.main()
