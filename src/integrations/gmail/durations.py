"""Durations as suppliers write them, in French or in English."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any

_WORDS = {
    "un": 1, "une": 1, "one": 1, "deux": 2, "two": 2, "trois": 3, "three": 3,
    "quatre": 4, "four": 4, "cinq": 5, "five": 5, "six": 6, "sept": 7, "seven": 7,
    "huit": 8, "eight": 8, "dix": 10, "ten": 10, "douze": 12, "twelve": 12,
    "quinze": 15, "fifteen": 15, "vingt-quatre": 24, "trente": 30, "thirty": 30,
}  # fmt: skip
_NUMBER = rf"\d+(?:[.,]\d+)?|{'|'.join(sorted(_WORDS, key=len, reverse=True))}"
_DURATION = re.compile(
    rf"\b(?P<first>{_NUMBER})(?:\s*(?:-|à|a|to|et|and)\s*(?P<last>{_NUMBER}))?"
    r"\s*(?:\([^()]{1,30}\)\s*)?"
    r"(?P<unit>jours?\s+ouvr[ée]e?s?|jours?\s+ouvrables?|(?:business|working)[\s_]days?|business_days"
    r"|jours?|days?|semaines?|weeks?|mois|months?|ann[ée]es?|ans?|years?)\b",
    re.IGNORECASE,
)


def read_days(value: Any) -> float | None:
    """Return a delay in calendar days, the longest one of a range."""

    found = _read(value, max, "days")
    if found is None:
        return None
    amount, unit = found
    if unit == "worked":
        # Five worked days make a week.
        return math.ceil(amount * 7 / 5)
    return amount * {"days": 1, "weeks": 7, "months": 30, "years": 365}[unit]


def read_months(value: Any) -> float | None:
    """Return a warranty in months, the shortest one of a range."""

    found = _read(value, min, "months")
    if found is None:
        return None
    amount, unit = found
    if unit in {"months", "years"}:
        return amount * (12 if unit == "years" else 1)
    return round(amount * (7 if unit == "weeks" else 1) * 12 / 365, 1)


def _read(value: Any, choose: Callable[..., float], plain_unit: str) -> tuple[float, str] | None:
    """Return an amount and its unit. A number alone has the usual unit."""

    if isinstance(value, dict):
        amount = _number(value.get("value"))
        return None if amount is None else (amount, _unit(str(value.get("unit") or plain_unit)))
    amount = _number(value)
    if amount is not None:
        return amount, plain_unit
    found = _DURATION.search(value) if isinstance(value, str) else None
    if found is None:
        return None
    amounts = [_number(found["first"]), _number(found["last"])]
    return choose(item for item in amounts if item is not None), _unit(found["unit"])


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if math.isfinite(value) and value >= 0 else None
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if text in _WORDS:
        return float(_WORDS[text])
    try:
        amount = float(text.replace(",", "."))
    except ValueError:
        return None
    return amount if math.isfinite(amount) and amount >= 0 else None


def _unit(text: str) -> str:
    text = text.lower()
    if "ouvr" in text or "business" in text or "working" in text:
        return "worked"
    for unit, starts in (
        ("weeks", ("semaine", "week")),
        ("months", ("mois", "month")),
        ("years", ("an", "year")),
    ):
        if text.startswith(starts):
            return unit
    return "days"
