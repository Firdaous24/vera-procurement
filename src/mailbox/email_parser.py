"""Rule-based email parsing utilities for procurement mailbox intake."""

from __future__ import annotations

import re
from email import policy
from email.message import EmailMessage as RawEmailMessage
from email.parser import BytesParser, Parser
from email.utils import getaddresses, parseaddr
from pathlib import Path
from typing import Any

from .models import EmailAttachment, EmailMessage

_TENDER_REF_PATTERN = re.compile(
    r"\b(?:RFP|RFQ|ITT|TENDER|AO|BID)[-_/\s]?\d{2,6}(?:[-_/][A-Z0-9]{2,12})?\b",
    re.IGNORECASE,
)
_PROCUREMENT_KEYWORDS = (
    "rfp",
    "rfq",
    "tender",
    "call for tenders",
    "request for proposal",
    "request for quotation",
    "quotation",
    "proposal",
    "bid",
    "commercial offer",
    "technical offer",
    "clarification",
    "award",
)
_SUBMISSION_KEYWORDS = (
    "submission",
    "offer",
    "proposal",
    "quotation",
    "bid",
    "attached",
    "technical response",
    "financial response",
)
_NON_PROCUREMENT_KEYWORDS = (
    "newsletter",
    "marketing",
    "webinar",
    "out of office",
    "automatic reply",
)


def parse_email(raw_email: str | bytes | dict[str, Any] | EmailMessage) -> EmailMessage:
    """Parse raw email input into a normalized EmailMessage."""

    if isinstance(raw_email, EmailMessage):
        return raw_email
    if isinstance(raw_email, dict):
        return _parse_email_dict(raw_email)
    if isinstance(raw_email, bytes):
        message = BytesParser(policy=policy.default).parsebytes(raw_email)
        return _parse_mime_message(message)
    if isinstance(raw_email, str):
        message = Parser(policy=policy.default).parsestr(raw_email)
        return _parse_mime_message(message)
    raise TypeError(f"Unsupported email input type: {type(raw_email).__name__}")


def classify_procurement_email(email: EmailMessage) -> bool:
    """Return true when an email appears procurement-related."""

    text = _combined_text(email)
    if any(keyword in text for keyword in _NON_PROCUREMENT_KEYWORDS):
        return False
    if detect_tender_reference(email) is not None:
        return True
    return any(keyword in text for keyword in _PROCUREMENT_KEYWORDS)


def detect_tender_reference(email: EmailMessage) -> str | None:
    """Detect a tender reference from the subject or body."""

    match = _TENDER_REF_PATTERN.search(f"{email.subject}\n{email.body}")
    if match is None:
        return None
    return re.sub(r"\s+", "-", match.group(0).upper())


def detect_supplier(email: EmailMessage) -> str | None:
    """Infer a supplier name from sender metadata."""

    display_name, address = parseaddr(email.sender)
    if display_name:
        return display_name.strip().strip('"')
    domain = _domain_from_email(address or email.sender)
    if not domain:
        return None
    company = domain.split(".")[0].replace("-", " ").replace("_", " ")
    generic_domains = {"gmail", "outlook", "hotmail", "yahoo", "proton"}
    if company.lower() in generic_domains:
        return None
    return company.title()


def detect_submission(email: EmailMessage) -> bool:
    """Return true when an email appears to contain a supplier submission."""

    text = _combined_text(email)
    has_submission_keyword = any(keyword in text for keyword in _SUBMISSION_KEYWORDS)
    has_offer_attachment = any(_is_offer_attachment(item) for item in email.attachments)
    return classify_procurement_email(email) and (
        has_submission_keyword or has_offer_attachment
    )


def _parse_email_dict(raw_email: dict[str, Any]) -> EmailMessage:
    attachments = [
        item
        if isinstance(item, EmailAttachment)
        else EmailAttachment(
            filename=str(item.get("filename", "")),
            content_type=item.get("content_type"),
            size_bytes=item.get("size_bytes"),
        )
        for item in raw_email.get("attachments", [])
    ]
    recipients = raw_email.get("recipients", [])
    if isinstance(recipients, str):
        recipients = [recipients]
    return EmailMessage(
        message_id=str(raw_email.get("message_id") or raw_email.get("id") or ""),
        sender=str(raw_email.get("sender") or raw_email.get("from") or ""),
        recipients=list(recipients),
        subject=str(raw_email.get("subject", "")),
        body=str(raw_email.get("body", "")),
        received_at=raw_email.get("received_at"),
        attachments=attachments,
        headers={str(k): str(v) for k, v in raw_email.get("headers", {}).items()},
    )


def _parse_mime_message(message: RawEmailMessage) -> EmailMessage:
    body_parts: list[str] = []
    attachments: list[EmailAttachment] = []

    for part in message.walk():
        if part.is_multipart():
            continue
        disposition = part.get_content_disposition()
        filename = part.get_filename()
        if disposition == "attachment" or filename:
            payload = part.get_payload(decode=True) or b""
            attachments.append(
                EmailAttachment(
                    filename=filename or "attachment",
                    content_type=part.get_content_type(),
                    size_bytes=len(payload),
                )
            )
            continue
        if part.get_content_type() == "text/plain":
            body_parts.append(str(part.get_content()))

    message_id = message.get("Message-ID", "").strip()
    sender = message.get("From", "")
    recipients = [
        address
        for _, address in getaddresses(
            [message.get("To", ""), message.get("Cc", "")]
        )
        if address
    ]
    return EmailMessage(
        message_id=message_id,
        sender=sender,
        recipients=recipients,
        subject=message.get("Subject", ""),
        body="\n".join(body_parts).strip(),
        received_at=message.get("Date"),
        attachments=attachments,
        headers={key: str(value) for key, value in message.items()},
    )


def _combined_text(email: EmailMessage) -> str:
    attachment_names = " ".join(Path(item.filename).name for item in email.attachments)
    return f"{email.subject}\n{email.body}\n{attachment_names}".lower()


def _is_offer_attachment(attachment: EmailAttachment) -> bool:
    filename = attachment.filename.lower()
    return any(
        token in filename
        for token in ("offer", "proposal", "quotation", "bid", "technical", "financial")
    )


def _domain_from_email(address: str) -> str:
    if "@" not in address:
        return ""
    return address.rsplit("@", 1)[1].lower()
