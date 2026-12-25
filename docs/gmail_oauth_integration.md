# Gmail OAuth And Inbox Integration

This document describes VERA's backend-owned Gmail integration. It supports OAuth authorization, stored refresh-token reuse, read-only inbox metadata retrieval, full message content parsing, deterministic supplier-email detection, secure explicit attachment download, deterministic document text extraction, deterministic supplier-response extraction persistence, deterministic single-response supplier evaluation, deterministic supplier comparison/ranking from persisted evaluations, deterministic award recommendation from persisted comparisons, manual deterministic Gmail inbox processing, authenticated Gmail Pub/Sub-triggered automatic processing, in-process pending-notification recovery, and in-process Gmail watch renewal. It does not provision Google Cloud infrastructure, automatically execute supplier awards, or invoke AI services.

## Purpose

The Gmail OAuth flow lets an administrator authorize VERA to access a Gmail mailbox with the readonly Gmail scope. VERA stores refresh-token metadata in SQLite, refreshes short-lived access tokens on demand, reads recent Gmail message metadata, parses selected full messages, and can classify whether a message looks supplier/procurement-related using deterministic rules.

## Backend Endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /integrations/gmail/oauth/authorize` | Validate configuration, generate a one-time state value, and redirect to Google OAuth. |
| `GET /integrations/gmail/oauth/callback` | Validate OAuth state, exchange authorization code, and persist refresh-token metadata. |
| `GET /integrations/gmail/inbox` | Refresh an access token from the stored refresh token and return recent message metadata. |
| `GET /integrations/gmail/messages/{message_id}` | Refresh an access token and return parsed full message content. |
| `GET /integrations/gmail/messages/{message_id}/classification` | Retrieve the parsed message and classify it with deterministic supplier-email rules. |
| `GET /integrations/gmail/messages/{message_id}/attachments/{attachment_id}` | Download one attachment after validating it against parsed message metadata. |
| `GET /integrations/gmail/messages/{message_id}/attachments/{attachment_id}/extract` | Download one attachment and extract deterministic text from supported document types. |
| `POST /integrations/gmail/messages/{message_id}/supplier-response/extract` | Run deterministic supplier-response extraction and persist the normalized result. |
| `GET /integrations/gmail/supplier-responses` | List persisted Gmail supplier-response extractions. |
| `GET /integrations/gmail/supplier-responses/{response_id}` | Return one persisted Gmail supplier-response extraction. |
| `POST /integrations/gmail/supplier-responses/{response_id}/assign-tender` | Manually assign an unresolved or ambiguous Gmail supplier response to an existing VERA tender. |
| `POST /integrations/gmail/supplier-responses/{response_id}/evaluate` | Deterministically evaluate one persisted Gmail supplier response. |
| `GET /integrations/gmail/supplier-evaluations` | List persisted Gmail supplier-response evaluations. |
| `GET /integrations/gmail/supplier-evaluations/{evaluation_id}` | Return one persisted Gmail supplier-response evaluation. |
| `GET /integrations/gmail/supplier-responses/{response_id}/evaluation` | Return the latest evaluation for one persisted Gmail supplier response. |
| `POST /integrations/gmail/supplier-comparisons` | Compare persisted Gmail supplier evaluations deterministically. |
| `GET /integrations/gmail/supplier-comparisons` | List persisted Gmail supplier comparisons. |
| `GET /integrations/gmail/supplier-comparisons/{comparison_id}` | Return one persisted Gmail supplier comparison. |
| `POST /integrations/gmail/award-recommendations` | Generate deterministic award recommendation support from one persisted comparison. |
| `GET /integrations/gmail/award-recommendations` | List persisted Gmail award recommendations. |
| `GET /integrations/gmail/award-recommendations/{recommendation_id}` | Return one persisted Gmail award recommendation. |
| `GET /integrations/gmail/supplier-comparisons/{comparison_id}/recommendation` | Return the persisted recommendation for one comparison. |
| `POST /integrations/gmail/watch` | Register Gmail `users.watch` for the configured account and Pub/Sub topic. |
| `POST /integrations/gmail/watch/renew` | Renew the Gmail watch when missing or near expiration. |
| `POST /integrations/gmail/pubsub/notifications` | Receive Google Cloud Pub/Sub push notifications and trigger processing from Gmail History API. |
| `POST /integrations/gmail/inbox-processing-runs` | Manually trigger deterministic Gmail inbox processing. |
| `GET /integrations/gmail/inbox-processing-runs` | List persisted Gmail inbox processing runs. |
| `GET /integrations/gmail/inbox-processing-runs/{processing_run_id}` | Return one Gmail inbox processing run. |
| `GET /integrations/gmail/messages/{message_id}/processing-history` | Return processing history for one Gmail message. |
| `GET /tenders/{tender_reference}/gmail/supplier-responses` | List Gmail supplier responses linked to one existing VERA tender. |
| `GET /tenders/{tender_reference}/gmail/supplier-evaluations` | List Gmail supplier evaluations linked to one existing VERA tender. |
| `GET /tenders/{tender_reference}/gmail/latest-comparison` | Return the latest persisted Gmail comparison for one tender. |
| `GET /tenders/{tender_reference}/gmail/recommendation` | Return the latest persisted Gmail recommendation support for one tender. |

## Environment Variables

```env
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GMAIL_OAUTH_REDIRECT_URI=http://localhost:8000/integrations/gmail/oauth/callback
GMAIL_OAUTH_STATE_TTL_MINUTES=30
GMAIL_SUPPLIER_KEYWORDS=rfp,rfq,tender,proposal,quotation,quote,offer,bid,clarification,submission,cahier des charges,appel d'offres,offre,devis
GMAIL_SUPPLIER_ATTACHMENT_KEYWORDS=proposal,quotation,quote,offer,bid,technical,commercial,financial,devis,offre
GMAIL_SUPPLIER_DOMAINS=
GMAIL_MAX_ATTACHMENT_SIZE_MB=15
GMAIL_MAX_EXTRACTED_TEXT_CHARS=500000
GMAIL_MAX_PDF_PAGES=500
GMAIL_MAX_XLSX_SHEETS=20
GMAIL_MAX_XLSX_ROWS_PER_SHEET=5000
GMAIL_MAX_XLSX_COLUMNS=200
GMAIL_MAX_ATTACHMENTS_PER_RESPONSE=10
GMAIL_MAX_EVIDENCE_CHARS=500
GMAIL_MAX_EVALUATION_CRITERIA=50
GMAIL_MAX_EVALUATION_EXPLANATION_CHARS=500
GMAIL_MAX_PROCESSING_MESSAGES=100
GMAIL_PROCESSING_QUERY_MAX_CHARS=500
GMAIL_PROCESSING_ERROR_MAX_CHARS=500
GMAIL_PROCESSING_PIPELINE_VERSION=v1
GMAIL_PROCESSING_ACCOUNT_IDENTITY=gmail-default
GMAIL_PUBSUB_TOPIC_NAME=projects/your-google-project/topics/eva-gmail-supplier-intake
GMAIL_PUBSUB_SUBSCRIPTION_NAME=projects/your-google-project/subscriptions/eva-gmail-supplier-intake-push
GMAIL_PUBSUB_WEBHOOK_URL=https://your-public-host.example.com/integrations/gmail/pubsub/notifications
GMAIL_PUBSUB_OIDC_AUDIENCE=https://your-public-host.example.com/integrations/gmail/pubsub/notifications
GMAIL_PUBSUB_PUSH_SERVICE_ACCOUNT_EMAIL=eva-pubsub-push@your-google-project.iam.gserviceaccount.com
GMAIL_PUBSUB_RECOVERY_ENABLED=true
GMAIL_PUBSUB_RECOVERY_INTERVAL_SECONDS=60
GMAIL_PUBSUB_RECOVERY_BATCH_SIZE=25
GMAIL_PUBSUB_NOTIFICATION_MAX_ATTEMPTS=5
GMAIL_WATCH_LABEL_IDS=INBOX
GMAIL_WATCH_RENEWAL_LEAD_HOURS=24
GMAIL_WATCH_AUTO_RENEW_ENABLED=true
GMAIL_WATCH_RENEW_CHECK_INTERVAL_SECONDS=3600
GMAIL_WATCH_RENEW_BEFORE_SECONDS=86400
GMAIL_HISTORY_MAX_MESSAGES=100
```

The OAuth callback is backend-owned because VERA must keep the client secret and refresh token out of the browser.

If any required variable is missing or empty, the authorization endpoint returns HTTP `500` with the missing variable names in the error message.

`GMAIL_OAUTH_STATE_TTL_MINUTES` controls how long the generated state remains valid. Local Docker development uses `30` minutes to allow enough time for manual Google consent.

## Inbox Reading

After OAuth authorization succeeds, VERA can read Gmail inbox metadata:

```bash
curl "http://localhost:8000/integrations/gmail/inbox?limit=10"
```

The endpoint uses:

- `users.messages.list` with `labelIds=INBOX` to retrieve recent inbox message IDs.
- `users.messages.get` with `format=metadata` to retrieve sender, subject, received date, thread ID, and snippet.

Example response shape:

```json
{
  "status": "ok",
  "data": {
    "count": 1,
    "messages": [
      {
        "message_id": "18fc...",
        "thread_id": "18fc...",
        "sender": "Supplier <supplier@example.com>",
        "subject": "Offer for RFP-2026-IT",
        "received_date": "2026-08-06T12:00:00+00:00",
        "snippet": "Bonjour, veuillez trouver notre offre..."
      }
    ]
  }
}
```

No attachments are downloaded in this phase, and messages outside the Gmail inbox are not returned.

## Full Message Reading

VERA can retrieve and parse one Gmail message by ID:

```bash
curl "http://localhost:8000/integrations/gmail/messages/MESSAGE_ID"
```

The endpoint uses `users.messages.get` with `format=full`. It parses:

- single-part `text/plain` messages;
- single-part `text/html` messages;
- `multipart/alternative`;
- `multipart/mixed`;
- nested MIME parts;
- URL-safe base64 body content.

Attachment contents are not downloaded. VERA returns metadata only:

- `attachment_id`
- `filename`
- `mime_type`
- `estimated_size`

Example response shape:

```json
{
  "status": "ok",
  "data": {
    "message_id": "18fc...",
    "thread_id": "18fc...",
    "sender": "Supplier <supplier@example.com>",
    "recipients": ["procurement@example.com"],
    "cc": ["legal@example.com"],
    "subject": "Offer for RFP-2026-IT",
    "received_date": "2026-08-06T12:00:00+00:00",
    "snippet": "Bonjour, veuillez trouver notre offre...",
    "plain_text_body": "Bonjour, voici notre offre...",
    "html_body": "<p>Bonjour, voici notre offre...</p>",
    "attachments": [
      {
        "attachment_id": "ANGjdJ...",
        "filename": "offer.pdf",
        "mime_type": "application/pdf",
        "estimated_size": 2048
      }
    ]
  }
}
```

## Supplier Email Classification

VERA can classify a parsed Gmail message without AI:

```bash
curl "http://localhost:8000/integrations/gmail/messages/MESSAGE_ID/classification"
```

The classifier evaluates:

- sender domain;
- subject;
- snippet;
- attachment metadata.

It returns deterministic evidence:

```json
{
  "status": "ok",
  "data": {
    "message_id": "18fc...",
    "is_supplier_email": true,
    "confidence": 0.9,
    "matched_rules": [
      "attachment_keyword_match",
      "attachments_present",
      "subject_keyword_match"
    ],
    "matched_keywords": ["offer", "proposal", "rfp"]
  }
}
```

Runtime keyword and domain lists are optional comma-separated environment variables:

- `GMAIL_SUPPLIER_KEYWORDS`
- `GMAIL_SUPPLIER_ATTACHMENT_KEYWORDS`
- `GMAIL_SUPPLIER_DOMAINS`

Configured supplier domains are treated as strong trusted evidence. An exact domain or subdomain match is sufficient to classify a message as supplier-related even when no procurement keyword is present. Keyword matching is boundary-aware, case-insensitive, and supports configured multi-word phrases.

Classification itself does not trigger supplier-response extraction, evaluation, GraphRAG retrieval, LangGraph workflows, or LLM calls. Supplier-response extraction is available only through the explicit extraction endpoint documented below.

## Secure Attachment Download

VERA can download one attachment explicitly by message ID and attachment ID:

```bash
curl -OJ "http://localhost:8000/integrations/gmail/messages/MESSAGE_ID/attachments/ATTACHMENT_ID"
```

The endpoint uses `users.messages.attachments.get`, decodes Gmail URL-safe base64 content, and returns bytes with:

- the MIME type resolved from parsed message metadata;
- a safe `Content-Disposition` filename;
- a `Content-Length` header.

The attachment must already appear in the parsed full-message metadata for that message. VERA does not trust user-provided filenames or paths. Path separators and unsafe filename characters are removed, and a fallback filename such as `gmail-attachment-ATTACHMENT_ID` is used when Gmail has no usable filename.

`GMAIL_MAX_ATTACHMENT_SIZE_MB` controls the maximum downloadable attachment size. The default is `15`; allowed values are `1` through `25`. Oversized metadata or decoded content is rejected before any bytes are returned.

Attachment bytes are not persisted.

## Deterministic Document Text Extraction

VERA can extract text from a supported Gmail attachment after downloading it explicitly:

```bash
curl "http://localhost:8000/integrations/gmail/messages/MESSAGE_ID/attachments/ATTACHMENT_ID/extract"
```

Supported document types:

- PDF: embedded text only, no OCR. Page order is preserved and `page_count` is returned when available. Image-only PDFs return a warning.
- DOCX: paragraphs and table rows are extracted in document order.
- XLSX: visible stored cell values are extracted from worksheets in row order. Formulas are never executed or evaluated.
- TXT and CSV: decoded text preserves line and row order using UTF-8 first, then safe fallback encodings.

Example response shape:

```json
{
  "status": "ok",
  "data": {
    "message_id": "18fc...",
    "attachment_id": "ANGjdJ...",
    "filename": "technical_offer.pdf",
    "mime_type": "application/pdf",
    "detected_document_type": "pdf",
    "extracted_text": "Extracted embedded document text...",
    "page_count": 4,
    "sheet_names": [],
    "warnings": [],
    "extraction_status": "completed"
  }
}
```

Extraction statuses are:

- `completed`
- `completed_with_warnings`
- `failed`
- `unsupported`

Extraction is bounded by these environment limits:

- `GMAIL_MAX_EXTRACTED_TEXT_CHARS`: default `500000`, allowed `1` through `5000000`.
- `GMAIL_MAX_PDF_PAGES`: default `500`, allowed `1` through `5000`.
- `GMAIL_MAX_XLSX_SHEETS`: default `20`, allowed `1` through `100`.
- `GMAIL_MAX_XLSX_ROWS_PER_SHEET`: default `5000`, allowed `1` through `100000`.
- `GMAIL_MAX_XLSX_COLUMNS`: default `200`, allowed `1` through `1000`.

The extractor stops as soon as the configured character budget or PDF page budget is reached. It never performs OCR, never executes macros, never evaluates spreadsheet formulas, never follows external links, never writes attachment bytes to user-controlled paths, and truncates extracted text at the configured limit.

## Deterministic Supplier Response Extraction

VERA can build and persist a normalized supplier response from one Gmail message:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/messages/MESSAGE_ID/supplier-response/extract"
```

The endpoint reuses the existing pipeline:

1. full Gmail message parsing;
2. deterministic supplier-email classification;
3. explicit attachment download for classified supplier messages;
4. deterministic document text extraction for supported attachments;
5. deterministic supplier-response field parsing;
6. SQLite persistence without attachment bytes or OAuth credentials.

Extracted fields are deterministic and evidence-backed:

- `supplier_name`
- `supplier_email`
- `supplier_domain`
- `tender_reference`
- `quotation_reference`
- `currency`
- `total_price`
- `tax_amount`
- `price_including_tax`
- `delivery_lead_time`
- `delivery_date`
- `offer_validity`
- `payment_terms`
- `warranty`
- `country_of_origin`
- `incoterm`
- `contact_name`
- `contact_phone`
- `detected_language`
- `source_message_id`
- `source_attachment_ids`

English and French labels are supported for common quotation fields, including `Total`, `Total HT`, `Total TTC`, `Montant total`, `VAT`, `TVA`, `Currency`, `Devise`, `Delivery time`, `Délai de livraison`, `Validity`, `Validité de l'offre`, `Payment terms`, `Conditions de paiement`, `Warranty`, `Garantie`, `Quotation reference`, `Référence devis`, `Tender reference`, `Référence appel d'offres`, `Incoterm`, and `Country of origin` / `Pays d'origine`.

Values are normalized conservatively:

- prices support `1,234.56` and `1 234,56`;
- currencies are normalized to `EUR`, `USD`, `GBP`, `MAD`, or `CHF`;
- unambiguous dates are returned in ISO format;
- delivery lead time is returned as `{ "value": number, "unit": "days|business_days|weeks|months" }`;
- missing or ambiguous values remain absent and are listed in `missing_fields`.

Persistence tables:

- `gmail_supplier_responses`
- `gmail_supplier_response_fields`
- `gmail_supplier_response_sources`

Processing is idempotent by Gmail message ID. Re-running extraction for the same message updates or reuses the existing deterministic `response_id` instead of creating duplicates. Attachment references and evidence snippets are persisted, but attachment bytes, OAuth tokens, authorization headers, and raw Google error bodies are never stored or returned.

List persisted responses:

```bash
curl "http://localhost:8000/integrations/gmail/supplier-responses?limit=50&offset=0"
```

Optional filters:

- `supplier_email`
- `tender_reference`
- `extraction_status`

Supplier-response extraction limits:

- `GMAIL_MAX_ATTACHMENTS_PER_RESPONSE`: default `10`, allowed `1` through `50`.
- `GMAIL_MAX_EVIDENCE_CHARS`: default `500`, allowed `50` through `2000`.

## Deterministic Supplier Response Evaluation

VERA can evaluate one persisted Gmail supplier response without re-reading Gmail or downloading attachments:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/supplier-responses/RESPONSE_ID/evaluate" \
  -H "Content-Type: application/json" \
  -d "{\"budget\":12000,\"currency\":\"EUR\",\"maximum_delivery_days\":30,\"minimum_warranty_months\":12}"
```

The evaluator reads only normalized rows from `gmail_supplier_responses`, `gmail_supplier_response_fields`, and `gmail_supplier_response_sources`. It evaluates one response independently and never calls Gmail, GraphRAG, LangGraph, an LLM, or attachment processing.

The default local matrix scores:

- `total_price`: 35 points. This is presence-based unless `budget` or `maximum_price` is supplied.
- attachment evidence presence: 20 points. This confirms response evidence exists; it does not establish technical compliance.
- delivery lead time: 15 points.
- warranty: 10 points.
- payment terms: 5 points.
- offer validity: 5 points.
- response completeness: 10 points.

Supported criterion types are `numeric_lower_is_better`, `numeric_higher_is_better`, `presence_required`, `exact_match`, `allowed_values`, `maximum_threshold`, `minimum_threshold`, and `duration_lower_is_better`.

Optional request inputs include `budget`, `currency`, `maximum_price`, `maximum_delivery_days`, `minimum_warranty_months`, `required_incoterms`, `required_country_of_origin`, `mandatory_fields`, `criterion_weights`, and `custom_criteria`.

Single-response price scoring is conservative. VERA does not assign a relative "lowest price" score without supplier comparison data. When no budget or maximum price is supplied, price is scored for presence/completeness only.

Persistence tables:

- `gmail_supplier_evaluations`
- `gmail_supplier_evaluation_criteria`

Evaluation IDs are deterministic from the response ID, matrix ID, matrix version, and normalized configuration hash. Repeating the same evaluation inputs updates or reuses the same record while preserving `created_at`; different inputs create a distinct deterministic evaluation.

List evaluations:

```bash
curl "http://localhost:8000/integrations/gmail/supplier-evaluations?limit=50&offset=0"
```

Optional filters are `response_id`, `supplier_email`, `tender_reference`, `evaluation_status`, and `minimum_normalized_score`.

Evaluation limits:

- `GMAIL_MAX_EVALUATION_CRITERIA`: default `50`, allowed `1` through `100`.
- `GMAIL_MAX_EVALUATION_EXPLANATION_CHARS`: default `500`, allowed `100` through `2000`.

## Deterministic Supplier Comparison

VERA can compare persisted Gmail supplier evaluations for one tender or for an explicit evaluation list:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/supplier-comparisons" \
  -H "Content-Type: application/json" \
  -d "{\"tender_reference\":\"RFP-2026-IT\"}"
```

Explicit evaluation IDs are also supported:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/supplier-comparisons" \
  -H "Content-Type: application/json" \
  -d "{\"evaluation_ids\":[\"EVALUATION-ID-1\",\"EVALUATION-ID-2\"]}"
```

The comparison engine reads only persisted records from `gmail_supplier_evaluations`. It never calls Gmail, downloads attachments, extracts documents, runs supplier-response extraction, invokes GraphRAG, or uses AI.

Selected evaluations must be comparable before ranking. VERA requires the same tender reference and the same evaluation matrix signature: `matrix_id`, `matrix_version`, and `configuration_hash`. Evaluations with missing tender references are rejected conservatively, because VERA cannot safely prove they belong to the same tender. Explicit `evaluation_ids` are also checked for duplicate evaluation IDs and duplicate `response_id` values so the same supplier response cannot appear twice in one comparison.

Ranking is deterministic:

1. suppliers without mandatory failures rank above suppliers with mandatory failures;
2. fewer mandatory failures rank first;
3. higher normalized score ranks first;
4. lower price ranks first only when every compared supplier has a finite non-negative price in the same currency;
5. lower delivery lead time ranks first;
6. higher warranty ranks first;
7. higher response-completeness score ranks first;
8. supplier email, supplier name, and evaluation ID provide stable tie-breakers.

When prices or currencies are missing, invalid, or not comparable, VERA emits one price-comparability warning and continues ranking with the remaining deterministic signals. Missing delivery or warranty values also produce warnings. A single-supplier comparison is allowed, but the result is informational only. Comparison is decision support only; it does not recommend or approve an award.

Persistence tables:

- `gmail_supplier_comparisons`
- `gmail_supplier_comparison_items`

Comparison IDs are deterministic from tender reference plus sorted evaluation IDs. Re-running the same comparison preserves `created_at`; different inputs produce distinct comparison IDs.

List comparisons:

```bash
curl "http://localhost:8000/integrations/gmail/supplier-comparisons?limit=50&offset=0"
```

## Deterministic Award Recommendation

VERA can generate decision-support recommendation records from persisted supplier comparisons:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/award-recommendations" \
  -H "Content-Type: application/json" \
  -d "{\"comparison_id\":\"COMPARISON_ID\"}"
```

The recommendation service consumes only:

- `gmail_supplier_comparisons`
- `gmail_supplier_evaluations`

It never calls Gmail, downloads attachments, extracts documents, reruns supplier-response extraction, reruns evaluation, invokes GraphRAG, or uses AI.

Supported statuses are:

- `supported`
- `supported_with_warnings`
- `blocked`
- `insufficient_data`

A supplier may be recommended only when the comparison is valid, the ranked supplier snapshot still matches the persisted evaluations, at least two suppliers are compared, the first-ranked supplier has no mandatory failures, the linked evaluation status is `completed` or `completed_with_warnings`, and no blocking validation errors are present. Supplier identity must have consistent presence and normalized equality between the ranked snapshot and linked evaluation; the displayed recommended supplier is sourced from the persisted evaluation after validation. Each comparison is bound to the exact evaluation source state used to create it. If evaluations are changed or regenerated, create a new supplier comparison before requesting a recommendation; stale comparison/evaluation combinations and legacy comparisons without an evaluation-source hash are rejected. Blocking conditions produce `recommendation_status=blocked` and populate `blocked_reasons`; they do not select a supplier. Single-supplier comparisons return `recommendation_status=insufficient_data` because competitive evidence is unavailable. Warnings from the selected rank-1 evaluation propagate into `recommendation_warnings` and produce `supported_with_warnings` unless the recommendation is blocked or insufficient.

Every recommendation has `requires_human_validation=true`. The API never returns `approved`, `accepted`, or `winner` as a recommendation status, and it never creates an automatic award decision.

Persistence table:

- `gmail_award_recommendations`

Recommendation IDs are deterministic from comparison ID, recommendation configuration version, a deterministic comparison content hash, and a deterministic hash of the exact linked evaluation set. The evaluation-set hash includes evaluation ID, response ID, tender reference, supplier identity, evaluation status, normalized score, mandatory failures, and matrix signature. Re-running the same recommendation preserves `created_at`; changing recommendation-relevant comparison or evaluation source data creates a distinct recommendation record rather than silently overwriting the old one.

Read recommendations:

```bash
curl "http://localhost:8000/integrations/gmail/award-recommendations?limit=50&offset=0"
curl "http://localhost:8000/integrations/gmail/award-recommendations/RECOMMENDATION_ID"
curl "http://localhost:8000/integrations/gmail/supplier-comparisons/COMPARISON_ID/recommendation"
```

## Manual Inbox Processing

VERA can run manual deterministic Gmail inbox processing through:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/inbox-processing-runs" \
  -H "Content-Type: application/json" \
  -d "{\"message_ids\":[\"MESSAGE_ID_1\",\"MESSAGE_ID_2\"],\"dry_run\":false}"
```

The request accepts explicit `message_ids` or an inbox `query`, plus `max_messages`, optional `tender_reference`, `dry_run`, and `force_reprocess`. Empty requests, duplicate message IDs, oversized queries, control characters, and unsafe limits are rejected before processing.

The canonical tender identity is the existing persisted `tender_reference` used by the Procurement Assistant `Save as Tender` flow, Tender Registry, supplier pipeline history, Gmail supplier-response extraction, Gmail evaluation, Gmail comparison, Gmail recommendation, and Human Validation records. Supplier emails are resolved only to tenders already present in VERA; a free-text supplier reference is not treated as proof that a tender exists.

Stage sequence:

- `inbox_metadata`
- `supplier_classification`
- `full_message`
- `attachments`
- `document_extraction`
- `supplier_response_extraction`
- `supplier_evaluation`
- tender-level `supplier_comparison`
- tender-level `award_recommendation`

`dry_run=true` enables dry-run mode: VERA performs candidate discovery and deterministic supplier classification, then marks mutation stages as skipped. It does not download attachments, extract documents, persist supplier responses, create evaluations, create comparisons, or create recommendations.

Processing is idempotent by Gmail account identity, Gmail message ID, and `GMAIL_PROCESSING_PIPELINE_VERSION`. Completed message identities are skipped by default; failed or incomplete messages may be retried, and `force_reprocess=true` reruns eligible deterministic stages while preserving downstream idempotency through existing deterministic supplier response, evaluation, comparison, and recommendation IDs.

Message failures are isolated. One Gmail message or attachment failure records a safe message/stage error and does not abort unrelated messages. Attachment bytes, OAuth tokens, raw Google error bodies, and supplier document contents are not persisted in processing history.

After successful message-level processing, evaluations produced by the current processing run are grouped by non-empty tender reference. VERA attempts a fresh deterministic comparison only from that exact current-run evaluation set when the selected evaluations are compatible under the comparison rules. Previously persisted evaluations for the same tender are not silently combined into the run; process those messages again with `force_reprocess=true` when they should participate in a fresh comparison. Recommendations are generated only from the newly generated comparison for that selected current-run source state, and single-supplier tenders remain `insufficient_data`.

Tender resolution behavior:

- exact existing tender references link the supplier response to that tender;
- partial matches resolve only when exactly one existing tender matches;
- ambiguous or unknown references persist the response with `requires_human_tender_assignment=true` and skip evaluation safely;
- resolved tenders must provide a usable evaluation matrix in generated tender metadata before automatic evaluation;
- VERA does not fall back to demo/default evaluation percentages when the tender matrix is missing.

Manual assignment is explicit:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/supplier-responses/RESPONSE_ID/assign-tender" \
  -H "Content-Type: application/json" \
  -d "{\"tender_reference\":\"RFP-2026-IT\",\"assigned_by\":\"buyer\",\"reason\":\"Supplier confirmed the reference.\"}"
```

Tender-scoped Gmail views:

```bash
curl "http://localhost:8000/tenders/RFP-2026-IT/gmail/supplier-responses"
curl "http://localhost:8000/tenders/RFP-2026-IT/gmail/supplier-evaluations"
curl "http://localhost:8000/tenders/RFP-2026-IT/gmail/latest-comparison"
curl "http://localhost:8000/tenders/RFP-2026-IT/gmail/recommendation"
```

Persistence tables:

- `gmail_inbox_processing_runs`
- `gmail_inbox_processing_messages`
- `gmail_inbox_processing_stages`

Read history:

```bash
curl "http://localhost:8000/integrations/gmail/inbox-processing-runs?limit=50&offset=0"
curl "http://localhost:8000/integrations/gmail/inbox-processing-runs/PROCESSING_RUN_ID"
curl "http://localhost:8000/integrations/gmail/messages/MESSAGE_ID/processing-history"
```

## Automatic Gmail Pub/Sub Triggering

VERA can register Gmail `users.watch` for the connected procurement mailbox and receive Google Cloud Pub/Sub push notifications when the watched mailbox changes.

Register or renew the watch:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/watch"
curl -X POST "http://localhost:8000/integrations/gmail/watch/renew"
```

The watch endpoint uses the stored Gmail refresh token, reads the authenticated Gmail profile, calls Gmail `users.watch`, and persists an account-scoped cursor in `gmail_watch_states`:

- `account_identity` from `GMAIL_PROCESSING_ACCOUNT_IDENTITY`;
- trusted Gmail `email_address` from `users.me.profile`;
- Pub/Sub `topic_name`;
- watched `label_ids`, default `INBOX`;
- latest Gmail `history_id`;
- watch `expiration`;
- active flag and timestamps.

Gmail watches expire. `POST /integrations/gmail/watch/renew` is explicit and testable; it renews only when the watch is missing, inactive, or within `GMAIL_WATCH_RENEWAL_LEAD_HOURS` of expiration. VERA does not assume Gmail watches are permanent.

Configure Google Cloud Pub/Sub push delivery to:

```text
https://your-public-host.example.com/integrations/gmail/pubsub/notifications
```

Local development usually needs a tunnel such as ngrok or Cloudflare Tunnel because Google Pub/Sub must reach a public HTTPS endpoint.

Pub/Sub push endpoint:

```bash
curl -X POST "http://localhost:8000/integrations/gmail/pubsub/notifications" \
  -H "Content-Type: application/json" \
  -d "{\"message\":{\"messageId\":\"PUBSUB_MESSAGE_ID\",\"data\":\"BASE64_JSON\"},\"subscription\":\"projects/your-google-project/subscriptions/eva-gmail-supplier-intake-push\"}"
```

The Pub/Sub `message.data` field must decode to JSON similar to:

```json
{
  "emailAddress": "procurement@example.com",
  "historyId": "123456"
}
```

Webhook behavior:

- verifies authenticated Pub/Sub push OIDC JWTs when `GMAIL_PUBSUB_OIDC_AUDIENCE` is configured;
- validates Google issuer, audience, token expiry through Google's verifier, and optional service-account email;
- validates the Pub/Sub envelope and base64 payload;
- requires the incoming `subscription` to exactly match `GMAIL_PUBSUB_SUBSCRIPTION_NAME`;
- requires the notification `emailAddress` to match the Gmail account bound during watch registration;
- persists a notification record in `gmail_pubsub_notifications`;
- deduplicates by account identity, Pub/Sub message ID, and Gmail history ID;
- acknowledges valid notifications quickly;
- schedules processing through FastAPI background tasks;
- never logs OAuth tokens, authorization headers, refresh tokens, attachment bytes, or raw Google error bodies.

Processing behavior:

- reads the previous account-scoped Gmail history cursor from `gmail_watch_states`;
- calls Gmail History API from the stored cursor;
- extracts newly added inbox message IDs from `messagesAdded`;
- ignores unrelated history changes such as label updates;
- deduplicates message IDs;
- calls the existing `GmailInboxProcessingService` with explicit message IDs;
- updates the stored history cursor only after safe processing or a safe no-op;
- leaves the cursor unchanged when Gmail reports an expired or invalid history cursor.

Failure and retry behavior:

- malformed Pub/Sub payloads return HTTP `400`;
- unexpected Pub/Sub subscriptions return HTTP `400`;
- Gmail mailbox/account mismatches return HTTP `400`;
- duplicate notifications return `status="duplicate"` and do not retrigger processing;
- duplicate or stale history updates are ignored;
- temporary Gmail API, OAuth refresh, or processing configuration failures are persisted as safe retryable notification failures;
- retryable failures receive bounded exponential backoff and stop after `GMAIL_PUBSUB_NOTIFICATION_MAX_ATTEMPTS`;
- every page of the Gmail history is read before the cursor moves, and every message is processed, in batches of `GMAIL_HISTORY_MAX_MESSAGES`;
- a failed message does not hold back the others: the cursor moves, the notification keeps the list of its failed messages, and only these are retried;
- when none of the new messages can be read, the cursor does not move;
- after the last attempt, the messages given up are listed in `abandoned_message_ids` of the status endpoint: run them again with `POST /integrations/gmail/inbox-processing-runs`;
- renewing the watch keeps the cursor, so the messages not read yet are not skipped;
- expired Gmail history cursors are terminal for that notification and require manual backfill with `POST /integrations/gmail/inbox-processing-runs`.

Durability and runtime behavior:

- VERA persists accepted notifications before returning HTTP `200`;
- `GmailWatchService.recover_pending_notifications()` can resume persisted `pending` or retryable `failed` notifications idempotently after an application restart, and those left in `processing` by a stop, 15 minutes after their last attempt;
- the current FastAPI endpoint schedules in-process background handling after acknowledgement;
- FastAPI startup can launch lightweight in-process loops for pending notification recovery and watch renewal;
- startup does not block on Gmail network calls;
- shutdown cancels the loops cleanly;
- disable the loops for deterministic tests or specialized worker deployments with `EVA_DISABLE_BACKGROUND_TASKS=true`.

Security boundary:

- this implementation enforces configured subscription matching, trusted Gmail account binding, and optional Google OIDC verification for authenticated Pub/Sub push;
- configure `GMAIL_PUBSUB_OIDC_AUDIENCE` to fail closed unless a valid Google-signed bearer token is present;
- configure `GMAIL_PUBSUB_PUSH_SERVICE_ACCOUNT_EMAIL` to bind pushes to the expected Pub/Sub service account;
- JWTs, OAuth tokens, authorization headers, Google raw error bodies, and supplier document contents are not returned or logged.

Operational status:

```bash
curl "http://localhost:8000/integrations/gmail/pubsub/status"
```

The status endpoint returns non-secret operational metadata such as whether a watch is registered, watch expiration, processed/pending/retryable notification counts, terminal failure count, messages given up, and the last successful Pub/Sub notification timestamp.

Production Google Cloud setup:

- Create a Pub/Sub topic, for example `projects/your-google-project/topics/eva-gmail-supplier-intake`.
- Grant Gmail permission to publish to that topic as required by Gmail `users.watch`.
- Create a push subscription targeting VERA's public HTTPS webhook URL.
- Enable authenticated push on that subscription.
- Select a dedicated push service account such as `eva-pubsub-push@your-google-project.iam.gserviceaccount.com`.
- Set the push audience to the exact value configured in `GMAIL_PUBSUB_OIDC_AUDIENCE`, normally the webhook URL.
- Configure VERA with the matching topic, subscription, webhook URL, audience, and service-account email.
- Register or renew the Gmail watch after OAuth is connected.

Use [eva_smoke_test_checklist.md](eva_smoke_test_checklist.md) for the complete live Gmail and Google Cloud Pub/Sub smoke-test runbook.

Persistence tables:

- `gmail_watch_states`
- `gmail_pubsub_notifications`
- existing `gmail_inbox_processing_runs`
- existing `gmail_inbox_processing_messages`
- existing `gmail_inbox_processing_stages`

Manual processing remains available and is useful for dry-runs, backfills, retrying failed messages, or explicitly forcing deterministic reprocessing. Automatic Pub/Sub triggering is only the event source; it reuses the same processing pipeline and persistence history.

## Google Cloud OAuth Configuration

Create or update a Google Cloud OAuth client for a web application.

Authorized redirect URI for local development:

```text
http://localhost:8000/integrations/gmail/oauth/callback
```

Authorized JavaScript origins are not required for this backend authorization-code flow. Only add `http://localhost:5173` if a future frontend-only Google Identity Services flow is introduced.

Required scope:

```text
https://www.googleapis.com/auth/gmail.readonly
```

## Token Storage And Refresh

The implementation stores refresh-token records in SQLite and never returns the refresh token from API responses. OAuth state values are stored as hashes and are single-use.

Inbox, full-message, classification, and attachment download operations use the latest stored refresh token to request a short-lived access token from Google's token endpoint. Access tokens, refresh tokens, authorization codes, client secrets, authorization headers, raw Google error bodies, and raw OAuth state values are not logged or returned.

For production, replace SQLite token storage with an encrypted secret store or vault-backed repository before enabling broad mailbox access.

## Current Limitations

- External distributed worker execution is not implemented.
- Production Google Cloud Pub/Sub infrastructure provisioning is not included.
- Automatic supplier award execution is not implemented.
- Gmail AI analysis is not invoked by this integration.
