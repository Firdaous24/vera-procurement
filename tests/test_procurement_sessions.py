import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from src.api.main import app
from src.api.dependencies import get_procurement_session_service
from src.persistence import EVADatabase, SQLiteProcurementSessionRepository
from src.procurement import (
    ProcurementAnswerInput,
    ProcurementAnswersUpdate,
    ProcurementAnswerUpdate,
    ProcurementCheckpointConfirmation,
    ProcurementRetryRequest,
    ProcurementRevisionConflictError,
    ProcurementSessionCreate,
    ProcurementSessionService,
    ProcurementSkipRequest,
    TenderReferenceUnavailableError,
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

    def test_amounts_are_read_as_written_in_french(self) -> None:
        for scope, budget, data, doubtful in (
            ("25 postes", "Budget maximal : 450 000 MAD.", None, False),
            ("25 postes", "450\u202f000 DH", None, False),
            ("2 500 postes", "450 000 MAD", None, True),
            ("25 postes, livraison en 2027", "450 000 MAD", {"quantity": 25, "amount": 450000}, False),
            ("Prestation de conseil, étage 3000", "8 000 MAD", {"amount": 8000}, False),
        ):
            with self.subTest(scope=scope, budget=budget):
                service = ProcurementSessionService()
                session = service.create_session().session
                saved = service.save_answers(
                    session.session_id,
                    ProcurementAnswersUpdate(
                        expected_revision=1,
                        answers=[
                            {"question_id": "scope_primary", "answer": scope, "data": data},
                            {"question_id": "commercial_primary", "answer": budget, "data": data},
                        ],
                    ),
                ).session
                self.assertEqual(bool(saved.contradictions), doubtful)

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


def _batch(revision: int, key: str | None = None, **answers: str) -> ProcurementAnswersUpdate:
    return ProcurementAnswersUpdate(
        expected_revision=revision,
        idempotency_key=key,
        user_id="buyer",
        answers=[
            ProcurementAnswerInput(question_id=question_id, answer=answer)
            for question_id, answer in answers.items()
        ],
    )


class SavedAnswersTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.path = os.path.join(temporary.name, "test.db")
        self.service = self.open_service()
        self.year = datetime.now(UTC).year

    def open_service(self) -> ProcurementSessionService:
        return ProcurementSessionService(
            SQLiteProcurementSessionRepository(EVADatabase(self.path))
        )

    def create(self, **values: str):
        return self.service.create_session(
            ProcurementSessionCreate(user_id="buyer", **values)
        ).session

    def test_several_answers_are_saved_in_one_revision(self) -> None:
        session = self.create()
        request = _batch(1, scope_primary="25 laptops", commercial_primary="450000 MAD")
        request.answers[1].data = {"amount": 450000, "currency": "MAD"}
        request.answers.append(ProcurementAnswerInput(question_id="risks_primary", skipped=True))
        result = self.service.save_answers(session.session_id, request)

        stored = self.open_service().get_session(session.session_id)
        self.assertEqual(stored.revision_number, 2)
        self.assertEqual(stored.answered_questions["scope_primary"].value, "25 laptops")
        self.assertEqual(
            stored.answered_questions["commercial_primary"].data,
            {"amount": 450000, "currency": "MAD"},
        )
        self.assertEqual(stored.skipped_questions, ["risks_primary"])
        types = [event.event_type for event in result.audit_events[:3]]
        self.assertEqual(types, ["answer_submitted", "answer_submitted", "question_skipped"])

    def test_batch_gives_the_same_interview_as_separate_answers(self) -> None:
        answers = {"scope_primary": "25 laptops", "operations_primary": "Three-year warranty"}
        together = self.create()
        batch = self.service.save_answers(together.session_id, _batch(1, **answers)).session
        apart = self.create()
        for revision, (question_id, answer) in enumerate(answers.items(), start=1):
            single = self.service.save_answers(
                apart.session_id, _batch(revision, **{question_id: answer})
            ).session
        self.assertEqual(batch.answered_questions, single.answered_questions)
        self.assertEqual(batch.readiness, single.readiness)
        self.assertEqual(
            {item.title for item in batch.requirements},
            {item.title for item in single.requirements},
        )

    def test_a_refused_batch_stores_nothing(self) -> None:
        session = self.create()
        with self.assertRaises(ProcurementRevisionConflictError):
            self.service.save_answers(session.session_id, _batch(7, scope_primary="Late"))
        twice = _batch(1, scope_primary="One")
        twice.answers.append(ProcurementAnswerInput(question_id="scope_primary", answer="Two"))
        with self.assertRaises(ValueError):
            self.service.save_answers(session.session_id, twice)
        stored = self.service.get_session(session.session_id)
        self.assertEqual((stored.revision_number, stored.answered_questions), (1, {}))

    def test_simultaneous_saves_never_overwrite_each_other(self) -> None:
        session = self.create()

        def save(number: int) -> bool:
            try:
                self.open_service().save_answers(
                    session.session_id, _batch(1, scope_primary=f"Tab {number}")
                )
                return True
            except ProcurementRevisionConflictError:
                return False

        with ThreadPoolExecutor(6) as pool:
            outcomes = list(pool.map(save, range(6)))
        self.assertEqual(outcomes.count(True), 1)
        stored = self.service.get_session(session.session_id)
        self.assertEqual(stored.revision_number, 2)
        self.assertEqual(
            stored.answered_questions["scope_primary"].value, f"Tab {outcomes.index(True)}"
        )

    def test_repeated_requests_are_applied_once(self) -> None:
        create = ProcurementSessionCreate(user_id="buyer", idempotency_key="create-1")
        session = self.service.create_session(create).session
        self.assertEqual(
            self.service.create_session(create).session.session_id, session.session_id
        )
        request = _batch(1, "save-1", scope_primary="25 laptops")
        self.service.save_answers(session.session_id, request)
        again = self.service.save_answers(session.session_id, request)
        self.assertEqual(again.session.revision_number, 2)
        with self.assertRaises(ValueError):
            self.service.save_answers(
                session.session_id, _batch(2, "save-1", scope_primary="30 laptops")
            )
        with self.assertRaises(ValueError):
            self.service.save_answers(self.create().session_id, request)

    def test_references_are_unique_even_when_created_together(self) -> None:
        with ThreadPoolExecutor(6) as pool:
            references = list(
                pool.map(
                    lambda _: self.open_service().create_session().session.tender_reference,
                    range(12),
                )
            )
        self.assertEqual(
            sorted(references), [f"AO-{self.year}-{number:03d}" for number in range(1, 13)]
        )

    def test_numbering_continues_after_999(self) -> None:
        connection = sqlite3.connect(self.path)
        connection.execute(
            "INSERT INTO tender_references VALUES (?, NULL, '')", (f"AO-{self.year}-999",)
        )
        connection.commit()
        connection.close()
        self.assertEqual(self.create().tender_reference, f"AO-{self.year}-1000")
        self.assertEqual(self.create().tender_reference, f"AO-{self.year}-1001")

    def test_chosen_references_cannot_be_duplicated_or_imitate_assigned_ones(self) -> None:
        session = self.create(tender_reference="RFP-LAPTOPS")
        for taken in ("RFP-LAPTOPS", "rfp-laptops"):
            with self.assertRaises(TenderReferenceUnavailableError):
                self.create(tender_reference=taken)
        with self.assertRaises(ValueError):
            self.create(tender_reference=f"AO-{self.year}-500")
        self.service.claim_tender_reference("RFP-LAPTOPS", session.session_id)
        with self.assertRaises(TenderReferenceUnavailableError):
            self.service.claim_tender_reference("RFP-LAPTOPS", None)

    def test_database_from_before_this_change_opens_unchanged(self) -> None:
        old = [self.create(tender_reference=f"OLD-{number}") for number in range(2)]
        connection = sqlite3.connect(self.path)
        connection.execute("DROP TABLE tender_references")
        connection.execute("DROP TABLE schema_migrations")
        connection.execute("UPDATE procurement_sessions SET tender_reference = 'RFP-2026-DRAFT'")
        connection.commit()
        before = connection.execute("SELECT * FROM procurement_sessions").fetchall()
        self.service = self.open_service()
        self.assertEqual(self.create().tender_reference, f"AO-{self.year}-001")
        after = connection.execute(
            "SELECT * FROM procurement_sessions WHERE session_id IN (?, ?)",
            [session.session_id for session in old],
        ).fetchall()
        connection.close()
        self.assertEqual(sorted(after), sorted(before))
        with self.assertRaises(TenderReferenceUnavailableError):
            self.create(tender_reference="RFP-2026-DRAFT")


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

    def test_batch_api_reports_conflicts_and_invalid_answers(self) -> None:
        session = self.client.post("/procurement/sessions", json={}).json()["data"]["session"]
        path = f"/procurement/sessions/{session['session_id']}/answers/batch"
        answer = {"question_id": "scope_primary", "answer": "25 laptops"}
        saved = self.client.patch(path, json={"expected_revision": 1, "answers": [answer]})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["data"]["session"]["last_modified_by"], "procurement.manager@example.test")
        stale = self.client.patch(path, json={"expected_revision": 1, "answers": [answer]})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["detail"]["current_revision"], 2)
        for answers, status in (([], 422), ([{"question_id": "a b"}], 422), ([answer] * 2, 400)):
            refused = self.client.patch(path, json={"expected_revision": 2, "answers": answers})
            self.assertEqual(refused.status_code, status)
        missing = self.client.patch(
            "/procurement/sessions/unknown/answers/batch",
            json={"expected_revision": 1, "answers": [answer]},
        )
        self.assertEqual(missing.status_code, 404)

    def test_api_refuses_a_reference_used_by_another_tender(self) -> None:
        def create(reference: str) -> int:
            return self.client.post(
                "/procurement/sessions", json={"tender_reference": reference}
            ).status_code

        self.assertEqual(create("RFP-UNIQUE"), 200)
        self.assertEqual(create("RFP-UNIQUE"), 409)
        self.assertEqual(create("AO-2026-900"), 400)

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
