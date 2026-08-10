"""Reusable Neo4j query layer for EVA's imported procurement graph.

This module provides read-only graph access helpers. It does not implement
vector search, GraphRAG retrieval, LLM generation, or LangGraph orchestration.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from .neo4j_client import Neo4jClient
from .neo4j_importer import sanitize_relationship_type

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RepositoryNode:
    """A normalized EVA graph node returned by Neo4j queries."""

    id: str
    entity_type: str | None
    source_path: str | None
    raw_data: dict[str, Any]
    properties: dict[str, Any]


@dataclass(frozen=True)
class RepositoryRelationship:
    """A normalized EVA graph relationship returned by Neo4j queries."""

    source_id: str
    relationship_type: str
    target_id: str
    source_path: str | None
    metadata: dict[str, Any]
    properties: dict[str, Any]


@dataclass(frozen=True)
class RepositoryPath:
    """A normalized path between two EVA graph nodes."""

    node_ids: list[str]
    relationship_types: list[str]
    length: int


class Neo4jGraphRepository:
    """Read-only repository for the EVA graph imported into Neo4j."""

    def __init__(self, client: Neo4jClient) -> None:
        self.client = client

    def get_node_by_id(self, node_id: str) -> RepositoryNode | None:
        """Return one graph node by EVA ID."""

        rows = self.client.run_read(
            """
            MATCH (n:EVAEntity {id: $node_id})
            RETURN properties(n) AS node
            LIMIT 1
            """,
            {"node_id": node_id},
        )
        if not rows:
            return None
        return _node_from_properties(_get_value(rows[0], "node"))

    def get_neighbors(self, node_id: str) -> list[dict[str, Any]]:
        """Return outgoing neighbors and relationships for a node."""

        rows = self.client.run_read(
            """
            MATCH (source:EVAEntity {id: $node_id})-[r]->(target:EVAEntity)
            RETURN properties(source) AS source,
                   type(r) AS relationship_type,
                   properties(r) AS relationship,
                   properties(target) AS target
            ORDER BY relationship_type, target.id
            """,
            {"node_id": node_id},
        )
        return [
            {
                "source": _node_from_properties(_get_value(row, "source")),
                "relationship": _relationship_from_properties(
                    _get_value(row, "relationship"),
                    _get_value(row, "relationship_type"),
                    _get_value(row, "source").get("id"),
                    _get_value(row, "target").get("id"),
                ),
                "target": _node_from_properties(_get_value(row, "target")),
            }
            for row in rows
        ]

    def get_nodes_by_type(self, entity_type: str) -> list[RepositoryNode]:
        """Return all nodes with a specific ``entity_type``."""

        rows = self.client.run_read(
            """
            MATCH (n:EVAEntity {entity_type: $entity_type})
            RETURN properties(n) AS node
            ORDER BY n.id
            """,
            {"entity_type": entity_type},
        )
        return [_node_from_properties(_get_value(row, "node")) for row in rows]

    def get_relationships_by_type(
        self, relationship_type: str
    ) -> list[RepositoryRelationship]:
        """Return all relationships with the requested type."""

        safe_type = sanitize_relationship_type(relationship_type)
        rows = self.client.run_read(
            f"""
            MATCH (source:EVAEntity)-[r:{safe_type}]->(target:EVAEntity)
            RETURN source.id AS source_id,
                   type(r) AS relationship_type,
                   target.id AS target_id,
                   properties(r) AS relationship
            ORDER BY source_id, target_id
            """,
            {},
        )
        return [
            _relationship_from_properties(
                _get_value(row, "relationship"),
                _get_value(row, "relationship_type"),
                _get_value(row, "source_id"),
                _get_value(row, "target_id"),
            )
            for row in rows
        ]

    def find_paths(
        self, source_id: str, target_id: str, max_depth: int = 3
    ) -> list[RepositoryPath]:
        """Find paths between two EVA node IDs up to ``max_depth`` hops."""

        if max_depth < 1:
            raise ValueError("max_depth must be greater than or equal to 1")

        rows = self.client.run_read(
            f"""
            MATCH path = (source:EVAEntity {{id: $source_id}})
                -[*1..{int(max_depth)}]->(target:EVAEntity {{id: $target_id}})
            RETURN [node IN nodes(path) | node.id] AS node_ids,
                   [rel IN relationships(path) | type(rel)] AS relationship_types,
                   length(path) AS length
            ORDER BY length ASC
            LIMIT 25
            """,
            {"source_id": source_id, "target_id": target_id},
        )
        return [
            RepositoryPath(
                node_ids=list(_get_value(row, "node_ids")),
                relationship_types=list(_get_value(row, "relationship_types")),
                length=int(_get_value(row, "length")),
            )
            for row in rows
        ]

    def search_nodes_by_text(self, query: str, limit: int = 10) -> list[RepositoryNode]:
        """Search imported node JSON text with case-insensitive substring matching."""

        if limit < 1:
            raise ValueError("limit must be greater than or equal to 1")

        rows = self.client.run_read(
            """
            MATCH (n:EVAEntity)
            WHERE toLower(n.id) CONTAINS toLower($query)
               OR toLower(coalesce(n.entity_type, "")) CONTAINS toLower($query)
               OR toLower(coalesce(n.raw_data_json, "")) CONTAINS toLower($query)
            RETURN properties(n) AS node
            ORDER BY n.entity_type, n.id
            LIMIT $limit
            """,
            {"query": query, "limit": int(limit)},
        )
        return [_node_from_properties(_get_value(row, "node")) for row in rows]

    def graph_summary(self) -> dict[str, Any]:
        """Return graph-wide node and relationship counts."""

        rows = self.client.run_read(
            """
            MATCH (n:EVAEntity)
            WITH count(n) AS node_count
            MATCH ()-[r]->()
            RETURN node_count, count(r) AS relationship_count
            """,
            {},
        )
        node_count = int(_get_value(rows[0], "node_count")) if rows else 0
        relationship_count = (
            int(_get_value(rows[0], "relationship_count")) if rows else 0
        )

        node_type_rows = self.client.run_read(
            """
            MATCH (n:EVAEntity)
            RETURN n.entity_type AS entity_type, count(n) AS count
            ORDER BY count DESC, entity_type
            """,
            {},
        )
        relationship_type_rows = self.client.run_read(
            """
            MATCH ()-[r]->()
            RETURN type(r) AS relationship_type, count(r) AS count
            ORDER BY count DESC, relationship_type
            """,
            {},
        )

        return {
            "node_count": node_count,
            "relationship_count": relationship_count,
            "node_types": {
                str(_get_value(row, "entity_type")): int(_get_value(row, "count"))
                for row in node_type_rows
            },
            "relationship_types": {
                str(_get_value(row, "relationship_type")): int(_get_value(row, "count"))
                for row in relationship_type_rows
            },
        }


def _node_from_properties(properties: dict[str, Any]) -> RepositoryNode:
    raw_data_json = properties.get("raw_data_json") or "{}"
    try:
        raw_data = json.loads(raw_data_json)
    except json.JSONDecodeError:
        logger.warning("Could not parse raw_data_json for node %s", properties.get("id"))
        raw_data = {}

    return RepositoryNode(
        id=str(properties.get("id")),
        entity_type=properties.get("entity_type"),
        source_path=properties.get("source_path"),
        raw_data=raw_data,
        properties=dict(properties),
    )


def _relationship_from_properties(
    properties: dict[str, Any],
    relationship_type: str,
    source_id: str,
    target_id: str,
) -> RepositoryRelationship:
    metadata_json = properties.get("metadata_json") or "{}"
    try:
        metadata = json.loads(metadata_json)
    except json.JSONDecodeError:
        logger.warning(
            "Could not parse metadata_json for relationship %s -> %s",
            source_id,
            target_id,
        )
        metadata = {}

    return RepositoryRelationship(
        source_id=str(source_id),
        relationship_type=str(relationship_type),
        target_id=str(target_id),
        source_path=properties.get("source_path"),
        metadata=metadata,
        properties=dict(properties),
    )


def _get_value(row: Any, key: str) -> Any:
    if isinstance(row, dict):
        return row[key]
    return row[key]
