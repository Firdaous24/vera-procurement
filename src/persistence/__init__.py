"""Persistence repositories for EVA."""

from .award_decision_repository import SQLiteAwardDecisionRepository
from .ai_specification_repository import (
    SQLiteAISpecificationRepository,
    ai_generation_job_to_dict,
    ai_specification_run_summary,
    ai_specification_run_to_dict,
    ai_section_review_to_dict,
)
from .database import DEFAULT_DATABASE_PATH, EVADatabase, PersistenceError
from .gmail_oauth_repository import (
    SQLiteGmailOAuthStateRepository,
    SQLiteGmailOAuthTokenRepository,
    gmail_oauth_state_to_dict,
    gmail_oauth_token_to_safe_dict,
)
from .gmail_supplier_response_repository import SQLiteGmailSupplierResponseRepository
from .gmail_supplier_evaluation_repository import SQLiteGmailSupplierEvaluationRepository
from .gmail_supplier_comparison_repository import SQLiteGmailSupplierComparisonRepository
from .gmail_award_recommendation_repository import SQLiteGmailAwardRecommendationRepository
from .gmail_inbox_processing_repository import SQLiteGmailInboxProcessingRepository
from .gmail_watch_repository import SQLiteGmailWatchRepository
from .microsoft_graph_notification_repository import (
    SQLiteMicrosoftGraphNotificationRepository,
    incoming_supplier_email_notification_to_dict,
)
from .orchestration_repository import (
    SQLiteOrchestrationRepository,
    orchestration_event_to_dict,
    orchestration_run_to_dict,
    run_cleanup_result_to_dict,
)
from .eva_workflow_repository import (
    SQLiteEVAWorkflowRepository,
    eva_workflow_event_to_dict,
    eva_workflow_state_to_dict,
)
from .procurement_session_repository import SQLiteProcurementSessionRepository
from .procurement_learning_repository import SQLiteProcurementLearningRepository
from .supplier_pipeline_repository import (
    SQLiteSupplierPipelineRepository,
    supplier_pipeline_event_to_dict,
    supplier_pipeline_run_to_dict,
)
from .tender_action_repository import (
    SQLiteTenderActionRepository,
    tender_action_event_to_dict,
    tender_action_record_to_dict,
)
from .tender_action_audit_repository import (
    SQLiteTenderActionAuditRepository,
    tender_action_audit_event_to_dict,
    tender_action_audit_timeline_to_dict,
)
from .tender_action_reminder_repository import (
    SQLiteTenderActionReminderRepository,
    tender_action_reminder_event_to_dict,
    tender_action_reminder_record_to_dict,
)
from .tender_facts_repository import SQLiteTenderFactsRepository
from .tender_sla_repository import (
    SQLiteTenderSLARepository,
    tender_action_escalation_to_dict,
    tender_action_sla_to_dict,
)
from .validation_repository import SQLiteValidationRepository

__all__ = [
    "DEFAULT_DATABASE_PATH",
    "EVADatabase",
    "PersistenceError",
    "SQLiteAISpecificationRepository",
    "SQLiteAwardDecisionRepository",
    "SQLiteGmailOAuthStateRepository",
    "SQLiteGmailOAuthTokenRepository",
    "SQLiteGmailSupplierResponseRepository",
    "SQLiteGmailSupplierEvaluationRepository",
    "SQLiteGmailSupplierComparisonRepository",
    "SQLiteGmailAwardRecommendationRepository",
    "SQLiteGmailInboxProcessingRepository",
    "SQLiteGmailWatchRepository",
    "SQLiteEVAWorkflowRepository",
    "SQLiteMicrosoftGraphNotificationRepository",
    "SQLiteOrchestrationRepository",
    "SQLiteProcurementLearningRepository",
    "SQLiteProcurementSessionRepository",
    "SQLiteSupplierPipelineRepository",
    "SQLiteTenderActionRepository",
    "SQLiteTenderActionAuditRepository",
    "SQLiteTenderActionReminderRepository",
    "SQLiteTenderFactsRepository",
    "SQLiteTenderSLARepository",
    "SQLiteValidationRepository",
    "ai_generation_job_to_dict",
    "ai_specification_run_summary",
    "ai_specification_run_to_dict",
    "ai_section_review_to_dict",
    "gmail_oauth_state_to_dict",
    "gmail_oauth_token_to_safe_dict",
    "eva_workflow_event_to_dict",
    "eva_workflow_state_to_dict",
    "incoming_supplier_email_notification_to_dict",
    "orchestration_event_to_dict",
    "orchestration_run_to_dict",
    "run_cleanup_result_to_dict",
    "supplier_pipeline_event_to_dict",
    "supplier_pipeline_run_to_dict",
    "tender_action_audit_event_to_dict",
    "tender_action_audit_timeline_to_dict",
    "tender_action_escalation_to_dict",
    "tender_action_event_to_dict",
    "tender_action_record_to_dict",
    "tender_action_reminder_event_to_dict",
    "tender_action_reminder_record_to_dict",
    "tender_action_sla_to_dict",
]
