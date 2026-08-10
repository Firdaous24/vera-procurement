import unittest

from src.evaluation import SupplierEvaluationService
from src.supplier_response import (
    ExtractedCommercialInfo,
    ExtractedTechnicalInfo,
    SupplierResponseDraft,
)


class SupplierEvaluationTests(unittest.TestCase):
    def test_evaluates_complete_supplier_response(self) -> None:
        service = SupplierEvaluationService()

        result = service.evaluate(_complete_draft())

        self.assertEqual(result.supplier_name, "Acme Cloud")
        self.assertEqual(result.technical_score, 96.67)
        self.assertEqual(result.commercial_score, 100.0)
        self.assertEqual(result.compliance_score, 95.0)
        self.assertEqual(result.overall_score, 99.0)
        self.assertIn("Proposed price is available.", result.strengths)
        self.assertEqual(result.risks, [])
        self.assertEqual(
            result.recommendation_hint,
            "Strong candidate for detailed evaluation.",
        )

    def test_evaluates_incomplete_supplier_response_with_risks(self) -> None:
        service = SupplierEvaluationService()

        result = service.evaluate(_incomplete_draft())

        self.assertLess(result.overall_score, 50.0)
        self.assertIn("Proposed price is missing.", result.weaknesses)
        self.assertIn("Missing field: proposed_price.", result.weaknesses)
        self.assertIn(
            "Commercial comparison risk because price is missing.",
            result.risks,
        )
        self.assertEqual(
            result.recommendation_hint,
            "High-risk response; do not recommend without substantial clarification.",
        )

    def test_summary_identifies_best_supplier(self) -> None:
        service = SupplierEvaluationService()

        summary = service.summarize([_incomplete_draft(), _complete_draft()])

        self.assertEqual(len(summary.results), 2)
        self.assertEqual(summary.best_supplier_name, "Acme Cloud")
        self.assertEqual(summary.best_overall_score, 99.0)
        self.assertGreater(summary.average_overall_score, 50.0)

    def test_empty_summary(self) -> None:
        summary = SupplierEvaluationService().summarize([])

        self.assertEqual(summary.results, [])
        self.assertEqual(summary.average_overall_score, 0.0)
        self.assertIsNone(summary.best_supplier_name)
        self.assertIsNone(summary.best_overall_score)


def _complete_draft() -> SupplierResponseDraft:
    return SupplierResponseDraft(
        message_id="MSG-001",
        supplier_name="Acme Cloud",
        supplier_email="sales@acme-cloud.com",
        tender_reference="RFP-2026-IT",
        commercial_info=ExtractedCommercialInfo(
            proposed_price=48500.0,
            currency="USD",
            delivery_time="14 days",
            warranty="36 months",
        ),
        technical_info=ExtractedTechnicalInfo(
            attachment_filenames=[
                "Acme_Technical_Offer_RFP-2026-IT.pdf",
                "Acme_Financial_Offer_RFP-2026-IT.xlsx",
            ],
            technical_documents=["Acme_Technical_Offer_RFP-2026-IT.pdf"],
            financial_documents=["Acme_Financial_Offer_RFP-2026-IT.xlsx"],
        ),
        missing_information=[],
        confidence_score=0.9,
        extraction_reasons=["price_detected", "attachments_detected"],
    )


def _incomplete_draft() -> SupplierResponseDraft:
    return SupplierResponseDraft(
        message_id="MSG-002",
        supplier_name="Unknown Supplier",
        supplier_email="unknown@example.com",
        tender_reference=None,
        commercial_info=ExtractedCommercialInfo(),
        technical_info=ExtractedTechnicalInfo(),
        missing_information=[
            "tender_reference",
            "proposed_price",
            "currency",
            "delivery_time",
            "warranty",
            "attachments",
        ],
        confidence_score=0.35,
        extraction_reasons=[],
    )


if __name__ == "__main__":
    unittest.main()
