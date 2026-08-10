import tempfile
import unittest
from urllib.parse import quote

from fastapi.testclient import TestClient

from src.api.main import create_app
from src.api.routes import get_microsoft_graph_webhook_service
from src.integrations.microsoft365 import (
    GraphNotificationProcessingStatus,
    MicrosoftGraphSupplierEmailClient,
    MicrosoftGraphWebhookError,
    MicrosoftGraphWebhookService,
)
from src.persistence import EVADatabase, SQLiteMicrosoftGraphNotificationRepository


class MicrosoftGraphWebhookTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.database = EVADatabase(f"{self.tmp.name}/eva.db")
        self.repository = SQLiteMicrosoftGraphNotificationRepository(self.database)
        self.service = MicrosoftGraphWebhookService(
            self.repository,
            expected_client_state="expected-state",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_validation_token_returns_plain_text(self) -> None:
        app = create_app()
        app.dependency_overrides[get_microsoft_graph_webhook_service] = lambda: self.service
        client = TestClient(app)

        response = client.post(
            f"/integrations/microsoft365/graph/notifications?validationToken={quote('token value/with spaces')}"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, "token value/with spaces")
        self.assertTrue(response.headers["content-type"].startswith("text/plain"))
        app.dependency_overrides.clear()

    def test_successful_notification_receipt_is_persisted(self) -> None:
        result = self.service.process_payload(_payload())

        self.assertEqual(result.accepted_count, 1)
        records = self.repository.list()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].subscription_id, "SUB-001")
        self.assertEqual(records[0].resource, "users/procurement/messages/MSG-001")
        self.assertEqual(records[0].change_type, "created")
        self.assertEqual(records[0].message_resource_id, "MSG-001")
        self.assertEqual(records[0].status, GraphNotificationProcessingStatus.RECEIVED)

    def test_duplicate_notification_is_acknowledged_without_duplicate_row(self) -> None:
        first = self.service.process_payload(_payload())
        second = self.service.process_payload(_payload())

        self.assertEqual(first.accepted_count, 1)
        self.assertEqual(second.accepted_count, 0)
        self.assertEqual(second.duplicate_count, 1)
        self.assertEqual(len(self.repository.list()), 1)

    def test_invalid_client_state_is_rejected_and_persisted(self) -> None:
        app = create_app()
        app.dependency_overrides[get_microsoft_graph_webhook_service] = lambda: self.service
        client = TestClient(app)

        response = client.post(
            "/integrations/microsoft365/graph/notifications",
            json=_payload(client_state="wrong-state"),
        )

        self.assertEqual(response.status_code, 403)
        records = self.repository.list()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].status, GraphNotificationProcessingStatus.REJECTED)
        self.assertEqual(records[0].error_message, "Invalid Microsoft Graph clientState.")
        app.dependency_overrides.clear()

    def test_malformed_payload_returns_400(self) -> None:
        app = create_app()
        app.dependency_overrides[get_microsoft_graph_webhook_service] = lambda: self.service
        client = TestClient(app)

        response = client.post(
            "/integrations/microsoft365/graph/notifications",
            json={"not_value": []},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.repository.list(), [])
        app.dependency_overrides.clear()

    def test_malformed_notification_item_raises_safely(self) -> None:
        with self.assertRaises(MicrosoftGraphWebhookError):
            self.service.process_payload({"value": [{"subscriptionId": "SUB-001"}]})

    def test_api_acknowledges_duplicate_notifications_quickly(self) -> None:
        app = create_app()
        app.dependency_overrides[get_microsoft_graph_webhook_service] = lambda: self.service
        client = TestClient(app)

        first = client.post("/integrations/microsoft365/graph/notifications", json=_payload())
        second = client.post("/integrations/microsoft365/graph/notifications", json=_payload())

        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
        self.assertEqual(second.json()["data"]["duplicate_count"], 1)
        self.assertEqual(len(self.repository.list()), 1)
        app.dependency_overrides.clear()

    def test_client_skeleton_does_not_require_real_credentials(self) -> None:
        client = MicrosoftGraphSupplierEmailClient.from_env()

        self.assertFalse(client.is_configured_for_subscriptions())
        with self.assertRaises(NotImplementedError):
            client.retrieve_message("MSG-001")


def _payload(client_state: str = "expected-state") -> dict[str, object]:
    return {
        "value": [
            {
                "subscriptionId": "SUB-001",
                "clientState": client_state,
                "changeType": "created",
                "resource": "users/procurement/messages/MSG-001",
                "tenantId": "TENANT-001",
                "resourceData": {
                    "id": "MSG-001",
                    "@odata.type": "#Microsoft.Graph.Message",
                },
            }
        ]
    }


if __name__ == "__main__":
    unittest.main()
