import tempfile
import unittest

from fastapi.testclient import TestClient

from src.api.main import app
from src.api.routes import get_procurement_session_service
from src.persistence import EVADatabase, SQLiteProcurementSessionRepository
from src.procurement import (
    ProcurementAnswerUpdate,
    ProcurementCheckpointConfirmation,
    ProcurementRetryRequest,
    ProcurementRevisionConflictError,
    ProcurementSessionCreate,
    ProcurementSessionService,
    ProcurementSkipRequest,
)
from tests.auth_helpers import HEADER, install_test_auth


class ProcurementSessionServiceTests(unittest.TestCase):
    def test_create_and_retrieve_session(self) -> None:
        service = ProcurementSessionService()

        result = service.create_session(ProcurementSessionCreate(user_id="buyer"))

        self.assertEqual(result.session.user_id, "buyer")
        self.assertEqual(result.session.revision_number, 1)
        self.assertEqual(result.next_question_id, "project_overview_primary")
        self.assertEqual(len(result.session.question_queue), 11)
        self.assertEqual(
            service.get_session(result.session.session_id).session_id,
            result.session.session_id,
        )

    def test_answer_update_runs_routed_agents_and_preserves_lifecycle(self) -> None:
        service = ProcurementSessionService()
        session = service.create_session().session

        first = service.submit_answer(
            session.session_id,
            ProcurementAnswerUpdate(
                expected_revision=1,
                changed_question_id="scope_primary",
                answer="Business laptops and docking stations for 25 finance analysts",
            ),
        )
        second = service.submit_answer(
            session.session_id,
            ProcurementAnswerUpdate(
                expected_revision=first.session.revision_number,
                changed_question_id="operations_primary",
                answer="Three-year warranty with next business day support",
            ),
        )

        self.assertIn("requirement_writer", second.agents_run)
        self.assertGreaterEqual(len(second.session.requirements), 1)
        self.assertGreaterEqual(len(second.session.risks), 1)
        self.assertGreater(second.session.revision_number, first.session.revision_number)

    def test_revision_conflict_blocks_stale_update(self) -> None:
        service = ProcurementSessionService()
        session = service.create_session().session
        service.submit_answer(
            session.session_id,
            ProcurementAnswerUpdate(
                expected_revision=1,
                changed_question_id="project_overview_primary",
                answer="Laptop renewal",
            ),
        )

        with self.assertRaises(ProcurementRevisionConflictError):
            service.submit_answer(
                session.session_id,
                ProcurementAnswerUpdate(
                    expected_revision=1,
                    changed_question_id="current_situation_primary",
                    answer="Finance",
                ),
            )

    def test_idempotent_answer_retry_returns_same_revision(self) -> None:
        service = ProcurementSessionService()
        session = service.create_session().session
        request = ProcurementAnswerUpdate(
            expected_revision=1,
            changed_question_id="project_overview_primary",
            answer="Laptop renewal",
            idempotency_key="answer-1",
        )

        first = service.submit_answer(session.session_id, request)
        retry = service.submit_answer(session.session_id, request)

        self.assertEqual(first.session.revision_number, retry.session.revision_number)
        self.assertEqual(first.session.answered_questions, retry.session.answered_questions)

    def test_generation_gate_returns_structured_blockers(self) -> None:
        service = ProcurementSessionService()
        session = service.create_session().session

        result = service.generate_specification(
            session.session_id,
            ProcurementRetryRequest(expected_revision=1),
        )

        self.assertFalse(result.generation_allowed)
        self.assertTrue(result.blocking_reasons)
        self.assertEqual(result.blocking_reasons[0].code, "MANDATORY_FIELD_MISSING")

    def test_checkpoint_confirmation_is_persisted(self) -> None:
        service = ProcurementSessionService()
        session = service.create_session().session

        result = service.confirm_checkpoint(
            session.session_id,
            ProcurementCheckpointConfirmation(
                expected_revision=1,
                checkpoint_id="scope_confirmation",
                confirmed_by="buyer",
                comments="Scope reviewed.",
            ),
        )

        checkpoint = next(
            item
            for item in result.session.validation_checkpoints
            if item.checkpoint_id == "scope_confirmation"
        )
        self.assertEqual(checkpoint.status.value, "confirmed")
        self.assertEqual(checkpoint.confirmed_by, "buyer")

    def test_optional_question_skip(self) -> None:
        service = ProcurementSessionService()
        session = service.create_session().session

        result = service.skip_question(
            session.session_id,
            ProcurementSkipRequest(
                expected_revision=1,
                question_id="current_situation_primary",
            ),
        )

        self.assertIn("current_situation_primary", result.session.skipped_questions)
        self.assertTrue(result.session.answered_questions["current_situation_primary"].skipped)

    def test_eleven_primary_questions_enable_generation(self) -> None:
        service = ProcurementSessionService()
        session = service.create_session().session

        self.assertEqual(len(session.question_queue), 11)
        current = session
        for question_id in current.question_queue:
            result = service.submit_answer(
                current.session_id,
                ProcurementAnswerUpdate(
                    expected_revision=current.revision_number,
                    changed_question_id=question_id,
                    answer=f"Detailed procurement information for {question_id}.",
                ),
            )
            current = result.session

        generated = service.generate_specification(
            current.session_id,
            ProcurementRetryRequest(expected_revision=current.revision_number),
        )

        self.assertTrue(generated.generation_allowed)
        self.assertEqual(generated.blocking_reasons, [])
        self.assertIsNotNone(generated.specification)

    def test_skipped_primary_question_is_explicit_open_point_not_generation_blocker(self) -> None:
        service = ProcurementSessionService()
        session = service.create_session().session
        current = session
        for question_id in current.question_queue:
            if question_id == "current_situation_primary":
                result = service.skip_question(
                    current.session_id,
                    ProcurementSkipRequest(
                        expected_revision=current.revision_number,
                        question_id=question_id,
                    ),
                )
            else:
                result = service.submit_answer(
                    current.session_id,
                    ProcurementAnswerUpdate(
                        expected_revision=current.revision_number,
                        changed_question_id=question_id,
                        answer=f"Detailed procurement information for {question_id}.",
                    ),
                )
            current = result.session

        generated = service.generate_specification(
            current.session_id,
            ProcurementRetryRequest(expected_revision=current.revision_number),
        )

        self.assertTrue(generated.generation_allowed)
        self.assertIn("current_situation_primary", generated.session.skipped_questions)

    def test_session_survives_repository_recreation_with_timeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            database_path = f"{tmp}/eva.db"
            service = ProcurementSessionService(
                SQLiteProcurementSessionRepository(EVADatabase(database_path))
            )
            session = service.create_session(ProcurementSessionCreate(user_id="buyer")).session
            updated = service.submit_answer(
                session.session_id,
                ProcurementAnswerUpdate(
                    expected_revision=1,
                    changed_question_id="project_overview_primary",
                    answer="Secure laptop procurement",
                ),
            )

            recreated = ProcurementSessionService(
                SQLiteProcurementSessionRepository(EVADatabase(database_path))
            )
            restored = recreated.get_session(session.session_id)
            timeline = recreated.timeline(session.session_id)

            self.assertEqual(restored.revision_number, updated.session.revision_number)
            self.assertGreaterEqual(len(timeline.events), 2)
            self.assertEqual(timeline.events[0].event_type, "session_created")


class ProcurementSessionAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = ProcurementSessionService()
        app.dependency_overrides[get_procurement_session_service] = lambda: self.service
        install_test_auth(app)
        self.client = TestClient(app, headers={HEADER: "manager"})

    def tearDown(self) -> None:
        app.dependency_overrides.clear()

    def test_session_api_create_update_conflict_and_timeline(self) -> None:
        create_response = self.client.post(
            "/procurement/sessions",
            json={"user_id": "buyer", "tender_reference": "RFP-SESSION-1"},
        )
        self.assertEqual(create_response.status_code, 200)
        session = create_response.json()["data"]["session"]

        update_response = self.client.patch(
            f"/procurement/sessions/{session['session_id']}/answers",
            json={
                "expected_revision": session["revision_number"],
                "changed_question_id": "project_overview_primary",
                "answer": "Secure laptop procurement",
            },
        )
        self.assertEqual(update_response.status_code, 200)
        updated_session = update_response.json()["data"]["session"]
        self.assertEqual(updated_session["answered_questions"]["project_overview_primary"]["value"], "Secure laptop procurement")

        conflict = self.client.patch(
            f"/procurement/sessions/{session['session_id']}/answers",
            json={
                "expected_revision": 1,
                "changed_question_id": "current_situation_primary",
                "answer": "IT",
            },
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["detail"]["error"], "stale_procurement_revision")

        timeline = self.client.get(
            f"/procurement/sessions/{session['session_id']}/timeline"
        )
        self.assertEqual(timeline.status_code, 200)
        self.assertGreaterEqual(len(timeline.json()["data"]["events"]), 2)

    def test_generation_api_returns_blockers(self) -> None:
        session = self.client.post("/procurement/sessions", json={}).json()["data"]["session"]

        response = self.client.post(
            f"/procurement/sessions/{session['session_id']}/generate",
            json={"expected_revision": session["revision_number"]},
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertFalse(data["generation_allowed"])
        self.assertTrue(data["blocking_reasons"])


if __name__ == "__main__":
    unittest.main()
