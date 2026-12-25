# Microsoft Graph Supplier Email Ingestion

This document describes the first implementation phase for Microsoft Graph supplier email ingestion. It does not implement AI analysis, OCR, supplier response extraction, supplier evaluation, or mailbox content retrieval yet.

## Architecture Placement

The webhook is implemented as an additive Microsoft 365 integration:

- API route: `POST /integrations/microsoft365/graph/notifications`
- Webhook service: `src/integrations/microsoft365/webhooks.py`
- Persistence repository: `src/persistence/microsoft_graph_notification_repository.py`
- SQLite table: `incoming_supplier_email_notifications`

This keeps webhook intake separate from the existing rule-based supplier pipeline. Future phases can retrieve the actual Outlook message by `message_resource_id`, convert it into the existing mailbox `EmailMessage` model, and then reuse the supplier extraction and evaluation pipeline.

## Webhook Behavior

Microsoft Graph subscription validation is handled by the same endpoint:

```text
POST /integrations/microsoft365/graph/notifications?validationToken=...
```

When `validationToken` is present, VERA returns the URL-decoded token as `text/plain` with HTTP `200`.

For notification payloads, VERA:

- validates `clientState`;
- normalizes notification metadata;
- stores a placeholder record;
- deduplicates repeated notifications;
- logs subscription ID, resource, change type, and message resource ID;
- returns HTTP `202` for accepted or duplicate valid notifications.

Malformed payloads return HTTP `400`. Notifications with an invalid `clientState` return HTTP `403` and are persisted with rejected status.

## Environment Variables

```env
MICROSOFT_TENANT_ID=
MICROSOFT_CLIENT_ID=
MICROSOFT_CLIENT_SECRET=
MICROSOFT_GRAPH_CLIENT_STATE=change_me
MICROSOFT_GRAPH_NOTIFICATION_URL=
```

`MICROSOFT_GRAPH_CLIENT_STATE` must match the `clientState` configured when creating the Microsoft Graph subscription. Use a strong random value in real environments.

## SQLite Schema

`incoming_supplier_email_notifications`

| Column | Purpose |
| --- | --- |
| `notification_id` | Internal VERA notification ID. |
| `dedupe_key` | Stable unique hash for duplicate detection. |
| `subscription_id` | Microsoft Graph subscription ID. |
| `resource` | Graph resource path from the notification. |
| `change_type` | Graph change type, such as `created` or `updated`. |
| `message_resource_id` | Message ID from `resourceData.id` when present. |
| `status` | `received`, `duplicate`, `rejected`, `malformed`, or `pending_email_retrieval`. |
| `received_at` | UTC receipt timestamp. |
| `payload_json` | Original notification item JSON. |
| `error_message` | Rejection or processing error details. |

Indexes are created for dedupe key, subscription ID, resource, change type, message resource ID, status, and receipt timestamp.

## Manual Microsoft Entra ID And Graph Setup

Complete these steps manually in Microsoft Entra ID and Microsoft Graph:

1. Register an application in Microsoft Entra ID.
2. Record the tenant ID and application client ID.
3. Create a client secret and store it in `MICROSOFT_CLIENT_SECRET`.
4. Grant Microsoft Graph application permissions appropriate for mailbox subscriptions and future message retrieval, for example `Mail.Read` for the procurement mailbox.
5. Grant admin consent for the configured permissions.
6. Expose VERA through a public HTTPS endpoint for Microsoft Graph webhook delivery.
7. Set `MICROSOFT_GRAPH_NOTIFICATION_URL` to that public HTTPS callback URL:

```text
https://your-domain.example.com/integrations/microsoft365/graph/notifications
```

8. Generate a strong random `MICROSOFT_GRAPH_CLIENT_STATE` value.
9. Create a Microsoft Graph change notification subscription for the procurement mailbox messages resource using the same notification URL and client state.

## Current Limitations

- VERA stores notification placeholders only.
- VERA does not retrieve message bodies or attachments from Graph yet.
- VERA does not run AI analysis, supplier extraction, or evaluation from webhook receipt yet.
- Subscription creation and renewal are still manual.
- Production secret storage should use an enterprise secret manager rather than plain environment files.
