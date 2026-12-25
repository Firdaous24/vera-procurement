"""Find approved dossiers that look like the one being written.

Fixed rules, without any AI: dossiers are compared by the words of their object,
scope and needs, a word shared by few dossiers counting more. The words found are
returned, so that the buyer sees why a dossier is proposed. Only answers that stay
valid from one purchase to the next can be taken again: never a quantity, a budget
or a date. The buyer reads each one and confirms it; nothing is copied alone.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any, Protocol

from .models import ProcurementAnswer

REUSABLE = (
    "functional_requirements_primary",
    "technical_requirements_primary",
    "security_primary",
    "supplier_evaluation_primary",
    "risks_primary",
)
# Words of the object say more about a purchase than those of its details.
_WEIGHTS = {
    "project_overview_primary": 3.0,
    "scope_primary": 2.0,
    "functional_requirements_primary": 1.0,
    "technical_requirements_primary": 1.0,
}
# A dossier is proposed only if it shares a word of what is bought.
_SUBJECT = ("project_overview_primary", "scope_primary")
_COMMON = frozenset(
    """
    achat acheter acquisition acquerir appel attendu avec besoin chaque commande dans demande
    demandee des dont elle entre equipe equiper etre fournir fourniture leur mettre marche
    nouveau nouvel nouvelle nos notre nous offre par plus pour prestation prestataire projet
    quantite remplacement remplacer renouvellement renouveler sans service ses site societe son
    sont sous sur tous tout toute une unite usage votre vos ancien ancienne actuel direction
    departement siege bureau choisir materiel maintenir maintenant the and for with
    """.split()
)


class Dossier(Protocol):
    """An approved dossier, as the storage gives it."""

    session_id: str
    tender_reference: str
    approved_by_name: str | None
    approved_at: str | None
    answers: dict[str, dict[str, Any]]


def similar_dossiers(
    answers: Mapping[str, ProcurementAnswer],
    approved: Iterable[Dossier],
    *,
    session_id: str,
    search: str | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Return the closest approved dossiers, or those matching the words searched."""

    others = [dossier for dossier in approved if dossier.session_id != session_id]
    words = [_words_of(dossier.answers) for dossier in others]
    known_in = Counter(word for found in words for word in found[0])
    if search and search.strip():
        wanted = dict.fromkeys(_words(search), 1.0)
        needed = set(wanted)
    else:
        mine = {key: item.model_dump() for key, item in answers.items()}
        wanted, needed = _words_of(mine)

    found = []
    for dossier, (weights, subject) in zip(others, words, strict=True):
        shared = {word for word in wanted if word in weights}
        if not shared & needed & (set(weights) if search and search.strip() else subject):
            continue
        rarity = {word: math.log(1 + len(others) / known_in[word]) for word in shared}
        score = sum(wanted[word] * weights[word] * rarity[word] for word in shared)
        # A long dossier is not closer because it says more.
        score /= math.sqrt(sum(value * value for value in weights.values()))
        found.append((score, dossier, sorted(shared, key=lambda word: -rarity[word] * weights[word])))
    found.sort(key=lambda item: (item[0], item[1].approved_at or ""), reverse=True)
    return [_to_dict(dossier, shared) for _score, dossier, shared in found[:limit]]


def _to_dict(dossier: Dossier, shared: list[str]) -> dict[str, Any]:
    def text(question: str) -> str:
        return str((dossier.answers.get(question) or {}).get("value") or "").strip()

    # The words as the dossier writes them, not as they were compared.
    written = {
        _root(word): word
        for question in _WEIGHTS
        for word in re.findall(r"[^\W\d_]+", text(question).lower())
    }
    return {
        "session_id": dossier.session_id,
        "tender_reference": dossier.tender_reference,
        "title": (text("project_overview_primary").splitlines() or [""])[0][:120],
        "approved_by_name": dossier.approved_by_name,
        "approved_at": dossier.approved_at,
        "shared_words": [written.get(word, word) for word in shared[:5]],
        "answers": {
            question: dossier.answers[question] for question in REUSABLE if text(question)
        },
    }


def _words_of(answers: Mapping[str, Mapping[str, Any]]) -> tuple[dict[str, float], set[str]]:
    """Return the weight of each word, and the words of what is bought."""

    weights: dict[str, float] = {}
    subject: set[str] = set()
    for question, weight in _WEIGHTS.items():
        for word in _words(str((answers.get(question) or {}).get("value") or "")):
            weights[word] = max(weights.get(word, 0.0), weight)
            if question in _SUBJECT:
                subject.add(word)
    return weights, subject


def _words(text: str) -> set[str]:
    return {
        root
        for word in re.findall(r"[^\W\d_]+", text)
        if len(root := _root(word)) > 2 and root not in _ROOTS
    }


def _root(word: str) -> str:
    """Compare words without accents nor plural: "Écrans" is "ecran"."""

    plain = unicodedata.normalize("NFKD", word.lower())
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    return plain[:-1] if len(plain) > 3 and plain[-1] in "sx" else plain


_ROOTS = frozenset(_root(word) for word in _COMMON) | _COMMON
