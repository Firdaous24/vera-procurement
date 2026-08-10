import unittest

from src.mailbox import EmailAttachment, EmailMessage, SupplierSubmission
from src.supplier_response import SupplierResponseExtractionService


class SupplierResponseExtractionTests(unittest.TestCase):
    def test_extracts_commercial_and_technical_fields(self) -> None:
        service = SupplierResponseExtractionService()
        submission = _submission()
        email = _email()

        result = service.extract(submission, email=email)
        draft = result.draft

        self.assertEqual(draft.supplier_name, "Acme Cloud")
        self.assertEqual(draft.supplier_email, "sales@acme-cloud.com")
        self.assertEqual(draft.tender_reference, "RFP-2026-IT")
        self.assertEqual(draft.commercial_info.proposed_price, 48500.0)
        self.assertEqual(draft.commercial_info.currency, "USD")
        self.assertEqual(draft.commercial_info.delivery_time, "14 days")
        self.assertEqual(draft.commercial_info.warranty, "36 months")
        self.assertEqual(
            draft.technical_info.attachment_filenames,
            [
                "Acme_Technical_Offer_RFP-2026-IT.pdf",
                "Acme_Financial_Offer_RFP-2026-IT.xlsx",
            ],
        )
        self.assertEqual(
            draft.technical_info.technical_documents,
            ["Acme_Technical_Offer_RFP-2026-IT.pdf"],
        )
        self.assertEqual(
            draft.technical_info.financial_documents,
            ["Acme_Financial_Offer_RFP-2026-IT.xlsx"],
        )
        self.assertEqual(draft.missing_information, [])
        self.assertIn("price_detected", draft.extraction_reasons)
        self.assertTrue(result.source_body_used)

    def test_extracts_from_subject_and_attachments_without_email_body(self) -> None:
        service = SupplierResponseExtractionService()
        submission = SupplierSubmission(
            message_id="MSG-002",
            supplier_name="SecureSoft",
            supplier_email="bid@securesoft.example",
            tender_reference="RFQ-2601",
            subject="Quotation for RFQ-2601 total EUR 12000 warranty 12 months",
            attachments=[
                EmailAttachment(filename="SecureSoft_commercial_offer.xlsx"),
            ],
            confidence_score=0.8,
        )

        result = service.extract(submission)

        self.assertEqual(result.draft.commercial_info.proposed_price, 12000.0)
        self.assertEqual(result.draft.commercial_info.currency, "EUR")
        self.assertEqual(result.draft.commercial_info.warranty, "12 months")
        self.assertFalse(result.source_body_used)
        self.assertIn("delivery_time", result.draft.missing_information)

    def test_tracks_missing_information(self) -> None:
        service = SupplierResponseExtractionService()
        submission = SupplierSubmission(
            message_id="MSG-003",
            supplier_name=None,
            supplier_email="unknown@example.com",
            tender_reference=None,
            subject="Proposal attached",
            attachments=[],
            confidence_score=0.5,
        )

        draft = service.extract(submission).draft

        self.assertIn("supplier_name", draft.missing_information)
        self.assertIn("tender_reference", draft.missing_information)
        self.assertIn("proposed_price", draft.missing_information)
        self.assertIn("attachments", draft.missing_information)
        self.assertLess(draft.confidence_score, 0.5)

    def test_normalizes_currency_symbols(self) -> None:
        service = SupplierResponseExtractionService()
        submission = SupplierSubmission(
            message_id="MSG-004",
            supplier_name="OfficePro",
            supplier_email="sales@officepro.example",
            tender_reference="RFQ-2026-OFFICE",
            subject="Commercial offer for RFQ-2026-OFFICE",
            attachments=[EmailAttachment(filename="OfficePro_offer.pdf")],
            confidence_score=0.7,
        )
        email = EmailMessage(
            message_id="MSG-004",
            sender="OfficePro <sales@officepro.example>",
            recipients=["procurement@example.com"],
            subject=submission.subject,
            body="Total price: € 9,750. Delivery within 3 weeks. Warranty 24 months.",
            attachments=submission.attachments,
        )

        draft = service.extract(submission, email=email).draft

        self.assertEqual(draft.commercial_info.proposed_price, 9750.0)
        self.assertEqual(draft.commercial_info.currency, "EUR")
        self.assertEqual(draft.commercial_info.delivery_time, "3 weeks")


def _submission() -> SupplierSubmission:
    return SupplierSubmission(
        message_id="MSG-001",
        supplier_name="Acme Cloud",
        supplier_email="sales@acme-cloud.com",
        tender_reference="RFP-2026-IT",
        subject="Technical and financial offer for RFP-2026-IT",
        attachments=[
            EmailAttachment(filename="Acme_Technical_Offer_RFP-2026-IT.pdf"),
            EmailAttachment(filename="Acme_Financial_Offer_RFP-2026-IT.xlsx"),
        ],
        confidence_score=1.0,
    )


def _email() -> EmailMessage:
    return EmailMessage(
        message_id="MSG-001",
        sender="Acme Cloud <sales@acme-cloud.com>",
        recipients=["procurement@example.com"],
        subject="Technical and financial offer for RFP-2026-IT",
        body=(
            "Our total proposed price is 48,500 USD. Delivery time is 14 days. "
            "Warranty period: 36 months."
        ),
        attachments=[
            EmailAttachment(filename="Acme_Technical_Offer_RFP-2026-IT.pdf"),
            EmailAttachment(filename="Acme_Financial_Offer_RFP-2026-IT.xlsx"),
        ],
    )


if __name__ == "__main__":
    unittest.main()
