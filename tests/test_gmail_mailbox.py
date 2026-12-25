import base64
import asyncio
import io
import os
import tempfile
import unittest
import urllib.error
import zipfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from json import JSONDecodeError
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
from docx import Document
from openpyxl import Workbook

from src.api.main import create_app
from src.api.dependencies import (
    get_gmail_document_extraction_service,
    get_gmail_inbox_processing_repository,
    get_gmail_inbox_processing_service,
    get_gmail_mailbox_service,
    get_gmail_pubsub_oidc_service,
    get_gmail_watch_service,
    get_gmail_award_recommendation_repository,
    get_gmail_award_recommendation_service,
    get_gmail_supplier_evaluation_repository,
    get_gmail_supplier_comparison_repository,
    get_gmail_supplier_comparison_service,
    get_gmail_supplier_response_evaluation_service,
    get_gmail_supplier_response_extraction_service,
    get_gmail_supplier_response_repository,
    get_tender_resolution_service,
    get_supplier_email_classifier,
)
import src.integrations.gmail.document_extractor as gmail_document_extractor
from src.integrations.gmail import (
    GMAIL_READONLY_SCOPE,
    GmailAttachmentDownload,
    GmailAttachmentMetadata,
    GmailAPIMailboxRepository,
    GmailDocumentExtractionConfig,
    GmailDocumentExtractionResult,
    GmailDocumentExtractionService,
    GmailFullMessage,
    GmailInboxProcessingConfig,
    GmailInboxProcessingConfigurationError,
    GmailInboxProcessingRequest,
    GmailInboxProcessingService,
    GmailMaintenanceConfig,
    GmailMaintenanceRuntime,
    GmailPubSubOIDCConfig,
    GmailPubSubOIDCService,
    GmailWatchConfig,
    GmailWatchConfigurationError,
    GmailWatchError,
    GmailWatchService,
    GmailMailboxError,
    GmailMailboxService,
    GmailMessageReference,
    GmailMessageSummary,
    GmailOAuthToken,
    GmailRankedSupplier,
    GmailSupplierEmailClassification,
    GmailSupplierComparisonValidationError,
    GmailAwardRecommendationValidationError,
    GmailSupplierResponseExtractionConfig,
    AwardRecommendationService,
    SupplierComparisonService,
    SupplierResponseEvaluationService,
    SupplierResponseExtractionService,
    GoogleOAuthCredentials,
    SupplierEmailClassifier,
    SupplierEmailClassifierConfig,
)
from src.persistence import (
    EVADatabase,
    SQLiteGmailOAuthTokenRepository,
    SQLiteGmailAwardRecommendationRepository,
    SQLiteGmailInboxProcessingRepository,
    SQLiteGmailWatchRepository,
    SQLiteGmailSupplierComparisonRepository,
    SQLiteGmailSupplierEvaluationRepository,
    SQLiteGmailSupplierResponseRepository,
    SQLiteSupplierPipelineRepository,
)
from src.integrations.gmail.inbox_processing import processing_identity_for_message
from src.supplier_pipeline import SupplierPipelineEvent, SupplierPipelineRun, SupplierPipelineRunStatus
from src.tender import TenderResolutionService, TenderResolutionStatus
from tests.auth_helpers import HEADER, install_test_auth


AUTH_HEADERS = {HEADER: "manager"}


class FakeRefreshTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str], int]] = []

    def post_form(self, url: str, form: dict[str, str], timeout_seconds: int) -> dict[str, object]:
        self.calls.append((url, dict(form), timeout_seconds))
        return {
            "access_token": "fresh-access-token",
            "scope": GMAIL_READONLY_SCOPE,
            "token_type": "Bearer",
            "expires_in": 3600,
        }


class FakeMailboxRepository:
    def __init__(self) -> None:
        self.list_calls: list[tuple[str, int]] = []
        self.get_calls: list[tuple[str, str]] = []

    def list_messages(
        self,
        access_token: str,
        *,
        limit: int,
    ) -> list[GmailMessageReference]:
        self.list_calls.append((access_token, limit))
        return [
            GmailMessageReference("MSG-001", "THREAD-001"),
            GmailMessageReference("MSG-002", "THREAD-002"),
        ]

    def get_message(
        self,
        access_token: str,
        message_id: str,
    ) -> GmailMessageSummary:
        self.get_calls.append((access_token, message_id))
        return GmailMessageSummary(
            message_id=message_id,
            thread_id=f"THREAD-{message_id[-3:]}",
            sender="supplier@example.com",
            subject=f"Offer {message_id}",
            received_date="2026-08-06T12:00:00+00:00",
            snippet="Commercial proposal attached.",
        )

    def get_full_message(
        self,
        access_token: str,
        message_id: str,
    ) -> GmailFullMessage:
        self.get_calls.append((access_token, message_id))
        return GmailFullMessage(
            message_id=message_id,
            thread_id="THREAD-001",
            sender="supplier@example.com",
            recipients=["procurement@example.com"],
            cc=[],
            subject="Full offer",
            received_date="2026-08-06T12:00:00+00:00",
            snippet="Full proposal",
            plain_text_body="Plain proposal",
            html_body="<p>Plain proposal</p>",
            attachments=[],
        )

    def get_attachment(
        self,
        access_token: str,
        message_id: str,
        attachment_id: str,
    ) -> dict[str, object]:
        self.get_calls.append((access_token, f"{message_id}:{attachment_id}"))
        return {"data": _b64("fake attachment bytes")}


class RecordingEvaluationService:
    def __init__(self) -> None:
        self.calls: list[tuple[object, dict[str, object]]] = []

    def evaluate(self, response: object, parameters: dict[str, object]):
        self.calls.append((response, dict(parameters)))
        return SupplierResponseEvaluationService().evaluate(response, parameters)


class PagedMailboxRepository:
    def __init__(
        self,
        pages: dict[str | None, tuple[list[GmailMessageReference], str | None]],
        *,
        fail_on_token: str | None = None,
    ) -> None:
        self.pages = pages
        self.fail_on_token = fail_on_token
        self.page_calls: list[tuple[int, str | None, str | None]] = []
        self.metadata_calls: list[str] = []

    def list_message_page(
        self,
        access_token: str,
        *,
        limit: int,
        query: str | None = None,
        page_token: str | None = None,
    ) -> tuple[list[GmailMessageReference], str | None]:
        _ = access_token
        self.page_calls.append((limit, query, page_token))
        if self.fail_on_token is not None and page_token == self.fail_on_token:
            raise GmailMailboxError("Gmail API is temporarily unavailable. Try again later.")
        return self.pages.get(page_token, ([], None))

    def list_messages(
        self,
        access_token: str,
        *,
        limit: int,
        query: str | None = None,
    ) -> list[GmailMessageReference]:
        references, _next_page = self.list_message_page(
            access_token,
            limit=limit,
            query=query,
            page_token=None,
        )
        return references

    def get_message(
        self,
        access_token: str,
        message_id: str,
    ) -> GmailMessageSummary:
        _ = access_token
        self.metadata_calls.append(message_id)
        return GmailMessageSummary(
            message_id=message_id,
            thread_id=f"THREAD-{message_id}",
            sender="Supplier <supplier@example.com>",
            subject=f"Offer {message_id}",
            received_date="2026-08-07T10:00:00+00:00",
            snippet="Commercial quotation attached.",
        )

    def get_full_message(
        self,
        access_token: str,
        message_id: str,
    ) -> GmailFullMessage:
        raise AssertionError("Full message retrieval is not used by inbox pagination tests.")

    def get_attachment(
        self,
        access_token: str,
        message_id: str,
        attachment_id: str,
    ) -> dict[str, object]:
        raise AssertionError("Attachment retrieval is not used by inbox pagination tests.")


class FakeGmailAPITransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str], int]] = []

    def get_json(
        self,
        url: str,
        headers: dict[str, str],
        timeout_seconds: int,
    ) -> dict[str, object]:
        self.calls.append((url, dict(headers), timeout_seconds))
        if url.startswith("https://gmail.example.test/gmail/v1/users/me/messages?"):
            return {
                "messages": [
                    {"id": "MSG-001", "threadId": "THREAD-001"},
                    {"id": "MSG-002", "threadId": "THREAD-002"},
                ]
            }
        return {
            "id": "MSG-001",
            "threadId": "THREAD-001",
            "internalDate": "1786017600000",
            "snippet": "Bonjour, voici notre offre.",
            "payload": {
                "headers": [
                    {"name": "From", "value": "Supplier <supplier@example.com>"},
                    {"name": "Subject", "value": "Offre fournisseur"},
                    {"name": "Date", "value": "Thu, 06 Aug 2026 12:00:00 +0000"},
                ]
            },
        }


class StaticGmailAPITransport:
    def __init__(self, response: object) -> None:
        self.response = response

    def get_json(
        self,
        url: str,
        headers: dict[str, str],
        timeout_seconds: int,
    ) -> object:
        return self.response


class RaisingGmailAPITransport:
    def __init__(self, exception: Exception) -> None:
        self.exception = exception

    def get_json(
        self,
        url: str,
        headers: dict[str, str],
        timeout_seconds: int,
    ) -> dict[str, object]:
        raise self.exception


class CapturingSupplierEmailClassifier:
    def __init__(self) -> None:
        self.delegate = SupplierEmailClassifier()
        self.messages: list[GmailFullMessage] = []

    def classify(self, message: GmailFullMessage) -> object:
        self.messages.append(message)
        return self.delegate.classify(message)


class AlwaysSupplierClassifier:
    def classify(self, message: GmailFullMessage) -> GmailSupplierEmailClassification:
        return _supplier_classification(message.message_id)


class AlwaysNonSupplierClassifier:
    def classify(self, message: GmailFullMessage) -> GmailSupplierEmailClassification:
        return GmailSupplierEmailClassification(
            message_id=message.message_id,
            is_supplier_email=False,
            confidence=0.0,
            matched_rules=[],
            matched_keywords=[],
        )


class ProcessingMailboxService:
    def __init__(
        self,
        messages: dict[str, GmailFullMessage],
        *,
        failing_full_messages: set[str] | None = None,
        failing_attachments: set[str] | None = None,
    ) -> None:
        self.messages = messages
        self.failing_full_messages = set(failing_full_messages or set())
        self.failing_attachments = set(failing_attachments or set())
        self.full_message_calls: list[str] = []
        self.metadata_calls: list[str] = []
        self.attachment_calls: list[tuple[str, str]] = []
        self.inbox_queries: list[tuple[int, str | None]] = []

    def get_inbox(self, *, limit: int = 10, query: str | None = None):
        self.inbox_queries.append((limit, query))
        return type(
            "InboxResult",
            (),
            {
                "messages": [
                    _summary_from_message(message)
                    for message in list(self.messages.values())[:limit]
                ]
            },
        )()

    def get_message_metadata(self, message_id: str) -> GmailMessageSummary:
        self.metadata_calls.append(message_id)
        return _summary_from_message(self.messages[message_id])

    def get_full_message(self, message_id: str) -> GmailFullMessage:
        self.full_message_calls.append(message_id)
        if message_id in self.failing_full_messages:
            raise GmailMailboxError("Gmail message was not found.")
        return self.messages[message_id]

    def download_attachment(self, message_id: str, attachment_id: str) -> GmailAttachmentDownload:
        self.attachment_calls.append((message_id, attachment_id))
        if attachment_id in self.failing_attachments:
            raise GmailMailboxError("Gmail attachment could not be processed safely.")
        attachment = next(
            item
            for item in self.messages[message_id].attachments
            if item.attachment_id == attachment_id
        )
        return GmailAttachmentDownload(
            message_id=message_id,
            attachment_id=attachment_id,
            filename=attachment.filename or "offer.txt",
            mime_type=attachment.mime_type or "text/plain",
            content=b"Total: 900 EUR\nTender reference: RFP-PROC\nWarranty: 24 months",
            size_bytes=68,
        )


class WatchMailboxService(ProcessingMailboxService):
    def __init__(
        self,
        messages: dict[str, GmailFullMessage],
        *,
        failing_full_messages: set[str] | None = None,
        failing_attachments: set[str] | None = None,
    ) -> None:
        super().__init__(
            messages,
            failing_full_messages=failing_full_messages,
            failing_attachments=failing_attachments,
        )
        self.refresh_calls = 0

    def refresh_access_token(self) -> str:
        self.refresh_calls += 1
        return "fresh-access-token"


class FakeGmailWatchTransport:
    def __init__(self) -> None:
        self.post_calls: list[tuple[str, dict[str, object]]] = []
        self.get_calls: list[str] = []
        self.watch_response = {
            "historyId": "100",
            "expiration": "1893456000000",
        }
        self.profile_response = {"emailAddress": "procurement@example.com"}
        self.history_pages: dict[str, dict[str, object]] = {}
        self.history_response: dict[str, object] = {
            "historyId": "105",
            "history": [
                {
                    "messagesAdded": [
                        {"message": {"id": "MSG-PROC-1", "threadId": "THREAD-1"}},
                        {"message": {"id": "MSG-PROC-2", "threadId": "THREAD-2"}},
                    ]
                }
            ],
        }

    def post_json(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, object],
        timeout_seconds: int,
    ) -> dict[str, object]:
        _ = headers, timeout_seconds
        self.post_calls.append((url, dict(payload)))
        return dict(self.watch_response)

    def get_json(
        self,
        url: str,
        headers: dict[str, str],
        timeout_seconds: int,
    ) -> dict[str, object]:
        _ = headers, timeout_seconds
        self.get_calls.append(url)
        if url.endswith("/users/me/profile"):
            return dict(self.profile_response)
        if self.history_pages:
            query = parse_qs(urlparse(url).query)
            return dict(self.history_pages[query.get("pageToken", [""])[0]])
        return dict(self.history_response)


class FakeOIDCVerifier:
    def __init__(
        self,
        *,
        expected_audience: str = "https://eva.example/webhook",
        email: str = "push@project.iam.gserviceaccount.com",
        error: Exception | None = None,
    ) -> None:
        self.expected_audience = expected_audience
        self.email = email
        self.error = error

    def verify(self, token: str, audience: str) -> dict[str, object]:
        if self.error is not None:
            raise self.error
        if not token or audience != self.expected_audience:
            raise GmailWatchError("Pub/Sub OIDC token could not be verified.")
        return {
            "iss": "https://accounts.google.com",
            "aud": audience,
            "email": self.email,
            "sub": "service-account-subject",
        }


def asyncio_run(coro):
    return asyncio.run(coro)


class EchoDocumentExtractor:
    def extract(self, download: GmailAttachmentDownload) -> GmailDocumentExtractionResult:
        text = download.content.decode("utf-8")
        return GmailDocumentExtractionResult(
            message_id=download.message_id,
            attachment_id=download.attachment_id,
            filename=download.filename,
            mime_type=download.mime_type,
            detected_document_type="txt",
            extracted_text=text,
            warnings=[],
            extraction_status="completed",
        )


class AttachmentMailboxRepository:
    def __init__(
        self,
        *,
        attachment_metadata: list[GmailAttachmentMetadata],
        attachment_payload: dict[str, object],
    ) -> None:
        self.attachment_metadata = attachment_metadata
        self.attachment_payload = attachment_payload
        self.attachment_calls: list[tuple[str, str, str]] = []

    def list_messages(
        self,
        access_token: str,
        *,
        limit: int,
    ) -> list[GmailMessageReference]:
        return []

    def get_message(
        self,
        access_token: str,
        message_id: str,
    ) -> GmailMessageSummary:
        return GmailMessageSummary(message_id, None, "", "", "", "")

    def get_full_message(
        self,
        access_token: str,
        message_id: str,
    ) -> GmailFullMessage:
        return GmailFullMessage(
            message_id=message_id,
            thread_id="THREAD-ATT",
            sender="Supplier <sales@example.com>",
            recipients=[],
            cc=[],
            subject="Attachment test",
            received_date="2026-08-06T12:00:00+00:00",
            snippet="Attachment",
            plain_text_body="",
            html_body="",
            attachments=self.attachment_metadata,
        )

    def get_attachment(
        self,
        access_token: str,
        message_id: str,
        attachment_id: str,
    ) -> dict[str, object]:
        self.attachment_calls.append((access_token, message_id, attachment_id))
        return self.attachment_payload


class MultiAttachmentMailboxRepository(AttachmentMailboxRepository):
    def __init__(
        self,
        *,
        attachment_metadata: list[GmailAttachmentMetadata],
        payloads_by_attachment_id: dict[str, dict[str, object]],
        failing_attachment_ids: set[str] | None = None,
    ) -> None:
        super().__init__(
            attachment_metadata=attachment_metadata,
            attachment_payload={},
        )
        self.payloads_by_attachment_id = payloads_by_attachment_id
        self.failing_attachment_ids = failing_attachment_ids or set()

    def get_attachment(
        self,
        access_token: str,
        message_id: str,
        attachment_id: str,
    ) -> dict[str, object]:
        self.attachment_calls.append((access_token, message_id, attachment_id))
        if attachment_id in self.failing_attachment_ids:
            raise GmailMailboxError(
                "Gmail authorization failed. Reconnect Gmail OAuth and try again."
            )
        return self.payloads_by_attachment_id[attachment_id]


class GmailMailboxTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.database = EVADatabase(f"{self.tmp.name}/eva.db")
        self.token_repository = SQLiteGmailOAuthTokenRepository(self.database)
        self._background_patch = patch.dict(
            "os.environ",
            {"EVA_DISABLE_BACKGROUND_TASKS": "true"},
            clear=False,
        )
        self._background_patch.start()
        self.credentials = GoogleOAuthCredentials(
            client_id="google-client-id",
            client_secret="google-client-secret",
            redirect_uri="http://localhost:8000/integrations/gmail/oauth/callback",
        )

    def tearDown(self) -> None:
        self._background_patch.stop()
        self.tmp.cleanup()

    def test_service_refreshes_access_token_and_reads_messages(self) -> None:
        self._save_refresh_token()
        mailbox_repository = FakeMailboxRepository()
        refresh_transport = FakeRefreshTransport()
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            mailbox_repository,
            token_transport=refresh_transport,
        )

        result = service.get_inbox(limit=2)

        self.assertEqual(len(result.messages), 2)
        self.assertEqual(result.messages[0].message_id, "MSG-001")
        self.assertEqual(refresh_transport.calls[0][1]["grant_type"], "refresh_token")
        self.assertEqual(refresh_transport.calls[0][1]["refresh_token"], "stored-refresh-token")
        self.assertEqual(mailbox_repository.list_calls, [("fresh-access-token", 2)])
        self.assertEqual(
            mailbox_repository.get_calls,
            [("fresh-access-token", "MSG-001"), ("fresh-access-token", "MSG-002")],
        )

    def test_service_reads_single_gmail_page(self) -> None:
        self._save_refresh_token()
        repository = PagedMailboxRepository(
            {
                None: (
                    [
                        GmailMessageReference("MSG-PAGE-1", "THREAD-1"),
                        GmailMessageReference("MSG-PAGE-2", "THREAD-2"),
                    ],
                    None,
                )
            }
        )
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            repository,
            token_transport=FakeRefreshTransport(),
        )

        result = service.get_inbox(limit=10, query="newer_than:7d")

        self.assertEqual([message.message_id for message in result.messages], ["MSG-PAGE-1", "MSG-PAGE-2"])
        self.assertEqual(repository.page_calls, [(10, "newer_than:7d", None)])

    def test_service_follows_gmail_pages_and_deduplicates_message_ids(self) -> None:
        self._save_refresh_token()
        repository = PagedMailboxRepository(
            {
                None: (
                    [
                        GmailMessageReference("MSG-PAGE-1", "THREAD-1"),
                        GmailMessageReference("MSG-PAGE-2", "THREAD-2"),
                    ],
                    "PAGE-2",
                ),
                "PAGE-2": (
                    [
                        GmailMessageReference("MSG-PAGE-2", "THREAD-2-DUP"),
                        GmailMessageReference("MSG-PAGE-3", "THREAD-3"),
                    ],
                    None,
                ),
            }
        )
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            repository,
            token_transport=FakeRefreshTransport(),
        )

        result = service.get_inbox(limit=10, query="newer_than:7d")

        self.assertEqual(
            [message.message_id for message in result.messages],
            ["MSG-PAGE-1", "MSG-PAGE-2", "MSG-PAGE-3"],
        )
        self.assertEqual(
            repository.page_calls,
            [(10, "newer_than:7d", None), (8, "newer_than:7d", "PAGE-2")],
        )

    def test_service_stops_gmail_pagination_at_limit(self) -> None:
        self._save_refresh_token()
        repository = PagedMailboxRepository(
            {
                None: (
                    [
                        GmailMessageReference("MSG-PAGE-1", "THREAD-1"),
                        GmailMessageReference("MSG-PAGE-2", "THREAD-2"),
                    ],
                    "PAGE-2",
                ),
                "PAGE-2": (
                    [
                        GmailMessageReference("MSG-PAGE-3", "THREAD-3"),
                        GmailMessageReference("MSG-PAGE-4", "THREAD-4"),
                    ],
                    "PAGE-3",
                ),
            }
        )
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            repository,
            token_transport=FakeRefreshTransport(),
        )

        result = service.get_inbox(limit=3, query="newer_than:7d")

        self.assertEqual(
            [message.message_id for message in result.messages],
            ["MSG-PAGE-1", "MSG-PAGE-2", "MSG-PAGE-3"],
        )
        self.assertEqual(
            repository.page_calls,
            [(3, "newer_than:7d", None), (1, "newer_than:7d", "PAGE-2")],
        )

    def test_service_rejects_repeated_gmail_page_token(self) -> None:
        self._save_refresh_token()
        repository = PagedMailboxRepository(
            {
                None: ([GmailMessageReference("MSG-PAGE-1", "THREAD-1")], "PAGE-2"),
                "PAGE-2": ([GmailMessageReference("MSG-PAGE-2", "THREAD-2")], "PAGE-2"),
            }
        )
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            repository,
            token_transport=FakeRefreshTransport(),
        )

        with self.assertRaises(GmailMailboxError) as context:
            service.get_inbox(limit=10, query="newer_than:7d")

        self.assertIn("repeated page token", str(context.exception))

    def test_service_second_gmail_page_failure_is_safe(self) -> None:
        self._save_refresh_token()
        repository = PagedMailboxRepository(
            {
                None: ([GmailMessageReference("MSG-PAGE-1", "THREAD-1")], "PAGE-2"),
            },
            fail_on_token="PAGE-2",
        )
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            repository,
            token_transport=FakeRefreshTransport(),
        )

        with self.assertRaises(GmailMailboxError) as context:
            service.get_inbox(limit=10, query="newer_than:7d")

        self.assertNotIn("access_token", str(context.exception))
        self.assertNotIn("Authorization", str(context.exception))

    def test_service_rejects_inbox_without_stored_refresh_token(self) -> None:
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            FakeMailboxRepository(),
            token_transport=FakeRefreshTransport(),
        )

        with self.assertRaisesRegex(GmailMailboxError, "OAuth authorization is required"):
            service.get_inbox(limit=2)

    def test_service_validates_limit(self) -> None:
        self._save_refresh_token()
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            FakeMailboxRepository(),
            token_transport=FakeRefreshTransport(),
        )

        with self.assertRaisesRegex(GmailMailboxError, "between 1 and 100"):
            service.get_inbox(limit=0)

    def test_api_repository_calls_gmail_list_and_get(self) -> None:
        transport = FakeGmailAPITransport()
        repository = GmailAPIMailboxRepository(
            base_url="https://gmail.example.test/gmail/v1",
            transport=transport,
            timeout_seconds=7,
        )

        references = repository.list_messages("access-token", limit=2)
        message = repository.get_message("access-token", "MSG-001")

        self.assertEqual([reference.message_id for reference in references], ["MSG-001", "MSG-002"])
        self.assertEqual(message.sender, "Supplier <supplier@example.com>")
        self.assertEqual(message.subject, "Offre fournisseur")
        self.assertEqual(message.received_date, "2026-08-06T12:00:00+00:00")
        list_url, list_headers, list_timeout = transport.calls[0]
        parsed = urlparse(list_url)
        self.assertEqual(parsed.path, "/gmail/v1/users/me/messages")
        self.assertEqual(parse_qs(parsed.query)["maxResults"], ["2"])
        self.assertEqual(parse_qs(parsed.query)["labelIds"], ["INBOX"])
        self.assertEqual(list_headers["Authorization"], "Bearer access-token")
        self.assertEqual(list_timeout, 7)
        get_url = transport.calls[1][0]
        get_params = parse_qs(urlparse(get_url).query)
        self.assertEqual(get_params["format"], ["metadata"])
        self.assertEqual(
            get_params["metadataHeaders"],
            ["From", "Subject", "Date"],
        )

    def test_api_repository_returns_empty_inbox(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport({"messages": []})
        )

        references = repository.list_messages("access-token", limit=10)

        self.assertEqual(references, [])

    def test_api_repository_treats_missing_messages_as_empty_inbox(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport({})
        )

        references = repository.list_messages("access-token", limit=10)

        self.assertEqual(references, [])

    def test_api_repository_rejects_non_list_messages(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport({"messages": "not-a-list"})
        )

        with self.assertRaisesRegex(GmailMailboxError, "malformed message list"):
            repository.list_messages("access-token", limit=10)

    def test_api_repository_skips_malformed_message_references(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                {
                    "messages": [
                        {"id": "MSG-001", "threadId": "THREAD-001"},
                        {"threadId": "THREAD-MISSING-ID"},
                        "not-a-dict",
                        {"id": ""},
                    ]
                }
            )
        )

        references = repository.list_messages("access-token", limit=10)

        self.assertEqual(len(references), 1)
        self.assertEqual(references[0].message_id, "MSG-001")

    def test_api_repository_handles_malformed_message_payload(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                {
                    "id": "MSG-001",
                    "threadId": "THREAD-001",
                    "payload": {"headers": "not-a-list"},
                }
            )
        )

        message = repository.get_message("access-token", "MSG-001")

        self.assertEqual(message.sender, "")
        self.assertEqual(message.subject, "")
        self.assertEqual(message.received_date, "")
        self.assertEqual(message.snippet, "")

    def test_full_message_plain_text(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                _gmail_message(
                    payload={
                        "mimeType": "text/plain",
                        "body": {"data": _b64("Bonjour plain text")},
                    }
                )
            )
        )

        message = repository.get_full_message("access-token", "MSG-001")

        self.assertEqual(message.plain_text_body, "Bonjour plain text")
        self.assertEqual(message.html_body, "")
        self.assertEqual(message.sender, "Supplier <supplier@example.com>")
        self.assertEqual(message.recipients, ["procurement@example.com"])
        self.assertEqual(message.cc, ["legal@example.com"])

    def test_full_message_html_only(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                _gmail_message(
                    payload={
                        "mimeType": "text/html",
                        "body": {"data": _b64("<p>Bonjour HTML</p>")},
                    }
                )
            )
        )

        message = repository.get_full_message("access-token", "MSG-001")

        self.assertEqual(message.plain_text_body, "")
        self.assertEqual(message.html_body, "<p>Bonjour HTML</p>")

    def test_full_message_multipart_alternative(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                _gmail_message(
                    payload={
                        "mimeType": "multipart/alternative",
                        "parts": [
                            {
                                "mimeType": "text/plain",
                                "body": {"data": _b64("Plain alternative")},
                            },
                            {
                                "mimeType": "text/html",
                                "body": {"data": _b64("<p>HTML alternative</p>")},
                            },
                        ],
                    }
                )
            )
        )

        message = repository.get_full_message("access-token", "MSG-001")

        self.assertEqual(message.plain_text_body, "Plain alternative")
        self.assertEqual(message.html_body, "<p>HTML alternative</p>")

    def test_full_message_nested_multipart_with_attachment_metadata(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                _gmail_message(
                    payload={
                        "mimeType": "multipart/mixed",
                        "parts": [
                            {
                                "mimeType": "multipart/alternative",
                                "parts": [
                                    {
                                        "mimeType": "text/plain",
                                        "body": {"data": _b64("Nested plain")},
                                    },
                                    {
                                        "mimeType": "text/html",
                                        "body": {"data": _b64("<p>Nested HTML</p>")},
                                    },
                                ],
                            },
                            {
                                "mimeType": "application/pdf",
                                "filename": "offer.pdf",
                                "body": {
                                    "attachmentId": "ATT-001",
                                    "size": 2048,
                                },
                            },
                        ],
                    }
                )
            )
        )

        message = repository.get_full_message("access-token", "MSG-001")

        self.assertEqual(message.plain_text_body, "Nested plain")
        self.assertEqual(message.html_body, "<p>Nested HTML</p>")
        self.assertEqual(len(message.attachments), 1)
        self.assertEqual(message.attachments[0].attachment_id, "ATT-001")
        self.assertEqual(message.attachments[0].filename, "offer.pdf")
        self.assertEqual(message.attachments[0].mime_type, "application/pdf")
        self.assertEqual(message.attachments[0].estimated_size, 2048)

    def test_full_message_treats_attachment_id_without_filename_as_attachment(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                _gmail_message(
                    payload={
                        "mimeType": "multipart/mixed",
                        "parts": [
                            {
                                "mimeType": "text/plain",
                                "body": {"data": _b64("Visible body")},
                            },
                            {
                                "mimeType": "application/octet-stream",
                                "body": {
                                    "attachmentId": "ATT-NO-FILENAME",
                                    "size": 99,
                                    "data": _b64("Should not leak"),
                                },
                            },
                        ],
                    }
                )
            )
        )

        message = repository.get_full_message("access-token", "MSG-001")

        self.assertEqual(message.plain_text_body, "Visible body")
        self.assertEqual(len(message.attachments), 1)
        self.assertEqual(message.attachments[0].attachment_id, "ATT-NO-FILENAME")
        self.assertEqual(message.attachments[0].filename, "")
        self.assertNotIn("Should not leak", message.plain_text_body)

    def test_full_message_treats_content_disposition_attachment_as_attachment(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                _gmail_message(
                    payload={
                        "mimeType": "multipart/mixed",
                        "parts": [
                            {
                                "mimeType": "text/plain",
                                "body": {"data": _b64("Main content")},
                            },
                            {
                                "mimeType": "text/plain",
                                "body": {"data": _b64("Attachment text must not leak")},
                                "headers": [
                                    {
                                        "name": "Content-Disposition",
                                        "value": "attachment; filename=notes.txt",
                                    }
                                ],
                            },
                        ],
                    }
                )
            )
        )

        message = repository.get_full_message("access-token", "MSG-001")

        self.assertEqual(message.plain_text_body, "Main content")
        self.assertEqual(len(message.attachments), 1)
        self.assertEqual(message.attachments[0].mime_type, "text/plain")
        self.assertNotIn("Attachment text must not leak", message.plain_text_body)

    def test_full_message_does_not_leak_attached_rfc822_content(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                _gmail_message(
                    payload={
                        "mimeType": "multipart/mixed",
                        "parts": [
                            {
                                "mimeType": "text/plain",
                                "body": {"data": _b64("Parent body")},
                            },
                            {
                                "mimeType": "message/rfc822",
                                "filename": "forwarded.eml",
                                "body": {"attachmentId": "ATT-EMAIL", "size": 500},
                                "parts": [
                                    {
                                        "mimeType": "text/plain",
                                        "body": {"data": _b64("Forwarded secret body")},
                                    }
                                ],
                            },
                        ],
                    }
                )
            )
        )

        message = repository.get_full_message("access-token", "MSG-001")

        self.assertEqual(message.plain_text_body, "Parent body")
        self.assertEqual(len(message.attachments), 1)
        self.assertEqual(message.attachments[0].filename, "forwarded.eml")
        self.assertNotIn("Forwarded secret body", message.plain_text_body)

    def test_full_message_still_parses_genuine_multipart_body(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                _gmail_message(
                    payload={
                        "mimeType": "multipart/related",
                        "parts": [
                            {
                                "mimeType": "multipart/alternative",
                                "parts": [
                                    {
                                        "mimeType": "text/plain",
                                        "body": {"data": _b64("Related plain")},
                                    },
                                    {
                                        "mimeType": "text/html",
                                        "body": {"data": _b64("<p>Related HTML</p>")},
                                    },
                                ],
                            }
                        ],
                    }
                )
            )
        )

        message = repository.get_full_message("access-token", "MSG-001")

        self.assertEqual(message.plain_text_body, "Related plain")
        self.assertEqual(message.html_body, "<p>Related HTML</p>")
        self.assertEqual(message.attachments, [])

    def test_full_message_parses_display_names_with_commas(self) -> None:
        payload = {
            "mimeType": "text/plain",
            "body": {"data": _b64("Body")},
        }
        message_data = _gmail_message(payload=payload)
        message_data["payload"]["headers"] = [
            {"name": "From", "value": "Supplier <supplier@example.com>"},
            {
                "name": "To",
                "value": '"Doe, Jane" <jane@example.com>, buyer@example.com',
            },
            {
                "name": "Cc",
                "value": '"Legal, Team" <legal@example.com>, audit@example.com',
            },
            {"name": "Subject", "value": "Recipients"},
        ]
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(message_data)
        )

        message = repository.get_full_message("access-token", "MSG-001")

        self.assertEqual(message.recipients, ["jane@example.com", "buyer@example.com"])
        self.assertEqual(message.cc, ["legal@example.com", "audit@example.com"])

    def test_full_message_rejects_malformed_mime_payload(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                _gmail_message(payload=["not", "a", "payload"])
            )
        )

        with self.assertRaisesRegex(GmailMailboxError, "malformed MIME payload"):
            repository.get_full_message("access-token", "MSG-001")

    def test_full_message_rejects_invalid_base64_content(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                _gmail_message(
                    payload={
                        "mimeType": "text/plain",
                        "body": {"data": "not valid !!"},
                    }
                )
            )
        )

        with self.assertRaisesRegex(GmailMailboxError, "invalid encoded message content"):
            repository.get_full_message("access-token", "MSG-001")

    def test_api_repository_rejects_malformed_message_response(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(["not", "a", "dict"])
        )

        with self.assertRaisesRegex(GmailMailboxError, "malformed response"):
            repository.get_message("access-token", "MSG-001")

    def test_api_repository_handles_gmail_http_errors_safely(self) -> None:
        for status_code, expected in [
            (401, "authorization failed"),
            (403, "authorization failed"),
            (404, "message was not found"),
            (429, "rate limit"),
            (500, "temporarily unavailable"),
        ]:
            with self.subTest(status_code=status_code):
                repository = GmailAPIMailboxRepository(
                    transport=RaisingGmailAPITransport(
                        urllib.error.HTTPError(
                            url="https://gmail.example.test",
                            code=status_code,
                            msg="secret access-token raw google body",
                            hdrs=None,
                            fp=None,
                        )
                    )
                )

                with self.assertRaisesRegex(GmailMailboxError, expected) as context:
                    repository.list_messages("access-token", limit=10)

                message = str(context.exception)
                self.assertNotIn("access-token", message)
                self.assertNotIn("raw google body", message)
                self.assertNotIn("secret", message)

    def test_api_repository_handles_network_failure_safely(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=RaisingGmailAPITransport(
                urllib.error.URLError("secret access-token dns failure")
            )
        )

        with self.assertRaisesRegex(GmailMailboxError, "temporarily unreachable") as context:
            repository.list_messages("access-token", limit=10)

        self.assertNotIn("access-token", str(context.exception))
        self.assertNotIn("secret", str(context.exception))

    def test_api_repository_handles_invalid_json_safely(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=RaisingGmailAPITransport(
                JSONDecodeError("secret access-token invalid", "not-json", 0)
            )
        )

        with self.assertRaisesRegex(GmailMailboxError, "unreadable response") as context:
            repository.list_messages("access-token", limit=10)

        self.assertNotIn("access-token", str(context.exception))
        self.assertNotIn("secret", str(context.exception))

    def test_api_inbox_endpoint_returns_safe_gmail_errors(self) -> None:
        class FailingMailboxService:
            def get_inbox(self, *, limit: int = 10) -> object:
                raise GmailMailboxError(
                    "Gmail authorization failed. Reconnect Gmail OAuth and try again."
                )

        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: FailingMailboxService()
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get("/integrations/gmail/inbox")

        self.assertEqual(response.status_code, 400)
        detail = response.json()["detail"]
        self.assertIn("Reconnect Gmail OAuth", detail)
        self.assertNotIn("access-token", detail)
        self.assertNotIn("refresh-token", detail)
        self.assertNotIn("client-secret", detail)
        app.dependency_overrides.clear()

    def test_api_inbox_endpoint_returns_message_summaries(self) -> None:
        self._save_refresh_token()
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            FakeMailboxRepository(),
            token_transport=FakeRefreshTransport(),
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get("/integrations/gmail/inbox?limit=2")

        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["count"], 2)
        self.assertEqual(data["messages"][0]["message_id"], "MSG-001")
        self.assertEqual(data["messages"][0]["thread_id"], "THREAD-001")
        self.assertEqual(data["messages"][0]["sender"], "supplier@example.com")
        self.assertEqual(data["messages"][0]["subject"], "Offer MSG-001")
        app.dependency_overrides.clear()

    def test_api_message_endpoint_returns_full_message(self) -> None:
        self._save_refresh_token()
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            FakeMailboxRepository(),
            token_transport=FakeRefreshTransport(),
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get("/integrations/gmail/messages/MSG-001")

        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["message_id"], "MSG-001")
        self.assertEqual(data["plain_text_body"], "Plain proposal")
        self.assertEqual(data["html_body"], "<p>Plain proposal</p>")
        self.assertEqual(data["attachments"], [])
        self.assertNotIn("access_token", data)
        self.assertNotIn("refresh_token", data)
        app.dependency_overrides.clear()

    def test_api_message_endpoint_returns_safe_gmail_errors(self) -> None:
        class FailingMailboxService:
            def get_full_message(self, message_id: str) -> object:
                raise GmailMailboxError(
                    "Gmail authorization failed. Reconnect Gmail OAuth and try again."
                )

        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: FailingMailboxService()
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get("/integrations/gmail/messages/MSG-001")

        self.assertEqual(response.status_code, 400)
        detail = response.json()["detail"]
        self.assertIn("Reconnect Gmail OAuth", detail)
        self.assertNotIn("access-token", detail)
        self.assertNotIn("refresh-token", detail)
        self.assertNotIn("client-secret", detail)
        app.dependency_overrides.clear()

    def test_classifier_detects_supplier_email_from_subject_and_attachment(self) -> None:
        classifier = SupplierEmailClassifier()
        message = _full_message(
            sender="Sales <sales@vendor.example>",
            subject="Technical and commercial proposal for RFP-2026-IT",
            snippet="Please find our quotation.",
            attachments=[
                {
                    "attachment_id": "ATT-001",
                    "filename": "technical_offer.pdf",
                    "mime_type": "application/pdf",
                    "estimated_size": 2048,
                }
            ],
        )

        result = classifier.classify(message)

        self.assertTrue(result.is_supplier_email)
        self.assertGreaterEqual(result.confidence, 0.5)
        self.assertIn("subject_keyword_match", result.matched_rules)
        self.assertIn("snippet_keyword_match", result.matched_rules)
        self.assertIn("attachment_keyword_match", result.matched_rules)
        self.assertIn("proposal", result.matched_keywords)
        self.assertIn("quotation", result.matched_keywords)

    def test_classifier_uses_configured_supplier_domain(self) -> None:
        classifier = SupplierEmailClassifier(
            SupplierEmailClassifierConfig(
                keywords=("rfp",),
                attachment_keywords=("response",),
                supplier_domains=("vendor.example",),
            )
        )
        message = _full_message(
            sender="Account Team <bids@sub.vendor.example>",
            subject="Monthly update",
            snippet="Account team follow-up.",
            attachments=[],
        )

        result = classifier.classify(message)

        self.assertTrue(result.is_supplier_email)
        self.assertEqual(result.confidence, 0.55)
        self.assertIn("supplier_domain_match", result.matched_rules)
        self.assertEqual(result.matched_keywords, [])

    def test_classifier_matches_exact_keyword(self) -> None:
        classifier = SupplierEmailClassifier(
            SupplierEmailClassifierConfig(
                keywords=("tender",),
                attachment_keywords=(),
                supplier_domains=(),
            )
        )

        result = classifier.classify(
            _full_message(
                sender="Supplier <sales@example.com>",
                subject="Tender response",
                snippet="Attached shortly.",
                attachments=[],
            )
        )

        self.assertEqual(result.confidence, 0.35)
        self.assertFalse(result.is_supplier_email)
        self.assertEqual(result.matched_keywords, ["tender"])

    def test_classifier_matches_keyword_case_insensitively(self) -> None:
        classifier = SupplierEmailClassifier(
            SupplierEmailClassifierConfig(
                keywords=("rfp",),
                attachment_keywords=(),
                supplier_domains=(),
            )
        )

        result = classifier.classify(
            _full_message(
                sender="Supplier <sales@example.com>",
                subject="RFP RESPONSE",
                snippet="Attached shortly.",
                attachments=[],
            )
        )

        self.assertEqual(result.matched_keywords, ["rfp"])
        self.assertIn("subject_keyword_match", result.matched_rules)

    def test_classifier_matches_multi_word_phrase(self) -> None:
        classifier = SupplierEmailClassifier(
            SupplierEmailClassifierConfig(
                keywords=("cahier des charges",),
                attachment_keywords=(),
                supplier_domains=(),
            )
        )

        result = classifier.classify(
            _full_message(
                sender="Supplier <sales@example.com>",
                subject="Réponse au cahier des charges",
                snippet="Bonjour.",
                attachments=[],
            )
        )

        self.assertEqual(result.matched_keywords, ["cahier des charges"])

    def test_classifier_does_not_match_keyword_inside_unrelated_word(self) -> None:
        classifier = SupplierEmailClassifier(
            SupplierEmailClassifierConfig(
                keywords=("bid", "rfp"),
                attachment_keywords=("offer",),
                supplier_domains=(),
            )
        )

        result = classifier.classify(
            _full_message(
                sender="Newsletter <news@example.com>",
                subject="Forbidden tokenization preferences",
                snippet="This covers bidderless examples without a real procurement code.",
                attachments=[
                    {
                        "attachment_id": "ATT-001",
                        "filename": "coffering-notes.pdf",
                        "mime_type": "application/pdf",
                        "estimated_size": 10,
                    }
                ],
            )
        )

        self.assertEqual(result.matched_keywords, [])
        self.assertEqual(result.matched_rules, ["attachments_present"])
        self.assertEqual(result.confidence, 0.1)
        self.assertFalse(result.is_supplier_email)

    def test_classifier_detects_configured_supplier_domain_only(self) -> None:
        classifier = SupplierEmailClassifier(
            SupplierEmailClassifierConfig(
                keywords=("rfp",),
                attachment_keywords=("offer",),
                supplier_domains=("supplier.test",),
            )
        )

        result = classifier.classify(
            _full_message(
                sender="Supplier <contact@supplier.test>",
                subject="Account follow-up",
                snippet="Latest account information.",
                attachments=[],
            )
        )

        self.assertTrue(result.is_supplier_email)
        self.assertEqual(result.confidence, 0.55)
        self.assertEqual(result.matched_rules, ["supplier_domain_match"])

    def test_classifier_detects_configured_supplier_subdomain(self) -> None:
        classifier = SupplierEmailClassifier(
            SupplierEmailClassifierConfig(
                keywords=(),
                attachment_keywords=(),
                supplier_domains=("supplier.test",),
            )
        )

        result = classifier.classify(
            _full_message(
                sender="Supplier <bids.eu@sales.supplier.test>",
                subject="Account follow-up",
                snippet="Latest account information.",
                attachments=[],
            )
        )

        self.assertTrue(result.is_supplier_email)
        self.assertEqual(result.confidence, 0.55)

    def test_classifier_matches_attachment_filename_keyword(self) -> None:
        classifier = SupplierEmailClassifier(
            SupplierEmailClassifierConfig(
                keywords=(),
                attachment_keywords=("offer",),
                supplier_domains=(),
            )
        )

        result = classifier.classify(
            _full_message(
                sender="Supplier <sales@example.com>",
                subject="Files attached",
                snippet="Please review.",
                attachments=[
                    {
                        "attachment_id": "ATT-001",
                        "filename": "technical_offer.pdf",
                        "mime_type": "application/pdf",
                        "estimated_size": 10,
                    }
                ],
            )
        )

        self.assertFalse(result.is_supplier_email)
        self.assertEqual(result.confidence, 0.35)
        self.assertIn("attachment_keyword_match", result.matched_rules)
        self.assertIn("attachments_present", result.matched_rules)
        self.assertEqual(result.matched_keywords, ["offer"])

    def test_classifier_rejects_newsletter_with_broad_technical_language(self) -> None:
        classifier = SupplierEmailClassifier()

        result = classifier.classify(
            _full_message(
                sender="Newsletter <news@example.com>",
                subject="Technical roadmap newsletter",
                snippet="Commercial market trends and technology news.",
                attachments=[],
            )
        )

        self.assertFalse(result.is_supplier_email)
        self.assertEqual(result.confidence, 0.0)

    def test_classifier_confidence_threshold_is_deterministic(self) -> None:
        classifier = SupplierEmailClassifier(
            SupplierEmailClassifierConfig(
                keywords=("rfp", "quotation"),
                attachment_keywords=(),
                supplier_domains=(),
            )
        )

        subject_only = classifier.classify(
            _full_message(
                sender="Supplier <sales@example.com>",
                subject="RFP response",
                snippet="Hello.",
                attachments=[],
            )
        )
        subject_and_snippet = classifier.classify(
            _full_message(
                sender="Supplier <sales@example.com>",
                subject="RFP response",
                snippet="Quotation attached.",
                attachments=[],
            )
        )

        self.assertEqual(subject_only.confidence, 0.35)
        self.assertFalse(subject_only.is_supplier_email)
        self.assertEqual(subject_and_snippet.confidence, 0.55)
        self.assertTrue(subject_and_snippet.is_supplier_email)

    def test_classifier_rejects_unrelated_message(self) -> None:
        classifier = SupplierEmailClassifier(
            SupplierEmailClassifierConfig(
                keywords=("rfp",),
                attachment_keywords=("offer",),
                supplier_domains=("vendor.example",),
            )
        )
        message = _full_message(
            sender="Newsletter <news@example.com>",
            subject="Weekly digest",
            snippet="Company updates.",
            attachments=[],
        )

        result = classifier.classify(message)

        self.assertFalse(result.is_supplier_email)
        self.assertEqual(result.confidence, 0.0)
        self.assertEqual(result.matched_rules, [])
        self.assertEqual(result.matched_keywords, [])

    def test_classifier_from_env_uses_custom_keywords_and_domains(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "GMAIL_SUPPLIER_KEYWORDS": " CustomBid, custombid, , ",
                "GMAIL_SUPPLIER_ATTACHMENT_KEYWORDS": " Pricing,pricing,, ",
                "GMAIL_SUPPLIER_DOMAINS": " @Supplier.Test, supplier.test, , ",
            },
            clear=True,
        ):
            classifier = SupplierEmailClassifier.from_env()

        self.assertEqual(classifier.config.keywords, ("custombid",))
        self.assertEqual(classifier.config.attachment_keywords, ("pricing",))
        self.assertEqual(classifier.config.supplier_domains, ("supplier.test",))

        message = _full_message(
            sender="Supplier <hello@supplier.test>",
            subject="custombid response",
            snippet="Attached.",
            attachments=[
                {
                    "attachment_id": "ATT-002",
                    "filename": "pricing.xlsx",
                    "mime_type": "application/vnd.ms-excel",
                    "estimated_size": 1024,
                }
            ],
        )

        result = classifier.classify(message)

        self.assertTrue(result.is_supplier_email)
        self.assertIn("supplier_domain_match", result.matched_rules)
        self.assertIn("custombid", result.matched_keywords)
        self.assertIn("pricing", result.matched_keywords)

    def test_api_classification_endpoint_returns_classification(self) -> None:
        self._save_refresh_token()
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            FakeMailboxRepository(),
            token_transport=FakeRefreshTransport(),
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        app.dependency_overrides[get_supplier_email_classifier] = lambda: SupplierEmailClassifier()
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get("/integrations/gmail/messages/MSG-001/classification")

        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["message_id"], "MSG-001")
        self.assertTrue(data["is_supplier_email"])
        self.assertIn("subject_keyword_match", data["matched_rules"])
        self.assertIn("offer", data["matched_keywords"])
        app.dependency_overrides.clear()

    def test_api_classification_pipeline_detects_realistic_procurement_email(self) -> None:
        self._save_refresh_token()
        gmail_repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                _gmail_full_api_message(
                    sender="Supplier <sales@supplier.example>",
                    subject="Commercial Offer for RFP-2026",
                    snippet="Please find our quotation and technical proposal attached.",
                    payload={
                        "mimeType": "multipart/mixed",
                        "parts": [
                            {
                                "mimeType": "text/plain",
                                "body": {"data": _b64("Please find our proposal attached.")},
                            },
                            {
                                "mimeType": "application/pdf",
                                "filename": "technical_offer.pdf",
                                "body": {
                                    "attachmentId": "ATT-RFP-2026",
                                    "size": 4096,
                                },
                            },
                        ],
                    },
                )
            )
        )
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            gmail_repository,
            token_transport=FakeRefreshTransport(),
        )
        classifier = CapturingSupplierEmailClassifier()
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        app.dependency_overrides[get_supplier_email_classifier] = lambda: classifier
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get("/integrations/gmail/messages/MSG-RFP-2026/classification")

        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertTrue(data["is_supplier_email"])
        self.assertGreaterEqual(data["confidence"], 0.5)
        self.assertIn("subject_keyword_match", data["matched_rules"])
        self.assertIn("snippet_keyword_match", data["matched_rules"])
        self.assertIn("attachment_keyword_match", data["matched_rules"])
        self.assertIn("attachments_present", data["matched_rules"])
        self.assertIn("offer", data["matched_keywords"])
        self.assertIn("proposal", data["matched_keywords"])
        self.assertIn("quotation", data["matched_keywords"])
        self.assertEqual(len(classifier.messages), 1)
        parsed_message = classifier.messages[0]
        self.assertEqual(parsed_message.sender, "Supplier <sales@supplier.example>")
        self.assertEqual(parsed_message.subject, "Commercial Offer for RFP-2026")
        self.assertEqual(
            parsed_message.snippet,
            "Please find our quotation and technical proposal attached.",
        )
        self.assertEqual(len(parsed_message.attachments), 1)
        self.assertEqual(parsed_message.attachments[0].filename, "technical_offer.pdf")
        self.assertEqual(parsed_message.attachments[0].attachment_id, "ATT-RFP-2026")
        app.dependency_overrides.clear()

    def test_api_classification_pipeline_rejects_unrelated_newsletter(self) -> None:
        self._save_refresh_token()
        gmail_repository = GmailAPIMailboxRepository(
            transport=StaticGmailAPITransport(
                _gmail_full_api_message(
                    sender="Newsletter <news@example.com>",
                    subject="Weekly product news",
                    snippet="Read the latest account and market updates.",
                    payload={
                        "mimeType": "text/plain",
                        "body": {"data": _b64("This is a general newsletter.")},
                    },
                )
            )
        )
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            gmail_repository,
            token_transport=FakeRefreshTransport(),
        )
        classifier = CapturingSupplierEmailClassifier()
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        app.dependency_overrides[get_supplier_email_classifier] = lambda: classifier
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get("/integrations/gmail/messages/MSG-NEWS/classification")

        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertFalse(data["is_supplier_email"])
        self.assertLess(data["confidence"], 0.5)
        self.assertEqual(data["matched_rules"], [])
        self.assertEqual(data["matched_keywords"], [])
        self.assertEqual(len(classifier.messages), 1)
        parsed_message = classifier.messages[0]
        self.assertEqual(parsed_message.sender, "Newsletter <news@example.com>")
        self.assertEqual(parsed_message.subject, "Weekly product news")
        self.assertEqual(parsed_message.snippet, "Read the latest account and market updates.")
        self.assertEqual(parsed_message.attachments, [])
        app.dependency_overrides.clear()

    def test_api_classification_endpoint_returns_safe_retrieval_errors(self) -> None:
        class FailingMailboxService:
            def get_full_message(self, message_id: str) -> object:
                raise GmailMailboxError(
                    "Gmail authorization failed. Reconnect Gmail OAuth and try again."
                )

        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: FailingMailboxService()
        app.dependency_overrides[get_supplier_email_classifier] = lambda: SupplierEmailClassifier()
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get("/integrations/gmail/messages/MSG-001/classification")

        self.assertEqual(response.status_code, 400)
        detail = response.json()["detail"]
        self.assertIn("Reconnect Gmail OAuth", detail)
        self.assertNotIn("access-token", detail)
        self.assertNotIn("refresh-token", detail)
        app.dependency_overrides.clear()

    def test_download_valid_pdf_attachment(self) -> None:
        service, repository = self._attachment_service(
            filename="technical_offer.pdf",
            mime_type="application/pdf",
            content=b"%PDF-1.4",
        )

        result = service.download_attachment("MSG-001", "ATT-001")

        self.assertEqual(result.content, b"%PDF-1.4")
        self.assertEqual(result.mime_type, "application/pdf")
        self.assertEqual(result.filename, "technical_offer.pdf")
        self.assertEqual(repository.attachment_calls, [("fresh-access-token", "MSG-001", "ATT-001")])

    def test_download_valid_docx_attachment(self) -> None:
        service, _ = self._attachment_service(
            filename="offer.docx",
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            content=b"PK-docx",
        )

        result = service.download_attachment("MSG-001", "ATT-001")

        self.assertEqual(result.content, b"PK-docx")
        self.assertEqual(
            result.mime_type,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

    def test_download_valid_xlsx_attachment(self) -> None:
        service, _ = self._attachment_service(
            filename="pricing.xlsx",
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            content=b"PK-xlsx",
        )

        result = service.download_attachment("MSG-001", "ATT-001")

        self.assertEqual(result.content, b"PK-xlsx")
        self.assertEqual(
            result.mime_type,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def test_download_falls_back_for_missing_mime_type(self) -> None:
        service, _ = self._attachment_service(
            filename="offer.bin",
            mime_type="",
            content=b"bytes",
        )

        result = service.download_attachment("MSG-001", "ATT-001")

        self.assertEqual(result.mime_type, "application/octet-stream")

    def test_download_falls_back_for_malformed_mime_type(self) -> None:
        service, _ = self._attachment_service(
            filename="offer.bin",
            mime_type="not-a-media-type",
            content=b"bytes",
        )

        result = service.download_attachment("MSG-001", "ATT-001")

        self.assertEqual(result.mime_type, "application/octet-stream")

    def test_download_falls_back_for_crlf_mime_injection(self) -> None:
        service, _ = self._attachment_service(
            filename="offer.pdf",
            mime_type="application/pdf\r\nX-Evil: yes",
            content=b"bytes",
        )

        result = service.download_attachment("MSG-001", "ATT-001")

        self.assertEqual(result.mime_type, "application/octet-stream")

    def test_download_falls_back_for_unsafe_mime_parameters(self) -> None:
        service, _ = self._attachment_service(
            filename="offer.pdf",
            mime_type='application/pdf; charset="utf-8"',
            content=b"bytes",
        )

        result = service.download_attachment("MSG-001", "ATT-001")

        self.assertEqual(result.mime_type, "application/octet-stream")

    def test_download_sanitizes_filename(self) -> None:
        service, _ = self._attachment_service(
            filename="technical offer final?.pdf",
            mime_type="application/pdf",
            content=b"pdf",
        )

        result = service.download_attachment("MSG-001", "ATT-001")

        self.assertEqual(result.filename, "technical_offer_final_.pdf")

    def test_download_prevents_path_traversal_filename(self) -> None:
        service, _ = self._attachment_service(
            filename="..\\..\\secret/offer.pdf",
            mime_type="application/pdf",
            content=b"pdf",
        )

        result = service.download_attachment("MSG-001", "ATT-001")

        self.assertEqual(result.filename, "offer.pdf")
        self.assertNotIn("..", result.filename)
        self.assertNotIn("/", result.filename)
        self.assertNotIn("\\", result.filename)

    def test_download_uses_missing_filename_fallback(self) -> None:
        service, _ = self._attachment_service(
            filename="",
            mime_type="application/pdf",
            content=b"pdf",
        )

        result = service.download_attachment("MSG-001", "ATT-001")

        self.assertEqual(result.filename, "gmail-attachment-ATT-001")

    def test_download_rejects_attachment_not_found(self) -> None:
        service, _ = self._attachment_service(
            filename="offer.pdf",
            mime_type="application/pdf",
            content=b"pdf",
        )

        with self.assertRaisesRegex(GmailMailboxError, "not found"):
            service.download_attachment("MSG-001", "MISSING")

    def test_download_rejects_metadata_without_valid_attachment_id(self) -> None:
        service, _ = self._attachment_service(
            attachment_id=None,
            filename="offer.pdf",
            mime_type="application/pdf",
            content=b"pdf",
        )

        with self.assertRaisesRegex(GmailMailboxError, "not found"):
            service.download_attachment("MSG-001", "ATT-001")

    def test_download_rejects_oversized_attachment_from_metadata(self) -> None:
        service, repository = self._attachment_service(
            filename="large.pdf",
            mime_type="application/pdf",
            content=b"small",
            estimated_size=2 * 1024 * 1024,
            max_attachment_size_mb=1,
        )

        with self.assertRaisesRegex(GmailMailboxError, "size limit"):
            service.download_attachment("MSG-001", "ATT-001")

        self.assertEqual(repository.attachment_calls, [])

    def test_download_rejects_oversized_attachment_from_decoded_content(self) -> None:
        service, _ = self._attachment_service(
            filename="large.pdf",
            mime_type="application/pdf",
            content=(2 * 1024 * 1024) * b"x",
            estimated_size=None,
            max_attachment_size_mb=1,
        )

        with self.assertRaisesRegex(GmailMailboxError, "size limit"):
            service.download_attachment("MSG-001", "ATT-001")

    def test_download_rejects_malformed_gmail_payload(self) -> None:
        service, _ = self._attachment_service(
            filename="offer.pdf",
            mime_type="application/pdf",
            content=b"pdf",
            payload={"not_data": "missing"},
        )

        with self.assertRaisesRegex(GmailMailboxError, "malformed attachment payload"):
            service.download_attachment("MSG-001", "ATT-001")

    def test_download_rejects_invalid_base64(self) -> None:
        service, _ = self._attachment_service(
            filename="offer.pdf",
            mime_type="application/pdf",
            content=b"pdf",
            payload={"data": "not valid !!"},
        )

        with self.assertRaisesRegex(GmailMailboxError, "invalid encoded attachment content"):
            service.download_attachment("MSG-001", "ATT-001")

    def test_download_rejects_empty_attachment_data(self) -> None:
        service, _ = self._attachment_service(
            filename="offer.pdf",
            mime_type="application/pdf",
            content=b"pdf",
            payload={"data": ""},
        )

        with self.assertRaisesRegex(GmailMailboxError, "empty"):
            service.download_attachment("MSG-001", "ATT-001")

    def test_download_handles_safe_gmail_api_errors(self) -> None:
        repository = GmailAPIMailboxRepository(
            transport=RaisingGmailAPITransport(
                urllib.error.HTTPError(
                    url="https://gmail.example.test",
                    code=403,
                    msg="secret access-token body",
                    hdrs=None,
                    fp=None,
                )
            )
        )

        with self.assertRaisesRegex(GmailMailboxError, "authorization failed") as context:
            repository.get_attachment("access-token", "MSG-001", "ATT-001")

        message = str(context.exception)
        self.assertNotIn("access-token", message)
        self.assertNotIn("secret", message)

    def test_attachment_size_limit_from_env_defaults_and_validates(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(GmailMailboxService.max_attachment_size_mb_from_env(), 15)
        with patch.dict("os.environ", {"GMAIL_MAX_ATTACHMENT_SIZE_MB": "25"}, clear=True):
            self.assertEqual(GmailMailboxService.max_attachment_size_mb_from_env(), 25)
        for value in ("0", "26", "large"):
            with self.subTest(value=value):
                with patch.dict("os.environ", {"GMAIL_MAX_ATTACHMENT_SIZE_MB": value}, clear=True):
                    with self.assertRaisesRegex(GmailMailboxError, "GMAIL_MAX_ATTACHMENT_SIZE_MB"):
                        GmailMailboxService.max_attachment_size_mb_from_env()

    def test_extract_text_pdf(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(
                filename="offer.pdf",
                mime_type="application/pdf",
                content=_text_pdf_bytes(),
            )
        )

        self.assertEqual(result.extraction_status, "completed")
        self.assertEqual(result.detected_document_type, "pdf")
        self.assertEqual(result.page_count, 1)
        self.assertIn("Hello PDF text", result.extracted_text)

    def test_extract_image_only_pdf_returns_warning(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(
                filename="blank.pdf",
                mime_type="application/pdf",
                content=_image_only_pdf_bytes(),
            )
        )

        self.assertEqual(result.extraction_status, "completed_with_warnings")
        self.assertEqual(result.page_count, 1)
        self.assertEqual(result.extracted_text.strip(), "")
        self.assertTrue(any("no extractable" in warning for warning in result.warnings))

    def test_extract_malformed_pdf_fails_safely(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(filename="bad.pdf", mime_type="application/pdf", content=b"%PDF bad")
        )

        self.assertEqual(result.extraction_status, "failed")
        self.assertNotIn("access-token", " ".join(result.warnings))

    def test_extract_docx_paragraphs(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(
                filename="offer.docx",
                mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                content=_docx_bytes(paragraphs=["First paragraph", "Second paragraph"]),
            )
        )

        self.assertEqual(result.extraction_status, "completed")
        self.assertIn("First paragraph", result.extracted_text)
        self.assertIn("Second paragraph", result.extracted_text)

    def test_extract_docx_tables(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(
                filename="offer.docx",
                mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                content=_docx_bytes(
                    paragraphs=["Pricing"],
                    table_rows=[["Item", "Price"], ["Laptop", "1200 EUR"]],
                ),
            )
        )

        self.assertIn("Pricing", result.extracted_text)
        self.assertIn("Item\tPrice", result.extracted_text)
        self.assertIn("Laptop\t1200 EUR", result.extracted_text)

    def test_extract_malformed_docx_fails_safely(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(
                filename="bad.docx",
                mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                content=b"not a zip",
            )
        )

        self.assertEqual(result.extraction_status, "failed")
        self.assertTrue(any("DOCX" in warning for warning in result.warnings))

    def test_extract_xlsx_multiple_sheets(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(
                filename="pricing.xlsx",
                mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                content=_xlsx_bytes(),
            )
        )

        self.assertEqual(result.extraction_status, "completed")
        self.assertEqual(result.sheet_names, ["Technical", "Commercial"])
        self.assertIn("[Sheet: Technical]", result.extracted_text)
        self.assertIn("Requirement\tCompliant", result.extracted_text)
        self.assertIn("[Sheet: Commercial]", result.extracted_text)
        self.assertIn("Price\t1200", result.extracted_text)

    def test_extract_xlsx_formula_cells_are_not_executed(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(
                filename="pricing.xlsx",
                mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                content=_xlsx_bytes(with_formula=True),
            )
        )

        self.assertNotIn("=1+1", result.extracted_text)
        self.assertTrue(any("formulas were not evaluated" in warning for warning in result.warnings))

    def test_extract_xlsx_limits(self) -> None:
        service = GmailDocumentExtractionService(
            GmailDocumentExtractionConfig(
                max_extracted_text_chars=500000,
                max_xlsx_sheets=1,
                max_xlsx_rows_per_sheet=1,
                max_xlsx_columns=1,
            )
        )

        result = service.extract(
            _download(
                filename="pricing.xlsx",
                mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                content=_xlsx_bytes(),
            )
        )

        self.assertEqual(result.sheet_names, ["Technical"])
        self.assertIn("sheet limit", " ".join(result.warnings))
        self.assertIn("row limit", " ".join(result.warnings))
        self.assertIn("column limit", " ".join(result.warnings))

    def test_extract_txt(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(
                filename="notes.txt",
                mime_type="text/plain",
                content="Premiere ligne\nDeuxieme ligne".encode("utf-8"),
            )
        )

        self.assertEqual(result.detected_document_type, "txt")
        self.assertIn("Premiere ligne", result.extracted_text)

    def test_extract_csv(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(
                filename="pricing.csv",
                mime_type="text/csv",
                content=b"item,price\nLaptop,1200\n",
            )
        )

        self.assertEqual(result.detected_document_type, "csv")
        self.assertIn("item,price", result.extracted_text)
        self.assertIn("Laptop,1200", result.extracted_text)

    def test_extract_unsupported_type(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(filename="image.png", mime_type="image/png", content=b"png")
        )

        self.assertEqual(result.extraction_status, "unsupported")
        self.assertEqual(result.detected_document_type, "unsupported")
        self.assertEqual(result.extracted_text, "")

    def test_extract_truncates_text(self) -> None:
        service = GmailDocumentExtractionService(
            GmailDocumentExtractionConfig(max_extracted_text_chars=10)
        )

        result = service.extract(
            _download(filename="notes.txt", mime_type="text/plain", content=b"1234567890abcdef")
        )

        self.assertEqual(result.extracted_text, "1234567890")
        self.assertEqual(result.extraction_status, "completed_with_warnings")
        self.assertTrue(any("truncated" in warning for warning in result.warnings))
        self.assertEqual(
            result.warnings.count("Extracted text was truncated at the configured character limit."),
            1,
        )

    def test_extract_pdf_respects_page_limit(self) -> None:
        service = GmailDocumentExtractionService(
            GmailDocumentExtractionConfig(max_pdf_pages=2)
        )

        with patch.object(
            gmail_document_extractor,
            "PdfReader",
            return_value=_FakePdfReader(["Page one", "Page two", "Page three"]),
        ):
            result = service.extract(
                _download(filename="offer.pdf", mime_type="application/pdf", content=b"pdf")
            )

        self.assertEqual(result.page_count, 3)
        self.assertIn("Page one", result.extracted_text)
        self.assertIn("Page two", result.extracted_text)
        self.assertNotIn("Page three", result.extracted_text)
        self.assertTrue(any("page limit" in warning for warning in result.warnings))

    def test_extract_pdf_character_limit_stops_later_pages(self) -> None:
        pages = [
            _FakePdfPage("abc"),
            _FakePdfPage("should not be extracted"),
        ]
        service = GmailDocumentExtractionService(
            GmailDocumentExtractionConfig(max_extracted_text_chars=3)
        )

        with patch.object(
            gmail_document_extractor,
            "PdfReader",
            return_value=_FakePdfReader(pages),
        ):
            result = service.extract(
                _download(filename="offer.pdf", mime_type="application/pdf", content=b"pdf")
            )

        self.assertEqual(result.extracted_text, "abc")
        self.assertEqual(pages[0].extract_calls, 1)
        self.assertEqual(pages[1].extract_calls, 0)
        self.assertEqual(
            result.warnings.count("Extracted text was truncated at the configured character limit."),
            1,
        )

    def test_extract_docx_progressive_truncation(self) -> None:
        service = GmailDocumentExtractionService(
            GmailDocumentExtractionConfig(max_extracted_text_chars=12)
        )

        result = service.extract(
            _download(
                filename="offer.docx",
                mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                content=_docx_bytes(paragraphs=["First paragraph", "Second paragraph"]),
            )
        )

        self.assertEqual(result.extracted_text, "First paragr")
        self.assertNotIn("Second", result.extracted_text)
        self.assertEqual(
            result.warnings.count("Extracted text was truncated at the configured character limit."),
            1,
        )

    def test_extract_xlsx_progressive_truncation(self) -> None:
        service = GmailDocumentExtractionService(
            GmailDocumentExtractionConfig(max_extracted_text_chars=24)
        )

        result = service.extract(
            _download(
                filename="pricing.xlsx",
                mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                content=_xlsx_bytes(),
            )
        )

        self.assertEqual(len(result.extracted_text), 24)
        self.assertNotIn("Commercial", result.extracted_text)
        self.assertEqual(
            result.warnings.count("Extracted text was truncated at the configured character limit."),
            1,
        )

    def test_extract_xlsx_closes_workbook_on_success(self) -> None:
        workbook = _FakeWorkbook(raise_on_iter=False)
        service = GmailDocumentExtractionService()

        with patch.object(
            gmail_document_extractor,
            "load_workbook",
            return_value=workbook,
        ):
            result = service.extract(
                _download(
                    filename="pricing.xlsx",
                    mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    content=_xlsx_bytes(),
                )
            )

        self.assertEqual(result.extraction_status, "completed")
        self.assertTrue(workbook.closed)

    def test_extract_xlsx_closes_workbook_on_failure(self) -> None:
        workbook = _FakeWorkbook(raise_on_iter=True)
        service = GmailDocumentExtractionService()

        with patch.object(
            gmail_document_extractor,
            "load_workbook",
            return_value=workbook,
        ):
            result = service.extract(
                _download(
                    filename="pricing.xlsx",
                    mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    content=_xlsx_bytes(),
                )
            )

        self.assertEqual(result.extraction_status, "failed")
        self.assertTrue(workbook.closed)

    def test_extract_rejects_suspicious_office_zip_compression_ratio(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(
                filename="suspicious.docx",
                mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                content=_suspicious_zip_bytes(),
            )
        )

        self.assertEqual(result.extraction_status, "failed")
        warning_text = " ".join(result.warnings)
        self.assertIn("DOCX is malformed or unreadable", warning_text)
        self.assertNotIn("word/document.xml", warning_text)
        self.assertNotIn("refresh-token", warning_text)

    def test_extract_accepts_valid_normal_office_zip(self) -> None:
        service = GmailDocumentExtractionService()

        result = service.extract(
            _download(
                filename="normal.docx",
                mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                content=_docx_bytes(paragraphs=["Normal office document"]),
            )
        )

        self.assertEqual(result.extraction_status, "completed")
        self.assertIn("Normal office document", result.extracted_text)

    def test_extraction_config_from_env_validates_values(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "GMAIL_MAX_EXTRACTED_TEXT_CHARS": "2000",
                "GMAIL_MAX_XLSX_SHEETS": "2",
                "GMAIL_MAX_XLSX_ROWS_PER_SHEET": "3",
                "GMAIL_MAX_XLSX_COLUMNS": "4",
                "GMAIL_MAX_PDF_PAGES": "5",
            },
            clear=True,
        ):
            config = GmailDocumentExtractionService.from_env().config

        self.assertEqual(config.max_extracted_text_chars, 2000)
        self.assertEqual(config.max_xlsx_sheets, 2)
        self.assertEqual(config.max_xlsx_rows_per_sheet, 3)
        self.assertEqual(config.max_xlsx_columns, 4)
        self.assertEqual(config.max_pdf_pages, 5)

        for key, value in (
            ("GMAIL_MAX_EXTRACTED_TEXT_CHARS", "0"),
            ("GMAIL_MAX_XLSX_SHEETS", "-1"),
            ("GMAIL_MAX_XLSX_ROWS_PER_SHEET", "many"),
            ("GMAIL_MAX_XLSX_COLUMNS", "1001"),
            ("GMAIL_MAX_PDF_PAGES", "5001"),
        ):
            with self.subTest(key=key, value=value):
                with patch.dict("os.environ", {key: value}, clear=True):
                    with self.assertRaisesRegex(Exception, key):
                        GmailDocumentExtractionService.from_env()

    def test_api_attachment_endpoint_returns_headers_and_media_type(self) -> None:
        service, _ = self._attachment_service(
            filename="technical_offer.pdf",
            mime_type="application/pdf",
            content=b"%PDF-1.4",
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get("/integrations/gmail/messages/MSG-001/attachments/ATT-001")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"%PDF-1.4")
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertEqual(response.headers["content-length"], str(len(b"%PDF-1.4")))
        self.assertIn("technical_offer.pdf", response.headers["content-disposition"])
        app.dependency_overrides.clear()

    def test_api_attachment_endpoint_returns_safe_errors_without_credentials(self) -> None:
        class FailingMailboxService:
            def download_attachment(self, message_id: str, attachment_id: str) -> object:
                raise GmailMailboxError(
                    "Gmail authorization failed. Reconnect Gmail OAuth and try again."
                )

        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: FailingMailboxService()
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get("/integrations/gmail/messages/MSG-001/attachments/ATT-001")

        self.assertEqual(response.status_code, 400)
        detail = response.json()["detail"]
        self.assertIn("Reconnect Gmail OAuth", detail)
        self.assertNotIn("access-token", detail)
        self.assertNotIn("refresh-token", detail)
        self.assertNotIn("client-secret", detail)
        app.dependency_overrides.clear()

    def test_api_attachment_extract_endpoint_returns_response_shape(self) -> None:
        service, _ = self._attachment_service(
            filename="notes.txt",
            mime_type="text/plain",
            content=b"Supplier response text",
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        app.dependency_overrides[get_gmail_document_extraction_service] = (
            lambda: GmailDocumentExtractionService()
        )
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get(
            "/integrations/gmail/messages/MSG-001/attachments/ATT-001/extract"
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["message_id"], "MSG-001")
        self.assertEqual(data["attachment_id"], "ATT-001")
        self.assertEqual(data["filename"], "notes.txt")
        self.assertEqual(data["mime_type"], "text/plain")
        self.assertEqual(data["detected_document_type"], "txt")
        self.assertEqual(data["extracted_text"], "Supplier response text")
        self.assertEqual(data["page_count"], None)
        self.assertEqual(data["sheet_names"], [])
        self.assertEqual(data["warnings"], [])
        self.assertEqual(data["extraction_status"], "completed")
        app.dependency_overrides.clear()

    def test_api_attachment_extract_endpoint_returns_safe_errors_without_credentials(self) -> None:
        class FailingMailboxService:
            def download_attachment(
                self,
                message_id: str,
                attachment_id: str,
            ) -> object:
                raise GmailMailboxError(
                    "Gmail authorization failed. Reconnect Gmail OAuth and try again."
                )

        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: FailingMailboxService()
        app.dependency_overrides[get_gmail_document_extraction_service] = (
            lambda: GmailDocumentExtractionService()
        )
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get(
            "/integrations/gmail/messages/MSG-001/attachments/ATT-001/extract"
        )

        self.assertEqual(response.status_code, 400)
        detail = response.json()["detail"]
        self.assertIn("Reconnect Gmail OAuth", detail)
        self.assertNotIn("access-token", detail)
        self.assertNotIn("refresh-token", detail)
        self.assertNotIn("client-secret", detail)
        app.dependency_overrides.clear()

    def test_supplier_response_extracts_english_quotation_fields(self) -> None:
        service = SupplierResponseExtractionService()
        message = _supplier_message(
            sender="Supplier <sales@supplier.example>",
            subject="Commercial Offer for RFP-2026",
            body="Please find our quotation attached.",
        )
        document = _extracted_document(
            text=(
                "Quotation reference: QUO-2026-001\n"
                "Tender reference: RFP-2026\n"
                "Currency: EUR\n"
                "Total: 12,500.00 EUR\n"
                "VAT: 2,500.00 EUR\n"
                "Total TTC: 15,000.00 EUR\n"
                "Delivery time: 30 days\n"
                "Delivery date: 2026-09-15\n"
                "Validity: 60 days\n"
                "Payment terms: 30 days end of month\n"
                "Warranty: 24 months\n"
                "Country of origin: France\n"
                "Incoterm: DDP\n"
                "Contact name: Alice Martin\n"
                "Phone: +33 1 23 45 67 89\n"
            )
        )

        result = service.build_response(
            message,
            _supplier_classification(message.message_id),
            [document],
        )
        fields = _fields_by_name(result)

        self.assertEqual(result.extraction_status, "completed")
        self.assertEqual(fields["supplier_name"].value, "Supplier")
        self.assertEqual(fields["supplier_email"].value, "sales@supplier.example")
        self.assertEqual(fields["supplier_domain"].value, "supplier.example")
        self.assertEqual(fields["quotation_reference"].value, "QUO-2026-001")
        self.assertEqual(fields["tender_reference"].value, "RFP-2026")
        self.assertEqual(fields["currency"].value, "EUR")
        self.assertEqual(fields["total_price"].value, 12500.0)
        self.assertEqual(fields["tax_amount"].value, 2500.0)
        self.assertEqual(fields["price_including_tax"].value, 15000.0)
        self.assertEqual(fields["delivery_lead_time"].value, {"value": 30, "unit": "days"})
        self.assertEqual(fields["delivery_date"].value, "2026-09-15")
        self.assertEqual(fields["offer_validity"].value, "60 days")
        self.assertEqual(fields["payment_terms"].value, "30 days end of month")
        self.assertEqual(fields["warranty"].value, "24 months")
        self.assertEqual(fields["country_of_origin"].value, "France")
        self.assertEqual(fields["incoterm"].value, "DDP")
        self.assertEqual(fields["contact_name"].value, "Alice Martin")
        self.assertEqual(fields["contact_phone"].value, "+33 1 23 45 67 89")
        self.assertEqual(fields["detected_language"].value, "en")
        self.assertEqual(fields["source_message_id"].value, "MSG-SUPPLIER")
        self.assertEqual(fields["source_attachment_ids"].value, ["ATT-001"])
        self.assertEqual(fields["total_price"].source_type, "attachment")
        self.assertEqual(fields["total_price"].source_attachment_id, "ATT-001")
        self.assertIn("Total: 12,500.00 EUR", fields["total_price"].evidence)

    def test_supplier_response_extracts_french_quotation_fields(self) -> None:
        service = SupplierResponseExtractionService()
        message = _supplier_message(
            sender="Fournisseur <contact@fournisseur.example>",
            subject="Offre commerciale AO-2026",
            body="Veuillez trouver notre devis.",
        )
        document = _extracted_document(
            text=(
                "Référence devis: DEV-2026-44\n"
                "Référence appel d'offres: AO-2026\n"
                "Devise: MAD\n"
                "Montant total: 1 234,56 MAD\n"
                "TVA: 246,91 MAD\n"
                "Total TTC: 1 481,47 MAD\n"
                "Délai de livraison: 4 semaines\n"
                "Validité de l'offre: 90 jours\n"
                "Conditions de paiement: 50% à la commande\n"
                "Garantie: 12 mois\n"
                "Pays d'origine: Maroc\n"
                "Incoterm: DAP\n"
                "Téléphone: +212 522 00 00 00\n"
            ),
        )

        fields = _fields_by_name(
            service.build_response(
                message,
                _supplier_classification(message.message_id),
                [document],
            )
        )

        self.assertEqual(fields["detected_language"].value, "fr")
        self.assertEqual(fields["quotation_reference"].value, "DEV-2026-44")
        self.assertEqual(fields["tender_reference"].value, "AO-2026")
        self.assertEqual(fields["currency"].value, "MAD")
        self.assertEqual(fields["total_price"].value, 1234.56)
        self.assertEqual(fields["price_including_tax"].value, 1481.47)
        self.assertEqual(fields["delivery_lead_time"].value, {"value": 4, "unit": "weeks"})
        self.assertEqual(fields["incoterm"].value, "DAP")

    def test_supplier_response_missing_and_ambiguous_values(self) -> None:
        service = SupplierResponseExtractionService()
        message = _supplier_message(body="Total: twelve thousand\nDelivery date: 09/10/11")

        result = service.build_response(
            message,
            _supplier_classification(message.message_id),
            [_extracted_document(text="Total: twelve thousand\nDelivery date: 09/10/11")],
        )
        fields = _fields_by_name(result)

        self.assertNotIn("total_price", fields)
        self.assertNotIn("delivery_date", fields)
        self.assertIn("total_price", result.missing_fields)
        self.assertIn("delivery_date", result.missing_fields)

    def test_supplier_response_multiple_attachment_sources_and_unsupported_skip(self) -> None:
        service = SupplierResponseExtractionService()
        message = _supplier_message()
        result = service.build_response(
            message,
            _supplier_classification(message.message_id),
            [
                _extracted_document(
                    attachment_id="ATT-001",
                    filename="commercial.pdf",
                    text="Total: 1000 EUR",
                ),
                _extracted_document(
                    attachment_id="ATT-002",
                    filename="technical.docx",
                    text="Warranty: 36 months",
                ),
                _extracted_document(
                    attachment_id="ATT-003",
                    filename="image.png",
                    text="",
                    extraction_status="unsupported",
                ),
            ],
        )
        fields = _fields_by_name(result)

        self.assertEqual(fields["total_price"].source_attachment_id, "ATT-001")
        self.assertEqual(fields["warranty"].source_attachment_id, "ATT-002")
        self.assertIn("ATT-003", result.source_attachment_ids)
        self.assertTrue(any("unsupported" in warning for warning in result.warnings))

    def test_supplier_response_rejects_non_supplier_email(self) -> None:
        service = SupplierResponseExtractionService()
        message = _supplier_message(sender="Newsletter <news@example.com>")
        classification = GmailSupplierEmailClassification(
            message_id=message.message_id,
            is_supplier_email=False,
            confidence=0.0,
            matched_rules=[],
            matched_keywords=[],
        )

        result = service.build_response(message, classification, [])

        self.assertEqual(result.extraction_status, "rejected_non_supplier")
        self.assertEqual(result.extracted_fields, [])
        self.assertIn("supplier_name", result.missing_fields)

    def test_supplier_response_evidence_is_truncated_and_sanitized(self) -> None:
        service = SupplierResponseExtractionService(
            config=type(
                "Config",
                (),
                {
                    "max_attachments_per_response": 10,
                    "max_evidence_chars": 60,
                    "supplier_confidence_threshold": 0.5,
                },
            )()
        )
        long_line = "Total: " + "9" * 200 + " EUR"

        result = service.build_response(
            _supplier_message(),
            _supplier_classification("MSG-SUPPLIER"),
            [_extracted_document(text=long_line)],
        )

        evidence = _fields_by_name(result)["total_price"].evidence
        self.assertLessEqual(len(evidence), 60)
        self.assertNotIn("\x00", evidence)

    def test_supplier_response_repository_idempotent_and_filters(self) -> None:
        repository = SQLiteGmailSupplierResponseRepository(self.database)
        service = SupplierResponseExtractionService()
        response = service.build_response(
            _supplier_message(),
            _supplier_classification("MSG-SUPPLIER"),
            [_extracted_document(text="Tender reference: RFP-2026\nTotal: 1000 EUR")],
        )

        first = repository.save_response(response)
        second = repository.save_response(response)
        fetched = repository.get_response(first.response_id)
        listed = repository.list_responses(
            supplier_email="sales@supplier.example",
            tender_reference="RFP-2026",
            extraction_status="completed",
        )

        self.assertEqual(first.response_id, second.response_id)
        self.assertIsNotNone(fetched)
        self.assertEqual(repository.count_responses(), 1)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0].message_id, "MSG-SUPPLIER")

    def test_supplier_response_repository_preserves_created_at_and_returns_canonical(self) -> None:
        repository = SQLiteGmailSupplierResponseRepository(self.database)
        service = SupplierResponseExtractionService()
        first_response = service.build_response(
            _supplier_message(),
            _supplier_classification("MSG-SUPPLIER"),
            [_extracted_document(text="Tender reference: RFP-2026\nTotal: 1000 EUR")],
        )
        first = repository.save_response(first_response)
        later_response = service.build_response(
            _supplier_message(),
            _supplier_classification("MSG-SUPPLIER"),
            [_extracted_document(text="Tender reference: RFP-2026\nTotal: 1200 EUR")],
        )

        second = repository.save_response(later_response)

        self.assertEqual(second.created_at, first.created_at)
        self.assertNotEqual(second.created_at, later_response.created_at)
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT created_at, response_json
                FROM gmail_supplier_responses
                WHERE response_id = ?
                """,
                (first.response_id,),
            ).fetchone()
        self.assertEqual(row["created_at"], first.created_at)
        self.assertIn(f'"created_at": "{first.created_at}"', row["response_json"])
        self.assertEqual(repository.get_response(first.response_id).created_at, first.created_at)

    def test_supplier_response_amount_formats_and_ambiguity(self) -> None:
        service = SupplierResponseExtractionService()
        cases = {
            "Total: 1,234.56 EUR": 1234.56,
            "Total: 1 234,56 EUR": 1234.56,
            "Total: 1234.56 EUR": 1234.56,
            "Total: 1234,56 EUR": 1234.56,
            "Total: 1.234,56 EUR": 1234.56,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                result = service.build_response(
                    _supplier_message(),
                    _supplier_classification("MSG-SUPPLIER"),
                    [_extracted_document(text=text)],
                )
                self.assertEqual(_fields_by_name(result)["total_price"].value, expected)

        for text in ("Total: 1,234 EUR", "Total: 1.234 EUR"):
            with self.subTest(text=text):
                result = service.build_response(
                    _supplier_message(),
                    _supplier_classification("MSG-SUPPLIER"),
                    [_extracted_document(text=text)],
                )
                self.assertNotIn("total_price", _fields_by_name(result))
                self.assertIn("total_price", result.missing_fields)
                self.assertEqual(
                    result.warnings.count("Ambiguous amount format was skipped."),
                    1,
                )

    def test_supplier_response_currency_conflict_and_same_line_currency(self) -> None:
        service = SupplierResponseExtractionService()
        same_line = service.build_response(
            _supplier_message(),
            _supplier_classification("MSG-SUPPLIER"),
            [_extracted_document(text="Total: 1000 MAD\nPayment terms: Wire transfer in EUR")],
        )
        same_fields = _fields_by_name(same_line)
        self.assertEqual(same_fields["currency"].value, "MAD")
        self.assertEqual(same_fields["currency"].evidence, "Total: 1000 MAD")

        conflict = service.build_response(
            _supplier_message(),
            _supplier_classification("MSG-SUPPLIER"),
            [_extracted_document(text="Total: 1000 MAD\nVAT: 200 EUR")],
        )
        self.assertNotIn("currency", _fields_by_name(conflict))
        self.assertEqual(
            conflict.warnings.count("Conflicting currencies were detected; currency was left missing."),
            1,
        )

    def test_supplier_response_cross_source_currency_conflict_body_and_attachment(self) -> None:
        service = SupplierResponseExtractionService()
        message = _supplier_message(body="Total: 1000 MAD")

        result = service.build_response(
            message,
            _supplier_classification(message.message_id),
            [_extracted_document(text="Total: 900 EUR")],
        )

        fields = _fields_by_name(result)
        self.assertNotIn("currency", fields)
        self.assertEqual(
            result.warnings.count("Conflicting currencies were detected; currency was left missing."),
            1,
        )

    def test_supplier_response_cross_source_currency_conflict_between_attachments(self) -> None:
        service = SupplierResponseExtractionService()
        message = _supplier_message()

        result = service.build_response(
            message,
            _supplier_classification(message.message_id),
            [
                _extracted_document(
                    attachment_id="ATT-001",
                    filename="commercial-mad.txt",
                    text="Total: 1000 MAD",
                ),
                _extracted_document(
                    attachment_id="ATT-002",
                    filename="commercial-eur.txt",
                    text="Total: 900 EUR",
                ),
            ],
        )

        fields = _fields_by_name(result)
        self.assertNotIn("currency", fields)
        self.assertEqual(
            result.warnings.count("Conflicting currencies were detected; currency was left missing."),
            1,
        )

    def test_supplier_response_same_currency_across_sources_keeps_labeled_evidence(self) -> None:
        service = SupplierResponseExtractionService()
        message = _supplier_message(body="Total: 1000 MAD\nPayment in EUR after delivery")

        result = service.build_response(
            message,
            _supplier_classification(message.message_id),
            [
                _extracted_document(
                    attachment_id="ATT-001",
                    filename="commercial.txt",
                    text="VAT: 200 MAD\nTotal TTC: 1200 MAD",
                )
            ],
        )

        currency = _fields_by_name(result)["currency"]
        self.assertEqual(currency.value, "MAD")
        self.assertEqual(currency.source_type, "attachment")
        self.assertIn("MAD", currency.evidence)
        self.assertNotIn("Payment in EUR", currency.evidence)
        self.assertNotIn(
            "Conflicting currencies were detected; currency was left missing.",
            result.warnings,
        )

    def test_supplier_response_prefers_attachment_value_over_message_body(self) -> None:
        service = SupplierResponseExtractionService()
        message = _supplier_message(
            body=(
                "Tender reference: RFP-BODY\n"
                "Quotation reference: QUO-BODY\n"
                "Total: 1000 EUR\n"
            )
        )

        result = service.build_response(
            message,
            _supplier_classification(message.message_id),
            [
                _extracted_document(
                    attachment_id="ATT-001",
                    filename="official-offer.txt",
                    text=(
                        "Tender reference: RFP-ATTACHMENT\n"
                        "Quotation reference: QUO-ATTACHMENT\n"
                        "Total: 1250 EUR\n"
                    ),
                )
            ],
        )
        fields = _fields_by_name(result)

        self.assertEqual(fields["total_price"].value, 1250.0)
        self.assertEqual(fields["total_price"].source_attachment_id, "ATT-001")
        self.assertEqual(fields["tender_reference"].value, "RFP-ATTACHMENT")
        self.assertEqual(fields["quotation_reference"].value, "QUO-ATTACHMENT")

    def test_supplier_response_conflicting_attachment_values_are_left_missing(self) -> None:
        service = SupplierResponseExtractionService()
        message = _supplier_message()

        result = service.build_response(
            message,
            _supplier_classification(message.message_id),
            [
                _extracted_document(
                    attachment_id="ATT-001",
                    filename="offer-a.txt",
                    text=(
                        "Tender reference: RFP-A\n"
                        "Quotation reference: QUO-A\n"
                        "Total: 1000 EUR\n"
                    ),
                ),
                _extracted_document(
                    attachment_id="ATT-002",
                    filename="offer-b.txt",
                    text=(
                        "Tender reference: RFP-B\n"
                        "Quotation reference: QUO-B\n"
                        "Total: 1200 EUR\n"
                    ),
                ),
            ],
        )
        fields = _fields_by_name(result)

        self.assertNotIn("total_price", fields)
        self.assertNotIn("tender_reference", fields)
        self.assertNotIn("quotation_reference", fields)
        warning_text = "\n".join(result.warnings)
        self.assertIn("Conflicting total_price values were detected", warning_text)
        self.assertIn("Conflicting tender_reference values were detected", warning_text)
        self.assertIn("Conflicting quotation_reference values were detected", warning_text)

    def test_supplier_response_emits_one_conflict_warning_for_repeated_currency_conflicts(self) -> None:
        service = SupplierResponseExtractionService()

        result = service.build_response(
            _supplier_message(body="Total: 1000 MAD\nVAT: 200 EUR"),
            _supplier_classification("MSG-SUPPLIER"),
            [
                _extracted_document(
                    attachment_id="ATT-001",
                    filename="offer.txt",
                    text="Total TTC: 1200 USD",
                )
            ],
        )

        self.assertEqual(
            result.warnings.count("Conflicting currencies were detected; currency was left missing."),
            1,
        )

    def test_gmail_supplier_response_documentation_is_current(self) -> None:
        stale_phrases = [
            "supplier-response extraction is not implemented",
            "supplier response extraction is not implemented",
            "No supplier response extraction, evaluation",
            "Supplier response evaluation and scoring are not implemented",
            "technical completeness evidence",
        ]
        for path in (Path("docs/technical_reference.md"), Path("docs/gmail_oauth_integration.md")):
            text = path.read_text(encoding="utf-8")
            lowered = text.lower()
            with self.subTest(path=str(path)):
                for phrase in stale_phrases:
                    self.assertNotIn(phrase, text)
                self.assertIn("supplier", lowered)
                self.assertIn("evaluation", lowered)
                self.assertIn("attachment evidence presence", lowered)
                self.assertIn("does not establish technical compliance", lowered)

    def test_api_supplier_response_extract_persists_and_reads(self) -> None:
        service, _ = self._attachment_service(
            filename="commercial.txt",
            mime_type="text/plain",
            content=(
                b"Tender reference: RFP-2026\n"
                b"Quotation reference: QUO-2026\n"
                b"Total: 1000 EUR\n"
                b"Delivery time: 10 days\n"
            ),
        )
        repository = SQLiteGmailSupplierResponseRepository(self.database)
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        app.dependency_overrides[get_supplier_email_classifier] = lambda: AlwaysSupplierClassifier()
        app.dependency_overrides[get_gmail_document_extraction_service] = (
            lambda: GmailDocumentExtractionService()
        )
        app.dependency_overrides[get_gmail_supplier_response_extraction_service] = (
            lambda: SupplierResponseExtractionService()
        )
        app.dependency_overrides[get_gmail_supplier_response_repository] = lambda: repository
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.post(
            "/integrations/gmail/messages/MSG-001/supplier-response/extract"
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        response_id = data["response_id"]
        self.assertEqual(data["extraction_status"], "completed")

        second = client.post(
            "/integrations/gmail/messages/MSG-001/supplier-response/extract"
        )
        self.assertEqual(second.json()["data"]["response_id"], response_id)
        list_response = client.get(
            "/integrations/gmail/supplier-responses?supplier_email=sales@example.com&limit=10&offset=0"
        )
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(list_response.json()["data"]["pagination"]["total"], 1)
        get_response = client.get(f"/integrations/gmail/supplier-responses/{response_id}")
        self.assertEqual(get_response.status_code, 200)
        self.assertEqual(get_response.json()["data"]["response_id"], response_id)
        app.dependency_overrides.clear()

    def test_api_supplier_response_extract_returns_non_supplier_result(self) -> None:
        service, _ = self._attachment_service(
            filename="newsletter.txt",
            mime_type="text/plain",
            content=b"General newsletter",
        )
        classifier = SupplierEmailClassifier()
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        app.dependency_overrides[get_supplier_email_classifier] = lambda: classifier
        app.dependency_overrides[get_gmail_document_extraction_service] = (
            lambda: GmailDocumentExtractionService()
        )
        app.dependency_overrides[get_gmail_supplier_response_extraction_service] = (
            lambda: SupplierResponseExtractionService()
        )
        app.dependency_overrides[get_gmail_supplier_response_repository] = (
            lambda: SQLiteGmailSupplierResponseRepository(self.database)
        )
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.post(
            "/integrations/gmail/messages/MSG-001/supplier-response/extract"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["extraction_status"], "rejected_non_supplier")
        self.assertEqual(SQLiteGmailSupplierResponseRepository(self.database).count_responses(), 0)
        app.dependency_overrides.clear()

    def test_api_supplier_response_safe_errors_without_credentials(self) -> None:
        class FailingMailboxService:
            def get_full_message(self, message_id: str) -> object:
                raise GmailMailboxError(
                    "Gmail authorization failed. Reconnect Gmail OAuth and try again."
                )

        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: FailingMailboxService()
        app.dependency_overrides[get_supplier_email_classifier] = lambda: SupplierEmailClassifier()
        app.dependency_overrides[get_gmail_document_extraction_service] = (
            lambda: GmailDocumentExtractionService()
        )
        app.dependency_overrides[get_gmail_supplier_response_extraction_service] = (
            lambda: SupplierResponseExtractionService()
        )
        app.dependency_overrides[get_gmail_supplier_response_repository] = (
            lambda: SQLiteGmailSupplierResponseRepository(self.database)
        )
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.post(
            "/integrations/gmail/messages/MSG-001/supplier-response/extract"
        )

        self.assertEqual(response.status_code, 400)
        detail = response.json()["detail"]
        self.assertIn("Reconnect Gmail OAuth", detail)
        self.assertNotIn("access-token", detail)
        self.assertNotIn("refresh-token", detail)
        app.dependency_overrides.clear()

    def test_api_supplier_response_attachment_limit_warning_once(self) -> None:
        service, repository = self._multi_attachment_service(
            attachments=[
                ("ATT-001", "one.txt", "text/plain", b"Total: 1000 EUR"),
                ("ATT-002", "two.txt", "text/plain", b"Warranty: 24 months"),
                ("ATT-003", "three.txt", "text/plain", b"Delivery time: 10 days"),
            ]
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        app.dependency_overrides[get_supplier_email_classifier] = lambda: AlwaysSupplierClassifier()
        app.dependency_overrides[get_gmail_document_extraction_service] = (
            lambda: GmailDocumentExtractionService()
        )
        app.dependency_overrides[get_gmail_supplier_response_extraction_service] = (
            lambda: SupplierResponseExtractionService(
                GmailSupplierResponseExtractionConfig(max_attachments_per_response=2)
            )
        )
        app.dependency_overrides[get_gmail_supplier_response_repository] = (
            lambda: SQLiteGmailSupplierResponseRepository(self.database)
        )
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.post(
            "/integrations/gmail/messages/MSG-001/supplier-response/extract"
        )

        data = response.json()["data"]
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(repository.attachment_calls), 2)
        self.assertEqual(
            data["warnings"].count(
                "Attachment processing limit reached; remaining attachments were skipped."
            ),
            1,
        )
        self.assertEqual(
            data["source_attachment_ids"],
            ["ATT-001", "ATT-002"],
        )
        app.dependency_overrides.clear()

    def test_api_supplier_response_one_attachment_failure_does_not_block_success(self) -> None:
        service, _ = self._multi_attachment_service(
            attachments=[
                ("ATT-001", "failed.txt", "text/plain", b"Total: 999 USD"),
                ("ATT-002", "success.txt", "text/plain", b"Total: 1000 EUR"),
            ],
            failing_attachment_ids={"ATT-001"},
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        app.dependency_overrides[get_supplier_email_classifier] = lambda: AlwaysSupplierClassifier()
        app.dependency_overrides[get_gmail_document_extraction_service] = (
            lambda: GmailDocumentExtractionService()
        )
        app.dependency_overrides[get_gmail_supplier_response_extraction_service] = (
            lambda: SupplierResponseExtractionService()
        )
        app.dependency_overrides[get_gmail_supplier_response_repository] = (
            lambda: SQLiteGmailSupplierResponseRepository(self.database)
        )
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.post(
            "/integrations/gmail/messages/MSG-001/supplier-response/extract"
        )

        data = response.json()["data"]
        fields = {field["field"]: field for field in data["extracted_fields"]}
        self.assertEqual(response.status_code, 200)
        self.assertEqual(fields["total_price"]["value"], 1000.0)
        self.assertTrue(any(source["extraction_status"] == "failed" for source in data["sources"]))
        self.assertNotIn("access-token", " ".join(data["warnings"]))
        app.dependency_overrides.clear()

    def test_api_supplier_response_all_attachments_fail_safely(self) -> None:
        service, _ = self._multi_attachment_service(
            attachments=[
                ("ATT-001", "failed.txt", "text/plain", b"Total: 999 USD"),
                ("ATT-002", "also_failed.txt", "text/plain", b"Total: 1000 EUR"),
            ],
            failing_attachment_ids={"ATT-001", "ATT-002"},
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        app.dependency_overrides[get_supplier_email_classifier] = lambda: AlwaysSupplierClassifier()
        app.dependency_overrides[get_gmail_document_extraction_service] = (
            lambda: GmailDocumentExtractionService()
        )
        app.dependency_overrides[get_gmail_supplier_response_extraction_service] = (
            lambda: SupplierResponseExtractionService()
        )
        app.dependency_overrides[get_gmail_supplier_response_repository] = (
            lambda: SQLiteGmailSupplierResponseRepository(self.database)
        )
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.post(
            "/integrations/gmail/messages/MSG-001/supplier-response/extract"
        )

        data = response.json()["data"]
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["extraction_status"], "completed_with_warnings")
        self.assertTrue(all(source["extraction_status"] == "failed" for source in data["sources"] if source["source_type"] == "attachment"))
        warning_text = " ".join(data["warnings"])
        self.assertNotIn("access-token", warning_text)
        self.assertNotIn("refresh-token", warning_text)
        app.dependency_overrides.clear()

    def test_gmail_supplier_evaluation_price_presence_scoring(self) -> None:
        response = _supplier_response_from_text("Total: 1000 EUR")
        evaluation = SupplierResponseEvaluationService().evaluate(response)
        criteria = _criteria_by_id(evaluation)

        self.assertTrue(criteria["total_price"].passed)
        self.assertEqual(criteria["total_price"].criterion_type, "presence_required")
        self.assertEqual(criteria["total_price"].score, 35.0)
        self.assertGreaterEqual(evaluation.normalized_score, 0.0)
        self.assertLessEqual(evaluation.normalized_score, 100.0)

    def test_gmail_supplier_evaluation_price_against_budget_threshold(self) -> None:
        response = _supplier_response_from_text("Total: 900 EUR")

        evaluation = SupplierResponseEvaluationService().evaluate(
            response,
            {"budget": 1000, "currency": "EUR"},
        )
        criteria = _criteria_by_id(evaluation)

        self.assertTrue(criteria["total_price"].passed)
        self.assertTrue(criteria["currency"].passed)
        self.assertEqual(criteria["total_price"].criterion_type, "maximum_threshold")

    def test_gmail_supplier_evaluation_maximum_price_failure_is_mandatory(self) -> None:
        response = _supplier_response_from_text("Total: 1200 EUR")

        evaluation = SupplierResponseEvaluationService().evaluate(
            response,
            {"maximum_price": 1000},
        )
        criteria = _criteria_by_id(evaluation)

        self.assertFalse(criteria["total_price"].passed)
        self.assertEqual(evaluation.evaluation_status, "failed_mandatory")
        self.assertIn("total_price", evaluation.mandatory_failures)

    def test_gmail_supplier_evaluation_delivery_threshold(self) -> None:
        response = _supplier_response_from_text("Delivery time: 10 days")

        passed = SupplierResponseEvaluationService().evaluate(
            response,
            {"maximum_delivery_days": 15},
        )
        failed = SupplierResponseEvaluationService().evaluate(
            response,
            {"maximum_delivery_days": 5},
        )

        self.assertTrue(_criteria_by_id(passed)["delivery_lead_time"].passed)
        self.assertFalse(_criteria_by_id(failed)["delivery_lead_time"].passed)
        self.assertEqual(failed.evaluation_status, "failed_mandatory")

    def test_gmail_supplier_evaluation_minimum_warranty(self) -> None:
        response = _supplier_response_from_text("Warranty: 24 months")

        evaluation = SupplierResponseEvaluationService().evaluate(
            response,
            {"minimum_warranty_months": 12},
        )

        self.assertTrue(_criteria_by_id(evaluation)["warranty"].passed)

    def test_gmail_supplier_evaluation_required_incoterm_and_country(self) -> None:
        response = _supplier_response_from_text(
            "Incoterm: DDP\nCountry of origin: France"
        )

        evaluation = SupplierResponseEvaluationService().evaluate(
            response,
            {
                "required_incoterms": ["DDP", "DAP"],
                "required_country_of_origin": "France",
            },
        )
        criteria = _criteria_by_id(evaluation)

        self.assertTrue(criteria["incoterm"].passed)
        self.assertTrue(criteria["country_of_origin"].passed)

    def test_gmail_supplier_evaluation_mandatory_field_failure_and_missing_info(self) -> None:
        response = _supplier_response_from_text("Total: 1000 EUR")

        evaluation = SupplierResponseEvaluationService().evaluate(
            response,
            {"mandatory_fields": ["payment_terms"]},
        )

        self.assertEqual(evaluation.evaluation_status, "failed_mandatory")
        self.assertIn("payment_terms", evaluation.mandatory_failures)
        self.assertIn("payment_terms", evaluation.missing_information)

    def test_gmail_supplier_evaluation_completeness_scoring(self) -> None:
        sparse = _supplier_response_from_text("Total: 1000 EUR")
        complete = _supplier_response_from_text(
            "Tender reference: RFP-2026\n"
            "Quotation reference: QUO-2026\n"
            "Total: 1000 EUR\n"
            "Delivery time: 10 days\n"
            "Warranty: 24 months\n"
        )

        sparse_score = _criteria_by_id(
            SupplierResponseEvaluationService().evaluate(sparse)
        )["response_completeness"].score
        complete_score = _criteria_by_id(
            SupplierResponseEvaluationService().evaluate(complete)
        )["response_completeness"].score

        self.assertLess(sparse_score, complete_score)

    def test_gmail_supplier_evaluation_deterministic_id_and_idempotency(self) -> None:
        response_repository = SQLiteGmailSupplierResponseRepository(self.database)
        repository = SQLiteGmailSupplierEvaluationRepository(self.database)
        response = response_repository.save_response(
            _supplier_response_from_text("Total: 1000 EUR")
        )
        service = SupplierResponseEvaluationService()

        first = repository.save_evaluation(service.evaluate(response, {"budget": 1200}))
        second = repository.save_evaluation(service.evaluate(response, {"budget": 1200}))
        different = repository.save_evaluation(service.evaluate(response, {"budget": 900}))

        self.assertEqual(first.evaluation_id, second.evaluation_id)
        self.assertEqual(first.created_at, second.created_at)
        self.assertNotEqual(first.evaluation_id, different.evaluation_id)
        self.assertEqual(repository.count_evaluations(response_id=response.response_id), 2)

    def test_gmail_supplier_evaluation_created_at_preserved(self) -> None:
        response_repository = SQLiteGmailSupplierResponseRepository(self.database)
        repository = SQLiteGmailSupplierEvaluationRepository(self.database)
        response = response_repository.save_response(
            _supplier_response_from_text("Total: 1000 EUR")
        )
        service = SupplierResponseEvaluationService()

        first = repository.save_evaluation(service.evaluate(response, {"budget": 1200}))
        second = repository.save_evaluation(service.evaluate(response, {"budget": 1200}))

        self.assertEqual(first.created_at, second.created_at)
        self.assertNotEqual(first.updated_at, second.updated_at)

    def test_gmail_supplier_evaluation_filters_and_pagination(self) -> None:
        response_repository = SQLiteGmailSupplierResponseRepository(self.database)
        repository = SQLiteGmailSupplierEvaluationRepository(self.database)
        service = SupplierResponseEvaluationService()
        first_response = response_repository.save_response(
            _supplier_response_from_text(
                "Tender reference: RFP-ONE\nTotal: 1000 EUR",
                message_id="MSG-EVAL-1",
            )
        )
        second_response = response_repository.save_response(
            _supplier_response_from_text(
                "Tender reference: RFP-TWO\nTotal: 500 EUR",
                message_id="MSG-EVAL-2",
                sender="Other <other@example.com>",
            )
        )
        first = repository.save_evaluation(service.evaluate(first_response, {"budget": 1200}))
        repository.save_evaluation(service.evaluate(second_response, {"maximum_price": 100}))

        self.assertEqual(
            repository.count_evaluations(tender_reference="RFP-ONE"),
            1,
        )
        self.assertEqual(
            repository.list_evaluations(supplier_email="sales@supplier.example")[0].evaluation_id,
            first.evaluation_id,
        )
        self.assertEqual(
            len(repository.list_evaluations(limit=1, offset=1)),
            1,
        )
        self.assertEqual(
            repository.count_evaluations(evaluation_status="failed_mandatory"),
            1,
        )
        self.assertGreaterEqual(
            repository.count_evaluations(minimum_normalized_score=0),
            2,
        )
        self.assertEqual(
            repository.count_evaluations(tender_reference="RFP-ONE' OR 1=1 --"),
            0,
        )

    def test_gmail_supplier_evaluation_rejects_invalid_matrix_configuration(self) -> None:
        service = SupplierResponseEvaluationService()
        response = _supplier_response_from_text("Total: 1000 EUR")

        invalid_inputs = [
            {"custom_criteria": [{"criterion_id": "x", "criterion_name": "X", "criterion_type": "unknown", "weight": 1}]},
            {"custom_criteria": [{"criterion_id": "total_price", "criterion_name": "Duplicate", "criterion_type": "presence_required", "weight": 1}]},
            {"criterion_weights": {"total_price": 0}},
            {"criterion_weights": {"unknown": 1}},
            {"maximum_price": -1},
            {"currency": "DOGE"},
            {"mandatory_fields": ["not_a_field"]},
            {"matrix_id": "x" * 81},
            {"matrix_version": "v1\nbad"},
        ]
        for payload in invalid_inputs:
            with self.subTest(payload=payload):
                with self.assertRaises(Exception):
                    service.evaluate(response, payload)

    def test_gmail_supplier_evaluation_rejects_invalid_custom_criterion_shapes(self) -> None:
        service = SupplierResponseEvaluationService()
        response = _supplier_response_from_text("Total: 1000 EUR")
        base = {"criterion_id": "custom", "criterion_name": "Custom", "weight": 1}
        invalid_criteria = [
            {**base, "criterion_type": "maximum_threshold", "field_name": "total_price"},
            {**base, "criterion_type": "minimum_threshold", "field_name": "warranty"},
            {**base, "criterion_type": "duration_lower_is_better", "field_name": "delivery_lead_time"},
            {**base, "criterion_type": "exact_match", "field_name": "currency"},
            {**base, "criterion_type": "allowed_values", "field_name": "incoterm", "allowed_values": []},
            {**base, "criterion_type": "presence_required"},
            {**base, "criterion_type": "numeric_lower_is_better", "field_name": "total_price"},
            {**base, "criterion_type": "numeric_higher_is_better", "field_name": "warranty"},
        ]
        for criterion in invalid_criteria:
            with self.subTest(criterion=criterion):
                with self.assertRaises(Exception):
                    service.evaluate(response, {"custom_criteria": [criterion]})

    def test_gmail_supplier_evaluation_rejects_non_finite_numbers(self) -> None:
        service = SupplierResponseEvaluationService()
        response = _supplier_response_from_text("Total: 1000 EUR")
        non_finite_values = [float("nan"), float("inf"), float("-inf")]
        payload_factories = [
            lambda value: {"budget": value},
            lambda value: {"maximum_price": value},
            lambda value: {"maximum_delivery_days": value},
            lambda value: {"minimum_warranty_months": value},
            lambda value: {"criterion_weights": {"total_price": value}},
            lambda value: {
                "custom_criteria": [
                    {
                        "criterion_id": "custom_max",
                        "criterion_name": "Custom max",
                        "criterion_type": "maximum_threshold",
                        "field_name": "total_price",
                        "weight": 1,
                        "maximum": value,
                    }
                ]
            },
            lambda value: {
                "custom_criteria": [
                    {
                        "criterion_id": "custom_min",
                        "criterion_name": "Custom min",
                        "criterion_type": "minimum_threshold",
                        "field_name": "warranty",
                        "weight": 1,
                        "minimum": value,
                    }
                ]
            },
        ]
        for value in non_finite_values:
            for factory in payload_factories:
                with self.subTest(value=value, payload=factory(value)):
                    with self.assertRaises(Exception):
                        service.evaluate(response, factory(value))

    def test_gmail_supplier_evaluation_attachment_criterion_does_not_claim_compliance(self) -> None:
        response = _supplier_response_from_text("Total: 1000 EUR")

        evaluation = SupplierResponseEvaluationService().evaluate(response)
        criterion = _criteria_by_id(evaluation)["attachment_evidence_presence"]

        self.assertEqual(criterion.criterion_name, "Attachment evidence presence")
        self.assertNotIn("Technical compliance", criterion.criterion_name)
        self.assertNotIn("compliance", criterion.explanation.lower())

    def test_gmail_supplier_evaluation_env_configuration_validation(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "GMAIL_MAX_EVALUATION_CRITERIA": "25",
                "GMAIL_MAX_EVALUATION_EXPLANATION_CHARS": "700",
            },
        ):
            service = SupplierResponseEvaluationService.from_env()
            self.assertEqual(service.config.max_criteria, 25)
            self.assertEqual(service.config.max_explanation_chars, 700)

        invalid_envs = [
            {"GMAIL_MAX_EVALUATION_CRITERIA": "bad"},
            {"GMAIL_MAX_EVALUATION_CRITERIA": "0"},
            {"GMAIL_MAX_EVALUATION_EXPLANATION_CHARS": "-1"},
            {"GMAIL_MAX_EVALUATION_EXPLANATION_CHARS": "99999"},
        ]
        for env in invalid_envs:
            with self.subTest(env=env), patch.dict("os.environ", env, clear=False):
                with self.assertRaises(Exception):
                    SupplierResponseEvaluationService.from_env()

    def test_gmail_supplier_evaluation_explanation_truncation(self) -> None:
        response = _supplier_response_from_text("Total: 1000 EUR")
        service = SupplierResponseEvaluationService(
            config=type(
                "Config",
                (),
                {"max_criteria": 50, "max_explanation_chars": 100},
            )()
        )
        evaluation = service.evaluate(
            response,
            {
                "custom_criteria": [
                    {
                        "criterion_id": "long_presence",
                        "criterion_name": "X" * 1000,
                        "criterion_type": "presence_required",
                        "field_name": "missing_field",
                        "weight": 1,
                    }
                ]
            },
        )

        explanation = _criteria_by_id(evaluation)["long_presence"].explanation
        self.assertLessEqual(len(explanation), 100)

    def test_api_gmail_supplier_response_evaluation_endpoints(self) -> None:
        response_repository = SQLiteGmailSupplierResponseRepository(self.database)
        evaluation_repository = SQLiteGmailSupplierEvaluationRepository(self.database)
        persisted_response = response_repository.save_response(
            _supplier_response_from_text(
                "Tender reference: RFP-API\nTotal: 1000 EUR\nDelivery time: 10 days"
            )
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_supplier_response_repository] = lambda: response_repository
        app.dependency_overrides[get_gmail_supplier_response_evaluation_service] = (
            lambda: SupplierResponseEvaluationService()
        )
        app.dependency_overrides[get_gmail_supplier_evaluation_repository] = (
            lambda: evaluation_repository
        )
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        evaluated = client.post(
            f"/integrations/gmail/supplier-responses/{persisted_response.response_id}/evaluate",
            json={"budget": 1200, "currency": "EUR"},
        )
        self.assertEqual(evaluated.status_code, 200)
        evaluation_id = evaluated.json()["data"]["evaluation_id"]
        self.assertEqual(
            client.get(f"/integrations/gmail/supplier-evaluations/{evaluation_id}").status_code,
            200,
        )
        list_response = client.get(
            "/integrations/gmail/supplier-evaluations?tender_reference=RFP-API&limit=10&offset=0"
        )
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(list_response.json()["data"]["pagination"]["total"], 1)
        latest = client.get(
            f"/integrations/gmail/supplier-responses/{persisted_response.response_id}/evaluation"
        )
        self.assertEqual(latest.status_code, 200)
        self.assertEqual(latest.json()["data"]["evaluation_id"], evaluation_id)
        bad_filter = client.get(
            "/integrations/gmail/supplier-evaluations?evaluation_status=bad"
        )
        self.assertEqual(bad_filter.status_code, 400)
        app.dependency_overrides.clear()

    def test_api_gmail_supplier_response_evaluation_safe_errors(self) -> None:
        response_repository = SQLiteGmailSupplierResponseRepository(self.database)
        response = response_repository.save_response(_supplier_response_from_text("Total: 1000 EUR"))
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_supplier_response_repository] = lambda: response_repository
        app.dependency_overrides[get_gmail_supplier_response_evaluation_service] = (
            lambda: SupplierResponseEvaluationService()
        )
        app.dependency_overrides[get_gmail_supplier_evaluation_repository] = (
            lambda: SQLiteGmailSupplierEvaluationRepository(self.database)
        )
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        result = client.post(
            f"/integrations/gmail/supplier-responses/{response.response_id}/evaluate",
            json={"currency": "SECRET-TOKEN"},
        )

        self.assertEqual(result.status_code, 400)
        detail = result.json()["detail"]
        self.assertNotIn("access-token", detail)
        self.assertNotIn("refresh-token", detail)
        app.dependency_overrides.clear()

    def test_gmail_supplier_comparison_single_supplier(self) -> None:
        evaluation = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR",
            message_id="MSG-COMP-1",
            sender="Alpha <alpha@example.com>",
            parameters={"currency": "EUR"},
        )

        comparison = SupplierComparisonService().compare([evaluation], tender_reference="RFP-COMP")

        self.assertEqual(len(comparison.ranked_suppliers), 1)
        self.assertEqual(comparison.winner.evaluation_id, evaluation.evaluation_id)
        self.assertIn("Only one supplier", comparison.comparison_warnings[0])

    def test_gmail_supplier_comparison_multiple_suppliers_ranking(self) -> None:
        alpha = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR\nDelivery time: 10 days\nWarranty: 24 months",
            message_id="MSG-COMP-1",
            sender="Alpha <alpha@example.com>",
            parameters={"currency": "EUR", "budget": 1500},
        )
        bravo = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 900 EUR\nCurrency: EUR\nDelivery time: 8 days\nWarranty: 36 months",
            message_id="MSG-COMP-2",
            sender="Bravo <bravo@example.com>",
            parameters={"currency": "EUR", "budget": 1500},
        )

        comparison = SupplierComparisonService().compare([alpha, bravo], tender_reference="RFP-COMP")

        self.assertEqual(comparison.winner.supplier_email, "bravo@example.com")
        self.assertEqual([item.rank for item in comparison.ranked_suppliers], [1, 2])
        self.assertIn("comparable price", comparison.ranking_reason)

    def test_gmail_supplier_comparison_mandatory_failures_rank_below(self) -> None:
        passed = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1200 EUR",
            message_id="MSG-COMP-PASS",
            sender="Pass <pass@example.com>",
            parameters={"maximum_price": 2000},
        )
        failed = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 800 EUR",
            message_id="MSG-COMP-FAIL",
            sender="Fail <fail@example.com>",
            parameters={"maximum_price": 2000},
        )
        failed = replace(
            failed,
            normalized_score=99.0,
            mandatory_failures=["total_price"],
            evaluation_status="failed_mandatory",
        )

        comparison = SupplierComparisonService().compare([failed, passed], tender_reference="RFP-COMP")

        self.assertEqual(comparison.winner.supplier_email, "pass@example.com")
        self.assertEqual(comparison.ranked_suppliers[-1].mandatory_failure_count, 1)

    def test_gmail_supplier_comparison_stable_tie_breaking(self) -> None:
        zeta = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR\nDelivery time: 10 days\nWarranty: 24 months",
            message_id="MSG-COMP-Z",
            sender="Zeta <zeta@example.com>",
            parameters={"currency": "EUR"},
        )
        alpha = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR\nDelivery time: 10 days\nWarranty: 24 months",
            message_id="MSG-COMP-A",
            sender="Alpha <alpha@example.com>",
            parameters={"currency": "EUR"},
        )

        comparison = SupplierComparisonService().compare([zeta, alpha], tender_reference="RFP-COMP")

        self.assertEqual(comparison.winner.supplier_email, "alpha@example.com")
        self.assertEqual(
            [item.supplier_email for item in comparison.ranked_suppliers],
            ["alpha@example.com", "zeta@example.com"],
        )

    def test_gmail_supplier_comparison_missing_price_and_different_currency_warnings(self) -> None:
        missing_price = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nCurrency: EUR",
            message_id="MSG-COMP-MISSING",
            sender="Missing <missing@example.com>",
        )
        different_currency = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 MAD\nCurrency: MAD",
            message_id="MSG-COMP-MAD",
            sender="Mad <mad@example.com>",
        )
        eur = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR",
            message_id="MSG-COMP-EUR",
            sender="Euro <eur@example.com>",
        )

        missing = SupplierComparisonService().compare([missing_price, eur], tender_reference="RFP-COMP")
        different = SupplierComparisonService().compare([different_currency, eur], tender_reference="RFP-COMP")

        self.assertEqual(
            sum("Price comparison was skipped" in warning for warning in missing.comparison_warnings),
            1,
        )
        self.assertEqual(
            sum("Price comparison was skipped" in warning for warning in different.comparison_warnings),
            1,
        )

    def test_gmail_supplier_comparison_rejects_different_matrix_configuration(self) -> None:
        base = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR",
            message_id="MSG-COMP-MATRIX-1",
            sender="One <one@example.com>",
            parameters={"currency": "EUR"},
        )

        cases = [
            replace(base, evaluation_id="EVAL-MATRIX-ID", response_id="RESP-MATRIX-ID", matrix_id="other"),
            replace(base, evaluation_id="EVAL-MATRIX-VERSION", response_id="RESP-MATRIX-VERSION", matrix_version="v9"),
            replace(
                base,
                evaluation_id="EVAL-MATRIX-HASH",
                response_id="RESP-MATRIX-HASH",
                configuration_hash="other-hash",
            ),
        ]

        for changed in cases:
            with self.subTest(changed=changed.evaluation_id):
                with self.assertRaises(GmailSupplierComparisonValidationError):
                    SupplierComparisonService().compare([base, changed], tender_reference="RFP-COMP")

    def test_gmail_supplier_comparison_validates_tender_consistency(self) -> None:
        first = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR",
            message_id="MSG-COMP-TENDER-1",
            sender="One <one@example.com>",
            parameters={"currency": "EUR"},
        )
        second = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 900 EUR\nCurrency: EUR",
            message_id="MSG-COMP-TENDER-2",
            sender="Two <two@example.com>",
            parameters={"currency": "EUR"},
        )

        accepted = SupplierComparisonService().compare([first, second], tender_reference="RFP-COMP")

        self.assertEqual(accepted.tender_reference, "RFP-COMP")
        with self.assertRaises(GmailSupplierComparisonValidationError):
            SupplierComparisonService().compare(
                [first, replace(second, tender_reference="RFP-OTHER")],
                tender_reference="RFP-COMP",
            )
        with self.assertRaises(GmailSupplierComparisonValidationError):
            SupplierComparisonService().compare([first, second], tender_reference="RFP-OTHER")
        with self.assertRaises(GmailSupplierComparisonValidationError):
            SupplierComparisonService().compare(
                [first, replace(second, tender_reference=None)],
                tender_reference="RFP-COMP",
            )

    def test_gmail_supplier_comparison_mandatory_failure_count_precedes_score(self) -> None:
        one_failure = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR",
            message_id="MSG-COMP-ONE-FAILURE",
            sender="One <one@example.com>",
            parameters={"maximum_price": 500},
        )
        two_failures = replace(
            _gmail_evaluation(
                text="Tender reference: RFP-COMP\nTotal: 900 EUR",
                message_id="MSG-COMP-TWO-FAILURES",
                sender="Two <two@example.com>",
                parameters={"maximum_price": 500},
            ),
            normalized_score=99.0,
            mandatory_failures=["total_price", "warranty"],
        )

        comparison = SupplierComparisonService().compare([two_failures, one_failure], tender_reference="RFP-COMP")

        self.assertEqual(comparison.ranked_suppliers[0].supplier_email, "one@example.com")
        self.assertEqual(comparison.ranked_suppliers[0].mandatory_failure_count, 1)
        self.assertEqual(comparison.ranked_suppliers[1].mandatory_failure_count, 2)

    def test_gmail_supplier_comparison_rejects_invalid_evaluation_integrity(self) -> None:
        base = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR",
            message_id="MSG-COMP-INTEGRITY-1",
            sender="One <one@example.com>",
            parameters={"currency": "EUR"},
        )
        other = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 900 EUR\nCurrency: EUR",
            message_id="MSG-COMP-INTEGRITY-2",
            sender="Two <two@example.com>",
            parameters={"currency": "EUR"},
        )
        cases = [
            replace(base, normalized_score=float("nan")),
            replace(base, normalized_score=float("inf")),
            replace(base, normalized_score=101.0),
            replace(base, evaluation_status="unknown"),
            replace(base, evaluation_id=""),
            replace(base, response_id=""),
            replace(base, criterion_results=_criterion_results_with_raw(base, "total_price", -1.0)),
            replace(base, criterion_results=_criterion_results_with_raw(base, "delivery_lead_time", float("inf"))),
            replace(base, criterion_results=_criterion_results_with_raw(base, "warranty", -12.0)),
        ]

        for invalid in cases:
            with self.subTest(invalid=invalid):
                with self.assertRaises(GmailSupplierComparisonValidationError):
                    SupplierComparisonService().compare([invalid, other], tender_reference="RFP-COMP")

    def test_gmail_supplier_comparison_rejects_duplicate_response_id(self) -> None:
        first = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR",
            message_id="MSG-COMP-RESP-1",
            sender="One <one@example.com>",
        )
        second = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 900 EUR",
            message_id="MSG-COMP-RESP-2",
            sender="Two <two@example.com>",
        )

        with self.assertRaises(GmailSupplierComparisonValidationError):
            SupplierComparisonService().compare(
                [first, replace(second, response_id=first.response_id)],
                tender_reference="RFP-COMP",
            )

    def test_gmail_supplier_comparison_missing_delivery_and_warranty_warnings(self) -> None:
        one = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR",
            message_id="MSG-COMP-NO-DETAIL",
            sender="One <one@example.com>",
            parameters={"currency": "EUR"},
        )
        two = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR\nDelivery time: 10 days\nWarranty: 24 months",
            message_id="MSG-COMP-DETAIL",
            sender="Two <two@example.com>",
            parameters={"currency": "EUR"},
        )

        comparison = SupplierComparisonService().compare([one, two], tender_reference="RFP-COMP")

        self.assertTrue(any("Delivery tie-break" in warning for warning in comparison.comparison_warnings))
        self.assertTrue(any("Warranty tie-break" in warning for warning in comparison.comparison_warnings))

    def test_gmail_supplier_comparison_rejects_duplicate_evaluation_ids(self) -> None:
        evaluation = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR",
            message_id="MSG-COMP-DUP",
            sender="Dup <dup@example.com>",
        )

        with self.assertRaises(Exception):
            SupplierComparisonService().compare([evaluation, evaluation], tender_reference="RFP-COMP")

    def test_gmail_supplier_comparison_persistence_and_deterministic_id(self) -> None:
        repository = SQLiteGmailSupplierComparisonRepository(self.database)
        evaluations = [
            _gmail_evaluation(
                text="Tender reference: RFP-COMP\nTotal: 1000 EUR",
                message_id="MSG-COMP-1",
                sender="One <one@example.com>",
            ),
            _gmail_evaluation(
                text="Tender reference: RFP-COMP\nTotal: 900 EUR",
                message_id="MSG-COMP-2",
                sender="Two <two@example.com>",
            ),
        ]
        service = SupplierComparisonService()

        first = repository.save_comparison(service.compare(evaluations, tender_reference="RFP-COMP"))
        second = repository.save_comparison(service.compare(list(reversed(evaluations)), tender_reference="RFP-COMP"))

        self.assertEqual(first.comparison_id, second.comparison_id)
        self.assertEqual(first.created_at, second.created_at)
        self.assertEqual(repository.count_comparisons(tender_reference="RFP-COMP"), 1)
        self.assertEqual(repository.get_comparison(first.comparison_id).comparison_id, first.comparison_id)

    def test_api_gmail_supplier_comparison_endpoints(self) -> None:
        evaluation_repository = SQLiteGmailSupplierEvaluationRepository(self.database)
        comparison_repository = SQLiteGmailSupplierComparisonRepository(self.database)
        response_repository = SQLiteGmailSupplierResponseRepository(self.database)
        for message_id, sender, price in [
            ("MSG-COMP-API-1", "One <one@example.com>", "1000"),
            ("MSG-COMP-API-2", "Two <two@example.com>", "900"),
        ]:
            response = response_repository.save_response(
                _supplier_response_from_text(
                    f"Tender reference: RFP-API-COMP\nTotal: {price} EUR\nCurrency: EUR",
                    message_id=message_id,
                    sender=sender,
                )
            )
            evaluation_repository.save_evaluation(
                SupplierResponseEvaluationService().evaluate(
                    response,
                    {"currency": "EUR", "budget": 1500},
                )
            )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_supplier_evaluation_repository] = lambda: evaluation_repository
        app.dependency_overrides[get_gmail_supplier_comparison_service] = lambda: SupplierComparisonService()
        app.dependency_overrides[get_gmail_supplier_comparison_repository] = lambda: comparison_repository
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        created = client.post(
            "/integrations/gmail/supplier-comparisons",
            json={"tender_reference": "RFP-API-COMP"},
        )
        self.assertEqual(created.status_code, 200)
        comparison_id = created.json()["data"]["comparison_id"]
        self.assertEqual(created.json()["data"]["winner"]["supplier_email"], "two@example.com")
        self.assertEqual(
            client.get(f"/integrations/gmail/supplier-comparisons/{comparison_id}").status_code,
            200,
        )
        listed = client.get("/integrations/gmail/supplier-comparisons?tender_reference=RFP-API-COMP")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["data"]["pagination"]["total"], 1)
        invalid = client.post("/integrations/gmail/supplier-comparisons", json={})
        self.assertEqual(invalid.status_code, 400)
        empty_tender = client.post(
            "/integrations/gmail/supplier-comparisons",
            json={"tender_reference": "RFP-NO-EVALUATIONS"},
        )
        self.assertEqual(empty_tender.status_code, 400)
        self.assertIn("At least one persisted supplier evaluation", empty_tender.json()["detail"])
        duplicate = client.post(
            "/integrations/gmail/supplier-comparisons",
            json={"evaluation_ids": ["EVAL-1", "EVAL-1"]},
        )
        self.assertEqual(duplicate.status_code, 400)
        app.dependency_overrides.clear()

    def test_api_gmail_supplier_comparison_safe_errors(self) -> None:
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_supplier_evaluation_repository] = (
            lambda: SQLiteGmailSupplierEvaluationRepository(self.database)
        )
        app.dependency_overrides[get_gmail_supplier_comparison_service] = lambda: SupplierComparisonService()
        app.dependency_overrides[get_gmail_supplier_comparison_repository] = (
            lambda: SQLiteGmailSupplierComparisonRepository(self.database)
        )
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        result = client.post(
            "/integrations/gmail/supplier-comparisons",
            json={"evaluation_ids": ["missing-access-token"]},
        )

        self.assertEqual(result.status_code, 404)
        self.assertNotIn("refresh-token", result.json()["detail"])
        app.dependency_overrides.clear()

    def test_api_gmail_supplier_comparison_matrix_mismatch_is_safe_error(self) -> None:
        evaluation_repository = SQLiteGmailSupplierEvaluationRepository(self.database)
        comparison_repository = SQLiteGmailSupplierComparisonRepository(self.database)
        response_repository = SQLiteGmailSupplierResponseRepository(self.database)
        first_response = response_repository.save_response(_supplier_response_from_text(
            "Tender reference: RFP-COMP-API\nTotal: 1000 EUR\nCurrency: EUR",
            message_id="MSG-COMP-API-MATRIX-1",
            sender="One <one@example.com>",
        ))
        second_response = response_repository.save_response(_supplier_response_from_text(
            "Tender reference: RFP-COMP-API\nTotal: 900 EUR\nCurrency: EUR",
            message_id="MSG-COMP-API-MATRIX-2",
            sender="Two <two@example.com>",
        ))
        first = SupplierResponseEvaluationService().evaluate(first_response, {"currency": "EUR"})
        second = SupplierResponseEvaluationService().evaluate(second_response, {"currency": "EUR"})
        evaluation_repository.save_evaluation(first)
        evaluation_repository.save_evaluation(replace(second, matrix_id="other-matrix"))
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_supplier_evaluation_repository] = lambda: evaluation_repository
        app.dependency_overrides[get_gmail_supplier_comparison_service] = lambda: SupplierComparisonService()
        app.dependency_overrides[get_gmail_supplier_comparison_repository] = lambda: comparison_repository
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        result = client.post(
            "/integrations/gmail/supplier-comparisons",
            json={"tender_reference": "RFP-COMP-API"},
        )

        self.assertEqual(result.status_code, 400)
        self.assertIn("different matrix configurations", result.json()["detail"])
        self.assertNotIn("Traceback", result.text)
        app.dependency_overrides.clear()

    def test_gmail_supplier_comparison_documentation_is_current(self) -> None:
        readme = Path("docs/technical_reference.md").read_text(encoding="utf-8")
        gmail_doc = Path("docs/gmail_oauth_integration.md").read_text(encoding="utf-8")

        self.assertNotIn("Supplier comparison is not implemented for Gmail evaluations.", readme)
        self.assertNotIn("Supplier comparison is not implemented for Gmail evaluations.", gmail_doc)
        self.assertIn("same `matrix_id`, `matrix_version`, and `configuration_hash`", readme)
        self.assertIn("same evaluation matrix signature", gmail_doc)

    def test_gmail_award_recommendation_valid_recommendation(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")

        recommendation = AwardRecommendationService().recommend(comparison, evaluations)

        self.assertEqual(recommendation.recommendation_status, "supported")
        self.assertEqual(recommendation.recommended_evaluation_id, comparison.winner.evaluation_id)
        self.assertTrue(recommendation.requires_human_validation)
        self.assertNotIn("winner", recommendation.recommendation_status)

    def test_gmail_award_recommendation_warning_status(self) -> None:
        evaluations = _comparison_evaluations(include_warranty=False)
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")

        recommendation = AwardRecommendationService().recommend(comparison, evaluations)

        self.assertEqual(recommendation.recommendation_status, "supported_with_warnings")
        self.assertTrue(recommendation.recommendation_warnings)
        self.assertTrue(recommendation.requires_human_validation)

    def test_gmail_award_recommendation_mandatory_failure_blocks(self) -> None:
        first_failed = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR",
            message_id="MSG-REC-FAIL-1",
            sender="Fail One <fail1@example.com>",
            parameters={"currency": "EUR"},
        )
        second_failed = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 900 EUR\nCurrency: EUR",
            message_id="MSG-REC-FAIL-2",
            sender="Fail Two <fail2@example.com>",
            parameters={"currency": "EUR"},
        )
        first_failed = replace(
            first_failed,
            mandatory_failures=["total_price"],
            evaluation_status="failed_mandatory",
        )
        second_failed = replace(
            second_failed,
            mandatory_failures=["total_price", "warranty"],
            evaluation_status="failed_mandatory",
        )
        comparison = SupplierComparisonService().compare(
            [first_failed, second_failed],
            tender_reference="RFP-COMP",
        )

        recommendation = AwardRecommendationService().recommend(
            comparison,
            [first_failed, second_failed],
        )

        self.assertEqual(recommendation.recommendation_status, "blocked")
        self.assertIsNone(recommendation.recommended_supplier)
        self.assertTrue(any("mandatory" in reason for reason in recommendation.blocked_reasons))
        self.assertTrue(recommendation.requires_human_validation)

    def test_gmail_award_recommendation_single_supplier_insufficient_data(self) -> None:
        evaluation = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR",
            message_id="MSG-REC-SINGLE",
            sender="Solo <solo@example.com>",
            parameters={"currency": "EUR"},
        )
        comparison = SupplierComparisonService().compare([evaluation], tender_reference="RFP-COMP")

        recommendation = AwardRecommendationService().recommend(comparison, [evaluation])

        self.assertEqual(recommendation.recommendation_status, "insufficient_data")
        self.assertIsNone(recommendation.recommended_supplier)
        self.assertIsNone(recommendation.recommended_evaluation_id)
        self.assertTrue(any("Competitive comparison" in reason for reason in recommendation.blocked_reasons))
        self.assertTrue(recommendation.requires_human_validation)

    def test_gmail_award_recommendation_rejects_legacy_comparison_without_source_hash(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        legacy = replace(comparison, evaluation_source_hash=None)

        with self.assertRaises(GmailAwardRecommendationValidationError):
            AwardRecommendationService().recommend(legacy, evaluations)

    def test_gmail_award_recommendation_propagates_rank_one_evaluation_warnings(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        rank_one_id = comparison.ranked_suppliers[0].evaluation_id
        warned = [
            replace(
                evaluation,
                evaluation_status="completed_with_warnings",
                warnings=["  Needs\nreview  ", "Needs review"],
            )
            if evaluation.evaluation_id == rank_one_id
            else evaluation
            for evaluation in evaluations
        ]
        comparison = SupplierComparisonService().compare(warned, tender_reference="RFP-COMP")

        recommendation = AwardRecommendationService().recommend(comparison, warned)

        self.assertEqual(recommendation.recommendation_status, "supported_with_warnings")
        self.assertEqual(
            recommendation.recommendation_warnings.count("Needs review"),
            1,
        )
        self.assertIn(
            "The recommended supplier evaluation completed with warnings.",
            recommendation.recommendation_warnings,
        )

    def test_gmail_award_recommendation_rejects_duplicate_rank_one(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        duplicate_rank = replace(
            comparison,
            ranked_suppliers=[
                comparison.ranked_suppliers[0],
                replace(comparison.ranked_suppliers[1], rank=1),
            ],
        )

        with self.assertRaises(GmailAwardRecommendationValidationError):
            AwardRecommendationService().recommend(duplicate_rank, evaluations)

    def test_gmail_award_recommendation_missing_evaluation_rejected(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")

        with self.assertRaises(GmailAwardRecommendationValidationError):
            AwardRecommendationService().recommend(comparison, evaluations[:1])

    def test_gmail_award_recommendation_rejects_extra_evaluation(self) -> None:
        evaluations = _comparison_evaluations()
        extra = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 800 EUR\nCurrency: EUR",
            message_id="MSG-REC-EXTRA",
            sender="Extra <extra@example.com>",
            parameters={"currency": "EUR", "budget": 1500},
        )
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")

        with self.assertRaises(GmailAwardRecommendationValidationError):
            AwardRecommendationService().recommend(comparison, [*evaluations, extra])

    def test_gmail_award_recommendation_rejects_ranked_item_mismatches(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        base_ranked = comparison.ranked_suppliers[0]
        cases = [
            replace(base_ranked, response_id="OTHER-RESPONSE"),
            replace(base_ranked, supplier_email="other@example.com"),
            replace(base_ranked, supplier_name="Other Supplier"),
            replace(base_ranked, normalized_score=base_ranked.normalized_score - 1),
            replace(base_ranked, mandatory_failure_count=base_ranked.mandatory_failure_count + 1),
        ]

        for ranked in cases:
            with self.subTest(ranked=ranked):
                malformed = _replace_ranked_supplier(comparison, ranked)
                with self.assertRaises(GmailAwardRecommendationValidationError):
                    AwardRecommendationService().recommend(malformed, evaluations)

    def test_gmail_award_recommendation_rejects_one_sided_supplier_identity(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        first = evaluations[0]
        cases = [
            (
                _replace_ranked_supplier(
                    comparison,
                    replace(comparison.ranked_suppliers[0], supplier_email=None),
                ),
                evaluations,
            ),
            (
                comparison,
                [replace(first, supplier_email=None), evaluations[1]],
            ),
            (
                _replace_ranked_supplier(
                    comparison,
                    replace(comparison.ranked_suppliers[0], supplier_name=None),
                ),
                evaluations,
            ),
            (
                comparison,
                [replace(first, supplier_name=None), evaluations[1]],
            ),
        ]

        for malformed_comparison, malformed_evaluations in cases:
            with self.subTest(malformed_comparison=malformed_comparison):
                with self.assertRaises(GmailAwardRecommendationValidationError):
                    AwardRecommendationService().recommend(
                        malformed_comparison,
                        malformed_evaluations,
                    )

    def test_gmail_award_recommendation_accepts_trimmed_case_identity_match(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        first_ranked = comparison.ranked_suppliers[0]
        normalized_comparison = _replace_ranked_supplier(
            comparison,
            replace(
                first_ranked,
                supplier_email=f"  {first_ranked.supplier_email.upper()}  ",
                supplier_name=f"  {first_ranked.supplier_name.upper()}  ",
            ),
        )

        recommendation = AwardRecommendationService().recommend(normalized_comparison, evaluations)

        self.assertEqual(recommendation.recommendation_status, "supported")

    def test_gmail_award_recommendation_identity_sourced_from_evaluation(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        first_ranked = comparison.ranked_suppliers[0]
        rank_one_evaluation = next(
            evaluation
            for evaluation in evaluations
            if evaluation.evaluation_id == first_ranked.evaluation_id
        )
        normalized_comparison = _replace_ranked_supplier(
            comparison,
            replace(
                first_ranked,
                supplier_name=f"  {first_ranked.supplier_name.upper()}  ",
            ),
        )

        recommendation = AwardRecommendationService().recommend(normalized_comparison, evaluations)

        self.assertEqual(recommendation.recommended_supplier, rank_one_evaluation.supplier_name)

    def test_gmail_award_recommendation_blocks_missing_linked_evaluation_identity(self) -> None:
        evaluations = [
            replace(evaluation, supplier_name=None, supplier_email=None)
            for evaluation in _comparison_evaluations()
        ]
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        scrubbed_ranked = [
            replace(item, supplier_name=None, supplier_email=None)
            for item in comparison.ranked_suppliers
        ]
        comparison = replace(
            comparison,
            ranked_suppliers=scrubbed_ranked,
            winner=scrubbed_ranked[0],
        )

        recommendation = AwardRecommendationService().recommend(comparison, evaluations)

        self.assertEqual(recommendation.recommendation_status, "blocked")
        self.assertIsNone(recommendation.recommended_supplier)
        self.assertTrue(any("identity is missing" in reason for reason in recommendation.blocked_reasons))

    def test_gmail_award_recommendation_rejects_evaluation_set_mismatches(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        cases = [
            replace(evaluations[0], response_id=evaluations[1].response_id),
            replace(evaluations[0], tender_reference="RFP-OTHER"),
            replace(evaluations[0], matrix_id="other-matrix"),
            replace(evaluations[0], evaluation_status="unsupported"),
        ]

        for invalid in cases:
            with self.subTest(invalid=invalid):
                with self.assertRaises(GmailAwardRecommendationValidationError):
                    AwardRecommendationService().recommend(comparison, [invalid, evaluations[1]])

    def test_gmail_award_recommendation_rejects_missing_matrix_signature_fields(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        cases = [
            replace(evaluations[0], matrix_id=""),
            replace(evaluations[0], matrix_id="   "),
            replace(evaluations[0], matrix_version=""),
            replace(evaluations[0], configuration_hash=""),
            [
                replace(evaluations[0], matrix_id=""),
                replace(evaluations[1], matrix_id=""),
            ],
        ]

        for invalid in cases:
            with self.subTest(invalid=invalid):
                invalid_evaluations = invalid if isinstance(invalid, list) else [invalid, evaluations[1]]
                with self.assertRaises(GmailAwardRecommendationValidationError):
                    AwardRecommendationService().recommend(comparison, invalid_evaluations)

    def test_gmail_award_recommendation_rejects_evaluation_numeric_integrity_errors(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        cases = [
            replace(evaluations[0], normalized_score=float("nan")),
            replace(evaluations[0], normalized_score=float("inf")),
            replace(evaluations[0], normalized_score=-1.0),
            replace(evaluations[0], normalized_score=101.0),
            replace(evaluations[0], mandatory_failures="total_price"),
            replace(evaluations[0], mandatory_failures=[""]),
            replace(evaluations[0], mandatory_failures=["total_price", "total_price"]),
        ]

        for invalid in cases:
            with self.subTest(invalid=invalid):
                with self.assertRaises(GmailAwardRecommendationValidationError):
                    AwardRecommendationService().recommend(comparison, [invalid, evaluations[1]])

    def test_gmail_award_recommendation_rejects_malformed_comparison_integrity(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        malformed_ranked = replace(comparison.ranked_suppliers[0], evaluation_id="OTHER-EVAL")
        invalid_cases = [
            replace(comparison, tender_reference=None),
            replace(comparison, evaluation_ids=[]),
            replace(comparison, evaluation_ids=[comparison.evaluation_ids[0], comparison.evaluation_ids[0]]),
            replace(comparison, ranked_suppliers=[malformed_ranked, comparison.ranked_suppliers[1]]),
            replace(comparison, ranked_suppliers=[
                replace(comparison.ranked_suppliers[0], rank=1),
                replace(comparison.ranked_suppliers[1], rank=3),
            ]),
            replace(comparison, winner=replace(comparison.winner, supplier_email="other@example.com")),
            replace(comparison, ranked_suppliers=[
                replace(comparison.ranked_suppliers[0], normalized_score=101.0),
                comparison.ranked_suppliers[1],
            ]),
            replace(comparison, ranked_suppliers=[
                replace(comparison.ranked_suppliers[0], mandatory_failure_count=-1),
                comparison.ranked_suppliers[1],
            ]),
        ]

        for malformed in invalid_cases:
            with self.subTest(malformed=malformed):
                with self.assertRaises(GmailAwardRecommendationValidationError):
                    AwardRecommendationService().recommend(malformed, evaluations)

    def test_gmail_award_recommendation_statuses_are_reachable(self) -> None:
        supported_evaluations = _comparison_evaluations()
        supported = AwardRecommendationService().recommend(
            SupplierComparisonService().compare(supported_evaluations, tender_reference="RFP-COMP"),
            supported_evaluations,
        )
        warning_evaluations = _comparison_evaluations(include_warranty=False)
        warning = AwardRecommendationService().recommend(
            SupplierComparisonService().compare(warning_evaluations, tender_reference="RFP-COMP"),
            warning_evaluations,
        )
        single = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR",
            message_id="MSG-REC-REACHABLE-SINGLE",
            sender="Solo <solo@example.com>",
            parameters={"currency": "EUR"},
        )
        insufficient = AwardRecommendationService().recommend(
            SupplierComparisonService().compare([single], tender_reference="RFP-COMP"),
            [single],
        )
        failed = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 1000 EUR\nCurrency: EUR",
            message_id="MSG-REC-REACHABLE-FAIL",
            sender="Fail <fail@example.com>",
            parameters={"currency": "EUR"},
        )
        failed_two = _gmail_evaluation(
            text="Tender reference: RFP-COMP\nTotal: 900 EUR\nCurrency: EUR",
            message_id="MSG-REC-REACHABLE-FAIL2",
            sender="Fail Two <fail2@example.com>",
            parameters={"currency": "EUR"},
        )
        failed = replace(failed, mandatory_failures=["total_price"], evaluation_status="failed_mandatory")
        failed_two = replace(failed_two, mandatory_failures=["total_price"], evaluation_status="failed_mandatory")
        blocked = AwardRecommendationService().recommend(
            SupplierComparisonService().compare([failed, failed_two], tender_reference="RFP-COMP"),
            [failed, failed_two],
        )

        self.assertEqual(
            {
                supported.recommendation_status,
                warning.recommendation_status,
                insufficient.recommendation_status,
                blocked.recommendation_status,
            },
            {"supported", "supported_with_warnings", "insufficient_data", "blocked"},
        )

    def test_gmail_award_recommendation_persistence_and_deterministic_id(self) -> None:
        repository = SQLiteGmailAwardRecommendationRepository(self.database)
        comparison_repository = SQLiteGmailSupplierComparisonRepository(self.database)
        evaluations = _comparison_evaluations()
        comparison = comparison_repository.save_comparison(
            SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        )
        service = AwardRecommendationService()

        first = repository.save_recommendation(service.recommend(comparison, evaluations))
        second = repository.save_recommendation(service.recommend(comparison, evaluations))

        self.assertEqual(first.recommendation_id, second.recommendation_id)
        self.assertEqual(first.created_at, second.created_at)
        self.assertEqual(repository.count_recommendations(tender_reference="RFP-COMP"), 1)
        self.assertEqual(
            repository.get_by_comparison_id(comparison.comparison_id).recommendation_id,
            first.recommendation_id,
        )

    def test_gmail_award_recommendation_comparison_mutation_changes_id(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        mutated = replace(
            comparison,
            comparison_warnings=[*comparison.comparison_warnings, "Manual comparison warning."],
        )

        first = AwardRecommendationService().recommend(comparison, evaluations)
        second = AwardRecommendationService().recommend(mutated, evaluations)

        self.assertNotEqual(first.recommendation_id, second.recommendation_id)

    def test_gmail_award_recommendation_rejects_stale_evaluation_source_state(self) -> None:
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        changed_status = (
            "completed"
            if evaluations[0].evaluation_status != "completed"
            else "completed_with_warnings"
        )
        mutations = [
            [replace(evaluations[0], evaluation_status=changed_status), evaluations[1]],
            [replace(evaluations[0], matrix_version="v9"), replace(evaluations[1], matrix_version="v9")],
            [replace(evaluations[0], matrix_id="other-matrix"), replace(evaluations[1], matrix_id="other-matrix")],
            [
                replace(evaluations[0], configuration_hash="other-hash"),
                replace(evaluations[1], configuration_hash="other-hash"),
            ],
            [replace(evaluations[0], mandatory_failures=["total_price"]), evaluations[1]],
            [replace(evaluations[0], supplier_name="Other Supplier"), evaluations[1]],
            [replace(evaluations[0], normalized_score=evaluations[0].normalized_score - 1), evaluations[1]],
            [replace(evaluations[0], criterion_results=_criterion_results_with_raw(evaluations[0], "total_price", 777.0)), evaluations[1]],
            [replace(evaluations[0], tender_reference="RFP-OTHER"), evaluations[1]],
        ]

        for mutated in mutations:
            with self.subTest(mutated=mutated):
                with self.assertRaises(GmailAwardRecommendationValidationError):
                    AwardRecommendationService().recommend(comparison, mutated)

    def test_gmail_award_recommendation_regenerated_comparison_tracks_new_source_state(self) -> None:
        evaluations = _comparison_evaluations()
        original = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        mutated = [
            replace(evaluations[0], matrix_version="v9"),
            replace(evaluations[1], matrix_version="v9"),
        ]
        regenerated = SupplierComparisonService().compare(mutated, tender_reference="RFP-COMP")

        original_recommendation = AwardRecommendationService().recommend(original, evaluations)
        regenerated_recommendation = AwardRecommendationService().recommend(regenerated, mutated)

        self.assertNotEqual(original.comparison_id, regenerated.comparison_id)
        self.assertNotEqual(original.evaluation_source_hash, regenerated.evaluation_source_hash)
        self.assertNotEqual(original_recommendation.recommendation_id, regenerated_recommendation.recommendation_id)

    def test_gmail_award_recommendation_persists_history_for_regenerated_comparison(self) -> None:
        repository = SQLiteGmailAwardRecommendationRepository(self.database)
        comparison_repository = SQLiteGmailSupplierComparisonRepository(self.database)
        evaluations = _comparison_evaluations()
        comparison = comparison_repository.save_comparison(
            SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        )
        service = AwardRecommendationService()
        first = repository.save_recommendation(service.recommend(comparison, evaluations))
        first_retry = repository.save_recommendation(service.recommend(comparison, evaluations))
        mutated = [
            replace(evaluations[0], matrix_version="v9"),
            replace(evaluations[1], matrix_version="v9"),
        ]
        regenerated = comparison_repository.save_comparison(
            SupplierComparisonService().compare(mutated, tender_reference="RFP-COMP")
        )
        second = repository.save_recommendation(service.recommend(regenerated, mutated))
        second_retry = repository.save_recommendation(service.recommend(regenerated, mutated))

        self.assertNotEqual(first.recommendation_id, second.recommendation_id)
        self.assertNotEqual(comparison.comparison_id, regenerated.comparison_id)
        self.assertIsNotNone(repository.get_recommendation(first.recommendation_id))
        self.assertIsNotNone(repository.get_recommendation(second.recommendation_id))
        self.assertEqual(first.created_at, first_retry.created_at)
        self.assertEqual(second.created_at, second_retry.created_at)
        self.assertEqual(repository.count_recommendations(tender_reference="RFP-COMP"), 2)

    def test_api_gmail_award_recommendation_endpoints(self) -> None:
        response_repository = SQLiteGmailSupplierResponseRepository(self.database)
        evaluation_repository = SQLiteGmailSupplierEvaluationRepository(self.database)
        comparison_repository = SQLiteGmailSupplierComparisonRepository(self.database)
        recommendation_repository = SQLiteGmailAwardRecommendationRepository(self.database)
        evaluations = []
        for message_id, sender, price in [
            ("MSG-REC-API-1", "One <one@example.com>", "1000"),
            ("MSG-REC-API-2", "Two <two@example.com>", "900"),
        ]:
            response = response_repository.save_response(
                _supplier_response_from_text(
                    f"Tender reference: RFP-REC-API\nTotal: {price} EUR\nCurrency: EUR\nWarranty: 24 months",
                    message_id=message_id,
                    sender=sender,
                )
            )
            evaluation = evaluation_repository.save_evaluation(
                SupplierResponseEvaluationService().evaluate(
                    response,
                    {"currency": "EUR", "budget": 1500},
                )
            )
            evaluations.append(evaluation)
        comparison = comparison_repository.save_comparison(
            SupplierComparisonService().compare(evaluations, tender_reference="RFP-REC-API")
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_supplier_evaluation_repository] = lambda: evaluation_repository
        app.dependency_overrides[get_gmail_supplier_comparison_repository] = lambda: comparison_repository
        app.dependency_overrides[get_gmail_award_recommendation_service] = lambda: AwardRecommendationService()
        app.dependency_overrides[get_gmail_award_recommendation_repository] = lambda: recommendation_repository
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        created = client.post(
            "/integrations/gmail/award-recommendations",
            json={"comparison_id": comparison.comparison_id},
        )
        self.assertEqual(created.status_code, 200)
        recommendation_id = created.json()["data"]["recommendation_id"]
        self.assertTrue(created.json()["data"]["requires_human_validation"])
        self.assertEqual(
            client.get(f"/integrations/gmail/award-recommendations/{recommendation_id}").status_code,
            200,
        )
        self.assertEqual(
            client.get(
                f"/integrations/gmail/supplier-comparisons/{comparison.comparison_id}/recommendation"
            ).status_code,
            200,
        )
        listed = client.get("/integrations/gmail/award-recommendations?tender_reference=RFP-REC-API")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["data"]["pagination"]["total"], 1)
        invalid_filter = client.get(
            "/integrations/gmail/award-recommendations?recommendation_status=winner"
        )
        self.assertEqual(invalid_filter.status_code, 400)
        self.assertNotIn("Traceback", invalid_filter.text)
        missing = client.post(
            "/integrations/gmail/award-recommendations",
            json={"comparison_id": "missing-refresh-token"},
        )
        self.assertEqual(missing.status_code, 404)
        self.assertNotIn("refresh-token", missing.text)
        app.dependency_overrides.clear()

    def test_api_gmail_award_recommendation_blocked_comparison_safe_error(self) -> None:
        comparison_repository = SQLiteGmailSupplierComparisonRepository(self.database)
        recommendation_repository = SQLiteGmailAwardRecommendationRepository(self.database)
        evaluations = _comparison_evaluations()
        comparison = SupplierComparisonService().compare(evaluations, tender_reference="RFP-COMP")
        malformed = comparison_repository.save_comparison(
            replace(
                comparison,
                ranked_suppliers=[
                    comparison.ranked_suppliers[0],
                    replace(comparison.ranked_suppliers[1], rank=1),
                ],
            )
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_supplier_evaluation_repository] = (
            lambda: SQLiteGmailSupplierEvaluationRepository(self.database)
        )
        app.dependency_overrides[get_gmail_supplier_comparison_repository] = lambda: comparison_repository
        app.dependency_overrides[get_gmail_award_recommendation_service] = lambda: AwardRecommendationService()
        app.dependency_overrides[get_gmail_award_recommendation_repository] = lambda: recommendation_repository
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        result = client.post(
            "/integrations/gmail/award-recommendations",
            json={"comparison_id": malformed.comparison_id},
        )

        self.assertEqual(result.status_code, 400)
        self.assertNotIn("Traceback", result.text)
        app.dependency_overrides.clear()

    def test_gmail_award_recommendation_documentation_is_current(self) -> None:
        readme = Path("docs/technical_reference.md").read_text(encoding="utf-8")
        gmail_doc = Path("docs/gmail_oauth_integration.md").read_text(encoding="utf-8")

        self.assertNotIn("Award recommendation is not implemented for Gmail evaluations.", readme)
        self.assertNotIn("Award recommendation is not implemented for Gmail evaluations.", gmail_doc)
        self.assertIn('recommendation_status="insufficient_data"', readme)
        self.assertIn("persisted comparison snapshot and exact linked evaluation state", readme)
        self.assertIn("exact linked evaluation set", gmail_doc)
        self.assertIn("stale comparison/evaluation combinations", readme)
        self.assertIn("evaluation-source hash are rejected", gmail_doc)
        self.assertIn("Automatic supplier award execution is not implemented.", gmail_doc)

    def test_gmail_inbox_processing_explicit_message_ids(self) -> None:
        service, repositories, mailbox = self._processing_service(
            {
                "MSG-PROC-1": _processing_supplier_message(
                    "MSG-PROC-1",
                    sender="Alpha <alpha@example.com>",
                    total="1000",
                ),
                "MSG-PROC-2": _processing_supplier_message(
                    "MSG-PROC-2",
                    sender="Bravo <bravo@example.com>",
                    total="900",
                ),
            }
        )

        run = service.process(
            GmailInboxProcessingRequest(message_ids=["MSG-PROC-1", "MSG-PROC-2"])
        )

        self.assertIn(run.processing_status, {"completed", "completed_with_warnings"})
        self.assertEqual(run.processed_message_count, 2)
        self.assertEqual(repositories["responses"].count_responses(), 2)
        self.assertEqual(repositories["evaluations"].count_evaluations(tender_reference="RFP-PROC"), 2)
        self.assertEqual(repositories["comparisons"].count_comparisons(tender_reference="RFP-PROC"), 1)
        self.assertEqual(repositories["recommendations"].count_recommendations(tender_reference="RFP-PROC"), 1)
        self.assertEqual(mailbox.full_message_calls, ["MSG-PROC-1", "MSG-PROC-2"])

    def test_gmail_inbox_processing_multiple_tenders_processed_independently(self) -> None:
        other = _processing_supplier_message(
            "MSG-PROC-OTHER",
            sender="Other <other@example.com>",
            total="1200",
        )
        other = replace(
            other,
            subject="Commercial Offer for RFP-OTHER",
            plain_text_body=other.plain_text_body.replace("RFP-PROC", "RFP-OTHER"),
        )
        service, repositories, _mailbox = self._processing_service(
            {
                "MSG-PROC-1": _processing_supplier_message("MSG-PROC-1"),
                "MSG-PROC-OTHER": other,
            }
        )

        run = service.process(
            GmailInboxProcessingRequest(message_ids=["MSG-PROC-1", "MSG-PROC-OTHER"])
        )

        self.assertEqual(
            sorted(tender.tender_reference for tender in run.tender_results),
            ["RFP-OTHER", "RFP-PROC"],
        )
        self.assertEqual(repositories["comparisons"].count_comparisons(), 2)
        self.assertEqual(repositories["recommendations"].count_recommendations(), 2)

    def test_gmail_inbox_processing_historical_tender_evaluations_are_not_selected(self) -> None:
        service, repositories, _mailbox = self._processing_service(
            {"MSG-PROC-1": _processing_supplier_message("MSG-PROC-1")}
        )
        incompatible_text = (
            "Tender reference: RFP-PROC\n"
            "Total: 900 EUR\n"
            "Currency: EUR\n"
            "Quotation reference: QUO-INCOMPATIBLE\n"
            "Delivery time: 10 days\n"
            "Warranty: 24 months\n"
            "Payment terms: 30 days\n"
            "Offer validity: 60 days"
        )
        incompatible_response = _supplier_response_from_text(
            incompatible_text,
            message_id="MSG-PROC-INCOMPATIBLE",
            sender="Incompatible <incompatible@example.com>",
        )
        repositories["responses"].save_response(incompatible_response)
        incompatible = SupplierResponseEvaluationService().evaluate(
            incompatible_response,
            {"currency": "EUR", "budget": 1500},
        )
        repositories["evaluations"].save_evaluation(
            replace(incompatible, matrix_version="different-version")
        )

        run = service.process(GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"]))

        self.assertEqual(repositories["comparisons"].count_comparisons(), 1)
        comparison = repositories["comparisons"].list_comparisons(tender_reference="RFP-PROC")[0]
        self.assertEqual(comparison.evaluation_ids, [run.message_results[0].evaluation_id])
        self.assertEqual(repositories["recommendations"].count_recommendations(), 1)
        self.assertEqual(run.tender_results[0].tender_reference, "RFP-PROC")
        self.assertIsNone(run.tender_results[0].safe_error)
        self.assertEqual(run.tender_results[0].recommendation_status, "insufficient_data")

    def test_gmail_inbox_processing_single_supplier_recommendation_is_insufficient_data(self) -> None:
        service, repositories, _mailbox = self._processing_service(
            {"MSG-PROC-1": _processing_supplier_message("MSG-PROC-1")}
        )

        run = service.process(GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"]))

        self.assertEqual(repositories["comparisons"].count_comparisons(tender_reference="RFP-PROC"), 1)
        self.assertEqual(run.tender_results[0].recommendation_status, "insufficient_data")

    def test_gmail_inbox_processing_query_discovery_and_dry_run(self) -> None:
        service, repositories, mailbox = self._processing_service(
            {"MSG-PROC-1": _processing_supplier_message("MSG-PROC-1")}
        )

        run = service.process(
            GmailInboxProcessingRequest(
                message_ids=[],
                query="newer_than:7d",
                dry_run=True,
            )
        )

        self.assertEqual(run.processing_status, "dry_run_completed")
        self.assertEqual(run.discovered_message_count, 1)
        self.assertEqual(run.message_results[0].skipped_stages, [
            "attachments",
            "document_extraction",
            "supplier_response_extraction",
            "supplier_evaluation",
            "supplier_comparison",
            "award_recommendation",
        ])
        self.assertEqual(repositories["responses"].count_responses(), 0)
        self.assertEqual(repositories["evaluations"].count_evaluations(), 0)
        self.assertEqual(repositories["comparisons"].count_comparisons(), 0)
        self.assertEqual(repositories["recommendations"].count_recommendations(), 0)
        self.assertEqual(repositories["processing"].count_runs(), 1)
        self.assertEqual(mailbox.inbox_queries, [(100, "newer_than:7d")])

    def test_gmail_inbox_processing_non_supplier_skips_full_message(self) -> None:
        service, repositories, mailbox = self._processing_service(
            {"MSG-NEWS": _processing_newsletter_message("MSG-NEWS")},
            classifier=AlwaysNonSupplierClassifier(),
        )

        run = service.process(GmailInboxProcessingRequest(message_ids=["MSG-NEWS"]))

        self.assertEqual(run.processing_status, "completed_with_warnings")
        self.assertEqual(run.skipped_message_count, 1)
        self.assertEqual(run.message_results[0].processing_status, "skipped")
        self.assertEqual(mailbox.full_message_calls, [])
        self.assertEqual(repositories["responses"].count_responses(), 0)

    def test_gmail_inbox_processing_attachment_failure_isolated(self) -> None:
        service, repositories, _mailbox = self._processing_service(
            {
                "MSG-ATT-1": _processing_supplier_message(
                    "MSG-ATT-1",
                    attachment_id="ATT-FAIL",
                ),
                "MSG-ATT-2": _processing_supplier_message("MSG-ATT-2", total="850"),
            },
            failing_attachments={"ATT-FAIL"},
        )

        run = service.process(
            GmailInboxProcessingRequest(message_ids=["MSG-ATT-1", "MSG-ATT-2"])
        )

        self.assertEqual(run.processed_message_count, 2)
        self.assertTrue(any(result.warnings for result in run.message_results))
        self.assertEqual(repositories["responses"].count_responses(), 2)
        self.assertNotIn("refresh-token", str(run.message_results))

    def test_gmail_inbox_processing_exact_rerun_skips_completed_message(self) -> None:
        service, repositories, _mailbox = self._processing_service(
            {"MSG-PROC-1": _processing_supplier_message("MSG-PROC-1")}
        )

        first = service.process(GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"]))
        second = service.process(GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"]))

        self.assertNotEqual(first.processing_run_id, second.processing_run_id)
        self.assertEqual(first.processed_message_count, 1)
        self.assertEqual(second.skipped_message_count, 1)
        self.assertEqual(repositories["processing"].count_runs(), 2)
        history = repositories["processing"].list_messages_by_message_id("MSG-PROC-1")
        self.assertEqual(len(history), 2)
        self.assertEqual({item.processing_run_id for item in history}, {first.processing_run_id, second.processing_run_id})
        self.assertEqual(repositories["responses"].count_responses(), 1)
        self.assertEqual(repositories["evaluations"].count_evaluations(), 1)

    def test_gmail_inbox_processing_identity_is_account_and_version_scoped(self) -> None:
        identity_a = processing_identity_for_message("mailbox-a", "MSG-SAME", "v1")
        identity_a_repeat = processing_identity_for_message("mailbox-a", "MSG-SAME", "v1")
        identity_b = processing_identity_for_message("mailbox-b", "MSG-SAME", "v1")
        identity_v2 = processing_identity_for_message("mailbox-a", "MSG-SAME", "v2")

        self.assertEqual(identity_a, identity_a_repeat)
        self.assertNotEqual(identity_a, identity_b)
        self.assertNotEqual(identity_a, identity_v2)
        self.assertNotIn("mailbox-a", identity_a)
        self.assertNotIn("MSG-SAME", identity_a)

    def test_gmail_inbox_processing_same_message_different_accounts_do_not_collide(self) -> None:
        service_a, repositories, _mailbox_a = self._processing_service(
            {"MSG-SAME": _processing_supplier_message("MSG-SAME")},
            account_identity="mailbox-a",
        )
        service_b = GmailInboxProcessingService(
            mailbox_service=ProcessingMailboxService({"MSG-SAME": _processing_supplier_message("MSG-SAME", total="950")}),
            classifier=SupplierEmailClassifier(
                SupplierEmailClassifierConfig(
                    keywords=("offer", "proposal", "quotation", "rfp"),
                    supplier_domains=(),
                )
            ),
            document_extractor=EchoDocumentExtractor(),
            response_extractor=SupplierResponseExtractionService(),
            evaluation_service=SupplierResponseEvaluationService(),
            comparison_service=SupplierComparisonService(),
            recommendation_service=AwardRecommendationService(),
            response_repository=repositories["responses"],
            evaluation_repository=repositories["evaluations"],
            comparison_repository=repositories["comparisons"],
            recommendation_repository=repositories["recommendations"],
            processing_repository=repositories["processing"],
            config=GmailInboxProcessingConfig(
                max_processing_messages=100,
                account_identity="mailbox-b",
            ),
        )

        run_a = service_a.process(GmailInboxProcessingRequest(message_ids=["MSG-SAME"]))
        run_b = service_b.process(GmailInboxProcessingRequest(message_ids=["MSG-SAME"]))

        self.assertEqual(run_a.processed_message_count, 1)
        self.assertEqual(run_b.processed_message_count, 1)
        self.assertEqual(repositories["processing"].count_messages_by_message_id("MSG-SAME"), 2)
        identities = {
            item.processing_identity
            for item in repositories["processing"].list_messages_by_message_id("MSG-SAME")
        }
        self.assertEqual(len(identities), 2)

    def test_gmail_inbox_processing_pipeline_version_change_reprocesses_message(self) -> None:
        service_v1, repositories, _mailbox = self._processing_service(
            {"MSG-VERSION": _processing_supplier_message("MSG-VERSION")},
            pipeline_version="v1",
        )
        service_v2, _repositories, _mailbox_v2 = self._processing_service(
            {"MSG-VERSION": _processing_supplier_message("MSG-VERSION")},
            pipeline_version="v2",
        )

        first = service_v1.process(GmailInboxProcessingRequest(message_ids=["MSG-VERSION"]))
        second = service_v2.process(GmailInboxProcessingRequest(message_ids=["MSG-VERSION"]))

        self.assertEqual(first.processed_message_count, 1)
        self.assertEqual(second.processed_message_count, 1)
        history = repositories["processing"].list_messages_by_message_id("MSG-VERSION")
        self.assertEqual(len({item.processing_identity for item in history}), 2)

    def test_gmail_inbox_processing_force_reprocess_preserves_downstream_idempotency(self) -> None:
        service, repositories, _mailbox = self._processing_service(
            {"MSG-PROC-1": _processing_supplier_message("MSG-PROC-1")}
        )

        first = service.process(GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"]))
        second = service.process(
            GmailInboxProcessingRequest(
                message_ids=["MSG-PROC-1"],
                force_reprocess=True,
            )
        )

        self.assertEqual(first.processed_message_count, 1)
        self.assertEqual(second.processed_message_count, 1)
        self.assertNotEqual(first.processing_run_id, second.processing_run_id)
        self.assertEqual(repositories["processing"].count_runs(), 2)
        self.assertEqual(repositories["responses"].count_responses(), 1)
        self.assertEqual(repositories["evaluations"].count_evaluations(), 1)

    def test_gmail_inbox_processing_failed_message_does_not_abort_others(self) -> None:
        service, repositories, _mailbox = self._processing_service(
            {
                "MSG-FAIL": _processing_supplier_message("MSG-FAIL"),
                "MSG-OK": _processing_supplier_message("MSG-OK", total="700"),
            },
            failing_full_messages={"MSG-FAIL"},
        )

        run = service.process(
            GmailInboxProcessingRequest(message_ids=["MSG-FAIL", "MSG-OK"])
        )

        self.assertEqual(run.processing_status, "partially_failed")
        self.assertEqual(run.failed_message_count, 1)
        self.assertEqual(run.processed_message_count, 1)
        self.assertEqual(repositories["responses"].count_responses(), 1)
        self.assertNotIn("Traceback", run.message_results[0].safe_error or "")

    def test_gmail_inbox_processing_all_attempted_messages_failed_status(self) -> None:
        service, repositories, _mailbox = self._processing_service(
            {
                "MSG-FAIL-1": _processing_supplier_message("MSG-FAIL-1"),
                "MSG-FAIL-2": _processing_supplier_message("MSG-FAIL-2"),
            },
            failing_full_messages={"MSG-FAIL-1", "MSG-FAIL-2"},
        )

        run = service.process(
            GmailInboxProcessingRequest(message_ids=["MSG-FAIL-1", "MSG-FAIL-2"])
        )

        self.assertEqual(run.processing_status, "failed")
        self.assertEqual(run.failed_message_count, 2)
        self.assertEqual(repositories["responses"].count_responses(), 0)

    def test_gmail_inbox_processing_unexpected_error_redacts_secret_like_values(self) -> None:
        class SecretLeakingMailbox(ProcessingMailboxService):
            def get_message_metadata(self, message_id: str) -> GmailMessageSummary:
                _ = message_id
                raise RuntimeError(
                    "access_token=abc refresh_token=def Authorization: Bearer ghijk client_secret=xyz raw MIME body"
                )

        service, repositories, _mailbox = self._processing_service(
            {"MSG-SECRET": _processing_supplier_message("MSG-SECRET")}
        )
        service.mailbox_service = SecretLeakingMailbox(
            {"MSG-SECRET": _processing_supplier_message("MSG-SECRET")}
        )

        run = service.process(GmailInboxProcessingRequest(message_ids=["MSG-SECRET"]))
        safe_error = run.message_results[0].safe_error or ""

        self.assertEqual(run.processing_status, "failed")
        self.assertNotIn("access_token=abc", safe_error)
        self.assertNotIn("refresh_token=def", safe_error)
        self.assertNotIn("Bearer ghijk", safe_error)
        self.assertNotIn("client_secret=xyz", safe_error)
        self.assertNotIn("raw MIME body", safe_error)
        self.assertEqual(repositories["responses"].count_responses(), 0)

    def test_gmail_watch_registration_persists_cursor(self) -> None:
        service, repository, transport, _processing, _mailbox = self._watch_service()

        state = service.register_watch()

        self.assertEqual(state.account_identity, "gmail-default")
        self.assertEqual(state.email_address, "procurement@example.com")
        self.assertEqual(state.history_id, "100")
        self.assertTrue(state.active)
        self.assertEqual(repository.get_watch_state("gmail-default"), state)
        self.assertEqual(transport.post_calls[0][1]["topicName"], "projects/eva/topics/gmail")
        self.assertEqual(transport.post_calls[0][1]["labelIds"], ["INBOX"])
        self.assertIn("/users/me/profile", transport.get_calls[0])

    def test_gmail_watch_renewal_reuses_active_watch(self) -> None:
        service, _repository, transport, _processing, _mailbox = self._watch_service()
        state = service.register_watch()

        renewed = service.renew_watch_if_needed()

        self.assertEqual(renewed.history_id, state.history_id)
        self.assertEqual(len(transport.post_calls), 1)

    def test_gmail_watch_renewal_refreshes_expiring_watch(self) -> None:
        service, _repository, transport, _processing, _mailbox = self._watch_service()
        state = service.register_watch()
        transport.watch_response = {
            "historyId": "200",
            "expiration": "1893542400000",
        }

        renewed = service.renew_watch_if_needed(now=datetime.fromisoformat(state.expiration) - timedelta(hours=1))

        self.assertGreater(renewed.expiration, state.expiration)
        self.assertEqual(renewed.history_id, "100")
        self.assertEqual(len(transport.post_calls), 2)

    def test_gmail_pubsub_valid_notification_triggers_processing(self) -> None:
        service, repository, _transport, _processing, mailbox = self._watch_service()
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-1", "105"))

        processed = service.process_notification(notification.notification_id)

        self.assertEqual(processed.status, "processed")
        self.assertIsNotNone(processed.processing_run_id)
        self.assertEqual(mailbox.full_message_calls, ["MSG-PROC-1", "MSG-PROC-2"])
        self.assertEqual(repository.get_watch_state("gmail-default").history_id, "105")

    def test_gmail_pubsub_malformed_notification_rejected(self) -> None:
        service, repository, _transport, _processing, _mailbox = self._watch_service()

        with self.assertRaises(GmailWatchError):
            service.receive_pubsub_notification({"message": {"messageId": "PUB-1"}})

        self.assertEqual(repository.count_notifications(), 0)

    def test_gmail_pubsub_wrong_subscription_rejected(self) -> None:
        service, repository, _transport, _processing, _mailbox = self._watch_service()
        service.register_watch()

        with self.assertRaises(GmailWatchError):
            service.receive_pubsub_notification(
                _pubsub_payload(
                    "PUB-WRONG-SUB",
                    "105",
                    subscription="projects/eva/subscriptions/other",
                )
            )

        self.assertEqual(repository.count_notifications(), 0)

    def test_gmail_pubsub_valid_configured_subscription_accepted(self) -> None:
        service, repository, _transport, _processing, _mailbox = self._watch_service()
        service.register_watch()

        notification = service.receive_pubsub_notification(
            _pubsub_payload(
                "PUB-VALID-SUB",
                "105",
                subscription="projects/eva/subscriptions/gmail-push",
            )
        )

        self.assertEqual(notification.status, "pending")
        self.assertEqual(repository.count_notifications(status="pending"), 1)

    def test_gmail_pubsub_oidc_missing_authorization_rejected(self) -> None:
        service = GmailPubSubOIDCService(GmailPubSubOIDCConfig(audience="https://eva.example/webhook", service_account_email=None))

        with self.assertRaises(GmailWatchError):
            service.verify_authorization_header(None)

    def test_gmail_pubsub_oidc_invalid_token_rejected(self) -> None:
        service = GmailPubSubOIDCService(
            GmailPubSubOIDCConfig(audience="https://eva.example/webhook", service_account_email=None),
            verifier=FakeOIDCVerifier(error=GmailWatchError("invalid")),
        )

        with self.assertRaises(GmailWatchError):
            service.verify_authorization_header("Bearer bad-token")

    def test_gmail_pubsub_oidc_wrong_audience_rejected_by_verifier(self) -> None:
        service = GmailPubSubOIDCService(
            GmailPubSubOIDCConfig(audience="https://eva.example/webhook", service_account_email=None),
            verifier=FakeOIDCVerifier(expected_audience="https://other.example/webhook"),
        )

        with self.assertRaises(GmailWatchError):
            service.verify_authorization_header("Bearer token")

    def test_gmail_pubsub_oidc_wrong_service_account_rejected(self) -> None:
        service = GmailPubSubOIDCService(
            GmailPubSubOIDCConfig(
                audience="https://eva.example/webhook",
                service_account_email="push@project.iam.gserviceaccount.com",
            ),
            verifier=FakeOIDCVerifier(email="other@project.iam.gserviceaccount.com"),
        )

        with self.assertRaises(GmailWatchError):
            service.verify_authorization_header("Bearer token")

    def test_gmail_pubsub_oidc_expired_token_rejected(self) -> None:
        service = GmailPubSubOIDCService(
            GmailPubSubOIDCConfig(audience="https://eva.example/webhook", service_account_email=None),
            verifier=FakeOIDCVerifier(error=GmailWatchError("expired")),
        )

        with self.assertRaises(GmailWatchError):
            service.verify_authorization_header("Bearer token")

    def test_gmail_pubsub_oidc_valid_authenticated_push(self) -> None:
        service = GmailPubSubOIDCService(
            GmailPubSubOIDCConfig(
                audience="https://eva.example/webhook",
                service_account_email="push@project.iam.gserviceaccount.com",
            ),
            verifier=FakeOIDCVerifier(email="push@project.iam.gserviceaccount.com"),
        )

        claims = service.verify_authorization_header("Bearer token")

        self.assertEqual(claims["email"], "push@project.iam.gserviceaccount.com")

    def test_api_gmail_pubsub_oidc_invalid_push_is_rejected_before_persistence(self) -> None:
        app = create_app()
        install_test_auth(app)
        service, repository, _transport, _processing, _mailbox = self._watch_service()
        service.register_watch()
        app.dependency_overrides[get_gmail_watch_service] = lambda: service
        app.dependency_overrides[get_gmail_pubsub_oidc_service] = lambda: GmailPubSubOIDCService(
            GmailPubSubOIDCConfig(audience="https://eva.example/webhook", service_account_email=None),
            verifier=FakeOIDCVerifier(error=GmailWatchError("invalid")),
        )
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.post(
            "/integrations/gmail/pubsub/notifications",
            headers={"Authorization": "Bearer invalid"},
            json=_pubsub_payload("PUB-AUTH-BLOCK", "105"),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(repository.count_notifications(), 0)
        self.assertNotIn("invalid", response.text)
        app.dependency_overrides.clear()

    def test_gmail_pubsub_mailbox_mismatch_rejected(self) -> None:
        service, repository, _transport, _processing, _mailbox = self._watch_service()
        service.register_watch()

        with self.assertRaises(GmailWatchError):
            service.receive_pubsub_notification(
                _pubsub_payload("PUB-WRONG-MAILBOX", "105", email_address="other@example.com")
            )

        self.assertEqual(repository.count_notifications(), 0)

    def test_gmail_pubsub_duplicate_notification_is_idempotent(self) -> None:
        service, repository, _transport, _processing, mailbox = self._watch_service()
        service.register_watch()

        first = service.receive_pubsub_notification(_pubsub_payload("PUB-1", "105"))
        duplicate = service.receive_pubsub_notification(_pubsub_payload("PUB-1", "105"))
        service.process_notification(first.notification_id)

        self.assertEqual(duplicate.status, "duplicate")
        self.assertEqual(repository.count_notifications(), 1)
        self.assertEqual(mailbox.full_message_calls, ["MSG-PROC-1", "MSG-PROC-2"])

    def test_gmail_pubsub_duplicate_validated_notification_is_idempotent(self) -> None:
        service, repository, _transport, _processing, mailbox = self._watch_service()
        service.register_watch()

        payload = _pubsub_payload("PUB-AUTH-DUP", "105")
        first = service.receive_pubsub_notification(payload)
        service.process_notification(first.notification_id)
        duplicate = service.receive_pubsub_notification(payload)
        duplicate_processed = service.process_notification(duplicate.notification_id)

        self.assertEqual(duplicate.status, "duplicate")
        self.assertEqual(duplicate_processed.status, "processed")
        self.assertEqual(repository.count_notifications(), 1)
        self.assertEqual(mailbox.full_message_calls, ["MSG-PROC-1", "MSG-PROC-2"])

    def test_gmail_pubsub_pending_notification_recovery_is_idempotent(self) -> None:
        service, repository, _transport, _processing, mailbox = self._watch_service()
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-RECOVER", "105"))

        recovered = service.recover_pending_notifications()
        recovered_again = service.recover_pending_notifications()

        self.assertEqual([item.notification_id for item in recovered], [notification.notification_id])
        self.assertEqual(recovered[0].status, "processed")
        self.assertEqual(recovered_again, [])
        self.assertEqual(repository.count_notifications(status="processed"), 1)
        self.assertEqual(mailbox.full_message_calls, ["MSG-PROC-1", "MSG-PROC-2"])

    def test_gmail_history_ignores_irrelevant_changes(self) -> None:
        service, repository, transport, _processing, mailbox = self._watch_service()
        service.register_watch()
        transport.history_response = {"historyId": "106", "history": [{"labelsAdded": []}]}
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-2", "106"))

        processed = service.process_notification(notification.notification_id)

        self.assertEqual(processed.status, "ignored")
        self.assertIsNone(processed.processing_run_id)
        self.assertEqual(mailbox.full_message_calls, [])
        self.assertEqual(repository.get_watch_state("gmail-default").history_id, "106")

    def test_gmail_history_retrieval_deduplicates_multiple_new_messages(self) -> None:
        service, repository, transport, _processing, mailbox = self._watch_service()
        service.register_watch()
        transport.history_response = {
            "historyId": "108",
            "history": [
                {"messagesAdded": [{"message": {"id": "MSG-PROC-1"}}]},
                {
                    "messagesAdded": [
                        {"message": {"id": "MSG-PROC-1"}},
                        {"message": {"id": "MSG-PROC-2"}},
                    ]
                },
            ],
        }
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-3", "108"))

        service.process_notification(notification.notification_id)

        self.assertEqual(mailbox.full_message_calls, ["MSG-PROC-1", "MSG-PROC-2"])
        self.assertEqual(repository.count_notifications(status="processed"), 1)

    def test_gmail_history_processing_failure_isolated_by_existing_pipeline(self) -> None:
        service, _repository, _transport, _processing, _mailbox = self._watch_service(
            failing_full_messages={"MSG-PROC-1"}
        )
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-4", "105"))

        processed = service.process_notification(notification.notification_id)

        self.assertEqual(processed.status, "failed")
        self.assertIsNotNone(processed.next_retry_at)
        self.assertEqual(service.repository.get_watch_state("gmail-default").history_id, "105")
        self.assertEqual(processed.payload["failed_message_ids"], ["MSG-PROC-1"])
        run = service.processing_service.processing_repository.list_runs()[0]
        self.assertEqual(run.processing_status, "partially_failed")
        self.assertEqual(run.failed_message_count, 1)
        self.assertEqual(run.processed_message_count, 1)

    def test_gmail_history_reads_every_page_before_moving_the_cursor(self) -> None:
        service, repository, transport, _processing, mailbox = self._watch_service()
        service.register_watch()
        transport.history_pages = _history_pages()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-PAGES", "105"))

        processed = service.process_notification(notification.notification_id)

        self.assertEqual(processed.status, "processed")
        self.assertEqual(mailbox.full_message_calls, ["MSG-PROC-1", "MSG-PROC-2"])
        # The cursor of the first page, not the later one of the second page.
        self.assertEqual(repository.get_watch_state("gmail-default").history_id, "105")

    def test_gmail_history_page_failure_leaves_the_cursor(self) -> None:
        service, repository, transport, _processing, mailbox = self._watch_service()
        service.register_watch()
        transport.history_pages = _history_pages()
        transport.history_pages["P2"] = {"history": "broken"}
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-PAGES", "105"))

        processed = service.process_notification(notification.notification_id)

        self.assertEqual(processed.status, "failed")
        self.assertEqual(mailbox.full_message_calls, [])
        self.assertEqual(repository.get_watch_state("gmail-default").history_id, "100")

    def test_gmail_history_repeated_page_is_refused(self) -> None:
        service, _repository, transport, _processing, _mailbox = self._watch_service()
        transport.history_response = {"historyId": "105", "history": [], "nextPageToken": "P2"}

        with self.assertRaises(GmailWatchError):
            service.get_history_since("100")

    def test_gmail_history_larger_than_a_batch_is_processed_entirely(self) -> None:
        service, repository, _transport, _processing, mailbox = self._watch_service()
        service.config = replace(service.config, history_max_messages=1)
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-BATCHES", "105"))

        processed = service.process_notification(notification.notification_id)

        self.assertEqual(processed.status, "processed")
        self.assertEqual(mailbox.full_message_calls, ["MSG-PROC-1", "MSG-PROC-2"])
        self.assertEqual(repository.get_watch_state("gmail-default").history_id, "105")

    def test_gmail_failed_message_alone_is_retried(self) -> None:
        service, repository, transport, _processing, mailbox = self._watch_service(
            failing_full_messages={"MSG-PROC-1"}
        )
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-ALONE", "105"))
        failed = service.process_notification(notification.notification_id)
        mailbox.failing_full_messages.clear()
        mailbox.full_message_calls.clear()
        transport.get_calls.clear()
        repository.update_notification(replace(failed, next_retry_at="2026-01-01T00:00:00+00:00"))

        recovered = service.recover_pending_notifications()

        self.assertEqual([item.status for item in recovered], ["processed"])
        self.assertEqual(recovered[0].payload["failed_message_ids"], [])
        self.assertEqual(mailbox.full_message_calls, ["MSG-PROC-1"])
        self.assertEqual(transport.get_calls, [])

    def test_gmail_outage_on_every_message_leaves_the_cursor(self) -> None:
        service, repository, _transport, _processing, _mailbox = self._watch_service(
            failing_full_messages={"MSG-PROC-1", "MSG-PROC-2"}
        )
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-OUTAGE", "105"))

        processed = service.process_notification(notification.notification_id)

        self.assertEqual(processed.status, "failed")
        self.assertEqual(repository.get_watch_state("gmail-default").history_id, "100")

    def test_gmail_message_given_up_stays_listed(self) -> None:
        service, _repository, _transport, _processing, _mailbox = self._watch_service(
            failing_full_messages={"MSG-PROC-1"}
        )
        service.config = replace(service.config, notification_max_attempts=1)
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-GIVEN-UP", "105"))

        processed = service.process_notification(notification.notification_id)

        self.assertEqual(processed.status, "terminal_failed")
        self.assertEqual(service.operational_status()["abandoned_message_ids"], ["MSG-PROC-1"])

    def test_gmail_notification_interrupted_by_a_stop_is_resumed(self) -> None:
        service, repository, _transport, _processing, _mailbox = self._watch_service()
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-STOP", "105"))
        now = datetime.now(UTC)
        cut = replace(notification, status="processing", attempt_count=1, last_attempt_at=now.isoformat())
        repository.update_notification(cut)

        # Recent: it may still be running.
        self.assertEqual(service.recover_pending_notifications(), [])
        old = (now - timedelta(minutes=16)).isoformat()
        repository.update_notification(replace(cut, last_attempt_at=old))
        recovered = service.recover_pending_notifications()

        self.assertEqual([item.status for item in recovered], ["processed"])

    def test_gmail_notification_always_interrupted_ends_up_terminal(self) -> None:
        service, repository, _transport, _processing, mailbox = self._watch_service()
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-CRASH", "105"))
        repository.update_notification(
            replace(notification, status="processing", attempt_count=5, last_attempt_at="2026-01-01T00:00:00+00:00")
        )

        recovered = service.recover_pending_notifications()

        self.assertEqual([item.status for item in recovered], ["terminal_failed"])
        self.assertEqual(mailbox.full_message_calls, [])

    def test_gmail_second_notification_waits_for_its_turn(self) -> None:
        from src.integrations.gmail import watch

        service, _repository, _transport, _processing, mailbox = self._watch_service()
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-TURN", "105"))

        with watch._processing:
            waiting = service.process_notification(notification.notification_id)

        self.assertEqual((waiting.status, waiting.attempt_count), ("pending", 0))
        self.assertEqual(mailbox.full_message_calls, [])
        self.assertEqual(service.process_notification(notification.notification_id).status, "processed")

    def test_gmail_renewal_does_not_jump_over_unread_messages(self) -> None:
        service, _repository, transport, _processing, _mailbox = self._watch_service()
        service.register_watch()
        transport.watch_response = {"historyId": "200", "expiration": "1893456000000"}

        self.assertEqual(service.register_watch().history_id, "100")
        # Another mailbox has its own history.
        transport.profile_response = {"emailAddress": "other@example.com"}
        self.assertEqual(service.register_watch().history_id, "200")

    def test_gmail_completed_message_is_never_processed_again(self) -> None:
        service, _repository, _transport, processing, mailbox = self._watch_service()
        request = GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"], max_messages=1)

        runs = [processing.process(request) for _ in range(3)]

        self.assertEqual([run.skipped_message_count for run in runs], [0, 1, 1])
        self.assertEqual(mailbox.full_message_calls, ["MSG-PROC-1"])

    def test_gmail_history_cursor_expired_does_not_advance_cursor(self) -> None:
        class ExpiredHistoryTransport(FakeGmailWatchTransport):
            def get_json(self, url: str, headers: dict[str, str], timeout_seconds: int) -> dict[str, object]:
                _ = headers, timeout_seconds
                if url.endswith("/users/me/profile"):
                    return dict(self.profile_response)
                raise urllib.error.HTTPError(
                    url=url,
                    code=404,
                    msg="Not Found",
                    hdrs=None,
                    fp=None,
                )

        service, repository, _transport, _processing, _mailbox = self._watch_service(
            transport=ExpiredHistoryTransport()
        )
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-5", "109"))

        processed = service.process_notification(notification.notification_id)

        self.assertEqual(processed.status, "terminal_failed")
        self.assertIn("history cursor expired", processed.safe_error)
        self.assertEqual(repository.get_watch_state("gmail-default").history_id, "100")
        self.assertIsNone(processed.next_retry_at)
        # The next renewal starts again from a cursor that Gmail accepts.
        _transport.watch_response = {"historyId": "300", "expiration": "1893456000000"}
        self.assertEqual(service.renew_watch_if_needed().history_id, "300")

    def test_gmail_pubsub_retryable_failure_retried_after_backoff(self) -> None:
        service, repository, _transport, _processing, _mailbox = self._watch_service(
            failing_full_messages={"MSG-PROC-1"}
        )
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-RETRY", "105"))
        failed = service.process_notification(notification.notification_id)

        self.assertEqual(failed.status, "failed")
        self.assertEqual(service.recover_pending_notifications(), [])
        ready = replace(failed, next_retry_at="2026-01-01T00:00:00+00:00")
        repository.update_notification(ready)
        recovered = service.recover_pending_notifications()

        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0].attempt_count, 2)

    def test_gmail_pubsub_terminal_failure_not_retried(self) -> None:
        service, repository, _transport, _processing, _mailbox = self._watch_service()
        service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-TERMINAL", "105"))
        terminal = replace(
            notification,
            status="terminal_failed",
            attempt_count=1,
            safe_error="Permanent notification failure.",
        )
        repository.update_notification(terminal)

        self.assertEqual(service.recover_pending_notifications(), [])

    def test_gmail_pubsub_recovery_batch_size_respected(self) -> None:
        service, _repository, _transport, _processing, _mailbox = self._watch_service()
        service.register_watch()
        first = service.receive_pubsub_notification(_pubsub_payload("PUB-BATCH-1", "105"))
        second = service.receive_pubsub_notification(_pubsub_payload("PUB-BATCH-2", "106"))

        recovered = service.recover_pending_notifications(limit=1)

        self.assertEqual(len(recovered), 1)
        self.assertIn(recovered[0].notification_id, {first.notification_id, second.notification_id})

    def test_gmail_watch_operational_status_is_safe(self) -> None:
        service, _repository, _transport, _processing, _mailbox = self._watch_service()
        state = service.register_watch()
        notification = service.receive_pubsub_notification(_pubsub_payload("PUB-STATUS", "105"))
        service.process_notification(notification.notification_id)

        status = service.operational_status()

        self.assertTrue(status["watch_registered"])
        self.assertEqual(status["watch_expiration"], state.expiration)
        self.assertEqual(status["processed_notification_count"], 1)
        self.assertNotIn("refresh_token", str(status))
        self.assertNotIn("access_token", str(status))

    def test_api_gmail_pubsub_status_endpoint_returns_safe_counts(self) -> None:
        app = create_app()
        install_test_auth(app)
        service, _repository, _transport, _processing, _mailbox = self._watch_service()
        service.register_watch()
        app.dependency_overrides[get_gmail_watch_service] = lambda: service
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get("/integrations/gmail/pubsub/status")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["data"]["watch_registered"])
        self.assertNotIn("token", response.text.lower())
        app.dependency_overrides.clear()

    def test_gmail_maintenance_recovery_loop_runs_once(self) -> None:
        class RuntimeService:
            def __init__(self) -> None:
                self.recovered_limits: list[int] = []

            def recover_pending_notifications(self, *, limit: int = 50, statuses=None):
                _ = statuses
                self.recovered_limits.append(limit)
                return [object()]

        runtime_service = RuntimeService()
        runtime = GmailMaintenanceRuntime(
            service_factory=lambda: runtime_service,
            config=GmailMaintenanceConfig(
                recovery_enabled=True,
                recovery_interval_seconds=60,
                recovery_batch_size=7,
                watch_auto_renew_enabled=False,
            ),
        )

        recovered = asyncio_run(runtime.run_recovery_once())

        self.assertEqual(recovered, 1)
        self.assertEqual(runtime_service.recovered_limits, [7])
        self.assertIsNotNone(runtime.last_recovery_run_at)

    def test_gmail_maintenance_watch_renewal_runs_once(self) -> None:
        class RuntimeService:
            def __init__(self) -> None:
                self.renewed = 0

            def renew_watch_if_needed(self):
                self.renewed += 1
                return object()

        runtime_service = RuntimeService()
        runtime = GmailMaintenanceRuntime(
            service_factory=lambda: runtime_service,
            config=GmailMaintenanceConfig(recovery_enabled=False, watch_auto_renew_enabled=True),
        )

        renewed = asyncio_run(runtime.run_watch_renewal_once())

        self.assertTrue(renewed)
        self.assertEqual(runtime_service.renewed, 1)

    def test_gmail_maintenance_config_validation(self) -> None:
        with patch.dict("os.environ", {"GMAIL_PUBSUB_RECOVERY_BATCH_SIZE": "0"}, clear=True):
            with self.assertRaises(GmailWatchConfigurationError):
                GmailMaintenanceRuntime.config_from_env()

    def test_gmail_maintenance_disabled_config_does_nothing(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "GMAIL_PUBSUB_RECOVERY_ENABLED": "false",
                "GMAIL_WATCH_AUTO_RENEW_ENABLED": "false",
            },
            clear=True,
        ):
            config = GmailMaintenanceRuntime.config_from_env()

        self.assertFalse(config.recovery_enabled)
        self.assertFalse(config.watch_auto_renew_enabled)

    def test_gmail_watch_account_isolation(self) -> None:
        service_a, repository, _transport_a, _processing_a, _mailbox_a = self._watch_service(
            account_identity="mailbox-a"
        )
        service_b, _repository, _transport_b, _processing_b, _mailbox_b = self._watch_service(
            account_identity="mailbox-b",
            repository=repository,
        )

        state_a = service_a.register_watch()
        state_b = service_b.register_watch()

        self.assertEqual(state_a.account_identity, "mailbox-a")
        self.assertEqual(state_b.account_identity, "mailbox-b")
        self.assertIsNotNone(repository.get_watch_state("mailbox-a"))
        self.assertIsNotNone(repository.get_watch_state("mailbox-b"))

    def test_api_gmail_pubsub_notification_endpoint_acknowledges_and_processes(self) -> None:
        app = create_app()
        service, repository, _transport, _processing, _mailbox = self._watch_service()
        service.register_watch()
        app.dependency_overrides[get_gmail_watch_service] = lambda: service
        app.dependency_overrides[get_gmail_pubsub_oidc_service] = lambda: GmailPubSubOIDCService(
            GmailPubSubOIDCConfig(
                audience="https://eva.example/webhook", service_account_email=None
            ),
            verifier=FakeOIDCVerifier(),
        )
        client = TestClient(app)
        client.headers["Authorization"] = "Bearer signed-token"

        response = client.post(
            "/integrations/gmail/pubsub/notifications",
            json=_pubsub_payload("PUB-API", "105"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["status"], "pending")
        self.assertEqual(repository.count_notifications(status="processed"), 1)
        app.dependency_overrides.clear()

    def test_gmail_inbox_processing_repository_recreation_and_history(self) -> None:
        service, _repositories, _mailbox = self._processing_service(
            {"MSG-PROC-1": _processing_supplier_message("MSG-PROC-1")}
        )
        run = service.process(GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"]))

        repository = SQLiteGmailInboxProcessingRepository(self.database)
        loaded = repository.get_run(run.processing_run_id)
        history = repository.list_messages_by_message_id("MSG-PROC-1")

        self.assertIsNotNone(loaded)
        self.assertEqual(history[0].message_id, "MSG-PROC-1")
        self.assertGreater(len(repository.list_stages_for_message(history[0].processing_message_id)), 0)

    def test_gmail_inbox_processing_rejects_invalid_requests_and_env(self) -> None:
        service, _repositories, _mailbox = self._processing_service({})

        with self.assertRaises(GmailInboxProcessingConfigurationError):
            service.process(GmailInboxProcessingRequest(message_ids=[]))
        with self.assertRaises(GmailInboxProcessingConfigurationError):
            service.process(GmailInboxProcessingRequest(message_ids=["A", "A"]))
        with patch.dict("os.environ", {"GMAIL_MAX_PROCESSING_MESSAGES": "0"}):
            with self.assertRaises(GmailInboxProcessingConfigurationError):
                GmailInboxProcessingService.config_from_env()

    def test_api_gmail_inbox_processing_endpoints(self) -> None:
        service, _repositories, _mailbox = self._processing_service(
            {
                "MSG-PROC-1": _processing_supplier_message("MSG-PROC-1"),
                "MSG-PROC-2": _processing_supplier_message("MSG-PROC-2", total="900"),
            }
        )
        repository = SQLiteGmailInboxProcessingRepository(self.database)
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_inbox_processing_service] = lambda: service
        app.dependency_overrides[get_gmail_inbox_processing_repository] = lambda: repository
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        created = client.post(
            "/integrations/gmail/inbox-processing-runs",
            json={"message_ids": ["MSG-PROC-1", "MSG-PROC-2"]},
        )
        self.assertEqual(created.status_code, 200)
        run_id = created.json()["data"]["processing_run_id"]
        self.assertIn(created.json()["data"]["processing_status"], ["completed", "completed_with_warnings"])
        self.assertEqual(
            client.get(f"/integrations/gmail/inbox-processing-runs/{run_id}").status_code,
            200,
        )
        listed = client.get("/integrations/gmail/inbox-processing-runs?limit=10&offset=0")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["data"]["pagination"]["total"], 1)
        history = client.get("/integrations/gmail/messages/MSG-PROC-1/processing-history")
        self.assertEqual(history.status_code, 200)
        self.assertGreaterEqual(len(history.json()["data"]["history"][0]["stages"]), 1)
        invalid = client.get("/integrations/gmail/inbox-processing-runs?processing_status=bad")
        self.assertEqual(invalid.status_code, 400)
        missing = client.get("/integrations/gmail/messages/MISSING/processing-history")
        self.assertEqual(missing.status_code, 404)
        app.dependency_overrides.clear()

    def test_gmail_inbox_processing_documentation_is_current(self) -> None:
        readme = Path("docs/technical_reference.md").read_text(encoding="utf-8")
        gmail_doc = Path("docs/gmail_oauth_integration.md").read_text(encoding="utf-8")

        self.assertIn("manual deterministic Gmail inbox processing", readme)
        self.assertIn("dry-run", gmail_doc)
        self.assertIn("Gmail Pub/Sub-triggered automatic processing", gmail_doc)
        self.assertNotIn("Gmail Pub/Sub push notifications are not implemented", gmail_doc)
        self.assertNotIn("does not implement Gmail Pub/Sub push notifications", readme)

    def test_api_inbox_endpoint_reports_missing_authorization(self) -> None:
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            FakeMailboxRepository(),
            token_transport=FakeRefreshTransport(),
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_mailbox_service] = lambda: service
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        response = client.get("/integrations/gmail/inbox")

        self.assertEqual(response.status_code, 400)
        self.assertIn("OAuth authorization is required", response.json()["detail"])
        app.dependency_overrides.clear()

    def test_tender_resolution_exact_reference(self) -> None:
        resolver = self._tender_resolver_with_tenders(["RFP-PROC"])

        result = resolver.resolve(tender_reference="RFP-PROC")

        self.assertEqual(result.status, TenderResolutionStatus.RESOLVED)
        self.assertEqual(result.tender_reference, "RFP-PROC")
        self.assertIn("explicit_tender_reference", result.evidence)

    def test_tender_resolution_unresolved_reference(self) -> None:
        resolver = self._tender_resolver_with_tenders(["RFP-OTHER"])

        result = resolver.resolve(tender_reference="RFP-MISSING")

        self.assertEqual(result.status, TenderResolutionStatus.UNRESOLVED)
        self.assertIsNone(result.tender_reference)
        self.assertTrue(result.warnings)

    def test_tender_resolution_ambiguous_reference(self) -> None:
        resolver = self._tender_resolver_with_tenders(["RFP-2026-A", "RFP-2026-B"])

        result = resolver.resolve(tender_reference="RFP-2026")

        self.assertEqual(result.status, TenderResolutionStatus.AMBIGUOUS)
        self.assertEqual(result.candidate_tender_references, ["RFP-2026-A", "RFP-2026-B"])

    def test_gmail_processing_links_response_to_resolved_tender_and_uses_matrix(self) -> None:
        evaluation_service = RecordingEvaluationService()
        resolver = self._tender_resolver_with_tenders(
            ["RFP-PROC"],
            matrix={
                "matrix_id": "matrix-rfp-proc",
                "matrix_version": "v7",
                "budget": 1200,
                "currency": "EUR",
                "maximum_delivery_days": 15,
                "minimum_warranty_months": 12,
            },
        )
        service, repositories, _mailbox = self._processing_service(
            {"MSG-PROC-1": _processing_supplier_message("MSG-PROC-1")},
            tender_resolution_service=resolver,
            evaluation_service=evaluation_service,
        )

        run = service.process(GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"]))

        response = repositories["responses"].list_responses(tender_reference="RFP-PROC")[0]
        evaluation = repositories["evaluations"].get_evaluation(run.message_results[0].evaluation_id)
        self.assertEqual(response.resolved_tender_reference, "RFP-PROC")
        self.assertEqual(response.tender_resolution_status, "resolved")
        self.assertFalse(response.requires_human_tender_assignment)
        self.assertEqual(evaluation.tender_reference, "RFP-PROC")
        self.assertEqual(evaluation.matrix_id, "matrix-rfp-proc")
        self.assertEqual(evaluation.matrix_version, "v7")
        self.assertEqual(len(evaluation_service.calls), 1)
        self.assertEqual(evaluation_service.calls[0][1]["matrix_id"], "matrix-rfp-proc")
        self.assertEqual(evaluation_service.calls[0][1]["matrix_version"], "v7")

    def test_gmail_processing_missing_matrix_blocks_evaluation_safely(self) -> None:
        evaluation_service = RecordingEvaluationService()
        resolver = self._tender_resolver_with_tenders(["RFP-PROC"])
        service, repositories, _mailbox = self._processing_service(
            {"MSG-PROC-1": _processing_supplier_message("MSG-PROC-1")},
            tender_resolution_service=resolver,
            evaluation_service=evaluation_service,
        )

        run = service.process(GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"]))

        self.assertIsNone(run.message_results[0].evaluation_id)
        self.assertIn("supplier_evaluation", run.message_results[0].skipped_stages)
        self.assertEqual(repositories["evaluations"].count_evaluations(), 0)
        self.assertIn("evaluation matrix is missing", " ".join(run.message_results[0].warnings))
        self.assertEqual(evaluation_service.calls, [])

    def test_gmail_processing_unresolved_tender_requires_manual_assignment(self) -> None:
        evaluation_service = RecordingEvaluationService()
        resolver = self._tender_resolver_with_tenders(["RFP-OTHER"])
        service, repositories, _mailbox = self._processing_service(
            {"MSG-PROC-1": _processing_supplier_message("MSG-PROC-1")},
            tender_resolution_service=resolver,
            evaluation_service=evaluation_service,
        )

        run = service.process(GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"]))

        response = repositories["responses"].get_response(run.message_results[0].response_id)
        self.assertEqual(response.tender_resolution_status, "unresolved")
        self.assertTrue(response.requires_human_tender_assignment)
        self.assertIsNone(run.message_results[0].evaluation_id)
        self.assertEqual(evaluation_service.calls, [])

    def test_manual_tender_assignment_preserves_evidence_and_is_idempotent(self) -> None:
        resolver = self._tender_resolver_with_tenders(["RFP-PROC"])
        service, repositories, _mailbox = self._processing_service(
            {"MSG-PROC-1": _processing_supplier_message("MSG-PROC-1")},
            tender_resolution_service=self._tender_resolver_with_tenders(["RFP-OTHER"]),
        )
        run = service.process(GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"]))
        response = repositories["responses"].get_response(run.message_results[0].response_id)

        assigned, resolution = resolver.assign_response(
            response,
            tender_reference="RFP-PROC",
            assigned_by="buyer",
            reason="Supplier confirmed the tender reference.",
        )
        persisted = repositories["responses"].save_response(assigned)
        persisted_again = repositories["responses"].save_response(assigned)

        self.assertEqual(resolution.status, TenderResolutionStatus.RESOLVED)
        self.assertEqual(persisted.resolved_tender_reference, "RFP-PROC")
        self.assertEqual(persisted_again.created_at, persisted.created_at)
        self.assertFalse(persisted.requires_human_tender_assignment)
        self.assertEqual(persisted.manual_assignment["assigned_by"], "buyer")

    def test_manual_tender_reassignment_preserves_assignment_history(self) -> None:
        resolver = self._tender_resolver_with_tenders(["RFP-FIRST", "RFP-SECOND"])
        service, repositories, _mailbox = self._processing_service(
            {
                "MSG-PROC-1": _processing_supplier_message(
                    "MSG-PROC-1",
                    tender_reference="RFP-MISSING",
                )
            },
            tender_resolution_service=resolver,
        )
        run = service.process(GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"]))
        response = repositories["responses"].get_response(run.message_results[0].response_id)

        first_assignment, _first_resolution = resolver.assign_response(
            response,
            tender_reference="RFP-FIRST",
            assigned_by="buyer-one",
            reason="Initial manual assignment.",
        )
        second_assignment, _second_resolution = resolver.assign_response(
            first_assignment,
            tender_reference="RFP-SECOND",
            assigned_by="buyer-two",
            reason="Supplier corrected the tender reference.",
        )

        history = second_assignment.manual_assignment["assignment_history"]
        self.assertEqual(second_assignment.resolved_tender_reference, "RFP-SECOND")
        self.assertEqual(second_assignment.manual_assignment["assigned_by"], "buyer-two")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["assigned_by"], "buyer-one")
        self.assertEqual(history[0]["previous_resolution_status"], "unresolved")
        self.assertEqual(
            second_assignment.manual_assignment["previous_resolved_tender_reference"],
            "RFP-FIRST",
        )

    def test_gmail_comparison_remains_same_tender_scoped(self) -> None:
        resolver_it = self._tender_resolver_with_tenders(
            ["RFP-PROC", "RFP-OTHER"],
            matrix={"matrix_id": "matrix-common", "matrix_version": "v1", "budget": 2000},
        )
        messages = {
            "MSG-PROC-1": _processing_supplier_message("MSG-PROC-1", total="1000"),
            "MSG-PROC-2": _processing_supplier_message("MSG-PROC-2", sender="Bravo <bravo@example.com>", total="900"),
            "MSG-OTHER": _processing_supplier_message("MSG-OTHER", tender_reference="RFP-OTHER", total="800"),
        }
        service, _repositories, _mailbox = self._processing_service(
            messages,
            tender_resolution_service=resolver_it,
        )

        run = service.process(GmailInboxProcessingRequest(message_ids=list(messages)))

        by_tender = {item.tender_reference: item for item in run.tender_results}
        self.assertIn("RFP-PROC", by_tender)
        self.assertIn("RFP-OTHER", by_tender)
        self.assertEqual(len(by_tender["RFP-PROC"].evaluation_ids), 2)
        self.assertEqual(len(by_tender["RFP-OTHER"].evaluation_ids), 1)
        self.assertNotIn(
            by_tender["RFP-OTHER"].evaluation_ids[0],
            by_tender["RFP-PROC"].evaluation_ids,
        )

    def test_api_tender_scoped_gmail_views_and_manual_assignment(self) -> None:
        resolver = self._tender_resolver_with_tenders(
            ["RFP-PROC"],
            matrix={"matrix_id": "matrix-api", "matrix_version": "v1", "budget": 2000},
        )
        service, repositories, _mailbox = self._processing_service(
            {"MSG-PROC-1": _processing_supplier_message("MSG-PROC-1")},
            tender_resolution_service=resolver,
        )
        run = service.process(GmailInboxProcessingRequest(message_ids=["MSG-PROC-1"]))
        response_id = run.message_results[0].response_id
        comparison_id = run.tender_results[0].comparison_id
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_gmail_supplier_response_repository] = lambda: repositories["responses"]
        app.dependency_overrides[get_gmail_supplier_evaluation_repository] = lambda: repositories["evaluations"]
        app.dependency_overrides[get_gmail_supplier_comparison_repository] = lambda: repositories["comparisons"]
        app.dependency_overrides[get_gmail_award_recommendation_repository] = lambda: repositories["recommendations"]
        app.dependency_overrides[get_tender_resolution_service] = lambda: resolver
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        responses = client.get("/tenders/RFP-PROC/gmail/supplier-responses")
        evaluations = client.get("/tenders/RFP-PROC/gmail/supplier-evaluations")
        comparison = client.get("/tenders/RFP-PROC/gmail/latest-comparison")
        recommendation = client.get("/tenders/RFP-PROC/gmail/recommendation")
        assigned = client.post(
            f"/integrations/gmail/supplier-responses/{response_id}/assign-tender",
            json={
                "tender_reference": "RFP-PROC",
                "assigned_by": "buyer",
                "reason": "Confirmed during supplier clarification.",
            },
        )

        self.assertEqual(responses.status_code, 200)
        self.assertEqual(responses.json()["data"]["pagination"]["total"], 1)
        self.assertEqual(evaluations.status_code, 200)
        self.assertEqual(evaluations.json()["data"]["pagination"]["total"], 1)
        self.assertEqual(comparison.status_code, 200)
        self.assertEqual(comparison.json()["data"]["comparison_id"], comparison_id)
        self.assertEqual(recommendation.status_code, 200)
        self.assertEqual(assigned.status_code, 200)
        self.assertEqual(
            assigned.json()["data"]["tender_resolution"]["status"],
            "resolved",
        )
        self.assertEqual(
            assigned.json()["data"]["response"]["manual_assignment"]["assigned_by"],
            "procurement.manager@example.test",
        )
        self.assertNotIn("buyer", assigned.text)
        app.dependency_overrides.clear()

    def _processing_service(
        self,
        messages: dict[str, GmailFullMessage],
        *,
        classifier: object | None = None,
        failing_full_messages: set[str] | None = None,
        failing_attachments: set[str] | None = None,
        account_identity: str = "gmail-default",
        pipeline_version: str = "v1",
        tender_resolution_service: TenderResolutionService | None = None,
        evaluation_service: object | None = None,
    ):
        mailbox = ProcessingMailboxService(
            messages,
            failing_full_messages=failing_full_messages,
            failing_attachments=failing_attachments,
        )
        repositories = {
            "responses": SQLiteGmailSupplierResponseRepository(self.database),
            "evaluations": SQLiteGmailSupplierEvaluationRepository(self.database),
            "comparisons": SQLiteGmailSupplierComparisonRepository(self.database),
            "recommendations": SQLiteGmailAwardRecommendationRepository(self.database),
            "processing": SQLiteGmailInboxProcessingRepository(self.database),
        }
        service = GmailInboxProcessingService(
            mailbox_service=mailbox,
            classifier=classifier or SupplierEmailClassifier(
                SupplierEmailClassifierConfig(
                    keywords=("offer", "proposal", "quotation", "rfp"),
                    supplier_domains=(),
                )
            ),
            document_extractor=EchoDocumentExtractor(),
            response_extractor=SupplierResponseExtractionService(),
            evaluation_service=evaluation_service or SupplierResponseEvaluationService(),
            comparison_service=SupplierComparisonService(),
            recommendation_service=AwardRecommendationService(),
            response_repository=repositories["responses"],
            evaluation_repository=repositories["evaluations"],
            comparison_repository=repositories["comparisons"],
            recommendation_repository=repositories["recommendations"],
            processing_repository=repositories["processing"],
            tender_resolution_service=tender_resolution_service,
            config=GmailInboxProcessingConfig(
                max_processing_messages=100,
                account_identity=account_identity,
                pipeline_version=pipeline_version,
            ),
        )
        return service, repositories, mailbox

    def _tender_resolver_with_tenders(
        self,
        tender_references: list[str],
        *,
        matrix: dict[str, object] | None = None,
    ) -> TenderResolutionService:
        repository = SQLiteSupplierPipelineRepository(self.database)
        start = repository.count_runs() + 1
        for index, tender_reference in enumerate(tender_references, start=1):
            numeric_id = start + index - 1
            run = SupplierPipelineRun(
                pipeline_run_id=f"PIPE-GMAIL-TENDER-{numeric_id}",
                email_count=0,
                procurement_email_count=0,
                detected_submission_count=0,
                ignored_email_count=0,
                supplier_count=0,
                best_supplier_name=None,
                best_supplier_email=None,
                tender_reference=tender_reference,
                ranking_snapshot=None,
                award_recommendation_snapshot=None,
                validation_requested=False,
                validation_id=None,
                status=SupplierPipelineRunStatus.COMPLETED,
                error_type=None,
                error_message=None,
                created_at=f"2026-08-07T00:00:{numeric_id:02d}+00:00",
                updated_at=f"2026-08-07T00:00:{numeric_id:02d}+00:00",
            )
            repository.save_run(run)
            repository.save_event(
                SupplierPipelineEvent(
                    event_id=f"PIPE-GMAIL-TENDER-{numeric_id}:event:1",
                    pipeline_run_id=run.pipeline_run_id,
                    event_type="generated_tender_saved",
                    created_at=run.created_at,
                    sequence=1,
                    payload={
                        "tender_reference": tender_reference,
                        "title": f"Tender {tender_reference}",
                        "evaluation_matrix": dict(matrix or {}),
                    },
                )
            )
        return TenderResolutionService(repository)

    def _watch_service(
        self,
        *,
        account_identity: str = "gmail-default",
        repository: SQLiteGmailWatchRepository | None = None,
        transport: FakeGmailWatchTransport | None = None,
        failing_full_messages: set[str] | None = None,
    ):
        messages = {
            "MSG-PROC-1": _processing_supplier_message(
                "MSG-PROC-1",
                sender="Alpha <alpha@example.com>",
                total="1000",
            ),
            "MSG-PROC-2": _processing_supplier_message(
                "MSG-PROC-2",
                sender="Bravo <bravo@example.com>",
                total="900",
            ),
        }
        processing_service, repositories, _mailbox = self._processing_service(
            messages,
            failing_full_messages=failing_full_messages,
            account_identity=account_identity,
        )
        mailbox = WatchMailboxService(
            messages,
            failing_full_messages=failing_full_messages,
        )
        processing_service.mailbox_service = mailbox
        watch_repository = repository or SQLiteGmailWatchRepository(self.database)
        watch_transport = transport or FakeGmailWatchTransport()
        service = GmailWatchService(
            mailbox_service=mailbox,
            processing_service=processing_service,
            repository=watch_repository,
            config=GmailWatchConfig(
                account_identity=account_identity,
                topic_name="projects/eva/topics/gmail",
                subscription_name="projects/eva/subscriptions/gmail-push",
                webhook_url="https://example.com/integrations/gmail/pubsub/notifications",
                label_ids=("INBOX",),
            ),
            transport=watch_transport,
        )
        return service, watch_repository, watch_transport, processing_service, mailbox

    def _save_refresh_token(self) -> None:
        self.token_repository.save_token(
            GmailOAuthToken(
                token_id="TOKEN-001",
                refresh_token="stored-refresh-token",
                scope=GMAIL_READONLY_SCOPE,
                token_type="Bearer",
                created_at="2026-08-06T00:00:00+00:00",
                updated_at="2026-08-06T00:00:00+00:00",
                metadata={},
            )
        )

    def _attachment_service(
        self,
        *,
        filename: str = "offer.pdf",
        mime_type: str = "application/pdf",
        content: bytes = b"attachment",
        attachment_id: str | None = "ATT-001",
        estimated_size: int | None = None,
        max_attachment_size_mb: int = 15,
        payload: dict[str, object] | None = None,
    ) -> tuple[GmailMailboxService, AttachmentMailboxRepository]:
        self._save_refresh_token()
        repository = AttachmentMailboxRepository(
            attachment_metadata=[
                GmailAttachmentMetadata(
                    attachment_id=attachment_id,
                    filename=filename,
                    mime_type=mime_type,
                    estimated_size=(
                        estimated_size
                        if estimated_size is not None
                        else len(content)
                    ),
                )
            ],
            attachment_payload=payload if payload is not None else {"data": _b64_bytes(content)},
        )
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            repository,
            token_transport=FakeRefreshTransport(),
            max_attachment_size_mb=max_attachment_size_mb,
        )
        return service, repository

    def _multi_attachment_service(
        self,
        *,
        attachments: list[tuple[str, str, str, bytes]],
        failing_attachment_ids: set[str] | None = None,
    ) -> tuple[GmailMailboxService, MultiAttachmentMailboxRepository]:
        self._save_refresh_token()
        repository = MultiAttachmentMailboxRepository(
            attachment_metadata=[
                GmailAttachmentMetadata(
                    attachment_id=attachment_id,
                    filename=filename,
                    mime_type=mime_type,
                    estimated_size=len(content),
                )
                for attachment_id, filename, mime_type, content in attachments
            ],
            payloads_by_attachment_id={
                attachment_id: {"data": _b64_bytes(content)}
                for attachment_id, _filename, _mime_type, content in attachments
            },
            failing_attachment_ids=failing_attachment_ids,
        )
        service = GmailMailboxService(
            self.credentials,
            self.token_repository,
            repository,
            token_transport=FakeRefreshTransport(),
        )
        return service, repository


def _b64(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode("utf-8")).decode("ascii").rstrip("=")


def _b64_bytes(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _gmail_message(payload: object) -> dict[str, object]:
    if isinstance(payload, dict):
        payload = {
            "headers": [
                {"name": "From", "value": "Supplier <supplier@example.com>"},
                {"name": "To", "value": "procurement@example.com"},
                {"name": "Cc", "value": "legal@example.com"},
                {"name": "Subject", "value": "Offre fournisseur"},
                {"name": "Date", "value": "Thu, 06 Aug 2026 12:00:00 +0000"},
            ],
            **payload,
        }
    return {
        "id": "MSG-001",
        "threadId": "THREAD-001",
        "internalDate": "1786017600000",
        "snippet": "Bonjour, voici notre offre.",
        "payload": payload,
        "labelIds": ["INBOX"],
    }


def _gmail_full_api_message(
    *,
    sender: str,
    subject: str,
    snippet: str,
    payload: dict[str, object],
) -> dict[str, object]:
    return {
        "id": "MSG-PIPELINE",
        "threadId": "THREAD-PIPELINE",
        "internalDate": "1786017600000",
        "snippet": snippet,
        "payload": {
            "headers": [
                {"name": "From", "value": sender},
                {"name": "To", "value": "procurement@example.com"},
                {"name": "Subject", "value": subject},
                {"name": "Date", "value": "Thu, 06 Aug 2026 12:00:00 +0000"},
            ],
            **payload,
        },
    }


def _full_message(
    *,
    sender: str,
    subject: str,
    snippet: str,
    attachments: list[dict[str, object]],
) -> GmailFullMessage:
    return GmailFullMessage(
        message_id="MSG-CLASSIFY",
        thread_id="THREAD-CLASSIFY",
        sender=sender,
        recipients=["procurement@example.com"],
        cc=[],
        subject=subject,
        received_date="2026-08-06T12:00:00+00:00",
        snippet=snippet,
        plain_text_body="",
        html_body="",
        attachments=[
            GmailAttachmentMetadata(
                attachment_id=(
                    str(item["attachment_id"])
                    if item.get("attachment_id") is not None
                    else None
                ),
                filename=str(item.get("filename", "")),
                mime_type=str(item.get("mime_type", "")),
                estimated_size=(
                    int(str(item["estimated_size"]))
                    if item.get("estimated_size") is not None
                    else None
                ),
            )
            for item in attachments
        ],
    )


def _download(
    *,
    filename: str,
    mime_type: str,
    content: bytes,
) -> GmailAttachmentDownload:
    return GmailAttachmentDownload(
        message_id="MSG-001",
        attachment_id="ATT-001",
        filename=filename,
        mime_type=mime_type,
        content=content,
        size_bytes=len(content),
    )


def _supplier_message(
    *,
    sender: str = "Supplier <sales@supplier.example>",
    subject: str = "Commercial Offer for RFP-2026",
    body: str = "Please find our quotation and technical proposal attached.",
) -> GmailFullMessage:
    return GmailFullMessage(
        message_id="MSG-SUPPLIER",
        thread_id="THREAD-SUPPLIER",
        sender=sender,
        recipients=["procurement@example.com"],
        cc=[],
        subject=subject,
        received_date="2026-08-06T12:00:00+00:00",
        snippet=body,
        plain_text_body=body,
        html_body="",
        attachments=[
            GmailAttachmentMetadata(
                attachment_id="ATT-001",
                filename="commercial_offer.txt",
                mime_type="text/plain",
                estimated_size=1024,
            )
        ],
    )


def _supplier_classification(message_id: str) -> GmailSupplierEmailClassification:
    return GmailSupplierEmailClassification(
        message_id=message_id,
        is_supplier_email=True,
        confidence=0.9,
        matched_rules=[
            "subject_keyword_match",
            "snippet_keyword_match",
            "attachment_keyword_match",
            "attachments_present",
        ],
        matched_keywords=["offer", "quotation", "proposal"],
    )


def _extracted_document(
    *,
    text: str,
    attachment_id: str = "ATT-001",
    filename: str = "commercial_offer.txt",
    mime_type: str = "text/plain",
    extraction_status: str = "completed",
) -> GmailDocumentExtractionResult:
    return GmailDocumentExtractionResult(
        message_id="MSG-SUPPLIER",
        attachment_id=attachment_id,
        filename=filename,
        mime_type=mime_type,
        detected_document_type="txt",
        extracted_text=text,
        warnings=[],
        extraction_status=extraction_status,
    )


def _fields_by_name(result):
    return {field.field: field for field in result.extracted_fields}


def _criteria_by_id(result):
    return {criterion.criterion_id: criterion for criterion in result.criterion_results}


def _supplier_response_from_text(
    text: str,
    *,
    message_id: str = "MSG-SUPPLIER",
    sender: str = "Supplier <sales@supplier.example>",
) -> object:
    message = _supplier_message(sender=sender)
    message = GmailFullMessage(
        message_id=message_id,
        thread_id=message.thread_id,
        sender=message.sender,
        recipients=message.recipients,
        cc=message.cc,
        subject=message.subject,
        received_date=message.received_date,
        snippet=message.snippet,
        plain_text_body=message.plain_text_body,
        html_body=message.html_body,
        attachments=message.attachments,
    )
    return SupplierResponseExtractionService().build_response(
        message,
        _supplier_classification(message.message_id),
        [_extracted_document(text=text)],
    )


def _gmail_evaluation(
    *,
    text: str,
    message_id: str,
    sender: str,
    parameters: dict | None = None,
):
    response = _supplier_response_from_text(text, message_id=message_id, sender=sender)
    return SupplierResponseEvaluationService().evaluate(response, parameters or {})


def _comparison_evaluations(*, include_warranty: bool = True):
    warranty_line = "\nWarranty: 24 months" if include_warranty else ""
    shared_terms = "\nQuotation reference: QUO-COMP\nPayment terms: 30 days\nOffer validity: 60 days"
    alpha = _gmail_evaluation(
        text=(
            "Tender reference: RFP-COMP\n"
            "Total: 1000 EUR\n"
            f"Currency: EUR{warranty_line}{shared_terms}"
        ),
        message_id="MSG-COMP-REC-1",
        sender="Alpha <alpha@example.com>",
        parameters={"currency": "EUR", "budget": 1500},
    )
    bravo = _gmail_evaluation(
        text=(
            "Tender reference: RFP-COMP\n"
            "Total: 900 EUR\n"
            f"Currency: EUR{warranty_line}{shared_terms}"
        ),
        message_id="MSG-COMP-REC-2",
        sender="Bravo <bravo@example.com>",
        parameters={"currency": "EUR", "budget": 1500},
    )
    return [alpha, bravo]


def _summary_from_message(message: GmailFullMessage) -> GmailMessageSummary:
    return GmailMessageSummary(
        message_id=message.message_id,
        thread_id=message.thread_id,
        sender=message.sender,
        subject=message.subject,
        received_date=message.received_date,
        snippet=message.snippet,
    )


def _history_pages() -> dict[str, dict[str, object]]:
    return {
        "": {
            "historyId": "105",
            "history": [{"messagesAdded": [{"message": {"id": "MSG-PROC-1"}}]}],
            "nextPageToken": "P2",
        },
        "P2": {
            "historyId": "107",
            "history": [{"messagesAdded": [{"message": {"id": "MSG-PROC-2"}}]}],
        },
    }


def _pubsub_payload(
    message_id: str,
    history_id: str,
    *,
    email_address: str = "procurement@example.com",
    subscription: str = "projects/eva/subscriptions/gmail-push",
) -> dict[str, object]:
    data = base64.urlsafe_b64encode(
        json_bytes(
            {
                "emailAddress": email_address,
                "historyId": history_id,
            }
        )
    ).decode("ascii").rstrip("=")
    return {
        "message": {
            "messageId": message_id,
            "data": data,
            "publishTime": "2026-08-10T12:00:00Z",
        },
        "subscription": subscription,
    }


def json_bytes(payload: dict[str, object]) -> bytes:
    import json

    return json.dumps(payload, sort_keys=True).encode("utf-8")


def _processing_supplier_message(
    message_id: str,
    *,
    sender: str = "Supplier <sales@supplier.example>",
    total: str = "1000",
    tender_reference: str = "RFP-PROC",
    attachment_id: str | None = None,
) -> GmailFullMessage:
    attachments = []
    if attachment_id is not None:
        attachments.append(
            GmailAttachmentMetadata(
                attachment_id=attachment_id,
                filename="technical_offer.txt",
                mime_type="text/plain",
                estimated_size=128,
            )
        )
    return GmailFullMessage(
        message_id=message_id,
        thread_id=f"THREAD-{message_id}",
        sender=sender,
        recipients=["procurement@example.com"],
        cc=[],
        subject=f"Commercial Offer for {tender_reference}",
        received_date="2026-08-07T10:00:00+00:00",
        snippet="Please find our quotation and technical proposal attached.",
        plain_text_body=(
            f"Tender reference: {tender_reference}\n"
            f"Total: {total} EUR\n"
            "Currency: EUR\n"
            "Quotation reference: QUO-PROC\n"
            "Delivery time: 10 days\n"
            "Warranty: 24 months\n"
            "Payment terms: 30 days\n"
            "Offer validity: 60 days"
        ),
        html_body="",
        attachments=attachments,
    )


def _processing_newsletter_message(message_id: str) -> GmailFullMessage:
    return GmailFullMessage(
        message_id=message_id,
        thread_id=f"THREAD-{message_id}",
        sender="Newsletter <news@example.com>",
        recipients=["user@example.com"],
        cc=[],
        subject="Weekly product updates",
        received_date="2026-08-07T10:00:00+00:00",
        snippet="Articles and community news.",
        plain_text_body="This newsletter is unrelated to procurement.",
        html_body="",
        attachments=[],
    )


def _replace_ranked_supplier(comparison, ranked: GmailRankedSupplier):
    return replace(
        comparison,
        ranked_suppliers=[
            ranked if item.evaluation_id == ranked.evaluation_id else item
            for item in comparison.ranked_suppliers
        ],
        winner=ranked if ranked.rank == 1 else comparison.winner,
    )


def _criterion_results_with_raw(evaluation, criterion_id: str, raw_value):
    return [
        replace(criterion, raw_value=raw_value)
        if criterion.criterion_id == criterion_id or criterion.evidence_field == criterion_id
        else criterion
        for criterion in evaluation.criterion_results
    ]


def _text_pdf_bytes() -> bytes:
    return b"""%PDF-1.4
1 0 obj
<< /Type /Catalog /Pages 2 0 R >>
endobj
2 0 obj
<< /Type /Pages /Kids [3 0 R] /Count 1 >>
endobj
3 0 obj
<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>
endobj
4 0 obj
<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>
endobj
5 0 obj
<< /Length 44 >>
stream
BT /F1 12 Tf 72 720 Td (Hello PDF text) Tj ET
endstream
endobj
xref
0 6
0000000000 65535 f
0000000009 00000 n
0000000058 00000 n
0000000115 00000 n
0000000241 00000 n
0000000311 00000 n
trailer
<< /Root 1 0 R /Size 6 >>
startxref
405
%%EOF
"""


def _image_only_pdf_bytes() -> bytes:
    return b"""%PDF-1.4
1 0 obj
<< /Type /Catalog /Pages 2 0 R >>
endobj
2 0 obj
<< /Type /Pages /Kids [3 0 R] /Count 1 >>
endobj
3 0 obj
<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>
endobj
xref
0 4
0000000000 65535 f
0000000009 00000 n
0000000058 00000 n
0000000115 00000 n
trailer
<< /Root 1 0 R /Size 4 >>
startxref
190
%%EOF
"""


def _docx_bytes(
    *,
    paragraphs: list[str],
    table_rows: list[list[str]] | None = None,
) -> bytes:
    document = Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    if table_rows:
        table = document.add_table(rows=len(table_rows), cols=len(table_rows[0]))
        for row_index, row in enumerate(table_rows):
            for column_index, value in enumerate(row):
                table.rows[row_index].cells[column_index].text = value
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _xlsx_bytes(*, with_formula: bool = False) -> bytes:
    workbook = Workbook()
    first = workbook.active
    first.title = "Technical"
    first.append(["Requirement", "Compliant"])
    first.append(["Encryption", "Yes"])
    if with_formula:
        first["C1"] = "=1+1"
    second = workbook.create_sheet("Commercial")
    second.append(["Price", 1200])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _suspicious_zip_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"x" * (2 * 1024 * 1024))
    return buffer.getvalue()


class _FakePdfPage:
    def __init__(self, text: str) -> None:
        self.text = text
        self.extract_calls = 0

    def extract_text(self) -> str:
        self.extract_calls += 1
        return self.text


class _FakePdfReader:
    def __init__(self, pages: list[str] | list[_FakePdfPage]) -> None:
        self.is_encrypted = False
        self.pages = [
            page if isinstance(page, _FakePdfPage) else _FakePdfPage(page)
            for page in pages
        ]


class _FakeWorksheet:
    def __init__(self, *, raise_on_iter: bool) -> None:
        self.raise_on_iter = raise_on_iter

    def iter_rows(self, values_only: bool = True):
        if self.raise_on_iter:
            raise OSError("worksheet read failed")
        return iter([("Header", "Value"), ("Row", "Cell")])


class _FakeWorkbook:
    def __init__(self, *, raise_on_iter: bool) -> None:
        self.sheetnames = ["Sheet1"]
        self.closed = False
        self.worksheet = _FakeWorksheet(raise_on_iter=raise_on_iter)

    def __getitem__(self, sheet_name: str) -> _FakeWorksheet:
        return self.worksheet

    def close(self) -> None:
        self.closed = True


if __name__ == "__main__":
    unittest.main()
