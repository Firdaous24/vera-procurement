import unittest
from pathlib import Path

from src.graph import GraphEdge, GraphInspector, GraphNode, InMemoryGraph, OrphanReference


def fake_graph() -> InMemoryGraph:
    nodes = {
        "A": GraphNode("A", "PurchasingNeed", Path("kb/a.json"), {"need_id": "A"}),
        "B": GraphNode("B", "PurchasingCategory", Path("kb/b.json"), {"category_id": "B"}),
        "C": GraphNode("C", "SpecificationTemplate", Path("kb/c.json"), {"template_id": "C"}),
        "D": GraphNode("D", "TechnicalClause", Path("kb/d.json"), {"clause_id": "D"}),
        "ISO": GraphNode("ISO", "Isolated", Path("kb/isolated.json"), {"id": "ISO"}),
    }
    edges = [
        GraphEdge("A", "BELONGS_TO", "B", Path("kb/a.json")),
        GraphEdge("A", "USES", "C", Path("kb/a.json")),
        GraphEdge("C", "REQUIRES", "D", Path("kb/c.json")),
    ]
    return InMemoryGraph(nodes, edges)


class GraphInspectorTests(unittest.TestCase):
    def test_lists_node_and_relationship_type_counts(self) -> None:
        inspector = GraphInspector(fake_graph())

        self.assertEqual(inspector.list_node_types()["PurchasingNeed"], 1)
        self.assertEqual(inspector.list_relationship_types()["REQUIRES"], 1)

    def test_gets_top_connected_nodes(self) -> None:
        inspector = GraphInspector(fake_graph())

        top = inspector.get_top_connected_nodes(limit=2)

        self.assertEqual(top[0][0].node_id, "A")
        self.assertEqual(top[0][1], 2)

    def test_gets_isolated_nodes_and_orphans(self) -> None:
        orphan = OrphanReference(
            source_id="A",
            relationship_type="USES",
            target_id="MISSING",
            source_path=Path("kb/a.json"),
            field_name="template_ids",
        )
        inspector = GraphInspector(fake_graph(), [orphan])

        self.assertEqual([node.node_id for node in inspector.get_isolated_nodes()], ["ISO"])
        self.assertEqual(inspector.get_orphan_references(), [orphan])

    def test_inspects_node_and_neighbors(self) -> None:
        inspector = GraphInspector(fake_graph())

        inspection = inspector.inspect_node("C")
        neighbors = inspector.show_neighbors("C")

        self.assertIsNotNone(inspection)
        self.assertEqual([node.node_id for node in neighbors["outgoing"]], ["D"])
        self.assertEqual([node.node_id for node in neighbors["incoming"]], ["A"])
        self.assertIsNone(inspector.inspect_node("MISSING"))

    def test_finds_paths_between_nodes_with_max_depth(self) -> None:
        inspector = GraphInspector(fake_graph())

        self.assertEqual(inspector.find_paths("A", "D", max_depth=2), [["A", "C", "D"]])
        self.assertEqual(inspector.find_paths("A", "D", max_depth=1), [])
        self.assertEqual(inspector.find_paths("A", "A", max_depth=0), [["A"]])

    def test_summary(self) -> None:
        inspector = GraphInspector(fake_graph())

        summary = inspector.summary()

        self.assertEqual(summary["node_count"], 5)
        self.assertEqual(summary["edge_count"], 3)
        self.assertEqual(summary["isolated_node_count"], 1)


if __name__ == "__main__":
    unittest.main()
