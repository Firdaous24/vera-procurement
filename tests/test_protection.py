"""Secrets at rest, hostile requests, and offers of somebody else's tender."""

from __future__ import annotations

import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api.main import create_app
from src.api.protection import MAX_PUBLIC_BODY_BYTES
from src.api.dependencies import get_central_eva_orchestrator, get_tender_facts_repository
from src.integrations.gmail import GmailOAuthToken
from src.integrations.microsoft365.outlook import IncomingMailSyncService
from src.persistence import EVADatabase, SQLiteGmailOAuthTokenRepository
from src.persistence.secret_box import KEY_FILE_NAME, PREFIX
from src.prompts.templates import UNTRUSTED_TEXT_RULE
from src.tender.facts import TenderFacts
from tests.auth_helpers import HEADER, install_test_auth


def _token(value: str = "very-secret-token") -> GmailOAuthToken:
    return GmailOAuthToken(
        token_id="T1",
        refresh_token=value,
        scope="s",
        token_type="Bearer",
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T00:00:00+00:00",
        metadata={},
    )


class StoredTokenTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.database = EVADatabase(self.folder / "eva.db")
        self.tokens = SQLiteGmailOAuthTokenRepository(self.database)

    def stored(self) -> str:
        with closing(self.database.connect()) as connection:
            return connection.execute("SELECT refresh_token FROM gmail_oauth_tokens").fetchone()[0]

    def in_files(self, text: bytes) -> bool:
        return any(text in file.read_bytes() for file in self.folder.glob("eva.db*"))

    def test_a_new_token_is_unreadable_in_the_database(self) -> None:
        self.tokens.save_token(_token())
        self.assertTrue(self.stored().startswith(PREFIX))
        self.assertFalse(self.in_files(b"very-secret-token"))
        self.assertEqual(self.tokens.get_latest_token().refresh_token, "very-secret-token")

    def test_an_old_token_is_encrypted_once_and_still_works(self) -> None:
        with closing(self.database.connect()) as connection:
            connection.execute(
                "INSERT INTO gmail_oauth_tokens VALUES ('T1','very-secret-token','s','Bearer','a','a','{}')"
            )
            connection.commit()
        self.assertEqual(self.tokens.get_latest_token().refresh_token, "very-secret-token")
        self.assertEqual(self.tokens.encrypt_stored_tokens(), 1)
        self.assertEqual(self.tokens.encrypt_stored_tokens(), 0)
        self.assertFalse(self.in_files(b"very-secret-token"))
        self.assertEqual(self.tokens.get_latest_token().refresh_token, "very-secret-token")

    def test_a_lost_key_asks_to_connect_again_without_deleting_anything(self) -> None:
        self.tokens.save_token(_token())
        (self.folder / KEY_FILE_NAME).unlink()
        with self.assertLogs("src.persistence.gmail_oauth_repository", "ERROR"):
            self.assertIsNone(self.tokens.get_latest_token())
        self.assertTrue(self.stored().startswith(PREFIX))

    def test_the_key_can_come_from_the_environment(self) -> None:
        with patch.dict(os.environ, {"EVA_SECRET_KEY": "a long random text"}):
            self.tokens.save_token(_token())
            self.assertEqual(self.tokens.get_latest_token().refresh_token, "very-secret-token")
        self.assertFalse((self.folder / KEY_FILE_NAME).exists())


class RequestProtectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        install_test_auth(self.app)
        self.client = TestClient(self.app)

    def test_large_bodies_are_refused_before_signing_in(self) -> None:
        body = b"x" * (MAX_PUBLIC_BODY_BYTES + 1)
        for path in ("/auth/login", "/integrations/microsoft365/graph/notifications"):
            self.assertEqual(self.client.post(path, content=body).status_code, 413)

            def pieces():
                # Sent without announcing its length.
                for _index in range(5):
                    yield b"x" * (MAX_PUBLIC_BODY_BYTES // 4)

            self.assertEqual(self.client.post(path, content=pieces()).status_code, 413)

    def test_every_answer_carries_the_security_headers(self) -> None:
        for path in ("/health", "/tenders", "/unknown"):
            headers = self.client.get(path).headers
            self.assertEqual(headers["x-content-type-options"], "nosniff")
            self.assertEqual(headers["x-frame-options"], "DENY")

    def test_the_mail_subscription_needs_its_own_secret(self) -> None:
        class Graph:
            sent = None

            def request(self, request):
                self.sent = request.json_body
                return type("Reply", (), {"data": {}})()

        graph = Graph()
        service = IncomingMailSyncService(graph)
        wanted = {"notification_url": "https://x.test", "expiration_datetime": "2026-01-01"}
        for value in ("", "change_me"):
            with patch.dict(os.environ, {"MICROSOFT_GRAPH_CLIENT_STATE": value}):
                with self.assertRaises(ValueError):
                    service.create_subscription(**wanted)
        self.assertIsNone(graph.sent)
        with patch.dict(os.environ, {"MICROSOFT_GRAPH_CLIENT_STATE": "random-value"}):
            service.create_subscription(**wanted)
        self.assertEqual(graph.sent["clientState"], "random-value")


class OffersOfOthersTests(unittest.TestCase):
    """The rights of the person come from the server, whatever the request says."""

    def setUp(self) -> None:
        app = create_app()
        install_test_auth(app)
        owner = self.owner = {"id": "somebody-else"}

        class Facts:
            def load(self, reference):
                return {reference: TenderFacts(reference, owner_user_id=owner["id"])}

        app.dependency_overrides[get_tender_facts_repository] = Facts
        app.dependency_overrides[get_central_eva_orchestrator] = lambda: None
        self.client = TestClient(app, headers={HEADER: "buyer"})

    def send_offer(self):
        return self.client.post(
            "/supplier/pipeline",
            json={
                "emails": [
                    {
                        "message_id": "M1",
                        "sender": "Atlas <ventes@atlas.test>",
                        "subject": "Technical and financial offer for RFP-2026-IT",
                        "body": "Our total proposed price is 1000 MAD.",
                        "attachments": [{"filename": "Technical_Offer_RFP-2026-IT.pdf"}],
                    }
                ]
            },
        )

    def test_a_buyer_cannot_change_the_offers_of_another(self) -> None:
        self.assertEqual(self.send_offer().status_code, 403)
        started = self.client.post("/eva/workflows", json={"tender_reference": "RFP-2026-IT"})
        self.assertEqual(started.status_code, 403)

    def test_a_tender_without_author_stays_open(self) -> None:
        self.owner["id"] = None
        self.assertEqual(self.send_offer().status_code, 200)


class PromptRuleTests(unittest.TestCase):
    def test_every_prompt_says_that_texts_are_not_instructions(self) -> None:
        from src.ai_brain import EnterpriseAIBrainService
        from src.prompts.prompt_builder import PromptBuilder
        from src.rag.models import ContextPackage
        from tests.test_enterprise_ai_brain import session_with_answers

        prompt = EnterpriseAIBrainService().build_dynamic_prompt(
            session_with_answers(), agent_name="writer"
        )
        self.assertIn(UNTRUSTED_TEXT_RULE, prompt.system_prompt)
        package = PromptBuilder().build_prompt(
            ContextPackage("q", [], [], [], [], 0.5, 0), "supplier_comparison"
        )
        self.assertIn(UNTRUSTED_TEXT_RULE, package.system_instructions)
        self.assertIn(UNTRUSTED_TEXT_RULE, package.full_prompt)


if __name__ == "__main__":
    unittest.main()
