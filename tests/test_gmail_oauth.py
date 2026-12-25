import os
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from src.api.main import create_app
from src.api.dependencies import get_gmail_oauth_service
from src.integrations.gmail import (
    DEFAULT_GMAIL_OAUTH_STATE_TTL_MINUTES,
    GMAIL_READONLY_SCOPE,
    GmailOAuthConfigurationError,
    GmailOAuthError,
    GmailOAuthService,
    GoogleOAuthCredentials,
)
from src.persistence import (
    EVADatabase,
    SQLiteGmailOAuthStateRepository,
    SQLiteGmailOAuthTokenRepository,
)
from tests.auth_helpers import HEADER, install_test_auth


class FakeTokenTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str], int]] = []

    def post_form(self, url: str, form: dict[str, str], timeout_seconds: int) -> dict[str, object]:
        self.calls.append((url, dict(form), timeout_seconds))
        return {
            "access_token": "access-token",
            "refresh_token": "refresh-token",
            "scope": GMAIL_READONLY_SCOPE,
            "token_type": "Bearer",
            "expires_in": 3600,
        }


class GmailOAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.database = EVADatabase(f"{self.tmp.name}/eva.db")
        self.state_repository = SQLiteGmailOAuthStateRepository(self.database)
        self.token_repository = SQLiteGmailOAuthTokenRepository(self.database)
        self.transport = FakeTokenTransport()
        self.service = GmailOAuthService(
            GoogleOAuthCredentials(
                client_id="google-client-id",
                client_secret="google-client-secret",
                redirect_uri="http://localhost:8000/integrations/gmail/oauth/callback",
            ),
            self.state_repository,
            self.token_repository,
            transport=self.transport,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_authorization_url_uses_gmail_readonly_offline_and_consent(self) -> None:
        authorization_url, state = self.service.authorization_url()

        parsed = urlparse(authorization_url)
        params = parse_qs(parsed.query)
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "accounts.google.com")
        self.assertEqual(params["client_id"], ["google-client-id"])
        self.assertEqual(
            params["redirect_uri"],
            ["http://localhost:8000/integrations/gmail/oauth/callback"],
        )
        self.assertEqual(params["scope"], [GMAIL_READONLY_SCOPE])
        self.assertEqual(params["access_type"], ["offline"])
        self.assertEqual(params["prompt"], ["consent"])
        self.assertEqual(params["response_type"], ["code"])
        self.assertEqual(params["state"], [state])
        self.assertIsNotNone(self.service.validate_state(state))

    def test_oauth_state_diagnostics_do_not_log_database_paths_or_credentials(self) -> None:
        with self.assertLogs("src.integrations.gmail.oauth", level="INFO") as captured:
            _, state = self.service.authorization_url()
            self.service.validate_state(state)

        serialized_logs = "\n".join(captured.output)
        self.assertNotIn("state_hash", serialized_logs)
        self.assertNotIn("database_path", serialized_logs)
        self.assertNotIn(self.database.database_path, serialized_logs)
        self.assertNotIn("google-client-secret", serialized_logs)
        self.assertNotIn("access-token", serialized_logs)
        self.assertNotIn("refresh-token", serialized_logs)
        self.assertNotIn(state, serialized_logs)

    def test_callback_exchanges_code_and_persists_refresh_token(self) -> None:
        _, state = self.service.authorization_url()

        token = self.service.handle_callback("authorization-code", state)

        stored = self.token_repository.get_latest_token()
        self.assertIsNotNone(stored)
        self.assertEqual(token.refresh_token, "refresh-token")
        self.assertEqual(stored.refresh_token, "refresh-token")
        self.assertEqual(stored.scope, GMAIL_READONLY_SCOPE)
        self.assertEqual(len(self.transport.calls), 1)
        _, form, _ = self.transport.calls[0]
        self.assertEqual(form["grant_type"], "authorization_code")
        self.assertEqual(form["code"], "authorization-code")

    def test_oauth_state_is_single_use(self) -> None:
        _, state = self.service.authorization_url()

        self.service.handle_callback("authorization-code", state)

        with self.assertRaises(GmailOAuthError):
            self.service.handle_callback("authorization-code", state)

    def test_invalid_state_is_rejected(self) -> None:
        with self.assertRaises(GmailOAuthError):
            self.service.handle_callback("authorization-code", "invalid-state")

    def test_credentials_from_env_reports_missing_variables(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(
                GmailOAuthConfigurationError,
                "GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GMAIL_OAUTH_REDIRECT_URI",
            ):
                GmailOAuthService.credentials_from_env()

    def test_credentials_from_env_rejects_invalid_redirect_uri(self) -> None:
        with patch.dict(
            os.environ,
            {
                "GOOGLE_CLIENT_ID": "google-client-id",
                "GOOGLE_CLIENT_SECRET": "google-client-secret",
                "GMAIL_OAUTH_REDIRECT_URI": "localhost/callback",
            },
            clear=True,
        ):
            with self.assertRaisesRegex(
                GmailOAuthConfigurationError,
                "GMAIL_OAUTH_REDIRECT_URI must be an absolute",
            ):
                GmailOAuthService.credentials_from_env()

    def test_credentials_from_env_success(self) -> None:
        with patch.dict(
            os.environ,
            {
                "GOOGLE_CLIENT_ID": "google-client-id",
                "GOOGLE_CLIENT_SECRET": "google-client-secret",
                "GMAIL_OAUTH_REDIRECT_URI": "http://localhost:8000/integrations/gmail/oauth/callback",
            },
            clear=True,
        ):
            credentials = GmailOAuthService.credentials_from_env()

        self.assertEqual(credentials.client_id, "google-client-id")
        self.assertEqual(credentials.client_secret, "google-client-secret")
        self.assertEqual(
            credentials.redirect_uri,
            "http://localhost:8000/integrations/gmail/oauth/callback",
        )

    def test_state_ttl_from_env_uses_default(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                GmailOAuthService.state_ttl_minutes_from_env(),
                DEFAULT_GMAIL_OAUTH_STATE_TTL_MINUTES,
            )

    def test_state_ttl_from_env_accepts_valid_custom_value(self) -> None:
        with patch.dict(os.environ, {"GMAIL_OAUTH_STATE_TTL_MINUTES": "45"}, clear=True):
            self.assertEqual(GmailOAuthService.state_ttl_minutes_from_env(), 45)

    def test_state_ttl_from_env_rejects_invalid_string(self) -> None:
        with patch.dict(os.environ, {"GMAIL_OAUTH_STATE_TTL_MINUTES": "soon"}, clear=True):
            with self.assertRaisesRegex(GmailOAuthConfigurationError, "must be an integer"):
                GmailOAuthService.state_ttl_minutes_from_env()

    def test_state_ttl_from_env_rejects_zero(self) -> None:
        with patch.dict(os.environ, {"GMAIL_OAUTH_STATE_TTL_MINUTES": "0"}, clear=True):
            with self.assertRaisesRegex(GmailOAuthConfigurationError, "must be between 1 and 60"):
                GmailOAuthService.state_ttl_minutes_from_env()

    def test_state_ttl_from_env_rejects_negative_value(self) -> None:
        with patch.dict(os.environ, {"GMAIL_OAUTH_STATE_TTL_MINUTES": "-5"}, clear=True):
            with self.assertRaisesRegex(GmailOAuthConfigurationError, "must be between 1 and 60"):
                GmailOAuthService.state_ttl_minutes_from_env()

    def test_state_ttl_from_env_rejects_value_above_maximum(self) -> None:
        with patch.dict(os.environ, {"GMAIL_OAUTH_STATE_TTL_MINUTES": "61"}, clear=True):
            with self.assertRaisesRegex(GmailOAuthConfigurationError, "must be between 1 and 60"):
                GmailOAuthService.state_ttl_minutes_from_env()

    def test_api_authorize_redirects_to_google(self) -> None:
        app = create_app()
        app.dependency_overrides[get_gmail_oauth_service] = lambda: self.service
        install_test_auth(app)
        client = TestClient(app, headers={HEADER: "admin"})

        response = client.get(
            "/integrations/gmail/oauth/authorize",
            follow_redirects=False,
        )

        self.assertEqual(response.status_code, 302)
        location = response.headers["location"]
        parsed = urlparse(location)
        params = parse_qs(parsed.query)
        self.assertEqual(parsed.netloc, "accounts.google.com")
        self.assertEqual(params["scope"], [GMAIL_READONLY_SCOPE])
        self.assertEqual(params["access_type"], ["offline"])
        self.assertEqual(params["prompt"], ["consent"])
        self.assertEqual(params["response_type"], ["code"])
        self.assertEqual(
            params["redirect_uri"],
            ["http://localhost:8000/integrations/gmail/oauth/callback"],
        )
        self.assertEqual(params["client_id"], ["google-client-id"])
        self.assertIn("state", params)
        app.dependency_overrides.clear()

    def test_api_authorize_returns_500_for_missing_configuration(self) -> None:
        get_gmail_oauth_service.cache_clear()
        app = create_app()
        install_test_auth(app)
        client = TestClient(app, headers={HEADER: "admin"})

        with patch.dict(os.environ, {}, clear=True), patch("src.api.dependencies.load_dotenv", lambda: None):
            response = client.get(
                "/integrations/gmail/oauth/authorize",
                follow_redirects=False,
            )

        self.assertEqual(response.status_code, 500)
        self.assertIn("GOOGLE_CLIENT_ID", response.json()["detail"])
        self.assertIn("GOOGLE_CLIENT_SECRET", response.json()["detail"])
        self.assertIn("GMAIL_OAUTH_REDIRECT_URI", response.json()["detail"])
        get_gmail_oauth_service.cache_clear()

    def test_api_authorize_returns_500_for_invalid_configuration(self) -> None:
        get_gmail_oauth_service.cache_clear()
        app = create_app()
        install_test_auth(app)
        client = TestClient(app, headers={HEADER: "admin"})

        with patch.dict(
            os.environ,
            {
                "GOOGLE_CLIENT_ID": "google-client-id",
                "GOOGLE_CLIENT_SECRET": "google-client-secret",
                "GMAIL_OAUTH_REDIRECT_URI": "localhost/callback",
            },
            clear=True,
        ), patch("src.api.dependencies.load_dotenv", lambda: None):
            response = client.get(
                "/integrations/gmail/oauth/authorize",
                follow_redirects=False,
            )

        self.assertEqual(response.status_code, 500)
        self.assertIn("GMAIL_OAUTH_REDIRECT_URI must be an absolute", response.json()["detail"])
        get_gmail_oauth_service.cache_clear()

    def test_api_authorize_returns_500_for_invalid_ttl_configuration(self) -> None:
        get_gmail_oauth_service.cache_clear()
        app = create_app()
        install_test_auth(app)
        client = TestClient(app, headers={HEADER: "admin"})

        with patch.dict(
            os.environ,
            {
                "GOOGLE_CLIENT_ID": "google-client-id",
                "GOOGLE_CLIENT_SECRET": "google-client-secret",
                "GMAIL_OAUTH_REDIRECT_URI": "http://localhost:8000/integrations/gmail/oauth/callback",
                "GMAIL_OAUTH_STATE_TTL_MINUTES": "61",
            },
            clear=True,
        ), patch("src.api.dependencies.load_dotenv", lambda: None):
            response = client.get(
                "/integrations/gmail/oauth/authorize",
                follow_redirects=False,
            )

        self.assertEqual(response.status_code, 500)
        self.assertIn("GMAIL_OAUTH_STATE_TTL_MINUTES", response.json()["detail"])
        self.assertIn("between 1 and 60", response.json()["detail"])
        get_gmail_oauth_service.cache_clear()

    def test_api_callback_persists_token_without_exposing_refresh_token(self) -> None:
        app = create_app()
        app.dependency_overrides[get_gmail_oauth_service] = lambda: self.service
        install_test_auth(app)
        client = TestClient(app, headers={HEADER: "admin"})
        _, state = self.service.authorization_url()

        response = client.get(
            "/integrations/gmail/oauth/callback",
            params={"code": "authorization-code", "state": state},
            headers={"host": "127.0.0.1:8000"},
            follow_redirects=False,
        )

        # Back on the screens, on the host that holds the session cookie.
        self.assertEqual(response.status_code, 303)
        self.assertEqual(
            response.headers["location"],
            "http://127.0.0.1:5173/admin/connections?gmail=connected",
        )
        self.assertNotIn("refresh-token", response.text)
        self.assertEqual(self.token_repository.get_latest_token().refresh_token, "refresh-token")
        app.dependency_overrides.clear()

    def test_api_callback_rejects_invalid_state(self) -> None:
        app = create_app()
        app.dependency_overrides[get_gmail_oauth_service] = lambda: self.service
        install_test_auth(app)
        client = TestClient(app, headers={HEADER: "admin"})

        response = client.get(
            "/integrations/gmail/oauth/callback",
            params={"code": "authorization-code", "state": "invalid-state"},
            follow_redirects=False,
        )

        self.assertTrue(response.headers["location"].endswith("/admin/connections?gmail=failed"))
        refused = client.get(
            "/integrations/gmail/oauth/callback",
            params={"error": "access_denied"},
            follow_redirects=False,
        )
        self.assertTrue(refused.headers["location"].endswith("/admin/connections?gmail=refused"))
        self.assertIsNone(self.token_repository.get_latest_token())
        app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()
