"""Microsoft Teams notification integration."""

from __future__ import annotations

from html import escape

from src.integrations.microsoft365.audit import ExternalAuditService
from src.integrations.microsoft365.graph_client import MicrosoftGraphClient
from src.integrations.microsoft365.models import (
    ExternalAuditEventType,
    GraphRequest,
    TeamsNotificationRequest,
    TeamsNotificationResult,
)


class TeamsNotificationService:
    """Post procurement notifications to Teams channels."""

    def __init__(
        self,
        graph_client: MicrosoftGraphClient,
        *,
        audit_service: ExternalAuditService | None = None,
    ) -> None:
        self.graph_client = graph_client
        self.audit_service = audit_service

    def send_notification(self, request: TeamsNotificationRequest) -> TeamsNotificationResult:
        """Send a Teams channel message."""

        response = self.graph_client.request(
            GraphRequest(
                method="POST",
                path=f"/teams/{request.team_id}/channels/{request.channel_id}/messages",
                json_body={
                    "body": {
                        "contentType": "html",
                        "content": self._html_content(request),
                    }
                },
            )
        )
        audit_id = None
        if self.audit_service is not None:
            event = self.audit_service.append(
                ExternalAuditEventType.TEAMS_NOTIFICATION_SENT,
                target="teams",
                tender_reference=request.tender_reference,
                payload={
                    "team_id": request.team_id,
                    "channel_id": request.channel_id,
                    "title": request.title,
                },
            )
            audit_id = event.audit_event_id
        return TeamsNotificationResult(
            team_id=request.team_id,
            channel_id=request.channel_id,
            graph_status_code=response.status_code,
            audit_event_id=audit_id,
        )

    def _html_content(self, request: TeamsNotificationRequest) -> str:
        facts = "".join(
            f"<li><strong>{escape(key)}:</strong> {escape(value)}</li>"
            for key, value in sorted(request.facts.items())
        )
        tender = f"<p>Tender reference: <strong>{escape(request.tender_reference)}</strong></p>" if request.tender_reference else ""
        return (
            f"<h2>{escape(request.title)}</h2>"
            f"<p>{escape(request.message)}</p>"
            f"{tender}"
            f"<ul>{facts}</ul>" if facts else f"<h2>{escape(request.title)}</h2><p>{escape(request.message)}</p>{tender}"
        )
