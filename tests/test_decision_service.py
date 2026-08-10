import unittest

from src.decision import (
    AwardDecisionNotFoundError,
    AwardDecisionStatus,
    DuplicateAwardDecisionError,
    InvalidAwardDecisionError,
    PipelineValidationMismatchError,
    SupplierAwardDecision,
    SupplierAwardDecisionService,
    ValidationNotApprovedError,
    award_decision_to_dict,
)
from src.supplier_pipeline import SupplierPipelineRun, SupplierPipelineRunStatus
from src.validation import (
    ValidationDecision,
    ValidationRequest,
    ValidationService,
    ValidationStatus,
)


class SupplierAwardDecisionServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.validation_service = ValidationService()
        self.decision_service = SupplierAwardDecisionService(self.validation_service)

    def test_approved_validation_allows_final_decision(self) -> None:
        self._create_validation("VAL-001", ValidationStatus.APPROVED)

        record = self.decision_service.create_decision(
            _decision(validation_id="VAL-001"),
            decision_id="DEC-001",
        )

        self.assertEqual(record.decision_id, "DEC-001")
        self.assertEqual(record.validation_id, "VAL-001")
        self.assertEqual(record.decision_status, AwardDecisionStatus.AWARDED)
        self.assertEqual(record.validation_snapshot["status"], "approved")
        self.assertEqual(
            record.recommendation_snapshot["recommended_supplier_name"],
            "Acme Cloud",
        )

    def test_pending_validation_blocks_final_decision(self) -> None:
        self.validation_service.create_validation_record(
            _validation_request(),
            validation_id="VAL-PENDING",
        )

        with self.assertRaises(ValidationNotApprovedError):
            self.decision_service.create_decision(
                _decision(validation_id="VAL-PENDING")
            )

    def test_changes_requested_validation_blocks_final_decision(self) -> None:
        self._create_validation("VAL-CHANGES", ValidationStatus.CHANGES_REQUESTED)

        with self.assertRaises(ValidationNotApprovedError):
            self.decision_service.create_decision(
                _decision(validation_id="VAL-CHANGES")
            )

    def test_rejected_validation_blocks_final_decision(self) -> None:
        self._create_validation("VAL-REJECTED", ValidationStatus.REJECTED)

        with self.assertRaises(ValidationNotApprovedError):
            self.decision_service.create_decision(
                _decision(validation_id="VAL-REJECTED")
            )

    def test_human_can_select_supplier_different_from_eva_recommendation(self) -> None:
        self._create_validation("VAL-001", ValidationStatus.APPROVED)

        record = self.decision_service.create_decision(
            _decision(
                validation_id="VAL-001",
                selected_supplier_name="Bravo IT",
                selected_supplier_email="bid@bravo-it.com",
            )
        )

        self.assertEqual(record.selected_supplier_name, "Bravo IT")
        self.assertEqual(
            record.recommendation_snapshot["recommended_supplier_name"],
            "Acme Cloud",
        )

    def test_decision_retrieval_and_listing(self) -> None:
        self._create_validation("VAL-001", ValidationStatus.APPROVED)
        created = self.decision_service.create_decision(
            _decision(validation_id="VAL-001"),
            decision_id="DEC-001",
        )

        self.assertEqual(self.decision_service.get_decision("DEC-001"), created)
        self.assertEqual(self.decision_service.list_decisions(), [created])
        self.assertEqual(
            award_decision_to_dict(created)["decision_status"],
            "awarded",
        )

    def test_exact_retry_returns_existing_decision(self) -> None:
        self._create_validation("VAL-001", ValidationStatus.APPROVED)
        decision = _decision(validation_id="VAL-001")

        first = self.decision_service.create_decision(decision, decision_id="DEC-001")
        second = self.decision_service.create_decision(decision, decision_id="DEC-NEW")

        self.assertEqual(second, first)
        self.assertEqual(second.decision_id, "DEC-001")
        self.assertEqual(len(self.decision_service.list_decisions()), 1)

    def test_different_second_decision_is_blocked(self) -> None:
        self._create_validation("VAL-001", ValidationStatus.APPROVED)
        self.decision_service.create_decision(_decision(validation_id="VAL-001"))

        with self.assertRaises(DuplicateAwardDecisionError):
            self.decision_service.create_decision(
                _decision(
                    validation_id="VAL-001",
                    selected_supplier_name="Bravo IT",
                    selected_supplier_email="bid@bravo-it.com",
                )
            )

    def test_only_one_final_decision_per_validation(self) -> None:
        self._create_validation("VAL-001", ValidationStatus.APPROVED)

        self.decision_service.create_decision(_decision(validation_id="VAL-001"))
        self.decision_service.create_decision(_decision(validation_id="VAL-001"))

        self.assertEqual(len(self.decision_service.list_decisions()), 1)

    def test_awarded_requires_supplier_details(self) -> None:
        self._create_validation("VAL-001", ValidationStatus.APPROVED)

        with self.assertRaises(InvalidAwardDecisionError):
            self.decision_service.create_decision(
                _decision(
                    validation_id="VAL-001",
                    selected_supplier_name=None,
                    selected_supplier_email=None,
                )
            )

    def test_cancelled_and_relaunched_allow_missing_supplier_details(self) -> None:
        self._create_validation("VAL-CANCEL", ValidationStatus.APPROVED)
        self._create_validation("VAL-RELAUNCH", ValidationStatus.APPROVED)

        cancelled = self.decision_service.create_decision(
            _decision(
                validation_id="VAL-CANCEL",
                selected_supplier_name=None,
                selected_supplier_email=None,
                decision_status=AwardDecisionStatus.CANCELLED,
            )
        )
        relaunched = self.decision_service.create_decision(
            _decision(
                validation_id="VAL-RELAUNCH",
                selected_supplier_name=None,
                selected_supplier_email=None,
                decision_status=AwardDecisionStatus.TENDER_RELAUNCHED,
            )
        )

        self.assertIsNone(cancelled.selected_supplier_name)
        self.assertIsNone(relaunched.selected_supplier_email)

    def test_lookup_by_validation_id(self) -> None:
        self._create_validation("VAL-001", ValidationStatus.APPROVED)
        created = self.decision_service.create_decision(
            _decision(validation_id="VAL-001")
        )

        self.assertEqual(
            self.decision_service.get_decision_by_validation_id("VAL-001"),
            created,
        )

    def test_filter_by_tender_reference(self) -> None:
        self._create_validation(
            "VAL-001",
            ValidationStatus.APPROVED,
            tender_reference="RFP-2026-IT",
        )
        self._create_validation(
            "VAL-002",
            ValidationStatus.APPROVED,
            tender_reference="RFP-2026-HR",
        )
        first = self.decision_service.create_decision(
            _decision(validation_id="VAL-001", tender_reference="RFP-2026-IT")
        )
        self.decision_service.create_decision(
            _decision(validation_id="VAL-002", tender_reference="RFP-2026-HR")
        )

        self.assertEqual(
            self.decision_service.get_decisions_by_tender_reference("RFP-2026-IT"),
            [first],
        )

    def test_validation_snapshot_tender_reference_is_preserved(self) -> None:
        self._create_validation(
            "VAL-001",
            ValidationStatus.APPROVED,
            tender_reference="RFP-2026-FROM-VALIDATION",
        )

        record = self.decision_service.create_decision(
            _decision(validation_id="VAL-001", tender_reference="RFP-IGNORED")
        )

        self.assertEqual(record.tender_reference, "RFP-2026-FROM-VALIDATION")

    def test_pipeline_run_link_is_persisted_and_lookup_works(self) -> None:
        pipeline_repository = FakePipelineRepository()
        pipeline_repository.runs["PIPE-001"] = _pipeline_run("PIPE-001")
        decision_service = SupplierAwardDecisionService(
            self.validation_service,
            supplier_pipeline_repository=pipeline_repository,
        )
        self._create_validation(
            "VAL-001",
            ValidationStatus.APPROVED,
            pipeline_run_id="PIPE-001",
        )

        created = decision_service.create_decision(
            _decision(validation_id="VAL-001", pipeline_run_id="PIPE-001")
        )

        self.assertEqual(created.pipeline_run_id, "PIPE-001")
        self.assertEqual(
            decision_service.get_decision_by_pipeline_run_id("PIPE-001"),
            created,
        )

    def test_mismatched_pipeline_and_validation_is_blocked(self) -> None:
        pipeline_repository = FakePipelineRepository()
        pipeline_repository.runs["PIPE-001"] = _pipeline_run("PIPE-001")
        pipeline_repository.runs["PIPE-002"] = _pipeline_run("PIPE-002")
        decision_service = SupplierAwardDecisionService(
            self.validation_service,
            supplier_pipeline_repository=pipeline_repository,
        )
        self._create_validation(
            "VAL-001",
            ValidationStatus.APPROVED,
            pipeline_run_id="PIPE-001",
        )

        with self.assertRaises(PipelineValidationMismatchError):
            decision_service.create_decision(
                _decision(validation_id="VAL-001", pipeline_run_id="PIPE-002")
            )

    def test_missing_pipeline_run_is_invalid(self) -> None:
        decision_service = SupplierAwardDecisionService(
            self.validation_service,
            supplier_pipeline_repository=FakePipelineRepository(),
        )
        self._create_validation(
            "VAL-001",
            ValidationStatus.APPROVED,
            pipeline_run_id="PIPE-001",
        )

        with self.assertRaises(InvalidAwardDecisionError):
            decision_service.create_decision(
                _decision(validation_id="VAL-001", pipeline_run_id="PIPE-001")
            )

    def test_missing_validation_record_raises(self) -> None:
        with self.assertRaises(KeyError):
            self.decision_service.create_decision(_decision(validation_id="missing"))

    def test_missing_decision_record_raises(self) -> None:
        with self.assertRaises(AwardDecisionNotFoundError):
            self.decision_service.get_decision("missing")

    def test_invalid_decision_input_raises(self) -> None:
        self._create_validation("VAL-001", ValidationStatus.APPROVED)

        with self.assertRaises(InvalidAwardDecisionError):
            self.decision_service.create_decision(
                _decision(validation_id="VAL-001", selected_supplier_name=" ")
            )

    def _create_validation(
        self,
        validation_id: str,
        status: ValidationStatus,
        tender_reference: str = "RFP-2026-IT",
        pipeline_run_id: str | None = None,
    ) -> None:
        self.validation_service.create_validation_record(
            _validation_request(
                tender_reference=tender_reference,
                pipeline_run_id=pipeline_run_id,
            ),
            validation_id=validation_id,
        )
        self.validation_service.update_validation_decision(
            validation_id,
            ValidationDecision(
                status=status,
                decided_by="procurement_manager",
                comments=f"Validation status set to {status.value}.",
            ),
        )


def _validation_request(
    tender_reference: str = "RFP-2026-IT",
    pipeline_run_id: str | None = None,
) -> ValidationRequest:
    return ValidationRequest(
        target_id="supplier:Acme Cloud",
        validation_type="supplier_award_recommendation",
        requested_by="procurement",
        eva_response={
            "ranking_result": {
                "best_supplier": {
                    "supplier_name": "Acme Cloud",
                    "supplier_email": "sales@acme-cloud.com",
                    "tender_reference": tender_reference,
                    "overall_score": 100.0,
                }
            },
            "award_recommendation": {
                "recommended_supplier_name": "Acme Cloud",
                "human_validation_required": True,
            },
        },
        metadata=(
            {"pipeline_run_id": pipeline_run_id}
            if pipeline_run_id is not None
            else {}
        ),
    )


def _decision(
    *,
    validation_id: str,
    selected_supplier_name: str | None = "Acme Cloud",
    selected_supplier_email: str | None = "sales@acme-cloud.com",
    tender_reference: str | None = "RFP-2026-IT",
    decision_status: AwardDecisionStatus = AwardDecisionStatus.AWARDED,
    pipeline_run_id: str | None = None,
) -> SupplierAwardDecision:
    return SupplierAwardDecision(
        validation_id=validation_id,
        pipeline_run_id=pipeline_run_id,
        selected_supplier_name=selected_supplier_name,
        selected_supplier_email=selected_supplier_email,
        tender_reference=tender_reference,
        decided_by="procurement_director",
        decision_status=decision_status,
        comments="Approved for award after validation.",
        metadata={"committee": "procurement"},
    )


class FakePipelineRepository:
    def __init__(self) -> None:
        self.runs: dict[str, SupplierPipelineRun] = {}

    def get_run(self, pipeline_run_id: str) -> SupplierPipelineRun | None:
        return self.runs.get(pipeline_run_id)


def _pipeline_run(pipeline_run_id: str) -> SupplierPipelineRun:
    return SupplierPipelineRun(
        pipeline_run_id=pipeline_run_id,
        email_count=1,
        procurement_email_count=1,
        detected_submission_count=1,
        ignored_email_count=0,
        supplier_count=1,
        best_supplier_name="Acme Cloud",
        best_supplier_email="sales@acme-cloud.com",
        tender_reference="RFP-2026-IT",
        ranking_snapshot={"best_supplier": {"supplier_name": "Acme Cloud"}},
        award_recommendation_snapshot={"recommended_supplier_name": "Acme Cloud"},
        validation_requested=True,
        validation_id="VAL-001",
        status=SupplierPipelineRunStatus.COMPLETED,
        error_type=None,
        error_message=None,
        created_at="2026-07-13T00:00:00+00:00",
        updated_at="2026-07-13T00:00:00+00:00",
    )


if __name__ == "__main__":
    unittest.main()
