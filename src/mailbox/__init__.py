"""Procurement mailbox intake utilities for EVA."""

from .email_parser import (
    classify_procurement_email,
    detect_submission,
    detect_supplier,
    detect_tender_reference,
    parse_email,
)
from .mailbox_service import ProcurementMailboxService
from .models import (
    EmailAttachment,
    EmailMessage,
    MailboxScanResult,
    SupplierSubmission,
)

__all__ = [
    "EmailAttachment",
    "EmailMessage",
    "MailboxScanResult",
    "ProcurementMailboxService",
    "SupplierSubmission",
    "classify_procurement_email",
    "detect_submission",
    "detect_supplier",
    "detect_tender_reference",
    "parse_email",
]
