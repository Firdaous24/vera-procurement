import unittest
from pathlib import Path

from src.graph import KnowledgeGraphBuilder
from src.loaders import KBRecord, load_kb


def make_record(
    record_id: str,
    entity_type: str,
    data: dict,
    relationships: list[dict] | None = None,
) -> KBRecord:
    payload = dict(data)
    payload.setdefault("entity_type", entity_type)
    if relationships is not None:
        payload["graph_relationships"] = relationships

    return KBRecord(
        record_id=record_id,
        entity_type=entity_type,
        data=payload,
        source_path=Path("kb/test.json"),
        relationships=relationships or [],
    )


class KnowledgeGraphBuilderTests(unittest.TestCase):
    def test_builds_nodes_from_kb_records(self) -> None:
        records = [
            make_record(
                "PN_TEST",
                "PurchasingNeed",
                {"need_id": "PN_TEST", "category_id": "CAT_TEST"},
            ),
            make_record(
                "CAT_TEST",
                "PurchasingCategory",
                {"category_id": "CAT_TEST", "name": "Test category"},
            ),
        ]

        result = KnowledgeGraphBuilder().build(records)

        self.assertEqual(result.graph.summary().node_count, 2)
        node = result.graph.get_node("PN_TEST")
        self.assertIsNotNone(node)
        self.assertEqual(node.node_type, "PurchasingNeed")
        self.assertEqual(node.raw_data["category_id"], "CAT_TEST")

    def test_creates_edges_from_graph_relationships(self) -> None:
        records = [
            make_record(
                "PN_TEST",
                "PurchasingNeed",
                {"need_id": "PN_TEST"},
                [
                    {
                        "type": "BELONGS_TO",
                        "target_type": "PurchasingCategory",
                        "target_ids": ["CAT_TEST"],
                    }
                ],
            ),
            make_record("CAT_TEST", "PurchasingCategory", {"category_id": "CAT_TEST"}),
        ]

        result = KnowledgeGraphBuilder().build(records)

        edges = result.graph.get_edges_by_type("BELONGS_TO")
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0].source_id, "PN_TEST")
        self.assertEqual(edges[0].target_id, "CAT_TEST")

    def test_creates_edges_from_common_reference_fields(self) -> None:
        records = [
            make_record(
                "PN_TEST",
                "PurchasingNeed",
                {
                    "need_id": "PN_TEST",
                    "category_id": "CAT_TEST",
                    "template_ids": ["ST_TEST"],
                    "evaluation_grid_id": "EC_TEST",
                    "technical_clause_ids": ["TC_TEST"],
                    "administrative_clause_ids": ["AC_TEST"],
                },
            ),
            make_record("CAT_TEST", "PurchasingCategory", {"category_id": "CAT_TEST"}),
            make_record("ST_TEST", "SpecificationTemplate", {"template_id": "ST_TEST"}),
            make_record("EC_TEST", "EvaluationGrid", {"grid_id": "EC_TEST"}),
            make_record("TC_TEST", "TechnicalClause", {"clause_id": "TC_TEST"}),
            make_record("AC_TEST", "AdministrativeClause", {"clause_id": "AC_TEST"}),
        ]

        result = KnowledgeGraphBuilder().build(records)

        self.assertEqual(len(result.graph.get_edges_by_type("BELONGS_TO")), 1)
        self.assertEqual(len(result.graph.get_edges_by_type("USES")), 1)
        self.assertEqual(len(result.graph.get_edges_by_type("EVALUATED_BY")), 1)
        self.assertEqual(len(result.graph.get_edges_by_type("REQUIRES")), 2)
        self.assertEqual(result.orphan_references, [])

    def test_avoids_duplicate_nodes_and_edges(self) -> None:
        records = [
            make_record(
                "PN_TEST",
                "PurchasingNeed",
                {"need_id": "PN_TEST", "category_id": "CAT_TEST"},
                [
                    {
                        "type": "BELONGS_TO",
                        "target_type": "PurchasingCategory",
                        "target_ids": ["CAT_TEST"],
                    }
                ],
            ),
            make_record("PN_TEST", "PurchasingNeed", {"need_id": "PN_TEST"}),
            make_record("CAT_TEST", "PurchasingCategory", {"category_id": "CAT_TEST"}),
        ]

        result = KnowledgeGraphBuilder().build(records)

        self.assertEqual(result.graph.summary().node_count, 2)
        self.assertEqual(len(result.graph.get_edges_by_type("BELONGS_TO")), 1)

    def test_reports_orphan_references(self) -> None:
        records = [
            make_record(
                "SR_TEST",
                "SupplierResponse",
                {"response_id": "SR_TEST", "supplier_id": "SUP_MISSING"},
            )
        ]

        result = KnowledgeGraphBuilder().build(records)

        self.assertEqual(len(result.orphan_references), 1)
        self.assertEqual(result.orphan_references[0].target_id, "SUP_MISSING")
        self.assertEqual(result.orphan_references[0].relationship_type, "SUBMITTED_BY")

    def test_get_neighbors_and_summary(self) -> None:
        records = [
            make_record("SUP_TEST", "Supplier", {"supplier_id": "SUP_TEST"}),
            make_record(
                "SR_TEST",
                "SupplierResponse",
                {"response_id": "SR_TEST", "supplier_id": "SUP_TEST"},
            ),
        ]

        result = KnowledgeGraphBuilder().build(records)

        neighbors = result.graph.get_neighbors("SR_TEST")
        summary = result.graph.summary(len(result.orphan_references))

        self.assertEqual([node.node_id for node in neighbors], ["SUP_TEST"])
        self.assertEqual(summary.node_count, 2)
        self.assertEqual(summary.edge_count, 1)
        self.assertEqual(summary.relationship_types["SUBMITTED_BY"], 1)

    def test_builds_graph_from_real_kb(self) -> None:
        records = load_kb("kb")

        result = KnowledgeGraphBuilder().build(records)
        summary = result.graph.summary(len(result.orphan_references))

        self.assertGreater(summary.node_count, 100)
        self.assertGreater(summary.edge_count, 100)
        self.assertIn("PurchasingNeed", summary.node_types)
        self.assertIn("SupplierResponse", summary.node_types)
        self.assertIn("REQUIRES", summary.relationship_types)


if __name__ == "__main__":
    unittest.main()
