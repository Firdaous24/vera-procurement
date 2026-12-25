"""The home page and the registry: same rows, same figures, nothing invented."""

import csv
import io
import json
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api import main
from src.api.main import create_app
from src.api.dependencies import (
    get_ai_specification_repository,
    get_connection_states,
    get_enterprise_ai_brain_service,
    get_home_service,
    get_procurement_session_service,
    get_supplier_pipeline_history_repository,
    get_supplier_award_decision_service,
    get_tender_action_management_service,
    get_tender_action_overview_service,
    get_tender_overview_service,
    get_validation_service,
)
from src.decision import SupplierAwardDecisionService
from src.integrations.connection_status import read_connections
from src.persistence import (
    SQLiteAwardDecisionRepository,
    SQLiteGmailAwardRecommendationRepository,
    SQLiteGmailSupplierComparisonRepository,
    SQLiteSupplierPipelineRepository,
    SQLiteTenderActionAuditRepository,
    SQLiteTenderActionRepository,
    SQLiteTenderFactsRepository,
    SQLiteTenderSLARepository,
    SQLiteValidationRepository,
)
from src.supplier_pipeline import SupplierPipelineRunStatus
from src.tender import (
    TenderActionAssignment,
    TenderActionAuditService,
    TenderActionManagementService,
    TenderActionQueueService,
    TenderActionState,
    TenderLifecycleService,
    TenderLifecycleStatus,
    TenderRegistryService,
    TenderSLAService,
)
from src.tender.action_overview_service import TenderActionOverviewService
from src.tender.facts import TenderDocument
from src.tender.home_service import HomeService
from src.tender.overview_service import STAGE_LABELS, STEP_LABELS, TenderOverviewService
from src.tender.stages import TenderStage, next_step, stage_of
from src.validation import ApprovalListService, ValidationRequest, ValidationService
from tests.auth_helpers import HEADER, install_test_auth
from tests.test_enterprise_ai_brain import session_with_answers
from tests.test_specification_versions import SpecificationTestCase
from tests.test_tender_lifecycle import _pipeline_run

Status = TenderLifecycleStatus


class StageTests(unittest.TestCase):
    def test_each_state_has_the_stage_of_the_plan(self) -> None:
        approved = TenderDocument("s", "approved", approved=True)
        draft = TenderDocument("s", "review_required")
        cases = [
            (Status.INTAKE_STARTED, 0, None, "drafting"),
            (Status.INTAKE_STARTED, 0, draft, "drafting"),
            (Status.INTAKE_STARTED, 0, TenderDocument("s", "submitted"), "drafting"),
            (Status.INTAKE_STARTED, 0, approved, "offers_expected"),
            (Status.RESPONSES_RECEIVED, 0, None, "offers_expected"),
            (Status.TENDER_RELAUNCHED, 3, None, "offers_expected"),
            (Status.RESPONSES_RECEIVED, 1, None, "evaluation"),
            (Status.EVALUATED, 1, None, "evaluation"),
            (Status.RECOMMENDATION_READY, 1, None, "evaluation"),
            (Status.CHANGES_REQUESTED, 1, None, "evaluation"),
            (Status.VALIDATION_REJECTED, 1, None, "evaluation"),
            (Status.NEGOTIATION_REQUIRED, 1, None, "evaluation"),
            (Status.PENDING_VALIDATION, 1, None, "validation"),
            (Status.APPROVED_FOR_DECISION, 1, None, "validation"),
            (Status.AWARDED, 1, None, "awarded"),
            (Status.CANCELLED, 1, None, "cancelled"),
            (Status.FAILED, 0, None, "drafting"),
            (Status.FAILED, 2, None, "evaluation"),
        ]
        self.assertEqual({case[0] for case in cases}, set(Status))
        for status, offers, document, expected in cases:
            with self.subTest(status=status.value, offers=offers):
                self.assertEqual(
                    stage_of(status, offer_count=offers, document=document).value, expected
                )

    def test_every_step_and_stage_has_a_french_label(self) -> None:
        steps = {
            next_step(status, offer_count=offers, document=document, saved_as_tender=saved)[0]
            for status in Status
            for offers in (0, 1)
            for saved in (False, True)
            for document in (
                None,
                *(
                    TenderDocument("s", state)
                    for state in (
                        "interview in_progress generated review_required submitted approved"
                        " changes_requested rejected failed"
                    ).split()
                ),
            )
        }
        self.assertEqual(steps - {None} | {"review_warning"}, set(STEP_LABELS))
        self.assertEqual(set(STAGE_LABELS), set(TenderStage))


class OverviewTestCase(SpecificationTestCase):
    """A buyer (user-1) with one interview, on a disposable database."""

    def setUp(self) -> None:
        super().setUp()
        database = self.database
        self.now = datetime.now(UTC)
        self.brain = self.make_brain(lambda work: work())
        validations = SQLiteValidationRepository(database)
        self.validations = ValidationService(validations)
        self.awards = SQLiteAwardDecisionRepository(database)
        self.pipeline = SQLiteSupplierPipelineRepository(database)
        self.action_records = SQLiteTenderActionRepository(database)
        self.facts = SQLiteTenderFactsRepository(database)
        audit = TenderActionAuditService(SQLiteTenderActionAuditRepository(database))
        slas = self.slas = TenderSLAService(
            self.action_records, SQLiteTenderSLARepository(database), audit_service=audit
        )
        self.lifecycle = TenderLifecycleService(
            self.pipeline, self.awards, self.validations, self.facts
        )
        registry = self.registry = TenderRegistryService(self.pipeline, self.lifecycle, self.facts)
        self.actions = TenderActionManagementService(
            TenderActionQueueService(registry), self.action_records, audit, slas
        )
        self.overview = TenderOverviewService(
            registry, self.action_records, slas, clock=lambda: self.now
        )
        approvals = ApprovalListService(
            validations,
            award_repository=self.awards,
            recommendation_repository=SQLiteGmailAwardRecommendationRepository(database),
            comparison_repository=SQLiteGmailSupplierComparisonRepository(database),
        )
        self.accounts: list = []
        self.connections: list = []
        self.home = HomeService(
            self.overview,
            approvals=approvals,
            facts=self.facts,
            accounts=lambda: self.accounts,
            connections=lambda: self.connections,
            clock=lambda: self.now,
        )
        app = self.app = create_app()
        install_test_auth(app)
        app.dependency_overrides.update(
            {
                get_procurement_session_service: lambda: self.sessions,
                get_enterprise_ai_brain_service: lambda: self.brain,
                get_ai_specification_repository: lambda: self.repository,
                get_validation_service: lambda: self.validations,
                get_supplier_pipeline_history_repository: lambda: self.pipeline,
                get_supplier_award_decision_service: lambda: SupplierAwardDecisionService(
                    self.validations, self.awards, supplier_pipeline_repository=self.pipeline
                ),
                get_tender_action_management_service: lambda: self.actions,
                get_tender_overview_service: lambda: self.overview,
                get_home_service: lambda: self.home,
                get_connection_states: lambda: self.connections,
            }
        )
        self.buyer, self.validator, self.admin, self.manager = (
            TestClient(app, headers={HEADER: name})
            for name in ("buyer", "validator", "admin", "manager")
        )
        self.reference = self.session.tender_reference

    def listed(self, client=None, **params) -> dict:
        response = (client or self.buyer).get("/tenders/overview", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]

    def row(self, reference: str | None = None) -> dict:
        wanted = reference or self.reference
        return next(
            item
            for item in self.listed(limit=100)["dossiers"]
            if item["tender_reference"] == wanted
        )

    def home_of(self, client: TestClient, **params) -> dict:
        response = client.get("/home", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]

    def pipeline_run(self, reference: str, **values) -> None:
        self.pipeline.save_run(
            _pipeline_run(f"RUN-{reference}", tender_reference=reference, **values)
        )

    def offer(self, reference: str, supplier: str) -> None:
        connection = self.database.connect()
        try:
            connection.execute(
                "INSERT INTO gmail_supplier_responses VALUES (?, ?, ?, ?, 'extracted', '{}', ?, ?)",
                (f"R-{supplier}", f"M-{supplier}", supplier, reference, "2026-12-01", "2026-12-01"),
            )
            connection.commit()
        finally:
            connection.close()

    def write_document(self) -> str:
        base = f"/procurement/sessions/{self.session.session_id}/ai"
        response = self.buyer.post(f"{base}/generations")
        self.assertEqual(response.status_code, 200, response.text)
        return self.repository.list_runs(self.session.session_id)[0].generation_id

    def submit(self) -> str:
        generation = self.write_document()
        base = f"/procurement/sessions/{self.session.session_id}/ai/specifications"
        response = self.buyer.post(f"{base}/{generation}/submit")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]["validation_id"]

    def decide(self, validation_id: str, status: str, comments: str = "") -> None:
        response = self.validator.post(
            f"/validation/{validation_id}/decision",
            json={"status": status, "comments": comments},
        )
        self.assertEqual(response.status_code, 200, response.text)

    def save_as_tender(self) -> None:
        generation = self.repository.list_runs(self.session.session_id)[0].generation_id
        response = self.buyer.post(
            "/tenders/generated-specification",
            json={"session_id": self.session.session_id, "generation_id": generation},
        )
        self.assertEqual(response.status_code, 200, response.text)


class RegistryTests(OverviewTestCase):
    def test_an_empty_database_gives_empty_lists(self) -> None:
        connection = self.database.connect()
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("DELETE FROM procurement_sessions")
        connection.commit()
        connection.close()
        data = self.listed()
        self.assertEqual((data["dossiers"], data["total_dossiers"]), ([], 0))
        self.assertEqual(set(data["stage_counts"].values()), {0})
        for client in (self.buyer, self.validator, self.admin):
            home = self.home_of(client)
            self.assertEqual((home["tasks"], home["unavailable"]), ([], []))

    def test_an_interview_is_listed_with_its_title_and_author(self) -> None:
        row = self.row()
        self.assertEqual(
            (row["stage"], row["next_step"], row["saved_as_tender"], row["due_at"]),
            ("drafting", "resume_interview", False, None),
        )
        self.assertEqual(row["owner_user_id"], "user-1")
        self.assertTrue(row["title"])

    def test_the_document_goes_through_the_stages(self) -> None:
        steps = [self.row()["next_step"]]
        validation_id = self.submit()
        waiting = self.row()
        steps.append(waiting["next_step"])
        self.assertEqual(waiting["action_type"], "review_validation")
        self.assertIsNotNone(waiting["due_at"])
        self.decide(validation_id, "changes_requested", "Préciser le délai.")
        self.assertEqual(self.row()["action_type"], "review_requested_changes")
        steps.append(self.row()["next_step"])
        # Writing again answers the request: its action closes, with a trace.
        second = self.submit()
        closed = self.action_records.get(f"{self.reference}:review_requested_changes")
        self.assertEqual(closed.state, TenderActionState.RESOLVED)
        self.assertTrue(closed.metadata["closed_automatically"])
        self.decide(second, "approved")
        steps.append(self.row()["next_step"])
        self.assertEqual((self.row()["stage"], self.row()["due_at"]), ("offers_expected", None))
        self.save_as_tender()
        saved = self.row()
        steps.append(saved["next_step"])
        self.assertTrue(saved["saved_as_tender"])
        self.assertEqual(
            steps,
            ["resume_interview", "decide_document", "correct_document", "save_tender", "wait_offers"],
        )
        self.offer(self.reference, "un@example.test")
        self.offer(self.reference, "deux@example.test")
        offers = self.row()
        self.assertEqual((offers["stage"], offers["offer_count"]), ("evaluation", 2))
        # The full page of the tender agrees with the list.
        self.assertEqual(
            self.lifecycle.get_lifecycle_summary(self.reference).lifecycle_status.value,
            offers["lifecycle_status"],
        )

    def test_a_workflow_request_moves_the_tender_to_validation(self) -> None:
        self.pipeline_run("AO-9", status=SupplierPipelineRunStatus.STARTED, supplier_count=0)
        self.offer("AO-9", "un@example.test")
        self.validations.create_validation_record(
            ValidationRequest(
                "x",
                "eva_central_orchestration_checkpoint",
                requested_by="x@example.test",
                metadata={"workflow_id": "w", "tender_reference": "AO-9"},
            )
        )
        self.actions.sync_generated_actions()
        row = self.row("AO-9")
        self.assertEqual((row["stage"], row["next_step"]), ("validation", "decide_supplier"))
        self.assertIsNotNone(row["due_at"])

    def test_filters_counts_and_pages_agree(self) -> None:
        for index in range(7):
            self.pipeline_run(f"AO-{index}", supplier_count=index % 2)
        everything = self.listed(limit=100)
        self.assertEqual(everything["pagination"]["total"], 8)
        self.assertEqual(sum(everything["stage_counts"].values()), 8)
        seen = []
        for offset in range(0, 8, 3):
            page = self.listed(limit=3, offset=offset)
            self.assertEqual(page["stage_counts"], everything["stage_counts"])
            seen += [row["tender_reference"] for row in page["dossiers"]]
        self.assertEqual(seen, [row["tender_reference"] for row in everything["dossiers"]])
        for stage, count in everything["stage_counts"].items():
            self.assertEqual(self.listed(stage=stage, limit=1)["pagination"]["total"], count)
        # The chart keeps its other stages while one of them is chosen.
        self.assertEqual(
            self.listed(stage="evaluation")["stage_counts"], everything["stage_counts"]
        )
        mine = self.listed(owner="me")
        self.assertEqual([row["tender_reference"] for row in mine["dossiers"]], [self.reference])
        self.assertEqual(self.listed(owner="none")["pagination"]["total"], 7)
        self.assertEqual(self.listed(client=self.validator, owner="me")["dossiers"], [])

    def test_search_reads_reference_title_and_owner_without_accents(self) -> None:
        connection = self.database.connect()
        connection.execute(
            "INSERT INTO users VALUES ('user-1','a@example.test','Éloïse Naïm','buyer',1,0,'x','x',NULL)"
        )
        connection.commit()
        connection.close()
        title = self.row()["title"]
        for search in (self.reference.lower(), title.upper(), "eloise", f"NAIM {self.reference}"):
            self.assertEqual(self.listed(search=search)["pagination"]["total"], 1, search)
        self.assertEqual(self.listed(search="introuvable")["dossiers"], [])

    def test_lateness_starts_after_the_deadline(self) -> None:
        self.submit()
        due = datetime.fromisoformat(self.row()["due_at"])
        for moment, late in ((due, False), (due + timedelta(seconds=1), True)):
            self.now = moment
            self.assertEqual(self.row()["late"], late)
            self.assertEqual(self.listed(due="late")["pagination"]["total"], int(late))
            self.assertEqual(self.listed(due="week")["pagination"]["total"], int(not late))
        self.assertEqual(self.listed(due="none")["pagination"]["total"], 0)

    def test_urgent_tenders_come_first_and_missing_values_last(self) -> None:
        self.pipeline_run("AO-OK")
        self.pipeline_run("AO-FAILED", status=SupplierPipelineRunStatus.FAILED)
        self.actions.sync_generated_actions()
        self.assertEqual(self.listed()["dossiers"][0]["tender_reference"], "AO-FAILED")
        self.assertTrue(self.row("AO-FAILED")["needs_check"])
        for descending in (False, True):
            rows = self.listed(sort="title", descending=descending)["dossiers"]
            self.assertEqual(rows[0]["tender_reference"], self.reference)

    def test_the_export_follows_the_filters_and_neutralises_formulas(self) -> None:
        for index in range(3):
            self.pipeline_run(f"=AO-{index}")
        response = self.buyer.get("/tenders/export.csv", params={"stage": "evaluation"})
        self.assertIn("text/csv", response.headers["content-type"])
        text = response.content.decode("utf-8")
        self.assertTrue(text.startswith("\ufeff"))
        rows = list(csv.reader(io.StringIO(text[1:]), delimiter=";"))
        self.assertEqual(len(rows), 4)
        self.assertEqual({row[3] for row in rows[1:]}, {"Évaluation"})
        self.assertTrue(all(row[0].startswith("'=AO-") for row in rows[1:]))
        self.assertEqual(len(rows[1:]), self.listed(stage="evaluation")["pagination"]["total"])

    def test_reading_requires_a_session(self) -> None:
        anonymous = TestClient(self.app)
        for path in ("/home", "/tenders/overview", "/tenders/export.csv", "/integrations/status"):
            self.assertEqual(anonymous.get(path).status_code, 401, path)
        for client in (self.buyer, self.validator):
            self.assertEqual(client.get("/integrations/status").status_code, 403)
        self.assertEqual(self.admin.get("/integrations/status").status_code, 200)

    def test_actions_left_open_by_an_older_version_close_at_start(self) -> None:
        self.pipeline_run("AO-FAILED", status=SupplierPipelineRunStatus.FAILED)
        self.actions.sync_generated_actions()
        self.pipeline.update_run(
            _pipeline_run("RUN-AO-FAILED", tender_reference="AO-FAILED")
        )
        with patch.object(main, "align_stored_actions", self.actions.sync_generated_actions), patch.object(
            main, "get_ai_specification_repository", lambda: self.repository
        ), patch.dict("os.environ", {"EVA_DISABLE_BACKGROUND_TASKS": "true"}):
            with TestClient(create_app()):
                pass
        action = self.action_records.get("AO-FAILED:investigate_failed_pipeline")
        self.assertEqual(action.state, TenderActionState.RESOLVED)


class ActionListTests(OverviewTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.accounts = [
            SimpleNamespace(user_id="user-1", email="procurement.user@example.test",
                            display_name="Amal", is_active=True),
            SimpleNamespace(user_id="gone", email="gone@example.test",
                            display_name="Partie", is_active=False),
        ]
        service = TenderActionOverviewService(
            self.action_records,
            self.registry,
            self.slas,
            accounts=lambda: self.accounts,
            clock=lambda: self.moment or datetime.now(UTC),
        )
        self.moment = None
        self.app.dependency_overrides[get_tender_action_overview_service] = lambda: service

    def actions_of(self, client: TestClient, **params) -> dict:
        response = client.get("/tenders/actions/overview", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]

    def test_each_person_sees_what_they_can_do_with_the_real_reference(self) -> None:
        self.submit()
        waiting = self.actions_of(self.validator)["actions"]
        self.assertEqual([row["action_type"] for row in waiting], ["review_validation"])
        self.assertEqual(waiting[0]["tender_reference"], self.reference)
        self.assertEqual(waiting[0]["title"], self.row()["title"])
        # The buyer waits for this decision: it is in the team, not in their own list.
        self.assertEqual(self.actions_of(self.buyer)["actions"], [])
        self.assertEqual(len(self.actions_of(self.buyer, scope="team")["actions"]), 1)

    def test_an_assigned_action_belongs_to_that_person(self) -> None:
        self.submit()
        action_id = f"{self.reference}:review_validation"
        self.actions.assign_action(action_id, TenderActionAssignment(assigned_to="user-1"))
        self.assertEqual(self.actions_of(self.validator)["actions"], [])
        row = self.actions_of(self.buyer)["actions"][0]
        self.assertEqual((row["assigned_name"], row["mine"]), ("Amal", True))
        self.assertEqual(self.actions_of(self.buyer)["people"], [{"user_id": "user-1", "name": "Amal"}])

    def test_filters_counts_and_one_action(self) -> None:
        self.decide(self.submit(), "changes_requested", "Préciser.")
        todo = self.actions_of(self.buyer)
        self.assertEqual([row["action_type"] for row in todo["actions"]], ["review_requested_changes"])
        self.assertEqual((todo["todo_count"], todo["late_count"]), (1, 0))
        done = self.actions_of(self.buyer, scope="team", view="done")["actions"]
        self.assertEqual([row["action_type"] for row in done], ["review_validation"])
        self.assertEqual(len(self.actions_of(self.buyer, scope="team", view="all")["actions"]), 2)
        self.assertEqual(self.actions_of(self.buyer, due="late")["actions"], [])
        self.moment = datetime.now(UTC) + timedelta(days=60)
        late = self.actions_of(self.buyer, due="late", search=self.reference.lower())
        self.assertEqual((late["pagination"]["total"], late["late_count"]), (1, 1))
        self.assertEqual(self.actions_of(self.buyer, search="inconnu")["actions"], [])
        one = self.actions_of(self.buyer, action_id=done[0]["action_id"])["actions"]
        self.assertEqual([row["action_id"] for row in one], [done[0]["action_id"]])
        self.assertFalse(one[0]["late"])

    def test_reading_requires_a_session(self) -> None:
        anonymous = TestClient(self.app)
        self.assertEqual(anonymous.get("/tenders/actions/overview").status_code, 401)


class HomeTests(OverviewTestCase):
    def test_the_server_chooses_the_content_of_each_role(self) -> None:
        validation_id = self.submit()
        buyer, validator, admin = map(self.home_of, (self.buyer, self.validator, self.admin))
        self.assertEqual(buyer["tasks"], [])  # The document waits for a validator.
        self.assertEqual([item["kind"] for item in buyer["done_today"]], ["requested"])
        [task] = validator["tasks"]
        self.assertEqual(
            (task["kind"], task["validation_id"]), ("decide_specification", validation_id)
        )
        self.assertEqual(task["due_at"], self.row()["due_at"])
        self.assertNotIn("decisions", buyer)
        self.assertNotIn("connections", validator)
        self.assertNotIn("decisions", admin)
        self.assertEqual(admin["tasks"], [])
        self.decide(validation_id, "rejected", "Hors budget.")
        self.assertEqual(self.home_of(self.validator)["tasks"], [])
        self.assertEqual(
            [item["kind"] for item in self.home_of(self.validator)["done_today"]], ["decided"]
        )
        self.assertEqual(
            [item["kind"] for item in self.home_of(self.buyer)["tasks"]], ["correct_document"]
        )

    def test_cumulated_roles_see_everything_but_never_decide_for_themselves(self) -> None:
        session_with_answers(self.sessions, user_id="manager-1", tender_reference=None)
        self.validations.create_validation_record(
            ValidationRequest("t", "x", metadata={"requested_by_user_id": "manager-1"})
        )
        home = self.home_of(self.manager)
        self.assertEqual([item["kind"] for item in home["tasks"]], ["resume_interview"])
        self.assertEqual(home["decisions"]["count"], 0)
        self.assertIn("connections", home)

    def test_home_and_registry_show_the_same_totals(self) -> None:
        for index in range(30):
            self.pipeline_run(f"AO-{index}", supplier_count=index % 3)
        home, registry = self.home_of(self.buyer), self.listed(limit=5)
        self.assertEqual(home["stages"]["team"], registry["stage_counts"])
        self.assertEqual(home["stages"]["mine"], self.listed(owner="me")["stage_counts"])

    def test_a_late_tender_without_owner_is_counted_for_every_role(self) -> None:
        """An old run nobody owns is nobody's task, but the page must know it is late."""

        self.pipeline_run("RFP-OLD", status=SupplierPipelineRunStatus.STARTED)
        self.actions.sync_generated_actions()
        self.now += timedelta(days=30)
        self.assertEqual(self.listed(due="late")["pagination"]["total"], 1)
        for client in (self.buyer, self.validator, self.admin):
            home = self.home_of(client)
            self.assertEqual(home["late"], {"team": 1, "mine": 0})
            self.assertNotIn("RFP-OLD", [task["tender_reference"] for task in home["tasks"]])

    def test_done_today_starts_at_the_reader_midnight(self) -> None:
        self.submit()
        later = (datetime.now(UTC) + timedelta(seconds=0)).isoformat()
        self.assertEqual(self.home_of(self.buyer, day_start=later)["done_today"], [])
        earlier = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        self.assertEqual(len(self.home_of(self.buyer, day_start=earlier)["done_today"]), 1)

    def test_a_decided_supplier_choice_shows_the_dossier_and_no_internal_text(self) -> None:
        validation_id = self.submit()
        self.decide(validation_id, "approved")
        connection = self.database.connect()
        connection.execute(
            "UPDATE validation_records SET request_json = json_set(request_json, "
            "'$.validation_type', 'award_recommendation', '$.summary', 'Internal text.')"
        )
        connection.commit()
        connection.close()
        [done] = self.home_of(self.validator)["done_today"]
        self.assertEqual(done["title"], self.row()["title"])

    def test_a_failure_is_said_and_never_shown_as_zero(self) -> None:
        with patch.object(self.overview, "rows", side_effect=RuntimeError("disk")), self.assertLogs(
            "src.tender.home_service", "ERROR"
        ):
            home = self.home_of(self.buyer)
        self.assertEqual(home["unavailable"], ["dossiers"])
        self.assertIsNone(home["stages"])
        self.assertIsNone(home["late"])

    def test_the_admin_sees_interrupted_services_and_unused_accesses(self) -> None:
        old = (self.now - timedelta(days=9)).isoformat()
        self.connections = [
            {"service": "gmail", "state": "interrupted", "since": old},
            {"service": "microsoft365", "state": "not_configured", "since": None},
        ]
        self.accounts = [
            SimpleNamespace(
                user_id=name, display_name=name, is_active=active, must_change_password=waiting,
                updated_at=date,
            )
            for name, active, waiting, date in (
                ("waiting", True, True, old),
                ("recent", True, True, self.now.isoformat()),
                ("closed", False, True, old),
                ("working", True, False, old),
            )
        ]
        home = self.home_of(self.admin)
        self.assertEqual({item["kind"] for item in home["tasks"]}, {"reconnect", "renew_access"})
        self.assertEqual(home["accounts"], {"active": 3, "waiting_first_login": 2})

    def test_amounts_are_added_only_when_complete_and_in_one_currency(self) -> None:
        from src.tender.home_service import _decision_figures

        def choice(price, currency="MAD"):
            return {
                "kind": "supplier_choice",
                "step": "decide",
                "proposed_supplier": "A",
                "offers": [{"supplier_name": "A", "total_price": price, "currency": currency}],
            }

        self.assertEqual(
            _decision_figures([choice(10), choice(5)])["amount"], {"total": 15, "currency": "MAD"}
        )
        self.assertIsNone(_decision_figures([choice(10), choice(None)])["amount"])
        self.assertIsNone(_decision_figures([choice(10), choice(5, "EUR")])["amount"])
        self.assertIsNone(_decision_figures([])["amount"])


class ConnectionTests(OverviewTestCase):
    settings = {
        "GOOGLE_CLIENT_ID": "id-visible-nowhere",
        "GOOGLE_CLIENT_SECRET": "secret-visible-nowhere",
        "GMAIL_OAUTH_REDIRECT_URI": "https://example.test",
    }

    def states(self, environment, available=False) -> dict:
        found = read_connections(
            self.database, environment, writer_available=lambda: available, now=self.now
        )
        self.assertNotIn("nowhere", json.dumps(found))
        return {item["service"]: item for item in found}

    def execute(self, sql: str, *values) -> None:
        connection = self.database.connect()
        connection.execute(sql, values)
        connection.commit()
        connection.close()

    def test_nothing_configured(self) -> None:
        states = self.states({})
        self.assertEqual(
            [item["state"] for item in states.values()],
            ["not_configured", "simulated", "not_configured"],
        )
        self.assertIn("GOOGLE_CLIENT_SECRET", states["gmail"]["missing"])
        self.assertEqual(self.states({}, available=True)["writing"]["state"], "configured")

    def test_gmail_states_follow_the_stored_facts(self) -> None:
        self.assertEqual(self.states(self.settings)["gmail"]["state"], "not_connected")
        self.execute(
            "INSERT INTO gmail_oauth_tokens VALUES ('t','token-visible-nowhere','s','Bearer',?,?,'{}')",
            "2026-12-01T00:00:00+00:00", "2026-12-01T00:00:00+00:00",
        )
        self.assertEqual(self.states(self.settings)["gmail"]["state"], "connected_manual")
        future = (self.now + timedelta(days=1)).isoformat()
        self.execute(
            "INSERT INTO gmail_watch_states VALUES ('me','m@example.test','t','[]','1',?,1,'x','x','{}')",
            future,
        )
        self.assertEqual(self.states(self.settings)["gmail"]["state"], "connected")
        self.execute("UPDATE gmail_watch_states SET expiration = ?", self.now.isoformat())
        gmail = self.states(self.settings)["gmail"]
        self.assertEqual((gmail["state"], gmail["account"]), ("interrupted", "m@example.test"))


if __name__ == "__main__":
    unittest.main()
