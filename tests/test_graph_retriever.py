import unittest
from collections import defaultdict

from src.graph.graph_repository import (
    RepositoryNode,
    RepositoryRelationship,
)
from src.rag.graph_retriever import GraphRetriever


def node(
    node_id: str,
    entity_type: str,
    raw_data: dict,
    source_path: str = "kb/test.json",
) -> RepositoryNode:
    return RepositoryNode(
        id=node_id,
        entity_type=entity_type,
        source_path=source_path,
        raw_data=raw_data,
        properties={"id": node_id, "entity_type": entity_type, "source_path": source_path},
    )


def relationship(
    source_id: str,
    relationship_type: str,
    target_id: str,
) -> RepositoryRelationship:
    return RepositoryRelationship(
        source_id=source_id,
        relationship_type=relationship_type,
        target_id=target_id,
        source_path="kb/test.json",
        metadata={},
        properties={},
    )


class FakeRepository:
    def __init__(self) -> None:
        self.nodes = {
            "CAT_IT_EQUIPMENT": node(
                "CAT_IT_EQUIPMENT",
                "PurchasingCategory",
                {"category_id": "CAT_IT_EQUIPMENT", "name": "IT Equipment"},
            ),
            "PN_LAPTOPS": node(
                "PN_LAPTOPS",
                "PurchasingNeed",
                {
                    "need_id": "PN_LAPTOPS",
                    "category_id": "CAT_IT_EQUIPMENT",
                    "description": "Laptop refresh for finance analysts",
                },
            ),
            "ST_IT_HW": node(
                "ST_IT_HW",
                "SpecificationTemplate",
                {
                    "template_id": "ST_IT_HW",
                    "category_ids": ["CAT_IT_EQUIPMENT"],
                    "title": "IT hardware specification template",
                },
            ),
            "AC_DELIVERY": node(
                "AC_DELIVERY",
                "AdministrativeClause",
                {
                    "clause_id": "AC_DELIVERY",
                    "category_ids": ["CAT_IT_EQUIPMENT"],
                    "title": "Delivery acceptance",
                },
            ),
            "TC_WARRANTY": node(
                "TC_WARRANTY",
                "TechnicalClause",
                {
                    "clause_id": "TC_WARRANTY",
                    "category_ids": ["CAT_IT_EQUIPMENT"],
                    "title": "On-site warranty",
                },
            ),
            "EC_IT": node(
                "EC_IT",
                "EvaluationGrid",
                {
                    "grid_id": "EC_IT",
                    "category_id": "CAT_IT_EQUIPMENT",
                    "title": "IT equipment evaluation grid",
                },
            ),
            "PS_IT": node(
                "PS_IT",
                "PreviousSpecification",
                {
                    "previous_spec_id": "PS_IT",
                    "category_id": "CAT_IT_EQUIPMENT",
                    "title": "Previous laptop refresh specification",
                },
            ),
            "SUP_IT": node(
                "SUP_IT",
                "Supplier",
                {
                    "supplier_id": "SUP_IT",
                    "category_ids": ["CAT_IT_EQUIPMENT"],
                    "name": "Enterprise IT Supplier",
                },
            ),
        }
        self.relationships = [
            relationship("PN_LAPTOPS", "BELONGS_TO", "CAT_IT_EQUIPMENT"),
            relationship("ST_IT_HW", "APPLIES_TO", "CAT_IT_EQUIPMENT"),
            relationship("AC_DELIVERY", "APPLIES_TO", "CAT_IT_EQUIPMENT"),
            relationship("TC_WARRANTY", "APPLIES_TO", "CAT_IT_EQUIPMENT"),
            relationship("EC_IT", "APPLIES_TO", "CAT_IT_EQUIPMENT"),
            relationship("PS_IT", "REUSES", "CAT_IT_EQUIPMENT"),
            relationship("SUP_IT", "APPLIES_TO", "CAT_IT_EQUIPMENT"),
        ]
        self.calls = defaultdict(int)

    def search_nodes_by_text(self, query: str, limit: int = 10) -> list[RepositoryNode]:
        self.calls["search_nodes_by_text"] += 1
        normalized = query.lower().replace("_", " ")
        results = [
            node
            for node in self.nodes.values()
            if normalized in str(node.raw_data).lower().replace("_", " ")
            or normalized in node.id.lower().replace("_", " ")
            or any(token in str(node.raw_data).lower() for token in normalized.split())
        ]
        return results[:limit]

    def get_neighbors(self, node_id: str) -> list[dict]:
        self.calls["get_neighbors"] += 1
        neighbors = []
        for rel in self.relationships:
            if rel.source_id == node_id and rel.target_id in self.nodes:
                neighbors.append(
                    {
                        "source": self.nodes[rel.source_id],
                        "relationship": rel,
                        "target": self.nodes[rel.target_id],
                    }
                )
        return neighbors

    def get_nodes_by_type(self, entity_type: str) -> list[RepositoryNode]:
        self.calls["get_nodes_by_type"] += 1
        return [node for node in self.nodes.values() if node.entity_type == entity_type]

    def get_relationships_by_type(
        self, relationship_type: str
    ) -> list[RepositoryRelationship]:
        self.calls["get_relationships_by_type"] += 1
        return [rel for rel in self.relationships if rel.relationship_type == relationship_type]

    def get_node_by_id(self, node_id: str) -> RepositoryNode | None:
        self.calls["get_node_by_id"] += 1
        return self.nodes.get(node_id)


class GraphRetrieverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repository = FakeRepository()
        self.retriever = GraphRetriever(self.repository)  # type: ignore[arg-type]

    def test_retrieve_by_need_text_combines_text_hits_and_neighbors(self) -> None:
        result = self.retriever.retrieve_by_need_text("laptop finance")

        self.assertIn("PN_LAPTOPS", result.source_ids)
        self.assertIn("CAT_IT_EQUIPMENT", result.source_ids)
        self.assertGreater(result.confidence_score, 0)
        self.assertTrue(result.relationship_paths)
        self.assertEqual(result.metadata["retrieval_method"], "need_text")

    def test_retrieve_templates_uses_category_and_graph_relationships(self) -> None:
        result = self.retriever.retrieve_templates("IT Equipment")

        self.assertIn("ST_IT_HW", result.source_ids)
        self.assertIn("CAT_IT_EQUIPMENT", result.source_ids)
        self.assertTrue(
            any(path.target_id == "CAT_IT_EQUIPMENT" for path in result.relationship_paths)
        )

    def test_retrieve_category_specific_context_methods(self) -> None:
        admin = self.retriever.retrieve_administrative_clauses("CAT_IT_EQUIPMENT")
        technical = self.retriever.retrieve_technical_clauses("CAT_IT_EQUIPMENT")
        grids = self.retriever.retrieve_evaluation_grids("CAT_IT_EQUIPMENT")
        previous = self.retriever.retrieve_previous_specifications("CAT_IT_EQUIPMENT")
        suppliers = self.retriever.retrieve_suppliers("CAT_IT_EQUIPMENT")

        self.assertIn("AC_DELIVERY", admin.source_ids)
        self.assertIn("TC_WARRANTY", technical.source_ids)
        self.assertIn("EC_IT", grids.source_ids)
        self.assertIn("PS_IT", previous.source_ids)
        self.assertIn("SUP_IT", suppliers.source_ids)

    def test_retrieve_complete_procurement_context_merges_results(self) -> None:
        result = self.retriever.retrieve_complete_procurement_context(
            "Need laptops for finance analysts"
        )

        self.assertIn("PN_LAPTOPS", result.source_ids)
        self.assertIn("ST_IT_HW", result.source_ids)
        self.assertIn("AC_DELIVERY", result.source_ids)
        self.assertIn("TC_WARRANTY", result.source_ids)
        self.assertEqual(
            result.metadata["retrieval_method"],
            "complete_procurement_context",
        )
        self.assertEqual(result.metadata["inferred_category"], "CAT_IT_EQUIPMENT")

    def test_empty_result_has_zero_confidence(self) -> None:
        result = self.retriever.retrieve_by_need_text("medical laboratory reagents")

        self.assertEqual(result.retrieved_nodes, [])
        self.assertEqual(result.confidence_score, 0.0)


if __name__ == "__main__":
    unittest.main()
