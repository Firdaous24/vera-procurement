"""Deterministic supplier email classification for Gmail messages."""

from __future__ import annotations

import email.utils
import os
import re
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

from src.integrations.gmail.models import (
    GmailAttachmentMetadata,
    GmailFullMessage,
    GmailSupplierEmailClassification,
)


DEFAULT_SUPPLIER_KEYWORDS = (
    "rfp",
    "rfq",
    "tender",
    "proposal",
    "quotation",
    "quote",
    "offer",
    "bid",
    "clarification",
    "submission",
    "cahier des charges",
    "appel d'offres",
    "offre",
    "devis",
)
DEFAULT_ATTACHMENT_KEYWORDS = (
    "proposal",
    "quotation",
    "quote",
    "offer",
    "bid",
    "technical",
    "commercial",
    "financial",
    "devis",
    "offre",
)


@dataclass(frozen=True)
class SupplierEmailClassifierConfig:
    """Configurable deterministic supplier-email classifier settings."""

    keywords: tuple[str, ...] = DEFAULT_SUPPLIER_KEYWORDS
    attachment_keywords: tuple[str, ...] = DEFAULT_ATTACHMENT_KEYWORDS
    supplier_domains: tuple[str, ...] = ()


class SupplierEmailClassifier:
    """Classify parsed Gmail messages using deterministic procurement rules."""

    def __init__(self, config: SupplierEmailClassifierConfig | None = None) -> None:
        raw_config = config or SupplierEmailClassifierConfig()
        self.config = SupplierEmailClassifierConfig(
            keywords=_normalize_terms(raw_config.keywords),
            attachment_keywords=_normalize_terms(raw_config.attachment_keywords),
            supplier_domains=_normalize_domains(raw_config.supplier_domains),
        )

    @classmethod
    def from_env(cls) -> "SupplierEmailClassifier":
        """Create a classifier from optional comma-separated environment values."""

        return cls(
            SupplierEmailClassifierConfig(
                keywords=_csv_env(
                    "GMAIL_SUPPLIER_KEYWORDS",
                    DEFAULT_SUPPLIER_KEYWORDS,
                ),
                attachment_keywords=_csv_env(
                    "GMAIL_SUPPLIER_ATTACHMENT_KEYWORDS",
                    DEFAULT_ATTACHMENT_KEYWORDS,
                ),
                supplier_domains=_csv_env("GMAIL_SUPPLIER_DOMAINS", ()),
            )
        )

    def classify(self, message: GmailFullMessage) -> GmailSupplierEmailClassification:
        """Return deterministic supplier-email classification evidence."""

        matched_rules: list[str] = []
        matched_keywords: set[str] = set()

        text_fields = {
            "subject": message.subject,
            "snippet": message.snippet,
        }
        for field_name, value in text_fields.items():
            keywords = _matching_keywords(value, self.config.keywords)
            if keywords:
                matched_rules.append(f"{field_name}_keyword_match")
                matched_keywords.update(keywords)

        sender_domain = _sender_domain(message.sender)
        if sender_domain and _domain_matches(sender_domain, self.config.supplier_domains):
            matched_rules.append("supplier_domain_match")

        attachment_keywords = _attachment_keyword_matches(
            message.attachments,
            self.config.attachment_keywords,
        )
        if attachment_keywords:
            matched_rules.append("attachment_keyword_match")
            matched_keywords.update(attachment_keywords)
        if message.attachments:
            matched_rules.append("attachments_present")

        confidence = _confidence(matched_rules)
        return GmailSupplierEmailClassification(
            message_id=message.message_id,
            is_supplier_email=confidence >= 0.5,
            confidence=confidence,
            matched_rules=sorted(set(matched_rules)),
            matched_keywords=sorted(matched_keywords),
        )


def gmail_supplier_email_classification_to_dict(
    classification: GmailSupplierEmailClassification,
) -> dict[str, Any]:
    """Serialize supplier-email classification."""

    return {
        "message_id": classification.message_id,
        "is_supplier_email": classification.is_supplier_email,
        "confidence": classification.confidence,
        "matched_rules": list(classification.matched_rules),
        "matched_keywords": list(classification.matched_keywords),
    }


def _csv_env(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return _normalize_terms(default)
    return _normalize_terms(tuple(raw.split(",")))


def _matching_keywords(value: str, keywords: tuple[str, ...]) -> list[str]:
    normalized = value.casefold()
    return [
        keyword
        for keyword in keywords
        if re.search(_keyword_pattern(keyword), normalized, flags=re.UNICODE)
    ]


def _attachment_keyword_matches(
    attachments: list[GmailAttachmentMetadata],
    keywords: tuple[str, ...],
) -> list[str]:
    matches: set[str] = set()
    for attachment in attachments:
        name = PurePath(attachment.filename).name.lower()
        mime_type = attachment.mime_type.lower()
        haystack = f"{name} {mime_type}"
        matches.update(
            keyword
            for keyword in keywords
            if re.search(_keyword_pattern(keyword), haystack, flags=re.UNICODE)
        )
    return sorted(matches)


def _sender_domain(sender: str) -> str:
    parsed = email.utils.parseaddr(sender)[1]
    if "@" not in parsed:
        return ""
    return parsed.rsplit("@", 1)[1].casefold()


def _domain_matches(sender_domain: str, supplier_domains: tuple[str, ...]) -> bool:
    return any(
        sender_domain == domain or sender_domain.endswith(f".{domain}")
        for domain in supplier_domains
        if domain
    )


def _confidence(matched_rules: list[str]) -> float:
    weights = {
        "supplier_domain_match": 0.55,
        "subject_keyword_match": 0.35,
        "snippet_keyword_match": 0.2,
        "attachment_keyword_match": 0.25,
        "attachments_present": 0.1,
    }
    return min(
        1.0,
        round(sum(weights.get(rule, 0.0) for rule in set(matched_rules)), 2),
    )


def _normalize_terms(values: tuple[str, ...]) -> tuple[str, ...]:
    seen: set[str] = set()
    normalized: list[str] = []
    for value in values:
        item = str(value).strip().casefold()
        if item and item not in seen:
            seen.add(item)
            normalized.append(item)
    return tuple(normalized)


def _normalize_domains(values: tuple[str, ...]) -> tuple[str, ...]:
    return _normalize_terms(
        tuple(str(value).strip().lstrip("@") for value in values)
    )


def _keyword_pattern(keyword: str) -> str:
    return rf"(?<![^\W_]){re.escape(keyword)}(?![^\W_])"
