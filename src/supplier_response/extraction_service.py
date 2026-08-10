"""Rule-based extraction of supplier response draft records."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from src.mailbox.models import EmailMessage, SupplierSubmission

from .models import (
    ExtractedCommercialInfo,
    ExtractedTechnicalInfo,
    ExtractionResult,
    SupplierResponseDraft,
)

logger = logging.getLogger(__name__)

_PRICE_PATTERN = re.compile(
    r"(?:(?P<prefix>USD|EUR|MAD|GBP|\$|€)\s*)?"
    r"(?P<amount>\d+(?:[,\s]\d{3})*(?:\.\d+)?)"
    r"\s*(?P<suffix>USD|EUR|MAD|GBP|dollars?|euros?|dirhams?)?",
    re.IGNORECASE,
)
_DELIVERY_PATTERN = re.compile(
    r"(?:delivery|delivered|lead time|implementation)\s*"
    r"(?:(?:time|period|within|in|is|:|-)\s*)*"
    r"(?P<value>\d+\s*(?:business\s*)?(?:days?|weeks?|months?))",
    re.IGNORECASE,
)
_WARRANTY_PATTERN = re.compile(
    r"(?:warranty|guarantee)\s*(?:(?:period|of|is|:|-)\s*)*"
    r"(?P<value>\d+\s*(?:years?|months?))",
    re.IGNORECASE,
)
_CURRENCY_ALIASES = {
    "$": "USD",
    "DOLLAR": "USD",
    "DOLLARS": "USD",
    "€": "EUR",
    "EURO": "EUR",
    "EUROS": "EUR",
    "DIRHAM": "MAD",
    "DIRHAMS": "MAD",
}


class SupplierResponseExtractionService:
    """Extract structured supplier response drafts without LLM calls."""

    def extract(
        self,
        submission: SupplierSubmission,
        *,
        email: EmailMessage | None = None,
    ) -> ExtractionResult:
        """Extract a draft supplier response from a detected submission."""

        text = _build_source_text(submission, email)
        reasons: list[str] = []

        proposed_price, currency = _extract_price_and_currency(text)
        if proposed_price is not None:
            reasons.append("price_detected")
        if currency is not None:
            reasons.append("currency_detected")

        delivery_time = _extract_first(_DELIVERY_PATTERN, text)
        if delivery_time is not None:
            reasons.append("delivery_time_detected")

        warranty = _extract_first(_WARRANTY_PATTERN, text)
        if warranty is not None:
            reasons.append("warranty_detected")

        attachment_filenames = [item.filename for item in submission.attachments]
        if attachment_filenames:
            reasons.append("attachments_detected")

        if submission.supplier_name:
            reasons.append("supplier_detected")
        if submission.tender_reference:
            reasons.append("tender_reference_detected")
        if email is not None and email.body:
            reasons.append("email_body_used")

        commercial = ExtractedCommercialInfo(
            proposed_price=proposed_price,
            currency=currency,
            delivery_time=delivery_time,
            warranty=warranty,
        )
        technical = ExtractedTechnicalInfo(
            attachment_filenames=attachment_filenames,
            technical_documents=_filter_documents(attachment_filenames, "technical"),
            financial_documents=_filter_documents(
                attachment_filenames,
                "financial",
                "commercial",
                "price",
                "quotation",
            ),
        )
        missing = _missing_information(submission, commercial, technical)
        confidence = _confidence_score(reasons, missing)

        draft = SupplierResponseDraft(
            message_id=submission.message_id,
            supplier_name=submission.supplier_name,
            supplier_email=submission.supplier_email,
            tender_reference=submission.tender_reference,
            commercial_info=commercial,
            technical_info=technical,
            missing_information=missing,
            confidence_score=confidence,
            extraction_reasons=reasons,
        )
        logger.info(
            "Extracted supplier response draft message_id=%s confidence=%s",
            submission.message_id,
            confidence,
        )
        return ExtractionResult(
            draft=draft,
            source_subject=submission.subject,
            source_body_used=email is not None and bool(email.body),
        )


def _build_source_text(
    submission: SupplierSubmission,
    email: EmailMessage | None,
) -> str:
    attachment_text = " ".join(item.filename for item in submission.attachments)
    body = email.body if email is not None else ""
    return f"{submission.subject}\n{body}\n{attachment_text}"


def _extract_price_and_currency(text: str) -> tuple[float | None, str | None]:
    lowered = text.lower()
    if not any(
        token in lowered
        for token in ("price", "total", "amount", "commercial", "financial", "cost")
    ):
        return None, _extract_currency(text)

    for match in _PRICE_PATTERN.finditer(text):
        currency = _normalize_currency(match.group("prefix") or match.group("suffix"))
        if currency is None and _looks_like_plain_quantity(match.group("amount")):
            continue
        amount = _parse_amount(match.group("amount"))
        if amount is not None:
            return amount, currency or _extract_currency(text)
    return None, _extract_currency(text)


def _extract_currency(text: str) -> str | None:
    upper = text.upper()
    for currency in ("USD", "EUR", "MAD", "GBP"):
        if re.search(rf"\b{currency}\b", upper):
            return currency
    if "$" in text:
        return "USD"
    if "€" in text:
        return "EUR"
    return None


def _normalize_currency(value: str | None) -> str | None:
    if not value:
        return None
    normalized = value.strip().upper()
    return _CURRENCY_ALIASES.get(normalized, normalized)


def _parse_amount(value: str) -> float | None:
    cleaned = value.replace(" ", "").replace(",", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _looks_like_plain_quantity(value: str) -> bool:
    return _parse_amount(value) is not None and not any(sep in value for sep in ",. ")


def _extract_first(pattern: re.Pattern[str], text: str) -> str | None:
    match = pattern.search(text)
    if match is None:
        return None
    return match.group("value").strip()


def _filter_documents(filenames: list[str], *tokens: str) -> list[str]:
    documents: list[str] = []
    for filename in filenames:
        normalized = Path(filename).name.lower()
        if any(token in normalized for token in tokens):
            documents.append(filename)
    return documents


def _missing_information(
    submission: SupplierSubmission,
    commercial: ExtractedCommercialInfo,
    technical: ExtractedTechnicalInfo,
) -> list[str]:
    missing: list[str] = []
    if not submission.supplier_name:
        missing.append("supplier_name")
    if not submission.tender_reference:
        missing.append("tender_reference")
    if commercial.proposed_price is None:
        missing.append("proposed_price")
    if commercial.currency is None:
        missing.append("currency")
    if commercial.delivery_time is None:
        missing.append("delivery_time")
    if commercial.warranty is None:
        missing.append("warranty")
    if not technical.attachment_filenames:
        missing.append("attachments")
    return missing


def _confidence_score(reasons: list[str], missing: list[str]) -> float:
    score = 0.25 + 0.1 * len(reasons) - 0.04 * len(missing)
    return round(max(0.0, min(1.0, score)), 2)
