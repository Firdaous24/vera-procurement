"""GraphRAG-style retrieval over EVA's Neo4j procurement graph.

This layer combines simple text matching, explicit graph relationships, and
neighbor expansion. It intentionally does not implement vector search,
LangGraph orchestration, or LLM generation.
"""

from __future__ import annotations

import json
import logging
from collections import OrderedDict
from typing import Any, Iterable

from src.graph.graph_repository import (
    Neo4jGraphRepository,
    RepositoryNode,
    RepositoryPath,
    RepositoryRelationship,
)

from .models import EvidencePath, RetrievalResult, RetrievedEntity

logger = logging.getLogger(__name__)


CATEGORY_ENTITY_TYPE = "PurchasingCategory"
TYPE_BY_CONTEXT: dict[str, tuple[str, ...]] = {
    "templates": ("SpecificationTemplate",),
    "administrative_clauses": ("AdministrativeClause", "AdministrativeClauseCatalog"),
    "technical_clauses": ("TechnicalClause", "TechnicalClauseCatalog"),
    "evaluation_grids": ("EvaluationGrid", "EvaluationGridCatalog"),
    "previous_specifications": ("PreviousSpecification", "PreviousSpecificationCatalog"),
    "suppliers": ("Supplier", "SupplierCatalog"),
}
GRAPH_EXPANSION_RELATIONSHIPS = (
    "BELONGS_TO",
    "APPLIES_TO",
    "USES",
    "REQUIRES",
    "EVALUATED_BY",
    "REUSES",
    "CONTAINS",
    "SUBMITTED_BY",
    "HAS_RESPONSE",
    "RESPONDS_TO",
)


class GraphRetriever:
    """Retrieve procurement context from the imported EVA Neo4j graph."""

    def __init__(self, repository: Neo4jGraphRepository) -> None:
        self.repository = repository

    def retrieve_by_need_text(self, need_text: str) -> RetrievalResult:
        """Retrieve graph context directly related to free-text purchasing need."""

        logger.info("Retrieving context by need text")
        text_hits = self.repository.search_nodes_by_text(need_text, limit=10)
        entities: OrderedDict[str, RetrievedEntity] = OrderedDict()
        paths: list[EvidencePath] = []
        evidence: list[str] = []

        for node in text_hits:
            self._add_entity(entities, node, 0.75, ["text_match"])
            evidence.append(f"Text match found {node.entity_type} {node.id}")

            for neighbor in self.repository.get_neighbors(node.id)[:8]:
                target = neighbor["target"]
                relationship = neighbor["relationship"]
                self._add_entity(
                    entities,
                    target,
                    0.55,
                    [f"neighbor_of:{node.id}", relationship.relationship_type],
                )
                paths.append(_evidence_from_relationship(relationship))

        return self._result(
            query=need_text,
            entities=entities.values(),
            paths=paths,
            evidence=evidence,
            metadata={"retrieval_method": "need_text", "text_hits": len(text_hits)},
        )

    def retrieve_templates(self, category: str) -> RetrievalResult:
        """Retrieve specification templates relevant to a purchasing category."""

        return self._retrieve_category_entities(
            category,
            TYPE_BY_CONTEXT["templates"],
            "templates",
        )

    def retrieve_administrative_clauses(self, category: str) -> RetrievalResult:
        """Retrieve administrative clauses relevant to a purchasing category."""

        return self._retrieve_category_entities(
            category,
            TYPE_BY_CONTEXT["administrative_clauses"],
            "administrative_clauses",
        )

    def retrieve_technical_clauses(self, category: str) -> RetrievalResult:
        """Retrieve technical clauses relevant to a purchasing category."""

        return self._retrieve_category_entities(
            category,
            TYPE_BY_CONTEXT["technical_clauses"],
            "technical_clauses",
        )

    def retrieve_evaluation_grids(self, category: str) -> RetrievalResult:
        """Retrieve evaluation grids relevant to a purchasing category."""

        return self._retrieve_category_entities(
            category,
            TYPE_BY_CONTEXT["evaluation_grids"],
            "evaluation_grids",
        )

    def retrieve_previous_specifications(self, category: str) -> RetrievalResult:
        """Retrieve previous specification references relevant to a category."""

        return self._retrieve_category_entities(
            category,
            TYPE_BY_CONTEXT["previous_specifications"],
            "previous_specifications",
        )

    def retrieve_suppliers(self, category: str) -> RetrievalResult:
        """Retrieve suppliers relevant to a purchasing category."""

        return self._retrieve_category_entities(
            category,
            TYPE_BY_CONTEXT["suppliers"],
            "suppliers",
        )

    def retrieve_complete_procurement_context(self, need_text: str) -> RetrievalResult:
        """Retrieve a complete procurement context package for a need."""

        logger.info("Retrieving complete procurement context")
        seed_result = self.retrieve_by_need_text(need_text)
        category = self._infer_category(seed_result, need_text)

        sub_results = [
            seed_result,
            self.retrieve_templates(category),
            self.retrieve_administrative_clauses(category),
            self.retrieve_technical_clauses(category),
            self.retrieve_evaluation_grids(category),
            self.retrieve_previous_specifications(category),
            self.retrieve_suppliers(category),
        ]

        entities: OrderedDict[str, RetrievedEntity] = OrderedDict()
        paths: list[EvidencePath] = []
        evidence: list[str] = []
        for result in sub_results:
            for entity in result.retrieved_nodes:
                self._merge_retrieved_entity(entities, entity)
            paths.extend(result.relationship_paths)
            evidence.extend(result.supporting_evidence)

        return self._result(
            query=need_text,
            entities=entities.values(),
            paths=paths,
            evidence=evidence,
            metadata={
                "retrieval_method": "complete_procurement_context",
                "inferred_category": category,
                "component_results": len(sub_results),
            },
        )

    def _retrieve_category_entities(
        self,
        category: str,
        entity_types: tuple[str, ...],
        context_name: str,
    ) -> RetrievalResult:
        logger.info("Retrieving %s for category %s", context_name, category)
        category_node = self._find_category_node(category)
        category_id = category_node.id if category_node else None
        entities: OrderedDict[str, RetrievedEntity] = OrderedDict()
        paths: list[EvidencePath] = []
        evidence: list[str] = []

        if category_node is not None:
            self._add_entity(entities, category_node, 0.65, ["category_anchor"])
            evidence.append(f"Category anchor resolved to {category_node.id}")

        for entity_type in entity_types:
            for node in self.repository.get_nodes_by_type(entity_type):
                score, reasons = self._score_category_match(node, category, category_id)
                if score > 0:
                    self._add_entity(entities, node, score, reasons)
                    evidence.append(
                        f"{entity_type} {node.id} matched category by {', '.join(reasons)}"
                    )

        if category_id:
            related_nodes, relationship_paths = self._related_nodes_for_category(
                category_id,
                entity_types,
            )
            for node, relationship in related_nodes:
                self._add_entity(
                    entities,
                    node,
                    0.8,
                    [f"graph_related_to:{category_id}", relationship.relationship_type],
                )
                evidence.append(
                    f"{node.entity_type} {node.id} is graph-related to {category_id}"
                )
            paths.extend(relationship_paths)

        return self._result(
            query=category,
            entities=entities.values(),
            paths=paths,
            evidence=evidence,
            metadata={
                "retrieval_method": context_name,
                "category_id": category_id,
                "entity_types": list(entity_types),
            },
        )

    def _find_category_node(self, category: str) -> RepositoryNode | None:
        normalized = _normalize(category)

        for node in self.repository.get_nodes_by_type(CATEGORY_ENTITY_TYPE):
            if _node_contains_text(node, normalized):
                return node

        for node in self.repository.search_nodes_by_text(category, limit=10):
            if node.entity_type == CATEGORY_ENTITY_TYPE:
                return node

        return None

    def _related_nodes_for_category(
        self,
        category_id: str,
        entity_types: tuple[str, ...],
    ) -> tuple[list[tuple[RepositoryNode, RepositoryRelationship]], list[EvidencePath]]:
        related: list[tuple[RepositoryNode, RepositoryRelationship]] = []
        paths: list[EvidencePath] = []

        for relationship_type in GRAPH_EXPANSION_RELATIONSHIPS:
            for relationship in self.repository.get_relationships_by_type(
                relationship_type
            ):
                if category_id not in {relationship.source_id, relationship.target_id}:
                    continue

                other_id = (
                    relationship.target_id
                    if relationship.source_id == category_id
                    else relationship.source_id
                )
                node = self.repository.get_node_by_id(other_id)
                if node is None or node.entity_type not in entity_types:
                    continue

                related.append((node, relationship))
                paths.append(_evidence_from_relationship(relationship))

        return related, paths

    def _infer_category(self, seed_result: RetrievalResult, fallback_text: str) -> str:
        for entity in seed_result.retrieved_nodes:
            category_id = entity.raw_data.get("category_id")
            if category_id:
                return str(category_id)
            if entity.entity_type == CATEGORY_ENTITY_TYPE:
                return entity.entity_id

        category_node = self._find_category_node(fallback_text)
        if category_node is not None:
            return category_node.id

        return fallback_text

    @staticmethod
    def _score_category_match(
        node: RepositoryNode,
        category: str,
        category_id: str | None,
    ) -> tuple[float, list[str]]:
        reasons: list[str] = []
        normalized_category = _normalize(category)
        normalized_document = _normalize(_node_text(node))

        if category_id and category_id in json.dumps(node.raw_data, ensure_ascii=False):
            reasons.append("category_id")
        if normalized_category and normalized_category in normalized_document:
            reasons.append("text_match")

        category_tokens = [
            token
            for token in normalized_category.replace("_", " ").split()
            if len(token) > 2 and token not in {"cat", "category", "services"}
        ]
        token_hits = [token for token in category_tokens if token in normalized_document]
        if token_hits:
            reasons.append("category_terms")

        if not reasons:
            return 0.0, []

        score = 0.45 + min(0.35, 0.1 * len(set(reasons)))
        if "category_id" in reasons:
            score += 0.2
        return min(score, 0.95), reasons

    @staticmethod
    def _add_entity(
        entities: OrderedDict[str, RetrievedEntity],
        node: RepositoryNode,
        score: float,
        reasons: list[str],
    ) -> None:
        candidate = RetrievedEntity(
            entity_id=node.id,
            entity_type=node.entity_type,
            source_path=node.source_path,
            raw_data=node.raw_data,
            relevance_score=round(min(score, 1.0), 3),
            match_reasons=list(dict.fromkeys(reasons)),
        )
        existing = entities.get(candidate.entity_id)
        if existing is None:
            entities[candidate.entity_id] = candidate
            return

        merged_reasons = list(
            dict.fromkeys([*existing.match_reasons, *candidate.match_reasons])
        )
        entities[candidate.entity_id] = RetrievedEntity(
            entity_id=existing.entity_id,
            entity_type=existing.entity_type,
            source_path=existing.source_path,
            raw_data=existing.raw_data,
            relevance_score=max(existing.relevance_score, candidate.relevance_score),
            match_reasons=merged_reasons,
        )

    def _merge_retrieved_entity(
        self,
        entities: OrderedDict[str, RetrievedEntity],
        entity: RetrievedEntity,
    ) -> None:
        existing = entities.get(entity.entity_id)
        if existing is None:
            entities[entity.entity_id] = entity
            return
        merged_reasons = list(
            dict.fromkeys([*existing.match_reasons, *entity.match_reasons])
        )
        entities[entity.entity_id] = RetrievedEntity(
            entity_id=existing.entity_id,
            entity_type=existing.entity_type,
            source_path=existing.source_path,
            raw_data=existing.raw_data,
            relevance_score=max(existing.relevance_score, entity.relevance_score),
            match_reasons=merged_reasons,
        )

    @staticmethod
    def _result(
        *,
        query: str,
        entities: Iterable[RetrievedEntity],
        paths: list[EvidencePath],
        evidence: list[str],
        metadata: dict[str, Any],
    ) -> RetrievalResult:
        entity_list = sorted(
            list(entities),
            key=lambda entity: (-entity.relevance_score, entity.entity_type or "", entity.entity_id),
        )
        source_ids = list(dict.fromkeys(entity.entity_id for entity in entity_list))
        confidence = _confidence(entity_list, paths, evidence)
        return RetrievalResult(
            query=query,
            retrieved_nodes=entity_list,
            relationship_paths=paths,
            supporting_evidence=list(dict.fromkeys(evidence)),
            source_ids=source_ids,
            confidence_score=confidence,
            metadata=metadata,
        )


def _evidence_from_relationship(relationship: RepositoryRelationship) -> EvidencePath:
    return EvidencePath(
        source_id=relationship.source_id,
        target_id=relationship.target_id,
        relationship_types=[relationship.relationship_type],
        node_ids=[relationship.source_id, relationship.target_id],
        length=1,
        description=(
            f"{relationship.source_id} -[{relationship.relationship_type}]-> "
            f"{relationship.target_id}"
        ),
    )


def _evidence_from_repository_path(path: RepositoryPath) -> EvidencePath:
    return EvidencePath(
        source_id=path.node_ids[0],
        target_id=path.node_ids[-1],
        relationship_types=path.relationship_types,
        node_ids=path.node_ids,
        length=path.length,
        description=" -> ".join(path.node_ids),
    )


def _confidence(
    entities: list[RetrievedEntity],
    paths: list[EvidencePath],
    evidence: list[str],
) -> float:
    if not entities:
        return 0.0

    entity_component = min(0.45, len(entities) * 0.04)
    path_component = min(0.3, len(paths) * 0.05)
    evidence_component = min(0.15, len(evidence) * 0.03)
    diversity_component = min(
        0.1,
        len({entity.entity_type for entity in entities if entity.entity_type}) * 0.015,
    )
    return round(entity_component + path_component + evidence_component + diversity_component, 3)


def _node_contains_text(node: RepositoryNode, normalized_query: str) -> bool:
    if not normalized_query:
        return False
    return normalized_query in _normalize(_node_text(node))


def _node_text(node: RepositoryNode) -> str:
    return " ".join(
        [
            node.id,
            node.entity_type or "",
            node.source_path or "",
            json.dumps(node.raw_data, ensure_ascii=False, sort_keys=True),
        ]
    )


def _normalize(value: str) -> str:
    return " ".join(str(value).lower().replace("-", " ").replace("_", " ").split())
