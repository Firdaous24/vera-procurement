import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.graph import GraphEdge, GraphExporter, GraphNode, InMemoryGraph, KnowledgeGraphBuilder
from src.loaders import load_kb


def fake_graph() -> InMemoryGraph:
    nodes = {
        "A": GraphNode("A", "PurchasingNeed", Path("kb/a.json"), {"need_id": "A"}),
        "B": GraphNode("B", "PurchasingCategory", Path("kb/b.json"), {"category_id": "B"}),
    }
    edges = [GraphEdge("A", "BELONGS_TO", "B", Path("kb/a.json"), {"source": "test"})]
    return InMemoryGraph(nodes, edges)


class GraphExporterTests(unittest.TestCase):
    def test_exports_graph_to_json(self) -> None:
        with TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "graph.json"

            exported = GraphExporter(fake_graph()).export_json(output_path)
            payload = json.loads(exported.read_text(encoding="utf-8"))

            self.assertEqual(exported, output_path)
            self.assertEqual(len(payload["nodes"]), 2)
            self.assertEqual(len(payload["edges"]), 1)
            self.assertEqual(payload["edges"][0]["relationship_type"], "BELONGS_TO")

    def test_exports_nodes_and_edges_to_csv(self) -> None:
        with TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            exporter = GraphExporter(fake_graph())

            nodes_path = exporter.export_nodes_csv(output_dir / "nodes.csv")
            edges_path = exporter.export_edges_csv(output_dir / "edges.csv")

            with nodes_path.open("r", encoding="utf-8", newline="") as file_obj:
                node_rows = list(csv.DictReader(file_obj))
            with edges_path.open("r", encoding="utf-8", newline="") as file_obj:
                edge_rows = list(csv.DictReader(file_obj))

            self.assertEqual(len(node_rows), 2)
            self.assertEqual(node_rows[0]["node_id"], "A")
            self.assertEqual(len(edge_rows), 1)
            self.assertEqual(edge_rows[0]["target_id"], "B")

    def test_export_all_returns_all_paths(self) -> None:
        with TemporaryDirectory() as temp_dir:
            exported = GraphExporter(fake_graph()).export_all(temp_dir, prefix="test_graph")

            self.assertEqual(set(exported), {"json", "nodes_csv", "edges_csv"})
            for path in exported.values():
                self.assertTrue(path.exists())

    def test_exports_real_kb_graph(self) -> None:
        with TemporaryDirectory() as temp_dir:
            records = load_kb("kb")
            graph = KnowledgeGraphBuilder().build(records).graph

            exported = GraphExporter(graph).export_all(temp_dir, prefix="real_kb_graph")

            self.assertTrue(exported["json"].exists())
            self.assertTrue(exported["nodes_csv"].exists())
            self.assertTrue(exported["edges_csv"].exists())
            self.assertGreater(exported["json"].stat().st_size, 0)
            self.assertGreater(exported["nodes_csv"].stat().st_size, 0)
            self.assertGreater(exported["edges_csv"].stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
