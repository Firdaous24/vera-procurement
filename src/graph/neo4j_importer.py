"""Import EVA's in-memory graph into Neo4j.

The importer uses MERGE so the same graph can be imported multiple times
without creating duplicate nodes or relationships.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from src.loaders import load_kb

from .graph_builder import GraphEdge, GraphNode, InMemoryGraph, KnowledgeGraphBuilder
from .neo4j_client import Neo4jClient

logger = logging.getLogger(__name__)


NODE_MERGE_QUERY = """
MERGE (n:EVAEntity {id: $id})
ON CREATE SET n._eva_import_marker = $import_marker
SET n.entity_type = $entity_type,
    n.source_path = $source_path,
    n.raw_data_json = $raw_data_json
RETURN n._eva_import_marker = $import_marker AS created
""".strip()


@dataclass(frozen=True)
class Neo4jImportSummary:
    """Summary of a Neo4j import operation."""

    imported_nodes: int
    imported_relationships: int
    skipped_duplicate_nodes: int
    skipped_duplicate_relationships: int
    dry_run: bool = False

    def as_dict(self) -> dict[str, int | bool]:
        return {
            "imported_nodes": self.imported_nodes,
            "imported_relationships": self.imported_relationships,
            "skipped_duplicate_nodes": self.skipped_duplicate_nodes,
            "skipped_duplicate_relationships": self.skipped_duplicate_relationships,
            "dry_run": self.dry_run,
        }


class Neo4jGraphImporter:
    """Import an ``InMemoryGraph`` into Neo4j or print Cypher in dry-run mode."""

    def __init__(
        self,
        client: Neo4jClient | None = None,
        *,
        dry_run: bool = False,
        printer: Callable[[str], None] | None = None,
    ) -> None:
        self.client = client
        self.dry_run = dry_run
        self.printer = printer or print
        self.dry_run_queries: list[tuple[str, dict[str, Any]]] = []
        self.import_marker = str(uuid.uuid4())

    def import_graph(self, graph: InMemoryGraph) -> Neo4jImportSummary:
        """Import all nodes and edges from an in-memory graph."""

        logger.info(
            "Starting Neo4j graph import: %s nodes, %s edges, dry_run=%s",
            len(graph.nodes),
            len(graph.edges),
            self.dry_run,
        )

        imported_nodes = 0
        imported_relationships = 0
        skipped_duplicate_nodes = 0
        skipped_duplicate_relationships = 0
        seen_nodes: set[str] = set()
        seen_edges: set[tuple[str, str, str]] = set()

        for node in graph.nodes.values():
            if node.node_id in seen_nodes:
                skipped_duplicate_nodes += 1
                continue
            seen_nodes.add(node.node_id)
            created = self._import_node(node)
            if created:
                imported_nodes += 1
            else:
                skipped_duplicate_nodes += 1

        for edge in graph.edges:
            edge_key = (edge.source_id, edge.relationship_type, edge.target_id)
            if edge_key in seen_edges:
                skipped_duplicate_relationships += 1
                continue
            seen_edges.add(edge_key)
            created = self._import_edge(edge)
            if created:
                imported_relationships += 1
            else:
                skipped_duplicate_relationships += 1

        summary = Neo4jImportSummary(
            imported_nodes=imported_nodes,
            imported_relationships=imported_relationships,
            skipped_duplicate_nodes=skipped_duplicate_nodes,
            skipped_duplicate_relationships=skipped_duplicate_relationships,
            dry_run=self.dry_run,
        )
        logger.info("Neo4j import summary: %s", summary.as_dict())
        return summary

    @staticmethod
    def node_query() -> str:
        """Return the Cypher query used to merge nodes."""

        return NODE_MERGE_QUERY

    @staticmethod
    def relationship_query(relationship_type: str) -> str:
        """Return the Cypher query used to merge a relationship type."""

        safe_type = sanitize_relationship_type(relationship_type)
        return f"""
MATCH (source:EVAEntity {{id: $source_id}})
MATCH (target:EVAEntity {{id: $target_id}})
MERGE (source)-[r:{safe_type}]->(target)
ON CREATE SET r._eva_import_marker = $import_marker
SET r.source_path = $source_path,
    r.metadata_json = $metadata_json
RETURN r._eva_import_marker = $import_marker AS created
""".strip()

    def print_summary(self, summary: Neo4jImportSummary) -> None:
        """Print a human-readable import summary."""

        self.printer(f"Imported nodes: {summary.imported_nodes}")
        self.printer(f"Imported relationships: {summary.imported_relationships}")
        self.printer(f"Skipped duplicate nodes: {summary.skipped_duplicate_nodes}")
        self.printer(
            f"Skipped duplicate relationships: {summary.skipped_duplicate_relationships}"
        )
        self.printer(f"Dry run: {summary.dry_run}")

    def _import_node(self, node: GraphNode) -> bool:
        parameters = {
            "id": node.node_id,
            "entity_type": node.node_type,
            "source_path": str(node.source_path),
            "raw_data_json": json.dumps(node.raw_data, ensure_ascii=False, sort_keys=True),
            "import_marker": self.import_marker,
        }
        return self._execute(NODE_MERGE_QUERY, parameters)

    def _import_edge(self, edge: GraphEdge) -> bool:
        query = self.relationship_query(edge.relationship_type)
        parameters = {
            "source_id": edge.source_id,
            "target_id": edge.target_id,
            "source_path": str(edge.source_path),
            "metadata_json": json.dumps(edge.metadata, ensure_ascii=False, sort_keys=True),
            "import_marker": self.import_marker,
        }
        return self._execute(query, parameters)

    def _execute(self, query: str, parameters: dict[str, Any]) -> bool:
        if self.dry_run:
            self.dry_run_queries.append((query, parameters))
            self.printer(query)
            self.printer(json.dumps(parameters, ensure_ascii=False, sort_keys=True))
            return True

        if self.client is None:
            raise RuntimeError("Neo4j client is required when dry_run is False")
        result = self.client.run_write(query, parameters)
        return _result_created(result)


def sanitize_relationship_type(relationship_type: str) -> str:
    """Sanitize a relationship type for safe insertion into Cypher."""

    sanitized = re.sub(r"[^A-Za-z0-9_]", "_", relationship_type).upper()
    sanitized = re.sub(r"_+", "_", sanitized).strip("_")
    if not sanitized:
        raise ValueError("Relationship type cannot be empty")
    if sanitized[0].isdigit():
        sanitized = f"REL_{sanitized}"
    return sanitized


def _result_created(result: Any) -> bool:
    """Read the ``created`` flag returned by an import query."""

    if result is None:
        return True
    if not result:
        return False

    first_record = result[0]
    if isinstance(first_record, dict):
        return bool(first_record.get("created"))

    try:
        return bool(first_record["created"])
    except (KeyError, TypeError):
        logger.debug("Could not read created flag from Neo4j result: %r", first_record)
        return False


def build_real_kb_graph(kb_dir: str | Path = "kb") -> InMemoryGraph:
    """Load the real EVA KB and build the in-memory graph for import."""

    records = load_kb(kb_dir)
    result = KnowledgeGraphBuilder().build(records)
    if result.orphan_references:
        logger.warning(
            "Graph has %s orphan references; only resolved graph edges will be imported",
            len(result.orphan_references),
        )
    return result.graph


def import_real_kb_graph(
    *,
    kb_dir: str | Path = "kb",
    env_file: str | Path = ".env",
    dry_run: bool = False,
) -> Neo4jImportSummary:
    """Import the real EVA Knowledge Base graph into Neo4j."""

    graph = build_real_kb_graph(kb_dir)
    client: Neo4jClient | None = None

    if not dry_run:
        client = Neo4jClient.from_env(env_file).connect()
        client.verify_connectivity()

    try:
        importer = Neo4jGraphImporter(client=client, dry_run=dry_run)
        summary = importer.import_graph(graph)
        importer.print_summary(summary)
        return summary
    finally:
        if client is not None:
            client.close()


def main() -> None:
    """Command-line entry point for importing the real KB graph into Neo4j."""

    parser = argparse.ArgumentParser(
        description="Import VERA's in-memory Knowledge Base graph into Neo4j."
    )
    parser.add_argument("--kb-dir", default="kb", help="Knowledge Base directory")
    parser.add_argument("--env-file", default=".env", help="Environment file path")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print Cypher queries without executing them",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        help="Logging level",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(levelname)s:%(name)s:%(message)s",
    )
    import_real_kb_graph(
        kb_dir=args.kb_dir,
        env_file=args.env_file,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
