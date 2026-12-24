"""Outlook email integration over Microsoft Graph."""

from __future__ import annotations

import base64
import os
import re
from html import escape
from typing import Any

from src.integrations.microsoft365.audit import ExternalAuditService
from src.integrations.microsoft365.graph_client import MicrosoftGraphClient
from src.integrations.microsoft365.models import (
    ExternalAuditEventType,
    GraphRequest,
    IncomingGraphEmail,
    InboxSyncResult,
    ProcurementEmailClassification,
    ProcurementEmailRequest,
    SentEmailResult,
)

TENDER_REFERENCE_PATTERN = re.compile(r"\b(?:RFP|RFQ|AO|TENDER)[-_ ]?\d{4}[-_A-Z0-9]*\b", re.IGNORECASE)


class OutlookEmailService:
    """Send procurement emails through Outlook."""

    def __init__(
        self,
        graph_client: MicrosoftGraphClient,
        *,
        sender_user_id: str = "me",
        audit_service: ExternalAuditService | None = None,
    ) -> None:
        self.graph_client = graph_client
        self.sender_user_id = sender_user_id
        self.audit_service = audit_service

    def send_procurement_email(self, request: ProcurementEmailRequest) -> SentEmailResult:
        """Send a templated procurement email."""

        body = {
            "message": {
                "subject": request.subject,
                "body": {"contentType": "HTML", "content": request.html_body},
                "toRecipients": [_recipient(email) for email in request.to],
                "ccRecipients": [_recipient(email) for email in request.cc],
                "attachments": [_attachment_payload(item) for item in request.attachments],
            },
            "saveToSentItems": request.save_to_sent_items,
        }
        response = self.graph_client.request(
            GraphRequest(
                method="POST",
                path=f"/users/{self.sender_user_id}/sendMail" if self.sender_user_id != "me" else "/me/sendMail",
                json_body=body,
            )
        )
        audit_id = None
        if self.audit_service is not None:
            event = self.audit_service.append(
                ExternalAuditEventType.EMAIL_SENT,
                target="outlook",
                tender_reference=request.tender_reference,
                payload={
                    "subject": request.subject,
                    "recipients": list(request.to),
                    "cc": list(request.cc),
                    "attachment_count": len(request.attachments),
                },
            )
            audit_id = event.audit_event_id
        return SentEmailResult(
            tender_reference=request.tender_reference,
            subject=request.subject,
            recipients=request.to,
            graph_status_code=response.status_code,
            audit_event_id=audit_id,
        )

    def invitation_email(
        self,
        *,
        tender_reference: str,
        supplier_name: str,
        submission_deadline: str,
        portal_url: str | None = None,
    ) -> str:
        """Render a tender invitation HTML template."""

        link = f"<p>Submission portal: <a href=\"{escape(portal_url)}\">{escape(portal_url)}</a></p>" if portal_url else ""
        return (
            f"<p>Dear {escape(supplier_name)},</p>"
            f"<p>You are invited to submit an offer for tender <strong>{escape(tender_reference)}</strong>.</p>"
            f"<p>Please submit your technical and financial proposal by <strong>{escape(submission_deadline)}</strong>.</p>"
            f"{link}<p>Regards,<br/>Procurement Team</p>"
        )

    def clarification_request_email(self, *, tender_reference: str, question: str) -> str:
        return (
            f"<p>Dear supplier,</p><p>Regarding tender <strong>{escape(tender_reference)}</strong>, "
            f"please clarify the following point:</p><blockquote>{escape(question)}</blockquote>"
            "<p>Regards,<br/>Procurement Team</p>"
        )


class IncomingMailSyncService:
    """Synchronize and classify incoming procurement emails."""

    def __init__(
        self,
        graph_client: MicrosoftGraphClient,
        *,
        mailbox_user_id: str = "me",
        audit_service: ExternalAuditService | None = None,
    ) -> None:
        self.graph_client = graph_client
        self.mailbox_user_id = mailbox_user_id
        self.audit_service = audit_service

    def poll_inbox(self, *, top: int = 25) -> InboxSyncResult:
        """Poll recent inbox messages using Microsoft Graph."""

        path = "/me/mailFolders/inbox/messages" if self.mailbox_user_id == "me" else f"/users/{self.mailbox_user_id}/mailFolders/inbox/messages"
        response = self.graph_client.request(
            GraphRequest(
                method="GET",
                path=path,
                query={
                    "$top": str(top),
                    "$select": "id,subject,from,bodyPreview,receivedDateTime,hasAttachments",
                    "$orderby": "receivedDateTime desc",
                },
            )
        )
        raw_messages = []
        if isinstance(response.data, dict):
            raw_messages = list(response.data.get("value", []))
        messages = tuple(self._normalize_message(item) for item in raw_messages)
        procurement = tuple(
            message
            for message in messages
            if message.classification != ProcurementEmailClassification.NON_PROCUREMENT
        )
        for message in procurement:
            if self.audit_service is not None:
                self.audit_service.append(
                    ExternalAuditEventType.EMAIL_RECEIVED,
                    target="outlook",
                    tender_reference=message.tender_reference,
                    payload={
                        "message_id": message.message_id,
                        "classification": message.classification.value,
                        "sender": message.sender,
                    },
                )
        return InboxSyncResult(
            scanned_count=len(messages),
            procurement_count=len(procurement),
            ignored_count=len(messages) - len(procurement),
            messages=procurement,
        )

    def create_subscription(self, *, notification_url: str, expiration_datetime: str) -> dict[str, Any]:
        """Create a Graph webhook subscription for incoming mail."""

        client_state = os.getenv("MICROSOFT_GRAPH_CLIENT_STATE", "").strip()
        if client_state in {"", "change_me"}:
            raise ValueError(
                "MICROSOFT_GRAPH_CLIENT_STATE must hold a random secret before subscribing."
            )

        response = self.graph_client.request(
            GraphRequest(
                method="POST",
                path="/subscriptions",
                json_body={
                    "changeType": "created,updated",
                    "notificationUrl": notification_url,
                    "resource": "/me/mailFolders('Inbox')/messages",
                    "expirationDateTime": expiration_datetime,
                    "clientState": client_state,
                },
            )
        )
        if self.audit_service is not None:
            self.audit_service.append(
                ExternalAuditEventType.GRAPH_SUBSCRIPTION_CREATED,
                target="outlook_subscription",
                payload={"notification_url": notification_url},
            )
        return response.data if isinstance(response.data, dict) else {}

    def _normalize_message(self, item: dict[str, Any]) -> IncomingGraphEmail:
        subject = str(item.get("subject") or "")
        body_preview = str(item.get("bodyPreview") or "")
        sender = (
            item.get("from", {})
            .get("emailAddress", {})
            .get("address", "")
        )
        tender_reference = detect_tender_reference(f"{subject}\n{body_preview}")
        classification = classify_procurement_email(subject, body_preview)
        return IncomingGraphEmail(
            message_id=str(item.get("id") or ""),
            sender=sender,
            subject=subject,
            body_preview=body_preview,
            received_at=item.get("receivedDateTime"),
            tender_reference=tender_reference,
            has_attachments=bool(item.get("hasAttachments")),
            classification=classification,
        )


def detect_tender_reference(text: str) -> str | None:
    """Detect a tender reference in email text."""

    match = TENDER_REFERENCE_PATTERN.search(text)
    return match.group(0).replace(" ", "-").upper() if match else None


def classify_procurement_email(subject: str, body: str) -> ProcurementEmailClassification:
    """Classify an incoming procurement email using deterministic rules."""

    text = f"{subject}\n{body}".lower()
    if not detect_tender_reference(text) and not any(word in text for word in ["tender", "rfp", "rfq", "quotation", "offer"]):
        return ProcurementEmailClassification.NON_PROCUREMENT
    if any(word in text for word in ["updated quotation", "revised quotation", "updated offer", "revised offer"]):
        return ProcurementEmailClassification.UPDATED_QUOTATION
    if any(word in text for word in ["clarification", "question", "please confirm", "could you clarify"]):
        return ProcurementEmailClassification.SUPPLIER_QUESTION
    if any(word in text for word in ["proposal", "offer", "quotation", "submission", "technical response", "financial response"]):
        return ProcurementEmailClassification.SUPPLIER_RESPONSE
    return ProcurementEmailClassification.CLARIFICATION


def _recipient(email: str) -> dict[str, Any]:
    return {"emailAddress": {"address": email}}


def _attachment_payload(attachment: Any) -> dict[str, Any]:
    return {
        "@odata.type": "#microsoft.graph.fileAttachment",
        "name": attachment.filename,
        "contentType": attachment.content_type,
        "contentBytes": base64.b64encode(attachment.content_bytes).decode("ascii"),
    }
