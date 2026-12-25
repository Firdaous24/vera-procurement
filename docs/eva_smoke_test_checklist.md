# VERA Real Environment Smoke-Test Checklist

Use this checklist for a controlled live smoke test with Gmail and Google Cloud Pub/Sub. It is specific to VERA's current deterministic procurement workflow and does not require external workers, automatic awards, or AI analysis for Gmail supplier processing.

## Environment Variable Checklist

### REQUIRED

| Area | Variables |
| --- | --- |
| Application runtime | `EVA_DATABASE_PATH`, `EVA_CORS_ORIGINS` |
| Gmail OAuth | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GMAIL_OAUTH_REDIRECT_URI` |
| Gmail watch / Pub/Sub | `GMAIL_PUBSUB_TOPIC_NAME`, `GMAIL_PUBSUB_SUBSCRIPTION_NAME`, `GMAIL_PUBSUB_WEBHOOK_URL` |
| Authenticated Pub/Sub push | `GMAIL_PUBSUB_OIDC_AUDIENCE`, `GMAIL_PUBSUB_PUSH_SERVICE_ACCOUNT_EMAIL` |
| Frontend | `VITE_EVA_API_BASE_URL` |

### OPTIONAL

| Area | Variables |
| --- | --- |
| Gmail OAuth state | `GMAIL_OAUTH_STATE_TTL_MINUTES` |
| Supplier classification | `GMAIL_SUPPLIER_KEYWORDS`, `GMAIL_SUPPLIER_ATTACHMENT_KEYWORDS`, `GMAIL_SUPPLIER_DOMAINS` |
| Attachment and extraction limits | `GMAIL_MAX_ATTACHMENT_SIZE_MB`, `GMAIL_MAX_EXTRACTED_TEXT_CHARS`, `GMAIL_MAX_PDF_PAGES`, `GMAIL_MAX_XLSX_SHEETS`, `GMAIL_MAX_XLSX_ROWS_PER_SHEET`, `GMAIL_MAX_XLSX_COLUMNS` |
| Supplier response extraction | `GMAIL_MAX_ATTACHMENTS_PER_RESPONSE`, `GMAIL_MAX_EVIDENCE_CHARS` |
| Supplier evaluation | `GMAIL_MAX_EVALUATION_CRITERIA`, `GMAIL_MAX_EVALUATION_EXPLANATION_CHARS` |
| Inbox processing | `GMAIL_MAX_PROCESSING_MESSAGES`, `GMAIL_PROCESSING_QUERY_MAX_CHARS`, `GMAIL_PROCESSING_ERROR_MAX_CHARS`, `GMAIL_PROCESSING_PIPELINE_VERSION`, `GMAIL_PROCESSING_ACCOUNT_IDENTITY` |
| Watch processing | `GMAIL_WATCH_LABEL_IDS`, `GMAIL_WATCH_RENEWAL_LEAD_HOURS`, `GMAIL_HISTORY_MAX_MESSAGES`, `GMAIL_PUBSUB_NOTIFICATION_MAX_ATTEMPTS` |

### LOCAL-DEV ONLY

| Area | Variables |
| --- | --- |
| Local callback/frontend | `GMAIL_OAUTH_REDIRECT_URI=http://localhost:8000/integrations/gmail/oauth/callback`, `VITE_EVA_API_BASE_URL=http://localhost:8000` |
| Local graph/SQLite defaults | `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `EVA_DATABASE_PATH=data/eva.db` |

### FEATURE FLAG

| Area | Variables |
| --- | --- |
| Background runtime | `EVA_DISABLE_BACKGROUND_TASKS`, `GMAIL_PUBSUB_RECOVERY_ENABLED`, `GMAIL_WATCH_AUTO_RENEW_ENABLED`, `GMAIL_PUBSUB_RECOVERY_INTERVAL_SECONDS`, `GMAIL_PUBSUB_RECOVERY_BATCH_SIZE`, `GMAIL_WATCH_RENEW_CHECK_INTERVAL_SECONDS`, `GMAIL_WATCH_RENEW_BEFORE_SECONDS` |
| Optional LangGraph routing | `USE_LANGGRAPH_WORKFLOW`, `USE_LANGGRAPH_SPECIFICATION_WORKFLOW`, `USE_LANGGRAPH_SUPPLIER_COMPARISON_WORKFLOW`, `USE_LANGGRAPH_RECOMMENDATION_WORKFLOW` |

## Safe Configuration Self-Check

Call:

```bash
curl http://localhost:8000/health
```

Expected non-secret readiness fields:

```json
{
  "configuration": {
    "gmail_oauth": "ready",
    "gmail_watch": "ready",
    "pubsub": "ready",
    "oidc": "ready",
    "background_maintenance": "enabled"
  }
}
```

The endpoint returns status categories and missing variable names only. It must not return OAuth tokens, client secrets, JWTs, authorization headers, raw Gmail payloads, or supplier documents.

## Google Cloud Setup Checklist

1. Enable the Gmail API for the Google Cloud project that owns the OAuth client.
2. Enable the Pub/Sub API in the same project or in the project selected for the Pub/Sub topic.
3. Create a Pub/Sub topic such as `projects/PROJECT_ID/topics/eva-gmail-supplier-intake`.
4. Grant Gmail permission to publish to the topic according to Gmail `users.watch` requirements.
5. Expose VERA through a public HTTPS URL that routes to:
   `https://PUBLIC_HOST/integrations/gmail/pubsub/notifications`.
6. Create a Pub/Sub push subscription for that exact webhook URL.
7. Enable authenticated push on the subscription.
8. Select a dedicated push service account.
9. Set the OIDC audience to the exact value configured in `GMAIL_PUBSUB_OIDC_AUDIENCE`, normally the webhook URL.
10. Configure VERA environment variables for topic, subscription, webhook URL, OIDC audience, and push service account.
11. Connect Gmail OAuth through `GET /integrations/gmail/oauth/authorize`.
12. Register or renew the Gmail watch through `POST /integrations/gmail/watch`.

## Public HTTPS Webhook Expectations

- Webhook path: `/integrations/gmail/pubsub/notifications`.
- Public URL form: `https://PUBLIC_HOST/integrations/gmail/pubsub/notifications`.
- `GMAIL_PUBSUB_WEBHOOK_URL` should match the public push endpoint.
- `GMAIL_PUBSUB_OIDC_AUDIENCE` must match the Pub/Sub push token audience exactly.
- Reverse proxies must preserve the request body and `Authorization` header.
- CORS is not used for Pub/Sub push, but the frontend origin must remain listed in `EVA_CORS_ORIGINS`.
- Gmail OAuth redirect URI must be registered exactly as configured in `GMAIL_OAUTH_REDIRECT_URI`.

## Local URL and Configuration Alignment

| Surface | Local default | Required relationship |
| --- | --- | --- |
| Backend API | `http://localhost:8000` | Docker Compose exposes `eva-app` on host port `8000`. |
| Frontend UI | `http://localhost:5173` | Docker Compose exposes `eva-frontend` on host port `5173`. |
| Frontend API base | `VITE_EVA_API_BASE_URL=http://localhost:8000` | Must point to the backend URL reachable from the browser. |
| Browser CORS | `EVA_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173` | Must include the frontend origin used by the operator. |
| Gmail OAuth callback | `http://localhost:8000/integrations/gmail/oauth/callback` | Must be registered exactly on the Google OAuth client for local OAuth. |
| Pub/Sub public webhook | `https://PUBLIC_HOST/integrations/gmail/pubsub/notifications` | Must be public HTTPS and route to the backend webhook path. |
| Pub/Sub OIDC audience | Usually the public webhook URL | Must exactly match `GMAIL_PUBSUB_OIDC_AUDIENCE`. |

For local Docker testing, the frontend talks to the backend through the browser-visible
host URL. Google Pub/Sub cannot push to `localhost`; use a public HTTPS tunnel or a
deployed HTTPS host for `GMAIL_PUBSUB_WEBHOOK_URL`.

## Non-Secret Live-Test Environment Template

Use placeholders only. Do not paste credentials into documentation, chat, issue
trackers, screenshots, or terminal output.

```env
EVA_DATABASE_PATH=/app/data/eva.db
EVA_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
VITE_EVA_API_BASE_URL=http://localhost:8000

GOOGLE_CLIENT_ID=<google-oauth-client-id>
GOOGLE_CLIENT_SECRET=<google-oauth-client-secret>
GMAIL_OAUTH_REDIRECT_URI=http://localhost:8000/integrations/gmail/oauth/callback

GMAIL_PUBSUB_TOPIC_NAME=projects/<project-id>/topics/eva-gmail-supplier-intake
GMAIL_PUBSUB_SUBSCRIPTION_NAME=projects/<project-id>/subscriptions/eva-gmail-supplier-intake-push
GMAIL_PUBSUB_WEBHOOK_URL=https://<public-host>/integrations/gmail/pubsub/notifications
GMAIL_PUBSUB_OIDC_AUDIENCE=https://<public-host>/integrations/gmail/pubsub/notifications
GMAIL_PUBSUB_PUSH_SERVICE_ACCOUNT_EMAIL=<push-service-account>@<project-id>.iam.gserviceaccount.com

EVA_DISABLE_BACKGROUND_TASKS=false
GMAIL_PUBSUB_RECOVERY_ENABLED=true
GMAIL_WATCH_AUTO_RENEW_ENABLED=true
```

## Exact Live Smoke-Test Order

| Step | Action | Endpoint or UI location | Expected result | Failure indication |
| --- | --- | --- | --- | --- |
| 1 | Configure environment with placeholder names above using real secret storage or local `.env`. | Local `.env` or deployment secret manager | `python scripts/check_smoke_readiness.py` reports ready after real values are present. | Missing variables or printed secret values. |
| 2 | Start containers. | `docker compose up -d --build` | `eva-app`, `eva-frontend`, and `neo4j` start. | Container exits or health check fails. |
| 3 | Check backend health. | `GET /health` | `status=ok`, persistence safe status, configuration readiness, no paths/secrets. | `degraded`, missing readiness, path/secret leakage. |
| 4 | Check frontend. | `http://localhost:5173` | Assistant and Admin navigation load. | Browser cannot reach frontend or API calls fail due to CORS/base URL. |
| 5 | Connect Gmail OAuth. | `GET /integrations/gmail/oauth/authorize` | Google consent succeeds and callback returns success. | Google 403, redirect mismatch, expired state, token exchange error. |
| 6 | Configure Google Pub/Sub externally. | Google Cloud Console or `gcloud` | Topic, push subscription, OIDC audience, and service account are configured. | Pub/Sub cannot reach webhook or authenticated push is rejected. |
| 7 | Register Gmail watch. | `POST /integrations/gmail/watch` | Watch metadata is persisted with mailbox binding and expiration. | Missing OAuth, topic mismatch, Gmail API error. |
| 8 | Check Pub/Sub status. | `GET /integrations/gmail/pubsub/status` | Watch active, trusted mailbox visible, pending/retry counts safe. | No watch, terminal failures, unsafe values. |
| 9 | Create or confirm smoke tender. | Procurement Assistant `Save as Tender` or Tender Registry | `RFP-EVA-SMOKE-001` exists with usable evaluation matrix metadata. | Tender missing or no usable matrix. |
| 10 | Send supplier test email manually. | Watched Gmail mailbox | Email arrives in INBOX with body and/or attachment data from fixture. | Email sent to wrong mailbox or lacks tender/quotation evidence. |
| 11 | Confirm processing run. | Gmail processing run endpoints or Pub/Sub status | Notification accepted and processing run created. | Notification rejected, stuck retrying, or no processing run. |
| 12 | Confirm tender resolution. | `GET /tenders/RFP-EVA-SMOKE-001/gmail/supplier-responses` | Supplier response is linked to `RFP-EVA-SMOKE-001`. | `requires_human_tender_assignment=true` or wrong tender. |
| 13 | Confirm evaluation. | `GET /tenders/RFP-EVA-SMOKE-001/gmail/supplier-evaluations` | Evaluation exists and uses tender matrix. | Evaluation missing, skipped, or default/demo matrix used. |
| 14 | Confirm comparison/recommendation. | `GET /tenders/RFP-EVA-SMOKE-001/gmail/latest-comparison`, `GET /tenders/RFP-EVA-SMOKE-001/gmail/recommendation` | One supplier returns `insufficient_data`; two compatible suppliers support deterministic recommendation. | Cross-tender comparison, stale evaluation, or automatic award. |
| 15 | Perform Human Validation. | `POST /validation/{validation_id}/decision` or Tender Workspace | Pending validation is explicitly approved/rejected by a human actor. | Approval accepted from resume payload or missing persisted validation. |
| 16 | Confirm orchestrator completion. | `GET /eva/workflows/{workflow_id}`, `GET /eva/workflows/{workflow_id}/events` | Workflow completes only after persisted approval. | Pending/rejected validation completes workflow. |
| 17 | Confirm audit/traceability. | Tender lifecycle, trace, audit, and workflow events | IDs and events are traceable with safe metadata only. | Missing audit trail or secret/raw document leakage. |

## Happy-Path Smoke Test

Use demo-only data:

- Tender reference: `RFP-EVA-SMOKE-001`
- Scenario: IT equipment, laptop supply
- Supplier: `Demo Supplier One <demo.supplier@example.test>`
- Subject: `Commercial Offer for RFP-EVA-SMOKE-001`
- Attachment fixture: `docs/fixtures/gmail_supplier_smoke_email.json`

## Smoke Tender Preparation

Create or verify `RFP-EVA-SMOKE-001` through the normal Procurement Assistant
and `Save as Tender` flow, or confirm it already appears in Tender Registry.
The tender must have a persisted tender reference, enough procurement
requirements to be meaningful, and a usable tender-specific evaluation matrix in
the saved tender metadata. Do not insert fake production records directly into
SQLite for the live smoke test.

If the tender is missing, Gmail processing should persist the supplier response
as unresolved and skip evaluation. That is a valid failure-mode test, not a
successful smoke gate.

## Live Supplier Email Scenario

Send the test email manually to the Gmail account connected to VERA. Use the
fixture [gmail_supplier_smoke_email.json](fixtures/gmail_supplier_smoke_email.json)
as safe demo content.

Recommended subject:

```text
Commercial Offer for RFP-EVA-SMOKE-001
```

Recommended sender identity:

```text
Demo Supplier One <demo.supplier@example.test>
```

Recommended body content:

```text
Dear procurement team,

Please find our commercial quotation and technical proposal for RFP-EVA-SMOKE-001.

Supplier: Demo Supplier One
Quotation reference: QUO-SMOKE-001
Total price: 12500 MAD
Delivery lead time: 10 days
Warranty: 36 months
Offer validity: 30 days

Regards,
Demo Supplier One
```

Use both body and attachment content for the strongest end-to-end validation:
copy the fields into the email body and attach a plain text, PDF, DOCX, XLSX, or
CSV document containing the same fixture values. If attachment extraction is the
specific focus, place the quotation fields in the attachment and keep the body
brief.

### A. Backend Startup

Run Docker Compose and confirm:

- `docker compose config --quiet` succeeds.
- `GET /health` returns `status=ok`.
- SQLite database initializes at `EVA_DATABASE_PATH`.
- Gmail readiness fields are `ready` once real variables are configured.

### B. Frontend Startup

Open the configured frontend URL and confirm:

- Procurement Assistant loads.
- Tender Registry loads.
- Tender Detail Workspace routes open from the registry.

### C. Database Initialization

Expected observation:

- SQLite tables are created automatically.
- `/health` reports persistence `ok`.
- No local database path or runtime file is committed.

### D. Gmail OAuth Connection

Open:

```bash
http://localhost:8000/integrations/gmail/oauth/authorize
```

Expected observations:

- Google consent succeeds.
- Callback returns success.
- Refresh token is stored securely.
- No token value appears in API responses or logs.

### E. Gmail Watch Registration

Call:

```bash
curl -X POST http://localhost:8000/integrations/gmail/watch
```

Expected observations:

- Active watch state exists.
- Mailbox profile is bound.
- Expiration is visible in `/integrations/gmail/pubsub/status`.

### F. Pub/Sub Push Configuration

Expected observations:

- Valid Pub/Sub pushes are acknowledged quickly.
- Wrong subscription is rejected.
- Notification is persisted before asynchronous processing.

### G. OIDC Authenticated Push Verification

Expected observations:

- Missing or invalid bearer token is rejected when `GMAIL_PUBSUB_OIDC_AUDIENCE` is configured.
- Correct issuer, audience, and service account are accepted.
- JWT contents are not logged or returned.

### H. Supplier Email Receipt

Send the smoke-test supplier email to the watched mailbox.

Expected observations:

- Notification is persisted.
- `attempt_count` increments when processing starts.
- Processing run is created.
- Gmail history cursor advances only after safe processing.

### I. Attachment Extraction

Expected extracted fields from the fixture:

- `supplier_name`: `Demo Supplier One`
- `supplier_email`: `demo.supplier@example.test`
- `tender_reference`: `RFP-EVA-SMOKE-001`
- `quotation_reference`: `QUO-SMOKE-001`
- `total_price`: `12500`
- `currency`: `MAD`
- `delivery_lead_time`: `10 days`
- `warranty`: `36 months`
- `offer_validity`: `30 days`

### J. Tender Resolution

Expected observations:

- If `RFP-EVA-SMOKE-001` exists in Tender Registry, the response resolves to it.
- If the tender is missing, the response remains unresolved and requires human assignment.
- Free-text supplier evidence is not treated as proof that a tender exists.

### K. Evaluation

Expected observations:

- Evaluation runs only after tender resolution and tender-specific matrix loading.
- Missing matrix blocks evaluation safely.
- No default/demo matrix is used for tender-scoped Gmail processing.

### L. Comparison

Expected observations:

- Zero evaluations produce no supported recommendation.
- One evaluation produces `insufficient_data` decision support.
- Two or more compatible evaluations create a deterministic comparison.
- Cross-tender comparison is rejected.

### M. Recommendation

Expected observations:

- Recommendation is decision support only.
- `requires_human_validation` is always `true`.
- Recommendation never creates an automatic supplier award.

### N. Human Validation

Expected observations:

- Validation target matches the persisted recommendation ID.
- Pending validation keeps the workflow pending.
- Approved validation is read from persisted ValidationService state.
- Rejected or changes-requested validation blocks completion.

### O. Workflow Completion

Expected observations:

- Workflow resume re-reads persisted supplier responses, evaluations, comparison, recommendation, and validation.
- Resume payload cannot inject trusted IDs or approval status.
- Workflow completes only after persisted Human Validation approval.

### P. Audit / Traceability Verification

Check:

- `/tenders/RFP-EVA-SMOKE-001/lifecycle`
- `/tenders/RFP-EVA-SMOKE-001/trace`
- `/tenders/RFP-EVA-SMOKE-001/gmail/supplier-responses`
- `/tenders/RFP-EVA-SMOKE-001/gmail/supplier-evaluations`
- `/integrations/gmail/pubsub/status`
- `/eva/workflows/{workflow_id}/events`

Expected observations:

- Tender, processing run, response IDs, evaluation IDs, comparison ID, recommendation ID, validation ID, and workflow ID are traceable.
- Audit/event timelines contain safe metadata without raw supplier documents or secrets.

## Manual Failure Smoke Tests

| Failure | Expected safe result |
| --- | --- |
| Wrong Pub/Sub subscription | HTTP `400`; notification is not processed. |
| Invalid OIDC token | HTTP `401` or safe error; no JWT details returned. |
| Gmail mailbox mismatch | HTTP `400`; trusted mailbox binding blocks processing. |
| Unknown tender reference | Supplier response persists unresolved and evaluation is skipped. |
| Missing evaluation matrix | Evaluation is skipped with a clear warning. |
| One supplier only | Recommendation status is `insufficient_data`; no automatic award. |
| Expired Gmail history cursor | Notification becomes terminal; renew watch and run manual backfill. |
| Rejected Human Validation | Workflow remains blocked; no award decision is created automatically. |

## Safe Observation Commands

Health and Gmail status:

```bash
curl "http://localhost:8000/health"
curl "http://localhost:8000/integrations/gmail/pubsub/status"
```

Tender state:

```bash
curl "http://localhost:8000/tenders/RFP-EVA-SMOKE-001/lifecycle"
curl "http://localhost:8000/tenders/RFP-EVA-SMOKE-001/trace"
curl "http://localhost:8000/tenders/RFP-EVA-SMOKE-001/gmail/supplier-responses"
curl "http://localhost:8000/tenders/RFP-EVA-SMOKE-001/gmail/supplier-evaluations"
curl "http://localhost:8000/tenders/RFP-EVA-SMOKE-001/gmail/latest-comparison"
curl "http://localhost:8000/tenders/RFP-EVA-SMOKE-001/gmail/recommendation"
```

Workflow state:

```bash
curl "http://localhost:8000/eva/workflows/WORKFLOW_ID"
curl "http://localhost:8000/eva/workflows/WORKFLOW_ID/events"
```

Do not capture or share OAuth callback URLs containing authorization codes,
Authorization headers, JWTs, or token repository contents.

## Release Smoke Gate

PASS only if all of these are true:

- `/health` returns a safe `ok` response without paths, tokens, or secrets.
- Gmail OAuth succeeds for the intended mailbox.
- Gmail watch is active and visible in Pub/Sub status.
- Authenticated Pub/Sub notification is accepted and persisted.
- Supplier response is persisted.
- Tender resolution links to `RFP-EVA-SMOKE-001`.
- Evaluation uses the tender-specific matrix.
- Comparison/recommendation behavior matches supplier count and compatibility.
- Human Validation is required before workflow completion.
- Persisted approval, not resume payload injection, completes the workflow.
- No automatic supplier award is created.
- Audit and traceability records are complete.
- Logs and API responses contain no secret, path, raw Gmail body, attachment byte, or supplier document leakage.

FAIL if any pass condition is violated.

## External Manual Dependencies

Codex and the local repository cannot complete these steps without the operator:

- Google Cloud project setup.
- Gmail OAuth credentials and consent.
- Pub/Sub topic and push subscription provisioning.
- Push service account and OIDC audience configuration.
- Public HTTPS URL or tunnel.
- Real Gmail mailbox consent and manual supplier test email.

## Live-Test Record

| Field | Value |
| --- | --- |
| Test timestamp |  |
| Environment |  |
| Gmail account label or alias |  |
| Tender reference | `RFP-EVA-SMOKE-001` |
| Processing run ID |  |
| Supplier response ID |  |
| Evaluation ID |  |
| Comparison ID |  |
| Recommendation ID |  |
| Validation ID |  |
| Workflow ID |  |
| PASS/FAIL |  |
| Notes |  |

## Logging Expectations

SAFE operational logs MAY include:

- IDs and references.
- Statuses.
- Counts.
- Timestamps.
- Retry attempt numbers.
- Safe error types or codes.
- Workflow stage and checkpoint names.

Operational logs MUST NOT include:

- OAuth access tokens.
- Refresh tokens.
- Client secrets.
- Authorization headers.
- JWT contents.
- OAuth authorization codes.
- Raw Gmail bodies.
- Attachment bytes.
- Raw supplier document contents.
- Raw Google response or error bodies.
- Local database or filesystem paths.
- Secret environment variable values.
