"""The registry shown to users: one row per tender or interview in progress.

Filters, sorting, counts and export all start from the same rows, computed here,
so a figure on the home page always matches the list behind it.
"""

from __future__ import annotations

import csv
import io
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

from .models import (
    TenderActionRecord,
    TenderActionState,
    TenderLifecycleStatus,
    TenderRegistryItem,
)
from .registry_service import TenderRegistryService
from .sla_service import TenderSLAService
from .stages import CHART_STAGES, TenderStage, next_step, stage_of

DueFilter = Literal["late", "week", "none"]
SortKey = Literal["urgency", "updated", "reference", "title", "stage", "owner", "due", "offers"]
NO_OWNER = "none"
OPEN_STATES = (
    TenderActionState.OPEN,
    TenderActionState.ACKNOWLEDGED,
    TenderActionState.IN_PROGRESS,
)


class ActionRepository(Protocol):
    """Read boundary for managed actions."""

    def list(self, **filters: Any) -> list[TenderActionRecord]:
        """Return filtered records."""

    def count(self, **filters: Any) -> int:
        """Count filtered records."""


@dataclass(frozen=True)
class DossierRow:
    """One row of the registry."""

    item: TenderRegistryItem
    stage: TenderStage
    next_step: str | None
    next_role: str | None
    # Delay of the action to handle first. None when no action is open.
    action: TenderActionRecord | None = None
    due_at: str | None = None
    late: bool = False


@dataclass(frozen=True)
class DossierFilters:
    """What the user asked to see."""

    search: str | None = None
    stage: TenderStage | None = None
    owner: str | None = None
    due: DueFilter | None = None


class TenderOverviewService:
    """Read tenders the way users see them."""

    def __init__(
        self,
        registry_service: TenderRegistryService,
        action_repository: ActionRepository,
        sla_service: TenderSLAService,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._registry = registry_service
        self._actions = action_repository
        self._slas = sla_service
        self._clock = clock

    def rows(self) -> list[DossierRow]:
        """Return every row, the most urgent first."""

        now = self._clock()
        due = self._first_actions()
        return sorted(
            (_row(item, due.get(item.tender_reference), now) for item in self._registry.list_dossiers()),
            key=_urgency,
        )

    def list_page(
        self, filters: DossierFilters, *, sort: SortKey, descending: bool, limit: int, offset: int
    ) -> dict[str, Any]:
        """Return a page, with the counts of every matching tender."""

        every = self.rows()
        # The chart is itself the stage filter: it keeps showing the other stages.
        without_stage = self._matching(
            every, DossierFilters(filters.search, None, filters.owner, filters.due)
        )
        matching = self._sorted(self._matching(without_stage, filters), sort, descending)
        page = matching[offset : offset + limit]
        return {
            "dossiers": [row_to_dict(row) for row in page],
            "stage_counts": stage_counts(without_stage),
            "owners": _owners(every),
            "total_dossiers": len(every),
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(page),
                "total": len(matching),
                "has_more": offset + len(page) < len(matching),
            },
        }

    def export_csv(self, filters: DossierFilters, *, sort: SortKey, descending: bool) -> str:
        """Return every matching tender, not only the page on screen."""

        output = io.StringIO()
        writer = csv.writer(output, delimiter=";", lineterminator="\r\n")
        writer.writerow(_CSV_HEADER)
        for row in self._sorted(self._matching(self.rows(), filters), sort, descending):
            writer.writerow([_safe_cell(value) for value in _csv_cells(row)])
        return output.getvalue()

    def _matching(self, rows: list[DossierRow], filters: DossierFilters) -> list[DossierRow]:
        words = plain_text(filters.search).split()
        week = self._clock() + timedelta(days=7)

        def keep(row: DossierRow) -> bool:
            item = row.item
            if filters.stage is not None and row.stage is not filters.stage:
                return False
            if filters.owner == NO_OWNER and item.owner_user_id is not None:
                return False
            if filters.owner not in {None, NO_OWNER, item.owner_user_id}:
                return False
            if filters.due == "late" and not row.late:
                return False
            if filters.due == "none" and row.due_at is not None:
                return False
            if filters.due == "week" and (
                row.due_at is None or row.late or parse_moment(row.due_at) > week
            ):
                return False
            text = plain_text(f"{item.tender_reference} {item.title or ''} {item.owner_name or ''}")
            return all(word in text for word in words)

        return [row for row in rows if keep(row)]

    @staticmethod
    def _sorted(rows: list[DossierRow], sort: SortKey, descending: bool) -> list[DossierRow]:
        if sort == "urgency":
            return rows[::-1] if descending else rows
        key = _SORT_VALUE[sort]
        # Rows without a value stay last in both directions.
        known = [row for row in rows if key(row) not in (None, "")]
        unknown = [row for row in rows if key(row) in (None, "")]
        return sorted(known, key=key, reverse=descending) + unknown

    def _first_actions(self) -> dict[str, tuple[TenderActionRecord, str]]:
        """Return the open action with the nearest due date, by tender."""

        records = [
            record
            for state in OPEN_STATES
            for record in self._actions.list(
                state=state, limit=self._actions.count(state=state), offset=0
            )
        ]
        slas = self._slas.get_many_slas([record.action_id for record in records])
        first: dict[str, tuple[TenderActionRecord, str]] = {}
        for record in records:
            sla = slas.get(record.action_id)
            if sla is None:
                continue
            current = first.get(record.tender_reference)
            if current is None or parse_moment(sla.due_at) < parse_moment(current[1]):
                first[record.tender_reference] = (record, sla.due_at)
        return first


def stage_counts(rows: list[DossierRow]) -> dict[str, int]:
    """Count rows by stage. Cancelled tenders are given, but kept out of the chart."""

    counts = {stage.value: 0 for stage in (*CHART_STAGES, TenderStage.CANCELLED)}
    for row in rows:
        counts[row.stage.value] += 1
    return counts


def row_to_dict(row: DossierRow) -> dict[str, Any]:
    """Convert a row into a JSON-friendly dictionary."""

    item = row.item
    return {
        "tender_reference": item.tender_reference,
        "title": item.title,
        "owner_user_id": item.owner_user_id,
        "owner_name": item.owner_name,
        "stage": row.stage.value,
        "lifecycle_status": item.lifecycle_status.value,
        "document_status": item.document.status if item.document else None,
        "session_id": item.document.session_id if item.document else None,
        "saved_as_tender": item.saved_as_tender,
        "needs_check": item.lifecycle_status is TenderLifecycleStatus.FAILED,
        "offer_count": item.supplier_count,
        "next_step": row.next_step,
        "next_role": row.next_role,
        "action_id": row.action.action_id if row.action else None,
        "action_type": row.action.action_type.value if row.action else None,
        "due_at": row.due_at,
        "late": row.late,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }


def _row(
    item: TenderRegistryItem, action: tuple[TenderActionRecord, str] | None, now: datetime
) -> DossierRow:
    step, role = next_step(
        item.lifecycle_status,
        offer_count=item.supplier_count,
        document=item.document,
        saved_as_tender=item.saved_as_tender,
    )
    if step is None and action is not None:
        step = "review_warning"
        role = "buyer"
    return DossierRow(
        item=item,
        stage=stage_of(
            item.lifecycle_status, offer_count=item.supplier_count, document=item.document
        ),
        next_step=step,
        next_role=role,
        action=action[0] if action else None,
        due_at=action[1] if action else None,
        # On the exact minute of the deadline, the action is still on time.
        late=action is not None and now > parse_moment(action[1]),
    )


def _urgency(row: DossierRow) -> tuple[Any, ...]:
    """Nearest due date first, then what waits for someone, then the latest change."""

    due = parse_moment(row.due_at).timestamp() if row.due_at else 0.0
    changed = parse_moment(row.item.updated_at).timestamp() if row.item.updated_at else 0.0
    return (row.due_at is None, due, row.next_role is None, -changed, row.item.tender_reference)


_STAGE_ORDER = {stage: index for index, stage in enumerate(TenderStage)}
_SORT_VALUE: dict[str, Callable[[DossierRow], Any]] = {
    "updated": lambda row: row.item.updated_at,
    "reference": lambda row: row.item.tender_reference,
    "title": lambda row: plain_text(row.item.title),
    "owner": lambda row: plain_text(row.item.owner_name),
    "stage": lambda row: _STAGE_ORDER[row.stage],
    "due": lambda row: parse_moment(row.due_at) if row.due_at else None,
    "offers": lambda row: row.item.supplier_count,
}


def _owners(rows: list[DossierRow]) -> list[dict[str, str]]:
    names = {
        row.item.owner_user_id: row.item.owner_name or row.item.owner_user_id
        for row in rows
        if row.item.owner_user_id
    }
    return [
        {"user_id": user_id, "name": name}
        for user_id, name in sorted(names.items(), key=lambda pair: plain_text(pair[1]))
    ]


def plain_text(text: str | None) -> str:
    """Lower-case text without accents, so that a search ignores them."""

    decomposed = unicodedata.normalize("NFD", text or "")
    return "".join(char for char in decomposed if not unicodedata.combining(char)).lower()


def parse_moment(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


_CSV_HEADER = (
    "Référence",
    "Titre",
    "Responsable",
    "Étape",
    "Offres reçues",
    "Prochaine action",
    "Échéance de l'action (UTC)",
    "En retard",
    "Dernière modification (UTC)",
)

STAGE_LABELS = {
    TenderStage.DRAFTING: "Rédaction",
    TenderStage.OFFERS_EXPECTED: "Offres attendues",
    TenderStage.EVALUATION: "Évaluation",
    TenderStage.VALIDATION: "Validation",
    TenderStage.AWARDED: "Attribué",
    TenderStage.CANCELLED: "Annulé",
}

STEP_LABELS = {
    "resume_interview": "Reprendre l'entretien",
    "wait_writing": "Rédaction en cours",
    "review_document": "Relire le cahier des charges",
    "decide_document": "Décider du cahier des charges",
    "correct_document": "Corriger le cahier des charges",
    "save_tender": "Enregistrer l'appel d'offres",
    "finish_intake": "Terminer la réception des offres",
    "wait_offers": "Attendre les offres",
    "evaluate_offers": "Évaluer les offres",
    "compare_offers": "Comparer les offres",
    "request_supplier_approval": "Demander la validation du fournisseur",
    "decide_supplier": "Décider du fournisseur",
    "record_award": "Enregistrer l'attribution",
    "review_supplier_choice": "Revoir le choix du fournisseur",
    "negotiate": "Négocier avec le fournisseur",
    "investigate": "Vérifier le traitement en échec",
    "review_warning": "Vérifier une alerte du dossier",
}


def _csv_cells(row: DossierRow) -> tuple[Any, ...]:
    item = row.item
    return (
        item.tender_reference,
        item.title or "",
        item.owner_name or "",
        STAGE_LABELS[row.stage],
        item.supplier_count,
        STEP_LABELS.get(row.next_step or "", ""),
        _csv_date(row.due_at),
        "oui" if row.late else "",
        _csv_date(item.updated_at),
    )


def _csv_date(value: str | None) -> str:
    return parse_moment(value).astimezone(UTC).strftime("%Y-%m-%d %H:%M") if value else ""


def _safe_cell(value: Any) -> Any:
    """Keep a spreadsheet from running a cell that looks like a formula."""

    if isinstance(value, str) and value.lstrip()[:1] in {"=", "+", "-", "@"}:
        return f"'{value}"
    if isinstance(value, str) and value[:1] in {"\t", "\r", "\n"}:
        return f"'{value}"
    return value
