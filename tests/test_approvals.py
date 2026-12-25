"""The list of decisions a validator has to take, and what a decision closes."""

import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from src.api.main import create_app
from src.api.dependencies import (
    get_approval_list_service,
    get_supplier_award_decision_service,
    get_supplier_pipeline_history_repository,
    get_tender_action_management_service,
    get_validation_service,
)
from src.decision import SupplierAwardDecisionService
from src.integrations.gmail.models import (
    GmailAwardRecommendation,
    GmailRankedSupplier,
    GmailSupplierComparison,
)
from src.persistence import (
    EVADatabase,
    SQLiteAwardDecisionRepository,
    SQLiteGmailAwardRecommendationRepository,
    SQLiteGmailSupplierComparisonRepository,
    SQLiteSupplierPipelineRepository,
    SQLiteTenderActionAuditRepository,
    SQLiteTenderActionRepository,
    SQLiteTenderSLARepository,
    SQLiteValidationRepository,
)
from src.tender import (
    TenderActionAuditService,
    TenderActionManagementService,
    TenderActionQueueService,
    TenderActionState,
    TenderLifecycleService,
    TenderRegistryService,
    TenderSLAService,
    TenderSLAStatus,
)
from src.validation import ApprovalListService, ValidationRequest, ValidationService
from tests.auth_helpers import HEADER, install_test_auth
from tests.test_api import _complete_supplier_email

T = "2026-08-01T10:00:00+00:00"


class ApprovalListTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        database = self.database = EVADatabase(os.path.join(temporary.name, "test.db"))
        validations = SQLiteValidationRepository(database)
        self.validations = ValidationService(validations)
        awards = SQLiteAwardDecisionRepository(database)
        pipeline = SQLiteSupplierPipelineRepository(database)
        actions = SQLiteTenderActionRepository(database)
        audit = TenderActionAuditService(SQLiteTenderActionAuditRepository(database))
        self.slas = TenderSLAService(
            actions, SQLiteTenderSLARepository(database), audit_service=audit
        )
        self.recommendations = SQLiteGmailAwardRecommendationRepository(database)
        self.comparisons = SQLiteGmailSupplierComparisonRepository(database)
        self.audit = audit
        self.actions = TenderActionManagementService(
            TenderActionQueueService(
                TenderRegistryService(
                    pipeline, TenderLifecycleService(pipeline, awards, self.validations)
                )
            ),
            actions,
            audit,
            self.slas,
        )
        approvals = ApprovalListService(
            validations,
            award_repository=awards,
            recommendation_repository=self.recommendations,
            comparison_repository=self.comparisons,
        )
        app = create_app()
        install_test_auth(app)
        app.dependency_overrides.update(
            {
                get_validation_service: lambda: self.validations,
                get_approval_list_service: lambda: approvals,
                get_supplier_pipeline_history_repository: lambda: pipeline,
                get_tender_action_management_service: lambda: self.actions,
                get_supplier_award_decision_service: lambda: SupplierAwardDecisionService(
                    self.validations, awards, supplier_pipeline_repository=pipeline
                ),
            }
        )
        self.buyer, self.validator, self.admin, self.manager = (
            TestClient(app, headers={HEADER: name})
            for name in ("buyer", "validator", "admin", "manager")
        )

    def listed(self, client=None, **params) -> dict:
        response = (client or self.validator).get("/validations", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]

    def supplier_choice(self) -> dict:
        response = self.buyer.post(
            "/supplier/pipeline",
            json={"emails": [_complete_supplier_email()], "require_validation": True},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]

    def request(self, target: str, **metadata) -> str:
        return self.validations.create_validation_record(
            ValidationRequest(target, "other", requested_by="x@example.test", metadata=metadata)
        ).validation_id


class ApprovalListTests(ApprovalListTestCase):
    def test_only_validators_read_the_list(self) -> None:
        self.assertEqual(self.buyer.get("/validations").status_code, 403)
        self.assertEqual(self.admin.get("/validations").status_code, 403)
        self.assertEqual(self.validator.get("/validations").status_code, 200)
        # An administrator who is also a validator may read it.
        self.assertEqual(self.manager.get("/validations").status_code, 200)

    def test_pages_have_an_exact_total_and_the_oldest_first(self) -> None:
        expected = [self.request(f"T{index}") for index in range(5)]
        seen = []
        for offset in (0, 2, 4):
            data = self.listed(limit=2, offset=offset)
            self.assertEqual(data["pagination"]["total"], 5)
            seen += [item["validation_id"] for item in data["approvals"]]
        self.assertEqual(seen, expected)
        self.assertEqual(self.listed(group="decided")["pagination"]["total"], 0)

    def test_own_requests_are_marked(self) -> None:
        self.manager.post("/validation/request", json={"target_id": "T", "validation_type": "x"})
        self.assertTrue(self.listed(self.manager)["approvals"][0]["is_own_request"])
        self.assertFalse(self.listed()["approvals"][0]["is_own_request"])

    def test_a_supplier_choice_shows_facts_and_no_score(self) -> None:
        offers = [
            GmailRankedSupplier(
                rank=rank, evaluation_id=f"E{rank}", response_id=f"R{rank}", supplier_name=name,
                supplier_email=f"{name}@example.test", normalized_score=90.0 - rank,
                mandatory_failure_count=rank - 1, total_price=1000.0 * rank, currency="MAD",
                delivery_days=30, warranty_months=24, response_completeness_score=1.0,
                ranking_reason="",
            )
            for rank, name in ((1, "Atlas"), (2, "Rif"))
        ]
        self.comparisons.save_comparison(
            GmailSupplierComparison("C", "AO-1", ["E1", "E2"], "h", offers, offers[0], "", [], T, T, T)
        )
        self.recommendations.save_recommendation(
            GmailAwardRecommendation(
                "REC", "C", "AO-1", "Atlas", "E1", "ready", "", [], ["Délai court"], [], True, T, T
            )
        )
        self.request("REC", workflow_id="W", recommendation_id="REC", tender_reference="AO-1")
        item = self.listed()["approvals"][0]
        self.assertEqual((item["kind"], item["proposed_supplier"]), ("supplier_choice", "Atlas"))
        self.assertEqual([offer["total_price"] for offer in item["offers"]], [1000.0, 2000.0])
        self.assertEqual(item["warnings"], ["Délai court"])
        self.assertNotIn("score", str(item))

    def test_the_award_follows_the_approval_and_closes_every_action(self) -> None:
        data = self.supplier_choice()
        reference = "RFP-2026-IT"
        review = f"{reference}:review_validation"
        self.assertEqual(self.actions.get_action(review).state, TenderActionState.OPEN)
        validation_id = data["validation"]["validation_id"]
        item = self.listed()["approvals"][0]
        self.assertEqual((item["step"], item["tender_reference"]), ("decide", reference))

        path = f"/validation/{validation_id}/decision"
        self.assertEqual(self.validator.post(path, json={"status": "approved"}).status_code, 200)
        closed = self.actions.get_action(review)
        self.assertEqual(closed.state, TenderActionState.RESOLVED)
        trace = self.audit.get_action_timeline(review).events
        self.assertIn(
            "procurement.reviewer@example.test",
            [event.performed_by for event in trace if event.event_type == "action_resolved"],
        )
        # The buyer reads the decision.
        seen = self.buyer.get(f"/validation/{validation_id}").json()["data"]
        self.assertEqual(seen["decision"]["decided_by_name"], "procurement.reviewer")

        item = self.listed()["approvals"][0]
        self.assertEqual((item["step"], len(item["offers"])), ("award", 1))
        award = f"{reference}:record_final_decision"
        self.assertEqual(self.actions.get_action(award).state, TenderActionState.OPEN)
        body = {
            "validation_id": validation_id,
            "pipeline_run_id": item["pipeline_run_id"],
            "decision_status": "awarded",
            "selected_supplier_name": item["offers"][0]["supplier_name"],
            "selected_supplier_email": item["offers"][0]["supplier_email"],
        }
        self.assertEqual(self.buyer.post("/supplier/award-decision", json=body).status_code, 403)
        recorded = self.validator.post("/supplier/award-decision", json=body)
        self.assertEqual(recorded.status_code, 200, recorded.text)
        self.assertEqual(self.actions.get_action(award).state, TenderActionState.RESOLVED)
        self.assertEqual(self.listed()["pagination"]["total"], 0)
        done = self.listed(group="decided")["approvals"][0]
        self.assertEqual(done["award"]["decided_by_name"], "procurement.reviewer")
        self.assertIsNone(done["step"])

    def test_a_refused_choice_leaves_the_pending_list(self) -> None:
        validation_id = self.supplier_choice()["validation"]["validation_id"]
        self.validator.post(
            f"/validation/{validation_id}/decision", json={"status": "rejected", "comments": "Non"}
        )
        self.assertEqual(self.listed()["pagination"]["total"], 0)

    def test_a_new_request_opens_the_closed_action_with_a_new_delay(self) -> None:
        first = self.supplier_choice()["validation"]["validation_id"]
        action_id = "RFP-2026-IT:review_validation"
        self.validator.post(f"/validation/{first}/decision", json={"status": "approved"})
        self.assertEqual(self.slas.get_sla(action_id).status, TenderSLAStatus.COMPLETED)
        self.supplier_choice()
        self.assertEqual(self.actions.get_action(action_id).state, TenderActionState.OPEN)
        sla = self.slas.get_sla(action_id)
        self.assertEqual((sla.status, sla.completed_at), (TenderSLAStatus.HEALTHY, None))

    def test_a_failing_action_update_does_not_hide_a_recorded_decision(self) -> None:
        validation_id = self.request("T")

        def fail(**_kwargs):
            raise RuntimeError("down")

        self.actions.sync_generated_actions = fail
        response = self.validator.post(
            f"/validation/{validation_id}/decision", json={"status": "approved"}
        )
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
