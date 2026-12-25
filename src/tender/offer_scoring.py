"""Weighted scoring of the offers of a tender, from the points of its document.

Pure rules, without any storage. Every line says which value was used, where it
comes from and which value it was compared with, so that anybody can redo the
calculation. A missing value is never guessed: the offer stays without a total.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from src.integrations.gmail.durations import read_days, read_months

MAX_NOTE = 20
# A price twice as low as the next one is more often a reading error than a bargain.
PRICE_GAP = 0.5
CONDITIONS = "conditions"
FACT_KEYS = {"price": "price", "delay": "delivery_days", "warranty": "warranty_months"}

_WEIGHT = re.compile(r"([^\W\d_](?:[^\W\d_]|[' ’/-])*?)\s*:?\s*(\d{1,3}(?:[.,]\d+)?)\s*%[ ,;.]*")
_INTRODUCTION = re.compile(r"les offres sont not[ée]es sur 100 points\s*:?", re.IGNORECASE)
_LEADING = re.compile(r"^(?:et|and|la|le|les|the)\s+|^l['’]", re.IGNORECASE)
_KINDS = (
    # Strict on purpose: "délai d'intervention" is not the delivery time.
    ("price", re.compile(r"(?:prix|cout|tarif|montant|price|cost)(?: (?:total|global|ht|de l'offre))?"
                         r"|(?:offre|valeur|critere) financi(?:er|ere)|financier")),
    ("delay", re.compile(r"(?:delais?|temps)(?: de (?:livraison|realisation|execution))?|livraison"
                         r"|delivery(?: (?:time|lead time))?")),
    ("warranty", re.compile(r"(?:duree de )?(?:la )?garantie|warranty")),
)  # fmt: skip


@dataclass(frozen=True)
class Criterion:
    """One criterion of the document and its points."""

    criterion_id: str
    name: str
    weight: float
    # "human" when only a person can judge it.
    kind: str


@dataclass(frozen=True)
class ScoringRules:
    """How the approved document wants the offers to be scored."""

    criteria: list[Criterion] = field(default_factory=list)
    # What the document adds to the points, such as eliminatory conditions.
    conditions: str = ""

    @property
    def total(self) -> float:
        return round(sum(item.weight for item in self.criteria), 2)


@dataclass(frozen=True)
class Entry:
    """A value or a note given by a person, with its justification."""

    key: str
    value: Any
    comment: str
    entered_by_name: str
    created_at: str


def read_rules(text: str | None) -> ScoringRules:
    """Read the criteria in the answer of the interview."""

    text = _INTRODUCTION.sub(" ", text or "")
    criteria: list[Criterion] = []
    for match in _WEIGHT.finditer(text):
        name = _LEADING.sub("", " ".join(match[1].split())).strip(" '’/-")
        weight = float(match[2].replace(",", "."))
        if not name or not weight:
            continue
        name = name[0].upper() + name[1:]
        known = {item.criterion_id for item in criteria}
        identifier = _plain(name).replace(" ", "_")
        if identifier in known:
            identifier = f"{identifier}_{len(criteria) + 1}"
        criteria.append(Criterion(identifier, name, weight, _kind(name)))
    # Two criteria on the same measure would count it twice without saying so.
    counted = Counter(item.kind for item in criteria)
    criteria = [
        item
        if item.kind == "human" or counted[item.kind] == 1
        else Criterion(item.criterion_id, item.name, item.weight, "human")
        for item in criteria
    ]
    conditions = " ".join(_WEIGHT.sub(" ", text).split()).strip(" .,;:")
    return ScoringRules(criteria, conditions if len(conditions) > 3 else "")


def score_offers(
    rules: ScoringRules,
    responses: Sequence[Any],
    entries: Mapping[str, Mapping[str, Entry]] | None = None,
) -> dict[str, Any]:
    """Return the complete calculation, ready to be shown or kept with a request."""

    entries = entries or {}
    responses, ignored = _current_offers(responses)
    state = "ready"
    if not rules.criteria:
        state = "no_criteria"
    elif rules.total != 100:
        state = "invalid_criteria"
    elif not responses:
        state = "no_offers"
    sheet: dict[str, Any] = {
        "state": state,
        "criteria": [
            {"id": item.criterion_id, "name": item.name, "weight": item.weight, "kind": item.kind}
            for item in rules.criteria
        ],
        "conditions": rules.conditions,
        "total_weight": rules.total,
        "currency": None,
        "price_basis": None,
        "offers": [],
        "ignored": ignored,
        "warnings": [],
        "proposal": None,
    }
    if state != "ready":
        return sheet

    offers = [_Offer(response, entries.get(response.response_id, {})) for response in responses]
    active = [offer for offer in offers if not offer.excluded]
    currency = _common_currency(active)
    without_tax = any(_positive(offer.value("total_price")) for offer in active)
    basis = "ttc" if active and not without_tax and _any_with_tax(active) else "ht"
    facts = {offer: offer.facts(basis, currency) for offer in offers}
    best = {
        "price": min(_known(facts, active, "price"), default=None),
        "delay": min((max(value, 1) for value in _known(facts, active, "delay")), default=None),
        "warranty": max(_known(facts, active, "warranty"), default=None),
    }
    lines = [_described(offer, facts[offer], rules, best) for offer in offers]
    _rank(lines)
    sheet.update(
        currency=currency,
        price_basis=basis,
        offers=sorted(
            lines,
            key=lambda item: (
                item["excluded"] is not None,
                item["rank"] is None,
                item["rank"] or 0,
                (item["supplier_name"] or "").casefold(),
            ),
        ),
        warnings=_warnings(rules, active, facts, basis),
        proposal=_proposal(lines),
    )
    return sheet


class _Offer:
    """One response and what a person added to it."""

    def __init__(self, response: Any, entries: Mapping[str, Entry]) -> None:
        self.response = response
        self.entries = entries
        self.fields = {item.field: item for item in response.extracted_fields}
        verdict = entries.get(CONDITIONS)
        self.excluded = verdict if verdict is not None and verdict.value is False else None
        self.accepted = verdict if verdict is not None and verdict.value is True else None

    def value(self, name: str) -> Any:
        found = self.fields.get(name)
        return found.value if found else None

    def source(self, name: str) -> str | None:
        found = self.fields.get(name)
        return found.evidence or None if found else None

    @property
    def currency(self) -> str | None:
        value = self.value("currency")
        return value.strip().upper() if isinstance(value, str) and value.strip() else None

    def price(self, basis: str, currency: str | None) -> tuple[float | None, str | None]:
        """Return the price read in the offer, or why it cannot be compared."""

        name, other = ("total_price", "price_including_tax")
        if basis == "ttc":
            name, other = other, name
        amount = _positive(self.value(name))
        if amount is None:
            only_other = basis == "ht" and _positive(self.value(other)) is not None
            return None, "only_with_tax" if only_other else "absent"
        if self.currency is None:
            return None, "no_currency"
        if self.currency != currency:
            return None, "other_currency"
        return amount, None

    def facts(self, basis: str, currency: str | None) -> dict[str, dict[str, Any]]:
        """Return the measures of the offer; what a person entered comes first."""

        amount, problem = self.price(basis, currency)
        price_field = "total_price" if basis == "ht" else "price_including_tax"
        delay = read_days(self.value("delivery_lead_time"))
        warranty = read_months(self.value("warranty"))
        found = {
            "price": (amount, problem, self.source(price_field)),
            "delay": (delay, "absent", self.source("delivery_lead_time")),
            "warranty": (warranty, "absent", self.source("warranty")),
        }
        result: dict[str, dict[str, Any]] = {}
        for kind, (value, reason, source) in found.items():
            entry = self.entries.get(FACT_KEYS[kind])
            if entry is not None:
                value, reason, source = entry.value, None, None
                if kind == "price":
                    # An amount only means something with its tax and its currency.
                    same = value["basis"] == basis and value["currency"] == currency
                    value, reason = (value["amount"], None) if same else (None, "entry_outdated")
                result[kind] = {"value": value, "reason": reason, "source": None, "entry": entry}
                continue
            if value is None and source and kind != "price":
                reason = "unreadable"
            result[kind] = {
                "value": value,
                "reason": reason if value is None else None,
                "source": source,
                "entry": None,
            }
        return result


def _described(
    offer: _Offer,
    facts: dict[str, dict[str, Any]],
    rules: ScoringRules,
    best: dict[str, float | None],
) -> dict[str, Any]:
    lines = []
    for criterion in rules.criteria:
        if criterion.kind == "human":
            line = _human_line(criterion, offer.entries.get(f"note:{criterion.criterion_id}"))
        else:
            line = _measured_line(criterion, facts[criterion.kind], best[criterion.kind])
        # An excluded offer must not be scored against the others.
        if offer.excluded:
            line.update(ratio=None, points=None)
        lines.append(line)
    missing = [line["criterion_id"] for line in lines if line["points"] is None]
    if rules.conditions and offer.accepted is None:
        missing.append(CONDITIONS)
    complete = not offer.excluded and not missing
    return {
        "response_id": offer.response.response_id,
        "supplier_name": offer.value("supplier_name") or offer.value("supplier_email"),
        "supplier_email": offer.value("supplier_email"),
        "currency": offer.currency,
        "facts": {
            kind: {key: item for key, item in fact.items() if key != "entry"}
            | {"entry": _entry(fact["entry"])}
            for kind, fact in facts.items()
        },
        "lines": lines,
        "missing": [] if offer.excluded else missing,
        "excluded": _entry(offer.excluded),
        "accepted": _entry(offer.accepted),
        "total": round(sum(line["points"] for line in lines), 2) if complete else None,
        "rank": None,
    }


def _measured_line(
    criterion: Criterion, fact: dict[str, Any], best: float | None
) -> dict[str, Any]:
    value = fact["value"]
    ratio = None
    if value is not None and best is not None:
        if criterion.kind == "warranty":
            # Nobody offers any warranty: the criterion does not separate the offers.
            ratio = value / best if best else 0.0
        else:
            ratio = best / max(value, best)
    return _line(
        criterion, ratio, value=value, best=best, reason=fact["reason"], source=fact["source"],
        entry=fact["entry"],
    )  # fmt: skip


def _human_line(criterion: Criterion, entry: Entry | None) -> dict[str, Any]:
    ratio = None if entry is None else entry.value / MAX_NOTE
    return _line(
        criterion, ratio, value=entry.value if entry else None, best=MAX_NOTE,
        reason=None if entry else "to_judge", source=None, entry=entry,
    )  # fmt: skip


def _line(criterion: Criterion, ratio: float | None, *, entry: Entry | None, **values: Any) -> dict:
    return {
        "criterion_id": criterion.criterion_id,
        "kind": criterion.kind,
        "weight": criterion.weight,
        "ratio": None if ratio is None else round(ratio, 4),
        "points": None if ratio is None else round(criterion.weight * ratio, 2),
        "entry": _entry(entry),
        **values,
    }


def _entry(entry: Entry | None) -> dict[str, Any] | None:
    if entry is None:
        return None
    return {
        "value": entry.value,
        "comment": entry.comment,
        "by": entry.entered_by_name,
        "at": entry.created_at,
    }


def _rank(offers: list[dict[str, Any]]) -> None:
    totals = sorted((item["total"] for item in offers if item["total"] is not None), reverse=True)
    for item in offers:
        if item["total"] is not None:
            # Equal totals share the same rank.
            item["rank"] = totals.index(item["total"]) + 1


def _proposal(offers: list[dict[str, Any]]) -> dict[str, Any]:
    first = [item for item in offers if item["rank"] == 1]
    incomplete = [item for item in offers if item["missing"]]
    status = "provisional" if incomplete else "ready"
    if len(first) != 1:
        status = "tie" if first else "none"
    chosen = first[0] if len(first) == 1 else None
    return {
        "status": status,
        "response_id": chosen["response_id"] if chosen else None,
        "supplier_name": chosen["supplier_name"] if chosen else None,
        "supplier_email": chosen["supplier_email"] if chosen else None,
        "total": chosen["total"] if chosen else None,
        "incomplete_count": len(incomplete),
    }


def _warnings(
    rules: ScoringRules,
    active: list[_Offer],
    facts: dict[_Offer, dict[str, dict[str, Any]]],
    basis: str,
) -> list[str]:
    result = []
    if len(active) == 1:
        result.append("single_offer")
    if any(item.kind == "price" for item in rules.criteria):
        if basis == "ht" and any(_unclear_tax(offer) for offer in active):
            result.append("tax_unclear")
        prices = sorted(_known(facts, active, "price"))
        if len(prices) > 1 and prices[0] < prices[1] * PRICE_GAP:
            result.append("price_gap")
    else:
        result.append("price_not_scored")
    return result


def _unclear_tax(offer: _Offer) -> bool:
    if FACT_KEYS["price"] in offer.entries or _positive(offer.value("total_price")) is None:
        return False
    text = _plain(offer.source("total_price") or "")
    return not re.search(r"\bht\b|\bhors taxes?\b|\bexcl", text)


def _current_offers(responses: Sequence[Any]) -> tuple[list[Any], list[dict[str, Any]]]:
    """Keep the latest priced offer of each supplier, and say what is left out."""

    groups: dict[str, list[Any]] = {}
    ignored: list[dict[str, Any]] = []
    for response in responses:
        values = {item.field: item.value for item in response.extracted_fields}
        if response.requires_human_tender_assignment:
            ignored.append(_ignored(response, values, "unlinked"))
            continue
        key = str(values.get("supplier_email") or response.response_id).strip().lower()
        groups.setdefault(key, []).append((response, values))
    kept = []
    for group in groups.values():
        group.sort(
            key=lambda item: (
                item[1].get("total_price") is not None
                or item[1].get("price_including_tax") is not None,
                item[0].received_at or item[0].created_at,
            ),
            reverse=True,
        )
        kept.append(group[0][0])
        ignored += [_ignored(response, values, "replaced") for response, values in group[1:]]
    return kept, ignored


def _ignored(response: Any, values: dict[str, Any], reason: str) -> dict[str, Any]:
    return {
        "response_id": response.response_id,
        "supplier_name": values.get("supplier_name") or values.get("supplier_email"),
        "reason": reason,
    }


def _any_with_tax(offers: list[_Offer]) -> bool:
    return any(_positive(offer.value("price_including_tax")) for offer in offers)


def _common_currency(offers: list[_Offer]) -> str | None:
    counted: Counter[str] = Counter()
    for offer in offers:
        entry = offer.entries.get(FACT_KEYS["price"])
        currency = entry.value["currency"] if entry else offer.currency
        if currency:
            counted[currency] += 1
    if not counted:
        return None
    # The most used one, then the local one.
    return min(counted, key=lambda item: (-counted[item], item != "MAD", item))


def _known(
    facts: dict[_Offer, dict[str, dict[str, Any]]], offers: list[_Offer], kind: str
) -> list[float]:
    return [facts[offer][kind]["value"] for offer in offers if facts[offer][kind]["value"] is not None]


def _positive(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        return float(value)
    return None


def _kind(name: str) -> str:
    plain = _plain(name)
    return next((kind for kind, pattern in _KINDS if pattern.fullmatch(plain)), "human")


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower().replace("’", "'"))
    return " ".join("".join(char for char in text if not unicodedata.combining(char)).split())
