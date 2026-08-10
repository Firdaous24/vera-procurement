"""Models for EVA procurement mailbox intake."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class EmailAttachment:
    """Attachment metadata extracted from a mailbox message."""

    filename: str
    content_type: str | None = None
    size_bytes: int | None = None


@dataclass(frozen=True)
class EmailMessage:
    """Normalized email message used by the mailbox intake layer."""

    message_id: str
    sender: str
    recipients: list[str]
    subject: str
    body: str
    received_at: str | None = None
    attachments: list[EmailAttachment] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class SupplierSubmission:
    """Detected supplier submission related to a procurement event."""

    message_id: str
    supplier_name: str | None
    supplier_email: str
    tender_reference: str | None
    subject: str
    attachments: list[EmailAttachment]
    confidence_score: float
    detection_reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class MailboxScanResult:
    """Result of scanning a batch of emails."""

    procurement_emails: list[EmailMessage]
    detected_supplier_submissions: list[SupplierSubmission]
    ignored_emails: list[EmailMessage]
