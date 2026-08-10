"""SharePoint and OneDrive document integration."""

from __future__ import annotations

from urllib.parse import quote

from src.integrations.microsoft365.audit import ExternalAuditService
from src.integrations.microsoft365.graph_client import MicrosoftGraphClient
from src.integrations.microsoft365.models import (
    ExternalAuditEventType,
    FileUploadResult,
    GraphRequest,
    SharePointUploadRequest,
)


class SharePointDocumentService:
    """Upload procurement documents to SharePoint document libraries."""

    def __init__(
        self,
        graph_client: MicrosoftGraphClient,
        *,
        audit_service: ExternalAuditService | None = None,
    ) -> None:
        self.graph_client = graph_client
        self.audit_service = audit_service

    def upload_document(self, request: SharePointUploadRequest) -> FileUploadResult:
        """Upload a document and return the Graph drive item result."""

        folder = request.folder_path.strip("/")
        path = f"{folder}/{request.filename}" if folder else request.filename
        response = self.graph_client.request(
            GraphRequest(
                method="PUT",
                path=f"/drives/{request.drive_id}/root:/{quote(path)}:/content",
                query={"@microsoft.graph.conflictBehavior": request.conflict_behavior},
                binary_body=request.content_bytes,
                content_type=request.content_type,
            )
        )
        data = response.data if isinstance(response.data, dict) else {}
        audit_id = None
        if self.audit_service is not None:
            event = self.audit_service.append(
                ExternalAuditEventType.FILE_UPLOADED,
                target="sharepoint",
                tender_reference=request.tender_reference,
                payload={
                    "drive_id": request.drive_id,
                    "folder_path": request.folder_path,
                    "filename": request.filename,
                    "size_bytes": len(request.content_bytes),
                },
            )
            audit_id = event.audit_event_id
        return FileUploadResult(
            tender_reference=request.tender_reference,
            filename=request.filename,
            drive_item_id=data.get("id"),
            web_url=data.get("webUrl"),
            version=str(data.get("eTag")) if data.get("eTag") else None,
            graph_status_code=response.status_code,
            audit_event_id=audit_id,
        )


class OneDriveExportService:
    """Export generated specifications to OneDrive."""

    def __init__(self, document_service: SharePointDocumentService) -> None:
        self.document_service = document_service

    def export_specification(self, request: SharePointUploadRequest) -> FileUploadResult:
        """Upload a generated specification with Graph versioning semantics."""

        return self.document_service.upload_document(request)
