"""Keep the offers of the email pipeline with the ones read in the mailbox.

There is one store of offers. The registry counts them, and the points of the
document score them, whatever the way they came in.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import Any

from src.integrations.gmail.inbox_processing import apply_tender_resolution
from src.integrations.gmail.models import (
    GmailFullMessage,
    GmailSupplierEmailClassification,
    GmailSupplierResponseExtraction,
)
from src.integrations.gmail.supplier_response import response_id_for_message
from src.mailbox import EmailMessage, SupplierSubmission


class OfferIntake:
    """Read the offer in an email of the pipeline, and store it once."""

    def __init__(self, *, extractor: Any, repository: Any, resolver: Any) -> None:
        self._extractor = extractor
        self._repository = repository
        self._resolver = resolver

    def store(
        self, email: EmailMessage, submission: SupplierSubmission, pipeline_run_id: str
    ) -> GmailSupplierResponseExtraction:
        """Store the offer. The same email sent again replaces its former reading."""

        message_id = _message_id(email, submission)
        response = self._extractor.build_response(
            GmailFullMessage(
                message_id=message_id,
                thread_id=None,
                sender=email.sender,
                recipients=list(email.recipients),
                cc=[],
                subject=email.subject,
                received_date="",
                snippet="",
                plain_text_body=email.body,
                html_body="",
                attachments=[],
            ),
            GmailSupplierEmailClassification(
                message_id=message_id,
                is_supplier_email=True,
                confidence=1.0,
                matched_rules=["supplier_pipeline"],
                matched_keywords=[],
            ),
            [],
        )
        # The pipeline only receives the names of the files.
        unread = [
            f"Attachment {item.filename} was skipped: unavailable."
            for item in email.attachments
        ]
        response = replace(
            response,
            source_message_id=email.message_id,
            received_at=email.received_at,
            warnings=[*response.warnings, *unread],
        )
        response = apply_tender_resolution(
            response,
            self._resolver.resolve(
                tender_reference=submission.tender_reference, subject=email.subject
            ),
            pipeline_run_id,
        )
        known = self._repository.get_response(response_id_for_message(message_id))
        if known is not None and known.manual_assignment:
            return known  # A person linked this offer: their choice stays.
        return self._repository.save_response(response)


def _message_id(email: EmailMessage, submission: SupplierSubmission) -> str:
    """Callers number their emails as they like: "MSG-001" is not unique."""

    parts = (email.message_id, submission.supplier_email, submission.tender_reference or "")
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:32]
    return f"pipeline:{digest}"
