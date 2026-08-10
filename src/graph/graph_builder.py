"""Build an in-memory graph from EVA Knowledge Base records.

This module intentionally does not implement Neo4j, vector search, GraphRAG, or
LangGraph. It creates a lightweight graph representation that can be used by
future ingestion and retrieval layers.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from src.loaders import KBRecord

logger = logging.getLogger(__name__)


REFERENCE_FIELD_RELATIONSHIPS: dict[str, str] = {
    "category_id": "BELONGS_TO",
    "category_ids": "APPLIES_TO",
    "parent_category_id": "HAS_PARENT",
    "template_id": "USES",
    "template_ids": "USES",
    "specification_template_id": "USES",
    "specification_template": "USES",
    "evaluation_grid_id": "EVALUATED_BY",
    "evaluation_grid": "EVALUATED_BY",
    "scoring_criterion_ids": "CONTAINS",
    "technical_clause_ids": "REQUIRES",
    "administrative_clause_ids": "REQUIRES",
    "supplier_id": "SUBMITTED_BY",
    "supplier_ids": "REFERENCES_SUPPLIER",
    "selected_supplier_id": "SELECTS",
    "tender_id": "RESPONDS_TO",
    "tender_ids": "GENERATED_AS",
    "related_tender_id": "RELATES_TO",
    "source_tender_id": "REUSES_CONTEXT_FROM",
    "response_id": "REFERENCES_RESPONSE",
    "response_ids": "REFERENCES_RESPONSE",
    "supplier_response_ids": "HAS_RESPONSE",
    "selected_response_id": "RECOMMENDS",
    "related_response_id": "RELATES_TO",
    "previous_spec_id": "REUSES",
    "previous_specification_ids": "REUSES",
    "related_decision_id": "RELATES_TO",
    "decision_ids": "REFERENCES_DECISION",
    "rule_set_ids": "GOVERNED_BY",
    "process_id": "FOLLOWS_PROCESS",
    "process_ids": "FOLLOWS_PROCESS",
}

REFERENCE_FIELDS = frozenset(REFERENCE_FIELD_RELATIONSHIPS)
IGNORED_REFERENCE_CONTEXT_FIELDS = frozenset({"target_ids"})


@dataclass(frozen=True)
class GraphNode:
    """A node in EVA's in-memory graph."""

    node_id: str
    node_type: str
    source_path: Path
    raw_data: dict[str, Any]
    source_record_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GraphEdge:
    """A directed edge in EVA's in-memory graph."""

    source_id: str
    relationship_type: str
    target_id: str
    source_path: Path
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OrphanReference:
    """A reference field or relationship whose target node does not exist."""

    source_id: str
    relationship_type: str
    target_id: str
    source_path: Path
    field_name: str | None = None


@dataclass(frozen=True)
class GraphSummary:
    """Summary information for an in-memory graph."""

    node_count: int
    edge_count: int
    node_types: dict[str, int]
    relationship_types: dict[str, int]
    orphan_reference_count: int
    nodes_without_relationships_count: int


@dataclass(frozen=True)
class GraphBuildResult:
    """Result returned by ``KnowledgeGraphBuilder.build``."""

    graph: "InMemoryGraph"
    orphan_references: list[OrphanReference]
    nodes_without_relationships: list[GraphNode]


class InMemoryGraph:
    """Simple directed graph optimized for inspection and tests."""

    def __init__(self, nodes: dict[str, GraphNode], edges: Iterable[GraphEdge]) -> None:
        self.nodes = dict(nodes)
        self.edges = list(edges)
        self._neighbors: dict[str, list[GraphNode]] = defaultdict(list)
        self._edges_by_type: dict[str, list[GraphEdge]] = defaultdict(list)
        self._connected_node_ids: set[str] = set()

        for edge in self.edges:
            target_node = self.nodes.get(edge.target_id)
            if target_node is not None:
                self._neighbors[edge.source_id].append(target_node)
            self._edges_by_type[edge.relationship_type].append(edge)
            self._connected_node_ids.add(edge.source_id)
            self._connected_node_ids.add(edge.target_id)

    def get_node(self, node_id: str) -> GraphNode | None:
        """Return a node by ID, or ``None`` when it is not present."""

        return self.nodes.get(node_id)

    def get_neighbors(self, node_id: str) -> list[GraphNode]:
        """Return outgoing neighbor nodes for the given node ID."""

        return list(self._neighbors.get(node_id, []))

    def get_edges_by_type(self, relationship_type: str) -> list[GraphEdge]:
        """Return all edges with the requested relationship type."""

        return list(self._edges_by_type.get(relationship_type, []))

    def nodes_without_relationships(self) -> list[GraphNode]:
        """Return nodes that are not attached to any edge."""

        return [
            node
            for node_id, node in self.nodes.items()
            if node_id not in self._connected_node_ids
        ]

    def summary(self, orphan_reference_count: int = 0) -> GraphSummary:
        """Return counts for nodes, edges, node types, and relationships."""

        return GraphSummary(
            node_count=len(self.nodes),
            edge_count=len(self.edges),
            node_types=dict(Counter(node.node_type for node in self.nodes.values())),
            relationship_types=dict(Counter(edge.relationship_type for edge in self.edges)),
            orphan_reference_count=orphan_reference_count,
            nodes_without_relationships_count=len(self.nodes_without_relationships()),
        )


class KnowledgeGraphBuilder:
    """Build an in-memory graph from loaded KB records."""

    def build(self, records: Iterable[KBRecord]) -> GraphBuildResult:
        """Build graph nodes and edges from KB records."""

        records_list = list(records)
        logger.info("Building in-memory graph from %s KB records", len(records_list))

        nodes = self._build_nodes(records_list)
        edges, orphan_references = self._build_edges(records_list, nodes)
        graph = InMemoryGraph(nodes, edges)
        nodes_without_relationships = graph.nodes_without_relationships()

        logger.info(
            "Built graph with %s nodes, %s edges, %s orphan references, %s isolated nodes",
            len(nodes),
            len(edges),
            len(orphan_references),
            len(nodes_without_relationships),
        )

        return GraphBuildResult(
            graph=graph,
            orphan_references=orphan_references,
            nodes_without_relationships=nodes_without_relationships,
        )

    @staticmethod
    def _build_nodes(records: Iterable[KBRecord]) -> dict[str, GraphNode]:
        nodes: dict[str, GraphNode] = {}

        for record in records:
            if record.record_id in nodes:
                logger.debug("Skipping duplicate node ID: %s", record.record_id)
                continue

            nodes[record.record_id] = GraphNode(
                node_id=record.record_id,
                node_type=record.entity_type,
                source_path=record.source_path,
                raw_data=record.data,
                source_record_metadata={
                    "entity_type": record.entity_type,
                    "record_id": record.record_id,
                    "source_path": str(record.source_path),
                },
            )

        return nodes

    def _build_edges(
        self, records: Iterable[KBRecord], nodes: dict[str, GraphNode]
    ) -> tuple[list[GraphEdge], list[OrphanReference]]:
        edge_keys: set[tuple[str, str, str]] = set()
        edges: list[GraphEdge] = []
        orphan_references: list[OrphanReference] = []

        for record in records:
            if record.record_id not in nodes:
                continue

            for edge in self._edges_from_graph_relationships(record):
                self._add_edge_or_orphan(edge, nodes, edge_keys, edges, orphan_references)

            for edge in self._edges_from_reference_fields(record):
                self._add_edge_or_orphan(edge, nodes, edge_keys, edges, orphan_references)

        return edges, orphan_references

    @staticmethod
    def _add_edge_or_orphan(
        edge: GraphEdge,
        nodes: dict[str, GraphNode],
        edge_keys: set[tuple[str, str, str]],
        edges: list[GraphEdge],
        orphan_references: list[OrphanReference],
    ) -> None:
        if edge.source_id == edge.target_id:
            return

        edge_key = (edge.source_id, edge.relationship_type, edge.target_id)
        if edge_key in edge_keys:
            return

        if edge.target_id not in nodes:
            orphan_references.append(
                OrphanReference(
                    source_id=edge.source_id,
                    relationship_type=edge.relationship_type,
                    target_id=edge.target_id,
                    source_path=edge.source_path,
                    field_name=edge.metadata.get("field_name"),
                )
            )
            return

        edge_keys.add(edge_key)
        edges.append(edge)

    @staticmethod
    def _edges_from_graph_relationships(record: KBRecord) -> Iterable[GraphEdge]:
        for relationship in record.relationships:
            if not isinstance(relationship, dict):
                continue

            relationship_type = relationship.get("type")
            target_ids = relationship.get("target_ids") or []
            if not relationship_type:
                continue

            for target_id in _as_list(target_ids):
                yield GraphEdge(
                    source_id=record.record_id,
                    relationship_type=str(relationship_type),
                    target_id=str(target_id),
                    source_path=record.source_path,
                    metadata={
                        "source": "graph_relationships",
                        "target_type": relationship.get("target_type"),
                    },
                )

    def _edges_from_reference_fields(self, record: KBRecord) -> Iterable[GraphEdge]:
        for field_name, field_value in self._iter_reference_fields(record.data):
            relationship_type = REFERENCE_FIELD_RELATIONSHIPS[field_name]
            for target_id in _as_list(field_value):
                yield GraphEdge(
                    source_id=record.record_id,
                    relationship_type=relationship_type,
                    target_id=str(target_id),
                    source_path=record.source_path,
                    metadata={
                        "source": "reference_field",
                        "field_name": field_name,
                    },
                )

    def _iter_reference_fields(self, value: Any) -> Iterable[tuple[str, Any]]:
        if isinstance(value, dict):
            for key, child in value.items():
                if key in IGNORED_REFERENCE_CONTEXT_FIELDS:
                    continue
                if key in REFERENCE_FIELDS:
                    yield key, child
                yield from self._iter_reference_fields(child)
        elif isinstance(value, list):
            for item in value:
                yield from self._iter_reference_fields(item)


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return [item for item in value if item is not None and str(item) != ""]
    if isinstance(value, tuple | set):
        return [item for item in value if item is not None and str(item) != ""]
    if value == "":
        return []
    return [value]
