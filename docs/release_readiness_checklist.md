# VERA Release Readiness Checklist

Use this checklist before promoting VERA to a shared or production-like environment.
It is intentionally operational and does not replace the architecture documentation.

## Before Release

- Run backend validation:
  - `python -m unittest discover`
  - `python -m compileall -q src tests`
- Run frontend validation:
  - `docker compose exec -T eva-frontend npm run lint`
  - `docker compose exec -T eva-frontend npm run test`
  - `docker compose exec -T eva-frontend npm run build`
- Validate Docker configuration:
  - `docker compose config --quiet`
- Run the smoke readiness check:
  - `python scripts/check_smoke_readiness.py`
- Confirm database handling:
  - back up the SQLite database before deployment;
  - review schema changes and rollback impact;
  - confirm no destructive migration is planned.
- Confirm environment configuration:
  - `EVA_DATABASE_PATH`
  - `EVA_CORS_ORIGINS`
  - frontend API base URL
  - background maintenance intentionally enabled or disabled.
- Confirm Gmail OAuth configuration:
  - Google OAuth client ID and secret are present only in environment or secret storage;
  - OAuth redirect URI matches the deployed backend callback URL;
  - Gmail readonly scope is configured.
- Confirm Google Cloud Pub/Sub configuration:
  - Gmail API and Pub/Sub API are enabled;
  - topic and subscription exist;
  - Gmail publisher permission is granted to the topic;
  - push subscription targets the public HTTPS VERA webhook.
- Confirm authenticated push configuration:
  - OIDC audience matches VERA configuration;
  - push service account email matches VERA configuration;
  - reverse proxy preserves the `Authorization` header and request body.
- Confirm Gmail watch registration:
  - watch can be registered;
  - mailbox binding is trusted;
  - watch expiration is visible in the Pub/Sub status endpoint.

## After Deployment

- Check `GET /health`.
- Check `GET /integrations/gmail/pubsub/status`.
- Confirm OAuth connection metadata exists without exposing tokens.
- Confirm watch expiration and trusted mailbox status.
- Confirm pending notification counts are low or expected.
- Send one controlled supplier email test using the smoke-test fixture.
- Verify supplier response extraction and tender resolution.
- Verify Human Validation creation and decision flow.
- Verify audit and traceability views contain safe metadata.

## Rollback Considerations

- Preserve the SQLite database file and token storage.
- Take a database copy before replacing containers or volumes.
- Disable background maintenance with `EVA_DISABLE_BACKGROUND_TASKS=true` if needed.
- Do not delete Pub/Sub subscriptions until pending notifications are understood.
- Do not revoke OAuth credentials unless mailbox processing must stop immediately.
- Prefer restoring the previous container image while keeping persistent data intact.

## Logging Expectations

Operational logs should include safe IDs, statuses, counts, and error types.
They must not include OAuth tokens, refresh tokens, client secrets, authorization
headers, JWT contents, raw Gmail bodies, attachment bytes, raw supplier documents,
raw Google response bodies, or local database paths.
