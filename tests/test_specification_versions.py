"""Writing, correcting and registering specification versions."""

import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.ai_brain import (
    AIGenerationInvalidStateError,
    AIGenerationJobStatus,
    EnterpriseAIBrainService,
    PassageChange,
    SpecificationSectionType,
    SpecificationVersionConflictError,
)
from src.api.main import create_app
from src.api.dependencies import (
    get_ai_specification_repository,
    get_enterprise_ai_brain_service,
    get_procurement_session_service,
    get_supplier_pipeline_history_repository,
)
from src.llm import LLMClient
from src.orchestrator import EVASharedState, EVAWorkflowStatus
from src.persistence import (
    EVADatabase,
    SQLiteEVAWorkflowRepository,
    SQLiteAISpecificationRepository,
    SQLiteProcurementSessionRepository,
    SQLiteSupplierPipelineRepository,
)
from src.procurement import ProcurementAnswerInput, ProcurementAnswersUpdate, ProcurementSessionService
from tests.auth_helpers import HEADER, install_test_auth
from tests.test_enterprise_ai_brain import (
    FakeRetriever,
    StructuredBrainProvider,
    session_with_answers,
)

SECTION_COUNT = len(SpecificationSectionType)


class FrenchProvider(StructuredBrainProvider):
    """Writes one recognisable French paragraph per section."""

    def __init__(self) -> None:
        super().__init__()
        self.fail_from: int | None = None
        self.on_call = lambda: None

    def generate(self, prompt_package):
        self.on_call()
        if self.fail_from is not None and len(self.calls) >= self.fail_from:
            self.calls.append(prompt_package.full_prompt)
            raise RuntimeError("provider down")
        return super().generate(prompt_package)

    def _response_for_prompt(self, text: str) -> str:
        if "Review this generated section" in text:
            return super()._response_for_prompt(text)
        payload = json.loads(super()._response_for_prompt(text))
        payload["title"] = "English title"
        payload["paragraphs"][0]["text"] = f"Le titulaire s'engage : {payload['section_type']}."
        return json.dumps(payload)


class SpecificationTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.database = EVADatabase(os.path.join(temporary.name, "test.db"))
        self.repository = SQLiteAISpecificationRepository(self.database)
        self.sessions = ProcurementSessionService(
            SQLiteProcurementSessionRepository(self.database)
        )
        self.provider = FrenchProvider()
        self.pending: list = []
        self.brain = self.make_brain()
        self.session = session_with_answers(
            self.sessions, user_id="user-1", tender_reference=None
        )

    def make_brain(self, run_in_background=None) -> EnterpriseAIBrainService:
        return EnterpriseAIBrainService(
            retriever=FakeRetriever(),
            llm_client=LLMClient(self.provider),
            specification_repository=self.repository,
            run_in_background=run_in_background or self.pending.append,
        )

    def write(self):
        job = self.brain.start_generation_job(self.session, actor="buyer@example.test")
        self.pending.pop()()
        return self.repository.get_job(job.job_id)

    def answer(self, question_id: str, text: str) -> None:
        session = self.sessions.get_session(self.session.session_id)
        self.session = self.sessions.save_answers(
            session.session_id,
            ProcurementAnswersUpdate(
                expected_revision=session.revision_number,
                answers=[ProcurementAnswerInput(question_id=question_id, answer=text)],
            ),
        ).session


class BackgroundWritingTests(SpecificationTestCase):
    def test_starting_returns_before_anything_is_written(self) -> None:
        release, finished = threading.Event(), threading.Event()
        self.provider.on_call = lambda: release.wait(10)

        def background(work) -> None:
            threading.Thread(target=lambda: (work(), finished.set()), daemon=True).start()

        job = self.make_brain(background).start_generation_job(self.session)
        self.assertEqual(job.status, AIGenerationJobStatus.QUEUED)
        self.assertIsNone(self.repository.get_job(job.job_id).specification)
        release.set()
        self.assertTrue(finished.wait(20))
        self.assertEqual(
            self.repository.get_job(job.job_id).status, AIGenerationJobStatus.COMPLETED
        )

    def test_progress_counts_the_sections_really_written(self) -> None:
        seen = []
        job = self.brain.start_generation_job(self.session)
        self.provider.on_call = lambda: seen.append(
            self.repository.get_job(job.job_id).completed_sections
        )
        self.pending.pop()()
        self.assertEqual(sorted(set(seen)), list(range(SECTION_COUNT)))
        self.assertEqual(seen, sorted(seen))

    def test_two_starts_share_one_job(self) -> None:
        first = self.brain.start_generation_job(self.session)
        second = self.brain.start_generation_job(self.session)
        self.assertEqual(first.job_id, second.job_id)
        self.assertEqual(len(self.pending), 1)

    def test_text_is_requested_in_french_with_french_titles(self) -> None:
        specification = self.write().specification
        self.assertEqual(specification.sections[0].title, "Contexte du projet")
        self.assertNotIn("English title", specification.model_dump_json())
        self.assertIn("in French", self.provider.calls[0])
        self.assertTrue(
            all(p.origin == "ai" for s in specification.sections for p in s.paragraphs)
        )

    def test_a_restart_interrupts_the_job_and_retry_keeps_finished_sections(self) -> None:
        job = self.brain.start_generation_job(self.session)
        written_before_stop = 3

        def stop_server() -> None:
            current = self.repository.get_job(job.job_id)
            if current.completed_sections == written_before_stop:
                self.repository.interrupt_active_jobs("2027-01-01T00:00:00+00:00")

        self.provider.on_call = stop_server
        self.pending.pop()()
        stopped = self.repository.get_job(job.job_id)
        self.assertEqual(stopped.status, AIGenerationJobStatus.INTERRUPTED)
        run = self.repository.get_run(job.generation_id)
        self.assertEqual((run.status.value, run.specification), ("failed", None))
        kept = {item.section_id for item in self.repository.list_sections(job.generation_id)}
        self.assertEqual(len(kept), written_before_stop)

        self.provider.on_call = lambda: None
        self.provider.calls.clear()
        self.brain.retry_generation_job(self.session, job.job_id)
        self.pending.pop()()
        done = self.repository.get_job(job.job_id)
        self.assertEqual(done.status, AIGenerationJobStatus.COMPLETED)
        self.assertEqual(len(done.specification.sections), SECTION_COUNT)
        self.assertLessEqual(kept, {item.section_id for item in done.specification.sections})
        self.assertFalse(
            any("Target section: project_context" in call for call in self.provider.calls)
        )
        self.assertEqual(done.specification.version_number, 1)

    def test_a_cancelled_job_stays_cancelled_and_leaves_no_version(self) -> None:
        job = self.brain.start_generation_job(self.session)
        self.provider.on_call = lambda: (
            self.brain.cancel_generation_job(job.job_id)
            if self.repository.get_job(job.job_id).status != AIGenerationJobStatus.CANCELLED
            else None
        )
        self.pending.pop()()
        self.assertEqual(
            self.repository.get_job(job.job_id).status, AIGenerationJobStatus.CANCELLED
        )
        self.assertIsNone(self.repository.get_run(job.generation_id).specification)
        with self.assertRaises(AIGenerationInvalidStateError):
            self.brain.cancel_generation_job(job.job_id)

    def test_an_old_thread_cannot_write_into_a_restarted_job(self) -> None:
        job = self.brain.start_generation_job(self.session)
        old = self.pending.pop()
        self.brain.cancel_generation_job(job.job_id)
        self.brain.retry_generation_job(self.session, job.job_id)
        old()
        self.assertEqual(
            self.repository.get_job(job.job_id).status, AIGenerationJobStatus.QUEUED
        )
        with self.assertRaises(AIGenerationInvalidStateError):
            self.brain.retry_generation_job(self.session, job.job_id)

    def test_retry_after_changed_answers_writes_a_new_version(self) -> None:
        job = self.brain.start_generation_job(self.session)
        self.provider.on_call = lambda: self.repository.interrupt_active_jobs("2027-01-01")
        self.pending.pop()()
        self.provider.on_call = lambda: None
        self.answer("scope_primary", "Trente ordinateurs portables pour Rabat.")
        retried = self.brain.retry_generation_job(self.session, job.job_id)
        self.assertNotEqual(retried.job_id, job.job_id)

    def test_an_ai_outage_marks_copied_answers_and_stops_insisting(self) -> None:
        self.answer("final_note", "Aucune livraison le vendredi.")
        self.answer("security_primary", " ")
        self.provider.fail_from = 2
        job = self.write()
        self.assertEqual(job.status, AIGenerationJobStatus.COMPLETED)
        self.assertEqual(len(self.provider.calls), 4)
        by_type = {item.section_type.value: item for item in job.specification.sections}
        self.assertEqual(by_type["project_context"].paragraphs[0].origin, "ai")
        scope = by_type["technical_requirements"].paragraphs[0]
        self.assertEqual((scope.origin, scope.needs_review), ("answers", True))
        self.assertEqual(
            scope.text, self.session.answered_questions["technical_requirements_primary"].value
        )
        security = by_type["security"].paragraphs[0]
        self.assertEqual((security.origin, security.needs_review), ("missing", True))
        annex = by_type["annexes"].paragraphs[0].text
        self.assertIn("Preventive support", annex)
        self.assertIn("Aucune livraison le vendredi.", annex)
        self.assertTrue(self.repository.get_run(job.generation_id).fallback_used)

    def test_a_question_left_open_is_named_beside_the_answered_ones(self) -> None:
        self.answer("current_situation_primary", "")
        self.answer("operations_primary", "")
        job = self.write()
        by_type = {item.section_type.value: item for item in job.specification.sections}
        need = by_type["business_need"].paragraphs
        self.assertEqual([item.origin for item in need], ["ai", "missing"])
        self.assertEqual(need[1].text, "À préciser : les raisons du changement.")
        self.assertTrue(need[1].needs_review)
        self.assertIn("À préciser : le support attendu.", [item.text for item in by_type["annexes"].paragraphs])
        self.assertEqual(len(by_type["evaluation"].paragraphs), 1)


class RevisionTests(SpecificationTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.first = self.repository.get_run(self.write().generation_id)

    def passage(self, run, index: int = 0):
        return run.specification.sections[index].paragraphs[0]

    def revise(self, run, *changes):
        return self.brain.revise_specification(run, list(changes), actor="buyer@example.test")

    def test_a_correction_creates_a_version_and_keeps_the_previous_one(self) -> None:
        old = self.passage(self.first)
        removed = self.passage(self.first, 1)
        second = self.revise(
            self.first,
            PassageChange(paragraph_id=old.paragraph_id, action="correct", text=" Texte à moi "),
            PassageChange(paragraph_id=removed.paragraph_id, action="remove"),
        )
        self.assertEqual((second.version_number, second.parent_generation_id),
                         (2, self.first.generation_id))
        self.assertEqual(second.specification.version_number, 2)
        self.assertEqual(second.generated_by, "buyer@example.test")
        stored = self.repository.get_run(second.generation_id)
        self.assertEqual(self.passage(stored).text, "Texte à moi")
        self.assertEqual(self.passage(stored).origin, "user")
        self.assertEqual(stored.specification.sections[1].paragraphs, [])
        previous = self.repository.get_run(self.first.generation_id)
        self.assertEqual(previous.status.value, "superseded")
        self.assertEqual(previous.specification, self.first.specification)
        self.assertEqual(
            len(self.repository.list_sections(self.first.generation_id)), SECTION_COUNT
        )

    def test_only_the_latest_version_can_be_changed(self) -> None:
        change = PassageChange(
            paragraph_id=self.passage(self.first).paragraph_id, action="keep"
        )
        self.revise(self.first, change)
        with self.assertRaises(SpecificationVersionConflictError):
            self.revise(self.first, change)
        self.assertEqual(len(self.repository.list_runs(self.session.session_id)), 2)

    def test_invalid_changes_are_refused(self) -> None:
        passage = self.passage(self.first).paragraph_id
        for changes in (
            [PassageChange(paragraph_id="unknown", action="keep")],
            [PassageChange(paragraph_id=passage, action="correct", text="  ")],
            [PassageChange(paragraph_id=passage, action="keep")] * 2,
            [
                PassageChange(paragraph_id=item.paragraph_id, action="remove")
                for section in self.first.specification.sections
                for item in section.paragraphs
            ],
        ):
            with self.assertRaises(ValueError):
                self.revise(self.first, *changes)


class SpecificationAPITests(SpecificationTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.brain = self.make_brain(lambda work: work())
        pipeline = SQLiteSupplierPipelineRepository(self.database)
        self.pipeline = pipeline
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_procurement_session_service] = lambda: self.sessions
        app.dependency_overrides[get_enterprise_ai_brain_service] = lambda: self.brain
        app.dependency_overrides[get_ai_specification_repository] = lambda: self.repository
        app.dependency_overrides[get_supplier_pipeline_history_repository] = lambda: pipeline
        self.buyer = TestClient(app, headers={HEADER: "buyer"})
        self.other = TestClient(app, headers={HEADER: "manager"})
        self.path = f"/procurement/sessions/{self.session.session_id}"

    def start(self) -> str:
        response = self.buyer.post(f"{self.path}/ai/generations")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]["generation_id"]

    def test_a_reloaded_page_finds_the_job_and_the_versions(self) -> None:
        self.assertIsNone(
            self.buyer.get(f"{self.path}/ai/generations").json()["data"]["job"]
        )
        generation_id = self.start()
        job = self.buyer.get(f"{self.path}/ai/generations").json()["data"]["job"]
        self.assertEqual((job["generation_id"], job["status"]), (generation_id, "completed"))
        self.assertEqual(len(job["sections"]), SECTION_COUNT)
        versions = self.buyer.get(
            f"{self.path}/ai/specifications", params={"include_text": False}
        ).json()["data"]["specifications"]
        self.assertEqual([item["version_number"] for item in versions], [1])
        self.assertNotIn("specification", versions[0])

    def test_other_buyers_can_read_but_not_change(self) -> None:
        generation_id = self.start()
        version = f"{self.path}/ai/specifications/{generation_id}"
        self.assertEqual(self.other.get(self.path).status_code, 200)
        self.assertEqual(self.other.get(version).status_code, 200)
        job_id = self.repository.latest_job(self.session.session_id).job_id
        refused = [
            self.other.post(f"{self.path}/ai/generations"),
            self.other.post(f"{self.path}/ai/generations/{job_id}/retry"),
            self.other.post(f"{self.path}/ai/generations/{job_id}/cancel"),
            self.other.post(
                f"{version}/revisions",
                json={"changes": [{"paragraph_id": "any", "action": "keep"}]},
            ),
            self.other.patch(
                f"{self.path}/answers/batch",
                json={
                    "expected_revision": self.session.revision_number,
                    "answers": [{"question_id": "scope_primary", "answer": "x"}],
                },
            ),
            self.other.post(
                "/tenders/generated-specification",
                json={"session_id": self.session.session_id, "generation_id": generation_id},
            ),
        ]
        self.assertEqual([item.status_code for item in refused], [403] * len(refused))

    def test_the_saved_tender_holds_the_stored_text_only(self) -> None:
        first = self.start()
        run = self.repository.get_run(first)
        passage = run.specification.sections[0].paragraphs[0].paragraph_id
        revised = self.buyer.post(
            f"{self.path}/ai/specifications/{first}/revisions",
            json={"changes": [
                {"paragraph_id": passage, "action": "correct", "text": "Phrase unique n° 4821"}
            ]},
        )
        self.assertEqual(revised.status_code, 200, revised.text)
        second = revised.json()["data"]["generation_id"]
        body = {"session_id": self.session.session_id, "generation_id": second}
        url = "/tenders/generated-specification"
        forged = self.buyer.post(url, json={**body, "specification": {"text": "forged"}})
        self.assertEqual(forged.status_code, 422)
        self.assertEqual(
            self.buyer.post(url, json={**body, "generation_id": first}).status_code, 409
        )
        saved = self.buyer.post(url, json=body)
        self.assertEqual(saved.status_code, 200, saved.text)
        data = saved.json()["data"]
        self.assertEqual(data["tender_reference"], self.session.tender_reference)
        events = self.pipeline.get_events(data["pipeline_run_id"])
        snapshot = next(
            item for item in events if item.event_type == "generated_specification_snapshot"
        ).payload["specification"]
        self.assertEqual((snapshot["generation_id"], snapshot["version_number"]), (second, 2))
        self.assertEqual(snapshot["sections"][0]["text"], "Phrase unique n° 4821")
        self.assertFalse(snapshot["sections"][0]["needs_review"])

    def test_startup_marks_a_job_left_by_a_stopped_server(self) -> None:
        self.brain = self.make_brain()
        job = self.brain.start_generation_job(self.session)
        workflows = SQLiteEVAWorkflowRepository(self.database)
        running = workflows.save_state(
            EVASharedState(
                workflow_id="WF-1",
                status=EVAWorkflowStatus.RUNNING,
                created_at="2026-12-25",
                updated_at="2026-12-25",
            )
        )
        with patch(
            "src.api.main.get_ai_specification_repository", lambda: self.repository
        ), patch("src.api.main.get_eva_workflow_repository", lambda: workflows):
            with patch.dict(os.environ, {"EVA_DISABLE_BACKGROUND_TASKS": "true"}):
                with TestClient(create_app()):
                    pass
        self.assertEqual(
            self.repository.get_job(job.job_id).status, AIGenerationJobStatus.INTERRUPTED
        )
        self.assertEqual(
            workflows.get_state(running.workflow_id).status, EVAWorkflowStatus.INTERRUPTED
        )


if __name__ == "__main__":
    unittest.main()
