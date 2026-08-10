"""Rule-based procurement mailbox intake service."""

from __future__ import annotations

import logging
from email.utils import parseaddr

from .email_parser import (
    classify_procurement_email,
    detect_submission,
    detect_supplier,
    detect_tender_reference,
    parse_email,
)
from .models import EmailMessage, MailboxScanResult, SupplierSubmission

logger = logging.getLogger(__name__)


class ProcurementMailboxService:
    """Analyze normalized emails for procurement relevance and submissions."""

    def scan(self, emails: list[EmailMessage]) -> MailboxScanResult:
        """Scan a list of emails and return procurement intake results."""

        procurement_emails: list[EmailMessage] = []
        submissions: list[SupplierSubmission] = []
        ignored_emails: list[EmailMessage] = []

        for item in emails:
            email = parse_email(item)
            if not classify_procurement_email(email):
                ignored_emails.append(email)
                continue

            procurement_emails.append(email)
            if detect_submission(email):
                submissions.append(self._build_submission(email))

        logger.info(
            "Mailbox scan completed procurement_emails=%s submissions=%s ignored=%s",
            len(procurement_emails),
            len(submissions),
            len(ignored_emails),
        )
        return MailboxScanResult(
            procurement_emails=procurement_emails,
            detected_supplier_submissions=submissions,
            ignored_emails=ignored_emails,
        )

    def _build_submission(self, email: EmailMessage) -> SupplierSubmission:
        reasons = _submission_reasons(email)
        confidence = min(1.0, 0.45 + 0.15 * len(reasons))
        _, address = parseaddr(email.sender)
        return SupplierSubmission(
            message_id=email.message_id,
            supplier_name=detect_supplier(email),
            supplier_email=address or email.sender,
            tender_reference=detect_tender_reference(email),
            subject=email.subject,
            attachments=list(email.attachments),
            confidence_score=round(confidence, 2),
            detection_reasons=reasons,
        )


def _submission_reasons(email: EmailMessage) -> list[str]:
    reasons: list[str] = []
    if detect_tender_reference(email):
        reasons.append("tender_reference_detected")
    if email.attachments:
        reasons.append("attachments_present")
    text = f"{email.subject}\n{email.body}".lower()
    if any(keyword in text for keyword in ("offer", "proposal", "quotation", "bid")):
        reasons.append("submission_keywords_detected")
    if detect_supplier(email):
        reasons.append("supplier_detected")
    return reasons
