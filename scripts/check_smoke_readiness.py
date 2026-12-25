"""Print a non-secret VERA smoke-test readiness summary.

This script checks environment variable presence only. It does not call Gmail,
register watches, send email, create awards, or print secret values.
"""

from __future__ import annotations

import os


GROUPS = {
    "application": {
        "required": ["EVA_DATABASE_PATH", "EVA_CORS_ORIGINS"],
        "optional": ["VITE_EVA_API_BASE_URL"],
    },
    "gmail_oauth": {
        "required": ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GMAIL_OAUTH_REDIRECT_URI"],
        "optional": ["GMAIL_OAUTH_STATE_TTL_MINUTES"],
    },
    "pubsub": {
        "required": [
            "GMAIL_PUBSUB_TOPIC_NAME",
            "GMAIL_PUBSUB_SUBSCRIPTION_NAME",
            "GMAIL_PUBSUB_WEBHOOK_URL",
        ],
        "optional": ["GMAIL_WATCH_LABEL_IDS", "GMAIL_HISTORY_MAX_MESSAGES"],
    },
    "oidc": {
        "required": [
            "GMAIL_PUBSUB_OIDC_AUDIENCE",
            "GMAIL_PUBSUB_PUSH_SERVICE_ACCOUNT_EMAIL",
        ],
        "optional": [],
    },
    "maintenance": {
        "required": [],
        "optional": [
            "EVA_DISABLE_BACKGROUND_TASKS",
            "GMAIL_PUBSUB_RECOVERY_ENABLED",
            "GMAIL_PUBSUB_RECOVERY_INTERVAL_SECONDS",
            "GMAIL_PUBSUB_RECOVERY_BATCH_SIZE",
            "GMAIL_WATCH_AUTO_RENEW_ENABLED",
            "GMAIL_WATCH_RENEW_CHECK_INTERVAL_SECONDS",
            "GMAIL_WATCH_RENEW_BEFORE_SECONDS",
        ],
    },
}


def main() -> int:
    overall_ready = True
    for name, config in GROUPS.items():
        missing = [item for item in config["required"] if not os.getenv(item, "").strip()]
        status = "READY" if not missing else "NOT READY"
        if missing:
            overall_ready = False
        print(f"{name}: {status}")
        if missing:
            print(f"  missing: {', '.join(missing)}")
    print(f"overall: {'READY' if overall_ready else 'NOT READY'}")
    return 0 if overall_ready else 2


if __name__ == "__main__":
    raise SystemExit(main())
