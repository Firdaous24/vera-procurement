from __future__ import annotations

import contextlib
import io
import os
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from argon2 import PasswordHasher
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from src.api.main import create_app
from src.api.dependencies import (
    get_ai_specification_repository,
    get_eva_database,
    get_gmail_watch_service,
    get_microsoft_graph_webhook_service,
    get_procurement_session_service,
    get_supplier_award_decision_service,
    get_validation_service,
)
from src.auth import cli, passwords
from src.auth.accounts import (
    MAX_FAILURES_PER_EMAIL_AND_IP,
    AccountService,
    AuthenticationError,
    TooManyAttemptsError,
)
from src.auth.dependencies import CSRF_HEADER, SESSION_COOKIE, get_account_service
from src.auth.passwords import MIN_PASSWORD_LENGTH
from src.auth.repository import SQLiteUserRepository
from src.integrations.microsoft365 import MicrosoftGraphWebhookService
from src.persistence import (
    EVADatabase,
    SQLiteAISpecificationRepository,
    SQLiteMicrosoftGraphNotificationRepository,
    SQLiteProcurementSessionRepository,
    SQLiteValidationRepository,
)
from src.procurement.session_service import ProcurementSessionService
from src.validation import ValidationService

PASSWORD = "correct horse battery"
PUBLIC_ROUTES = {
    ("GET", "/health"),
    ("POST", "/auth/login"),
    ("POST", "/integrations/gmail/pubsub/notifications"),
    ("POST", "/integrations/microsoft365/graph/notifications"),
}
SELF_SERVICE_ROUTES = {("POST", "/auth/logout"), ("POST", "/auth/password")}


class AccountTestCase(unittest.TestCase):
    def setUp(self) -> None:
        # Real Argon2id with minimal cost: these tests hash many passwords.
        cheap = patch.object(passwords, "_hasher", PasswordHasher(1, 8, 1))
        cheap.start()
        self.addCleanup(cheap.stop)
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.path = os.path.join(temporary.name, "test.db")
        self.database = EVADatabase(self.path)
        self.now = datetime(2027, 1, 4, 9, 0, tzinfo=UTC)
        self.repository = SQLiteUserRepository(self.database)
        self.accounts = AccountService(self.repository, clock=lambda: self.now)
        self.app = create_app()
        self.app.dependency_overrides[get_account_service] = lambda: self.accounts
        self.app.dependency_overrides[get_eva_database] = lambda: self.database
        self.app.dependency_overrides[get_procurement_session_service] = lambda: (
            ProcurementSessionService(SQLiteProcurementSessionRepository(self.database))
        )

    def add_user(self, email: str, *roles: str, password: str | None = PASSWORD):
        user, temporary = self.accounts.create_user(
            email=email, display_name=email.split("@")[0], roles=roles, actor_user_id=None
        )
        if password is None:
            return user, temporary
        self.accounts.change_password(user.user_id, temporary, password, client_ip="setup")
        return self.accounts.get_user(user.user_id), password

    def sign_in(self, email: str, password: str = PASSWORD) -> TestClient:
        client = TestClient(self.app)
        response = client.post("/auth/login", json={"email": email, "password": password})
        self.assertEqual(response.status_code, 200, response.text)
        client.headers[CSRF_HEADER] = response.json()["data"]["csrf_token"]
        return client


class SignInTests(AccountTestCase):
    def test_sign_in_sets_a_protected_cookie_and_returns_permissions(self) -> None:
        self.add_user("buyer@example.test", "buyer")
        client = TestClient(self.app)

        response = client.post(
            "/auth/login", json={"email": " Buyer@Example.test ", "password": PASSWORD}
        )

        cookie = response.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=lax", cookie)
        self.assertEqual(response.headers["cache-control"], "no-store")
        user = response.json()["data"]["user"]
        self.assertEqual(user["roles"], ["buyer"])
        self.assertIn("tender.create", user["permissions"])
        self.assertNotIn("validation.decide", user["permissions"])
        self.assertEqual(client.get("/auth/me").status_code, 200)

    def test_cookie_is_secure_over_https_or_when_forced(self) -> None:
        self.add_user("buyer@example.test", "buyer")
        body = {"email": "buyer@example.test", "password": PASSWORD}
        https = TestClient(self.app, base_url="https://testserver")
        self.assertIn("secure", https.post("/auth/login", json=body).headers["set-cookie"].lower())
        with patch.dict(os.environ, {"EVA_SESSION_COOKIE_SECURE": "true"}):
            forced = TestClient(self.app).post("/auth/login", json=body)
        self.assertIn("secure", forced.headers["set-cookie"].lower())

    def test_wrong_password_and_unknown_email_are_indistinguishable(self) -> None:
        self.add_user("buyer@example.test", "buyer")
        client = TestClient(self.app)
        wrong = client.post(
            "/auth/login", json={"email": "buyer@example.test", "password": "nope"}
        )
        unknown = client.post(
            "/auth/login", json={"email": "nobody@example.test", "password": "nope"}
        )
        self.assertEqual((wrong.status_code, unknown.status_code), (401, 401))
        self.assertEqual(wrong.json(), unknown.json())
        self.assertNotIn("set-cookie", wrong.headers)

    def test_repeated_failures_block_sign_in_temporarily(self) -> None:
        self.add_user("buyer@example.test", "buyer")
        for _ in range(MAX_FAILURES_PER_EMAIL_AND_IP):
            with self.assertRaises(AuthenticationError):
                self.accounts.login("buyer@example.test", "nope", client_ip="1.1.1.1")
        with self.assertRaises(TooManyAttemptsError):
            self.accounts.login("buyer@example.test", PASSWORD, client_ip="1.1.1.1")
        self.accounts.login("buyer@example.test", PASSWORD, client_ip="2.2.2.2")
        self.now += timedelta(minutes=16)
        self.accounts.login("buyer@example.test", PASSWORD, client_ip="1.1.1.1")

    def test_password_and_session_token_are_never_stored_in_clear(self) -> None:
        self.add_user("buyer@example.test", "buyer")
        token, _ = self.accounts.login("buyer@example.test", PASSWORD, client_ip="1.1.1.1")
        with contextlib.closing(sqlite3.connect(self.path)) as connection:
            dump = "\n".join(connection.iterdump())
        self.assertNotIn(PASSWORD, dump)
        self.assertNotIn(token, dump)
        self.assertIn("$argon2id$", dump)

    def test_sessions_expire_when_idle_and_after_the_maximum_age(self) -> None:
        self.add_user("buyer@example.test", "buyer")
        token, _ = self.accounts.login("buyer@example.test", PASSWORD, client_ip="1.1.1.1")
        for _ in range(7):
            self.now += timedelta(minutes=100)
            self.accounts.resolve_session(token)
        self.now += timedelta(minutes=30)
        with self.assertRaises(AuthenticationError):
            self.accounts.resolve_session(token)

        token, _ = self.accounts.login("buyer@example.test", PASSWORD, client_ip="1.1.1.1")
        self.now += timedelta(hours=2)
        with self.assertRaises(AuthenticationError):
            self.accounts.resolve_session(token)

    def test_logout_revokes_the_session_on_the_server(self) -> None:
        self.add_user("buyer@example.test", "buyer")
        client = self.sign_in("buyer@example.test")
        token = client.cookies[SESSION_COOKIE]
        self.assertEqual(client.post("/auth/logout").status_code, 200)
        replay = TestClient(self.app, cookies={SESSION_COOKIE: token})
        self.assertEqual(replay.get("/auth/me").status_code, 401)

    def test_temporary_password_must_be_changed_before_anything_else(self) -> None:
        _, temporary = self.add_user("buyer@example.test", "buyer", password=None)
        client = self.sign_in("buyer@example.test", temporary)
        blocked = client.get("/procurement/sessions")
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(blocked.json()["detail"], "password_change_required")
        old_token = client.cookies[SESSION_COOKIE]

        short = client.post(
            "/auth/password",
            json={"current_password": temporary, "new_password": "x" * (MIN_PASSWORD_LENGTH - 1)},
        )
        same = client.post(
            "/auth/password", json={"current_password": temporary, "new_password": temporary}
        )
        wrong = client.post(
            "/auth/password", json={"current_password": "nope", "new_password": PASSWORD}
        )
        self.assertEqual([short.status_code, same.status_code, wrong.status_code], [400] * 3)

        changed = client.post(
            "/auth/password", json={"current_password": temporary, "new_password": PASSWORD}
        )
        self.assertFalse(changed.json()["data"]["user"]["must_change_password"])
        self.assertEqual(client.get("/procurement/sessions").status_code, 200)
        replay = TestClient(self.app, cookies={SESSION_COOKIE: old_token})
        self.assertEqual(replay.get("/auth/me").status_code, 401)


class RequestForgeryTests(AccountTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.add_user("buyer@example.test", "buyer")

    def test_state_changes_require_the_csrf_token(self) -> None:
        client = self.sign_in("buyer@example.test")
        self.assertEqual(client.post("/procurement/sessions", json={}).status_code, 200)
        client.headers[CSRF_HEADER] = "wrong"
        self.assertEqual(client.post("/procurement/sessions", json={}).status_code, 403)
        del client.headers[CSRF_HEADER]
        self.assertEqual(client.post("/procurement/sessions", json={}).status_code, 403)
        self.assertEqual(client.get("/procurement/sessions").status_code, 200)

    def test_foreign_origins_are_refused(self) -> None:
        client = self.sign_in("buyer@example.test")
        foreign = {"Origin": "https://evil.example"}
        self.assertEqual(
            client.post("/procurement/sessions", json={}, headers=foreign).status_code, 403
        )
        login = client.post(
            "/auth/login",
            json={"email": "buyer@example.test", "password": PASSWORD},
            headers=foreign,
        )
        self.assertEqual(login.status_code, 403)
        allowed = {"Origin": "http://localhost:5173"}
        self.assertEqual(
            client.post("/procurement/sessions", json={}, headers=allowed).status_code, 200
        )

    def test_cors_allows_the_csrf_header_and_no_identity_header(self) -> None:
        def preflight(header: str) -> int:
            return TestClient(self.app).options(
                "/auth/login",
                headers={
                    "Origin": "http://localhost:5173",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": header,
                },
            ).status_code

        self.assertEqual(preflight(CSRF_HEADER), 200)
        self.assertEqual(preflight("X-EVA-Roles"), 400)

    def test_saving_answers_is_allowed_from_the_application_origin_only(self) -> None:
        def preflight(origin: str) -> int:
            return TestClient(self.app).options(
                "/procurement/sessions/any/answers/batch",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "PATCH",
                    "Access-Control-Request-Headers": f"content-type,{CSRF_HEADER}",
                },
            ).status_code

        self.assertEqual(preflight("http://localhost:5173"), 200)
        self.assertEqual(preflight("https://evil.example"), 400)

        client = self.sign_in("buyer@example.test")
        session = client.post("/procurement/sessions", json={}).json()["data"]["session"]
        path = f"/procurement/sessions/{session['session_id']}/answers/batch"
        body = {
            "expected_revision": 1,
            "answers": [{"question_id": "scope_primary", "answer": "Laptops"}],
        }
        foreign = client.patch(path, json=body, headers={"Origin": "https://evil.example"})
        self.assertEqual(foreign.status_code, 403)
        allowed = client.patch(path, json=body, headers={"Origin": "http://localhost:5173"})
        self.assertEqual(allowed.status_code, 200, allowed.text)

    def test_a_second_computer_finds_only_the_interviews_of_its_user(self) -> None:
        self.add_user("other@example.test", "buyer")
        self.add_user("validator@example.test", "validator")
        first = self.sign_in("buyer@example.test")
        session = first.post("/procurement/sessions", json={}).json()["data"]["session"]
        self.assertEqual(first.get("/procurement/drafts").json()["data"]["drafts"], [])
        first.patch(
            f"/procurement/sessions/{session['session_id']}/answers/batch",
            json={
                "expected_revision": 1,
                "answers": [{"question_id": "project_overview_primary", "answer": "New laptops"}],
            },
        )

        second = self.sign_in("buyer@example.test")
        drafts = second.get("/procurement/drafts").json()["data"]["drafts"]
        self.assertEqual([item["session_id"] for item in drafts], [session["session_id"]])
        self.assertEqual(drafts[0]["title"], "New laptops")
        other = self.sign_in("other@example.test")
        self.assertEqual(other.get("/procurement/drafts").json()["data"]["drafts"], [])
        validator = self.sign_in("validator@example.test")
        self.assertEqual(validator.get("/procurement/drafts").status_code, 403)


class RouteProtectionTests(AccountTestCase):
    def _all_routes(self, routes=None):
        """Every route, including those FastAPI keeps inside the routers it includes."""

        for route in self.app.routes if routes is None else routes:
            router = getattr(route, "original_router", None)
            if router is None:
                yield route
            else:
                yield from self._all_routes(router.routes)

    def _routes(self):
        for route in self._all_routes():
            for method in sorted(getattr(route, "methods", None) or ()):
                yield route, method, route.path

    def test_every_route_refuses_anonymous_callers_and_identity_headers(self) -> None:
        client = TestClient(self.app, raise_server_exceptions=False)
        forged = {
            "X-EVA-User-Id": "attacker",
            "X-EVA-User-Email": "attacker@example.test",
            "X-EVA-Roles": "admin,buyer,validator",
            "X-Test-Principal": "manager",
        }
        checked = 0
        with patch.dict(os.environ, {"EVA_DEV_HEADER_AUTH_ENABLED": "true"}):
            for _route, method, path in self._routes():
                if (method, path) in PUBLIC_ROUTES:
                    continue
                with self.subTest(method=method, path=path):
                    response = client.request(method, path, headers=forged)
                    self.assertEqual(response.status_code, 401, response.text[:200])
                checked += 1
        self.assertGreater(checked, 100)

    def test_public_routes_exist_and_nothing_bypasses_the_inventory(self) -> None:
        inventory = {(method, path) for _route, method, path in self._routes()}
        self.assertLessEqual(PUBLIC_ROUTES, inventory)
        for route in self._all_routes():
            self.assertTrue(getattr(route, "methods", None), f"Unchecked route: {route}")

    def test_every_state_change_requires_a_specific_permission(self) -> None:
        def permissions(dependant) -> list:
            found = []
            for item in dependant.dependencies:
                found += getattr(item.call, "required_permissions", ())
                found += permissions(item)
            return found

        checked = 0
        for route, method, path in self._routes():
            if method == "GET" or (method, path) in PUBLIC_ROUTES | SELF_SERVICE_ROUTES:
                continue
            with self.subTest(method=method, path=path):
                self.assertIsInstance(route, APIRoute)
                self.assertTrue(permissions(route.dependant))
            checked += 1
        self.assertGreater(checked, 50)

    def test_role_boundaries(self) -> None:
        for role in ("buyer", "validator", "admin"):
            self.add_user(f"{role}@example.test", role)
        expected = {
            # path: roles accepted (any status other than 401/403)
            ("GET", "/procurement/sessions"): {"buyer", "validator", "admin"},
            ("POST", "/procurement/sessions"): {"buyer"},
            ("POST", "/validation/request"): {"buyer"},
            ("POST", "/validation/unknown/decision"): {"validator"},
            ("GET", "/auth/users"): {"admin"},
            ("POST", "/auth/users"): {"admin"},
        }
        self.app.dependency_overrides[get_validation_service] = lambda: ValidationService()
        for role in ("buyer", "validator", "admin"):
            client = self.sign_in(f"{role}@example.test")
            for (method, path), accepted in expected.items():
                with self.subTest(role=role, method=method, path=path):
                    response = client.request(
                        method, path, json=None if method == "GET" else {"status": "approved"}
                    )
                    self.assertEqual(response.status_code not in {401, 403}, role in accepted)

    def test_unconfigured_webhooks_refuse_callers(self) -> None:
        self.app.dependency_overrides[get_gmail_watch_service] = lambda: None
        self.app.dependency_overrides[get_microsoft_graph_webhook_service] = lambda: (
            MicrosoftGraphWebhookService(
                SQLiteMicrosoftGraphNotificationRepository(self.database),
                expected_client_state=os.environ["MICROSOFT_GRAPH_CLIENT_STATE"],
            )
        )
        client = TestClient(self.app)
        notification = {
            "subscriptionId": "S",
            "changeType": "created",
            "resource": "me/messages/1",
            "clientState": "change_me",
        }
        unconfigured = {
            "GMAIL_PUBSUB_OIDC_AUDIENCE": "",
            "MICROSOFT_GRAPH_CLIENT_STATE": "change_me",
        }
        with patch.dict(os.environ, unconfigured):
            gmail = client.post("/integrations/gmail/pubsub/notifications", json={"message": {}})
            graph = client.post(
                "/integrations/microsoft365/graph/notifications",
                json={"value": [notification]},
            )
        self.assertEqual(gmail.status_code, 400)
        self.assertIn("GMAIL_PUBSUB_OIDC_AUDIENCE", gmail.json()["detail"])
        self.assertEqual(graph.status_code, 403)


class SeparationOfDutiesTests(AccountTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.validations = ValidationService(SQLiteValidationRepository(self.database))
        self.app.dependency_overrides[get_validation_service] = lambda: self.validations
        self.add_user("both@example.test", "buyer", "validator")
        self.add_user("validator@example.test", "validator")
        self.author = self.sign_in("both@example.test")
        self.other = self.sign_in("validator@example.test")

    def test_requester_cannot_decide_even_with_the_validator_role(self) -> None:
        created = self.author.post(
            "/validation/request",
            json={
                "target_id": "T",
                "validation_type": "award",
                "requested_by": "someone-else",
                "metadata": {"requested_by_user_id": "someone-else"},
            },
        )
        path = f"/validation/{created.json()['data']['validation_id']}/decision"
        self.assertEqual(self.author.post(path, json={"status": "approved", "decided_by": "both"}).status_code, 403)
        decided = self.other.post(path, json={"status": "approved", "decided_by": "forged"})
        self.assertEqual(decided.status_code, 200)
        self.assertEqual(
            decided.json()["data"]["decision"]["decided_by"], "validator@example.test"
        )

    def test_requester_cannot_record_the_award_decision(self) -> None:
        created = self.author.post(
            "/validation/request", json={"target_id": "T", "validation_type": "award"}
        )
        self.app.dependency_overrides[get_supplier_award_decision_service] = lambda: None
        response = self.author.post(
            "/supplier/award-decision",
            json={
                "validation_id": created.json()["data"]["validation_id"],
                "decision_status": "awarded",
                "decided_by": "both",
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_author_cannot_approve_their_specification(self) -> None:
        from src.ai_brain import AISpecificationRun, AISpecificationRunStatus

        session = self.author.post(
            "/procurement/sessions", json={"user_id": "forged", "created_by": "forged"}
        ).json()["data"]["session"]
        self.assertEqual(session["created_by"], "both@example.test")
        repository = SQLiteAISpecificationRepository(self.database)
        self.app.dependency_overrides[get_ai_specification_repository] = lambda: repository
        repository.save_run(
            AISpecificationRun(
                generation_id="G",
                session_id=session["session_id"],
                tender_reference="T",
                session_revision=1,
                status=AISpecificationRunStatus.GENERATED,
                generation_passes=1,
                fallback_used=False,
                version_number=1,
                created_at="2027-01-04T09:00:00+00:00",
            )
        )
        path = f"/procurement/sessions/{session['session_id']}/ai/specifications/G/approve"
        self.assertEqual(self.author.post(path).status_code, 403)
        # Nobody asked for its approval yet.
        self.assertEqual(self.other.post(path).status_code, 409)


class AdministrationTests(AccountTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin_user, _ = self.add_user("admin@example.test", "admin")
        self.admin = self.sign_in("admin@example.test")

    def _create(self, email: str = "new@example.test", roles: tuple[str, ...] = ("buyer",)):
        return self.admin.post(
            "/auth/users", json={"email": email, "display_name": "New User", "roles": roles}
        )

    def test_created_account_receives_a_working_temporary_password(self) -> None:
        created = self._create().json()["data"]
        self.assertTrue(created["user"]["must_change_password"])
        self.assertNotIn("password", str(self.admin.get("/auth/users").json()).replace("must_change_password", ""))
        self.sign_in("new@example.test", created["temporary_password"])

    def test_invalid_and_duplicate_accounts_are_refused(self) -> None:
        self.assertEqual(self._create().status_code, 200)
        self.assertEqual(self._create("NEW@example.test").status_code, 409)
        self.assertEqual(self._create("not-an-email").status_code, 400)
        self.assertEqual(self._create("a@example.test", ()).status_code, 400)
        self.assertEqual(self._create("a@example.test", ("superuser",)).status_code, 400)

    def test_role_change_and_deactivation_revoke_sessions(self) -> None:
        user, _ = self.add_user("buyer@example.test", "buyer")
        client = self.sign_in("buyer@example.test")
        path = f"/auth/users/{user.user_id}"
        self.assertEqual(self.admin.post(path, json={"roles": ["validator"]}).status_code, 200)
        self.assertEqual(client.get("/auth/me").status_code, 401)
        client = self.sign_in("buyer@example.test")
        self.admin.post(path, json={"is_active": False})
        self.assertEqual(client.get("/auth/me").status_code, 401)
        refused = TestClient(self.app).post(
            "/auth/login", json={"email": "buyer@example.test", "password": PASSWORD}
        )
        self.assertEqual(refused.status_code, 401)

    def test_last_administrator_cannot_be_removed(self) -> None:
        path = f"/auth/users/{self.admin_user.user_id}"
        self.assertEqual(self.admin.post(path, json={"roles": ["buyer"]}).status_code, 409)
        self.assertEqual(self.admin.post(path, json={"is_active": False}).status_code, 400)
        self.assertEqual(self.admin.get("/auth/users").status_code, 200)

    def test_reset_password_replaces_the_old_one(self) -> None:
        user, _ = self.add_user("buyer@example.test", "buyer")
        client = self.sign_in("buyer@example.test")
        reset = self.admin.post(f"/auth/users/{user.user_id}/reset-password")
        self.assertEqual(client.get("/auth/me").status_code, 401)
        old = TestClient(self.app).post(
            "/auth/login", json={"email": "buyer@example.test", "password": PASSWORD}
        )
        self.assertEqual(old.status_code, 401)
        self.sign_in("buyer@example.test", reset.json()["data"]["temporary_password"])


class CommandLineTests(AccountTestCase):
    def _run(self, *arguments: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = cli.main(list(arguments), self.accounts)
        return code, output.getvalue()

    def test_bootstrap_once_then_recover(self) -> None:
        arguments = ("create-admin", "--email", "root@example.test", "--name", "Root")
        code, output = self._run(*arguments)
        self.assertEqual(code, 0)
        self.sign_in("root@example.test", output.rsplit(": ", 1)[1].strip())
        self.assertEqual(self._run(*arguments)[0], 1)
        code, output = self._run("reset-password", "--email", "root@example.test")
        self.assertEqual(code, 0)
        self.sign_in("root@example.test", output.rsplit(": ", 1)[1].strip())
        self.assertEqual(self._run("reset-password", "--email", "x@example.test")[0], 1)


if __name__ == "__main__":
    unittest.main()
