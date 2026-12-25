"""FastAPI routes for EVA."""

from __future__ import annotations

import logging
import os
import uuid
import base64
import inspect
import urllib.parse
from urllib.parse import urlsplit
from collections.abc import Iterable, Iterator
from dataclasses import asdict, is_dataclass, replace
from datetime import UTC, date, datetime, timedelta
from enum import Enum
from functools import lru_cache
from json import JSONDecodeError
from typing import Any, Literal

from dotenv import load_dotenv
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from src.auth import (
    AuthenticatedPrincipal,
    Permission,
    get_current_principal,
    require_permission,
)
from src.auth.dependencies import allowed_origins, get_account_service
from src.ai_brain import (
    AIGenerationInvalidStateError,
    AIGenerationJob,
    SpecificationNotReadyError,
    SpecificationVersionConflictError,
    AIGenerationJobNotFoundError,
    AIGenerationBlockedError,
    EnterpriseAIBrainService,
    SectionReviewDecision,
    enterprise_report_to_dict,
    explanation_result_to_dict,
    multi_pass_specification_to_dict,
    quality_dashboard_to_dict,
)
from src.decision import (
    AwardDecisionNotFoundError,
    AwardDecisionStatus,
    DuplicateAwardDecisionError,
    InvalidAwardDecisionError,
    PipelineValidationMismatchError,
    SupplierAwardDecision,
    SupplierAwardDecisionService,
    ValidationNotApprovedError,
    award_decision_to_dict,
)
from src.evaluation import SupplierEvaluationService
from src.graph.graph_repository import Neo4jGraphRepository
from src.graph.neo4j_client import Neo4jClient
from src.integrations.connection_status import read_connections
from src.integrations.gmail import (
    GmailAPIMailboxRepository,
    GmailDocumentExtractionConfigurationError,
    GmailDocumentExtractionError,
    GmailDocumentExtractionResult,
    GmailDocumentExtractionService,
    GmailMailboxConfigurationError,
    GmailMailboxError,
    GmailMailboxService,
    GmailOAuthConfigurationError,
    GmailOAuthError,
    GmailOAuthService,
    GmailInboxProcessingConfigurationError,
    GmailInboxProcessingRequest,
    GmailInboxProcessingService,
    GMAIL_INBOX_PROCESSING_RUN_STATUSES,
    GmailWatchConfigurationError,
    GmailWatchError,
    GmailWatchService,
    GmailPubSubOIDCService,
    GmailAwardRecommendationValidationError,
    GmailSupplierEvaluationConfigurationError,
    GmailSupplierComparisonValidationError,
    AwardRecommendationService as GmailAwardRecommendationService,
    SUPPORTED_RECOMMENDATION_STATUSES,
    GmailSupplierResponseConfigurationError,
    SupplierComparisonService as GmailSupplierComparisonService,
    SupplierResponseEvaluationService as GmailSupplierResponseEvaluationService,
    SupplierResponseExtractionService as GmailSupplierResponseExtractionService,
    SUPPORTED_EVALUATION_STATUSES,
    SupplierEmailClassifier,
    gmail_attachment_content_disposition,
    gmail_document_extraction_result_to_dict,
    gmail_full_message_to_dict,
    gmail_inbox_result_to_dict,
    gmail_inbox_processing_message_to_dict,
    gmail_inbox_processing_run_to_dict,
    gmail_inbox_processing_stage_to_dict,
    gmail_pubsub_notification_to_dict,
    gmail_watch_state_to_dict,
    gmail_award_recommendation_to_dict,
    gmail_supplier_comparison_to_dict,
    gmail_supplier_response_evaluation_to_dict,
    gmail_supplier_response_extraction_to_dict,
    gmail_supplier_email_classification_to_dict,
)
from src.llm import LLMClient, LLMProviderError, LLMTimeoutError, MockLLMProvider
from src.mailbox import EmailAttachment, EmailMessage, ProcurementMailboxService
from src.integrations.microsoft365 import (
    EmailAttachmentContent,
    ExternalAuditService,
    GraphCredentials,
    Microsoft365Configuration,
    Microsoft365ConfigurationService,
    Microsoft365SchedulerService,
    MicrosoftGraphAuthService,
    MicrosoftGraphClient,
    MicrosoftGraphSupplierEmailClient,
    MicrosoftGraphWebhookError,
    MicrosoftGraphWebhookService,
    OutlookEmailService,
    ProcurementEmailRequest,
    ScheduledJob,
    SharePointDocumentService,
    SharePointUploadRequest,
    SQLiteExternalAuditRepository,
    SQLiteMicrosoft365ConfigurationRepository,
    TeamsNotificationRequest,
    TeamsNotificationService,
    external_audit_event_to_dict,
    microsoft365_configuration_to_dict,
)
from src.integrations.microsoft365.outlook import IncomingMailSyncService
from src.orchestrator import (
    CentralEVAOrchestrator,
    EVAOrchestrator,
    EVAWorkflowBusyError,
    EVAWorkflowNotFoundError,
    EVAWorkflowStageError,
    EVAWorkflowStatus,
    OrchestrationRequest,
    default_agents,
    normalize_orchestration_operation,
)
from src.orchestrator.history import OrchestrationRunStatus
from src.persistence import (
    EVADatabase,
    PersistenceError,
    SQLiteAISpecificationRepository,
    SQLiteAwardDecisionRepository,
    SQLiteEVAWorkflowRepository,
    SQLiteGmailOAuthStateRepository,
    SQLiteGmailOAuthTokenRepository,
    SQLiteGmailAwardRecommendationRepository,
    SQLiteGmailInboxProcessingRepository,
    SQLiteGmailWatchRepository,
    SQLiteGmailSupplierComparisonRepository,
    SQLiteGmailSupplierEvaluationRepository,
    SQLiteGmailSupplierResponseRepository,
    SQLiteMicrosoftGraphNotificationRepository,
    SQLiteOrchestrationRepository,
    SQLiteProcurementLearningRepository,
    SQLiteProcurementSessionRepository,
    SQLiteSupplierPipelineRepository,
    SQLiteTenderActionAuditRepository,
    SQLiteTenderActionRepository,
    SQLiteTenderActionReminderRepository,
    SQLiteTenderFactsRepository,
    SQLiteTenderSLARepository,
    SQLiteValidationRepository,
    ai_generation_job_to_dict,
    ai_specification_run_summary,
    ai_specification_run_to_dict,
    ai_section_review_to_dict,
    eva_workflow_event_to_dict,
    eva_workflow_state_to_dict,
    orchestration_event_to_dict,
    orchestration_run_to_dict,
    run_cleanup_result_to_dict,
    supplier_pipeline_event_to_dict,
    supplier_pipeline_run_to_dict,
    tender_action_event_to_dict,
    tender_action_record_to_dict,
    tender_action_audit_timeline_to_dict,
    tender_action_reminder_event_to_dict,
    tender_action_reminder_record_to_dict,
    tender_action_escalation_to_dict,
    tender_action_sla_to_dict,
)
from src.rag.graph_retriever import GraphRetriever
from src.procurement import (
    ProcurementAnswersUpdate,
    ProcurementAnswerUpdate,
    ProcurementCheckpointConfirmation,
    ProcurementRetryRequest,
    ProcurementRevisionConflictError,
    ProcurementSession,
    ProcurementSessionCreate,
    ProcurementSessionNotFoundError,
    ProcurementSessionService,
    ProcurementSkipRequest,
    TenderReferenceUnavailableError,
    procurement_generation_result_to_dict,
    procurement_result_to_dict,
    procurement_session_to_dict,
    procurement_timeline_to_dict,
)
from src.ranking import SupplierRankingService
from src.services import EVAService
from src.services.models import EVAResponse
from src.supplier_pipeline import (
    SupplierPipelineEvent,
    SupplierPipelineRun,
    SupplierPipelineRunStatus,
)
from src.supplier_pipeline.offer_intake import OfferIntake
from src.supplier_response import SupplierResponseExtractionService
from src.persistence.offer_score_repository import SQLiteOfferScoreRepository
from src.persistence.approved_dossier_repository import SQLiteApprovedDossierRepository
from src.procurement.approved_dossiers import similar_dossiers
from src.procurement.requirement_checks import check_requirements
from src.tender.action_assignment import ActionAssigner
from src.tender import (
    InvalidTenderReferenceError,
    TenderActionPriority,
    TenderActionAssignment,
    TenderActionAnalyticsError,
    TenderActionAnalyticsService,
    TenderActionAuditNotFoundError,
    TenderActionAuditService,
    TenderActionAuditTimeline,
    TenderActionConflictError,
    TenderActionDashboardService,
    TenderActionInvalidTransitionError,
    TenderActionManagementService,
    TenderActionNotFoundError,
    TenderActionQueueService,
    TenderActionReportService,
    TenderActionReminderConflictError,
    TenderActionReminderInvalidOperationError,
    TenderActionReminderNotFoundError,
    TenderActionReminderService,
    TenderActionReminderState,
    TenderActionReminderType,
    TenderActionState,
    TenderActionType,
    TenderSLAService,
    TenderSLAStatus,
    TenderLifecycleNotFoundError,
    TenderLifecycleService,
    TenderLifecycleStatus,
    TenderRegistryService,
    TenderResolutionError,
    TenderResolutionService,
    tender_action_analytics_result_to_dict,
    tender_action_dashboard_to_dict,
    tender_action_operational_report_to_csv,
    tender_action_operational_report_to_dict,
    tender_action_reminder_sync_result_to_dict,
    tender_sla_summary_to_dict,
    tender_action_trend_result_to_dict,
    tender_lifecycle_summary_to_dict,
    tender_lifecycle_trace_to_dict,
    tender_action_queue_result_to_dict,
    tender_action_queue_summary_to_dict,
    tender_portfolio_summary_to_dict,
    tender_registry_result_to_dict,
    tender_resolution_result_to_dict,
)
from src.tender.home_service import HomeReader, HomeService
from src.tender.action_overview_service import (
    ActionDue,
    ActionFilters,
    ActionReader,
    ActionScope,
    ActionView,
    TenderActionOverviewService,
)
from src.tender.offer_scoring_service import (
    OfferScoringError,
    OfferScoringLockedError,
    OfferScoringService,
)
from src.tender.overview_service import (
    DossierFilters,
    DueFilter,
    SortKey,
    TenderOverviewService,
)
from src.tender.stages import TenderStage
from src.validation import (
    ApprovalListService,
    InvalidValidationDecisionError,
    SPECIFICATION_VALIDATION,
    SUPPLIER_CHOICE_VALIDATION,
    ValidationAlreadyDecidedError,
    ValidationDecision,
    ValidationRecord,
    ValidationRecordNotFoundError,
    ValidationRequest,
    ValidationService,
    ValidationStatus,
    is_own_request,
    record_to_dict,
)
from src.workflows import (
    EVARecommendationWorkflow,
    EVAPurchasingNeedWorkflow,
    EVASpecificationGenerationWorkflow,
    EVASupplierComparisonWorkflow,
)

from .schemas import (
    EVAAPIResponse,
    EVACentralWorkflowResumeRequest,
    EVACentralWorkflowStartRequest,
    EVARunRequest,
    EVATextRequest,
    GeneratedTenderPayload,
    SpecificationRevisionPayload,
    GmailAwardRecommendationRequest,
    GmailInboxProcessingRunRequest,
    GmailSupplierResponseTenderAssignmentRequest,
    GmailSupplierComparisonRequest,
    GmailSupplierEvaluationRequest,
    HealthResponse,
    AISectionReviewPayload,
    OfferScoreEntryPayload,
    LearningRejectionPayload,
    Microsoft365ConfigurationPayload,
    Microsoft365EmailPayload,
    Microsoft365InboxSyncPayload,
    Microsoft365SchedulerJobPayload,
    Microsoft365SharePointUploadPayload,
    Microsoft365TeamsNotificationPayload,
    RunCleanupRequest,
    SupplierAwardDecisionPayload,
    SupplierPipelineRequest,
    TenderActionAcknowledgePayload,
    TenderActionAssignPayload,
    TenderActionResolutionPayload,
    TenderActionReminderAcknowledgePayload,
    TenderActionReminderDismissPayload,
    TenderActionReminderSyncPayload,
    ValidationDecisionPayload,
    ValidationRequestPayload,
)

logger = logging.getLogger(__name__)

# Reachable without a session. Keep this list minimal: /health, and webhooks that
# verify their caller themselves.
public_router = APIRouter()

# Every route declared on this router requires a signed-in user.
router = APIRouter(dependencies=[Depends(get_current_principal)])

DEFAULT_RUN_HISTORY_LIMIT = 50
OWN_REQUEST_DETAIL = "You cannot approve or decide on your own request."
MAX_RUN_HISTORY_LIMIT = 200


@lru_cache(maxsize=1)
def get_eva_database() -> EVADatabase:
    """Return the SQLite database used by API persistence services."""

    load_dotenv()
    return EVADatabase()


@public_router.get("/health", response_model=HealthResponse)
def health(database: EVADatabase = Depends(get_eva_database)) -> HealthResponse:
    """Return a lightweight API health response."""

    persistence = _persistence_health(database)
    status = "ok" if persistence["status"] == "ok" else "degraded"
    return HealthResponse(
        status=status,
        service="eva-api",
        persistence=persistence,
        neo4j={"status": "not_checked"},
        configuration=_configuration_readiness(),
    )


@lru_cache(maxsize=1)
def get_eva_service() -> EVAService:
    """Build the default EVA service for API runtime."""

    load_dotenv()
    neo4j_client = Neo4jClient.from_env().connect()
    neo4j_client.verify_connectivity()

    llm_client = (
        LLMClient.from_env()
        if os.getenv("LLM_PROVIDER")
        else LLMClient(MockLLMProvider("Mock EVA API response"))
    )

    logger.info(
        "Creating EVA API service with llm_provider=%s",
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
    """Return the SQLite-backed central EVA workflow repository."""

    return SQLiteEVAWorkflowRepository(get_eva_database())


@lru_cache(maxsize=1)
def get_central_eva_orchestrator() -> CentralEVAOrchestrator:
    """Return the central shared-state EVA orchestrator."""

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


def _offer_reference(response: Any) -> str | None:
    """Return the tender an offer is filed under, or the one it mentions."""

    mentioned = next(
        (
            field.value
            for field in response.extracted_fields
            if field.field == "tender_reference"
        ),
        None,
    )
    return response.resolved_tender_reference or (str(mentioned) if mentioned else None)


def _refuse_tender_of_others(
    references: Iterable[str | None],
    principal: AuthenticatedPrincipal,
    facts: SQLiteTenderFactsRepository,
) -> None:
    """Only the author of a tender changes its offers. A tender without author stays open."""

    for reference in {reference for reference in references if reference}:
        known = facts.load(reference).get(reference)
        if known and known.owner_user_id and known.owner_user_id != principal.user_id:
            raise HTTPException(
                status_code=403, detail="Only the person who created this tender can change it."
            )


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


def _safe_gmail_response_source_filename(filename: str, attachment_id: str) -> str:
    basename = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    sanitized = "".join(
        character
        if character.isalnum() or character in {".", "_", "-"}
        else "_"
        for character in basename
    ).strip("._ ")
    if sanitized:
        return sanitized[:180]
    token = "".join(
        character
        if character.isalnum() or character in {"_", "-"}
        else "_"
        for character in attachment_id
    ).strip("_") or "attachment"
    return f"gmail-attachment-{token}"[:180]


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
    _align_actions(service, principal)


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
        else LLMClient(MockLLMProvider("Mock EVA API workflow response"))
    )

    logger.info(
        "Creating EVA API LangGraph workflow with llm_provider=%s",
        os.getenv("LLM_PROVIDER", "mock"),
    )
    return EVAPurchasingNeedWorkflow(
        graph_retriever=GraphRetriever(Neo4jGraphRepository(neo4j_client)),
        llm_client=llm_client,
    )


def get_optional_need_analysis_workflow() -> EVAPurchasingNeedWorkflow | None:
    """Return the workflow only when LangGraph mode is enabled."""

    if not _use_langgraph_workflow():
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
        else LLMClient(MockLLMProvider("Mock EVA API specification workflow response"))
    )

    logger.info(
        "Creating EVA API specification workflow with llm_provider=%s",
        os.getenv("LLM_PROVIDER", "mock"),
    )
    return EVASpecificationGenerationWorkflow(
        graph_retriever=GraphRetriever(Neo4jGraphRepository(neo4j_client)),
        llm_client=llm_client,
    )


def get_optional_specification_workflow() -> EVASpecificationGenerationWorkflow | None:
    """Return the specification workflow only when its flag is enabled."""

    if not _use_specification_workflow():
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
            MockLLMProvider("Mock EVA API supplier comparison workflow response")
        )
    )

    logger.info(
        "Creating EVA API supplier comparison workflow with llm_provider=%s",
        os.getenv("LLM_PROVIDER", "mock"),
    )
    return EVASupplierComparisonWorkflow(
        graph_retriever=GraphRetriever(Neo4jGraphRepository(neo4j_client)),
        llm_client=llm_client,
    )


def get_optional_supplier_comparison_workflow() -> EVASupplierComparisonWorkflow | None:
    """Return the supplier comparison workflow only when its flag is enabled."""

    if not _use_supplier_comparison_workflow():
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
        else LLMClient(MockLLMProvider("Mock EVA API recommendation workflow response"))
    )

    logger.info(
        "Creating EVA API recommendation workflow with llm_provider=%s",
        os.getenv("LLM_PROVIDER", "mock"),
    )
    return EVARecommendationWorkflow(
        graph_retriever=GraphRetriever(Neo4jGraphRepository(neo4j_client)),
        llm_client=llm_client,
    )


def get_optional_recommendation_workflow() -> EVARecommendationWorkflow | None:
    """Return the recommendation workflow only when its flag is enabled."""

    if not _use_recommendation_workflow():
        return None
    return get_recommendation_workflow()


@lru_cache(maxsize=1)
def get_eva_orchestrator() -> EVAOrchestrator:
    """Build the unified EVA LangGraph orchestrator."""

    return EVAOrchestrator(
        need_analysis_workflow=get_need_analysis_workflow(),
        specification_workflow=get_specification_workflow(),
        supplier_comparison_workflow=get_supplier_comparison_workflow(),
        recommendation_workflow=get_recommendation_workflow(),
        validation_service=get_validation_service(),
        history_repository=get_orchestration_history_repository(),
    )


@router.post(
    "/eva/analyze-need",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def analyze_need(
    request: EVATextRequest,
    service: EVAService = Depends(get_eva_service),
    workflow: EVAPurchasingNeedWorkflow | None = Depends(
        get_optional_need_analysis_workflow
    ),
) -> EVAAPIResponse:
    """Analyze a purchasing need."""

    if _use_langgraph_workflow():
        logger.info("Using LangGraph workflow for /eva/analyze-need")
        if workflow is None:
            raise HTTPException(
                status_code=500,
                detail="LangGraph workflow is enabled but could not be initialized.",
            )
        return _call_service(workflow.analyze_purchasing_need, request.text)
    return _call_service(service.analyze_purchasing_need, request.text)


@router.post(
    "/eva/generate-specification",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def generate_specification(
    request: EVATextRequest,
    service: EVAService = Depends(get_eva_service),
    workflow: EVASpecificationGenerationWorkflow | None = Depends(
        get_optional_specification_workflow
    ),
) -> EVAAPIResponse:
    """Generate a specification draft response."""

    if _use_specification_workflow():
        logger.info("Using LangGraph workflow for /eva/generate-specification")
        if workflow is None:
            raise HTTPException(
                status_code=500,
                detail=(
                    "LangGraph specification workflow is enabled but could not be "
                    "initialized."
                ),
            )
        return _call_service(workflow.generate_specification_draft, request.text)
    return _call_service(service.generate_specification_draft, request.text)


@router.post(
    "/eva/compare-suppliers",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def compare_suppliers(
    request: EVATextRequest,
    service: EVAService = Depends(get_eva_service),
    workflow: EVASupplierComparisonWorkflow | None = Depends(
        get_optional_supplier_comparison_workflow
    ),
) -> EVAAPIResponse:
    """Compare suppliers for a tender or need."""

    if _use_supplier_comparison_workflow():
        logger.info("Using LangGraph workflow for /eva/compare-suppliers")
        if workflow is None:
            raise HTTPException(
                status_code=500,
                detail=(
                    "LangGraph supplier comparison workflow is enabled but could not "
                    "be initialized."
                ),
            )
        return _call_service(workflow.compare_suppliers, request.text)
    return _call_service(service.compare_suppliers, request.text)


@router.post(
    "/eva/generate-recommendation",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def generate_recommendation(
    request: EVATextRequest,
    service: EVAService = Depends(get_eva_service),
    workflow: EVARecommendationWorkflow | None = Depends(
        get_optional_recommendation_workflow
    ),
) -> EVAAPIResponse:
    """Generate a recommendation support response."""

    if _use_recommendation_workflow():
        logger.info("Using LangGraph workflow for /eva/generate-recommendation")
        if workflow is None:
            raise HTTPException(
                status_code=500,
                detail=(
                    "LangGraph recommendation workflow is enabled but could not "
                    "be initialized."
                ),
            )
        return _call_service(workflow.generate_recommendation, request.text)
    return _call_service(service.generate_recommendation, request.text)


@router.post(
    "/eva/run",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def run_eva(
    request: EVARunRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    orchestrator: EVAOrchestrator = Depends(get_eva_orchestrator),
) -> EVAAPIResponse:
    """Run EVA through the unified workflow orchestrator."""

    return _call_service(
        lambda text: orchestrator.run(
            OrchestrationRequest(
                text=text,
                operation=request.operation,
                require_validation=request.require_validation,
                validation_type=request.validation_type,
                requested_by=principal.actor_id,
                metadata={"requested_by_user_id": principal.user_id},
            )
        ),
        request.text,
    )


@router.post(
    "/eva/workflows",
    response_model=EVAAPIResponse,
    dependencies=[ALIGN_ACTIONS],
)
def start_central_eva_workflow(
    request: EVACentralWorkflowStartRequest,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.WORKFLOW_START)
    ),
    orchestrator: CentralEVAOrchestrator = Depends(get_central_eva_orchestrator),
) -> EVAAPIResponse:
    """Start the central shared-state EVA workflow."""

    _refuse_tender_of_others([request.tender_reference], principal, facts)
    try:
        state = orchestrator.start(
            procurement_project_id=request.procurement_project_id,
            tender_reference=request.tender_reference,
            metadata={
                **request.metadata,
                "started_by": principal.actor_id,
                "started_by_user_id": principal.user_id,
            },
            run_until_checkpoint=request.run_until_checkpoint,
        )
    except EVAWorkflowStageError as exc:
        raise _workflow_stage_failed(exc) from exc
    return EVAAPIResponse(status="ok", data=eva_workflow_state_to_dict(state))


@router.get("/eva/workflows", response_model=EVAAPIResponse)
def list_central_eva_workflows(
    status: EVAWorkflowStatus | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repository: SQLiteEVAWorkflowRepository = Depends(get_eva_workflow_repository),
) -> EVAAPIResponse:
    """List the central workflows, for example the interrupted ones."""

    states = repository.list_states(
        limit=limit, offset=offset, status=status.value if status else None
    )
    return EVAAPIResponse(
        status="ok", data={"workflows": [eva_workflow_state_to_dict(state) for state in states]}
    )


@router.get("/eva/workflows/{workflow_id}", response_model=EVAAPIResponse)
def get_central_eva_workflow(
    workflow_id: str,
    orchestrator: CentralEVAOrchestrator = Depends(get_central_eva_orchestrator),
) -> EVAAPIResponse:
    """Return current central workflow shared state."""

    try:
        state = orchestrator.get_state(workflow_id)
    except EVAWorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail="EVA workflow not found.") from exc
    return EVAAPIResponse(status="ok", data=eva_workflow_state_to_dict(state))


@router.post(
    "/eva/workflows/{workflow_id}/resume",
    response_model=EVAAPIResponse,
    dependencies=[ALIGN_ACTIONS],
)
def resume_central_eva_workflow(
    workflow_id: str,
    request: EVACentralWorkflowResumeRequest,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.WORKFLOW_RESUME)
    ),
    orchestrator: CentralEVAOrchestrator = Depends(get_central_eva_orchestrator),
) -> EVAAPIResponse:
    """Resume the central workflow after a human/configuration checkpoint."""

    updates = dict(request.updates or {})
    if updates and Permission.WORKFLOW_START.value not in principal.permissions:
        raise HTTPException(status_code=403, detail="Insufficient permission.")
    if isinstance(updates.get("metadata"), dict):
        # The author of the workflow is recorded once, when it starts.
        updates["metadata"] = {
            key: value
            for key, value in updates["metadata"].items()
            if key not in {"started_by", "started_by_user_id", "requested_by"}
        }
    if updates:
        try:
            current = orchestrator.get_state(workflow_id).tender_reference
        except EVAWorkflowNotFoundError as exc:
            raise HTTPException(status_code=404, detail="EVA workflow not found.") from exc
        _refuse_tender_of_others(
            [current, str(updates.get("tender_reference") or "")], principal, facts
        )
    human_action = dict(request.human_action or {})
    if human_action:
        human_action["performed_by"] = principal.actor_id
        human_action["performed_by_user_id"] = principal.user_id
    try:
        state = orchestrator.resume(
            workflow_id,
            updates=updates,
            human_action=human_action or None,
        )
    except EVAWorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail="EVA workflow not found.") from exc
    except EVAWorkflowBusyError as exc:
        raise HTTPException(status_code=409, detail="The workflow is already running.") from exc
    except EVAWorkflowStageError as exc:
        raise _workflow_stage_failed(exc) from exc
    return EVAAPIResponse(status="ok", data=eva_workflow_state_to_dict(state))


def _workflow_stage_failed(exc: EVAWorkflowStageError) -> HTTPException:
    logger.exception("Workflow %s failed at %s", exc.workflow_id, exc.stage.value)
    return HTTPException(
        status_code=500,
        detail=f"Workflow {exc.workflow_id} stopped at {exc.stage.value}. It can be resumed.",
    )


@router.get("/eva/workflows/{workflow_id}/events", response_model=EVAAPIResponse)
def get_central_eva_workflow_events(
    workflow_id: str,
    orchestrator: CentralEVAOrchestrator = Depends(get_central_eva_orchestrator),
) -> EVAAPIResponse:
    """Return ordered central workflow agent execution events."""

    try:
        events = orchestrator.get_events(workflow_id)
    except EVAWorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail="EVA workflow not found.") from exc
    return EVAAPIResponse(
        status="ok",
        data={
            "workflow_id": workflow_id,
            "events": [eva_workflow_event_to_dict(event) for event in events],
        },
    )


@router.post(
    "/procurement/sessions",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def create_procurement_session(
    request: ProcurementSessionCreate,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Create a persistent backend procurement discovery session."""

    try:
        result = service.create_session(
            request.model_copy(
                update={"user_id": principal.user_id, "created_by": principal.actor_id}
            )
        )
    except TenderReferenceUnavailableError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.get("/procurement/sessions", response_model=EVAAPIResponse)
def list_procurement_sessions(
    user_id: str | None = Query(default=None),
    limit: int = Query(default=50),
    offset: int = Query(default=0),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """List backend procurement sessions."""

    _validate_pagination(limit, offset)
    sessions = service.list_sessions(user_id=user_id, limit=limit, offset=offset)
    return EVAAPIResponse(
        status="ok",
        data={
            "sessions": [procurement_session_to_dict(session) for session in sessions],
            "pagination": _pagination(
                limit, offset, len(sessions), service.count_sessions(user_id=user_id)
            ),
        },
    )


@router.get(
    "/procurement/drafts",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def list_procurement_drafts(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """List the signed-in user's own interviews that can be resumed."""

    drafts = service.list_drafts(principal.user_id)
    return EVAAPIResponse(
        status="ok", data={"drafts": [draft.model_dump(mode="json") for draft in drafts]}
    )


@router.patch(
    "/procurement/sessions/{session_id}/answers/batch",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def save_procurement_session_answers(
    session_id: str,
    request: ProcurementAnswersUpdate,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Save several answers at once using optimistic revision control."""

    try:
        result = service.save_answers(session_id, _as_actor(request, principal))
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    except ProcurementRevisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_procurement_revision",
                "current_revision": exc.current_revision,
                "submitted_revision": exc.submitted_revision,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.get("/procurement/sessions/{session_id}", response_model=EVAAPIResponse)
def get_procurement_session(
    session_id: str,
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Retrieve the current backend procurement session state."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    return EVAAPIResponse(status="ok", data=procurement_session_to_dict(session))


@router.get("/procurement/sessions/{session_id}/remarks", response_model=EVAAPIResponse)
def get_requirement_remarks(
    session_id: str,
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Name the vague, missing or contradictory points of the answers. Nothing is changed."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    remarks = check_requirements(session.answered_questions)
    return EVAAPIResponse(
        status="ok", data={"remarks": [item.model_dump(mode="json") for item in remarks]}
    )


@router.get(
    "/procurement/sessions/{session_id}/approved-dossiers",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def list_similar_approved_dossiers(
    session_id: str,
    search: str | None = Query(default=None, max_length=200),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    approved: SQLiteApprovedDossierRepository = Depends(get_approved_dossier_repository),
) -> EVAAPIResponse:
    """Propose approved dossiers whose answers can be read, then taken again one by one."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    found = similar_dossiers(
        session.answered_questions, approved.list(), session_id=session_id, search=search
    )
    return EVAAPIResponse(status="ok", data={"dossiers": found})


@router.patch(
    "/procurement/sessions/{session_id}/answers",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def update_procurement_session_answer(
    session_id: str,
    request: ProcurementAnswerUpdate,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Submit or edit an answer using optimistic revision control."""

    try:
        result = service.submit_answer(session_id, _as_actor(request, principal))
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    except ProcurementRevisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_procurement_revision",
                "current_revision": exc.current_revision,
                "submitted_revision": exc.submitted_revision,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.post(
    "/procurement/sessions/{session_id}/skip",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def skip_procurement_session_question(
    session_id: str,
    request: ProcurementSkipRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Skip an optional procurement discovery question."""

    try:
        result = service.skip_question(session_id, _as_actor(request, principal))
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    except ProcurementRevisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_procurement_revision",
                "current_revision": exc.current_revision,
                "submitted_revision": exc.submitted_revision,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.post(
    "/procurement/sessions/{session_id}/review",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def review_procurement_session(
    session_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Run the backend procurement quality review workflow."""

    try:
        result = service.review_session(session_id, user_id=principal.actor_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.post(
    "/procurement/sessions/{session_id}/confirm-checkpoint",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def confirm_procurement_checkpoint(
    session_id: str,
    request: ProcurementCheckpointConfirmation,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Confirm a backend-managed human validation checkpoint."""

    try:
        result = service.confirm_checkpoint(
            session_id,
            request.model_copy(update={"confirmed_by": principal.actor_id}),
        )
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    except ProcurementRevisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_procurement_revision",
                "current_revision": exc.current_revision,
                "submitted_revision": exc.submitted_revision,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.post(
    "/procurement/sessions/{session_id}/generate",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def generate_procurement_session_specification(
    session_id: str,
    request: ProcurementRetryRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Generate a backend-owned specification only when the generation gate passes."""

    try:
        result = service.generate_specification(session_id, _as_actor(request, principal))
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    except ProcurementRevisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_procurement_revision",
                "current_revision": exc.current_revision,
                "submitted_revision": exc.submitted_revision,
            },
        ) from exc
    return EVAAPIResponse(status="ok", data=procurement_generation_result_to_dict(result))


@router.post(
    "/procurement/sessions/{session_id}/retry",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def retry_procurement_session(
    session_id: str,
    request: ProcurementRetryRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Retry backend procurement review operations from the last valid state."""

    try:
        result = service.retry(session_id, _as_actor(request, principal))
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    except ProcurementRevisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_procurement_revision",
                "current_revision": exc.current_revision,
                "submitted_revision": exc.submitted_revision,
            },
        ) from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.get("/procurement/sessions/{session_id}/timeline", response_model=EVAAPIResponse)
def get_procurement_session_timeline(
    session_id: str,
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Retrieve the immutable procurement session audit timeline."""

    try:
        timeline = service.timeline(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    return EVAAPIResponse(status="ok", data=procurement_timeline_to_dict(timeline))


@router.post(
    "/procurement/sessions/{session_id}/ai/generate-specification",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def generate_procurement_session_ai_specification(
    session_id: str,
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Generate an evidence-aware multi-pass specification draft."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    try:
        specification = ai_brain.generate_specification(session)
    except AIGenerationBlockedError as exc:
        return _generation_blocked(exc)
    return EVAAPIResponse(
        status="ok",
        data={
            "generation_allowed": True,
            **multi_pass_specification_to_dict(specification),
        },
    )


@router.post(
    "/procurement/sessions/{session_id}/ai/generations",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
        ALIGN_ACTIONS,
    ],
)
def start_procurement_session_ai_generation_job(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: ProcurementSession = Depends(require_session_owner),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Start writing a new version in the background."""

    try:
        job = ai_brain.start_generation_job(session, actor=principal.actor_id)
    except AIGenerationBlockedError as exc:
        return _generation_blocked(exc)
    return EVAAPIResponse(status="ok", data=ai_generation_job_to_dict(job))


@router.get(
    "/procurement/sessions/{session_id}/ai/generations",
    response_model=EVAAPIResponse,
)
def get_latest_procurement_session_ai_generation_job(
    session_id: str,
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Return the latest generation job, so that a reloaded page can follow it."""

    job = repository.latest_job(session_id)
    return EVAAPIResponse(
        status="ok", data={"job": ai_generation_job_to_dict(job) if job else None}
    )


@router.get(
    "/procurement/sessions/{session_id}/ai/generations/{job_id}",
    response_model=EVAAPIResponse,
)
def get_procurement_session_ai_generation_job(
    session_id: str,
    job_id: str,
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Retrieve AI generation job progress."""

    job = _generation_job_of_session(repository, session_id, job_id)
    return EVAAPIResponse(status="ok", data=ai_generation_job_to_dict(job))


@router.post(
    "/procurement/sessions/{session_id}/ai/generations/{job_id}/cancel",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def cancel_procurement_session_ai_generation_job(
    session_id: str,
    job_id: str,
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Cancel a generation job. The section being written is dropped."""

    _generation_job_of_session(repository, session_id, job_id)
    try:
        job = ai_brain.cancel_generation_job(job_id)
    except AIGenerationInvalidStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=ai_generation_job_to_dict(job))


@router.post(
    "/procurement/sessions/{session_id}/ai/generations/{job_id}/retry",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def retry_procurement_session_ai_generation_job(
    session_id: str,
    job_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: ProcurementSession = Depends(require_session_owner),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Continue a failed, cancelled or interrupted generation job."""

    _generation_job_of_session(repository, session_id, job_id)
    try:
        job = ai_brain.retry_generation_job(session, job_id, actor=principal.actor_id)
    except AIGenerationBlockedError as exc:
        return _generation_blocked(exc)
    except AIGenerationInvalidStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=ai_generation_job_to_dict(job))


@router.post(
    "/procurement/sessions/{session_id}/ai/generations/{job_id}/resume",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def resume_procurement_session_ai_generation_job(
    session_id: str,
    job_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: ProcurementSession = Depends(require_session_owner),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Same as retry: finished sections are kept."""

    _generation_job_of_session(repository, session_id, job_id)
    try:
        job = ai_brain.resume_generation_job(session, job_id, actor=principal.actor_id)
    except AIGenerationBlockedError as exc:
        return _generation_blocked(exc)
    except AIGenerationInvalidStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=ai_generation_job_to_dict(job))


@router.get(
    "/procurement/sessions/{session_id}/ai/specifications",
    response_model=EVAAPIResponse,
)
def list_procurement_session_ai_specifications(
    session_id: str,
    include_text: bool = Query(default=True),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """List persisted AI specification versions for a session."""

    try:
        service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    runs = repository.list_runs(session_id)
    return EVAAPIResponse(
        status="ok",
        data={
            "specifications": [
                ai_specification_run_to_dict(run)
                if include_text
                else ai_specification_run_summary(run)
                for run in runs
            ]
        },
    )


@router.get(
    "/procurement/sessions/{session_id}/ai/specifications/{generation_id}",
    response_model=EVAAPIResponse,
)
def get_procurement_session_ai_specification(
    session_id: str,
    generation_id: str,
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Retrieve a persisted AI specification generation by ID."""

    run = repository.get_run(generation_id)
    if run is None or run.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Specification not found: {generation_id}")
    return EVAAPIResponse(status="ok", data=ai_specification_run_to_dict(run))


@router.post(
    "/procurement/sessions/{session_id}/ai/specifications/{generation_id}/revisions",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
        ALIGN_ACTIONS,
    ],
)
def revise_procurement_session_ai_specification(
    session_id: str,
    generation_id: str,
    request: SpecificationRevisionPayload,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Keep, correct or remove passages. The result is a new version."""

    run = repository.get_run(generation_id)
    if run is None or run.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Specification not found: {generation_id}")
    try:
        revised = ai_brain.revise_specification(
            run, request.changes, actor=principal.actor_id
        )
    except SpecificationVersionConflictError as exc:
        raise HTTPException(
            status_code=409, detail="A newer version of this specification exists."
        ) from exc
    except AIGenerationInvalidStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=ai_specification_run_to_dict(revised))


@router.post(
    "/procurement/sessions/{session_id}/ai/specifications/{generation_id}/submit",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.VALIDATION_REQUEST)),
        ALIGN_ACTIONS,
    ],
)
def submit_procurement_session_ai_specification(
    session_id: str,
    generation_id: str,
    session: ProcurementSession = Depends(require_session_owner),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Ask any validator to decide on this exact version, which is then frozen."""

    run = repository.get_run(generation_id)
    if run is None or run.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Specification not found: {generation_id}")
    now = datetime.now(UTC).isoformat()
    request = ValidationRecord(
        validation_id=str(uuid.uuid4()),
        request=ValidationRequest(
            target_id=generation_id,
            validation_type=SPECIFICATION_VALIDATION,
            requested_by=principal.actor_id,
            summary=run.specification.title if run.specification else "",
            metadata={
                "requested_by_user_id": principal.user_id,
                "requested_by_name": principal.username or principal.actor_id,
                "session_id": session.session_id,
                "tender_reference": run.tender_reference,
                "version_number": run.version_number,
            },
        ),
        status=ValidationStatus.PENDING,
        created_at=now,
        updated_at=now,
    )
    try:
        submitted = repository.submit_run(
            run, request, submitted_by=principal.username or principal.actor_id
        )
    except SpecificationNotReadyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=ai_specification_run_to_dict(submitted))


@router.post(
    "/procurement/sessions/{session_id}/ai/specifications/{generation_id}/approve",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.VALIDATION_DECIDE)),
        ALIGN_ACTIONS,
    ],
)
def approve_procurement_session_ai_specification(
    session_id: str,
    generation_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    validation_service: ValidationService = Depends(get_validation_service),
) -> EVAAPIResponse:
    """Approve a submitted version. Same rules and same record as a decision."""

    run = repository.get_run(generation_id)
    if run is None or run.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Specification not found: {generation_id}")
    if run.validation_id is None:
        session = service.get_session(session_id)
        if principal.user_id == session.user_id:
            raise HTTPException(status_code=403, detail=OWN_REQUEST_DETAIL)
        raise HTTPException(
            status_code=409, detail="La validation de cette version n'a pas été demandée."
        )
    _record_decision(
        validation_service, run.validation_id, ValidationStatus.APPROVED, principal
    )
    return EVAAPIResponse(
        status="ok", data=ai_specification_run_to_dict(repository.get_run(generation_id))
    )


@router.post(
    "/procurement/sessions/{session_id}/ai/specifications/{generation_id}/sections/{section_id}/review",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE, Permission.VALIDATION_DECIDE))],
)
def review_procurement_session_ai_specification_section(
    session_id: str,
    generation_id: str,
    section_id: str,
    request: AISectionReviewPayload,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Record a section-level review decision."""

    if Permission.VALIDATION_DECIDE.value not in principal.permissions:
        require_session_owner(session_id, principal, service)
    run = repository.get_run(generation_id)
    if run is None or run.session_id != session_id or run.specification is None:
        raise HTTPException(status_code=404, detail=f"Specification not found: {generation_id}")
    if not any(section.section_id == section_id for section in run.specification.sections):
        raise HTTPException(status_code=404, detail=f"Section not found: {section_id}")
    try:
        decision = SectionReviewDecision(request.decision)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid section review decision.") from exc
    record = ai_brain.record_section_review(
        generation_id=generation_id,
        section_id=section_id,
        reviewer_id=principal.actor_id,
        decision=decision,
        comments=request.comments,
        specification_version=run.version_number,
    )
    return EVAAPIResponse(status="ok", data=ai_section_review_to_dict(record))


@router.get(
    "/procurement/sessions/{session_id}/ai/specifications/{generation_id}/section-reviews",
    response_model=EVAAPIResponse,
)
def list_procurement_session_ai_specification_section_reviews(
    session_id: str,
    generation_id: str,
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """List section-level review decisions for a specification."""

    run = repository.get_run(generation_id)
    if run is None or run.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Specification not found: {generation_id}")
    reviews = repository.list_section_reviews(generation_id)
    return EVAAPIResponse(
        status="ok",
        data={"section_reviews": [ai_section_review_to_dict(review) for review in reviews]},
    )


@router.get(
    "/procurement/sessions/{session_id}/ai/quality-dashboard",
    response_model=EVAAPIResponse,
)
def get_procurement_session_ai_quality_dashboard(
    session_id: str,
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Return AI quality scores for the current procurement session memory."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    dashboard = ai_brain.build_quality_dashboard(session)
    return EVAAPIResponse(status="ok", data=quality_dashboard_to_dict(dashboard))


@router.get("/procurement/sessions/{session_id}/ai/explain", response_model=EVAAPIResponse)
def explain_procurement_session_ai_object(
    session_id: str,
    object_type: str = Query(..., min_length=1),
    object_id: str = Query(..., min_length=1),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Explain why an AI Brain object was generated or recommended."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    explanation = ai_brain.explain_object(
        session,
        object_type=object_type,
        object_id=object_id,
    )
    return EVAAPIResponse(status="ok", data=explanation_result_to_dict(explanation))


@router.post(
    "/procurement/sessions/{session_id}/ai/learn",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def learn_from_procurement_session(
    session_id: str,
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Persist reusable learning objects from a procurement session.

    Learning objects are stored in SQLite and never written into the Knowledge Base.
    """

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    learnings = ai_brain.learn_from_session(session)
    return EVAAPIResponse(
        status="ok",
        data={
            "learning_objects": [learning.model_dump(mode="json") for learning in learnings]
        },
    )


@router.get("/procurement/enterprise/report", response_model=EVAAPIResponse)
def get_procurement_enterprise_report(
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Return an aggregate enterprise procurement AI report."""

    sessions = service.list_sessions(limit=1000, offset=0)
    report = ai_brain.enterprise_report(sessions)
    return EVAAPIResponse(status="ok", data=enterprise_report_to_dict(report))


@router.get("/procurement/enterprise/metrics", response_model=EVAAPIResponse)
def get_procurement_enterprise_ai_metrics(
    session_id: str | None = Query(default=None),
    agent_name: str | None = Query(default=None),
    provider: str | None = Query(default=None),
    model: str | None = Query(default=None),
    fallback_used: bool | None = Query(default=None),
    status: str | None = Query(default=None),
    start_at: str | None = Query(default=None),
    end_at: str | None = Query(default=None),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Return persistent AI Brain execution metrics."""

    metrics = repository.list_metrics(
        session_id=session_id,
        agent_name=agent_name,
        provider=provider,
        model=model,
        fallback_used=fallback_used,
        status=status,
        start_at=start_at,
        end_at=end_at,
    )
    if not metrics and not any([session_id, agent_name, provider, model, fallback_used, status, start_at, end_at]):
        metrics = [metric.model_dump(mode="json") for metric in ai_brain.metrics]
    return EVAAPIResponse(
        status="ok",
        data={"metrics": metrics},
    )


@router.get("/procurement/learning-objects", response_model=EVAAPIResponse)
def list_procurement_learning_objects(
    session_id: str | None = Query(default=None),
    repository: SQLiteProcurementLearningRepository = Depends(
        get_procurement_learning_repository
    ),
) -> EVAAPIResponse:
    """List governed procurement learning objects."""

    return EVAAPIResponse(
        status="ok",
        data={
            "learning_objects": [
                learning.model_dump(mode="json")
                for learning in repository.list(session_id=session_id)
            ]
        },
    )


@router.get("/procurement/learning-objects/{learning_id}", response_model=EVAAPIResponse)
def get_procurement_learning_object(
    learning_id: str,
    repository: SQLiteProcurementLearningRepository = Depends(
        get_procurement_learning_repository
    ),
) -> EVAAPIResponse:
    """Retrieve one governed learning object."""

    learning = repository.get(learning_id)
    if learning is None:
        raise HTTPException(status_code=404, detail=f"Learning object not found: {learning_id}")
    return EVAAPIResponse(status="ok", data=learning.model_dump(mode="json"))


@router.post(
    "/procurement/learning-objects/{learning_id}/approve",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.VALIDATION_DECIDE))],
)
def approve_procurement_learning_object(
    learning_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    repository: SQLiteProcurementLearningRepository = Depends(
        get_procurement_learning_repository
    ),
) -> EVAAPIResponse:
    """Approve a learning object for future retrieval enrichment."""

    learning = repository.update_governance(
        learning_id,
        status="approved",
        approved_by=principal.actor_id,
        approved_at=datetime.now(UTC).isoformat(),
        rejection_reason=None,
        allowed_for_retrieval=True,
    )
    if learning is None:
        raise HTTPException(status_code=404, detail=f"Learning object not found: {learning_id}")
    return EVAAPIResponse(status="ok", data=learning.model_dump(mode="json"))


@router.post(
    "/procurement/learning-objects/{learning_id}/reject",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.VALIDATION_DECIDE))],
)
def reject_procurement_learning_object(
    learning_id: str,
    request: LearningRejectionPayload,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    repository: SQLiteProcurementLearningRepository = Depends(
        get_procurement_learning_repository
    ),
) -> EVAAPIResponse:
    """Reject a learning object so it is not eligible for retrieval."""

    learning = repository.update_governance(
        learning_id,
        status="rejected",
        approved_by=principal.actor_id,
        approved_at=None,
        rejection_reason=request.rejection_reason,
        allowed_for_retrieval=False,
    )
    if learning is None:
        raise HTTPException(status_code=404, detail=f"Learning object not found: {learning_id}")
    return EVAAPIResponse(status="ok", data=learning.model_dump(mode="json"))


@router.post(
    "/procurement/learning-objects/{learning_id}/archive",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.VALIDATION_DECIDE))],
)
def archive_procurement_learning_object(
    learning_id: str,
    repository: SQLiteProcurementLearningRepository = Depends(
        get_procurement_learning_repository
    ),
) -> EVAAPIResponse:
    """Archive a learning object."""

    learning = repository.update_governance(
        learning_id,
        status="archived",
        allowed_for_retrieval=False,
    )
    if learning is None:
        raise HTTPException(status_code=404, detail=f"Learning object not found: {learning_id}")
    return EVAAPIResponse(status="ok", data=learning.model_dump(mode="json"))


@router.get(
    "/integrations/gmail/oauth/authorize",
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def authorize_gmail_oauth(
    service: GmailOAuthService = Depends(get_gmail_oauth_service),
) -> RedirectResponse:
    """Redirect the user to Google's Gmail OAuth authorization URL."""

    try:
        authorization_url, _state = service.authorization_url()
    except GmailOAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RedirectResponse(authorization_url, status_code=302)


@router.get(
    "/integrations/gmail/oauth/callback",
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def gmail_oauth_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    service: GmailOAuthService = Depends(get_gmail_oauth_service),
) -> RedirectResponse:
    """Store the agreement given to Google, then go back to the connections page."""

    # Google sends no code when the person refuses.
    outcome = "refused"
    if code and state:
        try:
            service.handle_callback(code, state)
            outcome = "connected"
        except GmailOAuthError as exc:
            logger.warning("Gmail OAuth callback failed: %s", exc)
            outcome = "failed"
    return RedirectResponse(
        f"{_workspace_origin(request)}/admin/connections?gmail={outcome}", status_code=303
    )


def _workspace_origin(request: Request) -> str:
    """Return the address of the screens: the allowed one on the host in use."""

    origins = allowed_origins()
    same_host = (item for item in origins if urlsplit(item).hostname == request.url.hostname)
    return next(same_host, origins[0] if origins else "").rstrip("/")


@router.get(
    "/integrations/gmail/inbox",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def get_gmail_inbox(
    limit: int = Query(default=10, ge=1, le=100),
    query: str | None = Query(default=None),
    service: GmailMailboxService = Depends(get_gmail_mailbox_service),
) -> EVAAPIResponse:
    """Return recent Gmail inbox message metadata."""

    try:
        try:
            result = service.get_inbox(limit=limit, query=query)
        except TypeError:
            if query:
                raise
            result = service.get_inbox(limit=limit)
    except GmailMailboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=gmail_inbox_result_to_dict(result))


@router.post("/integrations/gmail/watch", response_model=EVAAPIResponse)
def register_gmail_watch(
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: GmailWatchService = Depends(get_gmail_watch_service),
) -> EVAAPIResponse:
    """Register Gmail users.watch for automatic Pub/Sub triggering."""

    try:
        state = service.register_watch()
    except (GmailWatchConfigurationError, GmailWatchError, GmailMailboxError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=gmail_watch_state_to_dict(state))


@router.post("/integrations/gmail/watch/renew", response_model=EVAAPIResponse)
def renew_gmail_watch(
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: GmailWatchService = Depends(get_gmail_watch_service),
) -> EVAAPIResponse:
    """Renew the Gmail watch when it is missing or close to expiration."""

    try:
        state = service.renew_watch_if_needed()
    except (GmailWatchConfigurationError, GmailWatchError, GmailMailboxError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=gmail_watch_state_to_dict(state))


@public_router.post("/integrations/gmail/pubsub/notifications", response_model=EVAAPIResponse)
async def receive_gmail_pubsub_notification(
    request: Request,
    background_tasks: BackgroundTasks,
    service: GmailWatchService = Depends(get_gmail_watch_service),
    oidc_service: GmailPubSubOIDCService = Depends(get_gmail_pubsub_oidc_service),
) -> EVAAPIResponse:
    """Receive Gmail Pub/Sub push notifications and trigger processing."""

    try:
        oidc_service.verify_authorization_header(request.headers.get("Authorization"))
        payload = await request.json()
        if not isinstance(payload, dict):
            raise GmailWatchError("Pub/Sub notification payload must be a JSON object.")
        notification = service.receive_pubsub_notification(payload)
    except (GmailWatchConfigurationError, GmailWatchError, JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if notification.status != "duplicate":
        background_tasks.add_task(service.process_notification, notification.notification_id)
    return EVAAPIResponse(status="ok", data=gmail_pubsub_notification_to_dict(notification))


@router.get("/integrations/gmail/pubsub/status", response_model=EVAAPIResponse)
def get_gmail_pubsub_status(
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: GmailWatchService = Depends(get_gmail_watch_service),
) -> EVAAPIResponse:
    """Return safe Gmail Pub/Sub/watch operational status."""

    try:
        return EVAAPIResponse(status="ok", data=service.operational_status())
    except (GmailWatchConfigurationError, GmailWatchError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/integrations/gmail/inbox-processing-runs", response_model=EVAAPIResponse)
def create_gmail_inbox_processing_run(
    request: GmailInboxProcessingRunRequest,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: GmailInboxProcessingService = Depends(get_gmail_inbox_processing_service),
) -> EVAAPIResponse:
    """Manually trigger deterministic Gmail inbox processing."""

    try:
        run = service.process(
            GmailInboxProcessingRequest(
                message_ids=request.message_ids,
                query=request.query,
                max_messages=request.max_messages,
                tender_reference=request.tender_reference,
                dry_run=request.dry_run,
                force_reprocess=request.force_reprocess,
            )
        )
    except (GmailInboxProcessingConfigurationError, GmailMailboxError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=gmail_inbox_processing_run_to_dict(run))


@router.get(
    "/integrations/gmail/inbox-processing-runs",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def list_gmail_inbox_processing_runs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    processing_status: str | None = Query(default=None),
    tender_reference: str | None = Query(default=None),
    repository: SQLiteGmailInboxProcessingRepository = Depends(
        get_gmail_inbox_processing_repository
    ),
) -> EVAAPIResponse:
    """List persisted Gmail inbox processing runs."""

    if (
        processing_status is not None
        and processing_status not in GMAIL_INBOX_PROCESSING_RUN_STATUSES
    ):
        raise HTTPException(status_code=400, detail="Invalid Gmail inbox processing status filter.")
    runs = repository.list_runs(
        limit=limit,
        offset=offset,
        processing_status=processing_status,
        tender_reference=tender_reference,
    )
    total = repository.count_runs(
        processing_status=processing_status,
        tender_reference=tender_reference,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "runs": [gmail_inbox_processing_run_to_dict(run) for run in runs],
            "pagination": _pagination(limit, offset, len(runs), total),
        },
    )


@router.get(
    "/integrations/gmail/inbox-processing-runs/{processing_run_id}",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def get_gmail_inbox_processing_run(
    processing_run_id: str,
    repository: SQLiteGmailInboxProcessingRepository = Depends(
        get_gmail_inbox_processing_repository
    ),
) -> EVAAPIResponse:
    """Return one Gmail inbox processing run."""

    run = repository.get_run(processing_run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Gmail inbox processing run not found.")
    return EVAAPIResponse(status="ok", data=gmail_inbox_processing_run_to_dict(run))


@router.get(
    "/integrations/gmail/messages/{message_id}/processing-history",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def get_gmail_message_processing_history(
    message_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repository: SQLiteGmailInboxProcessingRepository = Depends(
        get_gmail_inbox_processing_repository
    ),
) -> EVAAPIResponse:
    """Return persisted processing history for one Gmail message."""

    messages = repository.list_messages_by_message_id(
        message_id,
        limit=limit,
        offset=offset,
    )
    total = repository.count_messages_by_message_id(message_id)
    if not messages and total == 0:
        raise HTTPException(status_code=404, detail="Gmail message processing history not found.")
    return EVAAPIResponse(
        status="ok",
        data={
            "message_id": message_id,
            "history": [
                {
                    **gmail_inbox_processing_message_to_dict(message),
                    "stages": [
                        gmail_inbox_processing_stage_to_dict(stage)
                        for stage in repository.list_stages_for_message(
                            message.processing_message_id
                        )
                    ],
                }
                for message in messages
            ],
            "pagination": _pagination(limit, offset, len(messages), total),
        },
    )


@router.post(
    "/integrations/gmail/messages/{message_id}/supplier-response/extract",
    response_model=EVAAPIResponse,
)
def extract_gmail_supplier_response(
    message_id: str,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_EVALUATE)
    ),
    mailbox_service: GmailMailboxService = Depends(get_gmail_mailbox_service),
    classifier: SupplierEmailClassifier = Depends(get_supplier_email_classifier),
    document_extractor: GmailDocumentExtractionService = Depends(
        get_gmail_document_extraction_service
    ),
    response_extractor: GmailSupplierResponseExtractionService = Depends(
        get_gmail_supplier_response_extraction_service
    ),
    repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
) -> EVAAPIResponse:
    """Extract and persist one deterministic Gmail supplier response."""

    try:
        message = mailbox_service.get_full_message(message_id)
        classification = classifier.classify(message)
        attachment_extractions = []
        if (
            classification.is_supplier_email
            and classification.confidence
            >= response_extractor.config.supplier_confidence_threshold
        ):
            processed_count = 0
            for attachment in message.attachments:
                if processed_count >= response_extractor.config.max_attachments_per_response:
                    break
                if not attachment.attachment_id:
                    continue
                processed_count += 1
                try:
                    download = mailbox_service.download_attachment(
                        message.message_id,
                        attachment.attachment_id,
                    )
                    attachment_extractions.append(document_extractor.extract(download))
                except (GmailMailboxError, GmailDocumentExtractionError):
                    attachment_extractions.append(
                        GmailDocumentExtractionResult(
                            message_id=message.message_id,
                            attachment_id=attachment.attachment_id,
                            filename=_safe_gmail_response_source_filename(
                                attachment.filename,
                                attachment.attachment_id,
                            ),
                            mime_type=attachment.mime_type or "application/octet-stream",
                            detected_document_type="unsupported",
                            extracted_text="",
                            warnings=["Attachment could not be processed safely and was skipped."],
                            extraction_status="failed",
                        )
                    )
        result = response_extractor.build_response(
            message,
            classification,
            attachment_extractions,
        )
        if result.extraction_status != "rejected_non_supplier":
            result = repository.save_response(result)
    except GmailMailboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_response_extraction_to_dict(result),
    )


@router.get("/integrations/gmail/supplier-responses", response_model=EVAAPIResponse)
def list_gmail_supplier_responses(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    supplier_email: str | None = Query(default=None),
    tender_reference: str | None = Query(default=None),
    extraction_status: str | None = Query(default=None),
    repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
) -> EVAAPIResponse:
    """List persisted deterministic Gmail supplier responses."""

    responses = repository.list_responses(
        limit=limit,
        offset=offset,
        supplier_email=supplier_email,
        tender_reference=tender_reference,
        extraction_status=extraction_status,
    )
    total = repository.count_responses(
        supplier_email=supplier_email,
        tender_reference=tender_reference,
        extraction_status=extraction_status,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "responses": [
                gmail_supplier_response_extraction_to_dict(response)
                for response in responses
            ],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(responses),
                "total": total,
                "has_more": offset + len(responses) < total,
            },
        },
    )


@router.post(
    "/integrations/gmail/supplier-responses/{response_id}/evaluate",
    response_model=EVAAPIResponse,
)
def evaluate_gmail_supplier_response(
    response_id: str,
    request: GmailSupplierEvaluationRequest | None = None,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_EVALUATE)
    ),
    response_repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
    evaluation_service: GmailSupplierResponseEvaluationService = Depends(
        get_gmail_supplier_response_evaluation_service
    ),
    evaluation_repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
) -> EVAAPIResponse:
    """Evaluate one persisted Gmail supplier response deterministically."""

    response = response_repository.get_response(response_id)
    if response is None:
        raise HTTPException(status_code=404, detail="Gmail supplier response not found.")
    _refuse_tender_of_others([_offer_reference(response)], principal, facts)
    try:
        parameters = request.model_dump(exclude_none=True) if request else {}
        evaluation = evaluation_service.evaluate(response, parameters)
        evaluation = evaluation_repository.save_evaluation(evaluation)
    except GmailSupplierEvaluationConfigurationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_response_evaluation_to_dict(evaluation),
    )


@router.get("/integrations/gmail/supplier-evaluations", response_model=EVAAPIResponse)
def list_gmail_supplier_evaluations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    response_id: str | None = Query(default=None),
    supplier_email: str | None = Query(default=None),
    tender_reference: str | None = Query(default=None),
    evaluation_status: str | None = Query(default=None),
    minimum_normalized_score: float | None = Query(default=None, ge=0, le=100),
    repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
) -> EVAAPIResponse:
    """List persisted deterministic Gmail supplier-response evaluations."""

    if evaluation_status and evaluation_status not in SUPPORTED_EVALUATION_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid evaluation_status filter.")
    evaluations = repository.list_evaluations(
        limit=limit,
        offset=offset,
        response_id=response_id,
        supplier_email=supplier_email,
        tender_reference=tender_reference,
        evaluation_status=evaluation_status,
        minimum_normalized_score=minimum_normalized_score,
    )
    total = repository.count_evaluations(
        response_id=response_id,
        supplier_email=supplier_email,
        tender_reference=tender_reference,
        evaluation_status=evaluation_status,
        minimum_normalized_score=minimum_normalized_score,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "evaluations": [
                gmail_supplier_response_evaluation_to_dict(evaluation)
                for evaluation in evaluations
            ],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(evaluations),
                "total": total,
                "has_more": offset + len(evaluations) < total,
            },
        },
    )


@router.get(
    "/integrations/gmail/supplier-evaluations/{evaluation_id}",
    response_model=EVAAPIResponse,
)
def get_gmail_supplier_evaluation(
    evaluation_id: str,
    repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
) -> EVAAPIResponse:
    """Return one persisted deterministic Gmail supplier-response evaluation."""

    evaluation = repository.get_evaluation(evaluation_id)
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Gmail supplier evaluation not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_response_evaluation_to_dict(evaluation),
    )


@router.get(
    "/integrations/gmail/supplier-responses/{response_id}/evaluation",
    response_model=EVAAPIResponse,
)
def get_latest_gmail_supplier_response_evaluation(
    response_id: str,
    repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
) -> EVAAPIResponse:
    """Return the latest persisted evaluation for one Gmail supplier response."""

    evaluation = repository.get_latest_for_response(response_id)
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Gmail supplier evaluation not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_response_evaluation_to_dict(evaluation),
    )


@router.post("/integrations/gmail/supplier-comparisons", response_model=EVAAPIResponse)
def create_gmail_supplier_comparison(
    request: GmailSupplierComparisonRequest,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_EVALUATE)
    ),
    evaluation_repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
    comparison_service: GmailSupplierComparisonService = Depends(
        get_gmail_supplier_comparison_service
    ),
    comparison_repository: SQLiteGmailSupplierComparisonRepository = Depends(
        get_gmail_supplier_comparison_repository
    ),
) -> EVAAPIResponse:
    """Compare persisted Gmail supplier evaluations deterministically."""

    try:
        if not request.tender_reference and not request.evaluation_ids:
            raise GmailSupplierComparisonValidationError(
                "Either tender_reference or evaluation_ids is required."
            )
        if request.evaluation_ids:
            if len(request.evaluation_ids) != len(set(request.evaluation_ids)):
                raise GmailSupplierComparisonValidationError(
                    "Duplicate evaluation IDs are not allowed."
                )
            evaluations = []
            for evaluation_id in request.evaluation_ids:
                evaluation = evaluation_repository.get_evaluation(evaluation_id)
                if evaluation is None:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Gmail supplier evaluation not found: {evaluation_id}",
                    )
                evaluations.append(evaluation)
        else:
            evaluations = evaluation_repository.list_evaluations(
                limit=1000,
                offset=0,
                tender_reference=request.tender_reference,
            )
        _refuse_tender_of_others(
            [request.tender_reference, *(item.tender_reference for item in evaluations)],
            principal,
            facts,
        )
        comparison = comparison_service.compare(
            evaluations,
            tender_reference=request.tender_reference,
            requested_evaluation_ids=request.evaluation_ids,
        )
        comparison = comparison_repository.save_comparison(comparison)
    except GmailSupplierComparisonValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_comparison_to_dict(comparison),
    )


@router.get("/integrations/gmail/supplier-comparisons", response_model=EVAAPIResponse)
def list_gmail_supplier_comparisons(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    tender_reference: str | None = Query(default=None),
    repository: SQLiteGmailSupplierComparisonRepository = Depends(
        get_gmail_supplier_comparison_repository
    ),
) -> EVAAPIResponse:
    """List persisted deterministic Gmail supplier comparisons."""

    comparisons = repository.list_comparisons(
        limit=limit,
        offset=offset,
        tender_reference=tender_reference,
    )
    total = repository.count_comparisons(tender_reference=tender_reference)
    return EVAAPIResponse(
        status="ok",
        data={
            "comparisons": [
                gmail_supplier_comparison_to_dict(comparison)
                for comparison in comparisons
            ],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(comparisons),
                "total": total,
                "has_more": offset + len(comparisons) < total,
            },
        },
    )


@router.get(
    "/integrations/gmail/supplier-comparisons/{comparison_id}",
    response_model=EVAAPIResponse,
)
def get_gmail_supplier_comparison(
    comparison_id: str,
    repository: SQLiteGmailSupplierComparisonRepository = Depends(
        get_gmail_supplier_comparison_repository
    ),
) -> EVAAPIResponse:
    """Return one persisted deterministic Gmail supplier comparison."""

    comparison = repository.get_comparison(comparison_id)
    if comparison is None:
        raise HTTPException(status_code=404, detail="Gmail supplier comparison not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_comparison_to_dict(comparison),
    )


@router.post("/integrations/gmail/award-recommendations", response_model=EVAAPIResponse)
def create_gmail_award_recommendation(
    request: GmailAwardRecommendationRequest,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_EVALUATE)
    ),
    comparison_repository: SQLiteGmailSupplierComparisonRepository = Depends(
        get_gmail_supplier_comparison_repository
    ),
    evaluation_repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
    recommendation_service: GmailAwardRecommendationService = Depends(
        get_gmail_award_recommendation_service
    ),
    recommendation_repository: SQLiteGmailAwardRecommendationRepository = Depends(
        get_gmail_award_recommendation_repository
    ),
) -> EVAAPIResponse:
    """Create a deterministic Gmail award recommendation from persisted comparison data."""

    comparison = comparison_repository.get_comparison(request.comparison_id)
    if comparison is None:
        raise HTTPException(status_code=404, detail="Gmail supplier comparison not found.")
    _refuse_tender_of_others([comparison.tender_reference], principal, facts)
    evaluations = [
        evaluation
        for evaluation in (
            evaluation_repository.get_evaluation(evaluation_id)
            for evaluation_id in comparison.evaluation_ids
        )
        if evaluation is not None
    ]
    try:
        recommendation = recommendation_service.recommend(comparison, evaluations)
        recommendation = recommendation_repository.save_recommendation(recommendation)
    except GmailAwardRecommendationValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=gmail_award_recommendation_to_dict(recommendation),
    )


@router.get("/integrations/gmail/award-recommendations", response_model=EVAAPIResponse)
def list_gmail_award_recommendations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    tender_reference: str | None = Query(default=None),
    comparison_id: str | None = Query(default=None),
    recommendation_status: str | None = Query(default=None),
    repository: SQLiteGmailAwardRecommendationRepository = Depends(
        get_gmail_award_recommendation_repository
    ),
) -> EVAAPIResponse:
    """List persisted deterministic Gmail award recommendations."""

    if (
        recommendation_status is not None
        and recommendation_status not in SUPPORTED_RECOMMENDATION_STATUSES
    ):
        raise HTTPException(status_code=400, detail="Unsupported recommendation status filter.")
    recommendations = repository.list_recommendations(
        limit=limit,
        offset=offset,
        tender_reference=tender_reference,
        comparison_id=comparison_id,
        recommendation_status=recommendation_status,
    )
    total = repository.count_recommendations(
        tender_reference=tender_reference,
        comparison_id=comparison_id,
        recommendation_status=recommendation_status,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "recommendations": [
                gmail_award_recommendation_to_dict(recommendation)
                for recommendation in recommendations
            ],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(recommendations),
                "total": total,
                "has_more": offset + len(recommendations) < total,
            },
        },
    )


@router.get(
    "/integrations/gmail/award-recommendations/{recommendation_id}",
    response_model=EVAAPIResponse,
)
def get_gmail_award_recommendation(
    recommendation_id: str,
    repository: SQLiteGmailAwardRecommendationRepository = Depends(
        get_gmail_award_recommendation_repository
    ),
) -> EVAAPIResponse:
    """Return one persisted deterministic Gmail award recommendation."""

    recommendation = repository.get_recommendation(recommendation_id)
    if recommendation is None:
        raise HTTPException(status_code=404, detail="Gmail award recommendation not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_award_recommendation_to_dict(recommendation),
    )


@router.get(
    "/integrations/gmail/supplier-comparisons/{comparison_id}/recommendation",
    response_model=EVAAPIResponse,
)
def get_gmail_award_recommendation_by_comparison(
    comparison_id: str,
    repository: SQLiteGmailAwardRecommendationRepository = Depends(
        get_gmail_award_recommendation_repository
    ),
) -> EVAAPIResponse:
    """Return the latest persisted recommendation for one Gmail supplier comparison."""

    recommendation = repository.get_by_comparison_id(comparison_id)
    if recommendation is None:
        raise HTTPException(status_code=404, detail="Gmail award recommendation not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_award_recommendation_to_dict(recommendation),
    )


@router.get(
    "/integrations/gmail/supplier-responses/{response_id}",
    response_model=EVAAPIResponse,
)
def get_gmail_supplier_response(
    response_id: str,
    repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
) -> EVAAPIResponse:
    """Return one persisted deterministic Gmail supplier response."""

    response = repository.get_response(response_id)
    if response is None:
        raise HTTPException(status_code=404, detail="Gmail supplier response not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_response_extraction_to_dict(response),
    )


@router.post(
    "/integrations/gmail/supplier-responses/{response_id}/assign-tender",
    response_model=EVAAPIResponse,
)
def assign_gmail_supplier_response_to_tender(
    response_id: str,
    request: GmailSupplierResponseTenderAssignmentRequest,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_ASSIGN)
    ),
    response_repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
    tender_resolution_service: TenderResolutionService = Depends(
        get_tender_resolution_service
    ),
) -> EVAAPIResponse:
    """Manually assign an unresolved Gmail supplier response to an existing tender."""

    response = response_repository.get_response(response_id)
    if response is None:
        raise HTTPException(status_code=404, detail="Gmail supplier response not found.")
    _refuse_tender_of_others(
        [_offer_reference(response), request.tender_reference], principal, facts
    )
    try:
        updated, resolution = tender_resolution_service.assign_response(
            response,
            tender_reference=request.tender_reference,
            assigned_by=principal.actor_id,
            reason=request.reason,
        )
        updated = response_repository.save_response(updated)
    except TenderResolutionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data={
            "response": gmail_supplier_response_extraction_to_dict(updated),
            "tender_resolution": tender_resolution_result_to_dict(resolution),
        },
    )


@router.get("/tenders/{tender_reference}/gmail/supplier-responses", response_model=EVAAPIResponse)
def list_tender_gmail_supplier_responses(
    tender_reference: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
    tender_resolution_service: TenderResolutionService = Depends(
        get_tender_resolution_service
    ),
) -> EVAAPIResponse:
    """List Gmail supplier responses linked to one tender."""

    if tender_resolution_service.repository.count_runs(tender_reference=tender_reference) == 0:
        raise HTTPException(status_code=404, detail="Tender reference not found.")
    responses = repository.list_responses(
        limit=limit,
        offset=offset,
        tender_reference=tender_reference,
    )
    total = repository.count_responses(tender_reference=tender_reference)
    return EVAAPIResponse(
        status="ok",
        data={
            "tender_reference": tender_reference,
            "responses": [gmail_supplier_response_extraction_to_dict(item) for item in responses],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(responses),
                "total": total,
                "has_more": offset + len(responses) < total,
            },
        },
    )


@router.get("/tenders/{tender_reference}/offer-scoring", response_model=EVAAPIResponse)
def get_tender_offer_scoring(
    tender_reference: str,
    service: OfferScoringService = Depends(get_offer_scoring_service),
) -> EVAAPIResponse:
    """Return the weighted scoring of the offers, with the complete calculation."""

    return EVAAPIResponse(status="ok", data=service.sheet(tender_reference))


@router.post("/tenders/{tender_reference}/offer-scoring/entries", response_model=EVAAPIResponse)
def enter_tender_offer_score(
    tender_reference: str,
    request: OfferScoreEntryPayload,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_EVALUATE)
    ),
    service: OfferScoringService = Depends(get_offer_scoring_service),
) -> EVAAPIResponse:
    """Record a note given by a person, or a value the reading did not find."""

    _refuse_tender_of_others([tender_reference], principal, facts)
    try:
        sheet = service.enter(
            tender_reference,
            response_id=request.response_id,
            key=request.key,
            value=request.value,
            comment=request.comment,
            user_id=principal.user_id,
            user_name=principal.username or principal.actor_id,
        )
    except OfferScoringLockedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OfferScoringError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=sheet)


@router.post(
    "/tenders/{tender_reference}/offer-scoring/request-decision", response_model=EVAAPIResponse
)
def request_tender_supplier_decision(
    tender_reference: str,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.VALIDATION_REQUEST)
    ),
    service: OfferScoringService = Depends(get_offer_scoring_service),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Ask a validator to choose the supplier. The calculation is kept as it is."""

    _refuse_tender_of_others([tender_reference], principal, facts)
    try:
        result = service.request_decision(
            tender_reference,
            actor_id=principal.actor_id,
            user_id=principal.user_id,
            user_name=principal.username or principal.actor_id,
        )
    except OfferScoringLockedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OfferScoringError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _align_actions(management_service, principal)
    return EVAAPIResponse(status="ok", data=result)


@router.get("/tenders/{tender_reference}/gmail/supplier-evaluations", response_model=EVAAPIResponse)
def list_tender_gmail_supplier_evaluations(
    tender_reference: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
    tender_resolution_service: TenderResolutionService = Depends(
        get_tender_resolution_service
    ),
) -> EVAAPIResponse:
    """List Gmail supplier evaluations linked to one tender."""

    if tender_resolution_service.repository.count_runs(tender_reference=tender_reference) == 0:
        raise HTTPException(status_code=404, detail="Tender reference not found.")
    evaluations = repository.list_evaluations(
        limit=limit,
        offset=offset,
        tender_reference=tender_reference,
    )
    total = repository.count_evaluations(tender_reference=tender_reference)
    return EVAAPIResponse(
        status="ok",
        data={
            "tender_reference": tender_reference,
            "evaluations": [gmail_supplier_response_evaluation_to_dict(item) for item in evaluations],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(evaluations),
                "total": total,
                "has_more": offset + len(evaluations) < total,
            },
        },
    )


@router.get("/tenders/{tender_reference}/gmail/latest-comparison", response_model=EVAAPIResponse)
def get_tender_gmail_latest_comparison(
    tender_reference: str,
    repository: SQLiteGmailSupplierComparisonRepository = Depends(
        get_gmail_supplier_comparison_repository
    ),
    tender_resolution_service: TenderResolutionService = Depends(
        get_tender_resolution_service
    ),
) -> EVAAPIResponse:
    """Return the latest Gmail supplier comparison for one tender."""

    if tender_resolution_service.repository.count_runs(tender_reference=tender_reference) == 0:
        raise HTTPException(status_code=404, detail="Tender reference not found.")
    comparisons = repository.list_comparisons(
        limit=1,
        offset=0,
        tender_reference=tender_reference,
    )
    if not comparisons:
        raise HTTPException(status_code=404, detail="Gmail supplier comparison not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_comparison_to_dict(comparisons[0]),
    )


@router.get("/tenders/{tender_reference}/gmail/recommendation", response_model=EVAAPIResponse)
def get_tender_gmail_latest_recommendation(
    tender_reference: str,
    comparison_repository: SQLiteGmailSupplierComparisonRepository = Depends(
        get_gmail_supplier_comparison_repository
    ),
    recommendation_repository: SQLiteGmailAwardRecommendationRepository = Depends(
        get_gmail_award_recommendation_repository
    ),
    tender_resolution_service: TenderResolutionService = Depends(
        get_tender_resolution_service
    ),
) -> EVAAPIResponse:
    """Return latest Gmail recommendation support for one tender."""

    if tender_resolution_service.repository.count_runs(tender_reference=tender_reference) == 0:
        raise HTTPException(status_code=404, detail="Tender reference not found.")
    comparisons = comparison_repository.list_comparisons(
        limit=1,
        offset=0,
        tender_reference=tender_reference,
    )
    if not comparisons:
        raise HTTPException(status_code=404, detail="Gmail supplier comparison not found.")
    recommendation = recommendation_repository.get_by_comparison_id(comparisons[0].comparison_id)
    if recommendation is None:
        raise HTTPException(status_code=404, detail="Gmail award recommendation not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_award_recommendation_to_dict(recommendation),
    )


@router.get(
    "/integrations/gmail/messages/{message_id}/attachments/{attachment_id}/extract",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def extract_gmail_attachment(
    message_id: str,
    attachment_id: str,
    service: GmailMailboxService = Depends(get_gmail_mailbox_service),
    extractor: GmailDocumentExtractionService = Depends(
        get_gmail_document_extraction_service
    ),
) -> EVAAPIResponse:
    """Download and deterministically extract text from one Gmail attachment."""

    try:
        attachment = service.download_attachment(message_id, attachment_id)
        result = extractor.extract(attachment)
    except (GmailMailboxError, GmailDocumentExtractionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=gmail_document_extraction_result_to_dict(result),
    )


@router.get(
    "/integrations/gmail/messages/{message_id}/attachments/{attachment_id}",
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def download_gmail_attachment(
    message_id: str,
    attachment_id: str,
    service: GmailMailboxService = Depends(get_gmail_mailbox_service),
) -> Response:
    """Download a Gmail attachment after validating message metadata."""

    try:
        attachment = service.download_attachment(message_id, attachment_id)
    except GmailMailboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=attachment.content,
        media_type=attachment.mime_type,
        headers={
            "Content-Disposition": gmail_attachment_content_disposition(attachment),
            "Content-Length": str(attachment.size_bytes),
        },
    )


@router.get(
    "/integrations/gmail/messages/{message_id}",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def get_gmail_message(
    message_id: str,
    service: GmailMailboxService = Depends(get_gmail_mailbox_service),
) -> EVAAPIResponse:
    """Return parsed Gmail message content without downloading attachments."""

    try:
        message = service.get_full_message(message_id)
    except GmailMailboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=gmail_full_message_to_dict(message))


@router.get(
    "/integrations/gmail/messages/{message_id}/classification",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def classify_gmail_message(
    message_id: str,
    service: GmailMailboxService = Depends(get_gmail_mailbox_service),
    classifier: SupplierEmailClassifier = Depends(get_supplier_email_classifier),
) -> EVAAPIResponse:
    """Classify a Gmail message as supplier/procurement-related."""

    try:
        message = service.get_full_message(message_id)
        classification = classifier.classify(message)
    except GmailMailboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_email_classification_to_dict(classification),
    )


@router.get(
    "/integrations/microsoft365/configuration",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def get_microsoft365_configuration(
    service: Microsoft365ConfigurationService = Depends(
        get_microsoft365_configuration_service
    ),
) -> EVAAPIResponse:
    """Return the active non-secret Microsoft 365 configuration."""

    configuration = service.get_configuration()
    return EVAAPIResponse(
        status="ok",
        data={
            "configuration": (
                microsoft365_configuration_to_dict(configuration)
                if configuration
                else None
            )
        },
    )


@router.post("/integrations/microsoft365/configuration", response_model=EVAAPIResponse)
def save_microsoft365_configuration(
    request: Microsoft365ConfigurationPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: Microsoft365ConfigurationService = Depends(
        get_microsoft365_configuration_service
    ),
) -> EVAAPIResponse:
    """Save non-secret Microsoft 365 integration configuration."""

    configuration = service.save_configuration(
        Microsoft365Configuration(
            config_id=request.config_id,
            tenant_id=request.tenant_id,
            client_id=request.client_id,
            graph_base_url=request.graph_base_url,
            default_sender=request.default_sender,
            sharepoint_site_id=request.sharepoint_site_id,
            default_drive_id=request.default_drive_id,
            teams_team_id=request.teams_team_id,
            teams_channel_id=request.teams_channel_id,
            mail_templates=request.mail_templates,
            notification_settings=request.notification_settings,
        )
    )
    return EVAAPIResponse(
        status="ok",
        data={"configuration": microsoft365_configuration_to_dict(configuration)},
    )


@public_router.post("/integrations/microsoft365/graph/notifications")
async def receive_microsoft_graph_notifications(
    request: Request,
    validation_token: str | None = Query(default=None, alias="validationToken"),
    service: MicrosoftGraphWebhookService = Depends(get_microsoft_graph_webhook_service),
) -> Response:
    """Receive Microsoft Graph Outlook change notifications."""

    if validation_token is not None:
        decoded = urllib.parse.unquote(validation_token)
        return Response(content=decoded, media_type="text/plain", status_code=200)

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Notification payload must be valid JSON.") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Notification payload must be a JSON object.")

    try:
        result = service.process_payload(payload)
    except MicrosoftGraphWebhookError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if result.rejected_count and result.accepted_count == 0 and result.duplicate_count == 0:
        raise HTTPException(status_code=403, detail="Invalid Microsoft Graph clientState.")

    return JSONResponse(
        status_code=202,
        content={
            "status": "ok",
            "data": {
                "accepted_count": result.accepted_count,
                "duplicate_count": result.duplicate_count,
                "rejected_count": result.rejected_count,
                "notification_ids": list(result.notification_ids),
            },
        },
    )


@router.post("/integrations/microsoft365/outlook/send-email", response_model=EVAAPIResponse)
def send_microsoft365_procurement_email(
    request: Microsoft365EmailPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: OutlookEmailService = Depends(get_outlook_email_service),
) -> EVAAPIResponse:
    """Send a procurement email through Outlook/Microsoft Graph."""

    try:
        attachments = tuple(
            EmailAttachmentContent(
                filename=item.filename,
                content_bytes=base64.b64decode(item.content_base64),
                content_type=item.content_type,
            )
            for item in request.attachments
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Attachment content_base64 is invalid.") from exc
    result = service.send_procurement_email(
        ProcurementEmailRequest(
            to=tuple(request.to),
            cc=tuple(request.cc),
            subject=request.subject,
            html_body=request.html_body,
            tender_reference=request.tender_reference,
            attachments=attachments,
        )
    )
    return EVAAPIResponse(status="ok", data={"email": _to_jsonable(result)})


@router.post("/integrations/microsoft365/outlook/sync-inbox", response_model=EVAAPIResponse)
def sync_microsoft365_inbox(
    request: Microsoft365InboxSyncPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: IncomingMailSyncService = Depends(get_incoming_mail_sync_service),
) -> EVAAPIResponse:
    """Poll the procurement mailbox and classify incoming messages."""

    result = service.poll_inbox(top=request.top)
    return EVAAPIResponse(status="ok", data={"sync_result": _to_jsonable(result)})


@router.post("/integrations/microsoft365/sharepoint/upload", response_model=EVAAPIResponse)
def upload_microsoft365_sharepoint_document(
    request: Microsoft365SharePointUploadPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: SharePointDocumentService = Depends(get_sharepoint_document_service),
) -> EVAAPIResponse:
    """Upload a procurement document to SharePoint or OneDrive drive storage."""

    try:
        content = base64.b64decode(request.content_base64)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="content_base64 is invalid.") from exc
    result = service.upload_document(
        SharePointUploadRequest(
            drive_id=request.drive_id,
            folder_path=request.folder_path,
            filename=request.filename,
            content_bytes=content,
            content_type=request.content_type,
            tender_reference=request.tender_reference,
            conflict_behavior=request.conflict_behavior,
        )
    )
    return EVAAPIResponse(status="ok", data={"upload": _to_jsonable(result)})


@router.post("/integrations/microsoft365/teams/notify", response_model=EVAAPIResponse)
def send_microsoft365_teams_notification(
    request: Microsoft365TeamsNotificationPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: TeamsNotificationService = Depends(get_teams_notification_service),
) -> EVAAPIResponse:
    """Send a procurement notification to Microsoft Teams."""

    result = service.send_notification(
        TeamsNotificationRequest(
            team_id=request.team_id,
            channel_id=request.channel_id,
            title=request.title,
            message=request.message,
            tender_reference=request.tender_reference,
            facts=request.facts,
        )
    )
    return EVAAPIResponse(status="ok", data={"notification": _to_jsonable(result)})


@router.post("/integrations/microsoft365/scheduler/jobs", response_model=EVAAPIResponse)
def register_microsoft365_scheduler_job(
    request: Microsoft365SchedulerJobPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: Microsoft365SchedulerService = Depends(
        get_microsoft365_scheduler_service
    ),
) -> EVAAPIResponse:
    """Register a Microsoft 365 integration scheduler job."""

    job = ScheduledJob(
        job_id=request.job_id,
        job_type=request.job_type,
        schedule=request.schedule,
        enabled=request.enabled,
        metadata=request.metadata,
    )
    service.register_job(job)
    return EVAAPIResponse(status="ok", data={"job": _to_jsonable(job)})


@router.post("/integrations/microsoft365/scheduler/run", response_model=EVAAPIResponse)
def run_microsoft365_scheduler(
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: Microsoft365SchedulerService = Depends(
        get_microsoft365_scheduler_service
    ),
) -> EVAAPIResponse:
    """Run due Microsoft 365 scheduler hooks explicitly."""

    result = service.run_due_jobs()
    return EVAAPIResponse(status="ok", data={"scheduler": _to_jsonable(result)})


@router.get(
    "/integrations/microsoft365/audit",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def list_microsoft365_external_audit_events(
    tender_reference: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    service: ExternalAuditService = Depends(get_external_audit_service),
) -> EVAAPIResponse:
    """List Microsoft 365 external action audit events."""

    events = service.list_events(
        tender_reference=tender_reference,
        event_type=event_type,
        limit=limit,
        offset=offset,
    )
    return EVAAPIResponse(
        status="ok",
        data={"events": [external_audit_event_to_dict(event) for event in events]},
    )


@router.post("/tenders/generated-specification", response_model=EVAAPIResponse)
def save_generated_specification_as_tender(
    request: GeneratedTenderPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.TENDER_CREATE)
    ),
    repository: SQLiteSupplierPipelineRepository = Depends(
        get_supplier_pipeline_history_repository
    ),
    action_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
    session_service: ProcurementSessionService = Depends(get_procurement_session_service),
    specifications: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Register the latest stored version of a specification as a tender.

    The text always comes from the database, never from the request.
    """

    session = require_session_owner(request.session_id, principal, session_service)
    runs = specifications.list_runs(session.session_id)
    run = next((item for item in runs if item.generation_id == request.generation_id), None)
    if run is None:
        raise HTTPException(
            status_code=404, detail=f"Specification not found: {request.generation_id}"
        )
    if run.specification is None or run != runs[0]:
        raise HTTPException(
            status_code=409, detail="Only the latest finished version can be saved as a tender."
        )
    specification = run.specification
    tender_reference = session.tender_reference
    try:
        # The same interview may be saved again; another tender may not reuse the reference.
        session_service.claim_tender_reference(tender_reference, session.session_id)
    except TenderReferenceUnavailableError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    source_ids = [item.source_id for item in specification.evidence]

    tracker = _SupplierPipelineRunTracker(
        repository,
        email_count=0,
        validation_requested=False,
    )
    tracker.run = replace(
        tracker.run,
        tender_reference=tender_reference,
        updated_at=_utc_now(),
    )
    tracker._update()
    tracker.event(
        "generated_tender_saved",
        {
            "tender_reference": tender_reference,
            "session_id": session.session_id,
            "generation_id": run.generation_id,
            "version_number": run.version_number,
            "title": specification.title,
            "requested_by": principal.actor_id,
            "requested_by_user_id": principal.user_id,
            "source_ids": source_ids,
            "scope": session.scope,
            "metadata": {"origin": "eva_procurement_assistant"},
        },
    )
    tracker.event(
        "generated_specification_snapshot",
        {
            "procurement_request": {
                question_id: answer.value
                for question_id, answer in session.answered_questions.items()
                if not answer.skipped
            },
            "specification": {
                "generation_id": run.generation_id,
                "version_number": run.version_number,
                "version": str(run.version_number),
                "status": run.status.value,
                "title": specification.title,
                "generated_at": specification.generated_at,
                "source_ids": source_ids,
                "sections": [
                    {
                        "section_type": section.section_type.value,
                        "title": section.title,
                        "text": "\n\n".join(item.text for item in section.paragraphs),
                        "needs_review": any(item.needs_review for item in section.paragraphs),
                    }
                    for section in specification.sections
                    if section.paragraphs
                ],
            },
        },
    )
    synced_actions = action_service.sync_generated_actions()
    run_data = _supplier_pipeline_run_response(
        tracker.run,
        decision_service,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "tender_reference": tender_reference,
            "generation_id": run.generation_id,
            "version_number": run.version_number,
            "pipeline_run": run_data,
            "pipeline_run_id": tracker.pipeline_run_id,
            "synced_action_count": len(synced_actions),
        },
    )


@router.get("/eva/runs", response_model=EVAAPIResponse)
def list_eva_runs(
    status: str | None = Query(default=None),
    operation: str | None = Query(default=None),
    start_at: str | None = Query(default=None),
    end_at: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    repository: SQLiteOrchestrationRepository = Depends(
        get_orchestration_history_repository
    ),
) -> EVAAPIResponse:
    """List persisted EVA orchestration runs."""

    _validate_pagination(limit, offset)
    parsed_start = _parse_optional_timestamp(start_at, "start_at")
    parsed_end = _parse_optional_timestamp(end_at, "end_at")
    if parsed_start and parsed_end and parsed_start > parsed_end:
        raise HTTPException(
            status_code=400,
            detail="start_at must be earlier than or equal to end_at.",
        )

    if status and operation:
        raise HTTPException(
            status_code=400,
            detail="Use either status or operation filter, not both.",
        )
    start_value = parsed_start.isoformat() if parsed_start else None
    end_value = parsed_end.isoformat() if parsed_end else None
    if status:
        try:
            parsed_status = OrchestrationRunStatus(status)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid run status. Expected started, completed, or failed.",
            ) from exc
        runs = repository.list_runs_by_status_paginated(
            parsed_status,
            limit,
            offset,
            start_at=start_value,
            end_at=end_value,
        )
        total = repository.count_runs(
            status=parsed_status,
            start_at=start_value,
            end_at=end_value,
        )
    elif operation:
        try:
            parsed_operation = normalize_orchestration_operation(operation)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid operation filter.",
            ) from exc
        runs = repository.list_runs_by_operation_paginated(
            parsed_operation.value,
            limit,
            offset,
            start_at=start_value,
            end_at=end_value,
        )
        total = repository.count_runs(
            operation=parsed_operation.value,
            start_at=start_value,
            end_at=end_value,
        )
    elif start_value or end_value:
        runs = repository.list_runs_by_date_range(
            start_value,
            end_value,
            limit,
            offset,
        )
        total = repository.count_runs(start_at=start_value, end_at=end_value)
    else:
        runs = repository.list_runs_paginated(limit, offset)
        total = repository.count_runs()
    return EVAAPIResponse(
        status="ok",
        data={
            "runs": [orchestration_run_to_dict(run) for run in runs],
            "pagination": _pagination(limit, offset, len(runs), total),
        },
    )


@router.post("/eva/runs/cleanup", response_model=EVAAPIResponse)
def cleanup_eva_runs(
    request: RunCleanupRequest,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    repository: SQLiteOrchestrationRepository = Depends(
        get_orchestration_history_repository
    ),
) -> EVAAPIResponse:
    """Internal-only explicit cleanup for old orchestration history."""

    if request.older_than_days < 1:
        raise HTTPException(
            status_code=400,
            detail="older_than_days must be greater than or equal to 1.",
        )
    try:
        statuses = [OrchestrationRunStatus(status) for status in request.statuses]
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid cleanup status. Expected completed or failed.",
        ) from exc
    if OrchestrationRunStatus.STARTED in statuses:
        raise HTTPException(
            status_code=400,
            detail="Cleanup cannot delete started orchestration runs.",
        )

    cutoff = datetime.now(UTC) - timedelta(days=request.older_than_days)
    cutoff_timestamp = cutoff.isoformat()
    try:
        result = (
            repository.count_runs_older_than(cutoff_timestamp, statuses)
            if request.dry_run
            else repository.delete_runs_older_than(cutoff_timestamp, statuses)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=run_cleanup_result_to_dict(result))


@router.get("/eva/runs/{run_id}", response_model=EVAAPIResponse)
def get_eva_run(
    run_id: str,
    repository: SQLiteOrchestrationRepository = Depends(
        get_orchestration_history_repository
    ),
) -> EVAAPIResponse:
    """Retrieve a persisted EVA orchestration run."""

    run = repository.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return EVAAPIResponse(status="ok", data=orchestration_run_to_dict(run))


@router.get("/eva/runs/{run_id}/events", response_model=EVAAPIResponse)
def get_eva_run_events(
    run_id: str,
    repository: SQLiteOrchestrationRepository = Depends(
        get_orchestration_history_repository
    ),
) -> EVAAPIResponse:
    """Retrieve ordered audit events for a persisted EVA orchestration run."""

    run = repository.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    events = repository.get_events(run_id)
    return EVAAPIResponse(
        status="ok",
        data={"events": [orchestration_event_to_dict(event) for event in events]},
    )


@router.get("/supplier/pipeline-runs", response_model=EVAAPIResponse)
def list_supplier_pipeline_runs(
    status: str | None = Query(default=None),
    tender_reference: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    repository: SQLiteSupplierPipelineRepository = Depends(
        get_supplier_pipeline_history_repository
    ),
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """List persisted supplier pipeline runs."""

    _validate_pagination(limit, offset)
    if status and tender_reference:
        raise HTTPException(
            status_code=400,
            detail="Use either status or tender_reference filter, not both.",
        )
    if status:
        try:
            parsed_status = SupplierPipelineRunStatus(status)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid pipeline run status.",
            ) from exc
        runs = repository.list_runs_by_status_paginated(parsed_status, limit, offset)
        total = repository.count_runs(status=parsed_status)
    elif tender_reference:
        runs = repository.list_runs_by_tender_reference_paginated(
            tender_reference,
            limit,
            offset,
        )
        total = repository.count_runs(tender_reference=tender_reference)
    else:
        runs = repository.list_runs_paginated(limit, offset)
        total = repository.count_runs()
    return EVAAPIResponse(
        status="ok",
        data={
            "runs": [
                _supplier_pipeline_run_response(run, decision_service)
                for run in runs
            ],
            "pagination": _pagination(limit, offset, len(runs), total),
        },
    )


@router.get(
    "/supplier/pipeline-runs/{pipeline_run_id}/events",
    response_model=EVAAPIResponse,
)
def get_supplier_pipeline_run_events(
    pipeline_run_id: str,
    repository: SQLiteSupplierPipelineRepository = Depends(
        get_supplier_pipeline_history_repository
    ),
) -> EVAAPIResponse:
    """Retrieve ordered audit events for a supplier pipeline run."""

    run = repository.get_run(pipeline_run_id)
    if run is None:
        raise HTTPException(
            status_code=404,
            detail=f"Supplier pipeline run not found: {pipeline_run_id}",
        )
    events = repository.get_events(pipeline_run_id)
    return EVAAPIResponse(
        status="ok",
        data={"events": [supplier_pipeline_event_to_dict(event) for event in events]},
    )


@router.get("/supplier/pipeline-runs/{pipeline_run_id}", response_model=EVAAPIResponse)
def get_supplier_pipeline_run(
    pipeline_run_id: str,
    repository: SQLiteSupplierPipelineRepository = Depends(
        get_supplier_pipeline_history_repository
    ),
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """Retrieve a persisted supplier pipeline run."""

    run = repository.get_run(pipeline_run_id)
    if run is None:
        raise HTTPException(
            status_code=404,
            detail=f"Supplier pipeline run not found: {pipeline_run_id}",
        )
    return EVAAPIResponse(
        status="ok",
        data=_supplier_pipeline_run_response(run, decision_service),
    )


@router.get(
    "/supplier/pipeline-runs/{pipeline_run_id}/trace",
    response_model=EVAAPIResponse,
)
def get_supplier_pipeline_trace(
    pipeline_run_id: str,
    pipeline_repository: SQLiteSupplierPipelineRepository = Depends(
        get_supplier_pipeline_history_repository
    ),
    validation_service: ValidationService = Depends(get_validation_service),
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """Return the full supplier pipeline-to-award trace."""

    run = pipeline_repository.get_run(pipeline_run_id)
    if run is None:
        raise HTTPException(
            status_code=404,
            detail=f"Supplier pipeline run not found: {pipeline_run_id}",
        )
    validation = None
    if run.validation_id:
        try:
            validation_record = validation_service.get_validation_record(
                run.validation_id
            )
            validation = record_to_dict(validation_record)
        except ValidationRecordNotFoundError:
            validation = None
    final_decision = _decision_for_pipeline_run(decision_service, pipeline_run_id)
    return EVAAPIResponse(
        status="ok",
        data={
            "supplier_pipeline_run": _supplier_pipeline_run_response(
                run,
                decision_service,
            ),
            "pipeline_events": [
                supplier_pipeline_event_to_dict(event)
                for event in pipeline_repository.get_events(pipeline_run_id)
            ],
            "ranking_snapshot": run.ranking_snapshot,
            "award_recommendation_snapshot": run.award_recommendation_snapshot,
            "validation_record": validation,
            "validation_decision": (
                validation["decision"] if validation and validation["decision"] else None
            ),
            "final_award_decision": final_decision,
        },
    )


@router.post("/tenders/actions/sync", response_model=EVAAPIResponse)
def sync_tender_actions(
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Sync generated tender actions into the managed action store."""

    records = management_service.sync_generated_actions()
    return EVAAPIResponse(
        status="ok",
        data={"actions": [tender_action_record_to_dict(record) for record in records]},
    )


@router.get("/tenders/actions/managed", response_model=EVAAPIResponse)
def list_managed_tender_actions(
    state: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    action_type: str | None = Query(default=None),
    assigned_to: str | None = Query(default=None),
    assigned_role: str | None = Query(default=None),
    tender_reference: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
    sla_service: TenderSLAService = Depends(get_tender_sla_service),
) -> EVAAPIResponse:
    """List managed tender action records."""

    _validate_pagination(limit, offset)
    parsed_state = _parse_action_state(state)
    parsed_priority = _parse_action_priority(priority)
    parsed_action_type = _parse_action_type(action_type)
    records, total = management_service.list_actions(
        state=parsed_state,
        priority=parsed_priority,
        action_type=parsed_action_type,
        assigned_to=assigned_to,
        assigned_role=assigned_role,
        tender_reference=tender_reference,
        limit=limit,
        offset=offset,
    )
    sla_by_action_id = sla_service.get_many_slas(
        [record.action_id for record in records]
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "actions": [
                _tender_action_record_with_sla_to_dict(record, sla_by_action_id)
                for record in records
            ],
            "pagination": _pagination(limit, offset, len(records), total),
        },
    )


@router.get("/tenders/actions/managed/dashboard", response_model=EVAAPIResponse)
def get_managed_tender_action_dashboard(
    dashboard_service: TenderActionDashboardService = Depends(
        get_tender_action_dashboard_service
    ),
) -> EVAAPIResponse:
    """Return operational metrics for managed tender actions."""

    return EVAAPIResponse(
        status="ok",
        data=tender_action_dashboard_to_dict(dashboard_service.get_dashboard()),
    )


@router.get("/tenders/actions/managed/report")
def get_managed_tender_action_report(
    format: str = Query(default="json"),
    report_service: TenderActionReportService = Depends(
        get_tender_action_report_service
    ),
):
    """Return an operational report for managed tender actions."""

    normalized_format = format.strip().lower()
    report = report_service.generate_report()
    if normalized_format == "json":
        return JSONResponse(
            content={
                "status": "ok",
                "data": tender_action_operational_report_to_dict(report),
            }
        )
    if normalized_format == "csv":
        return Response(
            content=tender_action_operational_report_to_csv(report),
            media_type="text/csv",
        )
    raise HTTPException(
        status_code=400,
        detail="Invalid report format. Supported formats are json and csv.",
    )


@router.get("/tenders/actions/managed/analytics", response_model=EVAAPIResponse)
def get_managed_tender_action_analytics(
    tender_reference: str | None = Query(default=None),
    state: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    action_type: str | None = Query(default=None),
    assigned_to: str | None = Query(default=None),
    assigned_role: str | None = Query(default=None),
    created_from: str | None = Query(default=None),
    created_to: str | None = Query(default=None),
    upcoming_window_hours: int = Query(default=24, ge=0),
    analytics_service: TenderActionAnalyticsService = Depends(
        get_tender_action_analytics_service
    ),
) -> EVAAPIResponse:
    """Return analytics and performance metrics for managed tender actions."""

    try:
        result = analytics_service.get_analytics(
            tender_reference=tender_reference,
            state=_parse_action_state(state),
            priority=_parse_action_priority(priority),
            action_type=_parse_action_type(action_type),
            assigned_to=assigned_to,
            assigned_role=assigned_role,
            created_from=_parse_optional_timestamp(created_from, "created_from"),
            created_to=_parse_optional_timestamp(created_to, "created_to"),
            upcoming_window_hours=upcoming_window_hours,
        )
    except TenderActionAnalyticsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=tender_action_analytics_result_to_dict(result),
    )


@router.get("/tenders/actions/managed/analytics/trends", response_model=EVAAPIResponse)
def get_managed_tender_action_analytics_trends(
    start_date: date,
    end_date: date,
    interval: str = Query(default="day"),
    tender_reference: str | None = Query(default=None),
    state: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    action_type: str | None = Query(default=None),
    assigned_to: str | None = Query(default=None),
    assigned_role: str | None = Query(default=None),
    analytics_service: TenderActionAnalyticsService = Depends(
        get_tender_action_analytics_service
    ),
) -> EVAAPIResponse:
    """Return daily trend metrics for managed tender actions."""

    try:
        result = analytics_service.get_trends(
            start_date=start_date,
            end_date=end_date,
            interval=interval,
            tender_reference=tender_reference,
            state=_parse_action_state(state),
            priority=_parse_action_priority(priority),
            action_type=_parse_action_type(action_type),
            assigned_to=assigned_to,
            assigned_role=assigned_role,
        )
    except TenderActionAnalyticsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=tender_action_trend_result_to_dict(result))


@router.post("/tenders/actions/managed/reminders/sync", response_model=EVAAPIResponse)
def sync_managed_tender_action_reminders(
    request: TenderActionReminderSyncPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    reminder_service: TenderActionReminderService = Depends(
        get_tender_action_reminder_service
    ),
) -> EVAAPIResponse:
    """Sync internal reminders for managed action due dates."""

    try:
        result = reminder_service.sync_reminders(
            upcoming_window_hours=request.upcoming_window_hours
        )
    except TenderActionReminderInvalidOperationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=tender_action_reminder_sync_result_to_dict(result),
    )


@router.get("/tenders/actions/managed/reminders", response_model=EVAAPIResponse)
def list_managed_tender_action_reminders(
    state: str | None = Query(default=None),
    reminder_type: str | None = Query(default=None),
    tender_reference: str | None = Query(default=None),
    assigned_to: str | None = Query(default=None),
    assigned_role: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    reminder_service: TenderActionReminderService = Depends(
        get_tender_action_reminder_service
    ),
) -> EVAAPIResponse:
    """List internal reminders for managed actions."""

    _validate_pagination(limit, offset)
    parsed_state = _parse_reminder_state(state)
    parsed_type = _parse_reminder_type(reminder_type)
    records, total = reminder_service.list_reminders(
        state=parsed_state,
        reminder_type=parsed_type,
        tender_reference=tender_reference,
        assigned_to=assigned_to,
        assigned_role=assigned_role,
        limit=limit,
        offset=offset,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "reminders": [
                tender_action_reminder_record_to_dict(record)
                for record in records
            ],
            "pagination": _pagination(limit, offset, len(records), total),
        },
    )


@router.get(
    "/tenders/actions/managed/reminders/{reminder_id}",
    response_model=EVAAPIResponse,
)
def get_managed_tender_action_reminder(
    reminder_id: str,
    reminder_service: TenderActionReminderService = Depends(
        get_tender_action_reminder_service
    ),
) -> EVAAPIResponse:
    """Retrieve an internal reminder."""

    try:
        record = reminder_service.get_reminder(reminder_id)
    except TenderActionReminderNotFoundError as exc:
        _raise_reminder_not_found(reminder_id, exc)
    return EVAAPIResponse(
        status="ok",
        data=tender_action_reminder_record_to_dict(record),
    )


@router.post(
    "/tenders/actions/managed/reminders/{reminder_id}/acknowledge",
    response_model=EVAAPIResponse,
)
def acknowledge_managed_tender_action_reminder(
    reminder_id: str,
    request: TenderActionReminderAcknowledgePayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    reminder_service: TenderActionReminderService = Depends(
        get_tender_action_reminder_service
    ),
) -> EVAAPIResponse:
    """Acknowledge an internal reminder."""

    try:
        record = reminder_service.acknowledge_reminder(
            reminder_id,
            acknowledged_by=principal.actor_id,
        )
    except TenderActionReminderNotFoundError as exc:
        _raise_reminder_not_found(reminder_id, exc)
    except TenderActionReminderConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TenderActionReminderInvalidOperationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=tender_action_reminder_record_to_dict(record),
    )


@router.post(
    "/tenders/actions/managed/reminders/{reminder_id}/dismiss",
    response_model=EVAAPIResponse,
)
def dismiss_managed_tender_action_reminder(
    reminder_id: str,
    request: TenderActionReminderDismissPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    reminder_service: TenderActionReminderService = Depends(
        get_tender_action_reminder_service
    ),
) -> EVAAPIResponse:
    """Dismiss an internal reminder."""

    try:
        record = reminder_service.dismiss_reminder(
            reminder_id,
            dismissed_by=principal.actor_id,
            reason=request.reason,
        )
    except TenderActionReminderNotFoundError as exc:
        _raise_reminder_not_found(reminder_id, exc)
    except TenderActionReminderConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TenderActionReminderInvalidOperationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=tender_action_reminder_record_to_dict(record),
    )


@router.get(
    "/tenders/actions/managed/reminders/{reminder_id}/events",
    response_model=EVAAPIResponse,
)
def get_managed_tender_action_reminder_events(
    reminder_id: str,
    reminder_service: TenderActionReminderService = Depends(
        get_tender_action_reminder_service
    ),
) -> EVAAPIResponse:
    """Retrieve ordered reminder history events."""

    try:
        events = reminder_service.list_reminder_events(reminder_id)
    except TenderActionReminderNotFoundError as exc:
        _raise_reminder_not_found(reminder_id, exc)
    return EVAAPIResponse(
        status="ok",
        data={
            "events": [
                tender_action_reminder_event_to_dict(event)
                for event in events
            ]
        },
    )


@router.get("/tenders/actions/managed/sla", response_model=EVAAPIResponse)
def list_managed_tender_action_slas(
    tender_reference: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    status: str | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    warning_only: bool = Query(default=False),
    assigned_to: str | None = Query(default=None),
    assigned_role: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    sla_service: TenderSLAService = Depends(get_tender_sla_service),
) -> EVAAPIResponse:
    """List managed action SLA records."""

    _validate_pagination(limit, offset)
    parsed_status = _parse_sla_status(status)
    if overdue_only and warning_only:
        raise HTTPException(
            status_code=400,
            detail="overdue_only and warning_only cannot both be true.",
        )
    records, total = sla_service.list_slas(
        tender_reference=tender_reference,
        priority=_parse_action_priority(priority),
        status=parsed_status,
        overdue_only=overdue_only,
        warning_only=warning_only,
        assigned_to=assigned_to,
        assigned_role=assigned_role,
        limit=limit,
        offset=offset,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "slas": [tender_action_sla_to_dict(record) for record in records],
            "summary": tender_sla_summary_to_dict(
                sla_service.get_summary(
                    tender_reference=tender_reference,
                    priority=_parse_action_priority(priority),
                    status=parsed_status,
                    overdue_only=overdue_only,
                    warning_only=warning_only,
                    assigned_to=assigned_to,
                    assigned_role=assigned_role,
                )
            ),
            "pagination": _pagination(limit, offset, len(records), total),
        },
    )


@router.get(
    "/tenders/actions/managed/{action_id}/sla",
    response_model=EVAAPIResponse,
)
def get_managed_tender_action_sla(
    action_id: str,
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
    sla_service: TenderSLAService = Depends(get_tender_sla_service),
) -> EVAAPIResponse:
    """Retrieve one managed action SLA record."""

    try:
        management_service.get_action(action_id)
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    record = sla_service.get_sla(action_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"SLA not found: {action_id}")
    return EVAAPIResponse(status="ok", data=tender_action_sla_to_dict(record))


@router.get(
    "/tenders/actions/managed/{action_id}/sla/escalations",
    response_model=EVAAPIResponse,
)
def get_managed_tender_action_sla_escalations(
    action_id: str,
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
    sla_service: TenderSLAService = Depends(get_tender_sla_service),
) -> EVAAPIResponse:
    """Retrieve SLA escalation events for one managed action."""

    try:
        management_service.get_action(action_id)
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    return EVAAPIResponse(
        status="ok",
        data={
            "escalations": [
                tender_action_escalation_to_dict(event)
                for event in sla_service.list_escalations(action_id)
            ]
        },
    )


@router.get("/tenders/actions/managed/{action_id}/audit", response_model=EVAAPIResponse)
def get_managed_tender_action_audit(
    action_id: str,
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
    audit_service: TenderActionAuditService = Depends(get_tender_action_audit_service),
) -> EVAAPIResponse:
    """Retrieve the complete audit timeline for a managed action."""

    try:
        action = management_service.get_action(action_id)
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    try:
        timeline = audit_service.get_action_timeline(action_id)
    except TenderActionAuditNotFoundError:
        timeline = TenderActionAuditTimeline(
            action_id=action.action_id,
            tender_reference=action.tender_reference,
            events=[],
        )
    return EVAAPIResponse(
        status="ok",
        data=tender_action_audit_timeline_to_dict(timeline),
    )


@router.get("/tenders/actions/managed/{action_id}", response_model=EVAAPIResponse)
def get_managed_tender_action(
    action_id: str,
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Retrieve a managed tender action record."""

    try:
        record = management_service.get_action(action_id)
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    return EVAAPIResponse(status="ok", data=tender_action_record_to_dict(record))


@router.get(
    "/tenders/actions/managed/{action_id}/events",
    response_model=EVAAPIResponse,
)
def get_managed_tender_action_events(
    action_id: str,
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Retrieve ordered managed tender action history events."""

    try:
        events = management_service.get_action_events(action_id)
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    return EVAAPIResponse(
        status="ok",
        data={"events": [tender_action_event_to_dict(event) for event in events]},
    )


@router.post(
    "/tenders/actions/managed/{action_id}/assign",
    response_model=EVAAPIResponse,
)
def assign_managed_tender_action(
    action_id: str,
    request: TenderActionAssignPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Assign or reassign a managed tender action."""

    try:
        record = management_service.assign_action(
            action_id,
            TenderActionAssignment(
                assigned_to=request.assigned_to,
                assigned_role=request.assigned_role,
            ),
            assigned_by=principal.actor_id,
        )
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    except TenderActionInvalidTransitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=tender_action_record_to_dict(record))


@router.post(
    "/tenders/actions/managed/{action_id}/acknowledge",
    response_model=EVAAPIResponse,
)
def acknowledge_managed_tender_action(
    action_id: str,
    request: TenderActionAcknowledgePayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Acknowledge a managed tender action."""

    try:
        record = management_service.acknowledge_action(
            action_id,
            acknowledged_by=principal.actor_id,
        )
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    except TenderActionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TenderActionInvalidTransitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=tender_action_record_to_dict(record))


@router.post("/tenders/actions/managed/{action_id}/start", response_model=EVAAPIResponse)
def start_managed_tender_action(
    action_id: str,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Start work on a managed tender action."""

    return _managed_action_transition(
        lambda item_id: management_service.start_action(
            item_id,
            performed_by=principal.actor_id,
        ),
        action_id,
    )


@router.post(
    "/tenders/actions/managed/{action_id}/resolve",
    response_model=EVAAPIResponse,
)
def resolve_managed_tender_action(
    action_id: str,
    request: TenderActionResolutionPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Resolve a managed tender action."""

    return _managed_action_transition(
        lambda item_id: management_service.resolve_action(
            item_id,
            resolution_note=request.resolution_note,
            performed_by=principal.actor_id,
        ),
        action_id,
    )


@router.post(
    "/tenders/actions/managed/{action_id}/dismiss",
    response_model=EVAAPIResponse,
)
def dismiss_managed_tender_action(
    action_id: str,
    request: TenderActionResolutionPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Dismiss a managed tender action."""

    return _managed_action_transition(
        lambda item_id: management_service.dismiss_action(
            item_id,
            resolution_note=request.resolution_note,
            performed_by=principal.actor_id,
        ),
        action_id,
    )


@router.post("/tenders/actions/managed/{action_id}/reopen", response_model=EVAAPIResponse)
def reopen_managed_tender_action(
    action_id: str,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Reopen a resolved or dismissed managed tender action."""

    return _managed_action_transition(
        lambda item_id: management_service.reopen_action(
            item_id,
            performed_by=principal.actor_id,
        ),
        action_id,
    )


@router.get("/tenders/actions/summary", response_model=EVAAPIResponse)
def get_tender_action_queue_summary(
    action_queue_service: TenderActionQueueService = Depends(
        get_tender_action_queue_service
    ),
) -> EVAAPIResponse:
    """Return aggregate counts for tenders requiring action."""

    return EVAAPIResponse(
        status="ok",
        data=tender_action_queue_summary_to_dict(
            action_queue_service.get_summary()
        ),
    )


@router.get("/tenders/actions", response_model=EVAAPIResponse)
def list_tender_actions(
    action_type: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    lifecycle_status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    action_queue_service: TenderActionQueueService = Depends(
        get_tender_action_queue_service
    ),
) -> EVAAPIResponse:
    """List tenders that require operational attention."""

    _validate_pagination(limit, offset)
    parsed_action_type = None
    if action_type is not None:
        try:
            parsed_action_type = TenderActionType(action_type)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid tender action_type filter.",
            ) from exc
    parsed_priority = None
    if priority is not None:
        try:
            parsed_priority = TenderActionPriority(priority)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid tender action priority filter.",
            ) from exc
    parsed_lifecycle_status = None
    if lifecycle_status is not None:
        try:
            parsed_lifecycle_status = TenderLifecycleStatus(lifecycle_status)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid tender lifecycle_status filter.",
            ) from exc
    result = action_queue_service.list_actions(
        action_type=parsed_action_type,
        priority=parsed_priority,
        lifecycle_status=parsed_lifecycle_status,
        search=search,
        limit=limit,
        offset=offset,
    )
    return EVAAPIResponse(status="ok", data=tender_action_queue_result_to_dict(result))


@router.get("/tenders", response_model=EVAAPIResponse)
def list_tenders(
    lifecycle_status: str | None = Query(default=None),
    start_at: str | None = Query(default=None),
    end_at: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    registry_service: TenderRegistryService = Depends(get_tender_registry_service),
) -> EVAAPIResponse:
    """List known tenders with their current lifecycle state."""

    _validate_pagination(limit, offset)
    parsed_start = _parse_optional_timestamp(start_at, "start_at")
    parsed_end = _parse_optional_timestamp(end_at, "end_at")
    if parsed_start and parsed_end and parsed_start > parsed_end:
        raise HTTPException(
            status_code=400,
            detail="start_at must be earlier than or equal to end_at.",
        )
    parsed_status = None
    if lifecycle_status is not None:
        try:
            parsed_status = TenderLifecycleStatus(lifecycle_status)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid tender lifecycle_status filter.",
            ) from exc
    result = registry_service.list_tenders(
        lifecycle_status=parsed_status,
        start_at=parsed_start.isoformat() if parsed_start else None,
        end_at=parsed_end.isoformat() if parsed_end else None,
        search=search,
        limit=limit,
        offset=offset,
    )
    return EVAAPIResponse(status="ok", data=tender_registry_result_to_dict(result))


def _dossier_filters(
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


@router.get("/tenders/overview", response_model=EVAAPIResponse)
def list_dossiers(
    filters: DossierFilters = Depends(_dossier_filters),
    sort: SortKey = Query(default="urgency"),
    descending: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    overview: TenderOverviewService = Depends(get_tender_overview_service),
) -> EVAAPIResponse:
    """List tenders and interviews in progress, with exact counts by stage."""

    return EVAAPIResponse(
        status="ok",
        data=overview.list_page(
            filters, sort=sort, descending=descending, limit=limit, offset=offset
        ),
    )


def _action_reader(principal: AuthenticatedPrincipal) -> ActionReader:
    return ActionReader(
        user_id=principal.user_id,
        names=frozenset(
            name for name in (principal.user_id, principal.email, principal.username) if name
        ),
        roles=frozenset(role.value for role in principal.roles),
    )


@router.get("/tenders/actions/reminders", response_model=EVAAPIResponse)
def list_my_reminders(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    actions: TenderActionOverviewService = Depends(get_tender_action_overview_service),
) -> EVAAPIResponse:
    """Remind the signed-in person of what is due within a day, or late. Nothing is sent."""

    return EVAAPIResponse(status="ok", data=actions.reminders(_action_reader(principal)))


@router.get("/tenders/actions/overview", response_model=EVAAPIResponse)
def list_actions_overview(
    scope: ActionScope = Query(default="mine"),
    view: ActionView = Query(default="todo"),
    search: str | None = Query(default=None, max_length=200),
    priority: TenderActionPriority | None = Query(default=None),
    due: ActionDue | None = Query(default=None),
    action_id: str | None = Query(default=None, max_length=300),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    actions: TenderActionOverviewService = Depends(get_tender_action_overview_service),
) -> EVAAPIResponse:
    """List the actions of the signed-in person, or of the team."""

    reader = _action_reader(principal)
    filters = ActionFilters(scope, view, search, priority, due, action_id)
    return EVAAPIResponse(
        status="ok", data=actions.list_page(reader, filters, limit=limit, offset=offset)
    )


@router.get("/tenders/export.csv")
def export_dossiers(
    filters: DossierFilters = Depends(_dossier_filters),
    sort: SortKey = Query(default="urgency"),
    descending: bool = Query(default=False),
    overview: TenderOverviewService = Depends(get_tender_overview_service),
) -> Response:
    """Export every tender matching the filters of the list."""

    content = overview.export_csv(filters, sort=sort, descending=descending)
    # The mark at the start lets Excel read the accents.
    return Response(
        content="\ufeff" + content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="appels-offres.csv"'},
    )


@router.get("/home", response_model=EVAAPIResponse)
def read_home(
    day_start: datetime | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    home: HomeService = Depends(get_home_service),
) -> EVAAPIResponse:
    """Return the home page of the signed-in person. Their session decides its content."""

    now = datetime.now(UTC)
    start = day_start or now
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    if day_start is None or not now - timedelta(hours=25) <= start <= now:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    permissions = principal.permissions
    return EVAAPIResponse(
        status="ok",
        data=home.build(
            HomeReader(
                user_id=principal.user_id,
                names=frozenset(
                    name
                    for name in (principal.user_id, principal.email, principal.username)
                    if name
                ),
                can_buy=Permission.ASSISTANT_USE.value in permissions,
                can_decide=Permission.VALIDATION_DECIDE.value in permissions,
                is_admin=Permission.ADMIN_ACCESS.value in permissions,
            ),
            actor_id=principal.actor_id,
            day_start=start,
        ),
    )


@router.get(
    "/integrations/status",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def read_connection_states(
    connections: list[dict[str, Any]] = Depends(get_connection_states),
) -> EVAAPIResponse:
    """Return the state of Gmail, the writing assistant and Microsoft 365."""

    return EVAAPIResponse(status="ok", data={"connections": connections})


@router.get("/tenders/summary", response_model=EVAAPIResponse)
def get_tender_portfolio_summary(
    registry_service: TenderRegistryService = Depends(get_tender_registry_service),
) -> EVAAPIResponse:
    """Return portfolio-level tender lifecycle metrics."""

    return EVAAPIResponse(
        status="ok",
        data=tender_portfolio_summary_to_dict(
            registry_service.get_portfolio_summary()
        ),
    )


@router.get("/tenders/{tender_reference}/audit", response_model=EVAAPIResponse)
def get_tender_action_audit_by_tender(
    tender_reference: str,
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
    audit_service: TenderActionAuditService = Depends(get_tender_action_audit_service),
) -> EVAAPIResponse:
    """Retrieve audit timelines for all managed actions in a tender."""

    _actions, total = management_service.list_actions(
        tender_reference=tender_reference,
        limit=1,
        offset=0,
    )
    if total == 0:
        raise HTTPException(
            status_code=404,
            detail=f"Tender audit not found: {tender_reference}",
        )
    actions, _total = management_service.list_actions(
        tender_reference=tender_reference,
        limit=total,
        offset=0,
    )
    event_timelines = {}
    try:
        event_timelines = {
            timeline.action_id: timeline
            for timeline in audit_service.get_tender_timeline(tender_reference)
        }
    except TenderActionAuditNotFoundError:
        event_timelines = {}
    timelines = [
        event_timelines.get(
            action.action_id,
            TenderActionAuditTimeline(
                action_id=action.action_id,
                tender_reference=action.tender_reference,
                events=[],
            ),
        )
        for action in sorted(actions, key=lambda item: item.action_id)
    ]
    return EVAAPIResponse(
        status="ok",
        data={
            "tender_reference": tender_reference,
            "timelines": [
                tender_action_audit_timeline_to_dict(timeline)
                for timeline in timelines
            ],
        },
    )


@router.get("/tenders/{tender_reference}/lifecycle", response_model=EVAAPIResponse)
def get_tender_lifecycle(
    tender_reference: str,
    lifecycle_service: TenderLifecycleService = Depends(
        get_tender_lifecycle_service
    ),
) -> EVAAPIResponse:
    """Return the current lifecycle summary for a tender reference."""

    try:
        summary = lifecycle_service.get_lifecycle_summary(tender_reference)
    except InvalidTenderReferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TenderLifecycleNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Tender lifecycle not found: {tender_reference}",
        ) from exc
    return EVAAPIResponse(status="ok", data=tender_lifecycle_summary_to_dict(summary))


@router.get("/tenders/{tender_reference}/trace", response_model=EVAAPIResponse)
def get_tender_lifecycle_trace(
    tender_reference: str,
    lifecycle_service: TenderLifecycleService = Depends(
        get_tender_lifecycle_service
    ),
) -> EVAAPIResponse:
    """Return the full lifecycle trace for a tender reference."""

    try:
        trace = lifecycle_service.get_lifecycle_trace(tender_reference)
    except InvalidTenderReferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TenderLifecycleNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Tender lifecycle not found: {tender_reference}",
        ) from exc
    return EVAAPIResponse(status="ok", data=tender_lifecycle_trace_to_dict(trace))


@router.post("/supplier/pipeline", response_model=EVAAPIResponse)
def run_supplier_pipeline(
    request: SupplierPipelineRequest,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_EVALUATE)
    ),
    mailbox_service: ProcurementMailboxService = Depends(
        get_procurement_mailbox_service
    ),
    extraction_service: SupplierResponseExtractionService = Depends(
        get_supplier_response_extraction_service
    ),
    evaluation_service: SupplierEvaluationService = Depends(
        get_supplier_evaluation_service
    ),
    ranking_service: SupplierRankingService = Depends(get_supplier_ranking_service),
    offer_repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
    offer_scoring: OfferScoringService = Depends(get_offer_scoring_service),
    validation_service: ValidationService = Depends(get_validation_service),
    history_repository: SQLiteSupplierPipelineRepository | None = Depends(
        get_supplier_pipeline_history_repository
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Run rule-based mailbox intake, extraction, evaluation, and ranking."""

    emails = [_email_payload_to_model(item) for item in request.emails]
    tracker = _SupplierPipelineRunTracker(
        history_repository,
        email_count=len(emails),
        validation_requested=request.require_validation,
    )
    tracker.event("pipeline_received", {"email_count": len(emails)})
    try:
        scan_result = mailbox_service.scan(emails)
        _refuse_tender_of_others(
            (item.tender_reference for item in scan_result.detected_supplier_submissions),
            principal,
            facts,
        )
        tracker.mark_mailbox_scan(
            procurement_email_count=len(scan_result.procurement_emails),
            detected_submission_count=len(scan_result.detected_supplier_submissions),
            ignored_email_count=len(scan_result.ignored_emails),
        )
        emails_by_id = {
            email.message_id: email for email in scan_result.procurement_emails
        }

        items: list[dict[str, Any]] = []
        evaluations = []
        for submission in scan_result.detected_supplier_submissions:
            tracker.event(
                "submission_detected",
                {
                    "message_id": submission.message_id,
                    "supplier_name": submission.supplier_name,
                    "supplier_email": submission.supplier_email,
                    "tender_reference": submission.tender_reference,
                },
            )
            extraction = extraction_service.extract(
                submission,
                email=emails_by_id.get(submission.message_id),
            )
            tracker.event(
                "extraction_completed",
                {
                    "message_id": extraction.draft.message_id,
                    "supplier_name": extraction.draft.supplier_name,
                    "missing_information": list(extraction.draft.missing_information),
                    "confidence_score": extraction.draft.confidence_score,
                },
            )
            evaluation = evaluation_service.evaluate(extraction.draft)
            evaluations.append(evaluation)
            tracker.event(
                "evaluation_completed",
                {
                    "message_id": evaluation.message_id,
                    "supplier_name": evaluation.supplier_name,
                    "overall_score": evaluation.overall_score,
                },
            )
            items.append(
                {
                    "submission": _to_jsonable(submission),
                    "response_draft": _to_jsonable(extraction.draft),
                    "evaluation": _to_jsonable(evaluation),
                }
            )

        ranking_result = ranking_service.rank(evaluations)
        ranking_snapshot = _to_jsonable(ranking_result)
        award_recommendation_snapshot = _to_jsonable(ranking_result.recommendation)
        tracker.mark_ranking(
            supplier_count=len(evaluations),
            ranking_snapshot=ranking_snapshot,
            award_recommendation_snapshot=award_recommendation_snapshot,
            best_supplier_name=(
                ranking_result.best_supplier.supplier_name
                if ranking_result.best_supplier
                else None
            ),
            best_supplier_email=(
                ranking_result.best_supplier.supplier_email
                if ranking_result.best_supplier
                else None
            ),
            tender_reference=_supplier_pipeline_tender_reference(ranking_result),
        )
        if history_repository is not None:
            # The run now exists: its tender can be found by reference.
            intake = OfferIntake(
                extractor=get_gmail_supplier_response_extraction_service(),
                repository=offer_repository,
                resolver=TenderResolutionService(history_repository),
            )
            for submission in scan_result.detected_supplier_submissions:
                email = emails_by_id.get(submission.message_id)
                if email is not None:
                    intake.store(email, submission, tracker.pipeline_run_id)
        response_data: dict[str, Any] = {
            "pipeline_run_id": tracker.pipeline_run_id,
            "mailbox_intake": {
                "procurement_email_count": len(scan_result.procurement_emails),
                "detected_submission_count": len(
                    scan_result.detected_supplier_submissions
                ),
                "ignored_email_count": len(scan_result.ignored_emails),
                "procurement_emails": _to_jsonable(scan_result.procurement_emails),
                "ignored_emails": _to_jsonable(scan_result.ignored_emails),
            },
            "supplier_pipeline": items,
            "ranking_result": ranking_snapshot,
            "award_recommendation": award_recommendation_snapshot,
        }

        if request.require_validation:
            tender_reference = _supplier_pipeline_tender_reference(ranking_result)
            sheet = offer_scoring.sheet(tender_reference) if tender_reference else None
            validation_record = validation_service.create_validation_record(
                ValidationRequest(
                    target_id=_supplier_pipeline_validation_target(ranking_result),
                    validation_type=(
                        request.validation_type or "supplier_award_recommendation"
                    ),
                    requested_by=principal.actor_id,
                    summary="Validate supplier ranking and award recommendation.",
                    eva_response={
                        "ranking_result": response_data["ranking_result"],
                        "award_recommendation": response_data["award_recommendation"],
                        # With points in the document, only they propose a supplier.
                        **(
                            {"offer_scoring": sheet}
                            if sheet and sheet["state"] == "ready"
                            else {}
                        ),
                    },
                    metadata={
                        "source": "supplier_pipeline",
                        "tender_reference": tender_reference,
                        "pipeline_run_id": tracker.pipeline_run_id,
                        "requested_by_user_id": principal.user_id,
                        "request_body_requested_by": request.requested_by,
                        "detected_submission_count": len(
                            scan_result.detected_supplier_submissions
                        ),
                    },
                )
            )
            response_data["validation"] = record_to_dict(validation_record)
            tracker.mark_validation_created(validation_record.validation_id)

        tracker.complete()
        _align_actions(management_service)
        return EVAAPIResponse(
            status="ok",
            data=response_data,
        )
    except Exception as exc:
        tracker.fail(exc)
        raise


@router.post("/supplier/award-decision", response_model=EVAAPIResponse)
def create_supplier_award_decision(
    request: SupplierAwardDecisionPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.VALIDATION_DECIDE)
    ),
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
    validation_service: ValidationService = Depends(get_validation_service),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Record a final supplier award decision after approved validation."""

    try:
        decision_status = AwardDecisionStatus(request.decision_status)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid decision_status. Expected one of: awarded, "
                "negotiation_required, rejected, tender_relaunched, cancelled."
            ),
        ) from exc

    try:
        _refuse_own_request(validation_service, request.validation_id, principal)
        record = decision_service.create_decision(
            SupplierAwardDecision(
                validation_id=request.validation_id,
                pipeline_run_id=request.pipeline_run_id,
                selected_supplier_name=request.selected_supplier_name,
                selected_supplier_email=request.selected_supplier_email,
                tender_reference=request.tender_reference,
                decided_by=principal.actor_id,
                decision_status=decision_status,
                comments=request.comments,
                metadata={
                    **request.metadata,
                    "decided_by_user_id": principal.user_id,
                    "decided_by_name": principal.username or principal.actor_id,
                    "request_body_decided_by": request.decided_by,
                },
            )
        )
    except ValidationRecordNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Validation record not found: {request.validation_id}",
        ) from exc
    except ValidationNotApprovedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DuplicateAwardDecisionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PipelineValidationMismatchError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InvalidAwardDecisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    _align_actions(management_service, principal)
    return EVAAPIResponse(status="ok", data=award_decision_to_dict(record))


@router.get("/supplier/award-decisions", response_model=EVAAPIResponse)
def list_supplier_award_decisions(
    tender_reference: str | None = Query(default=None),
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """List final supplier award decisions stored in memory."""

    decisions = (
        decision_service.get_decisions_by_tender_reference(tender_reference)
        if tender_reference
        else decision_service.list_decisions()
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "decisions": [award_decision_to_dict(record) for record in decisions]
        },
    )


@router.get(
    "/supplier/award-decisions/by-validation/{validation_id}",
    response_model=EVAAPIResponse,
)
def get_supplier_award_decision_by_validation(
    validation_id: str,
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """Retrieve a final supplier award decision by validation ID."""

    try:
        record = decision_service.get_decision_by_validation_id(validation_id)
    except AwardDecisionNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Award decision not found for validation: {validation_id}",
        ) from exc
    return EVAAPIResponse(status="ok", data=award_decision_to_dict(record))


@router.get(
    "/supplier/award-decisions/by-pipeline-run/{pipeline_run_id}",
    response_model=EVAAPIResponse,
)
def get_supplier_award_decision_by_pipeline_run(
    pipeline_run_id: str,
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """Retrieve a final supplier award decision by supplier pipeline run ID."""

    try:
        record = decision_service.get_decision_by_pipeline_run_id(pipeline_run_id)
    except AwardDecisionNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Award decision not found for pipeline run: {pipeline_run_id}",
        ) from exc
    return EVAAPIResponse(status="ok", data=award_decision_to_dict(record))


@router.get("/supplier/award-decisions/{decision_id}", response_model=EVAAPIResponse)
def get_supplier_award_decision(
    decision_id: str,
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """Retrieve a final supplier award decision by ID."""

    try:
        record = decision_service.get_decision(decision_id)
    except AwardDecisionNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Award decision not found: {decision_id}",
        ) from exc
    return EVAAPIResponse(status="ok", data=award_decision_to_dict(record))


@router.get("/validations", response_model=EVAAPIResponse)
def list_validations(
    group: Literal["pending", "decided"] = Query(default="pending"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.VALIDATION_DECIDE)
    ),
    approvals: ApprovalListService = Depends(get_approval_list_service),
) -> EVAAPIResponse:
    """List the decisions to take, oldest first, or those already taken."""

    return EVAAPIResponse(
        status="ok",
        data=approvals.list_approvals(
            group,
            user_id=principal.user_id,
            actor_id=principal.actor_id,
            limit=limit,
            offset=offset,
        ),
    )


@router.post("/validation/request", response_model=EVAAPIResponse)
def create_validation_request(
    request: ValidationRequestPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.VALIDATION_REQUEST)
    ),
    validation_service: ValidationService = Depends(get_validation_service),
) -> EVAAPIResponse:
    """Create an explicit pending human validation request."""

    if request.validation_type == SPECIFICATION_VALIDATION:
        raise HTTPException(
            status_code=400, detail="Submit the specification version to request its approval."
        )
    if request.validation_type == SUPPLIER_CHOICE_VALIDATION:
        raise HTTPException(
            status_code=400, detail="Ask for this decision from the offers of the tender."
        )
    record = validation_service.create_validation_record(
        ValidationRequest(
            target_id=request.target_id,
            validation_type=request.validation_type,
            requested_by=principal.actor_id,
            summary=request.summary,
            eva_response=request.eva_response,
            metadata={
                **request.metadata,
                "requested_by_user_id": principal.user_id,
                "request_body_requested_by": request.requested_by,
            },
        )
    )
    return EVAAPIResponse(status="ok", data=record_to_dict(record))


@router.post("/validation/{validation_id}/decision", response_model=EVAAPIResponse)
def update_validation_decision(
    validation_id: str,
    decision: ValidationDecisionPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.VALIDATION_DECIDE)
    ),
    validation_service: ValidationService = Depends(get_validation_service),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Record an explicit human validation decision."""

    try:
        status = ValidationStatus(decision.status)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid validation status. Expected one of: approved, "
                "changes_requested, rejected."
            ),
        ) from exc

    record = _record_decision(
        validation_service,
        validation_id,
        status,
        principal,
        comments=decision.comments,
        changes_requested=decision.changes_requested,
        metadata={**decision.metadata, "request_body_decided_by": decision.decided_by},
    )
    _align_actions(management_service, principal)
    return EVAAPIResponse(status="ok", data=record_to_dict(record))


@router.get("/validation/{validation_id}", response_model=EVAAPIResponse)
def get_validation_record(
    validation_id: str,
    validation_service: ValidationService = Depends(get_validation_service),
) -> EVAAPIResponse:
    """Retrieve a human validation record."""

    try:
        record = validation_service.get_validation_record(validation_id)
    except ValidationRecordNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Validation record not found: {validation_id}",
        ) from exc
    return EVAAPIResponse(status="ok", data=record_to_dict(record))


def _generation_job_of_session(
    repository: SQLiteAISpecificationRepository, session_id: str, job_id: str
) -> AIGenerationJob:
    job = repository.get_job(job_id)
    if job is None or job.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Generation job not found: {job_id}")
    return job


def _generation_blocked(error: AIGenerationBlockedError) -> EVAAPIResponse:
    return EVAAPIResponse(
        status="ok",
        data={
            "generation_allowed": False,
            "blocking_reasons": [
                blocker.model_dump(mode="json") for blocker in error.gate.blocking_reasons
            ],
        },
    )


def _as_actor(request: Any, principal: AuthenticatedPrincipal) -> Any:
    """Attribute a procurement request to the signed-in user."""

    return request.model_copy(update={"user_id": principal.actor_id})


def _record_decision(
    validation_service: ValidationService,
    validation_id: str,
    status: ValidationStatus,
    principal: AuthenticatedPrincipal,
    *,
    comments: str = "",
    changes_requested: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> ValidationRecord:
    """Record the only decision of a request, in the name of the signed-in person."""

    try:
        _refuse_own_request(validation_service, validation_id, principal)
        return validation_service.update_validation_decision(
            validation_id,
            ValidationDecision(
                status=status,
                decided_by=principal.actor_id,
                decided_by_user_id=principal.user_id,
                decided_by_name=principal.username or principal.actor_id,
                comments=comments,
                changes_requested=changes_requested or [],
                metadata={**(metadata or {}), "decided_by_user_id": principal.user_id},
            ),
        )
    except ValidationRecordNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail=f"Validation record not found: {validation_id}"
        ) from exc
    except InvalidValidationDecisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValidationAlreadyDecidedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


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
    _align_actions(service)


def _align_actions(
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


def _refuse_own_request(
    validation_service: ValidationService,
    validation_id: str,
    principal: AuthenticatedPrincipal,
) -> None:
    """Enforce separation of duties between requester and validator."""

    record = validation_service.get_validation_record(validation_id)
    if is_own_request(record, user_id=principal.user_id, actor_id=principal.actor_id):
        raise HTTPException(status_code=403, detail=OWN_REQUEST_DETAIL)


def _call_service(method: Any, text: str) -> EVAAPIResponse:
    try:
        response = method(text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LLMTimeoutError as exc:
        raise HTTPException(
            status_code=504,
            detail=(
                "The NVIDIA LLM request timed out. Increase "
                "LLM_TIMEOUT_SECONDS or try again later."
            ),
        ) from exc
    except LLMProviderError as exc:
        raise HTTPException(
            status_code=502,
            detail="The configured LLM provider could not complete the request.",
        ) from exc
    return EVAAPIResponse(status="ok", data=_serialize_response(response))


def _email_payload_to_model(payload: Any) -> EmailMessage:
    return EmailMessage(
        message_id=payload.message_id,
        sender=payload.sender,
        recipients=list(payload.recipients),
        subject=payload.subject,
        body=payload.body,
        received_at=payload.received_at,
        attachments=[
            EmailAttachment(
                filename=item.filename,
                content_type=item.content_type,
                size_bytes=item.size_bytes,
            )
            for item in payload.attachments
        ],
        headers=dict(payload.headers),
    )


def _persistence_health(database: Any) -> dict[str, Any]:
    try:
        healthy = database.health_check()
    except PersistenceError as exc:
        return {
            "status": "unavailable",
            "error": str(exc),
        }
    return {
        "status": "ok" if healthy else "unavailable",
    }


def _configuration_readiness() -> dict[str, Any]:
    """Return non-secret runtime readiness for real Gmail/PubSub smoke tests."""

    gmail_oauth_required = [
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "GMAIL_OAUTH_REDIRECT_URI",
    ]
    gmail_watch_required = [
        "GMAIL_PUBSUB_TOPIC_NAME",
        "GMAIL_PUBSUB_SUBSCRIPTION_NAME",
        "GMAIL_PUBSUB_WEBHOOK_URL",
    ]
    pubsub_oidc_required = [
        "GMAIL_PUBSUB_OIDC_AUDIENCE",
        "GMAIL_PUBSUB_PUSH_SERVICE_ACCOUNT_EMAIL",
    ]
    application_required = [
        "EVA_DATABASE_PATH",
        "EVA_CORS_ORIGINS",
    ]
    oauth_missing = _missing_env(gmail_oauth_required)
    watch_missing = _missing_env(gmail_watch_required)
    oidc_missing = _missing_env(pubsub_oidc_required)
    app_missing = _missing_env(application_required)
    background_disabled = _truthy_env("EVA_DISABLE_BACKGROUND_TASKS")
    return {
        "gmail_oauth": _readiness_status(oauth_missing),
        "gmail_watch": _readiness_status(watch_missing),
        "pubsub": _readiness_status(watch_missing),
        "oidc": _readiness_status(oidc_missing),
        "background_maintenance": "disabled" if background_disabled else "enabled",
        "application": _readiness_status(app_missing),
        "frontend": {
            "status": "ready"
            if os.getenv("VITE_EVA_API_BASE_URL", "").strip()
            else "local_default",
        },
        "missing": {
            "gmail_oauth": oauth_missing,
            "gmail_watch": watch_missing,
            "pubsub": watch_missing,
            "oidc": oidc_missing,
            "application": app_missing,
        },
    }


def _missing_env(names: list[str]) -> list[str]:
    return [name for name in names if not os.getenv(name, "").strip()]


def _readiness_status(missing: list[str]) -> str:
    return "ready" if not missing else "missing_configuration"


def _truthy_env(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _validate_pagination(limit: int, offset: int) -> None:
    if limit < 1 or limit > MAX_RUN_HISTORY_LIMIT:
        raise HTTPException(
            status_code=400,
            detail="limit must be between 1 and 200.",
        )
    if offset < 0:
        raise HTTPException(
            status_code=400,
            detail="offset must be greater than or equal to 0.",
        )


def _parse_optional_timestamp(value: str | None, field_name: str) -> datetime | None:
    if value is None:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"{field_name} must be a valid ISO-8601 timestamp.",
        ) from exc


def _parse_action_state(value: str | None) -> TenderActionState | None:
    if value is None:
        return None
    try:
        return TenderActionState(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid tender action state filter.",
        ) from exc


def _parse_action_priority(value: str | None) -> TenderActionPriority | None:
    if value is None:
        return None
    try:
        return TenderActionPriority(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid tender action priority filter.",
        ) from exc


def _parse_action_type(value: str | None) -> TenderActionType | None:
    if value is None:
        return None
    try:
        return TenderActionType(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid tender action_type filter.",
        ) from exc


def _parse_reminder_state(value: str | None) -> TenderActionReminderState | None:
    if value is None:
        return None
    try:
        return TenderActionReminderState(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid tender action reminder state filter.",
        ) from exc


def _parse_reminder_type(value: str | None) -> TenderActionReminderType | None:
    if value is None:
        return None
    try:
        return TenderActionReminderType(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid tender action reminder_type filter.",
        ) from exc


def _parse_sla_status(value: str | None) -> TenderSLAStatus | None:
    if value is None:
        return None
    try:
        return TenderSLAStatus(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid tender action SLA status filter.",
        ) from exc


def _managed_action_transition(method: Any, action_id: str) -> EVAAPIResponse:
    try:
        record = method(action_id)
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    except TenderActionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TenderActionInvalidTransitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=tender_action_record_to_dict(record))


def _tender_action_record_with_sla_to_dict(
    record: Any,
    sla_by_action_id: dict[str, Any],
) -> dict[str, Any]:
    data = tender_action_record_to_dict(record)
    sla = sla_by_action_id.get(record.action_id)
    data["sla_status"] = sla.status.value if sla is not None else None
    data["escalation_level"] = sla.escalation_level if sla is not None else None
    data["due_at"] = sla.due_at if sla is not None else record.metadata.get("due_at")
    return data


def _raise_action_not_found(action_id: str, exc: Exception) -> None:
    raise HTTPException(status_code=404, detail=f"Action not found: {action_id}") from exc


def _raise_reminder_not_found(reminder_id: str, exc: Exception) -> None:
    raise HTTPException(
        status_code=404,
        detail=f"Reminder not found: {reminder_id}",
    ) from exc


def _pagination(
    limit: int,
    offset: int,
    returned: int,
    total: int,
) -> dict[str, Any]:
    return {
        "limit": limit,
        "offset": offset,
        "returned": returned,
        "total": total,
        "has_more": offset + returned < total,
    }


def _supplier_pipeline_validation_target(ranking_result: Any) -> str:
    best_supplier = ranking_result.best_supplier
    if best_supplier is not None:
        if best_supplier.supplier_name:
            return f"supplier:{best_supplier.supplier_name}"
        if best_supplier.supplier_email:
            return f"supplier:{best_supplier.supplier_email}"
    for item in ranking_result.ranking:
        if item.tender_reference:
            return f"tender:{item.tender_reference}"
    return "supplier_pipeline:no_detected_submissions"


def _supplier_pipeline_tender_reference(ranking_result: Any) -> str | None:
    best_supplier = ranking_result.best_supplier
    if best_supplier is not None and best_supplier.tender_reference:
        return best_supplier.tender_reference
    for item in ranking_result.ranking:
        if item.tender_reference:
            return item.tender_reference
    return None


def _supplier_pipeline_run_response(
    run: SupplierPipelineRun,
    decision_service: SupplierAwardDecisionService,
) -> dict[str, Any]:
    data = supplier_pipeline_run_to_dict(run)
    decision = _decision_for_pipeline_run(decision_service, run.pipeline_run_id)
    data["final_decision_id"] = (
        decision["decision_id"] if decision is not None else None
    )
    data["final_decision_status"] = (
        decision["decision_status"] if decision is not None else None
    )
    data["selected_supplier_name"] = (
        decision["selected_supplier_name"] if decision is not None else None
    )
    data["decided_by"] = decision["decided_by"] if decision is not None else None
    return data


def _decision_for_pipeline_run(
    decision_service: SupplierAwardDecisionService,
    pipeline_run_id: str,
) -> dict[str, Any] | None:
    try:
        record = decision_service.get_decision_by_pipeline_run_id(pipeline_run_id)
    except AwardDecisionNotFoundError:
        return None
    return award_decision_to_dict(record)


def _use_langgraph_workflow() -> bool:
    return _env_flag("USE_LANGGRAPH_WORKFLOW", default=False)


def _use_specification_workflow() -> bool:
    return _env_flag("USE_LANGGRAPH_SPECIFICATION_WORKFLOW", default=False)


def _use_supplier_comparison_workflow() -> bool:
    return _env_flag("USE_LANGGRAPH_SUPPLIER_COMPARISON_WORKFLOW", default=False)


def _use_recommendation_workflow() -> bool:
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


def _serialize_response(response: EVAResponse) -> dict[str, Any]:
    return _to_jsonable(response)


def _to_jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _to_jsonable(item) for key, item in asdict(value).items()}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {key: _to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(item) for item in value]
    return value


class _SupplierPipelineRunTracker:
    def __init__(
        self,
        repository: SQLiteSupplierPipelineRepository | None,
        *,
        email_count: int,
        validation_requested: bool,
    ) -> None:
        self.repository = repository
        self.pipeline_run_id = str(uuid.uuid4())
        self.sequence = 0
        now = _utc_now()
        self.run = SupplierPipelineRun(
            pipeline_run_id=self.pipeline_run_id,
            email_count=email_count,
            procurement_email_count=0,
            detected_submission_count=0,
            ignored_email_count=0,
            supplier_count=0,
            best_supplier_name=None,
            best_supplier_email=None,
            tender_reference=None,
            ranking_snapshot=None,
            award_recommendation_snapshot=None,
            validation_requested=validation_requested,
            validation_id=None,
            status=SupplierPipelineRunStatus.STARTED,
            error_type=None,
            error_message=None,
            created_at=now,
            updated_at=now,
        )
        if self.repository is not None:
            self.repository.save_run(self.run)

    def mark_mailbox_scan(
        self,
        *,
        procurement_email_count: int,
        detected_submission_count: int,
        ignored_email_count: int,
    ) -> None:
        self.run = replace(
            self.run,
            procurement_email_count=procurement_email_count,
            detected_submission_count=detected_submission_count,
            ignored_email_count=ignored_email_count,
            updated_at=_utc_now(),
        )
        self._update()
        self.event(
            "mailbox_scan_completed",
            {
                "procurement_email_count": procurement_email_count,
                "detected_submission_count": detected_submission_count,
                "ignored_email_count": ignored_email_count,
            },
        )

    def mark_ranking(
        self,
        *,
        supplier_count: int,
        ranking_snapshot: dict[str, Any],
        award_recommendation_snapshot: dict[str, Any],
        best_supplier_name: str | None,
        best_supplier_email: str | None,
        tender_reference: str | None,
    ) -> None:
        self.run = replace(
            self.run,
            supplier_count=supplier_count,
            best_supplier_name=best_supplier_name,
            best_supplier_email=best_supplier_email,
            tender_reference=tender_reference,
            ranking_snapshot=ranking_snapshot,
            award_recommendation_snapshot=award_recommendation_snapshot,
            updated_at=_utc_now(),
        )
        self._update()
        self.event(
            "ranking_completed",
            {
                "supplier_count": supplier_count,
                "best_supplier_name": best_supplier_name,
                "tender_reference": tender_reference,
            },
        )

    def mark_validation_created(self, validation_id: str) -> None:
        self.run = replace(
            self.run,
            validation_id=validation_id,
            updated_at=_utc_now(),
        )
        self._update()
        self.event("validation_created", {"validation_id": validation_id})

    def complete(self) -> None:
        self.run = replace(
            self.run,
            status=SupplierPipelineRunStatus.COMPLETED,
            updated_at=_utc_now(),
        )
        self._update()
        self.event(
            "pipeline_completed",
            {
                "supplier_count": self.run.supplier_count,
                "validation_id": self.run.validation_id,
            },
        )

    def fail(self, exc: Exception) -> None:
        self.run = replace(
            self.run,
            status=SupplierPipelineRunStatus.FAILED,
            error_type=type(exc).__name__,
            error_message=str(exc),
            updated_at=_utc_now(),
        )
        self._update()
        self.event(
            "pipeline_failed",
            {
                "error_type": type(exc).__name__,
                "error_message": str(exc),
            },
        )

    def event(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.repository is None:
            return
        self.sequence += 1
        self.repository.save_event(
            SupplierPipelineEvent(
                event_id=str(uuid.uuid4()),
                pipeline_run_id=self.pipeline_run_id,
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
