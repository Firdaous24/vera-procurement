"""Build structured EVA prompts from assembled retrieval context.

The builder prepares prompt payloads only. It does not call an LLM, run
LangGraph, or generate final procurement documents.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from src.rag.models import ContextPackage, PromptMetadata, PromptPackage

from .templates import UNTRUSTED_TEXT_RULE, PromptTemplate, get_prompt_template

logger = logging.getLogger(__name__)


class PromptBuilder:
    """Convert a ``ContextPackage`` into versioned prompt packages."""

    def build_prompt(
        self,
        context_package: ContextPackage,
        prompt_type: str,
        *,
        version: str | None = None,
        additional_constraints: list[str] | None = None,
    ) -> PromptPackage:
        """Build a structured prompt package for a supported prompt type."""

        template = get_prompt_template(prompt_type)
        prompt_version = version or template.version
        logger.info(
            "Building prompt package type=%s version=%s",
            prompt_type,
            prompt_version,
        )

        retrieved_context = self._render_context(context_package)
        evidence = self._render_evidence(context_package)
        constraints = self._render_constraints(template, additional_constraints or [])
        expected_output_format = template.expected_output_format
        instructions = f"{template.system_instructions} {UNTRUSTED_TEXT_RULE}"

        metadata = PromptMetadata(
            version=prompt_version,
            prompt_type=prompt_type,
            generated_at=datetime.now(UTC).isoformat(),
        )

        full_prompt = self._render_full_prompt(
            metadata=metadata,
            system_instructions=instructions,
            retrieved_context=retrieved_context,
            evidence=evidence,
            constraints=constraints,
            expected_output_format=expected_output_format,
        )

        return PromptPackage(
            metadata=metadata,
            system_instructions=instructions,
            retrieved_context=retrieved_context,
            evidence=evidence,
            constraints=constraints,
            expected_output_format=expected_output_format,
            full_prompt=full_prompt,
            source_ids=list(context_package.source_ids),
            confidence_score=context_package.confidence_score,
        )

    def build_purchasing_need_analysis_prompt(
        self,
        context_package: ContextPackage,
        **kwargs: Any,
    ) -> PromptPackage:
        """Build a purchasing need analysis prompt package."""

        return self.build_prompt(
            context_package,
            "purchasing_need_analysis",
            **kwargs,
        )

    def build_specification_generation_prompt(
        self,
        context_package: ContextPackage,
        **kwargs: Any,
    ) -> PromptPackage:
        """Build a specification generation prompt package."""

        return self.build_prompt(
            context_package,
            "specification_generation",
            **kwargs,
        )

    def build_supplier_comparison_prompt(
        self,
        context_package: ContextPackage,
        **kwargs: Any,
    ) -> PromptPackage:
        """Build a supplier comparison prompt package."""

        return self.build_prompt(
            context_package,
            "supplier_comparison",
            **kwargs,
        )

    def build_recommendation_generation_prompt(
        self,
        context_package: ContextPackage,
        **kwargs: Any,
    ) -> PromptPackage:
        """Build a recommendation generation prompt package."""

        return self.build_prompt(
            context_package,
            "recommendation_generation",
            **kwargs,
        )

    @staticmethod
    def _render_context(context_package: ContextPackage) -> str:
        lines = [
            f"Query: {context_package.query}",
            f"Context confidence: {context_package.confidence_score}",
            f"Total entities: {context_package.total_entities}",
            "",
        ]

        for section in context_package.sections:
            lines.append(f"## {section.title}")
            lines.append(f"Section confidence: {section.confidence_score}")
            lines.append(f"Source IDs: {', '.join(section.source_ids)}")
            for entity in section.entities:
                lines.append(
                    _entity_line(
                        entity_id=entity.entity_id,
                        entity_type=entity.entity_type,
                        relevance_score=entity.relevance_score,
                        source_path=entity.source_path,
                        raw_data=entity.raw_data,
                        match_reasons=entity.match_reasons,
                    )
                )
            lines.append("")

        return "\n".join(lines).strip()

    @staticmethod
    def _render_evidence(context_package: ContextPackage) -> str:
        lines = ["## Evidence Paths"]
        if context_package.evidence_paths:
            for evidence_path in context_package.evidence_paths:
                lines.append(
                    "- "
                    f"{evidence_path.description} "
                    f"(length={evidence_path.length}, relationships="
                    f"{', '.join(evidence_path.relationship_types)})"
                )
        else:
            lines.append("- No relationship paths were retrieved.")

        lines.append("")
        lines.append("## Supporting Evidence")
        if context_package.supporting_evidence:
            lines.extend(f"- {item}" for item in context_package.supporting_evidence)
        else:
            lines.append("- No supporting evidence was retrieved.")

        lines.append("")
        lines.append("## Source IDs")
        lines.append(", ".join(context_package.source_ids) or "No source IDs.")
        return "\n".join(lines)

    @staticmethod
    def _render_constraints(
        template: PromptTemplate,
        additional_constraints: list[str],
    ) -> str:
        constraints = [template.constraints, *additional_constraints]
        return "\n".join(f"- {constraint}" for constraint in constraints if constraint)

    @staticmethod
    def _render_full_prompt(
        *,
        metadata: PromptMetadata,
        system_instructions: str,
        retrieved_context: str,
        evidence: str,
        constraints: str,
        expected_output_format: str,
    ) -> str:
        return "\n\n".join(
            [
                "# VERA Prompt Package",
                (
                    "## Metadata\n"
                    f"- prompt_type: {metadata.prompt_type}\n"
                    f"- version: {metadata.version}\n"
                    f"- generated_at: {metadata.generated_at}"
                ),
                f"## System Instructions\n{system_instructions}",
                f"## Retrieved Context\n{retrieved_context}",
                f"## Evidence\n{evidence}",
                f"## Constraints\n{constraints}",
                f"## Expected Output Format\n{expected_output_format}",
            ]
        )


def _entity_line(
    *,
    entity_id: str,
    entity_type: str | None,
    relevance_score: float,
    source_path: str | None,
    raw_data: dict[str, Any],
    match_reasons: list[str],
) -> str:
    compact_data = json.dumps(raw_data, ensure_ascii=False, sort_keys=True)
    return (
        f"- id={entity_id}; type={entity_type}; score={relevance_score}; "
        f"source={source_path}; reasons={', '.join(match_reasons)}; data={compact_data}"
    )
