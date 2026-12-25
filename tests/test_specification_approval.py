"""Submitting a specification version, and the single decision it receives."""

import os
import sqlite3
import tempfile
import threading
import unittest

from fastapi.testclient import TestClient

from src.ai_brain import AISpecificationRunStatus, PassageChange
from src.api.main import create_app
from src.api.dependencies import (
    get_ai_specification_repository,
    get_enterprise_ai_brain_service,
    get_procurement_session_service,
    get_supplier_award_decision_service,
    get_validation_service,
)
from src.decision import SupplierAwardDecisionService
from src.persistence import (
    EVADatabase,
    SQLiteAISpecificationRepository,
    SQLiteValidationRepository,
)
from src.validation import (
    ValidationAlreadyDecidedError,
    ValidationDecision,
    ValidationRequest,
    ValidationService,
    ValidationStatus,
)
from tests.auth_helpers import HEADER, install_test_auth
from tests.test_specification_versions import SpecificationTestCase


class ApprovalTests(SpecificationTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.brain = self.make_brain(lambda work: work())
        self.validations = ValidationService(SQLiteValidationRepository(self.database))
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_procurement_session_service] = lambda: self.sessions
        app.dependency_overrides[get_enterprise_ai_brain_service] = lambda: self.brain
        app.dependency_overrides[get_ai_specification_repository] = lambda: self.repository
        app.dependency_overrides[get_validation_service] = lambda: self.validations
        app.dependency_overrides[get_supplier_award_decision_service] = (
            lambda: SupplierAwardDecisionService(self.validations)
        )
        self.buyer, self.validator, self.admin, self.manager = (
            TestClient(app, headers={HEADER: name})
            for name in ("buyer", "validator", "admin", "manager")
        )
        self.base = f"/procurement/sessions/{self.session.session_id}/ai"
        self.first = self.start()

    def start(self) -> str:
        response = self.buyer.post(f"{self.base}/generations")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]["generation_id"]

    def submit(self, generation_id: str, client: TestClient | None = None):
        return (client or self.buyer).post(
            f"{self.base}/specifications/{generation_id}/submit"
        )

    def submitted(self) -> str:
        response = self.submit(self.first)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]["validation_id"]

    def decide(self, validation_id: str, status: str, **body):
        return self.validator.post(
            f"/validation/{validation_id}/decision", json={"status": status, **body}
        )

    def test_the_approved_version_says_who_and_when(self) -> None:
        validation_id = self.submitted()
        run = self.repository.get_run(self.first)
        self.assertEqual(run.status, AISpecificationRunStatus.SUBMITTED)
        self.assertEqual(run.submitted_by_name, "procurement.user")
        request = self.validations.get_validation_record(validation_id).request
        self.assertEqual(request.target_id, self.first)
        self.assertEqual(request.metadata["version_number"], 1)

        response = self.decide(
            validation_id,
            "approved",
            decided_by="forged",
            metadata={"decided_by_user_id": "forged"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        decision = response.json()["data"]["decision"]
        self.assertEqual(
            (decision["decided_by_user_id"], decision["decided_by_name"]),
            ("reviewer-1", "procurement.reviewer"),
        )
        self.assertEqual(decision["metadata"]["decided_by_user_id"], "reviewer-1")
        stored = self.buyer.get(f"{self.base}/specifications/{self.first}").json()["data"]
        self.assertEqual(
            (stored["status"], stored["approved_by_user_id"], stored["approved_by_name"]),
            ("approved", "reviewer-1", "procurement.reviewer"),
        )
        self.assertEqual(stored["approved_at"], decision["decided_at"])

    def test_the_old_route_follows_the_same_rules(self) -> None:
        path = f"{self.base}/specifications/{self.first}/approve"
        self.assertEqual(self.validator.post(path).status_code, 409)
        self.submitted()
        self.assertEqual(self.buyer.post(path).status_code, 403)
        self.assertEqual(self.admin.post(path).status_code, 403)
        approved = self.validator.post(path)
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["data"]["approved_by_user_id"], "reviewer-1")
        self.assertEqual(self.validator.post(path).status_code, 409)

    def test_a_submitted_version_cannot_change(self) -> None:
        self.submitted()
        passage = self.repository.get_run(self.first).specification.sections[0].paragraphs[0]
        change = {"changes": [{"paragraph_id": passage.paragraph_id, "action": "keep"}]}
        for response in (
            self.buyer.post(f"{self.base}/specifications/{self.first}/revisions", json=change),
            self.buyer.post(f"{self.base}/generations"),
            self.submit(self.first),
        ):
            self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(len(self.repository.list_runs(self.session.session_id)), 1)

    def test_a_refusal_needs_a_reason(self) -> None:
        validation_id = self.submitted()
        for status in ("rejected", "changes_requested"):
            self.assertEqual(self.decide(validation_id, status, comments="  ").status_code, 400)
        for status in ("pending", "maybe"):
            self.assertEqual(self.decide(validation_id, status, comments="x").status_code, 400)
        self.assertEqual(self.repository.get_run(self.first).status.value, "submitted")

    def test_requested_changes_lead_to_a_new_version(self) -> None:
        validation_id = self.submitted()
        reply = self.decide(validation_id, "changes_requested", comments="Précisez la garantie.")
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(self.decide(validation_id, "approved").status_code, 409)
        self.assertEqual(self.submit(self.first).status_code, 409)
        run = self.repository.get_run(self.first)
        self.assertEqual((run.status.value, run.approved_by_name), ("changes_requested", None))
        passage = run.specification.sections[0].paragraphs[0].paragraph_id
        revised = self.brain.revise_specification(
            run,
            [PassageChange(paragraph_id=passage, action="correct", text="Garantie de 36 mois.")],
            actor="buyer",
        )
        self.assertIsNone(revised.validation_id)
        second = self.submit(revised.generation_id)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertNotEqual(second.json()["data"]["validation_id"], validation_id)
        # The refused version keeps its history.
        self.assertEqual(self.repository.get_run(self.first).status.value, "changes_requested")

    def test_versions_that_cannot_be_submitted(self) -> None:
        run = self.repository.get_run(self.first)

        def refused(**changes) -> str:
            self.repository.save_run(run.model_copy(update=changes))
            response = self.submit(self.first)
            self.assertEqual(response.status_code, 409, changes)
            return response.json()["detail"]

        for status in ("in_progress", "failed", "superseded", "review_required", "approved"):
            refused(status=AISpecificationRunStatus(status))
        incomplete = run.specification.model_copy(
            update={"sections": run.specification.sections[:-1]}
        )
        self.assertIn("Sections absentes", refused(specification=incomplete))
        unchecked = run.specification.model_copy(deep=True)
        unchecked.sections[0].paragraphs[0].needs_review = True
        self.assertIn("vérifier : 1", refused(specification=unchecked))

    def test_an_older_version_cannot_be_submitted(self) -> None:
        self.start()
        self.assertEqual(self.submit(self.first).status_code, 409)

    def test_the_quality_score_is_not_a_condition(self) -> None:
        run = self.repository.get_run(self.first)
        self.repository.save_run(run.model_copy(update={"overall_quality_score": 0}))
        self.submitted()

    def test_only_the_owner_submits_and_never_decides(self) -> None:
        self.assertEqual(self.submit(self.first, self.manager).status_code, 403)
        self.assertEqual(self.submit(self.first, self.validator).status_code, 403)
        validation_id = self.submitted()
        path = f"/validation/{validation_id}/decision"
        for client in (self.buyer, self.admin):
            self.assertEqual(client.post(path, json={"status": "approved"}).status_code, 403)

    def test_a_forged_request_cannot_stand_for_a_document(self) -> None:
        response = self.buyer.post(
            "/validation/request",
            json={"target_id": self.first, "validation_type": "specification_approval"},
        )
        self.assertEqual(response.status_code, 400)

    def test_an_approved_document_does_not_award_a_contract(self) -> None:
        validation_id = self.submitted()
        self.decide(validation_id, "approved")
        response = self.validator.post(
            "/supplier/award-decision",
            json={
                "validation_id": validation_id,
                "decision_status": "awarded",
                "selected_supplier_name": "S",
                "decided_by": "x",
            },
        )
        self.assertEqual(response.status_code, 409, response.text)

    def test_only_one_of_two_simultaneous_decisions_is_kept(self) -> None:
        validation_id = self.submitted()
        barrier = threading.Barrier(2)
        results: list[object] = []

        def decide(status: ValidationStatus) -> None:
            barrier.wait()
            try:
                results.append(
                    self.validations.update_validation_decision(
                        validation_id,
                        ValidationDecision(status=status, decided_by=status.value, comments="m"),
                    )
                )
            except ValidationAlreadyDecidedError as exc:
                results.append(exc)

        threads = [
            threading.Thread(target=decide, args=(status,))
            for status in (ValidationStatus.APPROVED, ValidationStatus.REJECTED)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        self.assertEqual(
            sorted(isinstance(item, ValidationAlreadyDecidedError) for item in results),
            [False, True],
        )
        kept = self.validations.get_validation_record(validation_id)
        self.assertEqual(self.repository.get_run(self.first).status.value, kept.status.value)


class EarlierDatabaseTests(unittest.TestCase):
    def test_a_database_from_before_the_change_still_opens(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            path = os.path.join(folder, "old.db")
            EVADatabase(path)
            connection = sqlite3.connect(path)
            connection.execute("DROP TABLE schema_migrations")  # Did not exist yet.
            for column in (
                "validation_id", "submitted_at", "submitted_by_name",
                "approved_by_user_id", "approved_by_name", "approved_at",
            ):
                connection.execute(f"ALTER TABLE ai_specification_runs DROP COLUMN {column}")
            connection.execute(
                """
                INSERT INTO ai_specification_runs (
                    generation_id, session_id, tender_reference, session_revision, status,
                    generation_passes, fallback_used, version_number, change_summary, created_at
                ) VALUES ('G', 'S', 'T', 1, 'approved', 1, 0, 1, '', '2026-01-01')
                """
            )
            connection.execute(
                """
                INSERT INTO validation_records VALUES ('V', 'approved',
                    '{"target_id": "T", "validation_type": "award"}',
                    '{"status": "approved", "decided_by": "old@example.test"}',
                    '2026-01-01', '2026-01-01')
                """
            )
            connection.commit()
            connection.close()

            database = EVADatabase(path)
            run = SQLiteAISpecificationRepository(database).get_run("G")
            self.assertEqual((run.status.value, run.approved_by_name), ("approved", None))
            service = ValidationService(SQLiteValidationRepository(database))
            old = service.get_validation_record("V")
            self.assertEqual(old.decision.decided_by, "old@example.test")
            self.assertIsNone(old.decision.decided_at)
            new = service.create_validation_record(ValidationRequest("T", "award"))
            decided = service.update_validation_decision(
                new.validation_id, ValidationDecision(ValidationStatus.APPROVED, "v")
            )
            self.assertIsNotNone(decided.decision.decided_at)


if __name__ == "__main__":
    unittest.main()
