"""Reuse of approved dossiers: what is proposed, why, and what never is."""

import unittest
from types import SimpleNamespace

from src.api.dependencies import get_approved_dossier_repository
from src.persistence.approved_dossier_repository import SQLiteApprovedDossierRepository
from src.procurement.approved_dossiers import similar_dossiers
from src.procurement.models import ProcurementAnswer
from tests.test_enterprise_ai_brain import session_with_answers
from tests.test_overview import OverviewTestCase


def approved(name: str, subject: str, scope: str = "", at: str = "2026-05-01", **answers):
    values = {
        "project_overview_primary": subject,
        "scope_primary": scope,
        "commercial_primary": "Budget maximal : 90 000 MAD hors taxes.",
        "supplier_evaluation_primary": "Technique 60 %, prix 40 %.",
        **answers,
    }
    return SimpleNamespace(
        session_id=name,
        tender_reference=f"AO-{name}",
        approved_by_name="Nadia",
        approved_at=at,
        answers={key: {"value": value, "data": None} for key, value in values.items()},
    )


def find(subject: str, dossiers, **options):
    answers = {"project_overview_primary": ProcurementAnswer(value=subject)}
    return similar_dossiers(answers, dossiers, session_id="ME", **options)


DOSSIERS = [
    approved("PC", "Achat d'ordinateurs portables pour la direction financière"),
    approved("NET", "Entretien des bureaux de Rabat"),
    approved("IMP", "Remplacement des imprimantes", "12 imprimantes et 3 écrans"),
]


class SimilarityTests(unittest.TestCase):
    def names(self, *args, **options):
        return [item["tender_reference"] for item in find(*args, **options)]

    def test_the_same_kind_of_purchase_is_found_with_its_reason(self) -> None:
        (found,) = find("Un ordinateur portable par commercial", DOSSIERS)
        self.assertEqual(found["tender_reference"], "AO-PC")
        self.assertEqual(set(found["shared_words"]), {"ordinateurs", "portables"})

    def test_general_words_are_not_enough(self) -> None:
        self.assertEqual(self.names("Achat de chaises pour la direction", DOSSIERS), [])
        self.assertEqual(self.names("", DOSSIERS), [])

    def test_the_object_counts_more_than_the_details(self) -> None:
        others = [approved("BIG", "Serveurs", "2 serveurs et 1 écran"), approved("ECR", "Écrans")]
        self.assertEqual(self.names("Écrans de 27 pouces", others), ["AO-ECR", "AO-BIG"])

    def test_words_can_be_searched_by_hand(self) -> None:
        self.assertEqual(self.names("Chaises", DOSSIERS, search="entretien"), ["AO-NET"])
        self.assertEqual(self.names("Chaises", DOSSIERS, search="introuvable"), [])

    def test_figures_of_another_purchase_are_never_proposed(self) -> None:
        (found,) = find("Ordinateurs", DOSSIERS)
        self.assertEqual(set(found["answers"]), {"supplier_evaluation_primary"})

    def test_a_dossier_never_proposes_itself(self) -> None:
        self.assertEqual(self.names("Ordinateurs", [approved("ME", "Ordinateurs")]), [])


class ReuseApiTests(OverviewTestCase):
    def setUp(self) -> None:
        super().setUp()
        repository = SQLiteApprovedDossierRepository(self.database)
        self.app.dependency_overrides[get_approved_dossier_repository] = lambda: repository
        self.new = session_with_answers(self.sessions, user_id="user-1", tender_reference=None)

    def found(self, status: int = 200, client=None):
        response = (client or self.buyer).get(
            f"/procurement/sessions/{self.new.session_id}/approved-dossiers"
        )
        self.assertEqual(response.status_code, status, response.text)
        return [item["tender_reference"] for item in response.json()["data"]["dossiers"]] if status == 200 else None

    def test_only_what_was_approved_is_proposed(self) -> None:
        validation = self.submit()
        self.assertEqual(self.found(), [])
        self.decide(validation, "approved")
        self.assertEqual(self.found(), [self.reference])
        # Answers changed since then were approved by nobody.
        self.answer("security_primary", "Aucune protection.")
        self.assertEqual(self.found(), [])

    def test_a_refused_document_is_not_proposed(self) -> None:
        self.decide(self.submit(), "rejected", "Incomplet.")
        self.assertEqual(self.found(), [])

    def test_only_those_who_write_dossiers_ask_for_it(self) -> None:
        self.found(403, self.validator)


if __name__ == "__main__":
    unittest.main()
