"""Choice of the supplier: the points of the document, a calculation anybody can redo."""

import json
import os
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import Mock

from fastapi.testclient import TestClient

from src.api.main import create_app
from src.api.dependencies import (
    get_approval_list_service,
    get_gmail_supplier_response_repository,
    get_offer_scoring_service,
    get_supplier_pipeline_history_repository,
    get_supplier_award_decision_service,
    get_tender_action_management_service,
    get_tender_facts_repository,
    get_validation_service,
)
from src.decision import SupplierAwardDecisionService
from src.integrations.gmail.durations import read_days, read_months
from src.integrations.gmail.models import (
    GmailSupplierEmailClassification,
    GmailSupplierResponseExtraction,
    GmailSupplierResponseField,
)
from src.integrations.gmail.supplier_response import _extract_amount, _received_at
from src.persistence import (
    EVADatabase,
    SQLiteAwardDecisionRepository,
    SQLiteGmailSupplierResponseRepository,
    SQLiteSupplierPipelineRepository,
    SQLiteValidationRepository,
)
from src.persistence.offer_score_repository import SQLiteOfferScoreRepository
from src.persistence.tender_facts_repository import SQLiteTenderFactsRepository
from src.supplier_pipeline import SupplierPipelineEvent, SupplierPipelineRun
from src.supplier_pipeline.history import SupplierPipelineRunStatus
from src.tender import TenderLifecycleService
from src.tender.offer_scoring import Entry, read_rules, score_offers
from src.tender.offer_scoring_service import OfferScoringService
from src.validation import ApprovalListService, ValidationService
from tests.auth_helpers import HEADER, PRINCIPALS, install_test_auth

AO = "AO-2026-001"
RULES = "Prix 60 %, délai 20 %, garantie 20 %."


def offer(name, *, tender=AO, at="2026-08-01", email=None, to_link=False, evidence=None, **values):
    """Return an offer as the mailbox reading stores it."""

    values = {
        "supplier_name": name,
        "supplier_email": email or f"offres@{name.lower()}.test",
        "currency": "MAD",
        "tender_reference": tender,
        **values,
    }
    evidence = {"total_price": "Total HT : …", **(evidence or {})}
    return GmailSupplierResponseExtraction(
        response_id=f"R-{name}-{at}",
        message_id=f"M-{name}-{at}",
        supplier_classification=GmailSupplierEmailClassification("M", True, 1.0, [], []),
        extracted_fields=[
            GmailSupplierResponseField(key, value, 0.9, "attachment", None, evidence.get(key, _written(value)))
            for key, value in values.items()
            if value is not None
        ],
        missing_fields=[],
        warnings=[],
        extraction_status="completed",
        created_at=f"{at}T10:00:00+00:00",
        source_message_id="M",
        requires_human_tender_assignment=to_link,
        received_at=f"{at}T09:00:00+00:00",
    )


def _written(value):
    return f"Délai : {value['value']} {value['unit']}" if isinstance(value, dict) else str(value)


def by_name(sheet):
    return {item["supplier_name"]: item for item in sheet["offers"]}


def points(item):
    return {line["criterion_id"]: line["points"] for line in item["lines"]}


class ReadingTests(unittest.TestCase):
    def test_durations_keep_their_unit(self) -> None:
        for text, days, months in (
            ("3 ans", 1095, 36),
            ("36 (trente-six) mois", 1080, 36),
            ("un an pièces et main d'œuvre", 365, 12),
            ("2 à 3 semaines", 21, 0.5),
            ("30 jours ouvrés", 42, 1),
            ({"value": 10, "unit": "business_days"}, 14, 0.3),
            ("Garantie incluse", None, None),
            (True, None, None),
            (None, None, None),
        ):
            with self.subTest(text=text):
                self.assertEqual((read_days(text), read_months(text)), (days, months))

    def test_french_prices_are_read(self) -> None:
        for text, amount in (
            ("Prix total : 45 000 MAD", 45000),
            ("Montant total HT : 45.000,00 MAD", 45000),
            ("Prix HT : 1.234.567 MAD", 1234567),
        ):
            with self.subTest(text=text):
                self.assertEqual(_extract_amount("total_price", text)[0], amount)
        self.assertIsNone(_extract_amount("total_price", "Prix total TTC : 45 000 MAD"))

    def test_the_points_come_from_the_answer(self) -> None:
        rules = read_rules(
            "Les offres sont notées sur 100 points : technique 40 %, prix 30 %, délai 15 % "
            "et délai d'intervention 15 %. Deux références exigées."
        )
        self.assertEqual(
            [(item.name, item.weight, item.kind) for item in rules.criteria],
            [
                ("Technique", 40, "human"),
                ("Prix", 30, "price"),
                ("Délai", 15, "delay"),
                ("Délai d'intervention", 15, "human"),
            ],
        )
        self.assertEqual((rules.total, rules.conditions), (100, "Deux références exigées"))

    def test_the_same_measure_is_never_counted_twice(self) -> None:
        rules = read_rules("Prix 50 %, coût 50 %")
        self.assertEqual([item.kind for item in rules.criteria], ["human", "human"])


class CalculationTests(unittest.TestCase):
    def test_points_are_proportional_and_can_be_redone(self) -> None:
        sheet = score_offers(
            read_rules(RULES),
            [
                offer("Atlas", total_price=100000, delivery_lead_time="30 jours", warranty="3 ans"),
                offer("Nador", total_price=80000, delivery_lead_time="6 semaines", warranty="12 mois"),
            ],
        )
        offers = by_name(sheet)
        # 60 × 80 000 / 100 000, 20 × 30 / 30, 20 × 36 / 36
        self.assertEqual(points(offers["Atlas"]), {"prix": 48, "delai": 20, "garantie": 20})
        # 60 × 80 000 / 80 000, 20 × 30 / 42, 20 × 12 / 36
        self.assertEqual(points(offers["Nador"]), {"prix": 60, "delai": 14.29, "garantie": 6.67})
        self.assertEqual((offers["Atlas"]["total"], offers["Nador"]["total"]), (88, 80.96))
        self.assertEqual([item["rank"] for item in sheet["offers"]], [1, 2])
        self.assertEqual(sheet["proposal"]["supplier_name"], "Atlas")
        self.assertEqual(sheet["proposal"]["status"], "ready")
        line = offers["Nador"]["lines"][1]
        self.assertEqual((line["value"], line["best"], line["source"]), (42, 30, "6 semaines"))

    def test_an_incomplete_offer_has_no_total_and_says_what_is_missing(self) -> None:
        sheet = score_offers(
            read_rules(RULES),
            [
                offer("Atlas", total_price=100000, delivery_lead_time="30 jours", warranty="3 ans"),
                offer("Nador", total_price=80000, warranty="Garantie incluse"),
            ],
        )
        nador = by_name(sheet)["Nador"]
        self.assertEqual((nador["total"], nador["rank"]), (None, None))
        self.assertEqual(nador["missing"], ["delai", "garantie"])
        reasons = {line["criterion_id"]: line["reason"] for line in nador["lines"]}
        self.assertEqual(reasons, {"prix": None, "delai": "absent", "garantie": "unreadable"})
        self.assertEqual(sheet["proposal"]["status"], "provisional")
        self.assertEqual(sheet["proposal"]["incomplete_count"], 1)

    def test_prices_that_cannot_be_compared_are_not_scored(self) -> None:
        full = {"delivery_lead_time": "30 jours", "warranty": "3 ans"}
        sheet = score_offers(
            read_rules(RULES),
            [
                offer("Atlas", total_price=100000, **full),
                offer("Euro", total_price=8000, currency="EUR", **full),
                offer("Taxe", price_including_tax=90000, **full),
                offer("Sans", total_price=70000, currency=None, **full),
            ],
        )
        reasons = {name: item["lines"][0]["reason"] for name, item in by_name(sheet).items()}
        self.assertEqual(
            reasons,
            {"Atlas": None, "Euro": "other_currency", "Taxe": "only_with_tax", "Sans": "no_currency"},
        )
        self.assertEqual(points(by_name(sheet)["Atlas"])["prix"], 60)

    def test_prices_with_tax_are_used_when_nobody_gives_another(self) -> None:
        full = {"delivery_lead_time": "30 jours", "warranty": "3 ans"}
        sheet = score_offers(
            read_rules(RULES),
            [offer(name, price_including_tax=amount, **full) for name, amount in (("A", 10), ("B", 20))],
        )
        self.assertEqual(sheet["price_basis"], "ttc")
        self.assertEqual(points(by_name(sheet)["B"])["prix"], 30)
        # An amount entered without tax is not mixed with them.
        entry = Entry("price", {"amount": 8, "basis": "ht", "currency": "MAD"}, "devis", "Amal", "x")
        sheet = score_offers(
            read_rules(RULES),
            [offer("A", price_including_tax=10, **full), offer("B", **full)],
            {"R-B-2026-08-01": {"price": entry}},
        )
        self.assertEqual(by_name(sheet)["B"]["lines"][0]["reason"], "entry_outdated")

    def test_doubtful_situations_are_signalled(self) -> None:
        full = {"delivery_lead_time": "30 jours", "warranty": "3 ans"}
        sheet = score_offers(
            read_rules(RULES),
            [
                offer("Atlas", total_price=100000, **full),
                offer("Nador", total_price=1000, evidence={"total_price": "Total : 1000"}, **full),
            ],
        )
        self.assertEqual(sheet["warnings"], ["tax_unclear", "price_gap"])
        alone = score_offers(read_rules(RULES), [offer("Atlas", total_price=1, **full)])
        self.assertEqual(alone["warnings"], ["single_offer"])

    def test_equal_totals_propose_nobody(self) -> None:
        full = {"total_price": 10, "delivery_lead_time": "30 jours", "warranty": "3 ans"}
        sheet = score_offers(read_rules(RULES), [offer("Atlas", **full), offer("Nador", **full)])
        self.assertEqual([item["rank"] for item in sheet["offers"]], [1, 1])
        self.assertEqual((sheet["proposal"]["status"], sheet["proposal"]["supplier_name"]), ("tie", None))

    def test_only_the_latest_priced_offer_of_a_supplier_counts(self) -> None:
        full = {"delivery_lead_time": "30 jours", "warranty": "3 ans"}
        sheet = score_offers(
            read_rules(RULES),
            [
                offer("Atlas", at="2026-08-01", total_price=100, **full),
                offer("Atlas", at="2026-08-05", total_price=90, **full),
                offer("Atlas", at="2026-08-07"),
                offer("Nador", total_price=95, to_link=True, **full),
            ],
        )
        self.assertEqual([item["response_id"] for item in sheet["offers"]], ["R-Atlas-2026-08-05"])
        self.assertEqual(
            sorted(item["reason"] for item in sheet["ignored"]), ["replaced", "replaced", "unlinked"]
        )

    def test_an_excluded_offer_no_longer_sets_the_best_price(self) -> None:
        full = {"delivery_lead_time": "30 jours", "warranty": "3 ans"}
        no = Entry("conditions", False, "Aucune référence", "Amal", "x")
        yes = Entry("conditions", True, "Deux références", "Amal", "x")
        rules = read_rules(f"{RULES} Deux références exigées.")
        offers = [offer("Atlas", total_price=100, **full), offer("Nador", total_price=50, **full)]
        self.assertEqual(by_name(score_offers(rules, offers))["Atlas"]["missing"], ["conditions"])
        sheet = score_offers(
            rules,
            offers,
            {"R-Nador-2026-08-01": {"conditions": no}, "R-Atlas-2026-08-01": {"conditions": yes}},
        )
        self.assertEqual(by_name(sheet)["Atlas"]["total"], 100)
        self.assertEqual(by_name(sheet)["Nador"]["total"], None)
        self.assertEqual(by_name(sheet)["Nador"]["excluded"]["comment"], "Aucune référence")
        self.assertEqual(sheet["proposal"]["status"], "ready")

    def test_without_valid_points_nothing_is_scored(self) -> None:
        offers = [offer("Atlas", total_price=10)]
        for text, state in ((None, "no_criteria"), ("Prix 60 %", "invalid_criteria")):
            sheet = score_offers(read_rules(text), offers)
            self.assertEqual((sheet["state"], sheet["offers"]), (state, []))
        self.assertEqual(score_offers(read_rules(RULES), [])["state"], "no_offers")


class ScoringApiTests(unittest.TestCase):
    """From the offers received to the award: only people decide."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        database = self.database = EVADatabase(os.path.join(folder.name, "test.db"))
        validations = SQLiteValidationRepository(database)
        awards = SQLiteAwardDecisionRepository(database)
        self.validations = ValidationService(validations)
        self.pipeline = SQLiteSupplierPipelineRepository(database)
        self.responses = SQLiteGmailSupplierResponseRepository(database)
        self.facts = SQLiteTenderFactsRepository(database)
        self.lifecycle = TenderLifecycleService(
            self.pipeline, awards, self.validations, self.facts
        )
        scoring = OfferScoringService(
            SQLiteOfferScoreRepository(database),
            response_repository=self.responses,
            facts_repository=self.facts,
            validation_service=self.validations,
            award_repository=awards,
        )
        approvals = ApprovalListService(
            validations,
            award_repository=awards,
            recommendation_repository=None,
            comparison_repository=None,
            offer_scoring=scoring,
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides.update(
            {
                get_offer_scoring_service: lambda: scoring,
                get_tender_facts_repository: lambda: self.facts,
                get_validation_service: lambda: self.validations,
                get_gmail_supplier_response_repository: lambda: self.responses,
                get_supplier_pipeline_history_repository: lambda: self.pipeline,
                get_tender_action_management_service: lambda: Mock(),
                get_approval_list_service: lambda: approvals,
                get_supplier_award_decision_service: lambda: SupplierAwardDecisionService(
                    self.validations, awards
                ),
            }
        )
        self.buyer, self.validator, self.other = (
            TestClient(app, headers={HEADER: name}) for name in ("buyer", "validator", "manager-two")
        )
        self.save_tender("Technique 40 %, prix 30 %, délai 15 %, garantie 15 %.")
        for item in (
            offer("Atlas", total_price=100000, delivery_lead_time="30 jours", warranty="3 ans"),
            offer("Nador", total_price=80000, delivery_lead_time="30 jours"),
        ):
            self.responses.save_response(item)

    def save_tender(self, weights: str) -> None:
        at = "2026-07-01T10:00:00+00:00"
        self.pipeline.save_run(
            SupplierPipelineRun(
                "RUN", 0, 0, 0, 0, 0, None, None, AO, None, None, False, None,
                SupplierPipelineRunStatus.STARTED, None, None, at, at,
            )
        )  # fmt: skip
        payloads = {
            "generated_tender_saved": {
                "tender_reference": AO,
                "requested_by_user_id": PRINCIPALS["buyer"].user_id,
            },
            "generated_specification_snapshot": {
                "procurement_request": {"supplier_evaluation_primary": weights}
            },
        }
        for index, (kind, payload) in enumerate(payloads.items()):
            self.pipeline.save_event(
                SupplierPipelineEvent(f"E{index}", "RUN", kind, at, index, payload)
            )

    def sheet(self) -> dict:
        reply = self.buyer.get(f"/tenders/{AO}/offer-scoring")
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()["data"]

    def enter(self, name, key, value, comment="Page 2 du devis", client=None, status=200) -> dict:
        reply = (client or self.buyer).post(
            f"/tenders/{AO}/offer-scoring/entries",
            json={
                "response_id": f"R-{name}-2026-08-01",
                "key": key,
                "value": value,
                "comment": comment,
            },
        )
        self.assertEqual(reply.status_code, status, reply.text)
        return reply.json().get("data") or reply.json()

    def ask(self, client=None, status=200) -> dict:
        reply = (client or self.buyer).post(f"/tenders/{AO}/offer-scoring/request-decision")
        self.assertEqual(reply.status_code, status, reply.text)
        return reply.json().get("data") or reply.json()

    def complete(self) -> dict:
        self.enter("Atlas", "note:technique", 16, "Répond à tout")
        self.enter("Nador", "note:technique", 10, "Écran trop petit")
        return self.enter("Nador", "warranty_months", 12)

    def test_people_complete_what_cannot_be_calculated(self) -> None:
        self.assertEqual(by_name(self.sheet())["Atlas"]["missing"], ["technique"])
        self.ask(status=400)
        sheet = self.complete()
        offers = by_name(sheet)
        # 40 × 16 / 20 + 30 × 80 000 / 100 000 + 15 + 15
        self.assertEqual(offers["Atlas"]["total"], 86)
        self.assertEqual(offers["Nador"]["total"], 70)
        entry = offers["Nador"]["lines"][3]["entry"]
        self.assertEqual((entry["by"], entry["comment"]), ("procurement.user", "Page 2 du devis"))
        # Taking a value back leaves the history in the database.
        self.assertEqual(by_name(self.enter("Nador", "warranty_months", None, ""))["Nador"]["total"], None)
        with self.database.connect() as connection:
            rows = connection.execute("SELECT count(*) FROM offer_score_entries").fetchone()[0]
        self.assertEqual(rows, 4)

    def test_impossible_values_are_refused(self) -> None:
        for key, value in (
            ("note:technique", 21),
            ("note:technique", True),
            ("note:prix", 10),
            ("price", 0),
            ("price", -5),
            ("delivery_days", 0),
            ("warranty_months", 5000),
            ("conditions", 1),
            ("total", 100),
        ):
            with self.subTest(key=key, value=value):
                self.enter("Atlas", key, value, status=400)
        self.enter("Atlas", "note:technique", 15, comment="  ", status=400)
        self.enter("Inconnu", "note:technique", 15, status=400)

    def test_only_the_buyer_of_the_tender_changes_the_scoring(self) -> None:
        self.enter("Atlas", "note:technique", 15, client=self.validator, status=403)
        self.enter("Atlas", "note:technique", 15, client=self.other, status=403)
        self.ask(self.validator, 403)
        self.ask(self.other, 403)
        reply = self.buyer.post(
            "/validation/request", json={"target_id": AO, "validation_type": "supplier_choice"}
        )
        self.assertEqual(reply.status_code, 400)

    def test_the_validator_decides_on_the_calculation_that_was_sent(self) -> None:
        self.complete()
        validation_id = self.ask()["validation_id"]
        self.assertEqual(self.lifecycle.get_lifecycle_summary(AO).lifecycle_status.value, "pending_validation")
        # Nothing moves while a decision is expected.
        self.assertEqual(self.sheet()["locked"], "pending")
        self.ask(status=409)
        self.enter("Atlas", "note:technique", 1, status=409)

        approval = self.validator.get("/validations").json()["data"]["approvals"][0]
        self.assertEqual((approval["kind"], approval["step"]), ("supplier_choice", "decide"))
        self.assertEqual(approval["proposed_supplier"], "Atlas")
        self.assertEqual(approval["requested_by_name"], "procurement.user")
        self.assertFalse(approval["offers_changed"])
        # A late offer is signalled; the calculation that was sent stays the same.
        self.responses.save_response(offer("Tardif", total_price=1))
        approval = self.validator.get("/validations").json()["data"]["approvals"][0]
        self.assertTrue(approval["offers_changed"])
        self.assertEqual(len(approval["scoring"]["offers"]), 2)

        decide = f"/validation/{validation_id}/decision"
        self.assertEqual(self.buyer.post(decide, json={"status": "approved"}).status_code, 403)
        self.assertEqual(self.validator.post(decide, json={"status": "approved"}).status_code, 200)
        self.assertEqual(self.sheet()["locked"], "decided")
        # The request stays in the list until the award is recorded.
        approval = self.validator.get("/validations").json()["data"]["approvals"][0]
        self.assertEqual((approval["validation_id"], approval["step"]), (validation_id, "award"))
        # The validator is free to choose another supplier than the proposed one.
        award = self.validator.post(
            "/supplier/award-decision",
            json={
                "validation_id": validation_id,
                "decision_status": "awarded",
                "selected_supplier_name": "Nador",
                "selected_supplier_email": "offres@nador.test",
                "comments": "Meilleur prix",
            },
        )
        self.assertEqual(award.status_code, 200, award.text)
        self.assertEqual(self.validator.get("/validations").json()["data"]["approvals"], [])
        self.assertEqual(self.lifecycle.get_lifecycle_summary(AO).lifecycle_status.value, "awarded")
        self.assertEqual(self.sheet()["locked"], "decided")
        kept = award.json()["data"]["validation_snapshot"]["request"]["eva_response"]["offer_scoring"]
        self.assertEqual(kept["proposal"]["supplier_name"], "Atlas")

    def send_by_pipeline(self, *, validation=False, status=200, **changes) -> dict:
        email = {
            "message_id": "MSG-001",
            "sender": "Rif <offres@rif.test>",
            "subject": f"Technical and financial offer for {AO}",
            "body": "Total HT : 50 000 MAD\nDélai de livraison : 20 jours\nGarantie : 24 mois",
            "received_at": "2026-08-02T09:00:00+00:00",
            "attachments": [{"filename": "offre.pdf"}],
            **changes,
        }
        reply = self.buyer.post(
            "/supplier/pipeline", json={"emails": [email], "require_validation": validation}
        )
        self.assertEqual(reply.status_code, status, reply.text)
        return reply.json()["data"]

    def test_an_offer_of_the_pipeline_is_counted_and_scored_like_the_others(self) -> None:
        self.send_by_pipeline()
        self.send_by_pipeline()  # The same email is one offer.

        rif = next(item for item in self.sheet()["offers"] if item["supplier_email"] == "offres@rif.test")
        self.assertEqual(
            {key: rif["facts"][key]["value"] for key in ("price", "delay", "warranty")},
            {"price": 50000, "delay": 20, "warranty": 24},
        )
        self.assertEqual(rif["missing"], ["technique"])
        self.assertEqual(self.facts.load(AO)[AO].offer_count, 3)
        self.assertEqual(self.lifecycle.get_lifecycle_summary(AO).supplier_count, 3)
        stored = self.responses.get_response(rif["response_id"])
        self.assertIn("Attachment offre.pdf was skipped: unavailable.", stored.warnings)

    def test_two_suppliers_may_number_their_emails_alike(self) -> None:
        self.send_by_pipeline()
        self.send_by_pipeline(sender="Souss <offres@souss.test>")
        self.assertEqual(self.facts.load(AO)[AO].offer_count, 4)

    def test_a_request_of_the_pipeline_proposes_what_the_points_propose(self) -> None:
        self.complete()
        # The former ranking only knows how complete an email is: Rif would win.
        sent = self.send_by_pipeline(validation=True)
        self.assertEqual(sent["ranking_result"]["best_supplier"]["supplier_email"], "offres@rif.test")

        approval = self.validator.get("/validations").json()["data"]["approvals"][0]
        self.assertEqual(approval["proposed_supplier"], "Atlas")
        self.assertEqual(len(approval["offers"]), 3)
        self.assertEqual(self.sheet()["locked"], "pending")
        self.ask(status=409)

    def test_a_link_made_by_a_person_survives_a_second_sending(self) -> None:
        self.send_by_pipeline()
        rif = next(
            item for item in self.responses.list_responses(limit=9, offset=0, tender_reference=AO)
            if item.message_id.startswith("pipeline:")
        )
        self.responses.save_response(replace(rif, manual_assignment={"assigned_by": "buyer"}))
        self.send_by_pipeline(body="Total HT : 1 MAD")
        self.assertEqual(
            self.responses.get_response(rif.response_id).extracted_fields, rif.extracted_fields
        )

    def test_a_refused_choice_can_be_corrected_and_asked_again(self) -> None:
        self.complete()
        first = self.ask()["validation_id"]
        reply = self.validator.post(
            f"/validation/{first}/decision", json={"status": "changes_requested", "comments": "?"}
        )
        self.assertEqual(reply.status_code, 200)
        self.assertIsNone(self.sheet()["locked"])
        self.enter("Atlas", "note:technique", 5)
        self.assertNotEqual(self.ask()["validation_id"], first)
        self.assertEqual(self.sheet()["locked"], "pending")

    def test_the_latest_saved_document_gives_the_points(self) -> None:
        self.assertEqual(len(self.sheet()["criteria"]), 4)
        self.pipeline.save_event(
            SupplierPipelineEvent(
                "E9", "RUN", "generated_specification_snapshot", "2026-07-09T10:00:00+00:00", 9,
                {"procurement_request": {"supplier_evaluation_primary": "Prix 100 %"}},
            )
        )  # fmt: skip
        sheet = self.sheet()
        self.assertEqual([item["name"] for item in sheet["criteria"]], ["Prix"])
        json.dumps(sheet, allow_nan=False)


class ReceptionDateTests(unittest.TestCase):
    def test_the_date_of_the_mail_is_kept(self) -> None:
        expected = "2026-08-01T09:00:00+00:00"
        self.assertEqual(_received_at("Sat, 01 Aug 2026 10:00:00 +0100"), expected)
        self.assertEqual(_received_at("2026-08-01T09:00:00+00:00"), expected)
        self.assertIsNone(_received_at("hier"))


if __name__ == "__main__":
    unittest.main()
