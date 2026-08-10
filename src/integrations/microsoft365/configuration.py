"""Microsoft 365 integration configuration persistence."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from src.integrations.microsoft365.audit import ExternalAuditService, utc_now
from src.integrations.microsoft365.models import (
    ExternalAuditEventType,
    Microsoft365Configuration,
)
from src.persistence.database import EVADatabase


class SQLiteMicrosoft365ConfigurationRepository:
    """Persist non-secret Microsoft 365 configuration."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def save(self, configuration: Microsoft365Configuration) -> None:
        connection = self.database.connect()
        try:
            connection.execute(
                """
                INSERT INTO microsoft365_configurations (
                    config_id,
                    tenant_id,
                    client_id,
                    graph_base_url,
                    default_sender,
                    sharepoint_site_id,
                    default_drive_id,
                    teams_team_id,
                    teams_channel_id,
                    mail_templates_json,
                    notification_settings_json,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(config_id) DO UPDATE SET
                    tenant_id = excluded.tenant_id,
                    client_id = excluded.client_id,
                    graph_base_url = excluded.graph_base_url,
                    default_sender = excluded.default_sender,
                    sharepoint_site_id = excluded.sharepoint_site_id,
                    default_drive_id = excluded.default_drive_id,
                    teams_team_id = excluded.teams_team_id,
                    teams_channel_id = excluded.teams_channel_id,
                    mail_templates_json = excluded.mail_templates_json,
                    notification_settings_json = excluded.notification_settings_json,
                    updated_at = excluded.updated_at
                """,
                (
                    configuration.config_id,
                    configuration.tenant_id,
                    configuration.client_id,
                    configuration.graph_base_url,
                    configuration.default_sender,
                    configuration.sharepoint_site_id,
                    configuration.default_drive_id,
                    configuration.teams_team_id,
                    configuration.teams_channel_id,
                    json.dumps(configuration.mail_templates, sort_keys=True),
                    json.dumps(configuration.notification_settings, sort_keys=True),
                    configuration.updated_at,
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def get(self, config_id: str = "default") -> Microsoft365Configuration | None:
        connection = self.database.connect()
        try:
            row = connection.execute(
                "SELECT * FROM microsoft365_configurations WHERE config_id = ?",
                (config_id,),
            ).fetchone()
        finally:
            connection.close()
        return _configuration_from_row(row) if row else None


class Microsoft365ConfigurationService:
    """Manage Microsoft 365 non-secret configuration."""

    def __init__(
        self,
        repository: SQLiteMicrosoft365ConfigurationRepository | None = None,
        *,
        audit_service: ExternalAuditService | None = None,
    ) -> None:
        self.repository = repository
        self.audit_service = audit_service
        self._memory: dict[str, Microsoft365Configuration] = {}

    def save_configuration(self, configuration: Microsoft365Configuration) -> Microsoft365Configuration:
        updated = Microsoft365Configuration(
            **{**asdict(configuration), "updated_at": configuration.updated_at or utc_now()}
        )
        if self.repository is None:
            self._memory[updated.config_id] = updated
        else:
            self.repository.save(updated)
        if self.audit_service is not None:
            self.audit_service.append(
                ExternalAuditEventType.CONFIG_UPDATED,
                target="microsoft365_configuration",
                payload={"config_id": updated.config_id, "tenant_id": updated.tenant_id},
            )
        return updated

    def get_configuration(self, config_id: str = "default") -> Microsoft365Configuration | None:
        if self.repository is None:
            return self._memory.get(config_id)
        return self.repository.get(config_id)


def microsoft365_configuration_to_dict(configuration: Microsoft365Configuration) -> dict[str, Any]:
    """Serialize configuration without secrets."""

    return asdict(configuration)


def _configuration_from_row(row: Any) -> Microsoft365Configuration:
    return Microsoft365Configuration(
        config_id=row["config_id"],
        tenant_id=row["tenant_id"],
        client_id=row["client_id"],
        graph_base_url=row["graph_base_url"],
        default_sender=row["default_sender"],
        sharepoint_site_id=row["sharepoint_site_id"],
        default_drive_id=row["default_drive_id"],
        teams_team_id=row["teams_team_id"],
        teams_channel_id=row["teams_channel_id"],
        mail_templates=json.loads(row["mail_templates_json"] or "{}"),
        notification_settings=json.loads(row["notification_settings_json"] or "{}"),
        updated_at=row["updated_at"],
    )
