"""Vague, missing and contradictory points of the interview, with their words."""

import unittest
from datetime import date

from fastapi.testclient import TestClient

from src.ai_brain.brain_service import _section_from_payload
from src.ai_brain.models import GeneratedParagraphPayload, GeneratedSectionPayload
from src.api.main import create_app
from src.api.dependencies import get_procurement_session_service
from src.procurement import (
    ProcurementAnswerInput,
    ProcurementAnswersUpdate,
    ProcurementSessionService,
)
from tests.auth_helpers import HEADER, install_test_auth

from src.procurement.models import ProcurementAnswer
from src.procurement.requirement_checks import check_requirements, vague_terms

COMPLETE = {
    "project_overview_primary": "Renouvellement des ordinateurs portables",
    "current_situation_primary": "Les postes actuels ont cinq ans.",
    "scope_primary": "Quantité demandée : 25 ordinateurs portables, dont 15 pour Casablanca et 10 pour Rabat.",
    "functional_requirements_primary": "Usages attendus : bureautique et visioconférence.",
    "technical_requirements_primary": "Windows 11 Pro, 16 Go de mémoire, disque de 512 Go.",
    "security_primary": "Chiffrement du disque et certification ISO 27001.",
    "operations_primary": "Support en français, intervention le jour ouvré suivant.",
    "commercial_primary": "Budget maximal : 450 000 MAD hors taxes.\nGarantie demandée : 36 mois.",
    "project_execution_primary": "Échéance : sous 30 jours au plus après la commande.",
    "supplier_evaluation_primary": "Technique 40 %, prix 30 %, délai 15 %, support 15 %.",
    "risks_primary": "Risques à prévenir par le fournisseur : retard de livraison.",
}


def check(**changes):
    answers = {**COMPLETE, **changes}
    return check_requirements(
        {
            key: ProcurementAnswer(value=value, skipped=not value)
            for key, value in answers.items()
            if value is not None
        },
        today=date(2026, 12, 25),
    )


def codes(**changes):
    return [item.code for item in check(**changes)]


class RequirementCheckTests(unittest.TestCase):
    def test_a_precise_file_has_no_remark(self) -> None:
        self.assertEqual(check(), [])

    def test_vague_words_are_quoted(self) -> None:
        text = "Des postes performants et modernes. Écran de 14 pouces, souris, etc."
        first, second = check(technical_requirements_primary=text)
        self.assertEqual((first.kind, first.question_id), ("vague", "technical_requirements_primary"))
        self.assertEqual(first.quote, "Des postes performants et modernes.")
        self.assertEqual(first.terms, ["performants", "modernes"])
        self.assertEqual(second.terms, ["etc"])

    def test_a_figure_makes_an_adjective_acceptable(self) -> None:
        self.assertEqual(vague_terms("Poste performant : processeur de 8 cœurs, 16 Go."), [])
        self.assertEqual(vague_terms("Livraison en 10 jours si possible."), ["si possible"])
        self.assertEqual(vague_terms("Une réponse rapide."), ["rapide"])
        self.assertEqual(vague_terms("Une réponse rapide.", strict=True), [])
        # Whole words only.
        self.assertEqual(vague_terms("Un environnement diversifié à Fastnet."), [])

    def test_what_is_missing_is_named(self) -> None:
        for change, code in (
            ({"scope_primary": "Des ordinateurs portables pour la finance."}, "no_quantity"),
            ({"commercial_primary": "Budget : 450 000 MAD.\nGarantie : 36 mois."}, "no_tax_basis"),
            ({"commercial_primary": "Budget : 450 000 MAD HT."}, "no_warranty"),
            ({"commercial_primary": "Budget : 10 MAD HT.\nGarantie complète."}, "warranty_without_duration"),
            ({"operations_primary": "Support en français."}, "support_without_delay"),
            ({"operations_primary": ""}, "no_support"),
            ({"security_primary": "Conforme aux normes en vigueur."}, "unnamed_standard"),
            ({"project_execution_primary": "Au printemps."}, "no_deadline"),
            ({"supplier_evaluation_primary": "Le meilleur rapport qualité prix."}, "no_points"),
        ):
            with self.subTest(code=code):
                self.assertEqual(codes(**change), [code])

    def test_a_question_not_reached_yet_is_not_missing(self) -> None:
        self.assertEqual(codes(operations_primary=None, commercial_primary=None), [])

    def test_contradictions_show_both_passages(self) -> None:
        (remark,) = check(operations_primary="Garantie de 2 ans, intervention sous 4 heures.")
        self.assertEqual((remark.code, remark.kind), ("different_warranties", "conflict"))
        self.assertEqual(
            {remark.question_id: remark.quote, remark.other_question_id: remark.other_quote},
            {
                "operations_primary": "Garantie de 2 ans, intervention sous 4 heures.",
                "commercial_primary": "Garantie demandée : 36 mois.",
            },
        )
        self.assertEqual(
            codes(operations_primary="Garantie de 3 ans, intervention sous 4 heures."), []
        )
        self.assertEqual(
            codes(
                project_execution_primary="Livraison sous 30 jours.",
                risks_primary="Livraison au plus tard en 60 jours.",
            ),
            ["different_delays"],
        )
        self.assertEqual(
            codes(functional_requirements_primary="40 ordinateurs pour la bureautique."),
            ["different_quantities"],
        )
        self.assertEqual(codes(functional_requirements_primary="10 ordinateurs pour Rabat."), [])

    def test_a_past_deadline_is_signalled(self) -> None:
        for text in ("Échéance : 1er février 2026.", "Pour le 01/02/2026", "Le 2026-02-01"):
            self.assertEqual(codes(project_execution_primary=text), ["past_deadline"])
        self.assertEqual(codes(project_execution_primary="Échéance : 12 mars 2027."), [])

    def test_the_server_gives_the_remarks_of_a_file_without_changing_it(self) -> None:
        service = ProcurementSessionService()
        session = service.create_session().session
        answers = {**COMPLETE, "technical_requirements_primary": "Des postes performants."}
        session = service.save_answers(
            session.session_id,
            ProcurementAnswersUpdate(
                expected_revision=session.revision_number,
                answers=[
                    ProcurementAnswerInput(question_id=key, answer=value)
                    for key, value in answers.items()
                ],
            ),
        ).session
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides[get_procurement_session_service] = lambda: service
        client = TestClient(app, headers={HEADER: "validator"})

        reply = client.get(f"/procurement/sessions/{session.session_id}/remarks")

        self.assertEqual(reply.status_code, 200, reply.text)
        (remark,) = reply.json()["data"]["remarks"]
        self.assertEqual((remark["code"], remark["terms"]), ("vague_words", ["performants"]))
        after = service.get_session(session.session_id)
        self.assertEqual(after.revision_number, session.revision_number)
        self.assertEqual(client.get("/procurement/sessions/none/remarks").status_code, 404)

    def test_a_vague_passage_of_the_ai_must_be_read_by_the_buyer(self) -> None:
        payload = GeneratedSectionPayload(
            section_type="technical_requirements",
            title="Technique",
            paragraphs=[
                GeneratedParagraphPayload(text="Le poste a 16 Go de mémoire, une souris, etc."),
                GeneratedParagraphPayload(text="Le poste a 16 Go de mémoire."),
                GeneratedParagraphPayload(text="Couleur à préciser."),
            ],
        )
        vague, precise, open_point = _section_from_payload(payload, []).paragraphs
        self.assertEqual((vague.needs_review, vague.vague_terms), (True, ["etc"]))
        self.assertEqual((precise.needs_review, precise.vague_terms), (False, []))
        self.assertEqual((open_point.needs_review, open_point.vague_terms), (True, []))


if __name__ == "__main__":
    unittest.main()
