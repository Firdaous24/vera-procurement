"""Deterministic automatic Gmail inbox processing orchestration."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import uuid4

from src.integrations.gmail.award_recommendation import (
    AwardRecommendationService,
    GmailAwardRecommendationValidationError,
    gmail_award_recommendation_to_dict,
)
from src.integrations.gmail.classifier import (
    SupplierEmailClassifier,
    gmail_supplier_email_classification_to_dict,
)
from src.integrations.gmail.document_extractor import (
    GmailDocumentExtractionError,
    GmailDocumentExtractionService,
)
from src.integrations.gmail.mailbox import (
    GmailMailboxError,
    GmailMailboxService,
    gmail_message_summary_to_dict,
)
from src.integrations.gmail.models import (
    GmailDocumentExtractionResult,
    GmailFullMessage,
    GmailInboxProcessingMessageResult,
    GmailInboxProcessingRun,
    GmailInboxProcessingStage,
    GmailInboxProcessingTenderResult,
    GmailMessageSummary,
    GmailSupplierResponseEvaluation,
    GmailSupplierResponseField,
)
from src.integrations.gmail.supplier_comparison import (
    GmailSupplierComparisonValidationError,
    SupplierComparisonService,
    gmail_supplier_comparison_to_dict,
)
from src.integrations.gmail.supplier_response import (
    SupplierResponseExtractionService,
    gmail_supplier_response_extraction_to_dict,
)
DEFAULT_GMAIL_MAX_PROCESSING_MESSAGES = 100
DEFAULT_GMAIL_PROCESSING_QUERY_MAX_CHARS = 500
DEFAULT_GMAIL_PROCESSING_ERROR_MAX_CHARS = 500
DEFAULT_GMAIL_PROCESSING_PIPELINE_VERSION = "v1"

MIN_GMAIL_MAX_PROCESSING_MESSAGES = 1
MAX_GMAIL_MAX_PROCESSING_MESSAGES = 500
MIN_GMAIL_PROCESSING_QUERY_MAX_CHARS = 1
MAX_GMAIL_PROCESSING_QUERY_MAX_CHARS = 2000
MIN_GMAIL_PROCESSING_ERROR_MAX_CHARS = 100
MAX_GMAIL_PROCESSING_ERROR_MAX_CHARS = 2000
SAFE_IDENTIFIER_MAX_LENGTH = 200

MESSAGE_STATUSES = {
    "pending",
    "processing",
    "completed",
    "completed_with_warnings",
    "skipped",
    "failed",
}
RUN_STATUSES = {
    "completed",
    "completed_with_warnings",
    "partially_failed",
    "failed",
    "dry_run_completed",
}
GMAIL_INBOX_PROCESSING_MESSAGE_STATUSES = MESSAGE_STATUSES
GMAIL_INBOX_PROCESSING_RUN_STATUSES = RUN_STATUSES

STAGE_INBOX_METADATA = "inbox_metadata"
STAGE_SUPPLIER_CLASSIFICATION = "supplier_classification"
STAGE_FULL_MESSAGE = "full_message"
STAGE_ATTACHMENTS = "attachments"
STAGE_DOCUMENT_EXTRACTION = "document_extraction"
STAGE_SUPPLIER_RESPONSE_EXTRACTION = "supplier_response_extraction"
STAGE_SUPPLIER_EVALUATION = "supplier_evaluation"
STAGE_SUPPLIER_COMPARISON = "supplier_comparison"
STAGE_AWARD_RECOMMENDATION = "award_recommendation"
MUTATION_STAGES = [
    STAGE_ATTACHMENTS,
    STAGE_DOCUMENT_EXTRACTION,
    STAGE_SUPPLIER_RESPONSE_EXTRACTION,
    STAGE_SUPPLIER_EVALUATION,
    STAGE_SUPPLIER_COMPARISON,
    STAGE_AWARD_RECOMMENDATION,
]


class GmailInboxProcessingError(RuntimeError):
    """Raised when Gmail inbox processing cannot be completed safely."""


class GmailInboxProcessingConfigurationError(GmailInboxProcessingError):
    """Raised when Gmail inbox processing configuration is invalid."""


@dataclass(frozen=True)
class GmailInboxProcessingRequest:
    """Validated request for manual deterministic Gmail inbox processing."""

    message_ids: list[str]
    query: str | None = None
    max_messages: int = DEFAULT_GMAIL_MAX_PROCESSING_MESSAGES
    tender_reference: str | None = None
    dry_run: bool = False
    force_reprocess: bool = False


@dataclass(frozen=True)
class GmailInboxProcessingConfig:
    """Validated Gmail inbox processing limits."""

    max_processing_messages: int = DEFAULT_GMAIL_MAX_PROCESSING_MESSAGES
    query_max_chars: int = DEFAULT_GMAIL_PROCESSING_QUERY_MAX_CHARS
    error_max_chars: int = DEFAULT_GMAIL_PROCESSING_ERROR_MAX_CHARS
    pipeline_version: str = DEFAULT_GMAIL_PROCESSING_PIPELINE_VERSION
    account_identity: str = "gmail-default"


class GmailInboxProcessingRepository(Protocol):
    """Persistence protocol for Gmail inbox processing history."""

    def save_run(self, run: GmailInboxProcessingRun) -> GmailInboxProcessingRun:
        """Persist a processing run."""

    def get_run(self, processing_run_id: str) -> GmailInboxProcessingRun | None:
        """Return one run by ID."""

    def list_runs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        processing_status: str | None = None,
        tender_reference: str | None = None,
    ) -> list[GmailInboxProcessingRun]:
        """List runs."""

    def count_runs(
        self,
        *,
        processing_status: str | None = None,
        tender_reference: str | None = None,
    ) -> int:
        """Count runs."""

    def save_message(
        self,
        message: GmailInboxProcessingMessageResult,
    ) -> GmailInboxProcessingMessageResult:
        """Persist one message result."""

    def get_latest_message_by_identity(
        self,
        processing_identity: str,
    ) -> GmailInboxProcessingMessageResult | None:
        """Return latest result for a deterministic processing identity."""

    def list_messages_by_message_id(
        self,
        message_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[GmailInboxProcessingMessageResult]:
        """Return processing history for one Gmail message ID."""

    def count_messages_by_message_id(self, message_id: str) -> int:
        """Count processing history for one Gmail message ID."""

    def save_stage(self, stage: GmailInboxProcessingStage) -> GmailInboxProcessingStage:
        """Persist one stage result."""

    def list_stages_for_message(
        self,
        processing_message_id: str,
    ) -> list[GmailInboxProcessingStage]:
        """List stages for one processing message."""


class SupplierResponseRepository(Protocol):
    def save_response(self, response: Any) -> Any:
        """Persist a Gmail supplier response."""


class SupplierEvaluationRepository(Protocol):
    def get_evaluation(self, evaluation_id: str) -> GmailSupplierResponseEvaluation | None:
        """Return one persisted Gmail supplier evaluation."""

    def save_evaluation(self, evaluation: GmailSupplierResponseEvaluation) -> GmailSupplierResponseEvaluation:
        """Persist a Gmail supplier evaluation."""

    def list_evaluations(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        tender_reference: str | None = None,
        **filters: Any,
    ) -> list[GmailSupplierResponseEvaluation]:
        """List persisted evaluations."""


class SupplierComparisonRepository(Protocol):
    def save_comparison(self, comparison: Any) -> Any:
        """Persist a Gmail supplier comparison."""


class AwardRecommendationRepository(Protocol):
    def save_recommendation(self, recommendation: Any) -> Any:
        """Persist a Gmail award recommendation."""


class GmailInboxProcessingService:
    """Coordinate deterministic Gmail inbox processing using existing services."""

    def __init__(
        self,
        *,
        mailbox_service: GmailMailboxService,
        classifier: SupplierEmailClassifier,
        document_extractor: GmailDocumentExtractionService,
        response_extractor: SupplierResponseExtractionService,
        evaluation_service: Any,
        comparison_service: SupplierComparisonService,
        recommendation_service: AwardRecommendationService,
        response_repository: SupplierResponseRepository,
        evaluation_repository: SupplierEvaluationRepository,
        comparison_repository: SupplierComparisonRepository,
        recommendation_repository: AwardRecommendationRepository,
        processing_repository: GmailInboxProcessingRepository | None = None,
        tender_resolution_service: Any | None = None,
        config: GmailInboxProcessingConfig | None = None,
    ) -> None:
        self.mailbox_service = mailbox_service
        self.classifier = classifier
        self.document_extractor = document_extractor
        self.response_extractor = response_extractor
        self.evaluation_service = evaluation_service
        self.comparison_service = comparison_service
        self.recommendation_service = recommendation_service
        self.response_repository = response_repository
        self.evaluation_repository = evaluation_repository
        self.comparison_repository = comparison_repository
        self.recommendation_repository = recommendation_repository
        self.processing_repository = processing_repository
        self.tender_resolution_service = tender_resolution_service
        self.config = config or GmailInboxProcessingConfig()

    @classmethod
    def config_from_env(cls) -> GmailInboxProcessingConfig:
        """Load and validate Gmail processing configuration from environment."""

        return GmailInboxProcessingConfig(
            max_processing_messages=_int_from_env(
                "GMAIL_MAX_PROCESSING_MESSAGES",
                DEFAULT_GMAIL_MAX_PROCESSING_MESSAGES,
                MIN_GMAIL_MAX_PROCESSING_MESSAGES,
                MAX_GMAIL_MAX_PROCESSING_MESSAGES,
            ),
            query_max_chars=_int_from_env(
                "GMAIL_PROCESSING_QUERY_MAX_CHARS",
                DEFAULT_GMAIL_PROCESSING_QUERY_MAX_CHARS,
                MIN_GMAIL_PROCESSING_QUERY_MAX_CHARS,
                MAX_GMAIL_PROCESSING_QUERY_MAX_CHARS,
            ),
            error_max_chars=_int_from_env(
                "GMAIL_PROCESSING_ERROR_MAX_CHARS",
                DEFAULT_GMAIL_PROCESSING_ERROR_MAX_CHARS,
                MIN_GMAIL_PROCESSING_ERROR_MAX_CHARS,
                MAX_GMAIL_PROCESSING_ERROR_MAX_CHARS,
            ),
            pipeline_version=_safe_identifier(
                os.getenv("GMAIL_PROCESSING_PIPELINE_VERSION", DEFAULT_GMAIL_PROCESSING_PIPELINE_VERSION),
                "GMAIL_PROCESSING_PIPELINE_VERSION",
                maximum=80,
            ),
            account_identity=_safe_identifier(
                os.getenv("GMAIL_PROCESSING_ACCOUNT_IDENTITY", "gmail-default"),
                "GMAIL_PROCESSING_ACCOUNT_IDENTITY",
                maximum=120,
            ),
        )

    def process(self, request: GmailInboxProcessingRequest) -> GmailInboxProcessingRun:
        """Run the deterministic inbox processing pipeline."""

        request = self._validate_request(request)
        started_at = _utc_now()
        message_ids, discovery_warnings = self._discover_message_ids(request)
        run = GmailInboxProcessingRun(
            processing_run_id=processing_run_id_for_request(request, self.config),
            request=gmail_inbox_processing_request_to_dict(request),
            processing_status="processing",
            requested_message_count=len(request.message_ids),
            discovered_message_count=len(message_ids),
            processed_message_count=0,
            skipped_message_count=0,
            failed_message_count=0,
            dry_run=request.dry_run,
            message_results=[],
            tender_results=[],
            run_warnings=discovery_warnings,
            started_at=started_at,
            completed_at=None,
            created_at=started_at,
            updated_at=started_at,
        )
        run = self._save_run(run)
        message_results: list[GmailInboxProcessingMessageResult] = []
        for message_id in message_ids:
            result = self._process_message(request, run.processing_run_id, message_id)
            message_results.append(result)
        tender_results = self._process_tenders(request, message_results)
        status = _aggregate_status(request.dry_run, message_results, run.run_warnings, tender_results)
        completed_at = _utc_now()
        final_run = replace(
            run,
            processing_status=status,
            discovered_message_count=len(message_ids),
            processed_message_count=sum(
                1
                for item in message_results
                if item.processing_status in {"completed", "completed_with_warnings"}
            ),
            skipped_message_count=sum(1 for item in message_results if item.processing_status == "skipped"),
            failed_message_count=sum(1 for item in message_results if item.processing_status == "failed"),
            message_results=message_results,
            tender_results=tender_results,
            completed_at=completed_at,
            updated_at=completed_at,
        )
        return self._save_run(final_run)

    def _validate_request(self, request: GmailInboxProcessingRequest) -> GmailInboxProcessingRequest:
        if not isinstance(request.dry_run, bool):
            raise GmailInboxProcessingConfigurationError("dry_run must be boolean.")
        if not isinstance(request.force_reprocess, bool):
            raise GmailInboxProcessingConfigurationError("force_reprocess must be boolean.")
        message_ids = _normalized_unique_strings(request.message_ids, "message_ids", maximum=SAFE_IDENTIFIER_MAX_LENGTH)
        query = _optional_safe_string(
            request.query,
            "query",
            maximum=self.config.query_max_chars,
        )
        if not message_ids and not query:
            raise GmailInboxProcessingConfigurationError("Either message_ids or query is required.")
        if request.max_messages < 1 or request.max_messages > self.config.max_processing_messages:
            raise GmailInboxProcessingConfigurationError(
                f"max_messages must be between 1 and {self.config.max_processing_messages}."
            )
        tender_reference = _optional_safe_string(request.tender_reference, "tender_reference", maximum=120)
        return replace(
            request,
            message_ids=message_ids,
            query=query,
            tender_reference=tender_reference,
        )

    def _discover_message_ids(self, request: GmailInboxProcessingRequest) -> tuple[list[str], list[str]]:
        warnings: list[str] = []
        if request.message_ids:
            return request.message_ids[: request.max_messages], warnings
        try:
            inbox = self.mailbox_service.get_inbox(limit=request.max_messages, query=request.query)
        except TypeError:
            inbox = self.mailbox_service.get_inbox(limit=request.max_messages)
            warnings.append("Mailbox service does not support query filtering; recent inbox messages were used.")
        return [message.message_id for message in inbox.messages], warnings

    def _process_message(
        self,
        request: GmailInboxProcessingRequest,
        processing_run_id: str,
        message_id: str,
    ) -> GmailInboxProcessingMessageResult:
        now = _utc_now()
        identity = processing_identity_for_message(
            self.config.account_identity,
            message_id,
            self.config.pipeline_version,
        )
        if not request.force_reprocess and self.processing_repository is not None:
            existing = self.processing_repository.get_latest_message_by_identity(identity)
            if existing is not None and (
                existing.processing_status in {"completed", "completed_with_warnings"}
                or existing.skipped_stages == ["already_completed"]
            ):
                skipped = replace(
                    existing,
                    processing_message_id=processing_message_id_for_run(processing_run_id, message_id),
                    processing_run_id=processing_run_id,
                    processing_status="skipped",
                    skipped_stages=["already_completed"],
                    safe_error=None,
                    started_at=now,
                    completed_at=now,
                    created_at=now,
                    updated_at=now,
                )
                return self._save_message(skipped)

        result = GmailInboxProcessingMessageResult(
            processing_message_id=processing_message_id_for_run(processing_run_id, message_id),
            processing_run_id=processing_run_id,
            processing_identity=identity,
            message_id=message_id,
            processing_status="processing",
            completed_stages=[],
            skipped_stages=[],
            failed_stage=None,
            response_id=None,
            evaluation_id=None,
            tender_reference=None,
            warnings=[],
            safe_error=None,
            started_at=now,
            completed_at=None,
            created_at=now,
            updated_at=now,
        )
        result = self._save_message(result)
        try:
            metadata = self._stage_metadata(result)
            classification = self._stage_classification(
                result,
                _summary_to_classifiable_message(metadata),
            )
            if not classification.is_supplier_email:
                return self._complete_message(
                    result,
                    status="skipped",
                    completed=[STAGE_INBOX_METADATA, STAGE_SUPPLIER_CLASSIFICATION],
                    skipped=["non_supplier_email", *MUTATION_STAGES],
                    warnings=["Message was not classified as a supplier email."],
                )
            full_message = self._stage_full_message(result)
            classification = self.classifier.classify(full_message)
            if not classification.is_supplier_email:
                return self._complete_message(
                    result,
                    status="skipped",
                    completed=[STAGE_INBOX_METADATA, STAGE_FULL_MESSAGE, STAGE_SUPPLIER_CLASSIFICATION],
                    skipped=["non_supplier_email", *MUTATION_STAGES],
                    warnings=["Message was not classified as a supplier email after full parsing."],
                )
            if request.tender_reference and request.tender_reference not in _message_text(full_message):
                return self._complete_message(
                    result,
                    status="skipped",
                    completed=[STAGE_INBOX_METADATA, STAGE_FULL_MESSAGE, STAGE_SUPPLIER_CLASSIFICATION],
                    skipped=["tender_reference_filter", *MUTATION_STAGES],
                    warnings=["Message did not match the requested tender_reference restriction."],
                )
            if request.dry_run:
                return self._complete_message(
                    result,
                    status="completed_with_warnings",
                    completed=[STAGE_INBOX_METADATA, STAGE_FULL_MESSAGE, STAGE_SUPPLIER_CLASSIFICATION],
                    skipped=MUTATION_STAGES,
                    warnings=["Dry run: mutation stages were skipped."],
                )
            attachment_extractions = self._stage_attachments_and_extraction(result, full_message)
            response = self.response_extractor.build_response(
                full_message,
                classification,
                attachment_extractions,
            )
            resolution = self._resolve_tender(response, full_message)
            response = apply_tender_resolution(response, resolution, processing_run_id)
            response = self.response_repository.save_response(response)
            self._record_stage(result, STAGE_SUPPLIER_RESPONSE_EXTRACTION, "completed", len(response.warnings), None)
            if (
                self.tender_resolution_service is not None
                and response.tender_resolution_status != "resolved"
            ):
                return self._complete_message(
                    result,
                    status="completed_with_warnings",
                    completed=[
                        STAGE_INBOX_METADATA,
                        STAGE_FULL_MESSAGE,
                        STAGE_SUPPLIER_CLASSIFICATION,
                        STAGE_ATTACHMENTS,
                        STAGE_DOCUMENT_EXTRACTION,
                        STAGE_SUPPLIER_RESPONSE_EXTRACTION,
                    ],
                    skipped=[STAGE_SUPPLIER_EVALUATION],
                    response_id=response.response_id,
                    tender_reference=response.resolved_tender_reference,
                    warnings=_dedupe(
                        list(response.warnings)
                        + ["Supplier response requires human tender assignment before evaluation."]
                    ),
                )
            matrix_parameters = self._evaluation_parameters_for_tender(response)
            if matrix_parameters is None:
                return self._complete_message(
                    result,
                    status="completed_with_warnings",
                    completed=[
                        STAGE_INBOX_METADATA,
                        STAGE_FULL_MESSAGE,
                        STAGE_SUPPLIER_CLASSIFICATION,
                        STAGE_ATTACHMENTS,
                        STAGE_DOCUMENT_EXTRACTION,
                        STAGE_SUPPLIER_RESPONSE_EXTRACTION,
                    ],
                    skipped=[STAGE_SUPPLIER_EVALUATION],
                    response_id=response.response_id,
                    tender_reference=response.resolved_tender_reference,
                    warnings=_dedupe(
                        list(response.warnings)
                        + ["Tender evaluation matrix is missing or unusable; evaluation is pending."]
                    ),
                )
            evaluation = self.evaluation_service.evaluate(response, matrix_parameters)
            evaluation = self.evaluation_repository.save_evaluation(evaluation)
            self._record_stage(result, STAGE_SUPPLIER_EVALUATION, "completed", len(evaluation.warnings), None)
            warnings = _dedupe(list(response.warnings) + list(evaluation.warnings))
            tender_reference = evaluation.tender_reference
            status = "completed_with_warnings" if warnings else "completed"
            return self._complete_message(
                result,
                status=status,
                completed=[
                    STAGE_INBOX_METADATA,
                    STAGE_FULL_MESSAGE,
                    STAGE_SUPPLIER_CLASSIFICATION,
                    STAGE_ATTACHMENTS,
                    STAGE_DOCUMENT_EXTRACTION,
                    STAGE_SUPPLIER_RESPONSE_EXTRACTION,
                    STAGE_SUPPLIER_EVALUATION,
                ],
                response_id=response.response_id,
                evaluation_id=evaluation.evaluation_id,
                tender_reference=tender_reference,
                warnings=warnings,
            )
        except Exception as exc:
            safe_error = _safe_error(exc, self.config.error_max_chars)
            failed_stage = _failed_stage_from_error(exc)
            self._record_stage(result, failed_stage, "failed", 0, safe_error)
            return self._complete_message(
                result,
                status="failed",
                completed=result.completed_stages,
                failed_stage=failed_stage,
                safe_error=safe_error,
            )

    def _resolve_tender(self, response: Any, message: GmailFullMessage) -> Any:
        if self.tender_resolution_service is None:
            return None
        fields = {field.field: field.value for field in response.extracted_fields}
        return self.tender_resolution_service.resolve(
            tender_reference=_str_or_none(fields.get("tender_reference")),
            subject=message.subject,
            quotation_reference=_str_or_none(fields.get("quotation_reference")),
        )

    def _evaluation_parameters_for_tender(self, response: Any) -> dict[str, Any] | None:
        if self.tender_resolution_service is None:
            # Legacy direct-service callers that do not opt into tender resolution
            # retain the historical local/default evaluation path.
            return {}
        tender_reference = response.resolved_tender_reference
        if not tender_reference:
            return None
        matrix = self.tender_resolution_service.get_evaluation_matrix(tender_reference)
        if not matrix:
            return None
        return matrix

    def _stage_metadata(self, result: GmailInboxProcessingMessageResult) -> Any:
        metadata = self.mailbox_service.get_message_metadata(result.message_id)
        self._record_stage(result, STAGE_INBOX_METADATA, "completed", 0, None)
        return metadata

    def _stage_full_message(self, result: GmailInboxProcessingMessageResult) -> GmailFullMessage:
        message = self.mailbox_service.get_full_message(result.message_id)
        self._record_stage(result, STAGE_FULL_MESSAGE, "completed", 0, None)
        return message

    def _stage_classification(self, result: GmailInboxProcessingMessageResult, message: GmailFullMessage) -> Any:
        classification = self.classifier.classify(message)
        warning_count = 0 if classification.is_supplier_email else 1
        self._record_stage(result, STAGE_SUPPLIER_CLASSIFICATION, "completed", warning_count, None)
        return classification

    def _stage_attachments_and_extraction(
        self,
        result: GmailInboxProcessingMessageResult,
        message: GmailFullMessage,
    ) -> list[GmailDocumentExtractionResult]:
        extractions: list[GmailDocumentExtractionResult] = []
        processed = 0
        warning_count = 0
        for attachment in message.attachments:
            if processed >= self.response_extractor.config.max_attachments_per_response:
                warning_count += 1
                break
            if not attachment.attachment_id:
                warning_count += 1
                continue
            processed += 1
            try:
                download = self.mailbox_service.download_attachment(message.message_id, attachment.attachment_id)
                extraction = self.document_extractor.extract(download)
            except (GmailMailboxError, GmailDocumentExtractionError):
                extraction = GmailDocumentExtractionResult(
                    message_id=message.message_id,
                    attachment_id=attachment.attachment_id,
                    filename=_safe_filename(attachment.filename, attachment.attachment_id),
                    mime_type=attachment.mime_type or "application/octet-stream",
                    detected_document_type="unsupported",
                    extracted_text="",
                    warnings=["Attachment could not be processed safely and was skipped."],
                    extraction_status="failed",
                )
            warning_count += len(extraction.warnings)
            extractions.append(extraction)
        self._record_stage(result, STAGE_ATTACHMENTS, "completed", warning_count, None)
        self._record_stage(result, STAGE_DOCUMENT_EXTRACTION, "completed", warning_count, None)
        return extractions

    def _process_tenders(
        self,
        request: GmailInboxProcessingRequest,
        message_results: list[GmailInboxProcessingMessageResult],
    ) -> list[GmailInboxProcessingTenderResult]:
        if request.dry_run:
            return []
        evaluation_ids_by_tender: dict[str, list[str]] = {}
        for item in message_results:
            if (
                item.tender_reference
                and item.evaluation_id
                and item.processing_status in {"completed", "completed_with_warnings"}
            ):
                evaluation_ids_by_tender.setdefault(item.tender_reference, []).append(item.evaluation_id)
        tender_results: list[GmailInboxProcessingTenderResult] = []
        for tender_reference in sorted(evaluation_ids_by_tender):
            tender_results.append(
                self._process_tender(
                    tender_reference,
                    _dedupe(evaluation_ids_by_tender[tender_reference]),
                )
            )
        return tender_results

    def _process_tender(
        self,
        tender_reference: str,
        evaluation_ids: list[str],
    ) -> GmailInboxProcessingTenderResult:
        evaluations: list[GmailSupplierResponseEvaluation] = []
        warnings: list[str] = []
        try:
            for evaluation_id in evaluation_ids:
                evaluation = self.evaluation_repository.get_evaluation(evaluation_id)
                if evaluation is None:
                    raise GmailInboxProcessingError(
                        "Selected current-run evaluation could not be found."
                    )
                if evaluation.tender_reference != tender_reference:
                    raise GmailInboxProcessingError(
                        "Selected current-run evaluation has a mismatched tender reference."
                    )
                evaluations.append(evaluation)
            evaluations += self._earlier_evaluations(tender_reference, evaluations)
            comparison = self.comparison_service.compare(evaluations, tender_reference=tender_reference)
            comparison = self.comparison_repository.save_comparison(comparison)
            recommendation = self.recommendation_service.recommend(comparison, evaluations)
            recommendation = self.recommendation_repository.save_recommendation(recommendation)
            warnings.extend(comparison.comparison_warnings)
            warnings.extend(recommendation.recommendation_warnings)
            return GmailInboxProcessingTenderResult(
                tender_reference=tender_reference,
                evaluation_ids=list(comparison.evaluation_ids),
                comparison_id=comparison.comparison_id,
                recommendation_id=recommendation.recommendation_id,
                recommendation_status=recommendation.recommendation_status,
                warnings=_dedupe(warnings),
                safe_error=None,
            )
        except (
            GmailSupplierComparisonValidationError,
            GmailAwardRecommendationValidationError,
            GmailInboxProcessingError,
        ) as exc:
            return GmailInboxProcessingTenderResult(
                tender_reference=tender_reference,
                evaluation_ids=evaluation_ids,
                comparison_id=None,
                recommendation_id=None,
                recommendation_status=None,
                warnings=[],
                safe_error=_safe_error(exc, self.config.error_max_chars),
            )

    def _earlier_evaluations(
        self, tender_reference: str, current: list[GmailSupplierResponseEvaluation]
    ) -> list[GmailSupplierResponseEvaluation]:
        """Return the offers received in earlier runs and scored with the same criteria."""

        rules = current[0].configuration_hash
        seen = {item.response_id for item in current}
        earlier = []
        for item in self.evaluation_repository.list_evaluations(
            limit=1000, offset=0, tender_reference=tender_reference
        ):
            if item.configuration_hash == rules and item.response_id not in seen:
                seen.add(item.response_id)
                earlier.append(item)
        return earlier

    def _complete_message(
        self,
        result: GmailInboxProcessingMessageResult,
        *,
        status: str,
        completed: list[str],
        skipped: list[str] | None = None,
        failed_stage: str | None = None,
        response_id: str | None = None,
        evaluation_id: str | None = None,
        tender_reference: str | None = None,
        warnings: list[str] | None = None,
        safe_error: str | None = None,
    ) -> GmailInboxProcessingMessageResult:
        completed_at = _utc_now()
        updated = replace(
            result,
            processing_status=status,
            completed_stages=_dedupe(completed),
            skipped_stages=_dedupe(skipped or []),
            failed_stage=failed_stage,
            response_id=response_id,
            evaluation_id=evaluation_id,
            tender_reference=tender_reference,
            warnings=_dedupe(warnings or []),
            safe_error=safe_error,
            completed_at=completed_at,
            updated_at=completed_at,
        )
        return self._save_message(updated)

    def _record_stage(
        self,
        result: GmailInboxProcessingMessageResult,
        stage_name: str,
        stage_status: str,
        warning_count: int,
        safe_error: str | None,
    ) -> None:
        if self.processing_repository is None:
            return
        now = _utc_now()
        self.processing_repository.save_stage(
            GmailInboxProcessingStage(
                processing_stage_id=processing_stage_id(
                    result.processing_message_id,
                    stage_name,
                    now,
                ),
                processing_message_id=result.processing_message_id,
                stage_name=stage_name,
                stage_status=stage_status,
                warning_count=warning_count,
                safe_error=safe_error,
                started_at=now,
                completed_at=now,
            )
        )

    def _save_run(self, run: GmailInboxProcessingRun) -> GmailInboxProcessingRun:
        if self.processing_repository is None:
            return run
        return self.processing_repository.save_run(run)

    def _save_message(
        self,
        message: GmailInboxProcessingMessageResult,
    ) -> GmailInboxProcessingMessageResult:
        if self.processing_repository is None:
            return message
        return self.processing_repository.save_message(message)


def apply_tender_resolution(
    response: Any,
    resolution: Any,
    processing_run_id: str,
) -> Any:
    """Return the offer linked to its tender, or waiting for a person to link it."""

    if resolution is None:
        return response
    fields = [field for field in response.extracted_fields if field.field != "tender_reference"]
    missing_fields = list(response.missing_fields)
    resolved_reference = resolution.tender_reference
    if _status_value(resolution.status) == "resolved" and resolved_reference:
        fields.append(_response_field("tender_reference", resolved_reference))
        missing_fields = [item for item in missing_fields if item != "tender_reference"]
    elif "tender_reference" not in missing_fields:
        missing_fields.append("tender_reference")
    warnings = _dedupe(list(response.warnings) + list(resolution.warnings))
    if _status_value(resolution.status) != "resolved":
        warnings = _dedupe(warnings + ["Human tender assignment is required before evaluation."])
    return replace(
        response,
        extracted_fields=fields,
        missing_fields=missing_fields,
        warnings=warnings,
        tender_resolution_status=_status_value(resolution.status),
        resolved_tender_reference=resolved_reference,
        tender_resolution_evidence=list(resolution.evidence),
        tender_resolution_warnings=list(resolution.warnings),
        candidate_tender_references=list(resolution.candidate_tender_references),
        requires_human_tender_assignment=_status_value(resolution.status) != "resolved",
        processing_run_id=processing_run_id,
    )


def gmail_inbox_processing_request_to_dict(request: GmailInboxProcessingRequest) -> dict[str, Any]:
    return {
        "message_ids": list(request.message_ids),
        "query": request.query,
        "max_messages": request.max_messages,
        "tender_reference": request.tender_reference,
        "dry_run": request.dry_run,
        "force_reprocess": request.force_reprocess,
    }


def gmail_inbox_processing_run_to_dict(run: GmailInboxProcessingRun) -> dict[str, Any]:
    return {
        "processing_run_id": run.processing_run_id,
        "request": dict(run.request),
        "processing_status": run.processing_status,
        "requested_message_count": run.requested_message_count,
        "discovered_message_count": run.discovered_message_count,
        "processed_message_count": run.processed_message_count,
        "skipped_message_count": run.skipped_message_count,
        "failed_message_count": run.failed_message_count,
        "dry_run": run.dry_run,
        "message_results": [
            gmail_inbox_processing_message_to_dict(message)
            for message in run.message_results
        ],
        "tender_results": [
            gmail_inbox_processing_tender_result_to_dict(tender)
            for tender in run.tender_results
        ],
        "run_warnings": list(run.run_warnings),
        "started_at": run.started_at,
        "completed_at": run.completed_at,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
    }


def gmail_inbox_processing_message_to_dict(
    message: GmailInboxProcessingMessageResult,
) -> dict[str, Any]:
    return {
        "processing_message_id": message.processing_message_id,
        "processing_run_id": message.processing_run_id,
        "processing_identity": message.processing_identity,
        "message_id": message.message_id,
        "processing_status": message.processing_status,
        "completed_stages": list(message.completed_stages),
        "skipped_stages": list(message.skipped_stages),
        "failed_stage": message.failed_stage,
        "response_id": message.response_id,
        "evaluation_id": message.evaluation_id,
        "tender_reference": message.tender_reference,
        "warnings": list(message.warnings),
        "safe_error": message.safe_error,
        "started_at": message.started_at,
        "completed_at": message.completed_at,
        "created_at": message.created_at,
        "updated_at": message.updated_at,
    }


def gmail_inbox_processing_tender_result_to_dict(
    tender: GmailInboxProcessingTenderResult,
) -> dict[str, Any]:
    return {
        "tender_reference": tender.tender_reference,
        "evaluation_ids": list(tender.evaluation_ids),
        "comparison_id": tender.comparison_id,
        "recommendation_id": tender.recommendation_id,
        "recommendation_status": tender.recommendation_status,
        "warnings": list(tender.warnings),
        "safe_error": tender.safe_error,
    }


def gmail_inbox_processing_stage_to_dict(stage: GmailInboxProcessingStage) -> dict[str, Any]:
    return {
        "processing_stage_id": stage.processing_stage_id,
        "processing_message_id": stage.processing_message_id,
        "stage_name": stage.stage_name,
        "stage_status": stage.stage_status,
        "warning_count": stage.warning_count,
        "safe_error": stage.safe_error,
        "started_at": stage.started_at,
        "completed_at": stage.completed_at,
    }


def processing_run_id_for_request(
    request: GmailInboxProcessingRequest,
    config: GmailInboxProcessingConfig,
) -> str:
    _ = request, config
    return f"GIPR-{uuid4().hex[:24]}"


def processing_identity_for_message(account_identity: str, message_id: str, version: str) -> str:
    return f"GIPMI-{_digest({'account_identity': account_identity, 'message_id': message_id, 'version': version}, 24)}"


def processing_message_id_for_run(processing_run_id: str, message_id: str) -> str:
    return f"GIPM-{_digest({'run': processing_run_id, 'message_id': message_id}, 24)}"


def processing_stage_id(processing_message_id: str, stage_name: str, timestamp: str) -> str:
    return f"GIPS-{_digest({'message': processing_message_id, 'stage': stage_name, 'timestamp': timestamp}, 24)}"


def _aggregate_status(
    dry_run: bool,
    message_results: list[GmailInboxProcessingMessageResult],
    run_warnings: list[str],
    tender_results: list[GmailInboxProcessingTenderResult],
) -> str:
    if dry_run:
        return "dry_run_completed"
    attempted = [item for item in message_results if item.processing_status != "skipped"]
    failed = [item for item in message_results if item.processing_status == "failed"]
    warnings = bool(run_warnings) or any(item.warnings for item in message_results) or any(
        item.warnings or item.safe_error for item in tender_results
    )
    if failed and len(failed) == len(attempted or failed):
        return "failed"
    if failed:
        return "partially_failed"
    if warnings or any(item.processing_status == "skipped" for item in message_results):
        return "completed_with_warnings"
    return "completed"


def _failed_stage_from_error(exc: Exception) -> str:
    if isinstance(exc, GmailMailboxError):
        return STAGE_FULL_MESSAGE
    if isinstance(exc, GmailDocumentExtractionError):
        return STAGE_DOCUMENT_EXTRACTION
    return "processing"


def _message_text(message: GmailFullMessage) -> str:
    return "\n".join(
        [
            message.subject,
            message.snippet,
            message.plain_text_body,
            message.html_body,
        ]
    )


def _summary_to_classifiable_message(summary: GmailMessageSummary) -> GmailFullMessage:
    return GmailFullMessage(
        message_id=summary.message_id,
        thread_id=summary.thread_id,
        sender=summary.sender,
        recipients=[],
        cc=[],
        subject=summary.subject,
        received_date=summary.received_date,
        snippet=summary.snippet,
        plain_text_body="",
        html_body="",
        attachments=[],
    )


def _safe_error(exc: Exception, max_chars: int) -> str:
    if isinstance(
        exc,
        (
            GmailMailboxError,
            GmailDocumentExtractionError,
            GmailSupplierComparisonValidationError,
            GmailAwardRecommendationValidationError,
            GmailInboxProcessingError,
        ),
    ):
        text = str(exc)
    else:
        text = "Processing failed safely. Review configuration and retry."
    text = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+", r"\1[redacted]", text)
    text = re.sub(r"(?i)(access_token|refresh_token|client_secret|authorization)[^,\s]*", r"\1[redacted]", text)
    text = "".join(ch if ch.isprintable() else " " for ch in text)
    return " ".join(text.split())[:max_chars]


def _safe_filename(filename: str, attachment_id: str) -> str:
    basename = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", basename).strip("._ ")
    if sanitized:
        return sanitized[:180]
    token = re.sub(r"[^A-Za-z0-9_-]+", "_", attachment_id).strip("_") or "attachment"
    return f"gmail-attachment-{token}"[:180]


def _response_field(field: str, value: Any) -> GmailSupplierResponseField:
    return GmailSupplierResponseField(
        field=field,
        value=value,
        confidence=1.0,
        source_type="tender_resolution",
        source_attachment_id=None,
        evidence="Resolved against VERA Tender Registry",
    )


def _str_or_none(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _status_value(value: Any) -> str:
    status = getattr(value, "value", value)
    return str(status)


def _normalized_unique_strings(values: list[str], name: str, *, maximum: int) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _safe_identifier(value, name, maximum=maximum)
        if text in seen:
            raise GmailInboxProcessingConfigurationError(f"Duplicate {name} values are not allowed.")
        seen.add(text)
        result.append(text)
    return result


def _optional_safe_string(value: str | None, name: str, *, maximum: int) -> str | None:
    if value is None:
        return None
    return _safe_identifier(value, name, maximum=maximum)


def _safe_identifier(value: Any, name: str, *, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GmailInboxProcessingConfigurationError(f"{name} must be a non-empty string.")
    text = value.strip()
    if len(text) > maximum:
        raise GmailInboxProcessingConfigurationError(f"{name} must be {maximum} characters or fewer.")
    if re.search(r"[\x00-\x1f\x7f]", text):
        raise GmailInboxProcessingConfigurationError(f"{name} must not contain control characters.")
    return text


def _int_from_env(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise GmailInboxProcessingConfigurationError(
            f"{name} must be an integer between {minimum} and {maximum}."
        ) from exc
    if not minimum <= value <= maximum:
        raise GmailInboxProcessingConfigurationError(
            f"{name} must be between {minimum} and {maximum}."
        )
    return value


def _digest(payload: Any, length: int) -> str:
    return hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()[:length]


def _dedupe(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
