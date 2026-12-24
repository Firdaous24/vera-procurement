"""Tender registry and portfolio aggregate service."""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import Protocol

from .facts import TenderFacts, TenderFactsRepository
from .lifecycle_service import TenderLifecycleService
from .models import (
    TenderLifecycleSummary,
    TenderLifecycleStatus,
    TenderPortfolioSummary,
    TenderRegistryItem,
    TenderRegistryResult,
)


class TenderReferenceRepository(Protocol):
    """Read boundary for discovering tender references."""

    def count_distinct_tender_references(
        self,
        *,
        search: str | None = None,
        start_at: str | None = None,
        end_at: str | None = None,
    ) -> int:
        """Count distinct tender references."""

    def list_distinct_tender_references_by_date_range(
        self,
        start_at: str | None,
        end_at: str | None,
        limit: int,
        offset: int,
        *,
        search: str | None = None,
    ) -> list[str]:
        """Return distinct tender references with date/search filters."""

    def count_runs(self) -> int:
        """Count supplier pipeline runs."""

    def total_supplier_responses(self) -> int:
        """Return the sum of supplier counts across all persisted pipeline runs."""


class TenderRegistryService:
    """Build tender registry and portfolio read models."""

    def __init__(
        self,
        reference_repository: TenderReferenceRepository,
        lifecycle_service: TenderLifecycleService,
        facts_repository: TenderFactsRepository | None = None,
    ) -> None:
        self._reference_repository = reference_repository
        self._lifecycle_service = lifecycle_service
        self._facts_repository = facts_repository

    def list_dossiers(self) -> list[TenderRegistryItem]:
        """Return every tender, and every interview not saved as a tender yet."""

        facts = self._facts_repository.load() if self._facts_repository else {}
        references = self._reference_repository.list_distinct_tender_references_by_date_range(
            None, None, self._reference_repository.count_distinct_tender_references(), 0
        )
        items = self._items_from_references(references, facts)
        saved = set(references)
        items += [
            _item_from_interview(item)
            for reference, item in facts.items()
            if reference not in saved and item.document is not None
        ]
        return sorted(items, key=lambda item: item.updated_at or "", reverse=True)

    def list_tenders(
        self,
        *,
        lifecycle_status: TenderLifecycleStatus | None = None,
        start_at: str | None = None,
        end_at: str | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> TenderRegistryResult:
        """Return a paginated lifecycle-aware tender registry.

        When no lifecycle status filter is supplied, reference pagination is pushed
        to the repository so only the requested page is resolved. Lifecycle status
        filtering is intentionally applied after lifecycle resolution because raw
        pipeline status is not equivalent to tender lifecycle status.
        """

        normalized_search = _normalize_search(search)
        if lifecycle_status is None:
            total = self._reference_repository.count_distinct_tender_references(
                search=normalized_search,
                start_at=start_at,
                end_at=end_at,
            )
            references = self._reference_repository.list_distinct_tender_references_by_date_range(
                start_at,
                end_at,
                limit,
                offset,
                search=normalized_search,
            )
            return TenderRegistryResult(
                items=self._items_from_references(references),
                total=total,
                limit=limit,
                offset=offset,
            )

        # Lifecycle status is a derived aggregate value. For correctness, all
        # matching references are resolved before filtering and slicing.
        references = self._reference_repository.list_distinct_tender_references_by_date_range(
            start_at,
            end_at,
            self._reference_repository.count_distinct_tender_references(
                search=normalized_search,
                start_at=start_at,
                end_at=end_at,
            ),
            0,
            search=normalized_search,
        )
        items = [
            item
            for item in self._items_from_references(references)
            if item.lifecycle_status is lifecycle_status
        ]
        total = len(items)
        return TenderRegistryResult(
            items=items[offset : offset + limit],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_portfolio_summary(self) -> TenderPortfolioSummary:
        """Return portfolio-level tender lifecycle metrics."""

        references = self._reference_repository.list_distinct_tender_references_by_date_range(
            None,
            None,
            self._reference_repository.count_distinct_tender_references(),
            0,
        )
        items = self._items_from_references(references)
        counts = {status.value: 0 for status in TenderLifecycleStatus}
        for item in items:
            counts[item.lifecycle_status.value] += 1
        return TenderPortfolioSummary(
            total_tenders=len(items),
            counts_by_lifecycle_status=counts,
            tenders_pending_validation=counts[
                TenderLifecycleStatus.PENDING_VALIDATION.value
            ],
            tenders_approved_for_decision=counts[
                TenderLifecycleStatus.APPROVED_FOR_DECISION.value
            ],
            awarded_tenders=counts[TenderLifecycleStatus.AWARDED.value],
            failed_tenders=counts[TenderLifecycleStatus.FAILED.value],
            tenders_with_warnings=sum(1 for item in items if item.warning_count > 0),
            total_pipeline_runs=self._reference_repository.count_runs(),
            total_supplier_responses=self._reference_repository.total_supplier_responses(),
        )

    def _items_from_references(
        self,
        references: list[str],
        facts: dict[str, TenderFacts] | None = None,
    ) -> list[TenderRegistryItem]:
        if self._facts_repository is None:
            return [
                _item_from_summary(self._lifecycle_service.get_lifecycle_summary(reference))
                for reference in references
            ]
        if facts is None:
            facts = self._facts_repository.load()
        items = []
        for reference in references:
            known = facts.get(reference) or TenderFacts(tender_reference=reference)
            item = _item_from_summary(
                self._lifecycle_service.get_lifecycle_summary(reference, known)
            )
            items.append(
                replace(
                    item,
                    title=known.title,
                    owner_user_id=known.owner_user_id,
                    owner_name=known.owner_name,
                    document=known.document,
                    updated_at=max(item.updated_at or "", known.updated_at or "") or None,
                )
            )
        return items


def tender_registry_result_to_dict(result: TenderRegistryResult) -> dict[str, object]:
    """Convert a registry result into a JSON-friendly dictionary."""

    returned = len(result.items)
    return {
        "tenders": [tender_registry_item_to_dict(item) for item in result.items],
        "pagination": {
            "limit": result.limit,
            "offset": result.offset,
            "returned": returned,
            "total": result.total,
            "has_more": result.offset + returned < result.total,
        },
    }


def tender_registry_item_to_dict(item: TenderRegistryItem) -> dict[str, object]:
    """Convert a registry item into a JSON-friendly dictionary."""

    data = asdict(item)
    data["lifecycle_status"] = item.lifecycle_status.value
    return data


def tender_portfolio_summary_to_dict(
    summary: TenderPortfolioSummary,
) -> dict[str, object]:
    """Convert a portfolio summary into a JSON-friendly dictionary."""

    return asdict(summary)


def _item_from_summary(summary: TenderLifecycleSummary) -> TenderRegistryItem:
    return TenderRegistryItem(
        tender_reference=summary.tender_reference,
        lifecycle_status=summary.lifecycle_status,
        latest_pipeline_run_id=summary.latest_pipeline_run_id,
        pipeline_run_count=summary.pipeline_run_count,
        supplier_count=summary.supplier_count,
        best_supplier_name=summary.best_supplier_name,
        validation_id=summary.validation_id,
        validation_status=summary.validation_status,
        final_decision_status=summary.final_decision_status,
        selected_supplier_name=summary.selected_supplier_name,
        created_at=summary.created_at,
        updated_at=summary.updated_at,
        warning_count=len(summary.warnings),
    )


def _item_from_interview(facts: TenderFacts) -> TenderRegistryItem:
    return TenderRegistryItem(
        tender_reference=facts.tender_reference,
        lifecycle_status=TenderLifecycleStatus.INTAKE_STARTED,
        latest_pipeline_run_id=None,
        pipeline_run_count=0,
        supplier_count=facts.offer_count,
        best_supplier_name=None,
        validation_id=None,
        validation_status=None,
        final_decision_status=None,
        selected_supplier_name=None,
        created_at=facts.created_at,
        updated_at=facts.updated_at,
        warning_count=0,
        title=facts.title,
        owner_user_id=facts.owner_user_id,
        owner_name=facts.owner_name,
        saved_as_tender=False,
        document=facts.document,
    )


def _normalize_search(search: str | None) -> str | None:
    if search is None:
        return None
    normalized = search.strip()
    return normalized or None
