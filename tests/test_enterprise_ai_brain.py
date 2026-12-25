import tempfile
import unittest

from fastapi.testclient import TestClient

from src.ai_brain import (
    AIGenerationBlockedError,
    EnterpriseAIBrainService,
    SpecificationSectionType,
)
from src.llm import LLMClient, MockLLMProvider
from src.llm.models import LLMResponse
from src.llm.providers import BaseLLM
from src.persistence import (
    SQLiteAISpecificationRepository,
    EVADatabase,
    SQLiteProcurementLearningRepository,
    SQLiteProcurementSessionRepository,
)
from src.procurement import (
    ProcurementAnswerUpdate,
    ProcurementCheckpointConfirmation,
    ProcurementSessionCreate,
    ProcurementSessionService,
)
from src.rag.models import RetrievalResult, RetrievedEntity
from src.api.main import create_app
from src.api.dependencies import (
    get_enterprise_ai_brain_service,
    get_ai_specification_repository,
    get_procurement_learning_repository,
    get_procurement_session_service,
)
from tests.auth_helpers import HEADER, install_test_auth


class FakeRetriever:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def retrieve_complete_procurement_context(self, query: str) -> RetrievalResult:
        self.queries.append(query)
        return RetrievalResult(
            query=query,
            retrieved_nodes=[
                RetrievedEntity(
                    entity_id="TPL-IT-HARDWARE",
                    entity_type="SpecificationTemplate",
                    source_path="kb/specification_templates/it.json",
                    raw_data={"title": "IT hardware template"},
                    relevance_score=0.91,
                    match_reasons=["category match", "template relationship"],
                )
            ],
            relationship_paths=[],
            supporting_evidence=[
                "IT hardware specifications should include warranty, delivery, support, and acceptance criteria."
            ],
            source_ids=["TPL-IT-HARDWARE"],
            confidence_score=0.86,
        )


class StructuredBrainProvider(BaseLLM):
    def __init__(self, *, first_response: str | None = None) -> None:
        self.first_response = first_response
        self.calls: list[str] = []

    def generate(self, prompt_package):
        self.calls.append(prompt_package.full_prompt)
        text = self.first_response
        if text is not None:
            self.first_response = None
        else:
            text = self._response_for_prompt(prompt_package.full_prompt)
        return LLMResponse(
            generated_text=text,
            provider="structured-test",
            model="structured-model",
            usage={"input_tokens": 10, "output_tokens": 20, "total_tokens": 30},
            latency=0.0,
            timestamp="2026-07-30T00:00:00+00:00",
        )

    def health_check(self) -> bool:
        return True

    def _response_for_prompt(self, text: str) -> str:
        if "quality_score" in text or "Review this generated section" in text:
            return (
                '{"quality_score":92,"rewrite_required":false,'
                '"issues":[],"strengths":["clear"],"confidence":0.91}'
            )
        if "Original section" in text:
            section_type = _section_type_from_prompt(text)
        else:
            section_type = _section_type_from_prompt(text)
        return (
            '{"section_type":"'
            + section_type
            + '","title":"Structured Section","paragraphs":['
            '{"text":"The supplier shall provide measurable commitments supported by evidence and acceptance checks.",'
            '"evidence_source_ids":["TPL-IT-HARDWARE"],"confidence":0.9}],'
            '"requirements":["Measurable commitment"],'
            '"evidence_source_ids":["TPL-IT-HARDWARE"],'
            '"assumptions_used":["Human review remains required"],'
            '"confidence":0.9,"unresolved_questions":[]}'
        )


class EnterpriseAIBrainTests(unittest.TestCase):
    def test_blocked_generation_does_not_call_retriever_or_llm(self) -> None:
        session = ProcurementSessionService().create_session().session
        retriever = FakeRetriever()
        provider = MockLLMProvider("{}")
        service = EnterpriseAIBrainService(
            retriever=retriever,
            llm_client=LLMClient(provider),
        )

        with self.assertRaises(AIGenerationBlockedError):
            service.generate_specification(session)

        self.assertEqual(retriever.queries, [])
        self.assertEqual(provider.calls, [])

    def test_contextual_retrieval_returns_evidence(self) -> None:
        session = session_with_answers()
        retriever = FakeRetriever()
        service = EnterpriseAIBrainService(retriever=retriever)

        evidence = service.retrieve_contextual_evidence(
            session,
            focus="technical_requirements",
        )

        self.assertTrue(retriever.queries)
        self.assertEqual(evidence[0].source_id, "TPL-IT-HARDWARE")
        self.assertGreaterEqual(evidence[0].confidence, 0.8)

    def test_dynamic_prompt_includes_session_memory_and_evidence(self) -> None:
        session = session_with_answers()
        service = EnterpriseAIBrainService(retriever=FakeRetriever())
        evidence = service.retrieve_contextual_evidence(session)

        prompt = service.build_dynamic_prompt(
            session,
            agent_name="specification_writer",
            section_type=SpecificationSectionType.TECHNICAL_REQUIREMENTS,
            evidence=evidence,
        )

        self.assertIn(session.tender_reference, prompt.user_prompt)
        self.assertIn("IT hardware template", prompt.user_prompt)
        self.assertGreater(prompt.prompt_size, 100)

    def test_generate_specification_creates_reviewed_sections(self) -> None:
        session = session_with_answers()
        service = EnterpriseAIBrainService(
            retriever=FakeRetriever(),
            llm_client=LLMClient(MockLLMProvider("Detailed AI generated section with measurable obligations, evidence-aware constraints, acceptance expectations, delivery obligations, and human validation requirements.")),
        )

        result = service.generate_specification(session)

        self.assertEqual(len(result.sections), len(SpecificationSectionType))
        self.assertIsNotNone(result.generation_id)
        self.assertEqual(result.version_number, 1)
        self.assertTrue(all(section.review is not None for section in result.sections))
        self.assertTrue(result.evidence)
        self.assertGreater(result.quality_dashboard.overall_score, 0)

    def test_structured_llm_output_is_parsed_and_metrics_persisted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session = session_with_answers()
            repository = SQLiteAISpecificationRepository(EVADatabase(f"{tmp}/eva.db"))
            provider = StructuredBrainProvider()
            service = EnterpriseAIBrainService(
                retriever=FakeRetriever(),
                llm_client=LLMClient(provider),
                specification_repository=repository,
            )

            result = service.generate_specification(session)
            persisted = repository.get_run(result.generation_id)
            metrics = repository.list_metrics(session_id=session.session_id)

            self.assertIsNotNone(persisted)
            self.assertEqual(persisted.version_number, 1)
            self.assertEqual(result.sections[0].requirements, ["Measurable commitment"])
            self.assertTrue(metrics)
            self.assertEqual(metrics[0]["session_id"], session.session_id)

    def test_malformed_llm_output_retries_repair(self) -> None:
        session = session_with_answers()
        provider = StructuredBrainProvider(first_response="not-json")
        service = EnterpriseAIBrainService(
            retriever=FakeRetriever(),
            llm_client=LLMClient(provider),
        )

        result = service.generate_specification(session)

        self.assertTrue(result.sections)
        self.assertGreater(len(provider.calls), len(SpecificationSectionType))

    def test_without_ai_the_answers_are_copied_unchanged_and_marked(self) -> None:
        session = session_with_answers()
        result = EnterpriseAIBrainService(retriever=FakeRetriever()).generate_specification(session)

        passage = result.sections[0].paragraphs[0]
        self.assertEqual(
            passage.text, session.answered_questions["project_overview_primary"].value
        )
        self.assertEqual((passage.origin, passage.needs_review), ("answers", True))
        self.assertTrue(all(len(section.paragraphs) == 1 for section in result.sections))

    def test_learning_objects_are_persisted_outside_kb(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repository = SQLiteProcurementLearningRepository(EVADatabase(f"{tmp}/eva.db"))
            session = session_with_answers()
            service = EnterpriseAIBrainService(learning_repository=repository)

            learnings = service.learn_from_session(session)
            recreated = SQLiteProcurementLearningRepository(EVADatabase(f"{tmp}/eva.db"))

            self.assertEqual(len(learnings), 2)
            self.assertEqual(recreated.count(), 2)
            self.assertEqual(len(recreated.list(session_id=session.session_id)), 2)

    def test_explainability_and_enterprise_report(self) -> None:
        session = session_with_answers()
        service = EnterpriseAIBrainService(retriever=FakeRetriever())

        explanation = service.explain_object(
            session,
            object_type="requirement",
            object_id=session.requirements[0].requirement_id,
        )
        report = service.enterprise_report([session])

        self.assertIn("because", explanation.explanation)
        self.assertTrue(explanation.evidence)
        self.assertEqual(report.total_sessions, 1)
        self.assertGreaterEqual(report.average_procurement_readiness, 0)


class EnterpriseAIBrainAPITests(unittest.TestCase):
    def test_ai_brain_api_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            database = EVADatabase(f"{tmp}/eva.db")
            ai_repository = SQLiteAISpecificationRepository(database)
            learning_repository = SQLiteProcurementLearningRepository(database)
            session_service = ProcurementSessionService(
                SQLiteProcurementSessionRepository(database)
            )
            session = session_with_answers(session_service, user_id="manager-1")
            brain = EnterpriseAIBrainService(
                retriever=FakeRetriever(),
                learning_repository=learning_repository,
                specification_repository=ai_repository,
                run_in_background=lambda work: work(),
            )
            app = create_app()
            app.dependency_overrides[get_procurement_session_service] = lambda: session_service
            app.dependency_overrides[get_enterprise_ai_brain_service] = lambda: brain
            app.dependency_overrides[get_ai_specification_repository] = lambda: ai_repository
            app.dependency_overrides[get_procurement_learning_repository] = lambda: learning_repository
            install_test_auth(app)
            client = TestClient(app, headers={HEADER: "manager"})

            spec = client.post(
                f"/procurement/sessions/{session.session_id}/ai/generate-specification"
            )
            job = client.post(
                f"/procurement/sessions/{session.session_id}/ai/generations"
            )
            quality = client.get(
                f"/procurement/sessions/{session.session_id}/ai/quality-dashboard"
            )
            learn = client.post(f"/procurement/sessions/{session.session_id}/ai/learn")
            report = client.get("/procurement/enterprise/report")

            self.assertEqual(spec.status_code, 200)
            self.assertTrue(spec.json()["data"]["generation_allowed"])
            self.assertIn("sections", spec.json()["data"])
            self.assertEqual(job.status_code, 200)
            self.assertEqual(job.json()["data"]["status"], "queued")
            job_id = job.json()["data"]["job_id"]
            generation_id = job.json()["data"]["generation_id"]
            progress = client.get(
                f"/procurement/sessions/{session.session_id}/ai/generations/{job_id}"
            )
            versions = client.get(
                f"/procurement/sessions/{session.session_id}/ai/specifications"
            )
            self.assertEqual(progress.json()["data"]["status"], "completed")
            self.assertTrue(versions.json()["data"]["specifications"])
            section_id = versions.json()["data"]["specifications"][0]["specification"]["sections"][0]["section_id"]
            review = client.post(
                f"/procurement/sessions/{session.session_id}/ai/specifications/{generation_id}/sections/{section_id}/review",
                json={"decision": "approve", "comments": "Looks good.", "reviewer_id": "reviewer"},
            )
            reviews = client.get(
                f"/procurement/sessions/{session.session_id}/ai/specifications/{generation_id}/section-reviews"
            )
            self.assertEqual(review.status_code, 200)
            self.assertEqual(reviews.status_code, 200)
            self.assertEqual(reviews.json()["data"]["section_reviews"][0]["decision"], "approve")
            self.assertEqual(quality.status_code, 200)
            self.assertIn("overall_score", quality.json()["data"])
            self.assertEqual(learn.status_code, 200)
            self.assertEqual(len(learn.json()["data"]["learning_objects"]), 2)
            learning_id = learn.json()["data"]["learning_objects"][0]["learning_id"]
            approved_learning = client.post(
                f"/procurement/learning-objects/{learning_id}/approve?reviewed_by=manager"
            )
            self.assertEqual(approved_learning.status_code, 200)
            self.assertTrue(approved_learning.json()["data"]["allowed_for_retrieval"])
            self.assertEqual(report.status_code, 200)
            self.assertEqual(report.json()["data"]["total_sessions"], 1)
            app.dependency_overrides.clear()


def session_with_answers(
    service: ProcurementSessionService | None = None,
    *,
    user_id: str = "buyer",
    tender_reference: str | None = "RFP-2026-LAPTOPS",
):
    service = service or ProcurementSessionService()
    session = service.create_session(
        ProcurementSessionCreate(
            user_id=user_id,
            tender_reference=tender_reference,
        )
    ).session
    answers = [
        ("project_overview_primary", "Finance laptop renewal for the Finance Department, owned by the Finance Operations Director, to standardize secure analyst workstations, reduce support incidents, and improve reporting continuity."),
        ("current_situation_primary", "The current mixed laptop fleet has inconsistent warranty coverage, battery degradation, slow reporting workloads, and inconsistent endpoint management. The previous lowest-price RFQ produced support gaps, and current suppliers may be invited without incumbent preference."),
        ("scope_primary", "80 business laptops with docking stations and accessories for finance analysts, controllers, and reporting managers across Casablanca headquarters and Rabat branch. Devices will be delivered, imaged, tagged, and handed over onsite for a three-year support period."),
        ("functional_requirements_primary", "The solution must support office productivity, monthly closing, financial planning, reporting, audit support, video conferencing, VPN, asset management, encrypted storage, delivery progress reporting, and serial-number asset reports."),
        ("technical_requirements_primary", "Windows 11 Pro, 32 GB RAM, 1 TB SSD, USB-C docking, Wi-Fi 6, webcam, Microsoft endpoint management compatibility, VPN, endpoint security, office suite compatibility, and smooth encrypted reporting workloads."),
        ("security_primary", "TPM, disk encryption, MFA-ready login, controlled local administrator rights, EDR compatibility, auditability through endpoint management, manufacturer authorization evidence, and no personal data hosting outside corporate systems."),
        ("operations_primary", "Preventive support, warranty case management, next business day onsite intervention for critical incidents, helpdesk escalation, delivery and warranty ticket reporting, IT handover notes, warranty certificates, asset list, and user quick-start documentation."),
        ("commercial_primary", "Maximum budget is 160000 USD. Suppliers must provide fixed unit pricing with separate lines for laptop, dock, accessories, warranty, optional items, taxes, delivery, payment after accepted delivery, and late-delivery remedies."),
        ("project_execution_primary", "Milestones include award, order confirmation, pilot delivery of ten devices, full delivery, delivery inspection, imaging validation, security configuration check, user pilot sign-off, and final acceptance within 45 days after purchase order."),
        ("supplier_evaluation_primary", "Mandatory criteria include technical compliance, delivery deadline, warranty, security certification evidence, manufacturer authorization, and comparable references. Scoring: Price 30%, technical quality 35%, delivery 15%, warranty 10%, support 10%."),
        ("risks_primary", "Late delivery could disrupt monthly closing, driver or endpoint-management incompatibility could delay rollout, and insufficient competition could reduce value for money. Mitigate through delivery evidence, compatibility checks, references, and clear warranty obligations."),
    ]
    for question_id, answer in answers:
        result = service.submit_answer(
            session.session_id,
            ProcurementAnswerUpdate(
                expected_revision=session.revision_number,
                changed_question_id=question_id,
                answer=answer,
            ),
        )
        session = result.session
    service.review_session(session.session_id, user_id="buyer")
    session = service.get_session(session.session_id)
    for checkpoint in list(session.validation_checkpoints):
        result = service.confirm_checkpoint(
            session.session_id,
            ProcurementCheckpointConfirmation(
                checkpoint_id=checkpoint.checkpoint_id,
                expected_revision=session.revision_number,
                confirmed_by="procurement_manager",
                comments="Confirmed for AI generation test.",
            ),
        )
        session = result.session
    return session


def _section_type_from_prompt(text: str) -> str:
    for section_type in SpecificationSectionType:
        if f"Target section: {section_type.value}" in text:
            return section_type.value
    return SpecificationSectionType.PROJECT_CONTEXT.value


if __name__ == "__main__":
    unittest.main()
