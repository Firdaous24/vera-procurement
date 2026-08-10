import json
import unittest

from src.graph.graph_repository import Neo4jGraphRepository


class FakeClient:
    def __init__(self, responses: list[list[dict]]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, dict]] = []

    def run_read(self, query: str, parameters: dict | None = None) -> list[dict]:
        self.calls.append((query, parameters or {}))
        if not self.responses:
            return []
        return self.responses.pop(0)


def node_props(node_id: str, entity_type: str = "PurchasingNeed") -> dict:
    return {
        "id": node_id,
        "entity_type": entity_type,
        "source_path": "kb/test.json",
        "raw_data_json": json.dumps({"id": node_id, "title": "Test node"}),
    }


class GraphRepositoryTests(unittest.TestCase):
    def test_get_node_by_id_returns_normalized_node(self) -> None:
        client = FakeClient([[{"node": node_props("PN_TEST")}]] )
        repository = Neo4jGraphRepository(client)  # type: ignore[arg-type]

        node = repository.get_node_by_id("PN_TEST")

        self.assertIsNotNone(node)
        self.assertEqual(node.id, "PN_TEST")
        self.assertEqual(node.entity_type, "PurchasingNeed")
        self.assertEqual(node.raw_data["title"], "Test node")
        self.assertEqual(client.calls[0][1], {"node_id": "PN_TEST"})

    def test_get_node_by_id_returns_none_when_missing(self) -> None:
        repository = Neo4jGraphRepository(FakeClient([[]]))  # type: ignore[arg-type]

        self.assertIsNone(repository.get_node_by_id("MISSING"))

    def test_get_neighbors_returns_source_relationship_and_target(self) -> None:
        client = FakeClient(
            [
                [
                    {
                        "source": node_props("PN_TEST"),
                        "relationship_type": "BELONGS_TO",
                        "relationship": {
                            "source_path": "kb/test.json",
                            "metadata_json": json.dumps({"field_name": "category_id"}),
                        },
                        "target": node_props("CAT_TEST", "PurchasingCategory"),
                    }
                ]
            ]
        )
        repository = Neo4jGraphRepository(client)  # type: ignore[arg-type]

        neighbors = repository.get_neighbors("PN_TEST")

        self.assertEqual(len(neighbors), 1)
        self.assertEqual(neighbors[0]["source"].id, "PN_TEST")
        self.assertEqual(neighbors[0]["relationship"].relationship_type, "BELONGS_TO")
        self.assertEqual(neighbors[0]["relationship"].metadata["field_name"], "category_id")
        self.assertEqual(neighbors[0]["target"].id, "CAT_TEST")

    def test_get_nodes_by_type_filters_by_entity_type(self) -> None:
        client = FakeClient(
            [[{"node": node_props("SUP_TEST", "Supplier")}]]
        )
        repository = Neo4jGraphRepository(client)  # type: ignore[arg-type]

        nodes = repository.get_nodes_by_type("Supplier")

        self.assertEqual([node.id for node in nodes], ["SUP_TEST"])
        self.assertEqual(client.calls[0][1], {"entity_type": "Supplier"})

    def test_get_relationships_by_type_sanitizes_dynamic_relationship_type(self) -> None:
        client = FakeClient(
            [
                [
                    {
                        "source_id": "PN_TEST",
                        "relationship_type": "BELONGS_TO",
                        "target_id": "CAT_TEST",
                        "relationship": {
                            "source_path": "kb/test.json",
                            "metadata_json": "{}",
                        },
                    }
                ]
            ]
        )
        repository = Neo4jGraphRepository(client)  # type: ignore[arg-type]

        relationships = repository.get_relationships_by_type("belongs-to")

        self.assertEqual(relationships[0].relationship_type, "BELONGS_TO")
        self.assertIn("[r:BELONGS_TO]", client.calls[0][0])

    def test_find_paths_returns_normalized_paths(self) -> None:
        client = FakeClient(
            [
                [
                    {
                        "node_ids": ["PN_TEST", "CAT_TEST"],
                        "relationship_types": ["BELONGS_TO"],
                        "length": 1,
                    }
                ]
            ]
        )
        repository = Neo4jGraphRepository(client)  # type: ignore[arg-type]

        paths = repository.find_paths("PN_TEST", "CAT_TEST", max_depth=2)

        self.assertEqual(paths[0].node_ids, ["PN_TEST", "CAT_TEST"])
        self.assertEqual(paths[0].relationship_types, ["BELONGS_TO"])
        self.assertEqual(paths[0].length, 1)
        self.assertIn("[*1..2]", client.calls[0][0])

    def test_find_paths_rejects_invalid_depth(self) -> None:
        repository = Neo4jGraphRepository(FakeClient([]))  # type: ignore[arg-type]

        with self.assertRaises(ValueError):
            repository.find_paths("A", "B", max_depth=0)

    def test_search_nodes_by_text_uses_limit_and_query(self) -> None:
        client = FakeClient([[{"node": node_props("TC_TEST", "TechnicalClause")}]] )
        repository = Neo4jGraphRepository(client)  # type: ignore[arg-type]

        nodes = repository.search_nodes_by_text("warranty", limit=5)

        self.assertEqual(nodes[0].id, "TC_TEST")
        self.assertEqual(client.calls[0][1], {"query": "warranty", "limit": 5})

    def test_search_nodes_by_text_rejects_invalid_limit(self) -> None:
        repository = Neo4jGraphRepository(FakeClient([]))  # type: ignore[arg-type]

        with self.assertRaises(ValueError):
            repository.search_nodes_by_text("x", limit=0)

    def test_graph_summary_returns_counts_by_type(self) -> None:
        client = FakeClient(
            [
                [{"node_count": 2, "relationship_count": 1}],
                [{"entity_type": "Supplier", "count": 2}],
                [{"relationship_type": "SUBMITTED_BY", "count": 1}],
            ]
        )
        repository = Neo4jGraphRepository(client)  # type: ignore[arg-type]

        summary = repository.graph_summary()

        self.assertEqual(summary["node_count"], 2)
        self.assertEqual(summary["relationship_count"], 1)
        self.assertEqual(summary["node_types"], {"Supplier": 2})
        self.assertEqual(summary["relationship_types"], {"SUBMITTED_BY": 1})


if __name__ == "__main__":
    unittest.main()
