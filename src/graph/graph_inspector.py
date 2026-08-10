"""Inspection helpers for EVA's in-memory graph."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass

from .graph_builder import GraphEdge, GraphNode, InMemoryGraph, OrphanReference


@dataclass(frozen=True)
class NodeInspection:
    """Detailed information about a graph node."""

    node: GraphNode
    outgoing_edges: list[GraphEdge]
    incoming_edges: list[GraphEdge]
    outgoing_neighbors: list[GraphNode]
    incoming_neighbors: list[GraphNode]


class GraphInspector:
    """Read-only inspection API for an ``InMemoryGraph``."""

    def __init__(
        self,
        graph: InMemoryGraph,
        orphan_references: list[OrphanReference] | None = None,
    ) -> None:
        self.graph = graph
        self._orphan_references = list(orphan_references or [])
        self._outgoing_edges: dict[str, list[GraphEdge]] = defaultdict(list)
        self._incoming_edges: dict[str, list[GraphEdge]] = defaultdict(list)

        for edge in graph.edges:
            self._outgoing_edges[edge.source_id].append(edge)
            self._incoming_edges[edge.target_id].append(edge)

    def list_node_types(self) -> dict[str, int]:
        """Return node type counts sorted by type name."""

        counts = Counter(node.node_type for node in self.graph.nodes.values())
        return dict(sorted(counts.items()))

    def list_relationship_types(self) -> dict[str, int]:
        """Return relationship type counts sorted by relationship name."""

        counts = Counter(edge.relationship_type for edge in self.graph.edges)
        return dict(sorted(counts.items()))

    def get_top_connected_nodes(self, limit: int = 10) -> list[tuple[GraphNode, int]]:
        """Return nodes with the highest total incoming plus outgoing degree."""

        degrees: list[tuple[GraphNode, int]] = []
        for node_id, node in self.graph.nodes.items():
            degree = len(self._outgoing_edges.get(node_id, [])) + len(
                self._incoming_edges.get(node_id, [])
            )
            degrees.append((node, degree))

        return sorted(degrees, key=lambda item: (-item[1], item[0].node_id))[:limit]

    def get_isolated_nodes(self) -> list[GraphNode]:
        """Return nodes with no incoming or outgoing relationships."""

        return self.graph.nodes_without_relationships()

    def get_orphan_references(self) -> list[OrphanReference]:
        """Return unresolved references collected during graph construction."""

        return list(self._orphan_references)

    def inspect_node(self, node_id: str) -> NodeInspection | None:
        """Return node details, including incoming and outgoing relationships."""

        node = self.graph.get_node(node_id)
        if node is None:
            return None

        outgoing_edges = list(self._outgoing_edges.get(node_id, []))
        incoming_edges = list(self._incoming_edges.get(node_id, []))

        return NodeInspection(
            node=node,
            outgoing_edges=outgoing_edges,
            incoming_edges=incoming_edges,
            outgoing_neighbors=[
                self.graph.nodes[edge.target_id]
                for edge in outgoing_edges
                if edge.target_id in self.graph.nodes
            ],
            incoming_neighbors=[
                self.graph.nodes[edge.source_id]
                for edge in incoming_edges
                if edge.source_id in self.graph.nodes
            ],
        )

    def show_neighbors(self, node_id: str) -> dict[str, list[GraphNode]]:
        """Return incoming and outgoing neighbors for a node."""

        inspection = self.inspect_node(node_id)
        if inspection is None:
            return {"outgoing": [], "incoming": []}

        return {
            "outgoing": inspection.outgoing_neighbors,
            "incoming": inspection.incoming_neighbors,
        }

    def find_paths(
        self,
        source_id: str,
        target_id: str,
        max_depth: int = 3,
    ) -> list[list[str]]:
        """Find directed paths between two node IDs up to ``max_depth`` edges."""

        if max_depth < 0:
            raise ValueError("max_depth must be greater than or equal to 0")
        if source_id not in self.graph.nodes or target_id not in self.graph.nodes:
            return []
        if source_id == target_id:
            return [[source_id]]

        paths: list[list[str]] = []
        queue: deque[list[str]] = deque([[source_id]])

        while queue:
            path = queue.popleft()
            if len(path) - 1 >= max_depth:
                continue

            current_id = path[-1]
            for edge in self._outgoing_edges.get(current_id, []):
                next_id = edge.target_id
                if next_id in path:
                    continue

                next_path = [*path, next_id]
                if next_id == target_id:
                    paths.append(next_path)
                else:
                    queue.append(next_path)

        return paths

    def summary(self) -> dict[str, object]:
        """Return a compact inspection summary."""

        graph_summary = self.graph.summary(len(self._orphan_references))
        return {
            "node_count": graph_summary.node_count,
            "edge_count": graph_summary.edge_count,
            "orphan_reference_count": graph_summary.orphan_reference_count,
            "isolated_node_count": graph_summary.nodes_without_relationships_count,
            "node_types": graph_summary.node_types,
            "relationship_types": graph_summary.relationship_types,
        }
