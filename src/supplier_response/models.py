"""Models for rule-based supplier response extraction."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ExtractedCommercialInfo:
    """Commercial fields extracted from a supplier submission."""

    proposed_price: float | None = None
    currency: str | None = None
    delivery_time: str | None = None
    warranty: str | None = None


@dataclass(frozen=True)
class ExtractedTechnicalInfo:
    """Technical fields extracted from a supplier submission."""

    attachment_filenames: list[str] = field(default_factory=list)
    technical_documents: list[str] = field(default_factory=list)
    financial_documents: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SupplierResponseDraft:
    """Draft supplier response record ready for later review or enrichment."""

    message_id: str
    supplier_name: str | None
    supplier_email: str
    tender_reference: str | None
    commercial_info: ExtractedCommercialInfo
    technical_info: ExtractedTechnicalInfo
    missing_information: list[str]
    confidence_score: float
    extraction_reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ExtractionResult:
    """Result returned by the supplier response extraction service."""

    draft: SupplierResponseDraft
    source_subject: str
    source_body_used: bool
