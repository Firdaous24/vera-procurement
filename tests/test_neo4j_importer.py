import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.graph import GraphEdge, GraphNode, InMemoryGraph
from src.graph.neo4j_client import Neo4jClient, Neo4jConfigurationError
from src.graph.neo4j_importer import Neo4jGraphImporter, sanitize_relationship_type


class FakeClient:
    def __init__(self, *, created: bool = True) -> None:
        self.created = created
        self.calls: list[tuple[str, dict]] = []

    def run_write(self, query: str, parameters: dict) -> list[dict]:
        self.calls.append((query, parameters))
        return [{"created": self.created}]


def fake_graph_with_duplicate_edge() -> InMemoryGraph:
    nodes = {
        "PN1": GraphNode("PN1", "PurchasingNeed", Path("kb/need.json"), {"need_id": "PN1"}),
        "CAT1": GraphNode(
            "CAT1",
            "PurchasingCategory",
            Path("kb/category.json"),
            {"category_id": "CAT1"},
        ),
    }
    edges = [
        GraphEdge("PN1", "BELONGS_TO", "CAT1", Path("kb/need.json")),
        GraphEdge("PN1", "BELONGS_TO", "CAT1", Path("kb/need.json")),
    ]
    return InMemoryGraph(nodes, edges)


class Neo4jImporterTests(unittest.TestCase):
    def test_sanitizes_relationship_type(self) -> None:
        self.assertEqual(sanitize_relationship_type("belongs-to"), "BELONGS_TO")
        self.assertEqual(sanitize_relationship_type("123 rel"), "REL_123_REL")

    def test_dry_run_prints_cypher_without_client(self) -> None:
        printed: list[str] = []
        importer = Neo4jGraphImporter(dry_run=True, printer=printed.append)

        summary = importer.import_graph(fake_graph_with_duplicate_edge())

        self.assertEqual(summary.imported_nodes, 2)
        self.assertEqual(summary.imported_relationships, 1)
        self.assertEqual(summary.skipped_duplicate_relationships, 1)
        self.assertTrue(summary.dry_run)
        self.assertTrue(any("MERGE (n:EVAEntity" in line for line in printed))
        self.assertTrue(any("MERGE (source)-[r:BELONGS_TO]->(target)" in line for line in printed))
        self.assertEqual(len(importer.dry_run_queries), 3)
        self.assertIn("import_marker", importer.dry_run_queries[0][1])

    def test_import_executes_queries_with_client(self) -> None:
        client = FakeClient()
        importer = Neo4jGraphImporter(client=client)

        summary = importer.import_graph(fake_graph_with_duplicate_edge())

        self.assertEqual(summary.imported_nodes, 2)
        self.assertEqual(summary.imported_relationships, 1)
        self.assertEqual(len(client.calls), 3)
        self.assertEqual(client.calls[0][1]["id"], "PN1")
        self.assertIn("BELONGS_TO", client.calls[-1][0])
        self.assertIn("RETURN n._eva_import_marker = $import_marker AS created", client.calls[0][0])

    def test_existing_neo4j_records_are_counted_as_skipped_duplicates(self) -> None:
        client = FakeClient(created=False)
        importer = Neo4jGraphImporter(client=client)

        summary = importer.import_graph(fake_graph_with_duplicate_edge())

        self.assertEqual(summary.imported_nodes, 0)
        self.assertEqual(summary.imported_relationships, 0)
        self.assertEqual(summary.skipped_duplicate_nodes, 2)
        self.assertEqual(summary.skipped_duplicate_relationships, 2)

    def test_print_summary(self) -> None:
        printed: list[str] = []
        importer = Neo4jGraphImporter(dry_run=True, printer=printed.append)
        summary = importer.import_graph(fake_graph_with_duplicate_edge())

        importer.print_summary(summary)

        self.assertTrue(any("Imported nodes: 2" in line for line in printed))
        self.assertTrue(any("Skipped duplicate relationships: 1" in line for line in printed))

    def test_client_from_env_reads_supported_variables(self) -> None:
        with patch.dict(
            os.environ,
            {
                "NEO4J_URI": "bolt://localhost:7687",
                "NEO4J_USERNAME": "neo4j",
                "NEO4J_PASSWORD": "password",
                "NEO4J_DATABASE": "eva",
            },
            clear=True,
        ):
            client = Neo4jClient.from_env()

        self.assertEqual(client.uri, "bolt://localhost:7687")
        self.assertEqual(client.username, "neo4j")
        self.assertEqual(client.password, "password")
        self.assertEqual(client.database, "eva")

    def test_client_from_env_reads_dotenv_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text(
                "NEO4J_URI=bolt://neo4j:7687\n"
                "NEO4J_USERNAME=neo4j\n"
                "NEO4J_PASSWORD=from_file\n",
                encoding="utf-8",
            )

            with patch.dict(os.environ, {}, clear=True):
                client = Neo4jClient.from_env(env_file)

        self.assertEqual(client.uri, "bolt://neo4j:7687")
        self.assertEqual(client.username, "neo4j")
        self.assertEqual(client.password, "from_file")

    def test_client_connect_requires_environment_configuration(self) -> None:
        client = Neo4jClient()

        with self.assertRaises(Neo4jConfigurationError):
            client.connect()


if __name__ == "__main__":
    unittest.main()
