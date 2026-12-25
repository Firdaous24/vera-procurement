"""Deterministic supplier-response extraction from Gmail messages."""

from __future__ import annotations

import email.utils
import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from src.integrations.gmail.models import (
    GmailDocumentExtractionResult,
    GmailFullMessage,
    GmailSupplierEmailClassification,
    GmailSupplierResponseExtraction,
    GmailSupplierResponseField,
    GmailSupplierResponseSource,
)

DEFAULT_GMAIL_MAX_ATTACHMENTS_PER_RESPONSE = 10
DEFAULT_GMAIL_MAX_EVIDENCE_CHARS = 500
MIN_GMAIL_MAX_ATTACHMENTS_PER_RESPONSE = 1
MAX_GMAIL_MAX_ATTACHMENTS_PER_RESPONSE = 50
MIN_GMAIL_MAX_EVIDENCE_CHARS = 50
MAX_GMAIL_MAX_EVIDENCE_CHARS = 2000

SUPPLIER_RESPONSE_REQUIRED_FIELDS = [
    "supplier_name",
    "supplier_email",
    "supplier_domain",
    "tender_reference",
    "quotation_reference",
    "currency",
    "total_price",
    "tax_amount",
    "price_including_tax",
    "delivery_lead_time",
    "delivery_date",
    "offer_validity",
    "payment_terms",
    "warranty",
    "country_of_origin",
    "incoterm",
    "contact_name",
    "contact_phone",
    "detected_language",
    "source_message_id",
    "source_attachment_ids",
]

_SUPPORTED_EXTRACTION_STATUSES = {"completed", "completed_with_warnings"}
_PRIORITY_FIELDS = {
    "total_price",
    "tax_amount",
    "price_including_tax",
    "currency",
    "tender_reference",
    "quotation_reference",
}
_CURRENCY_CONFLICT_WARNING = "Conflicting currencies were detected; currency was left missing."
_AMOUNT_AMBIGUITY_WARNING = "Ambiguous amount format was skipped."
_CURRENCY_PATTERN = r"(?:EUR|USD|GBP|MAD|CHF|€|\$|£)"
_AMOUNT_PATTERN = r"\d+(?:[ \u00a0.,]\d{3})*(?:[,.]\d{1,2})?"
_EMAIL_PATTERN = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_PHONE_PATTERN = re.compile(r"(?:\+?\d[\d .()/-]{7,}\d)")
_INCOTERMS = {
    "EXW",
    "FCA",
    "CPT",
    "CIP",
    "DAP",
    "DPU",
    "DDP",
    "FAS",
    "FOB",
    "CFR",
    "CIF",
}

_FIELD_LABELS: dict[str, list[str]] = {
    "total_price": [
        "total ht",
        "montant total ht",
        "montant ht",
        "prix total ht",
        "prix ht",
        "montant total",
        "prix total",
        "total",
        "amount",
        "subtotal",
    ],
    "price_including_tax": ["total ttc", "montant total ttc", "montant ttc", "prix total ttc", "prix ttc", "amount including tax", "total including tax"],
    "tax_amount": ["vat", "tva", "tax amount", "montant tva"],
    "currency": ["currency", "devise"],
    "quotation_reference": ["quotation reference", "quote reference", "référence devis", "reference devis", "devis"],
    "tender_reference": ["tender reference", "rfp reference", "référence appel d'offres", "reference appel d'offres", "appel d'offres"],
    "delivery_lead_time": ["delivery time", "delivery lead time", "délai de livraison", "delai de livraison"],
    "delivery_date": ["delivery date", "date de livraison"],
    "offer_validity": ["validity", "offer validity", "validité de l'offre", "validite de l'offre"],
    "payment_terms": ["payment terms", "conditions de paiement"],
    "warranty": ["warranty", "garantie"],
    "country_of_origin": ["country of origin", "pays d'origine", "origine"],
    "incoterm": ["incoterm"],
    "contact_name": ["contact name", "contact", "nom du contact"],
    "contact_phone": ["phone", "telephone", "téléphone", "tel"],
}


class GmailSupplierResponseExtractionError(RuntimeError):
    """Raised when Gmail supplier response extraction cannot be completed."""


class GmailSupplierResponseConfigurationError(GmailSupplierResponseExtractionError):
    """Raised when supplier response extraction configuration is invalid."""


@dataclass(frozen=True)
class GmailSupplierResponseExtractionConfig:
    """Validated Gmail supplier response extraction limits."""

    max_attachments_per_response: int = DEFAULT_GMAIL_MAX_ATTACHMENTS_PER_RESPONSE
    max_evidence_chars: int = DEFAULT_GMAIL_MAX_EVIDENCE_CHARS
    supplier_confidence_threshold: float = 0.5


@dataclass(frozen=True)
class GmailSupplierResponseTextSource:
    """Text source used by the deterministic field extractor."""

    source_type: str
    text: str
    attachment_id: str | None = None
    filename: str | None = None
    mime_type: str | None = None
    extraction_status: str | None = None
    warnings: tuple[str, ...] = ()


class SupplierResponseExtractionService:
    """Extract normalized supplier response fields from Gmail data."""

    def __init__(
        self,
        config: GmailSupplierResponseExtractionConfig | None = None,
    ) -> None:
        self.config = config or GmailSupplierResponseExtractionConfig()

    @classmethod
    def from_env(cls) -> "SupplierResponseExtractionService":
        """Create the extraction service from environment configuration."""

        return cls(config_from_env())

    def build_response(
        self,
        message: GmailFullMessage,
        classification: GmailSupplierEmailClassification,
        attachment_extractions: list[GmailDocumentExtractionResult],
    ) -> GmailSupplierResponseExtraction:
        """Build a normalized deterministic supplier response result."""

        now = datetime.now(UTC).isoformat()
        if (
            not classification.is_supplier_email
            or classification.confidence < self.config.supplier_confidence_threshold
        ):
            return GmailSupplierResponseExtraction(
                response_id=response_id_for_message(message.message_id),
                message_id=message.message_id,
                supplier_classification=classification,
                extracted_fields=[],
                missing_fields=list(SUPPLIER_RESPONSE_REQUIRED_FIELDS),
                warnings=["Message classification is below the supplier-response threshold."],
                extraction_status="rejected_non_supplier",
                created_at=now,
                source_message_id=message.message_id,
                source_attachment_ids=[],
                sources=[],
            )

        sources = self._build_sources(message, attachment_extractions)
        fields, extraction_warnings = self._extract_fields(message, classification, sources)
        field_names = {field.field for field in fields}
        missing = [
            field_name
            for field_name in SUPPLIER_RESPONSE_REQUIRED_FIELDS
            if field_name not in field_names
        ]
        warnings = _dedupe(
            [
                warning
                for source in sources
                for warning in source.warnings
            ] + extraction_warnings
        )
        source_attachment_ids = [
            source.attachment_id
            for source in sources
            if source.attachment_id is not None
        ]
        return GmailSupplierResponseExtraction(
            response_id=response_id_for_message(message.message_id),
            message_id=message.message_id,
            supplier_classification=classification,
            extracted_fields=fields,
            missing_fields=missing,
            warnings=warnings,
            extraction_status="completed_with_warnings" if warnings else "completed",
            created_at=now,
            source_message_id=message.message_id,
            source_attachment_ids=source_attachment_ids,
            sources=[
                GmailSupplierResponseSource(
                    source_type=source.source_type,
                    attachment_id=source.attachment_id,
                    filename=source.filename,
                    mime_type=source.mime_type,
                    extraction_status=source.extraction_status,
                    warning_count=len(source.warnings),
                )
                for source in sources
            ],
            received_at=_received_at(message.received_date),
        )

    def _build_sources(
        self,
        message: GmailFullMessage,
        attachment_extractions: list[GmailDocumentExtractionResult],
    ) -> list[GmailSupplierResponseTextSource]:
        body = "\n".join(
            item
            for item in [
                message.subject,
                message.snippet,
                message.plain_text_body,
                _strip_html(message.html_body),
                " ".join(attachment.filename for attachment in message.attachments),
            ]
            if item
        )
        sources = [
            GmailSupplierResponseTextSource(source_type="message", text=_normalize_text(body))
        ]
        for extraction in attachment_extractions:
            if extraction.extraction_status not in _SUPPORTED_EXTRACTION_STATUSES:
                sources.append(
                    GmailSupplierResponseTextSource(
                        source_type="attachment",
                        text="",
                        attachment_id=extraction.attachment_id,
                        filename=extraction.filename,
                        mime_type=extraction.mime_type,
                        extraction_status=extraction.extraction_status,
                        warnings=(f"Attachment {extraction.filename} was skipped: {extraction.extraction_status}.",),
                    )
                )
                continue
            sources.append(
                GmailSupplierResponseTextSource(
                    source_type="attachment",
                    text=_normalize_text(extraction.extracted_text),
                    attachment_id=extraction.attachment_id,
                    filename=extraction.filename,
                    mime_type=extraction.mime_type,
                    extraction_status=extraction.extraction_status,
                    warnings=tuple(extraction.warnings),
                )
            )
        if len(message.attachments) > self.config.max_attachments_per_response:
            sources.append(
                GmailSupplierResponseTextSource(
                    source_type="system",
                    text="",
                    warnings=("Attachment processing limit reached; remaining attachments were skipped.",),
                )
            )
        return sources

    def _extract_fields(
        self,
        message: GmailFullMessage,
        classification: GmailSupplierEmailClassification,
        sources: list[GmailSupplierResponseTextSource],
    ) -> tuple[list[GmailSupplierResponseField], list[str]]:
        fields: list[GmailSupplierResponseField] = []
        warnings: list[str] = []
        supplier_name, supplier_email = _parse_sender(message.sender)
        if supplier_name:
            fields.append(self._field("supplier_name", supplier_name, 0.95, "message", None, message.sender))
        if supplier_email:
            fields.append(self._field("supplier_email", supplier_email, 0.98, "message", None, message.sender))
            fields.append(
                self._field(
                    "supplier_domain",
                    supplier_email.split("@", 1)[1].lower(),
                    0.95,
                    "message",
                    None,
                    supplier_email,
                )
            )
        language = _detect_language("\n".join(source.text for source in sources))
        fields.append(self._field("detected_language", language, 0.65, "message", None, language))
        fields.append(self._field("source_message_id", message.message_id, 1.0, "message", None, message.message_id))
        attachment_ids = [
            source.attachment_id
            for source in sources
            if source.attachment_id is not None
        ]
        if attachment_ids:
            fields.append(
                self._field(
                    "source_attachment_ids",
                    attachment_ids,
                    1.0,
                    "attachment",
                    None,
                    ", ".join(attachment_ids),
                )
            )
        for field_name in [
            "quotation_reference",
            "tender_reference",
            "currency",
            "total_price",
            "tax_amount",
            "price_including_tax",
            "delivery_lead_time",
            "delivery_date",
            "offer_validity",
            "payment_terms",
            "warranty",
            "country_of_origin",
            "incoterm",
            "contact_name",
            "contact_phone",
        ]:
            if field_name == "currency":
                extracted = self._resolve_currency_field(sources)
            elif field_name in _PRIORITY_FIELDS:
                extracted = self._resolve_priority_field(field_name, sources)
            else:
                extracted = self._extract_field_from_sources(field_name, sources)
            if extracted is None:
                continue
            field, field_warnings = extracted
            warnings.extend(field_warnings)
            if field is not None and all(item.field != field_name for item in fields):
                fields.append(field)
        parse_warnings = _source_parse_warnings(sources)
        warnings.extend(parse_warnings)
        return fields, warnings

    def _extract_field_from_sources(
        self,
        field_name: str,
        sources: list[GmailSupplierResponseTextSource],
    ) -> tuple[GmailSupplierResponseField, list[str]] | None:
        for source in sources:
            if not source.text:
                continue
            result = _extract_field_value(field_name, source.text)
            if result is None:
                continue
            value, evidence, warnings = result
            return (
                self._field(
                    field_name,
                    value,
                    0.9 if source.source_type == "attachment" else 0.75,
                    source.source_type,
                    source.attachment_id,
                    evidence,
                ),
                warnings,
            )
        return None

    def _resolve_priority_field(
        self,
        field_name: str,
        sources: list[GmailSupplierResponseTextSource],
    ) -> tuple[GmailSupplierResponseField, list[str]] | None:
        candidates: list[
            tuple[GmailSupplierResponseTextSource, Any, str, list[str]]
        ] = []
        warnings: list[str] = []
        for source in sources:
            if not source.text:
                continue
            result = _extract_field_value(field_name, source.text)
            if result is None:
                continue
            value, evidence, field_warnings = result
            warnings.extend(field_warnings)
            candidates.append((source, value, evidence, field_warnings))
        if not candidates:
            return None

        strongest_priority = max(
            _source_priority(source)
            for source, _value, _evidence, _warnings in candidates
        )
        strongest = [
            candidate
            for candidate in candidates
            if _source_priority(candidate[0]) == strongest_priority
        ]
        distinct_values = {
            _candidate_value_key(value)
            for _source, value, _evidence, _field_warnings in strongest
        }
        if len(distinct_values) > 1:
            return None, _dedupe(
                warnings
                + [
                    f"Conflicting {field_name} values were detected; field was left missing."
                ]
            )

        source, value, evidence, _field_warnings = strongest[0]
        return (
            self._field(
                field_name,
                value,
                0.9 if source.source_type == "attachment" else 0.75,
                source.source_type,
                source.attachment_id,
                evidence,
            ),
            _dedupe(warnings),
        )

    def _resolve_currency_field(
        self,
        sources: list[GmailSupplierResponseTextSource],
    ) -> tuple[GmailSupplierResponseField | None, list[str]] | None:
        amount_line_candidates: list[tuple[GmailSupplierResponseTextSource, str, str]] = []
        for source in sources:
            if source.source_type not in {"message", "attachment"} or not source.text:
                continue
            for currency, evidence in _currencies_from_amount_lines(source.text):
                amount_line_candidates.append((source, currency, evidence))

        currencies = {
            currency for _source, currency, _evidence in amount_line_candidates
        }
        if len(currencies) > 1:
            return None, [_CURRENCY_CONFLICT_WARNING]
        if len(currencies) == 1:
            strongest_priority = max(
                _source_priority(source)
                for source, _currency, _evidence in amount_line_candidates
            )
            source, currency, evidence = next(
                candidate
                for candidate in amount_line_candidates
                if _source_priority(candidate[0]) == strongest_priority
            )
            return (
                self._field(
                    "currency",
                    currency,
                    0.9 if source.source_type == "attachment" else 0.75,
                    source.source_type,
                    source.attachment_id,
                    evidence,
                ),
                [],
            )

        return self._resolve_priority_field("currency", sources)

    def _field(
        self,
        field: str,
        value: Any,
        confidence: float,
        source_type: str,
        source_attachment_id: str | None,
        evidence: str,
    ) -> GmailSupplierResponseField:
        return GmailSupplierResponseField(
            field=field,
            value=value,
            confidence=confidence,
            source_type=source_type,
            source_attachment_id=source_attachment_id,
            evidence=_sanitize_evidence(evidence, self.config.max_evidence_chars),
        )


def config_from_env() -> GmailSupplierResponseExtractionConfig:
    """Load and validate supplier-response extraction limits."""

    return GmailSupplierResponseExtractionConfig(
        max_attachments_per_response=_int_from_env(
            "GMAIL_MAX_ATTACHMENTS_PER_RESPONSE",
            DEFAULT_GMAIL_MAX_ATTACHMENTS_PER_RESPONSE,
            MIN_GMAIL_MAX_ATTACHMENTS_PER_RESPONSE,
            MAX_GMAIL_MAX_ATTACHMENTS_PER_RESPONSE,
        ),
        max_evidence_chars=_int_from_env(
            "GMAIL_MAX_EVIDENCE_CHARS",
            DEFAULT_GMAIL_MAX_EVIDENCE_CHARS,
            MIN_GMAIL_MAX_EVIDENCE_CHARS,
            MAX_GMAIL_MAX_EVIDENCE_CHARS,
        ),
    )


def response_id_for_message(message_id: str) -> str:
    """Return deterministic response ID for Gmail message idempotency."""

    digest = hashlib.sha256(message_id.encode("utf-8")).hexdigest()[:20]
    return f"GSR-{digest}"


def gmail_supplier_response_extraction_to_dict(
    response: GmailSupplierResponseExtraction,
) -> dict[str, Any]:
    """Serialize supplier-response extraction without secrets or bytes."""

    return {
        "response_id": response.response_id,
        "message_id": response.message_id,
        "supplier_classification": {
            "message_id": response.supplier_classification.message_id,
            "is_supplier_email": response.supplier_classification.is_supplier_email,
            "confidence": response.supplier_classification.confidence,
            "matched_rules": list(response.supplier_classification.matched_rules),
            "matched_keywords": list(response.supplier_classification.matched_keywords),
        },
        "extracted_fields": [
            {
                "field": field.field,
                "value": field.value,
                "confidence": field.confidence,
                "source_type": field.source_type,
                "source_attachment_id": field.source_attachment_id,
                "evidence": field.evidence,
            }
            for field in response.extracted_fields
        ],
        "missing_fields": list(response.missing_fields),
        "warnings": list(response.warnings),
        "extraction_status": response.extraction_status,
        "created_at": response.created_at,
        "source_message_id": response.source_message_id,
        "source_attachment_ids": list(response.source_attachment_ids),
        "sources": [
            {
                "source_type": source.source_type,
                "attachment_id": source.attachment_id,
                "filename": source.filename,
                "mime_type": source.mime_type,
                "extraction_status": source.extraction_status,
                "warning_count": source.warning_count,
            }
            for source in response.sources
        ],
        "tender_resolution_status": response.tender_resolution_status,
        "resolved_tender_reference": response.resolved_tender_reference,
        "tender_resolution_evidence": list(response.tender_resolution_evidence),
        "tender_resolution_warnings": list(response.tender_resolution_warnings),
        "candidate_tender_references": list(response.candidate_tender_references),
        "requires_human_tender_assignment": response.requires_human_tender_assignment,
        "processing_run_id": response.processing_run_id,
        "manual_assignment": response.manual_assignment,
        "received_at": response.received_at,
    }


def _extract_field_value(field_name: str, text: str) -> tuple[Any, str, list[str]] | None:
    if field_name in {"total_price", "tax_amount", "price_including_tax"}:
        return _extract_amount(field_name, text)
    if field_name == "currency":
        return _extract_currency(text)
    if field_name in {"quotation_reference", "tender_reference"}:
        return _extract_reference(field_name, text)
    if field_name == "delivery_lead_time":
        return _extract_delivery_lead_time(text)
    if field_name == "delivery_date":
        return _extract_labeled_date(field_name, text)
    if field_name == "offer_validity":
        return _extract_free_text(field_name, text)
    if field_name == "payment_terms":
        return _extract_free_text(field_name, text)
    if field_name == "warranty":
        return _extract_free_text(field_name, text)
    if field_name == "country_of_origin":
        return _extract_free_text(field_name, text)
    if field_name == "incoterm":
        return _extract_incoterm(text)
    if field_name == "contact_name":
        return _extract_free_text(field_name, text)
    if field_name == "contact_phone":
        return _extract_contact_phone(text)
    return None


def _extract_amount(field_name: str, text: str) -> tuple[float, str, list[str]] | None:
    for label in _FIELD_LABELS[field_name]:
        pattern = re.compile(
            rf"(?im)^\s*(?:{re.escape(label)})\s*[:\-]?\s*(?P<currency1>{_CURRENCY_PATTERN})?\s*(?P<amount>{_AMOUNT_PATTERN})\s*(?P<currency2>{_CURRENCY_PATTERN})?",
            re.IGNORECASE,
        )
        match = pattern.search(text)
        if match is None:
            continue
        amount, warning = _parse_amount(match.group("amount"))
        if warning:
            continue
        if amount is not None:
            return amount, _line_evidence(text, match.start()), []
    return None


def _extract_currency(text: str) -> tuple[str, str, list[str]] | None:
    amount_line_currencies = _currencies_from_amount_lines(text)
    amount_line_currency_values = {
        currency for currency, _evidence in amount_line_currencies
    }
    if len(amount_line_currency_values) == 1:
        currency, evidence = amount_line_currencies[0]
        return currency, evidence, []
    if len(amount_line_currency_values) > 1:
        return None
    labeled = _extract_free_text("currency", text)
    if labeled:
        value, evidence, warnings = labeled
        currency = _normalize_currency(str(value))
        if currency:
            return currency, evidence, warnings
    currencies = _currencies_by_line(text)
    if len(set(currencies)) > 1:
        return None
    match = re.search(r"\b(EUR|USD|GBP|MAD|CHF)\b|[€$£]", text, re.IGNORECASE)
    if match:
        currency = _normalize_currency(match.group(0))
        if currency:
            return currency, _line_evidence(text, match.start()), []
    return None


def _extract_reference(field_name: str, text: str) -> tuple[str, str, list[str]] | None:
    labeled = _extract_free_text(field_name, text)
    if labeled:
        return labeled
    prefixes = (
        r"(?:QUOTE|QUO|DEVIS)"
        if field_name == "quotation_reference"
        else r"(?:RFP|RFQ|AO|AOO)"
    )
    pattern = re.compile(
        rf"\b{prefixes}[-_ ]?\d{{3,}}(?:[-_][A-Z0-9]+)?\b",
        re.IGNORECASE,
    )
    match = pattern.search(text)
    if match:
        return match.group(0).strip(), _line_evidence(text, match.start()), []
    return None


def _extract_delivery_lead_time(text: str) -> tuple[dict[str, Any], str, list[str]] | None:
    labeled = _extract_free_text("delivery_lead_time", text)
    evidence = None
    value_text = None
    if labeled:
        value_text, evidence, _warnings = labeled
    else:
        match = re.search(
            r"\b(?P<value>\d+)\s*(?P<unit>business days|days|weeks|months|jours ouvrés|jours|semaines|mois)\b",
            text,
            re.IGNORECASE,
        )
        if match:
            value_text = match.group(0)
            evidence = _line_evidence(text, match.start())
    if not value_text or not evidence:
        return None
    match = re.search(
        r"(?P<value>\d+)\s*(?P<unit>business days|days|weeks|months|jours ouvrés|jours|semaines|mois)",
        str(value_text),
        re.IGNORECASE,
    )
    if match is None:
        return None
    return {
        "value": int(match.group("value")),
        "unit": _normalize_duration_unit(match.group("unit")),
    }, evidence, []


def _extract_labeled_date(field_name: str, text: str) -> tuple[str, str, list[str]] | None:
    labeled = _extract_free_text(field_name, text)
    if not labeled:
        return None
    value, evidence, warnings = labeled
    parsed = _parse_iso_date(str(value))
    if parsed is None:
        return None
    return parsed, evidence, warnings


def _extract_free_text(field_name: str, text: str) -> tuple[str, str, list[str]] | None:
    for label in _FIELD_LABELS[field_name]:
        pattern = re.compile(rf"(?im)^\s*(?:{re.escape(label)})\s*[:\-]\s*(?P<value>.+?)\s*$")
        match = pattern.search(text)
        if match is None:
            continue
        value = _normalize_text(match.group("value"))
        if value:
            return value, _line_evidence(text, match.start()), []
    return None


def _extract_incoterm(text: str) -> tuple[str, str, list[str]] | None:
    labeled = _extract_free_text("incoterm", text)
    if labeled:
        value, evidence, warnings = labeled
        token = str(value).split()[0].upper()
        if token in _INCOTERMS:
            return token, evidence, warnings
    match = re.search(r"\b(EXW|FCA|CPT|CIP|DAP|DPU|DDP|FAS|FOB|CFR|CIF)\b", text, re.IGNORECASE)
    if match:
        return match.group(1).upper(), _line_evidence(text, match.start()), []
    return None


def _extract_contact_phone(text: str) -> tuple[str, str, list[str]] | None:
    labeled = _extract_free_text("contact_phone", text)
    if labeled:
        value, evidence, warnings = labeled
        match = _PHONE_PATTERN.search(str(value))
        if match:
            return _normalize_phone(match.group(0)), evidence, warnings
    match = _PHONE_PATTERN.search(text)
    if match:
        return _normalize_phone(match.group(0)), _line_evidence(text, match.start()), []
    return None


def _received_at(value: str) -> str | None:
    """Return a UTC date that can be compared as text."""

    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        try:
            moment = email.utils.parsedate_to_datetime(value)
        except ValueError:
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat()


def _parse_sender(sender: str) -> tuple[str | None, str | None]:
    name, address = email.utils.parseaddr(sender)
    email_address = address.strip().lower() or None
    return (name.strip() or None), email_address


def _parse_amount(value: str) -> tuple[float | None, str | None]:
    cleaned = value.replace("\u00a0", " ").strip()
    if cleaned.startswith("-"):
        return None, "Negative amount values are not supported."
    cleaned = cleaned.replace(" ", "")
    if re.fullmatch(r"\d{1,3}(?:\.\d{3}){2,}|\d{1,3}(?:,\d{3}){2,}", cleaned):
        # 1.234.567 can only separate thousands.
        return float(re.sub(r"[.,]", "", cleaned)), None
    if _is_ambiguous_amount(cleaned):
        return None, "Ambiguous amount format was skipped."
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        amount = float(cleaned)
    except ValueError:
        return None, "Malformed amount value was skipped."
    if amount < 0:
        return None, "Negative amount values are not supported."
    return amount, None


def _normalize_currency(value: str | None) -> str | None:
    if not value:
        return None
    token = value.strip().upper()
    return {"€": "EUR", "$": "USD", "£": "GBP"}.get(token, token if token in {"EUR", "USD", "GBP", "MAD", "CHF"} else None)


def _is_ambiguous_amount(value: str) -> bool:
    return bool(re.fullmatch(r"\d{1,3}[,.]\d{3}", value))


def _source_priority(source: GmailSupplierResponseTextSource) -> int:
    if source.source_type == "attachment":
        return 2
    if source.source_type == "message":
        return 1
    return 0


def _candidate_value_key(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _source_parse_warnings(sources: list[GmailSupplierResponseTextSource]) -> list[str]:
    warnings: list[str] = []
    for source in sources:
        if not source.text:
            continue
        if _has_ambiguous_labeled_amount(source.text):
            warnings.append(_AMOUNT_AMBIGUITY_WARNING)
    return _dedupe(warnings)


def _has_ambiguous_labeled_amount(text: str) -> bool:
    amount_labels = (
        _FIELD_LABELS["total_price"]
        + _FIELD_LABELS["tax_amount"]
        + _FIELD_LABELS["price_including_tax"]
    )
    for label in amount_labels:
        pattern = re.compile(
            rf"(?im)^\s*(?:{re.escape(label)})\s*[:\-]?\s*(?:{_CURRENCY_PATTERN})?\s*(?P<amount>{_AMOUNT_PATTERN})",
            re.IGNORECASE,
        )
        match = pattern.search(text)
        if match and _is_ambiguous_amount(match.group("amount").replace(" ", "")):
            return True
    return False


def _currencies_from_amount_lines(text: str) -> list[tuple[str, str]]:
    currencies: list[tuple[str, str]] = []
    amount_labels = (
        _FIELD_LABELS["total_price"]
        + _FIELD_LABELS["tax_amount"]
        + _FIELD_LABELS["price_including_tax"]
    )
    for label in amount_labels:
        pattern = re.compile(
            rf"(?im)^\s*(?:{re.escape(label)})\s*[:\-]?\s*(?P<currency1>{_CURRENCY_PATTERN})?\s*{_AMOUNT_PATTERN}\s*(?P<currency2>{_CURRENCY_PATTERN})?",
            re.IGNORECASE,
        )
        for match in pattern.finditer(text):
            currency = _normalize_currency(match.group("currency1") or match.group("currency2"))
            if currency:
                currencies.append((currency, _line_evidence(text, match.start())))
    return currencies


def _currencies_by_line(text: str) -> list[str]:
    currencies: list[str] = []
    for match in re.finditer(r"\b(EUR|USD|GBP|MAD|CHF)\b|[€$£]", text, re.IGNORECASE):
        currency = _normalize_currency(match.group(0))
        if currency:
            currencies.append(currency)
    return currencies


def _parse_iso_date(value: str) -> str | None:
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(value[:10], fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _normalize_duration_unit(value: str) -> str:
    token = value.lower()
    if "week" in token or "semaine" in token:
        return "weeks"
    if "month" in token or "mois" in token:
        return "months"
    if "business" in token or "ouvr" in token:
        return "business_days"
    return "days"


def _normalize_phone(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _detect_language(text: str) -> str:
    lowered = text.lower()
    french_markers = ["tva", "devise", "garantie", "délai", "delai", "paiement", "devis"]
    if any(marker in lowered for marker in french_markers):
        return "fr"
    return "en"


def _line_evidence(text: str, index: int) -> str:
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    if end == -1:
        end = len(text)
    return text[start:end].strip()


def _sanitize_evidence(value: str, max_chars: int) -> str:
    sanitized = _normalize_text(value)
    sanitized = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", sanitized)
    return sanitized[:max_chars]


def _normalize_text(value: str) -> str:
    return re.sub(r"[ \t]+", " ", value.replace("\r\n", "\n").replace("\r", "\n")).strip()


def _strip_html(value: str) -> str:
    return re.sub(r"<[^>]+>", " ", value)


def _dedupe(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _int_from_env(name: str, default: int, minimum: int, maximum: int) -> int:
    raw_value = os.getenv(name, str(default)).strip()
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise GmailSupplierResponseConfigurationError(
            f"{name} must be an integer between {minimum} and {maximum}."
        ) from exc
    if not minimum <= value <= maximum:
        raise GmailSupplierResponseConfigurationError(
            f"{name} must be between {minimum} and {maximum}."
        )
    return value
