import unittest

from src.mailbox import (
    EmailAttachment,
    EmailMessage,
    ProcurementMailboxService,
    classify_procurement_email,
    detect_submission,
    detect_supplier,
    detect_tender_reference,
    parse_email,
)


class MailboxIntakeTests(unittest.TestCase):
    def test_parse_email_from_dict(self) -> None:
        email = parse_email(
            {
                "message_id": "MSG-001",
                "from": "Acme Cloud <sales@acme-cloud.com>",
                "recipients": "procurement@example.com",
                "subject": "Proposal for RFP-2026-IT",
                "body": "Please find our proposal attached.",
                "attachments": [
                    {
                        "filename": "technical_offer.pdf",
                        "content_type": "application/pdf",
                        "size_bytes": 1024,
                    }
                ],
            }
        )

        self.assertEqual(email.message_id, "MSG-001")
        self.assertEqual(email.sender, "Acme Cloud <sales@acme-cloud.com>")
        self.assertEqual(email.recipients, ["procurement@example.com"])
        self.assertEqual(email.attachments[0].filename, "technical_offer.pdf")

    def test_parse_email_from_mime_string(self) -> None:
        raw = (
            "Message-ID: <MSG-002@example.com>\n"
            "From: SecureSoft <bid@securesoft.example>\n"
            "To: procurement@example.com\n"
            "Subject: Submission for RFQ-2601\n"
            "\n"
            "Attached is our quotation for RFQ-2601."
        )

        email = parse_email(raw)

        self.assertEqual(email.message_id, "<MSG-002@example.com>")
        self.assertEqual(email.subject, "Submission for RFQ-2601")
        self.assertIn("quotation", email.body)

    def test_detect_tender_reference(self) -> None:
        email = _submission_email()

        self.assertEqual(detect_tender_reference(email), "RFP-2026-IT")

    def test_detect_supplier_from_sender(self) -> None:
        email = _submission_email()

        self.assertEqual(detect_supplier(email), "Acme Cloud")

    def test_classifies_procurement_email(self) -> None:
        self.assertTrue(classify_procurement_email(_submission_email()))
        self.assertFalse(
            classify_procurement_email(
                EmailMessage(
                    message_id="MSG-NEWS",
                    sender="events@example.com",
                    recipients=["procurement@example.com"],
                    subject="Newsletter: industry webinar",
                    body="Join our webinar next week.",
                )
            )
        )

    def test_detect_submission(self) -> None:
        self.assertTrue(detect_submission(_submission_email()))
        self.assertFalse(
            detect_submission(
                EmailMessage(
                    message_id="MSG-QUESTION",
                    sender="Acme Cloud <sales@acme-cloud.com>",
                    recipients=["procurement@example.com"],
                    subject="Clarification question for RFP-2026-IT",
                    body="Can you confirm the required warranty duration?",
                )
            )
        )

    def test_scan_groups_procurement_submissions_and_ignored_emails(self) -> None:
        service = ProcurementMailboxService()
        ignored = EmailMessage(
            message_id="MSG-IGNORE",
            sender="marketing@example.com",
            recipients=["procurement@example.com"],
            subject="Newsletter: market update",
            body="Marketing content.",
        )

        result = service.scan([_submission_email(), ignored])

        self.assertEqual(len(result.procurement_emails), 1)
        self.assertEqual(len(result.detected_supplier_submissions), 1)
        self.assertEqual(len(result.ignored_emails), 1)
        submission = result.detected_supplier_submissions[0]
        self.assertEqual(submission.supplier_name, "Acme Cloud")
        self.assertEqual(submission.tender_reference, "RFP-2026-IT")
        self.assertIn("attachments_present", submission.detection_reasons)


def _submission_email() -> EmailMessage:
    return EmailMessage(
        message_id="MSG-001",
        sender="Acme Cloud <sales@acme-cloud.com>",
        recipients=["procurement@example.com"],
        subject="Technical and financial offer for RFP-2026-IT",
        body=(
            "Dear procurement team, please find attached our technical and "
            "financial proposal for RFP-2026-IT."
        ),
        attachments=[
            EmailAttachment(
                filename="Acme_Technical_Offer_RFP-2026-IT.pdf",
                content_type="application/pdf",
                size_bytes=2048,
            )
        ],
    )


if __name__ == "__main__":
    unittest.main()
