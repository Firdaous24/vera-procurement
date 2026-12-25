"""SQLite database helpers for EVA persistence."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

DEFAULT_DATABASE_PATH = "data/eva.db"


_ACCOUNT_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS users (
        user_id TEXT PRIMARY KEY,
        email TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL,
        roles TEXT NOT NULL,
        is_active INTEGER NOT NULL,
        must_change_password INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        last_login_at TEXT
    )
    """,
    # One row per way to sign in. "local" uses the user ID as subject and stores an
    # Argon2id hash; an external provider would store its own stable subject.
    """
    CREATE TABLE IF NOT EXISTS user_identities (
        identity_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        provider TEXT NOT NULL,
        subject TEXT NOT NULL,
        password_hash TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE(provider, subject),
        FOREIGN KEY(user_id) REFERENCES users(user_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_user_identities_user_id ON user_identities(user_id)",
    """
    CREATE TABLE IF NOT EXISTS auth_sessions (
        session_hash TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        created_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(user_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_id ON auth_sessions(user_id)",
    """
    CREATE TABLE IF NOT EXISTS auth_events (
        event_id TEXT PRIMARY KEY,
        event_type TEXT NOT NULL,
        email TEXT,
        user_id TEXT,
        actor_user_id TEXT,
        client_ip TEXT,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_auth_events_email ON auth_events(email, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_auth_events_ip ON auth_events(client_ip, created_at)",
)


_OFFER_SCHEMA = (
    # What people add to the offers: judged notes and missing values. Rows are
    # never changed: the latest one of a key wins, the others keep the history.
    """
    CREATE TABLE IF NOT EXISTS offer_score_entries (
        entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
        tender_reference TEXT NOT NULL,
        response_id TEXT NOT NULL,
        entry_key TEXT NOT NULL,
        value_json TEXT NOT NULL,
        comment TEXT NOT NULL,
        entered_by_user_id TEXT NOT NULL,
        entered_by_name TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_offer_score_entries_tender
    ON offer_score_entries(tender_reference, response_id, entry_key)
    """,
)


class PersistenceError(RuntimeError):
    """Raised when SQLite persistence is unavailable."""


class EVADatabase:
    """Small sqlite3 wrapper that owns schema initialization."""

    def __init__(self, database_path: str | os.PathLike[str] | None = None) -> None:
        self.database_path = str(
            database_path or os.getenv("EVA_DATABASE_PATH", DEFAULT_DATABASE_PATH)
        )
        parent = Path(self.database_path).parent
        if str(parent) not in {"", "."}:
            parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        """Open a SQLite connection."""

        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    def initialize(self) -> None:
        """Create persistence tables if they do not already exist."""

        connection = self.connect()
        try:
            try:
                connection.execute("PRAGMA journal_mode = WAL")
            except sqlite3.DatabaseError as exc:
                raise PersistenceError(
                    f"Could not enable SQLite WAL mode: {exc}"
                ) from exc
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS validation_records (
                    validation_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    decision_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS award_decisions (
                    decision_id TEXT PRIMARY KEY,
                    validation_id TEXT NOT NULL UNIQUE,
                    pipeline_run_id TEXT,
                    decision_status TEXT NOT NULL,
                    tender_reference TEXT,
                    record_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            _ensure_column(
                connection,
                "award_decisions",
                "pipeline_run_id",
                "TEXT",
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_award_decisions_tender_reference
                ON award_decisions(tender_reference)
                """
            )
            connection.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_award_decisions_pipeline_run_id
                ON award_decisions(pipeline_run_id)
                WHERE pipeline_run_id IS NOT NULL
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS orchestration_runs (
                    run_id TEXT PRIMARY KEY,
                    request_text TEXT NOT NULL,
                    requested_operation TEXT,
                    selected_operation TEXT,
                    inferred INTEGER,
                    routing_reason TEXT,
                    workflow_name TEXT,
                    request_metadata_json TEXT NOT NULL,
                    validation_requested INTEGER NOT NULL,
                    validation_id TEXT,
                    response_request_id TEXT,
                    source_ids_json TEXT NOT NULL,
                    confidence_score REAL,
                    status TEXT NOT NULL,
                    error_type TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS orchestration_events (
                    event_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    FOREIGN KEY(run_id) REFERENCES orchestration_runs(run_id)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_orchestration_runs_status
                ON orchestration_runs(status)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_orchestration_runs_selected_operation
                ON orchestration_runs(selected_operation)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_orchestration_runs_validation_id
                ON orchestration_runs(validation_id)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_orchestration_runs_created_at
                ON orchestration_runs(created_at)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_orchestration_events_run_id
                ON orchestration_events(run_id)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS eva_workflow_states (
                    workflow_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    current_stage TEXT,
                    state_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS eva_workflow_events (
                    event_id TEXT PRIMARY KEY,
                    workflow_id TEXT NOT NULL,
                    agent_name TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    status TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    input_reference_ids_json TEXT NOT NULL,
                    output_reference_ids_json TEXT NOT NULL,
                    warnings_json TEXT NOT NULL,
                    errors_json TEXT NOT NULL,
                    human_action_json TEXT,
                    FOREIGN KEY(workflow_id) REFERENCES eva_workflow_states(workflow_id)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_eva_workflow_states_status
                ON eva_workflow_states(status)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_eva_workflow_states_current_stage
                ON eva_workflow_states(current_stage)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_eva_workflow_events_workflow_id
                ON eva_workflow_events(workflow_id)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_eva_workflow_events_agent_name
                ON eva_workflow_events(agent_name)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_eva_workflow_events_sequence
                ON eva_workflow_events(sequence)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS procurement_sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    tender_reference TEXT NOT NULL,
                    status TEXT NOT NULL,
                    revision_number INTEGER NOT NULL,
                    readiness INTEGER NOT NULL,
                    generation_allowed INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    session_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS procurement_session_events (
                    event_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor TEXT,
                    timestamp TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES procurement_sessions(session_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS procurement_session_idempotency (
                    idempotency_key TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    request_hash TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES procurement_sessions(session_id)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_procurement_sessions_user_id
                ON procurement_sessions(user_id)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tender_references (
                    tender_reference TEXT PRIMARY KEY COLLATE NOCASE,
                    session_id TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_procurement_sessions_status
                ON procurement_sessions(status)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_procurement_sessions_updated_at
                ON procurement_sessions(updated_at)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_procurement_session_events_session_id
                ON procurement_session_events(session_id)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_procurement_session_events_event_type
                ON procurement_session_events(event_type)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_procurement_session_events_sequence
                ON procurement_session_events(session_id, sequence)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_procurement_session_idempotency_session
                ON procurement_session_idempotency(session_id)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS procurement_learning_objects (
                    learning_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    tender_reference TEXT NOT NULL,
                    learning_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            for column_name, column_type in [
                ("status", "TEXT DEFAULT 'pending_review'"),
                ("confidence", "REAL DEFAULT 0.75"),
                ("source_session_id", "TEXT"),
                ("approved_by", "TEXT"),
                ("approved_at", "TEXT"),
                ("rejection_reason", "TEXT"),
                ("version", "INTEGER DEFAULT 1"),
                ("quality_score", "INTEGER"),
                ("allowed_for_retrieval", "INTEGER DEFAULT 0"),
            ]:
                _ensure_column(
                    connection,
                    "procurement_learning_objects",
                    column_name,
                    column_type,
                )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_procurement_learning_session_id
                ON procurement_learning_objects(session_id)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_procurement_learning_tender_reference
                ON procurement_learning_objects(tender_reference)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_procurement_learning_type
                ON procurement_learning_objects(learning_type)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_specification_runs (
                    generation_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    tender_reference TEXT NOT NULL,
                    session_revision INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    generation_passes INTEGER NOT NULL,
                    model TEXT,
                    provider TEXT,
                    fallback_used INTEGER NOT NULL,
                    overall_quality_score INTEGER,
                    version_number INTEGER NOT NULL,
                    parent_generation_id TEXT,
                    change_summary TEXT NOT NULL,
                    generated_by TEXT,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    specification_json TEXT
                )
                """
            )
            for column_name in [
                "validation_id",
                "submitted_at",
                "submitted_by_name",
                "approved_by_user_id",
                "approved_by_name",
                "approved_at",
            ]:
                _ensure_column(connection, "ai_specification_runs", column_name, "TEXT")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_specification_sections (
                    section_id TEXT PRIMARY KEY,
                    generation_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    section_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    generation_passes INTEGER NOT NULL,
                    confidence REAL NOT NULL,
                    section_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_section_reviews (
                    review_id TEXT PRIMARY KEY,
                    generation_id TEXT NOT NULL,
                    section_id TEXT NOT NULL,
                    section_type TEXT NOT NULL,
                    quality_score INTEGER NOT NULL,
                    rewrite_required INTEGER NOT NULL,
                    review_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_generation_evidence (
                    evidence_id TEXT PRIMARY KEY,
                    generation_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    evidence_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_execution_metrics (
                    metric_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    generation_id TEXT,
                    execution_id TEXT,
                    agent_name TEXT NOT NULL,
                    node_name TEXT NOT NULL,
                    provider TEXT,
                    model TEXT,
                    started_at TEXT NOT NULL,
                    completed_at TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    fallback_used INTEGER NOT NULL,
                    retrieval_source_count INTEGER NOT NULL,
                    prompt_size INTEGER NOT NULL,
                    response_size INTEGER NOT NULL,
                    input_tokens INTEGER DEFAULT 0,
                    output_tokens INTEGER DEFAULT 0,
                    total_tokens INTEGER DEFAULT 0,
                    retry_count INTEGER DEFAULT 0,
                    validation_error_count INTEGER DEFAULT 0,
                    estimated_cost REAL,
                    error_code TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_generation_jobs (
                    job_id TEXT PRIMARY KEY,
                    generation_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    current_section TEXT,
                    completed_sections INTEGER NOT NULL,
                    total_sections INTEGER NOT NULL,
                    progress_percent INTEGER NOT NULL,
                    started_at TEXT,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT,
                    error_code TEXT,
                    error_message TEXT,
                    retry_count INTEGER NOT NULL,
                    cancellation_requested INTEGER NOT NULL,
                    last_successful_step TEXT,
                    specification_json TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_section_review_decisions (
                    decision_id TEXT PRIMARY KEY,
                    generation_id TEXT NOT NULL,
                    section_id TEXT NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    comments TEXT NOT NULL,
                    reviewed_at TEXT NOT NULL,
                    specification_version INTEGER NOT NULL
                )
                """
            )
            for table_name, column_name in [
                ("ai_specification_runs", "session_id"),
                ("ai_specification_runs", "status"),
                ("ai_specification_runs", "tender_reference"),
                ("ai_specification_runs", "version_number"),
                ("ai_specification_sections", "generation_id"),
                ("ai_section_reviews", "generation_id"),
                ("ai_generation_evidence", "generation_id"),
                ("ai_execution_metrics", "session_id"),
                ("ai_execution_metrics", "agent_name"),
                ("ai_execution_metrics", "provider"),
                ("ai_execution_metrics", "status"),
                ("ai_execution_metrics", "started_at"),
                ("ai_generation_jobs", "session_id"),
                ("ai_generation_jobs", "generation_id"),
                ("ai_generation_jobs", "status"),
                ("ai_section_review_decisions", "generation_id"),
                ("ai_section_review_decisions", "section_id"),
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_{table_name}_{column_name}
                    ON {table_name}({column_name})
                    """
                )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS microsoft365_configurations (
                    config_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    graph_base_url TEXT NOT NULL,
                    default_sender TEXT,
                    sharepoint_site_id TEXT,
                    default_drive_id TEXT,
                    teams_team_id TEXT,
                    teams_channel_id TEXT,
                    mail_templates_json TEXT NOT NULL,
                    notification_settings_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS external_integration_audit_events (
                    audit_event_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    tender_reference TEXT,
                    actor TEXT,
                    created_at TEXT NOT NULL,
                    target TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            for column_name in [
                "event_type",
                "tender_reference",
                "created_at",
                "target",
                "status",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_external_integration_audit_{column_name}
                    ON external_integration_audit_events({column_name})
                    """
                )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS incoming_supplier_email_notifications (
                    notification_id TEXT PRIMARY KEY,
                    dedupe_key TEXT NOT NULL UNIQUE,
                    subscription_id TEXT NOT NULL,
                    resource TEXT NOT NULL,
                    change_type TEXT NOT NULL,
                    message_resource_id TEXT,
                    status TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    error_message TEXT
                )
                """
            )
            for column_name in [
                "dedupe_key",
                "subscription_id",
                "resource",
                "change_type",
                "message_resource_id",
                "status",
                "received_at",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS
                        idx_incoming_supplier_email_notifications_{column_name}
                    ON incoming_supplier_email_notifications({column_name})
                    """
                )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_oauth_states (
                    state_id TEXT PRIMARY KEY,
                    state_hash TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    used_at TEXT
                )
                """
            )
            for column_name in [
                "state_hash",
                "expires_at",
                "used_at",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_gmail_oauth_states_{column_name}
                    ON gmail_oauth_states({column_name})
                    """
                )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_oauth_tokens (
                    token_id TEXT PRIMARY KEY,
                    refresh_token TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    token_type TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    metadata_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_gmail_oauth_tokens_created_at
                ON gmail_oauth_tokens(created_at)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_watch_states (
                    account_identity TEXT PRIMARY KEY,
                    email_address TEXT,
                    topic_name TEXT NOT NULL,
                    label_ids_json TEXT NOT NULL,
                    history_id TEXT NOT NULL,
                    expiration TEXT NOT NULL,
                    active INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    state_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_pubsub_notifications (
                    notification_id TEXT PRIMARY KEY,
                    dedupe_key TEXT NOT NULL UNIQUE,
                    account_identity TEXT NOT NULL,
                    email_address TEXT,
                    pubsub_message_id TEXT NOT NULL,
                    publish_time TEXT,
                    subscription TEXT,
                    history_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    processing_run_id TEXT,
                    safe_error TEXT,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    last_attempt_at TEXT,
                    next_retry_at TEXT,
                    received_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    notification_json TEXT NOT NULL
                )
                """
            )
            _ensure_column(connection, "gmail_pubsub_notifications", "attempt_count", "INTEGER NOT NULL DEFAULT 0")
            _ensure_column(connection, "gmail_pubsub_notifications", "last_attempt_at", "TEXT")
            _ensure_column(connection, "gmail_pubsub_notifications", "next_retry_at", "TEXT")
            for column_name in [
                "account_identity",
                "history_id",
                "expiration",
                "active",
                "updated_at",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_gmail_watch_states_{column_name}
                    ON gmail_watch_states({column_name})
                    """
                )
            for column_name in [
                "dedupe_key",
                "account_identity",
                "pubsub_message_id",
                "history_id",
                "status",
                "processing_run_id",
                "next_retry_at",
                "received_at",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_gmail_pubsub_notifications_{column_name}
                    ON gmail_pubsub_notifications({column_name})
                    """
                )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_supplier_responses (
                    response_id TEXT PRIMARY KEY,
                    message_id TEXT NOT NULL UNIQUE,
                    supplier_email TEXT,
                    tender_reference TEXT,
                    extraction_status TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_supplier_response_fields (
                    field_id TEXT PRIMARY KEY,
                    response_id TEXT NOT NULL,
                    field_name TEXT NOT NULL,
                    field_value_json TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    source_type TEXT NOT NULL,
                    source_attachment_id TEXT,
                    evidence TEXT NOT NULL,
                    FOREIGN KEY(response_id)
                        REFERENCES gmail_supplier_responses(response_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_supplier_response_sources (
                    source_id TEXT PRIMARY KEY,
                    response_id TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    attachment_id TEXT,
                    filename TEXT,
                    mime_type TEXT,
                    extraction_status TEXT,
                    warning_count INTEGER NOT NULL,
                    FOREIGN KEY(response_id)
                        REFERENCES gmail_supplier_responses(response_id)
                )
                """
            )
            for column_name in [
                "message_id",
                "supplier_email",
                "tender_reference",
                "extraction_status",
                "created_at",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_gmail_supplier_responses_{column_name}
                    ON gmail_supplier_responses({column_name})
                    """
                )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_gmail_supplier_response_fields_response_id
                ON gmail_supplier_response_fields(response_id)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_gmail_supplier_response_sources_response_id
                ON gmail_supplier_response_sources(response_id)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_supplier_evaluations (
                    evaluation_id TEXT PRIMARY KEY,
                    response_id TEXT NOT NULL,
                    message_id TEXT NOT NULL,
                    supplier_email TEXT,
                    tender_reference TEXT,
                    evaluation_status TEXT NOT NULL,
                    normalized_score REAL NOT NULL,
                    matrix_id TEXT NOT NULL,
                    matrix_version TEXT NOT NULL,
                    configuration_hash TEXT NOT NULL,
                    evaluated_at TEXT NOT NULL,
                    evaluation_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(response_id)
                        REFERENCES gmail_supplier_responses(response_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_supplier_evaluation_criteria (
                    criterion_result_id TEXT PRIMARY KEY,
                    evaluation_id TEXT NOT NULL,
                    criterion_id TEXT NOT NULL,
                    criterion_name TEXT NOT NULL,
                    criterion_type TEXT NOT NULL,
                    weight REAL NOT NULL,
                    score REAL NOT NULL,
                    maximum_score REAL NOT NULL,
                    passed INTEGER NOT NULL,
                    mandatory INTEGER NOT NULL,
                    evidence_field TEXT,
                    explanation TEXT NOT NULL,
                    FOREIGN KEY(evaluation_id)
                        REFERENCES gmail_supplier_evaluations(evaluation_id)
                )
                """
            )
            for column_name in [
                "response_id",
                "message_id",
                "supplier_email",
                "tender_reference",
                "evaluation_status",
                "normalized_score",
                "configuration_hash",
                "created_at",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_gmail_supplier_evaluations_{column_name}
                    ON gmail_supplier_evaluations({column_name})
                    """
                )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_gmail_supplier_evaluation_criteria_evaluation_id
                ON gmail_supplier_evaluation_criteria(evaluation_id)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_supplier_comparisons (
                    comparison_id TEXT PRIMARY KEY,
                    tender_reference TEXT,
                    evaluation_ids_json TEXT NOT NULL,
                    evaluation_source_hash TEXT,
                    winner_evaluation_id TEXT,
                    comparison_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_supplier_comparison_items (
                    comparison_item_id TEXT PRIMARY KEY,
                    comparison_id TEXT NOT NULL,
                    evaluation_id TEXT NOT NULL,
                    response_id TEXT NOT NULL,
                    rank INTEGER NOT NULL,
                    supplier_email TEXT,
                    normalized_score REAL NOT NULL,
                    mandatory_failure_count INTEGER NOT NULL,
                    total_price REAL,
                    currency TEXT,
                    FOREIGN KEY(comparison_id)
                        REFERENCES gmail_supplier_comparisons(comparison_id)
                )
                """
            )
            _ensure_column(
                connection,
                "gmail_supplier_comparisons",
                "evaluation_source_hash",
                "TEXT",
            )
            for column_name in [
                "tender_reference",
                "evaluation_source_hash",
                "winner_evaluation_id",
                "created_at",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_gmail_supplier_comparisons_{column_name}
                    ON gmail_supplier_comparisons({column_name})
                    """
                )
            for column_name in [
                "comparison_id",
                "evaluation_id",
                "response_id",
                "rank",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_gmail_supplier_comparison_items_{column_name}
                    ON gmail_supplier_comparison_items({column_name})
                    """
                )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_award_recommendations (
                    recommendation_id TEXT PRIMARY KEY,
                    comparison_id TEXT NOT NULL,
                    tender_reference TEXT,
                    recommended_evaluation_id TEXT,
                    recommendation_status TEXT NOT NULL,
                    recommendation_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(comparison_id)
                        REFERENCES gmail_supplier_comparisons(comparison_id)
                )
                """
            )
            for column_name in [
                "comparison_id",
                "tender_reference",
                "recommended_evaluation_id",
                "recommendation_status",
                "created_at",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_gmail_award_recommendations_{column_name}
                    ON gmail_award_recommendations({column_name})
                    """
                )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_inbox_processing_runs (
                    processing_run_id TEXT PRIMARY KEY,
                    request_json TEXT NOT NULL,
                    processing_status TEXT NOT NULL,
                    requested_message_count INTEGER NOT NULL,
                    discovered_message_count INTEGER NOT NULL,
                    processed_message_count INTEGER NOT NULL,
                    skipped_message_count INTEGER NOT NULL,
                    failed_message_count INTEGER NOT NULL,
                    dry_run INTEGER NOT NULL,
                    result_json TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_inbox_processing_messages (
                    processing_message_id TEXT PRIMARY KEY,
                    processing_run_id TEXT NOT NULL,
                    processing_identity TEXT NOT NULL,
                    message_id TEXT NOT NULL,
                    processing_status TEXT NOT NULL,
                    response_id TEXT,
                    evaluation_id TEXT,
                    tender_reference TEXT,
                    safe_error TEXT,
                    result_json TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(processing_run_id)
                        REFERENCES gmail_inbox_processing_runs(processing_run_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_inbox_processing_stages (
                    processing_stage_id TEXT PRIMARY KEY,
                    processing_message_id TEXT NOT NULL,
                    stage_name TEXT NOT NULL,
                    stage_status TEXT NOT NULL,
                    warning_count INTEGER NOT NULL,
                    safe_error TEXT,
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    stage_json TEXT NOT NULL,
                    FOREIGN KEY(processing_message_id)
                        REFERENCES gmail_inbox_processing_messages(processing_message_id)
                )
                """
            )
            for column_name in [
                "processing_status",
                "created_at",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_gmail_inbox_processing_runs_{column_name}
                    ON gmail_inbox_processing_runs({column_name})
                    """
                )
            for column_name in [
                "processing_run_id",
                "processing_identity",
                "message_id",
                "processing_status",
                "tender_reference",
                "created_at",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_gmail_inbox_processing_messages_{column_name}
                    ON gmail_inbox_processing_messages({column_name})
                    """
                )
            for column_name in [
                "processing_message_id",
                "stage_name",
                "stage_status",
            ]:
                connection.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_gmail_inbox_processing_stages_{column_name}
                    ON gmail_inbox_processing_stages({column_name})
                    """
                )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS supplier_pipeline_runs (
                    pipeline_run_id TEXT PRIMARY KEY,
                    email_count INTEGER NOT NULL,
                    procurement_email_count INTEGER NOT NULL,
                    detected_submission_count INTEGER NOT NULL,
                    ignored_email_count INTEGER NOT NULL,
                    supplier_count INTEGER NOT NULL,
                    best_supplier_name TEXT,
                    best_supplier_email TEXT,
                    tender_reference TEXT,
                    ranking_snapshot_json TEXT,
                    award_recommendation_snapshot_json TEXT,
                    validation_requested INTEGER NOT NULL,
                    validation_id TEXT,
                    status TEXT NOT NULL,
                    error_type TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS supplier_pipeline_events (
                    event_id TEXT PRIMARY KEY,
                    pipeline_run_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    FOREIGN KEY(pipeline_run_id)
                        REFERENCES supplier_pipeline_runs(pipeline_run_id)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_supplier_pipeline_runs_status
                ON supplier_pipeline_runs(status)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_supplier_pipeline_runs_tender_reference
                ON supplier_pipeline_runs(tender_reference)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_supplier_pipeline_runs_validation_id
                ON supplier_pipeline_runs(validation_id)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_supplier_pipeline_runs_created_at
                ON supplier_pipeline_runs(created_at)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_supplier_pipeline_events_run_id
                ON supplier_pipeline_events(pipeline_run_id)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tender_action_records (
                    action_id TEXT PRIMARY KEY,
                    tender_reference TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    lifecycle_status TEXT NOT NULL,
                    state TEXT NOT NULL,
                    assigned_to TEXT,
                    assigned_role TEXT,
                    acknowledged_by TEXT,
                    acknowledged_at TEXT,
                    resolution_note TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    source_pipeline_run_id TEXT,
                    validation_id TEXT,
                    metadata_json TEXT NOT NULL,
                    record_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tender_action_events (
                    event_id TEXT PRIMARY KEY,
                    action_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    FOREIGN KEY(action_id) REFERENCES tender_action_records(action_id)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_records_action_id
                ON tender_action_records(action_id)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_records_tender_reference
                ON tender_action_records(tender_reference)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_records_state
                ON tender_action_records(state)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_records_assigned_to
                ON tender_action_records(assigned_to)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_records_assigned_role
                ON tender_action_records(assigned_role)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_records_priority
                ON tender_action_records(priority)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_records_updated_at
                ON tender_action_records(updated_at)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_events_action_id
                ON tender_action_events(action_id)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tender_action_reminders (
                    reminder_id TEXT PRIMARY KEY,
                    action_id TEXT NOT NULL,
                    tender_reference TEXT NOT NULL,
                    reminder_type TEXT NOT NULL,
                    state TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    action_priority TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    action_state TEXT NOT NULL,
                    assigned_to TEXT,
                    assigned_role TEXT,
                    due_at TEXT NOT NULL,
                    message TEXT NOT NULL,
                    acknowledged_by TEXT,
                    acknowledged_at TEXT,
                    dismissed_by TEXT,
                    dismissed_at TEXT,
                    dismissal_reason TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    record_json TEXT NOT NULL,
                    FOREIGN KEY(action_id) REFERENCES tender_action_records(action_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tender_action_reminder_events (
                    event_id TEXT PRIMARY KEY,
                    reminder_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    FOREIGN KEY(reminder_id)
                        REFERENCES tender_action_reminders(reminder_id)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_reminders_action_id
                ON tender_action_reminders(action_id)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_reminders_state
                ON tender_action_reminders(state)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_reminders_type
                ON tender_action_reminders(reminder_type)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_reminders_tender_reference
                ON tender_action_reminders(tender_reference)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_reminders_assigned_to
                ON tender_action_reminders(assigned_to)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_reminders_assigned_role
                ON tender_action_reminders(assigned_role)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_reminder_events_reminder_id
                ON tender_action_reminder_events(reminder_id)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tender_action_audit_events (
                    audit_event_id TEXT PRIMARY KEY,
                    action_id TEXT NOT NULL,
                    tender_reference TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    performed_by TEXT,
                    performed_role TEXT,
                    created_at TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_audit_events_action_id
                ON tender_action_audit_events(action_id)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_audit_events_tender_reference
                ON tender_action_audit_events(tender_reference)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_audit_events_event_type
                ON tender_action_audit_events(event_type)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_audit_events_created_at
                ON tender_action_audit_events(created_at)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_audit_events_sequence
                ON tender_action_audit_events(sequence)
                """
            )
            connection.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS
                    idx_tender_action_audit_events_action_sequence
                ON tender_action_audit_events(action_id, sequence)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tender_action_sla (
                    action_id TEXT PRIMARY KEY,
                    tender_reference TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    sla_policy_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    breached_at TEXT,
                    completed_at TEXT,
                    remaining_seconds INTEGER NOT NULL,
                    elapsed_seconds INTEGER NOT NULL,
                    escalation_level INTEGER NOT NULL,
                    record_json TEXT NOT NULL,
                    FOREIGN KEY(action_id) REFERENCES tender_action_records(action_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tender_action_sla_escalations (
                    event_id TEXT PRIMARY KEY,
                    action_id TEXT NOT NULL,
                    tender_reference TEXT NOT NULL,
                    previous_level INTEGER NOT NULL,
                    new_level INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    performed_by TEXT,
                    event_json TEXT NOT NULL,
                    FOREIGN KEY(action_id) REFERENCES tender_action_sla(action_id)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_sla_action_id
                ON tender_action_sla(action_id)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_sla_tender_reference
                ON tender_action_sla(tender_reference)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_sla_status
                ON tender_action_sla(status)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_sla_due_at
                ON tender_action_sla(due_at)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_sla_escalation_level
                ON tender_action_sla(escalation_level)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tender_action_sla_escalations_action_id
                ON tender_action_sla_escalations(action_id)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS
                    idx_tender_action_sla_escalations_tender_reference
                ON tender_action_sla_escalations(tender_reference)
                """
            )
            connection.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS
                    idx_tender_action_sla_escalations_action_level
                ON tender_action_sla_escalations(action_id, new_level)
                """
            )
            for statement in (*_ACCOUNT_SCHEMA, *_OFFER_SCHEMA):
                connection.execute(statement)
            connection.commit()
        finally:
            connection.close()

    def health_check(self) -> bool:
        """Return true when SQLite can execute a lightweight query."""

        try:
            connection = self.connect()
            try:
                row = connection.execute("SELECT 1").fetchone()
            finally:
                connection.close()
        except sqlite3.Error as exc:
            raise PersistenceError(f"SQLite health check failed: {exc}") from exc
        return bool(row and row[0] == 1)


def _ensure_column(
    connection: sqlite3.Connection,
    table_name: str,
    column_name: str,
    column_type: str,
) -> None:
    columns = {
        row["name"]
        for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    }
    if column_name not in columns:
        connection.execute(
            f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}"
        )
