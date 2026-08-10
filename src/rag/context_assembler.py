"""Assemble GraphRAG retrieval results into structured context packages.

The assembler prepares retrieved graph evidence for future prompt construction.
It does not call an LLM, generate procurement documents, or modify the KB.
"""

from __future__ import annotations

import logging
from collections import OrderedDict, defaultdict
from collections.abc import Iterable

from .models import (
    ContextPackage,
    ContextSection,
    EvidencePath,
    RetrievalResult,
    RetrievedEntity,
)

logger = logging.getLogger(__name__)


SECTION_ORDER = [
    "purchasing_need",
    "category",
    "templates",
    "administrative_clauses",
    "technical_clauses",
    "evaluation_grids",
    "previous_specifications",
    "suppliers",
    "supporting_entities",
]

SECTION_TITLES = {
    "purchasing_need": "Purchasing Need",
    "category": "Purchasing Category",
    "templates": "Specification Templates",
    "administrative_clauses": "Administrative Clauses",
    "technical_clauses": "Technical Clauses",
    "evaluation_grids": "Evaluation Grids",
    "previous_specifications": "Previous Specifications",
    "suppliers": "Suppliers",
    "supporting_entities": "Supporting Entities",
}

SECTION_BY_ENTITY_TYPE = {
    "PurchasingNeed": "purchasing_need",
    "PurchasingCategory": "category",
    "PurchasingCategoryCatalog": "category",
    "SpecificationTemplate": "templates",
    "SpecificationTemplateCatalog": "templates",
    "AdministrativeClause": "administrative_clauses",
    "AdministrativeClauseCatalog": "administrative_clauses",
    "TechnicalClause": "technical_clauses",
    "TechnicalClauseCatalog": "technical_clauses",
    "EvaluationGrid": "evaluation_grids",
    "EvaluationGridCatalog": "evaluation_grids",
    "PreviousSpecification": "previous_specifications",
    "PreviousSpecificationCatalog": "previous_specifications",
    "Supplier": "suppliers",
    "SupplierCatalog": "suppliers",
}


class RetrievalContextAssembler:
    """Build a prompt-ready context package from one or more retrieval results."""

    def assemble(
        self,
        retrieval_results: RetrievalResult | Iterable[RetrievalResult],
        *,
        max_entities: int = 50,
    ) -> ContextPackage:
        """Assemble retrieval results into a grouped context package."""

        if max_entities < 1:
            raise ValueError("max_entities must be greater than or equal to 1")

        results = _as_result_list(retrieval_results)
        logger.info(
            "Assembling context package from %s retrieval result(s), max_entities=%s",
            len(results),
            max_entities,
        )

        deduped_entities = self._dedupe_entities(results)
        limited_entities = sorted(
            deduped_entities.values(),
            key=lambda entity: (
                _section_index(_section_name(entity)),
                -entity.relevance_score,
                entity.entity_id,
            ),
        )[:max_entities]

        sections = self._build_sections(limited_entities)
        evidence_paths = self._dedupe_evidence_paths(results)
        supporting_evidence = _dedupe_text(
            evidence
            for result in results
            for evidence in result.supporting_evidence
        )
        source_ids = _dedupe_text(entity.entity_id for entity in limited_entities)
        confidence = _package_confidence(results, limited_entities)

        return ContextPackage(
            query=_combined_query(results),
            sections=sections,
            evidence_paths=evidence_paths,
            supporting_evidence=supporting_evidence,
            source_ids=source_ids,
            confidence_score=confidence,
            total_entities=len(limited_entities),
            metadata={
                "result_count": len(results),
                "max_entities": max_entities,
                "deduplicated_entity_count": len(deduped_entities),
                "truncated": len(deduped_entities) > len(limited_entities),
            },
        )

    @staticmethod
    def _dedupe_entities(
        results: list[RetrievalResult],
    ) -> OrderedDict[str, RetrievedEntity]:
        entities: OrderedDict[str, RetrievedEntity] = OrderedDict()
        for result in results:
            for entity in result.retrieved_nodes:
                existing = entities.get(entity.entity_id)
                if existing is None:
                    entities[entity.entity_id] = entity
                    continue

                merged_reasons = _dedupe_text(
                    [*existing.match_reasons, *entity.match_reasons]
                )
                entities[entity.entity_id] = RetrievedEntity(
                    entity_id=existing.entity_id,
                    entity_type=existing.entity_type or entity.entity_type,
                    source_path=existing.source_path or entity.source_path,
                    raw_data=existing.raw_data or entity.raw_data,
                    relevance_score=max(
                        existing.relevance_score,
                        entity.relevance_score,
                    ),
                    match_reasons=merged_reasons,
                )
        return entities

    @staticmethod
    def _build_sections(entities: list[RetrievedEntity]) -> list[ContextSection]:
        grouped: dict[str, list[RetrievedEntity]] = defaultdict(list)
        for entity in entities:
            grouped[_section_name(entity)].append(entity)

        sections: list[ContextSection] = []
        for section_name in SECTION_ORDER:
            section_entities = grouped.get(section_name, [])
            if not section_entities:
                continue

            section_entities = sorted(
                section_entities,
                key=lambda entity: (-entity.relevance_score, entity.entity_id),
            )
            sections.append(
                ContextSection(
                    name=section_name,
                    title=SECTION_TITLES[section_name],
                    entities=section_entities,
                    source_ids=[entity.entity_id for entity in section_entities],
                    confidence_score=_section_confidence(section_entities),
                    metadata={"entity_count": len(section_entities)},
                )
            )
        return sections

    @staticmethod
    def _dedupe_evidence_paths(results: list[RetrievalResult]) -> list[EvidencePath]:
        paths: OrderedDict[tuple, EvidencePath] = OrderedDict()
        for result in results:
            for path in result.relationship_paths:
                key = (
                    path.source_id,
                    path.target_id,
                    tuple(path.relationship_types),
                    tuple(path.node_ids),
                )
                paths.setdefault(key, path)
        return list(paths.values())


def _as_result_list(
    retrieval_results: RetrievalResult | Iterable[RetrievalResult],
) -> list[RetrievalResult]:
    if isinstance(retrieval_results, RetrievalResult):
        return [retrieval_results]
    return list(retrieval_results)


def _section_name(entity: RetrievedEntity) -> str:
    return SECTION_BY_ENTITY_TYPE.get(entity.entity_type or "", "supporting_entities")


def _section_index(section_name: str) -> int:
    try:
        return SECTION_ORDER.index(section_name)
    except ValueError:
        return len(SECTION_ORDER)


def _section_confidence(entities: list[RetrievedEntity]) -> float:
    if not entities:
        return 0.0
    return round(sum(entity.relevance_score for entity in entities) / len(entities), 3)


def _package_confidence(
    results: list[RetrievalResult],
    entities: list[RetrievedEntity],
) -> float:
    if not results or not entities:
        return 0.0
    retrieval_confidence = sum(result.confidence_score for result in results) / len(results)
    entity_confidence = sum(entity.relevance_score for entity in entities) / len(entities)
    return round((retrieval_confidence * 0.6) + (entity_confidence * 0.4), 3)


def _combined_query(results: list[RetrievalResult]) -> str:
    return " | ".join(_dedupe_text(result.query for result in results if result.query))


def _dedupe_text(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))
