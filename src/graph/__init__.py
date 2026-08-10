"""In-memory graph utilities for EVA."""

from .graph_builder import (
    GraphBuildResult,
    GraphEdge,
    GraphNode,
    GraphSummary,
    InMemoryGraph,
    KnowledgeGraphBuilder,
    OrphanReference,
)
from .graph_exporter import GraphExporter
from .graph_inspector import GraphInspector, NodeInspection
from .graph_repository import (
    Neo4jGraphRepository,
    RepositoryNode,
    RepositoryPath,
    RepositoryRelationship,
)
from .neo4j_client import Neo4jClient, Neo4jConfigurationError

__all__ = [
    "GraphBuildResult",
    "GraphEdge",
    "GraphNode",
    "GraphSummary",
    "InMemoryGraph",
    "KnowledgeGraphBuilder",
    "GraphExporter",
    "GraphInspector",
    "NodeInspection",
    "Neo4jClient",
    "Neo4jGraphRepository",
    "Neo4jConfigurationError",
    "Neo4jGraphImporter",
    "Neo4jImportSummary",
    "OrphanReference",
    "RepositoryNode",
    "RepositoryPath",
    "RepositoryRelationship",
]


def __getattr__(name: str):
    if name in {"Neo4jGraphImporter", "Neo4jImportSummary"}:
        from .neo4j_importer import Neo4jGraphImporter, Neo4jImportSummary

        return {
            "Neo4jGraphImporter": Neo4jGraphImporter,
            "Neo4jImportSummary": Neo4jImportSummary,
        }[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
