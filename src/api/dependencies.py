"""Services and rights shared by the routes."""

from __future__ import annotations

import inspect
import logging
import os
from collections.abc import Iterator
from functools import lru_cache
from typing import Any

from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Query

from src.ai_brain import EnterpriseAIBrainService
from src.auth import AuthenticatedPrincipal, get_current_principal
from src.auth.dependencies import get_account_service
from src.decision import SupplierAwardDecisionService
from src.evaluation import SupplierEvaluationService
from src.graph.graph_repository import Neo4jGraphRepository
from src.graph.neo4j_client import Neo4jClient
from src.integrations.connection_status import read_connections
from src.integrations.gmail import (
    AwardRecommendationService as GmailAwardRecommendationService,
    GmailAPIMailboxRepository,
    GmailDocumentExtractionConfigurationError,
    GmailDocumentExtractionService,
    GmailInboxProcessingConfigurationError,
    GmailInboxProcessingService,
    GmailMailboxConfigurationError,
    GmailMailboxService,
    GmailOAuthConfigurationError,
    GmailOAuthService,
    GmailPubSubOIDCService,
    GmailSupplierEvaluationConfigurationError,
    GmailSupplierResponseConfigurationError,
    GmailWatchConfigurationError,
    GmailWatchService,
    SupplierComparisonService as GmailSupplierComparisonService,
    SupplierEmailClassifier,
    SupplierResponseEvaluationService as GmailSupplierResponseEvaluationService,
    SupplierResponseExtractionService as GmailSupplierResponseExtractionService,
)
from src.integrations.microsoft365 import (
    ExternalAuditService,
    GraphCredentials,
    Microsoft365ConfigurationService,
    Microsoft365SchedulerService,
    MicrosoftGraphAuthService,
    MicrosoftGraphClient,
    MicrosoftGraphSupplierEmailClient,
    MicrosoftGraphWebhookService,
    OutlookEmailService,
    SharePointDocumentService,
    SQLiteExternalAuditRepository,
    SQLiteMicrosoft365ConfigurationRepository,
    TeamsNotificationService,
)
from src.integrations.microsoft365.outlook import IncomingMailSyncService
from src.llm import LLMClient, MockLLMProvider
from src.mailbox import ProcurementMailboxService
from src.orchestrator import CentralEVAOrchestrator, default_agents, EVAOrchestrator
from src.persistence import (
    EVADatabase,
    SQLiteAISpecificationRepository,
    SQLiteAwardDecisionRepository,
    SQLiteEVAWorkflowRepository,
    SQLiteGmailAwardRecommendationRepository,
    SQLiteGmailInboxProcessingRepository,
    SQLiteGmailOAuthStateRepository,
    SQLiteGmailOAuthTokenRepository,
    SQLiteGmailSupplierComparisonRepository,
    SQLiteGmailSupplierEvaluationRepository,
    SQLiteGmailSupplierResponseRepository,
    SQLiteGmailWatchRepository,
    SQLiteMicrosoftGraphNotificationRepository,
    SQLiteOrchestrationRepository,
    SQLiteProcurementLearningRepository,
    SQLiteProcurementSessionRepository,
    SQLiteSupplierPipelineRepository,
    SQLiteTenderActionAuditRepository,
    SQLiteTenderActionReminderRepository,
    SQLiteTenderActionRepository,
    SQLiteTenderFactsRepository,
    SQLiteTenderSLARepository,
    SQLiteValidationRepository,
)
from src.persistence.approved_dossier_repository import SQLiteApprovedDossierRepository
from src.persistence.offer_score_repository import SQLiteOfferScoreRepository
from src.procurement import (
    ProcurementSession,
    ProcurementSessionNotFoundError,
    ProcurementSessionService,
)
from src.rag.graph_retriever import GraphRetriever
from src.ranking import SupplierRankingService
from src.services import EVAService
from src.supplier_response import SupplierResponseExtractionService
from src.tender import (
    TenderActionAnalyticsService,
    TenderActionAuditService,
    TenderActionDashboardService,
    TenderActionManagementService,
    TenderActionQueueService,
    TenderActionReminderService,
    TenderActionReportService,
    TenderLifecycleService,
    TenderRegistryService,
    TenderResolutionService,
    TenderSLAService,
)
from src.tender.action_assignment import ActionAssigner
from src.tender.action_overview_service import TenderActionOverviewService
from src.tender.home_service import HomeService
from src.tender.offer_scoring_service import OfferScoringService
from src.tender.overview_service import DossierFilters, DueFilter, TenderOverviewService
from src.tender.stages import TenderStage
from src.validation import ApprovalListService, ValidationService
from src.workflows import (
    EVAPurchasingNeedWorkflow,
    EVARecommendationWorkflow,
    EVASpecificationGenerationWorkflow,
    EVASupplierComparisonWorkflow,
)

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_eva_database() -> EVADatabase:
    """Return the SQLite database used by API persistence services."""

    load_dotenv()
    return EVADatabase()


@lru_cache(maxsize=1)
def get_eva_service() -> EVAService:
    """Build the default VERA service for API runtime."""

    load_dotenv()
    neo4j_client = Neo4jClient.from_env().connect()
    neo4j_client.verify_connectivity()

    llm_client = (
        LLMClient.from_env()
        if os.getenv("LLM_PROVIDER")
        else LLMClient(MockLLMProvider("Mock VERA API response"))
    )

    logger.info(
        "Creating VERA API service with llm_provider=%s",
        os.getenv("LLM_PROVIDER", "mock"),
    )
    return EVAService(
        graph_retriever=GraphRetriever(Neo4jGraphRepository(neo4j_client)),
        llm_client=llm_client,
    )


@lru_cache(maxsize=1)
def get_validation_service() -> ValidationService:
    """Return the human validation service."""

    return ValidationService(SQLiteValidationRepository(get_eva_database()))


@lru_cache(maxsize=1)
def get_procurement_mailbox_service() -> ProcurementMailboxService:
    """Return the rule-based procurement mailbox service."""

    return ProcurementMailboxService()


@lru_cache(maxsize=1)
def get_supplier_response_extraction_service() -> SupplierResponseExtractionService:
    """Return the rule-based supplier response extraction service."""

    return SupplierResponseExtractionService()


@lru_cache(maxsize=1)
def get_supplier_evaluation_service() -> SupplierEvaluationService:
    """Return the rule-based supplier evaluation service."""

    return SupplierEvaluationService()


@lru_cache(maxsize=1)
def get_supplier_ranking_service() -> SupplierRankingService:
    """Return the rule-based supplier ranking service."""

    return SupplierRankingService()


@lru_cache(maxsize=1)
def get_supplier_award_decision_service() -> SupplierAwardDecisionService:
    """Return the supplier award decision service."""

    return SupplierAwardDecisionService(
        get_validation_service(),
        SQLiteAwardDecisionRepository(get_eva_database()),
        get_supplier_pipeline_history_repository(),
    )


@lru_cache(maxsize=1)
def get_orchestration_history_repository() -> SQLiteOrchestrationRepository:
    """Return the SQLite-backed orchestration history repository."""

    return SQLiteOrchestrationRepository(get_eva_database())


@lru_cache(maxsize=1)
def get_eva_workflow_repository() -> SQLiteEVAWorkflowRepository:
    """Return the SQLite-backed central VERA workflow repository."""

    return SQLiteEVAWorkflowRepository(get_eva_database())


@lru_cache(maxsize=1)
def get_central_eva_orchestrator() -> CentralEVAOrchestrator:
    """Return the central shared-state VERA orchestrator."""

    try:
        gmail_processing_service = get_gmail_inbox_processing_service()
    except HTTPException:
        # Without Gmail, a workflow still goes on with the offers already received.
        gmail_processing_service = None
    return CentralEVAOrchestrator(
        repository=get_eva_workflow_repository(),
        agents=default_agents(
            procurement_session_service=get_procurement_session_service(),
            specification_service=get_enterprise_ai_brain_service(),
            specification_repository=get_ai_specification_repository(),
            tender_repository=get_supplier_pipeline_history_repository(),
            tender_action_service=get_tender_action_management_service(),
            gmail_processing_service=gmail_processing_service,
            gmail_processing_repository=get_gmail_inbox_processing_repository(),
            response_repository=get_gmail_supplier_response_repository(),
            tender_resolution_service=get_tender_resolution_service(),
            evaluation_service=get_gmail_supplier_response_evaluation_service(),
            evaluation_repository=get_gmail_supplier_evaluation_repository(),
            comparison_service=get_gmail_supplier_comparison_service(),
            comparison_repository=get_gmail_supplier_comparison_repository(),
            recommendation_service=get_gmail_award_recommendation_service(),
            recommendation_repository=get_gmail_award_recommendation_repository(),
            validation_service=get_validation_service(),
        ),
        validation_service=get_validation_service(),
    )


@lru_cache(maxsize=1)
def get_procurement_session_repository() -> SQLiteProcurementSessionRepository:
    """Return the SQLite-backed procurement session repository."""

    return SQLiteProcurementSessionRepository(get_eva_database())


@lru_cache(maxsize=1)
def get_procurement_session_service() -> ProcurementSessionService:
    """Return the backend procurement session service."""

    return ProcurementSessionService(get_procurement_session_repository())


def require_session_owner(
    session_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> ProcurementSession:
    """Return an interview its author may change. Everyone else can only read it."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    if session.user_id != principal.user_id:
        raise HTTPException(
            status_code=403, detail="Only the person who created this tender can change it."
        )
    return session


def get_approved_dossier_repository() -> SQLiteApprovedDossierRepository:
    """Return the interviews whose specification was approved."""

    return SQLiteApprovedDossierRepository(get_eva_database())


def get_tender_facts_repository() -> SQLiteTenderFactsRepository:
    """Return the owner, title and document of each tender."""

    return SQLiteTenderFactsRepository(get_eva_database())


@lru_cache(maxsize=1)
def get_procurement_learning_repository() -> SQLiteProcurementLearningRepository:
    """Return the SQLite-backed procurement learning repository."""

    return SQLiteProcurementLearningRepository(get_eva_database())


@lru_cache(maxsize=1)
def get_ai_specification_repository() -> SQLiteAISpecificationRepository:
    """Return the SQLite-backed AI specification repository."""

    return SQLiteAISpecificationRepository(get_eva_database())


@lru_cache(maxsize=1)
def get_enterprise_ai_brain_service() -> EnterpriseAIBrainService:
    """Return the enterprise AI Brain service.

    Runtime dependencies are intentionally optional. When GraphRAG or LLM access is
    unavailable, the service uses deterministic procurement-session memory.
    """

    return EnterpriseAIBrainService(
        retriever=_optional_graph_retriever(),
        llm_client=_optional_llm_client(),
        learning_repository=get_procurement_learning_repository(),
        specification_repository=get_ai_specification_repository(),
    )


@lru_cache(maxsize=1)
def get_external_audit_service() -> ExternalAuditService:
    """Return the external integration audit service."""

    return ExternalAuditService(SQLiteExternalAuditRepository(get_eva_database()))


@lru_cache(maxsize=1)
def get_microsoft365_configuration_service() -> Microsoft365ConfigurationService:
    """Return Microsoft 365 non-secret configuration service."""

    return Microsoft365ConfigurationService(
        SQLiteMicrosoft365ConfigurationRepository(get_eva_database()),
        audit_service=get_external_audit_service(),
    )


@lru_cache(maxsize=1)
def get_microsoft_graph_client() -> MicrosoftGraphClient:
    """Return the Microsoft Graph client for runtime integrations."""

    load_dotenv()
    tenant_id = os.getenv("MICROSOFT_TENANT_ID", "").strip()
    client_id = os.getenv("MICROSOFT_CLIENT_ID", "").strip()
    client_secret = os.getenv("MICROSOFT_CLIENT_SECRET", "").strip() or None
    if not tenant_id or not client_id:
        raise RuntimeError("MICROSOFT_TENANT_ID and MICROSOFT_CLIENT_ID are required for Microsoft Graph.")
    credentials = GraphCredentials(
        tenant_id=tenant_id,
        client_id=client_id,
        client_secret=client_secret,
    )
    auth_service = MicrosoftGraphAuthService(
        credentials,
        audit_service=get_external_audit_service(),
        timeout_seconds=int(os.getenv("MICROSOFT_GRAPH_TIMEOUT_SECONDS", "30")),
    )
    return MicrosoftGraphClient(
        auth_service,
        base_url=os.getenv("MICROSOFT_GRAPH_BASE_URL", "https://graph.microsoft.com/v1.0"),
        timeout_seconds=int(os.getenv("MICROSOFT_GRAPH_TIMEOUT_SECONDS", "30")),
        max_retries=int(os.getenv("MICROSOFT_GRAPH_MAX_RETRIES", "3")),
    )


def get_outlook_email_service() -> OutlookEmailService:
    """Return Outlook email service."""

    load_dotenv()
    return OutlookEmailService(
        get_microsoft_graph_client(),
        sender_user_id=os.getenv("MICROSOFT_OUTLOOK_SENDER_USER_ID", "me"),
        audit_service=get_external_audit_service(),
    )


def get_incoming_mail_sync_service() -> IncomingMailSyncService:
    """Return incoming mailbox synchronization service."""

    load_dotenv()
    return IncomingMailSyncService(
        get_microsoft_graph_client(),
        mailbox_user_id=os.getenv("MICROSOFT_OUTLOOK_MAILBOX_USER_ID", "me"),
        audit_service=get_external_audit_service(),
    )


@lru_cache(maxsize=1)
def get_microsoft_graph_notification_repository() -> SQLiteMicrosoftGraphNotificationRepository:
    """Return the SQLite-backed Microsoft Graph notification repository."""

    return SQLiteMicrosoftGraphNotificationRepository(get_eva_database())


@lru_cache(maxsize=1)
def get_microsoft_graph_webhook_service() -> MicrosoftGraphWebhookService:
    """Return the Microsoft Graph webhook ingestion service."""

    load_dotenv()
    expected_client_state = os.getenv("MICROSOFT_GRAPH_CLIENT_STATE", "").strip()
    return MicrosoftGraphWebhookService(
        get_microsoft_graph_notification_repository(),
        expected_client_state=expected_client_state,
    )


@lru_cache(maxsize=1)
def get_microsoft_graph_supplier_email_client() -> MicrosoftGraphSupplierEmailClient:
    """Return the Microsoft Graph supplier email client skeleton."""

    load_dotenv()
    return MicrosoftGraphSupplierEmailClient.from_env()


@lru_cache(maxsize=1)
def get_gmail_oauth_service() -> GmailOAuthService:
    """Return the Gmail OAuth authorization service."""

    load_dotenv()
    try:
        credentials = GmailOAuthService.credentials_from_env()
        state_ttl_minutes = GmailOAuthService.state_ttl_minutes_from_env()
    except GmailOAuthConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return GmailOAuthService(
        credentials,
        SQLiteGmailOAuthStateRepository(get_eva_database()),
        SQLiteGmailOAuthTokenRepository(get_eva_database()),
        state_ttl_minutes=state_ttl_minutes,
    )


@lru_cache(maxsize=1)
def get_gmail_mailbox_service() -> GmailMailboxService:
    """Return the Gmail mailbox read service."""

    load_dotenv()
    try:
        credentials = GmailOAuthService.credentials_from_env()
        max_attachment_size_mb = GmailMailboxService.max_attachment_size_mb_from_env()
    except (GmailOAuthConfigurationError, GmailMailboxConfigurationError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return GmailMailboxService(
        credentials,
        SQLiteGmailOAuthTokenRepository(get_eva_database()),
        GmailAPIMailboxRepository(),
        max_attachment_size_mb=max_attachment_size_mb,
    )


@lru_cache(maxsize=1)
def get_gmail_document_extraction_service() -> GmailDocumentExtractionService:
    """Return the deterministic Gmail attachment extraction service."""

    load_dotenv()
    try:
        return GmailDocumentExtractionService.from_env()
    except GmailDocumentExtractionConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@lru_cache(maxsize=1)
def get_gmail_supplier_response_extraction_service() -> GmailSupplierResponseExtractionService:
    """Return the deterministic Gmail supplier-response extraction service."""

    load_dotenv()
    try:
        return GmailSupplierResponseExtractionService.from_env()
    except GmailSupplierResponseConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def get_gmail_supplier_response_repository() -> SQLiteGmailSupplierResponseRepository:
    """Return Gmail supplier-response persistence repository."""

    return SQLiteGmailSupplierResponseRepository(get_eva_database())


@lru_cache(maxsize=1)
def get_gmail_supplier_response_evaluation_service() -> GmailSupplierResponseEvaluationService:
    """Return the deterministic Gmail supplier-response evaluation service."""

    load_dotenv()
    try:
        return GmailSupplierResponseEvaluationService.from_env()
    except GmailSupplierEvaluationConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def get_gmail_supplier_evaluation_repository() -> SQLiteGmailSupplierEvaluationRepository:
    """Return Gmail supplier-response evaluation persistence repository."""

    return SQLiteGmailSupplierEvaluationRepository(get_eva_database())


def get_gmail_supplier_comparison_service() -> GmailSupplierComparisonService:
    """Return the deterministic Gmail supplier comparison service."""

    return GmailSupplierComparisonService()


def get_gmail_supplier_comparison_repository() -> SQLiteGmailSupplierComparisonRepository:
    """Return Gmail supplier comparison persistence repository."""

    return SQLiteGmailSupplierComparisonRepository(get_eva_database())


def get_gmail_award_recommendation_service() -> GmailAwardRecommendationService:
    """Return deterministic Gmail award recommendation service."""

    return GmailAwardRecommendationService()


def get_gmail_award_recommendation_repository() -> SQLiteGmailAwardRecommendationRepository:
    """Return Gmail award recommendation persistence repository."""

    return SQLiteGmailAwardRecommendationRepository(get_eva_database())


def get_gmail_inbox_processing_repository() -> SQLiteGmailInboxProcessingRepository:
    """Return Gmail inbox processing history repository."""

    return SQLiteGmailInboxProcessingRepository(get_eva_database())


def get_tender_resolution_service() -> TenderResolutionService:
    """Return deterministic tender resolution service."""

    return TenderResolutionService(get_supplier_pipeline_history_repository())


def get_gmail_inbox_processing_service() -> GmailInboxProcessingService:
    """Return the deterministic Gmail inbox processing service."""

    load_dotenv()
    try:
        config = GmailInboxProcessingService.config_from_env()
    except GmailInboxProcessingConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return GmailInboxProcessingService(
        mailbox_service=get_gmail_mailbox_service(),
        classifier=get_supplier_email_classifier(),
        document_extractor=get_gmail_document_extraction_service(),
        response_extractor=get_gmail_supplier_response_extraction_service(),
        evaluation_service=get_gmail_supplier_response_evaluation_service(),
        comparison_service=get_gmail_supplier_comparison_service(),
        recommendation_service=get_gmail_award_recommendation_service(),
        response_repository=get_gmail_supplier_response_repository(),
        evaluation_repository=get_gmail_supplier_evaluation_repository(),
        comparison_repository=get_gmail_supplier_comparison_repository(),
        recommendation_repository=get_gmail_award_recommendation_repository(),
        processing_repository=get_gmail_inbox_processing_repository(),
        tender_resolution_service=get_tender_resolution_service(),
        config=config,
    )


def get_gmail_watch_repository() -> SQLiteGmailWatchRepository:
    """Return Gmail watch and Pub/Sub notification repository."""

    return SQLiteGmailWatchRepository(get_eva_database())


def get_gmail_watch_service() -> GmailWatchService:
    """Return Gmail watch and Pub/Sub processing service."""

    load_dotenv()
    try:
        config = GmailWatchService.config_from_env()
    except GmailWatchConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return GmailWatchService(
        mailbox_service=get_gmail_mailbox_service(),
        processing_service=get_gmail_inbox_processing_service(),
        repository=get_gmail_watch_repository(),
        config=config,
    )


def get_gmail_pubsub_oidc_service() -> GmailPubSubOIDCService:
    """Return optional Google Pub/Sub authenticated-push verifier."""

    load_dotenv()
    try:
        config = GmailPubSubOIDCService.config_from_env()
    except GmailWatchConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return GmailPubSubOIDCService(config)


@lru_cache(maxsize=1)
def get_supplier_email_classifier() -> SupplierEmailClassifier:
    """Return the deterministic Gmail supplier-email classifier."""

    load_dotenv()
    return SupplierEmailClassifier.from_env()


def get_sharepoint_document_service() -> SharePointDocumentService:
    """Return SharePoint document service."""

    return SharePointDocumentService(
        get_microsoft_graph_client(),
        audit_service=get_external_audit_service(),
    )


def get_teams_notification_service() -> TeamsNotificationService:
    """Return Teams notification service."""

    return TeamsNotificationService(
        get_microsoft_graph_client(),
        audit_service=get_external_audit_service(),
    )


@lru_cache(maxsize=1)
def get_microsoft365_scheduler_service() -> Microsoft365SchedulerService:
    """Return Microsoft 365 scheduler service."""

    return Microsoft365SchedulerService(audit_service=get_external_audit_service())


def _optional_graph_retriever() -> GraphRetriever | None:
    load_dotenv()
    try:
        neo4j_client = Neo4jClient.from_env().connect()
        neo4j_client.verify_connectivity()
    except Exception as exc:
        logger.info("Enterprise AI Brain GraphRAG retrieval unavailable: %s", exc.__class__.__name__)
        return None
    return GraphRetriever(Neo4jGraphRepository(neo4j_client))


def _optional_llm_client() -> LLMClient | None:
    load_dotenv()
    if not os.getenv("LLM_PROVIDER"):
        return None
    try:
        return LLMClient.from_env()
    except Exception as exc:
        logger.info("Enterprise AI Brain LLM unavailable: %s", exc.__class__.__name__)
        return None


@lru_cache(maxsize=1)
def get_supplier_pipeline_history_repository() -> SQLiteSupplierPipelineRepository:
    """Return the SQLite-backed supplier pipeline history repository."""

    return SQLiteSupplierPipelineRepository(get_eva_database())


@lru_cache(maxsize=1)
def get_tender_lifecycle_service() -> TenderLifecycleService:
    """Return the tender lifecycle aggregate service."""

    return TenderLifecycleService(
        get_supplier_pipeline_history_repository(),
        SQLiteAwardDecisionRepository(get_eva_database()),
        get_validation_service(),
        SQLiteTenderFactsRepository(get_eva_database()),
    )


@lru_cache(maxsize=1)
def get_tender_registry_service() -> TenderRegistryService:
    """Return the tender registry aggregate service."""

    return TenderRegistryService(
        get_supplier_pipeline_history_repository(),
        get_tender_lifecycle_service(),
        SQLiteTenderFactsRepository(get_eva_database()),
    )


def get_tender_overview_service() -> TenderOverviewService:
    """Return the tenders the way the home page and the registry show them."""

    return TenderOverviewService(
        get_tender_registry_service(),
        SQLiteTenderActionRepository(get_eva_database()),
        get_tender_sla_service(),
    )


def get_tender_action_overview_service() -> TenderActionOverviewService:
    """Return the actions with their tender, person and due date."""

    return TenderActionOverviewService(
        SQLiteTenderActionRepository(get_eva_database()),
        get_tender_registry_service(),
        get_tender_sla_service(),
        accounts=lambda: get_account_service().list_users(),
    )


def get_connection_states() -> list[dict[str, Any]]:
    """Return the state of the outside services, without any secret."""

    load_dotenv()
    return read_connections(
        get_eva_database(),
        os.environ,
        writer_available=lambda: _optional_llm_client() is not None,
    )


def get_home_service() -> HomeService:
    """Return the service behind the home page of every role."""

    return HomeService(
        get_tender_overview_service(),
        approvals=get_approval_list_service(),
        facts=SQLiteTenderFactsRepository(get_eva_database()),
        accounts=lambda: get_account_service().list_users(),
        connections=get_connection_states,
    )


@lru_cache(maxsize=1)
def get_tender_action_queue_service() -> TenderActionQueueService:
    """Return the tender action queue aggregate service."""

    return TenderActionQueueService(get_tender_registry_service())


@lru_cache(maxsize=1)
def get_tender_action_management_service() -> TenderActionManagementService:
    """Return the managed tender action service."""

    return TenderActionManagementService(
        get_tender_action_queue_service(),
        SQLiteTenderActionRepository(get_eva_database()),
        get_tender_action_audit_service(),
        get_tender_sla_service(),
        ActionAssigner(lambda: get_account_service().list_users()),
    )


def align_actions_after(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: TenderActionManagementService = Depends(get_tender_action_management_service),
) -> Iterator[None]:
    """Align the actions once the route has recorded its change."""

    yield
    align_actions(service, principal)


# Before the answer leaves: the next page must already find the actions up to date.
# Recent versions of FastAPI would otherwise do it afterwards; older ones have no choice to make.
ALIGN_ACTIONS = Depends(
    align_actions_after,
    **({"scope": "function"} if "scope" in inspect.signature(Depends).parameters else {}),
)


@lru_cache(maxsize=1)
def get_offer_scoring_service() -> OfferScoringService:
    """Return the weighted scoring of the offers."""

    database = get_eva_database()
    return OfferScoringService(
        SQLiteOfferScoreRepository(database),
        response_repository=SQLiteGmailSupplierResponseRepository(database),
        facts_repository=SQLiteTenderFactsRepository(database),
        validation_service=ValidationService(SQLiteValidationRepository(database)),
        award_repository=SQLiteAwardDecisionRepository(database),
    )


def get_approval_list_service() -> ApprovalListService:
    """Return the list of decisions shown to validators."""

    database = get_eva_database()
    return ApprovalListService(
        SQLiteValidationRepository(database),
        award_repository=SQLiteAwardDecisionRepository(database),
        recommendation_repository=SQLiteGmailAwardRecommendationRepository(database),
        comparison_repository=SQLiteGmailSupplierComparisonRepository(database),
        offer_scoring=get_offer_scoring_service(),
    )


@lru_cache(maxsize=1)
def get_tender_action_audit_service() -> TenderActionAuditService:
    """Return the managed tender action audit service."""

    return TenderActionAuditService(
        SQLiteTenderActionAuditRepository(get_eva_database()),
    )


@lru_cache(maxsize=1)
def get_tender_action_dashboard_service() -> TenderActionDashboardService:
    """Return the managed tender action dashboard service."""

    return TenderActionDashboardService(
        SQLiteTenderActionRepository(get_eva_database()),
    )


@lru_cache(maxsize=1)
def get_tender_action_report_service() -> TenderActionReportService:
    """Return the managed tender action reporting service."""

    return TenderActionReportService(get_tender_action_dashboard_service())


@lru_cache(maxsize=1)
def get_tender_action_reminder_service() -> TenderActionReminderService:
    """Return the managed tender action reminder service."""

    return TenderActionReminderService(
        SQLiteTenderActionRepository(get_eva_database()),
        SQLiteTenderActionReminderRepository(get_eva_database()),
        get_tender_action_audit_service(),
    )


@lru_cache(maxsize=1)
def get_tender_action_analytics_service() -> TenderActionAnalyticsService:
    """Return the managed tender action analytics service."""

    return TenderActionAnalyticsService(
        SQLiteTenderActionRepository(get_eva_database()),
        SQLiteTenderActionReminderRepository(get_eva_database()),
    )


@lru_cache(maxsize=1)
def get_tender_sla_service() -> TenderSLAService:
    """Return the managed tender action SLA service."""

    return TenderSLAService(
        SQLiteTenderActionRepository(get_eva_database()),
        SQLiteTenderSLARepository(get_eva_database()),
        audit_service=get_tender_action_audit_service(),
    )


@lru_cache(maxsize=1)
def get_need_analysis_workflow() -> EVAPurchasingNeedWorkflow:
    """Build the LangGraph purchasing need workflow for API runtime."""

    load_dotenv()
    neo4j_client = Neo4jClient.from_env().connect()
    neo4j_client.verify_connectivity()

    llm_client = (
        LLMClient.from_env()
        if os.getenv("LLM_PROVIDER")
        else LLMClient(MockLLMProvider("Mock VERA API workflow response"))
    )

    logger.info(
        "Creating VERA API LangGraph workflow with llm_provider=%s",
        os.getenv("LLM_PROVIDER", "mock"),
    )
    return EVAPurchasingNeedWorkflow(
        graph_retriever=GraphRetriever(Neo4jGraphRepository(neo4j_client)),
        llm_client=llm_client,
    )


def get_optional_need_analysis_workflow() -> EVAPurchasingNeedWorkflow | None:
    """Return the workflow only when LangGraph mode is enabled."""

    if not use_langgraph_workflow():
        return None
    return get_need_analysis_workflow()


@lru_cache(maxsize=1)
def get_specification_workflow() -> EVASpecificationGenerationWorkflow:
    """Build the LangGraph specification workflow for API runtime."""

    load_dotenv()
    neo4j_client = Neo4jClient.from_env().connect()
    neo4j_client.verify_connectivity()

    llm_client = (
        LLMClient.from_env()
        if os.getenv("LLM_PROVIDER")
        else LLMClient(MockLLMProvider("Mock VERA API specification workflow response"))
    )

    logger.info(
        "Creating VERA API specification workflow with llm_provider=%s",
        os.getenv("LLM_PROVIDER", "mock"),
    )
    return EVASpecificationGenerationWorkflow(
        graph_retriever=GraphRetriever(Neo4jGraphRepository(neo4j_client)),
        llm_client=llm_client,
    )


def get_optional_specification_workflow() -> EVASpecificationGenerationWorkflow | None:
    """Return the specification workflow only when its flag is enabled."""

    if not use_specification_workflow():
        return None
    return get_specification_workflow()


@lru_cache(maxsize=1)
def get_supplier_comparison_workflow() -> EVASupplierComparisonWorkflow:
    """Build the LangGraph supplier comparison workflow for API runtime."""

    load_dotenv()
    neo4j_client = Neo4jClient.from_env().connect()
    neo4j_client.verify_connectivity()

    llm_client = (
        LLMClient.from_env()
        if os.getenv("LLM_PROVIDER")
        else LLMClient(
            MockLLMProvider("Mock VERA API supplier comparison workflow response")
        )
    )

    logger.info(
        "Creating VERA API supplier comparison workflow with llm_provider=%s",
        os.getenv("LLM_PROVIDER", "mock"),
    )
    return EVASupplierComparisonWorkflow(
        graph_retriever=GraphRetriever(Neo4jGraphRepository(neo4j_client)),
        llm_client=llm_client,
    )


def get_optional_supplier_comparison_workflow() -> EVASupplierComparisonWorkflow | None:
    """Return the supplier comparison workflow only when its flag is enabled."""

    if not use_supplier_comparison_workflow():
        return None
    return get_supplier_comparison_workflow()


@lru_cache(maxsize=1)
def get_recommendation_workflow() -> EVARecommendationWorkflow:
    """Build the LangGraph recommendation workflow for API runtime."""

    load_dotenv()
    neo4j_client = Neo4jClient.from_env().connect()
    neo4j_client.verify_connectivity()

    llm_client = (
        LLMClient.from_env()
        if os.getenv("LLM_PROVIDER")
        else LLMClient(MockLLMProvider("Mock VERA API recommendation workflow response"))
    )

    logger.info(
        "Creating VERA API recommendation workflow with llm_provider=%s",
        os.getenv("LLM_PROVIDER", "mock"),
    )
    return EVARecommendationWorkflow(
        graph_retriever=GraphRetriever(Neo4jGraphRepository(neo4j_client)),
        llm_client=llm_client,
    )


def get_optional_recommendation_workflow() -> EVARecommendationWorkflow | None:
    """Return the recommendation workflow only when its flag is enabled."""

    if not use_recommendation_workflow():
        return None
    return get_recommendation_workflow()


@lru_cache(maxsize=1)
def get_eva_orchestrator() -> EVAOrchestrator:
    """Build the unified VERA LangGraph orchestrator."""

    return EVAOrchestrator(
        need_analysis_workflow=get_need_analysis_workflow(),
        specification_workflow=get_specification_workflow(),
        supplier_comparison_workflow=get_supplier_comparison_workflow(),
        recommendation_workflow=get_recommendation_workflow(),
        validation_service=get_validation_service(),
        history_repository=get_orchestration_history_repository(),
    )


def dossier_filters(
    search: str | None = Query(default=None, max_length=200),
    stage: TenderStage | None = Query(default=None),
    owner: str | None = Query(default=None, max_length=100),
    due: DueFilter | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> DossierFilters:
    """Read the filters shared by the list and its export. "me" is the reader."""

    return DossierFilters(
        search=search,
        stage=stage,
        owner=principal.user_id if owner == "me" else owner or None,
        due=due,
    )


def encrypt_stored_secrets() -> None:
    """Encrypt what older versions stored in clear, when the server starts."""

    try:
        changed = SQLiteGmailOAuthTokenRepository(get_eva_database()).encrypt_stored_tokens()
    except Exception:
        logger.exception("Stored secrets could not be encrypted at start")
        return
    if changed:
        logger.info("Encrypted %s stored Gmail authorization(s)", changed)


def align_stored_actions() -> None:
    """Align the stored actions when the server starts."""

    try:
        service = get_tender_action_management_service()
    except Exception:
        logger.exception("Tender actions could not be aligned at start")
        return
    align_actions(service)


def align_actions(
    service: TenderActionManagementService, principal: AuthenticatedPrincipal | None = None
) -> None:
    """Close the actions a recorded change made useless, and open the next ones.

    The change itself is already stored: a failure here must not hide it.
    """

    try:
        service.sync_generated_actions(
            performed_by=principal.actor_id if principal else None
        )
    except Exception:
        logger.exception("Tender actions could not be aligned with the tenders")


def use_langgraph_workflow() -> bool:
    return _env_flag("USE_LANGGRAPH_WORKFLOW", default=False)


def use_specification_workflow() -> bool:
    return _env_flag("USE_LANGGRAPH_SPECIFICATION_WORKFLOW", default=False)


def use_supplier_comparison_workflow() -> bool:
    return _env_flag("USE_LANGGRAPH_SUPPLIER_COMPARISON_WORKFLOW", default=False)


def use_recommendation_workflow() -> bool:
    return _env_flag("USE_LANGGRAPH_RECOMMENDATION_WORKFLOW", default=False)


def _env_flag(name: str, *, default: bool) -> bool:
    load_dotenv()
    fallback = "true" if default else "false"
    return os.getenv(name, fallback).strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
