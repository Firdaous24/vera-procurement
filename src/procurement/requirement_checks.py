"""Points of the interview that a supplier could misunderstand.

Fixed rules, without any AI: each remark names the question and quotes the words
that caused it. A remark never changes an answer and never blocks: the buyer
corrects it, or keeps the text, and the validator sees what is left.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from src.integrations.gmail.durations import read_days, read_months

from .models import ProcurementAnswer

MAX_REMARKS = 30
_QUOTE = 160

SCOPE, USES, TECHNICAL = (
    "scope_primary",
    "functional_requirements_primary",
    "technical_requirements_primary",
)
SECURITY, OPERATIONS, BUDGET = "security_primary", "operations_primary", "commercial_primary"
DEADLINE, WEIGHTS = "project_execution_primary", "supplier_evaluation_primary"
OBJECT, SITUATION, RISKS = "project_overview_primary", "current_situation_primary", "risks_primary"
_CHECKED = (SCOPE, USES, TECHNICAL, SECURITY, OPERATIONS, BUDGET, DEADLINE, WEIGHTS, RISKS)


class RequirementRemark(BaseModel):
    """One doubtful point, with the words of the buyer that show it."""

    code: str
    kind: Literal["vague", "missing", "conflict"]
    question_id: str
    # The words at the origin of the remark, and the ones they contradict.
    quote: str = ""
    other_question_id: str | None = None
    other_quote: str = ""
    terms: list[str] = Field(default_factory=list)


# Nothing measurable can save these: the supplier decides alone what they mean.
_ALWAYS_VAGUE = (
    r"etc", r"si possible", r"dans la mesure du possible", r"autant que possible",
    r"[àa] d[ée]finir", r"[àa] d[ée]terminer", r"[àa] pr[ée]ciser", r"tbd", r"to be defined",
    r"ou autres?", r"if possible", r"as needed", r"selon (?:les )?besoins?",
)  # fmt: skip
# These are acceptable next to a figure: "performant : 16 Go de mémoire".
_VAGUE_WITHOUT_FIGURE = (
    r"rapidement", r"rapides?", r"au plus vite", r"d[èe]s que possible", r"au plus t[ôo]t",
    r"(?:de )?(?:bonne|haute|tr[èe]s bonne) qualit[ée]", r"performante?s?", r"suffisante?s?",
    r"suffisamment", r"ad[ée]quate?s?", r"appropri[ée]e?s?", r"convivia(?:l|le|les|ux)",
    r"faciles? [àa] utiliser", r"modernes?", r"robustes?", r"optima(?:l|le|les|ux)",
    r"raisonnables?", r"derni[èe]re g[ée]n[ée]ration", r"[ée]tat de l'art", r"environ",
    r"[àa] peu pr[èe]s", r"quelques", r"plusieurs", r"divers(?:es)?", r"r[ée]guli[èe]rement",
    r"as soon as possible", r"user[- ]friendly", r"good quality", r"high quality", r"sufficient",
    r"adequate", r"appropriate", r"fast",
)  # fmt: skip


def _any_of(terms: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-])(?:{'|'.join(terms)})(?![\w-])", re.IGNORECASE)


_ALWAYS = _any_of(_ALWAYS_VAGUE)
_UNMEASURED = _any_of(_VAGUE_WITHOUT_FIGURE)
_SENTENCES = re.compile(r"[^.!?;\n]+(?:[.](?=\d)[^.!?;\n]+)*[.!?;]?")
_MONTHS = (
    "janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre",
    "octobre", "novembre", "decembre",
)  # fmt: skip
_DATE = re.compile(
    rf"\b(\d{{1,2}})(?:er)? ({'|'.join(_MONTHS)}) (\d{{4}})\b|\b(\d{{1,2}})/(\d{{1,2}})/(\d{{4}})\b"
    r"|\b(\d{4})-(\d{2})-(\d{2})\b"
)
_NAMED_STANDARD = re.compile(
    r"\b(?:iso|iec|nf|nm|en \d|marquage ce|rgpd|gdpr|dgssi|cndp|pci|soc|hds|loi|tpm|aes|tls|nist)", re.IGNORECASE
)
_STANDARD = re.compile(r"\bnormes?\b|\bcertifications?\b|\bstandards?\b|\bcertified\b", re.IGNORECASE)
_WARRANTY = re.compile(r"\bgarantie?s?\b|\bwarranty\b", re.IGNORECASE)
_SUPPORT = re.compile(
    r"\bsupport\b|\bassistance\b|\bintervention\b|\bd[ée]pannage\b|\bmaintenance\b", re.IGNORECASE
)
_DELIVERY = re.compile(r"\blivr|\bdelivery\b|\bdeliver\b", re.IGNORECASE)
_MEASURE = re.compile(r"\d|\bjour (?:ouvr[ée]|m[êe]me|suivant)|\bnext business day\b", re.IGNORECASE)
_COUNTED = re.compile(r"(?<![\w.,])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+) ([^\W\d_]{5,})")


def vague_terms(text: str, *, strict: bool = False) -> list[str]:
    """Return the vague words of a text. Strict keeps the ones nothing can save."""

    found: list[str] = []
    for sentence in _sentences(text):
        for pattern in (_ALWAYS,) if strict else (_ALWAYS, _UNMEASURED):
            if pattern is _UNMEASURED and re.search(r"\d", sentence):
                continue
            found += [match[0].lower() for match in pattern.finditer(sentence)]
    return list(dict.fromkeys(found))


def check_requirements(
    answers: Mapping[str, ProcurementAnswer], *, today: date | None = None
) -> list[RequirementRemark]:
    """Return the remarks, the contradictions first, then what is missing."""

    texts = {
        question: answers[question].value.strip()
        for question in _CHECKED
        if question in answers and answers[question].value.strip()
    }
    remarks = [
        *_conflicts(texts, answers, today or date.today()),
        *_missing(texts, answers),
        *_vague(texts),
    ]
    return remarks[:MAX_REMARKS]


def _vague(texts: Mapping[str, str]) -> list[RequirementRemark]:
    result = []
    for question, text in texts.items():
        for sentence in _sentences(text):
            terms = vague_terms(sentence)
            if terms:
                result.append(
                    RequirementRemark(
                        code="vague_words", kind="vague", question_id=question,
                        quote=_quote(sentence), terms=terms,
                    )
                )  # fmt: skip
    return result


def _missing(
    texts: Mapping[str, str], answers: Mapping[str, ProcurementAnswer]
) -> list[RequirementRemark]:
    result: list[RequirementRemark] = []

    def add(code: str, question: str, quote: str = "") -> None:
        result.append(
            RequirementRemark(code=code, kind="missing", question_id=question, quote=_quote(quote))
        )

    if SCOPE in texts and not re.search(r"\d", texts[SCOPE]):
        add("no_quantity", SCOPE, texts[SCOPE])
    if BUDGET in texts and not re.search(
        r"\bht\b|\bttc\b|hors taxes?|toutes taxes|\btax", texts[BUDGET], re.IGNORECASE
    ):
        add("no_tax_basis", BUDGET, texts[BUDGET])
    warranties = _mentions(texts, _WARRANTY)
    if not warranties:
        if BUDGET in answers:
            add("no_warranty", BUDGET)
    elif not any(read_months(sentence) is not None for _question, sentence in warranties):
        add("warranty_without_duration", *warranties[0])
    supports = [item for item in _mentions(texts, _SUPPORT) if item[0] == OPERATIONS]
    if supports and not _MEASURE.search(texts[OPERATIONS]):
        add("support_without_delay", *supports[0])
    if OPERATIONS in answers and OPERATIONS not in texts:
        add("no_support", OPERATIONS)
    for question, sentence in _mentions(texts, _STANDARD):
        if not _NAMED_STANDARD.search(sentence):
            add("unnamed_standard", question, sentence)
    if DEADLINE in texts and read_days(texts[DEADLINE]) is None and not _dates(texts[DEADLINE]):
        add("no_deadline", DEADLINE, texts[DEADLINE])
    if WEIGHTS in texts and "%" not in texts[WEIGHTS]:
        add("no_points", WEIGHTS, texts[WEIGHTS])
    return result


def _conflicts(
    texts: Mapping[str, str], answers: Mapping[str, ProcurementAnswer], today: date
) -> list[RequirementRemark]:
    result: list[RequirementRemark] = []

    def add(code: str, first: tuple[str, str], second: tuple[str, str] | None = None) -> None:
        result.append(
            RequirementRemark(
                code=code, kind="conflict", question_id=first[0], quote=_quote(first[1]),
                other_question_id=second[0] if second else None,
                other_quote=_quote(second[1]) if second else "",
            )
        )  # fmt: skip

    past = next((day for day in _dates(texts.get(DEADLINE, "")) if day < today), None)
    if past:
        add("past_deadline", (DEADLINE, texts[DEADLINE]))
    warranty = _different(_mentions(texts, _WARRANTY), _warranty_months)
    if warranty:
        add("different_warranties", *warranty)
    delivery = _different(_mentions(texts, _DELIVERY), read_days)
    if delivery:
        add("different_delays", *delivery)
    quantity = _larger_quantity(texts)
    if quantity:
        add("different_quantities", *quantity)
    return result


def _different(
    mentions: list[tuple[str, str]], read: Callable[[Any], float | None]
) -> tuple[tuple[str, str], tuple[str, str]] | None:
    """Return the first two sentences about the same thing with different values."""

    known = [(value, item) for item in mentions if (value := read(item[1])) is not None]
    for value, item in known[1:]:
        if abs(value - known[0][0]) > 0.5:
            return known[0][1], item
    return None


def _warranty_months(sentence: str) -> float | None:
    """Read the duration that follows the word, not another one of the sentence."""

    found = _WARRANTY.search(sentence)
    after = read_months(sentence[found.start() :]) if found else None
    return after if after is not None else read_months(sentence)


def _larger_quantity(
    texts: Mapping[str, str],
) -> tuple[tuple[str, str], tuple[str, str]] | None:
    """Return a need that asks for more of the same thing than the scope does."""

    asked: dict[str, tuple[float, str]] = {}
    for sentence in _sentences(texts.get(SCOPE, "")):
        for amount, noun in _counted(sentence):
            if noun not in asked or amount > asked[noun][0]:
                asked[noun] = (amount, sentence)
    for question, text in texts.items():
        if question == SCOPE:
            continue
        for sentence in _sentences(text):
            for amount, noun in _counted(sentence):
                if noun in asked and amount > asked[noun][0]:
                    return (SCOPE, asked[noun][1]), (question, sentence)
    return None


def _counted(sentence: str) -> list[tuple[float, str]]:
    return [
        (float(re.sub(r"\D", "", match[1])), _plain(match[2]).rstrip("sx"))
        for match in _COUNTED.finditer(sentence)
    ]


def _mentions(texts: Mapping[str, str], pattern: re.Pattern[str]) -> list[tuple[str, str]]:
    return [
        (question, sentence)
        for question, text in texts.items()
        for sentence in _sentences(text)
        if pattern.search(sentence)
    ]


def _dates(text: str) -> list[date]:
    result = []
    for match in _DATE.finditer(_plain(text)):
        day, name, year, day2, month2, year2, year3, month3, day3 = match.groups()
        try:
            if name:
                result.append(date(int(year), _MONTHS.index(name) + 1, int(day)))
            elif year2:
                result.append(date(int(year2), int(month2), int(day2)))
            else:
                result.append(date(int(year3), int(month3), int(day3)))
        except ValueError:
            continue
    return result


def _sentences(text: str) -> list[str]:
    return [match[0].strip() for match in _SENTENCES.finditer(text) if match[0].strip()]


def _quote(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _QUOTE else f"{text[: _QUOTE - 1].rstrip()}…"


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(char for char in text if not unicodedata.combining(char))
