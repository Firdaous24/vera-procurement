import base64
import tempfile
import unittest

from fastapi.testclient import TestClient

from src.api.main import create_app
from src.api.routes import (
    get_external_audit_service,
    get_incoming_mail_sync_service,
    get_microsoft365_configuration_service,
    get_microsoft365_scheduler_service,
    get_outlook_email_service,
    get_sharepoint_document_service,
    get_teams_notification_service,
)
from src.auth import EVAAuthService
from src.auth.dependencies import get_auth_service
from src.integrations.microsoft365 import (
    ExternalAuditService,
    GraphCredentials,
    GraphRequest,
    GraphResponse,
    Microsoft365Configuration,
    Microsoft365ConfigurationService,
    Microsoft365SchedulerService,
    MicrosoftGraphAuthService,
    MicrosoftGraphClient,
    OutlookEmailService,
    ProcurementEmailClassification,
    ProcurementEmailRequest,
    ScheduledJob,
    SharePointDocumentService,
    SharePointUploadRequest,
    SQLiteExternalAuditRepository,
    SQLiteMicrosoft365ConfigurationRepository,
    TeamsNotificationRequest,
    TeamsNotificationService,
    classify_procurement_email,
    detect_tender_reference,
)
from src.integrations.microsoft365.outlook import IncomingMailSyncService
from src.persistence import EVADatabase


AUTH_HEADERS = {
    "X-EVA-User-Id": "admin-1",
    "X-EVA-User-Email": "admin@example.test",
    "X-EVA-Username": "admin",
    "X-EVA-Roles": "admin",
}


class FakeOAuthTransport:
    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []

    def post_form(self, url: str, form: dict[str, str], timeout_seconds: int):
        self.calls.append(form)
        return {
            "access_token": f"token-{len(self.calls)}",
            "token_type": "Bearer",
            "expires_in": 3600,
            "scope": form.get("scope", ""),
        }


class FakeGraphTransport:
    def __init__(self, responses: list[GraphResponse] | None = None) -> None:
        self.responses = responses or [GraphResponse(status_code=202, data={})]
        self.requests: list[dict[str, object]] = []

    def send(
        self,
        *,
        method: str,
        url: str,
        headers: dict[str, str],
        json_body,
        binary_body,
        timeout_seconds: int,
    ) -> GraphResponse:
        self.requests.append(
            {
                "method": method,
                "url": url,
                "headers": headers,
                "json_body": json_body,
                "binary_body": binary_body,
            }
        )
        if len(self.responses) > 1:
            return self.responses.pop(0)
        return self.responses[0]


class Microsoft365IntegrationTests(unittest.TestCase):
    def test_oauth_client_credentials_token_is_cached(self) -> None:
        transport = FakeOAuthTransport()
        auth = MicrosoftGraphAuthService(
            GraphCredentials("tenant", "client", "secret"),
            transport=transport,
        )

        first = auth.get_access_token()
        second = auth.get_access_token()

        self.assertEqual(first.access_token, "token-1")
        self.assertEqual(second.access_token, "token-1")
        self.assertEqual(len(transport.calls), 1)

    def test_graph_client_retries_rate_limit(self) -> None:
        auth = MicrosoftGraphAuthService(
            GraphCredentials("tenant", "client", "secret"),
            transport=FakeOAuthTransport(),
        )
        transport = FakeGraphTransport(
            [
                GraphResponse(status_code=429, headers={"Retry-After": "0"}),
                GraphResponse(status_code=200, data={"ok": True}),
            ]
        )
        client = MicrosoftGraphClient(auth, transport=transport, retry_backoff_seconds=0)

        response = client.request(GraphRequest(method="GET", path="/me"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(transport.requests), 2)

    def test_outlook_send_email_creates_graph_payload_and_audit(self) -> None:
        audit = ExternalAuditService()
        client = _graph_client(GraphResponse(status_code=202, data={}))
        service = OutlookEmailService(client, audit_service=audit)

        result = service.send_procurement_email(
            ProcurementEmailRequest(
                to=("supplier@example.com",),
                subject="Invitation RFP-2026-IT",
                html_body="<p>Hello</p>",
                tender_reference="RFP-2026-IT",
            )
        )

        self.assertEqual(result.graph_status_code, 202)
        self.assertEqual(audit.events[0].event_type.value, "email_sent")

    def test_incoming_mail_classification(self) -> None:
        self.assertEqual(detect_tender_reference("Question about RFP-2026-IT"), "RFP-2026-IT")
        self.assertEqual(
            classify_procurement_email("Revised quotation RFP-2026-IT", "updated offer attached"),
            ProcurementEmailClassification.UPDATED_QUOTATION,
        )

    def test_inbox_polling_detects_procurement_messages(self) -> None:
        client = _graph_client(
            GraphResponse(
                status_code=200,
                data={
                    "value": [
                        {
                            "id": "m1",
                            "subject": "Proposal RFP-2026-IT",
                            "from": {"emailAddress": {"address": "supplier@example.com"}},
                            "bodyPreview": "Please find our technical response attached.",
                            "receivedDateTime": "2026-07-30T00:00:00Z",
                            "hasAttachments": True,
                        },
                        {
                            "id": "m2",
                            "subject": "Lunch",
                            "from": {"emailAddress": {"address": "person@example.com"}},
                            "bodyPreview": "Hello",
                            "hasAttachments": False,
                        },
                    ]
                },
            )
        )
        service = IncomingMailSyncService(client)

        result = service.poll_inbox(top=10)

        self.assertEqual(result.scanned_count, 2)
        self.assertEqual(result.procurement_count, 1)
        self.assertEqual(result.messages[0].classification, ProcurementEmailClassification.SUPPLIER_RESPONSE)

    def test_sharepoint_upload_and_teams_notification_are_audited(self) -> None:
        audit = ExternalAuditService()
        upload_client = _graph_client(
            GraphResponse(status_code=201, data={"id": "drive-item", "webUrl": "https://sharepoint/file", "eTag": "v1"})
        )
        upload = SharePointDocumentService(upload_client, audit_service=audit).upload_document(
            SharePointUploadRequest(
                drive_id="drive",
                folder_path="Tenders/RFP-2026-IT",
                filename="spec.pdf",
                content_bytes=b"pdf",
                content_type="application/pdf",
                tender_reference="RFP-2026-IT",
            )
        )
        teams_client = _graph_client(GraphResponse(status_code=201, data={"id": "message"}))
        TeamsNotificationService(teams_client, audit_service=audit).send_notification(
            TeamsNotificationRequest(
                team_id="team",
                channel_id="channel",
                title="Review required",
                message="Please review the specification.",
                tender_reference="RFP-2026-IT",
            )
        )

        self.assertEqual(upload.drive_item_id, "drive-item")
        self.assertEqual([event.event_type.value for event in audit.events], ["file_uploaded", "teams_notification_sent"])

    def test_configuration_and_audit_persist_after_repository_recreation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            database = EVADatabase(f"{tmp}/eva.db")
            config_repo = SQLiteMicrosoft365ConfigurationRepository(database)
            audit_repo = SQLiteExternalAuditRepository(database)
            config_service = Microsoft365ConfigurationService(
                config_repo,
                audit_service=ExternalAuditService(audit_repo),
            )

            config_service.save_configuration(
                Microsoft365Configuration(
                    config_id="default",
                    tenant_id="tenant",
                    client_id="client",
                    default_sender="procurement@example.com",
                )
            )
            recreated = Microsoft365ConfigurationService(
                SQLiteMicrosoft365ConfigurationRepository(EVADatabase(f"{tmp}/eva.db"))
            )
            audit = ExternalAuditService(SQLiteExternalAuditRepository(EVADatabase(f"{tmp}/eva.db")))

            self.assertEqual(recreated.get_configuration().default_sender, "procurement@example.com")
            self.assertEqual(audit.list_events()[0].event_type.value, "config_updated")

    def test_scheduler_audits_enabled_jobs(self) -> None:
        audit = ExternalAuditService()
        scheduler = Microsoft365SchedulerService(audit_service=audit)
        scheduler.register_job(ScheduledJob("sla", "sla_monitoring", "*/15 * * * *"))
        scheduler.register_job(ScheduledJob("disabled", "reminders", "0 * * * *", enabled=False))

        result = scheduler.run_due_jobs()

        self.assertEqual(result.executed_jobs, ("sla",))
        self.assertEqual(result.skipped_jobs, ("disabled",))
        self.assertEqual(audit.events[0].event_type.value, "scheduler_execution")


class Microsoft365APITests(unittest.TestCase):
    def test_configuration_and_mock_action_endpoints(self) -> None:
        app = create_app()
        app.dependency_overrides[get_auth_service] = lambda: EVAAuthService(
            dev_header_auth_enabled=True
        )
        audit = ExternalAuditService()
        config_service = Microsoft365ConfigurationService(audit_service=audit)
        app.dependency_overrides[get_microsoft365_configuration_service] = lambda: config_service
        app.dependency_overrides[get_external_audit_service] = lambda: audit
        app.dependency_overrides[get_outlook_email_service] = lambda: OutlookEmailService(
            _graph_client(GraphResponse(status_code=202, data={})),
            audit_service=audit,
        )
        app.dependency_overrides[get_sharepoint_document_service] = lambda: SharePointDocumentService(
            _graph_client(GraphResponse(status_code=201, data={"id": "doc", "webUrl": "https://sharepoint/doc"})),
            audit_service=audit,
        )
        app.dependency_overrides[get_teams_notification_service] = lambda: TeamsNotificationService(
            _graph_client(GraphResponse(status_code=201, data={"id": "msg"})),
            audit_service=audit,
        )
        app.dependency_overrides[get_incoming_mail_sync_service] = lambda: IncomingMailSyncService(
            _graph_client(GraphResponse(status_code=200, data={"value": []})),
            audit_service=audit,
        )
        scheduler = Microsoft365SchedulerService(audit_service=audit)
        app.dependency_overrides[get_microsoft365_scheduler_service] = lambda: scheduler
        client = TestClient(app)
        client.headers.update(AUTH_HEADERS)

        config = client.post(
            "/integrations/microsoft365/configuration",
            json={"tenant_id": "tenant", "client_id": "client"},
        )
        email = client.post(
            "/integrations/microsoft365/outlook/send-email",
            json={
                "to": ["supplier@example.com"],
                "subject": "Invitation",
                "html_body": "<p>Hello</p>",
                "tender_reference": "RFP-2026-IT",
            },
        )
        upload = client.post(
            "/integrations/microsoft365/sharepoint/upload",
            json={
                "drive_id": "drive",
                "folder_path": "Tenders",
                "filename": "spec.pdf",
                "content_base64": base64.b64encode(b"pdf").decode("ascii"),
                "content_type": "application/pdf",
                "tender_reference": "RFP-2026-IT",
            },
        )
        teams = client.post(
            "/integrations/microsoft365/teams/notify",
            json={
                "team_id": "team",
                "channel_id": "channel",
                "title": "Review",
                "message": "Please review.",
                "tender_reference": "RFP-2026-IT",
            },
        )
        sync = client.post("/integrations/microsoft365/outlook/sync-inbox", json={"top": 5})
        job = client.post(
            "/integrations/microsoft365/scheduler/jobs",
            json={"job_id": "sla", "job_type": "sla_monitoring", "schedule": "*/15 * * * *"},
        )
        run = client.post("/integrations/microsoft365/scheduler/run")
        audit_response = client.get("/integrations/microsoft365/audit")

        self.assertEqual(config.status_code, 200)
        self.assertEqual(email.json()["data"]["email"]["graph_status_code"], 202)
        self.assertEqual(upload.json()["data"]["upload"]["drive_item_id"], "doc")
        self.assertEqual(teams.status_code, 200)
        self.assertEqual(sync.json()["data"]["sync_result"]["scanned_count"], 0)
        self.assertEqual(job.status_code, 200)
        self.assertEqual(run.json()["data"]["scheduler"]["executed_jobs"], ["sla"])
        self.assertGreaterEqual(len(audit_response.json()["data"]["events"]), 4)
        app.dependency_overrides.clear()


def _graph_client(response: GraphResponse) -> MicrosoftGraphClient:
    return MicrosoftGraphClient(
        MicrosoftGraphAuthService(
            GraphCredentials("tenant", "client", "secret"),
            transport=FakeOAuthTransport(),
        ),
        transport=FakeGraphTransport([response]),
        retry_backoff_seconds=0,
    )


if __name__ == "__main__":
    unittest.main()
