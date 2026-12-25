# VERA Microsoft 365 Integrations

This document describes VERA's first Microsoft 365 integration layer. It is additive to the existing Procurement Assistant, Enterprise AI Brain, GraphRAG, tender lifecycle, and managed action workflows. The curated Knowledge Base remains unchanged.

## Architecture

The Microsoft 365 layer is implemented under `src/integrations/microsoft365`.

| Module | Responsibility |
| --- | --- |
| `auth.py` | OAuth2 token acquisition, refresh, and token storage abstraction. |
| `graph_client.py` | Microsoft Graph request abstraction, retry policy, token refresh on `401`, and rate-limit handling. |
| `outlook.py` | Outbound procurement emails and incoming mailbox polling/classification. |
| `webhooks.py` | Microsoft Graph change notification validation and supplier email notification intake. |
| `files.py` | SharePoint and OneDrive document upload through Graph drive APIs. |
| `teams.py` | Teams channel notifications. |
| `configuration.py` | Non-secret Microsoft 365 configuration persistence. |
| `scheduler.py` | Explicit scheduler hook for reminder, SLA, review, and learning approval jobs. |
| `audit.py` | Immutable external action audit events. |

## Configuration

Environment variables:

```env
MICROSOFT_TENANT_ID=
MICROSOFT_CLIENT_ID=
MICROSOFT_CLIENT_SECRET=
MICROSOFT_GRAPH_CLIENT_STATE=change_me
MICROSOFT_GRAPH_NOTIFICATION_URL=
MICROSOFT_GRAPH_BASE_URL=https://graph.microsoft.com/v1.0
MICROSOFT_GRAPH_TIMEOUT_SECONDS=30
MICROSOFT_GRAPH_MAX_RETRIES=3
MICROSOFT_OUTLOOK_SENDER_USER_ID=me
MICROSOFT_OUTLOOK_MAILBOX_USER_ID=me
```

`MICROSOFT_CLIENT_SECRET` must not be committed. The first implementation keeps runtime token storage in memory by default. Production deployments should replace it with a vault-backed or encrypted token store.

Non-secret settings such as SharePoint site IDs, drive IDs, Teams channels, mail templates, and notification settings can be persisted through:

```bash
curl -X POST http://localhost:8000/integrations/microsoft365/configuration \
  -H "Content-Type: application/json" \
  -d "{\"tenant_id\":\"TENANT-ID\",\"client_id\":\"CLIENT-ID\",\"default_sender\":\"procurement@example.com\"}"
```

## API Endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /integrations/microsoft365/configuration` | Read non-secret Microsoft 365 configuration. |
| `POST /integrations/microsoft365/configuration` | Save non-secret Microsoft 365 configuration. |
| `POST /integrations/microsoft365/outlook/send-email` | Send a procurement email through Outlook. |
| `POST /integrations/microsoft365/outlook/sync-inbox` | Poll and classify recent mailbox messages. |
| `POST /integrations/microsoft365/graph/notifications` | Receive Microsoft Graph subscription validation and Outlook change notifications. |
| `POST /integrations/microsoft365/sharepoint/upload` | Upload a procurement document to SharePoint or OneDrive drive storage. |
| `POST /integrations/microsoft365/teams/notify` | Send a Teams notification. |
| `POST /integrations/microsoft365/scheduler/jobs` | Register an explicit scheduler job hook. |
| `POST /integrations/microsoft365/scheduler/run` | Run registered scheduler hooks explicitly. |
| `GET /integrations/microsoft365/audit` | List external action audit events. |

## Outlook

Supported outbound email use cases:

- tender invitations;
- clarification requests;
- supplier reminders;
- award notifications;
- rejection notifications.

Emails support HTML body content, tender reference metadata, recipients, CC recipients, and file attachments encoded as base64 in API payloads.

Incoming mailbox processing supports polling through Microsoft Graph. The classification layer detects supplier responses, supplier questions, updated quotations, clarifications, and non-procurement emails using deterministic rules.

Microsoft Graph webhook intake is available at `POST /integrations/microsoft365/graph/notifications`. Subscription validation returns the URL-decoded `validationToken` as plain text. Notification payloads validate `clientState`, persist a placeholder in `incoming_supplier_email_notifications`, deduplicate repeated deliveries, and acknowledge valid notifications with HTTP `202`.

## SharePoint And OneDrive

Documents are uploaded through Graph drive APIs and can represent:

- specifications;
- evaluation reports;
- contracts;
- supplier documents;
- generated DOCX files;
- generated PDF files.

OneDrive export uses the same Graph drive upload semantics and preserves Graph versioning behavior where the tenant drive supports it.

## Teams

Teams notifications can be posted for events such as:

- AI generation complete;
- review requested;
- final approval required;
- supplier response received;
- learning object awaiting approval.

## Scheduler

The scheduler layer is an explicit execution hook, not a background worker. It is suitable for tests and local runtime wiring and can later be connected to a real scheduler. Candidate job types include reminder emails, SLA monitoring, procurement deadlines, pending reviews, and learning approvals.

## Audit

Every external action can append an immutable event in `external_integration_audit_events`.

Supported event types include:

- `token_refreshed`
- `email_sent`
- `email_received`
- `file_uploaded`
- `teams_notification_sent`
- `graph_subscription_created`
- `scheduler_execution`
- `config_updated`

Audit records include target system, tender reference when available, actor when available, status, timestamp, and a structured JSON payload.

## Persistence Tables

| Table | Purpose |
| --- | --- |
| `microsoft365_configurations` | Stores non-secret Microsoft 365 configuration. |
| `external_integration_audit_events` | Stores immutable external action audit records. |
| `incoming_supplier_email_notifications` | Stores webhook notification placeholders for future supplier email retrieval. |

## Current Limitations

- Entra ID SSO and RBAC mapping are designed but not yet replacing local development identity.
- Secrets are read from environment variables; production vault integration remains future work.
- Scheduler execution is explicit, not automatic.
- Webhook endpoint exposure for Graph subscriptions requires deployment-specific public HTTPS callback infrastructure.
- Webhook intake stores notification placeholders only; actual message retrieval and supplier response analysis remain future work.
- The layer is fully mock-tested but requires tenant app registration, permissions, and admin consent before live Microsoft Graph calls.

Webhook-specific setup is documented in [microsoft_graph_supplier_email_ingestion.md](microsoft_graph_supplier_email_ingestion.md).
