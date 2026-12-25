import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from src.decision import (
    AwardDecisionStatus,
    SupplierAwardDecision,
    SupplierAwardDecisionService,
)
from src.persistence import (
    EVADatabase,
    SQLiteAwardDecisionRepository,
    SQLiteSupplierPipelineRepository,
    SQLiteTenderActionAuditRepository,
    SQLiteTenderActionRepository,
    SQLiteTenderActionReminderRepository,
    SQLiteTenderSLARepository,
    SQLiteValidationRepository,
)
from src.supplier_pipeline import SupplierPipelineRun, SupplierPipelineRunStatus
from src.tender import (
    TenderActionPriority,
    TenderActionAssignment,
    TenderActionAnalyticsError,
    TenderActionAnalyticsService,
    TenderActionAuditService,
    TenderActionConflictError,
    TenderActionDashboardService,
    TenderActionInvalidTransitionError,
    TenderActionManagementService,
    TenderActionItem,
    TenderActionQueueService,
    TenderActionQueueResult,
    TenderActionReportService,
    TenderActionReminderConflictError,
    TenderActionReminderInvalidOperationError,
    TenderActionReminderService,
    TenderActionReminderState,
    TenderActionReminderType,
    TenderActionRecord,
    TenderSLAService,
    TenderSLAPolicyService,
    TenderSLAStatus,
    TenderActionState,
    TenderActionType,
    TenderLifecycleSummary,
    TenderLifecycleNotFoundError,
    TenderLifecycleService,
    TenderLifecycleStatus,
    TenderRegistryService,
    tender_action_analytics_result_to_dict,
    tender_action_dashboard_to_dict,
    tender_action_operational_report_to_csv,
    tender_action_operational_report_to_dict,
    tender_action_trend_result_to_dict,
)
from src.validation import (
    ValidationDecision,
    ValidationRequest,
    ValidationService,
    ValidationStatus,
)


class TenderLifecycleServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = str(Path(self.temp_dir.name) / "tender-lifecycle.db")
        self.pipeline_repository = SQLiteSupplierPipelineRepository(self._database())
        self.award_repository = SQLiteAwardDecisionRepository(self._database())
        self.validation_service = ValidationService(
            SQLiteValidationRepository(self._database())
        )
        self.decision_service = SupplierAwardDecisionService(
            self.validation_service,
            self.award_repository,
            self.pipeline_repository,
        )
        self.service = TenderLifecycleService(
            self.pipeline_repository,
            self.award_repository,
            self.validation_service,
        )
        self.registry_service = TenderRegistryService(
            self.pipeline_repository,
            self.service,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_tender_with_no_data_raises(self) -> None:
        with self.assertRaises(TenderLifecycleNotFoundError):
            self.service.get_lifecycle_summary("RFP-MISSING")

    def test_pipeline_started_only_is_intake_started(self) -> None:
        self.pipeline_repository.save_run(
            _pipeline_run("PIPE-001", status=SupplierPipelineRunStatus.STARTED)
        )

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(
            summary.lifecycle_status,
            TenderLifecycleStatus.INTAKE_STARTED,
        )

    def test_completed_pipeline_without_suppliers_is_responses_received(self) -> None:
        self.pipeline_repository.save_run(
            _pipeline_run("PIPE-001", supplier_count=0, ranking_snapshot=None)
        )

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(
            summary.lifecycle_status,
            TenderLifecycleStatus.RESPONSES_RECEIVED,
        )

    def test_completed_pipeline_with_ranking_is_recommendation_ready(self) -> None:
        self.pipeline_repository.save_run(_pipeline_run("PIPE-001"))

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(
            summary.lifecycle_status,
            TenderLifecycleStatus.RECOMMENDATION_READY,
        )

    def test_pending_validation_status(self) -> None:
        self._create_validation("VAL-001", ValidationStatus.PENDING, "PIPE-001")
        self.pipeline_repository.save_run(_pipeline_run("PIPE-001", validation_id="VAL-001"))

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(
            summary.lifecycle_status,
            TenderLifecycleStatus.PENDING_VALIDATION,
        )
        self.assertEqual(summary.validation_status, "pending")

    def test_changes_requested_status(self) -> None:
        self._create_validation(
            "VAL-001",
            ValidationStatus.CHANGES_REQUESTED,
            "PIPE-001",
        )
        self.pipeline_repository.save_run(_pipeline_run("PIPE-001", validation_id="VAL-001"))

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(
            summary.lifecycle_status,
            TenderLifecycleStatus.CHANGES_REQUESTED,
        )

    def test_rejected_validation_status(self) -> None:
        self._create_validation("VAL-001", ValidationStatus.REJECTED, "PIPE-001")
        self.pipeline_repository.save_run(_pipeline_run("PIPE-001", validation_id="VAL-001"))

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(
            summary.lifecycle_status,
            TenderLifecycleStatus.VALIDATION_REJECTED,
        )

    def test_approved_validation_without_decision_status(self) -> None:
        self._create_validation("VAL-001", ValidationStatus.APPROVED, "PIPE-001")
        self.pipeline_repository.save_run(_pipeline_run("PIPE-001", validation_id="VAL-001"))

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(
            summary.lifecycle_status,
            TenderLifecycleStatus.APPROVED_FOR_DECISION,
        )

    def test_awarded_tender_status(self) -> None:
        self._create_final_decision(AwardDecisionStatus.AWARDED)

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(summary.lifecycle_status, TenderLifecycleStatus.AWARDED)
        self.assertEqual(summary.selected_supplier_name, "Acme Cloud")

    def test_negotiation_required_status(self) -> None:
        self._create_final_decision(AwardDecisionStatus.NEGOTIATION_REQUIRED)

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(
            summary.lifecycle_status,
            TenderLifecycleStatus.NEGOTIATION_REQUIRED,
        )

    def test_tender_relaunched_status(self) -> None:
        self._create_final_decision(
            AwardDecisionStatus.TENDER_RELAUNCHED,
            selected_supplier_name=None,
            selected_supplier_email=None,
        )

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(
            summary.lifecycle_status,
            TenderLifecycleStatus.TENDER_RELAUNCHED,
        )

    def test_cancelled_status(self) -> None:
        self._create_final_decision(
            AwardDecisionStatus.CANCELLED,
            selected_supplier_name=None,
            selected_supplier_email=None,
        )

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(summary.lifecycle_status, TenderLifecycleStatus.CANCELLED)

    def test_a_later_run_does_not_hide_an_award(self) -> None:
        self._create_final_decision(AwardDecisionStatus.AWARDED)
        decided = self.service.get_lifecycle_summary("RFP-2026-IT").final_decision_id
        for run_id, status, day in (
            ("PIPE-STARTED", SupplierPipelineRunStatus.STARTED, "2027-07-14"),
            ("PIPE-FAILED", SupplierPipelineRunStatus.FAILED, "2027-07-15"),
        ):
            with self.subTest(status=status):
                self.pipeline_repository.save_run(
                    _pipeline_run(run_id, status=status, updated_at=f"{day}T00:00:00+00:00")
                )
                summary = self.service.get_lifecycle_summary("RFP-2026-IT")
                self.assertEqual(summary.latest_pipeline_run_id, run_id)
                self.assertEqual(summary.lifecycle_status, TenderLifecycleStatus.AWARDED)
                self.assertEqual(summary.final_decision_id, decided)
                self.assertEqual(summary.selected_supplier_name, "Acme Cloud")
                self.assertIn(
                    "final_decision_linked_to_non_latest_pipeline_run", summary.warnings
                )
        self.assertEqual(
            self.registry_service.list_tenders(
                lifecycle_status=TenderLifecycleStatus.AWARDED
            ).total, 1
        )

    def test_a_relaunched_tender_shows_its_new_run(self) -> None:
        self._create_final_decision(
            AwardDecisionStatus.TENDER_RELAUNCHED,
            selected_supplier_name=None,
            selected_supplier_email=None,
        )
        self.pipeline_repository.save_run(
            _pipeline_run(
                "PIPE-NEW",
                status=SupplierPipelineRunStatus.STARTED,
                updated_at="2027-07-14T00:00:00+00:00",
            )
        )

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(summary.lifecycle_status, TenderLifecycleStatus.INTAKE_STARTED)

    def test_failed_pipeline_status(self) -> None:
        self.pipeline_repository.save_run(
            _pipeline_run("PIPE-001", status=SupplierPipelineRunStatus.FAILED)
        )

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(summary.lifecycle_status, TenderLifecycleStatus.FAILED)

    def test_multiple_pipeline_runs_use_latest_state(self) -> None:
        self.pipeline_repository.save_run(
            _pipeline_run("PIPE-OLD", updated_at="2026-07-13T00:00:00+00:00")
        )
        self.pipeline_repository.save_run(
            _pipeline_run(
                "PIPE-NEW",
                status=SupplierPipelineRunStatus.STARTED,
                updated_at="2026-07-14T00:00:00+00:00",
            )
        )

        summary = self.service.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(summary.latest_pipeline_run_id, "PIPE-NEW")
        self.assertEqual(
            summary.lifecycle_status,
            TenderLifecycleStatus.INTAKE_STARTED,
        )
        self.assertEqual(summary.pipeline_run_count, 2)

    def test_trace_contains_pipeline_events_and_snapshots(self) -> None:
        self.pipeline_repository.save_run(_pipeline_run("PIPE-001"))
        self.pipeline_repository.save_event(
            _pipeline_event("PIPE-001", 1, "pipeline_received")
        )

        trace = self.service.get_lifecycle_trace("RFP-2026-IT")

        self.assertEqual(trace.summary.tender_reference, "RFP-2026-IT")
        self.assertEqual(len(trace.pipeline_runs), 1)
        self.assertEqual(trace.pipeline_events[0]["event_type"], "pipeline_received")
        self.assertEqual(
            trace.ranking_snapshot["best_supplier"]["supplier_name"],
            "Acme Cloud",
        )

    def test_lifecycle_survives_repository_recreation(self) -> None:
        self.pipeline_repository.save_run(_pipeline_run("PIPE-001"))

        recreated = TenderLifecycleService(
            SQLiteSupplierPipelineRepository(self._database()),
            SQLiteAwardDecisionRepository(self._database()),
            ValidationService(SQLiteValidationRepository(self._database())),
        )

        summary = recreated.get_lifecycle_summary("RFP-2026-IT")

        self.assertEqual(
            summary.lifecycle_status,
            TenderLifecycleStatus.RECOMMENDATION_READY,
        )

    def test_registry_empty(self) -> None:
        result = self.registry_service.list_tenders()
        summary = self.registry_service.get_portfolio_summary()

        self.assertEqual(result.items, [])
        self.assertEqual(result.total, 0)
        self.assertEqual(summary.total_tenders, 0)

    def test_registry_multiple_tenders_pagination_and_search(self) -> None:
        self.pipeline_repository.save_run(
            _pipeline_run(
                "PIPE-IT",
                tender_reference="RFP-2026-IT",
                updated_at="2026-07-13T00:00:00+00:00",
            )
        )
        self.pipeline_repository.save_run(
            _pipeline_run(
                "PIPE-FAC",
                status=SupplierPipelineRunStatus.FAILED,
                tender_reference="RFP-2026-FAC",
                updated_at="2026-07-14T00:00:00+00:00",
            )
        )

        page = self.registry_service.list_tenders(limit=1, offset=0)
        search = self.registry_service.list_tenders(search="it")

        self.assertEqual(page.total, 2)
        self.assertEqual(page.items[0].tender_reference, "RFP-2026-FAC")
        self.assertEqual(search.total, 1)
        self.assertEqual(search.items[0].tender_reference, "RFP-2026-IT")

    def test_registry_lifecycle_status_filter(self) -> None:
        self.pipeline_repository.save_run(
            _pipeline_run(
                "PIPE-IT",
                tender_reference="RFP-2026-IT",
            )
        )
        self.pipeline_repository.save_run(
            _pipeline_run(
                "PIPE-FAC",
                status=SupplierPipelineRunStatus.FAILED,
                tender_reference="RFP-2026-FAC",
            )
        )

        result = self.registry_service.list_tenders(
            lifecycle_status=TenderLifecycleStatus.FAILED
        )

        self.assertEqual(result.total, 1)
        self.assertEqual(result.items[0].tender_reference, "RFP-2026-FAC")

    def test_registry_date_filtering(self) -> None:
        self.pipeline_repository.save_run(
            _pipeline_run(
                "PIPE-OLD",
                tender_reference="RFP-2026-OLD",
                updated_at="2026-07-12T00:00:00+00:00",
            )
        )
        self.pipeline_repository.save_run(
            _pipeline_run(
                "PIPE-NEW",
                tender_reference="RFP-2026-NEW",
                updated_at="2026-07-14T00:00:00+00:00",
            )
        )

        result = self.registry_service.list_tenders(
            start_at="2026-07-13T00:00:00+00:00",
            end_at="2026-07-15T00:00:00+00:00",
        )

        self.assertEqual(result.total, 1)
        self.assertEqual(result.items[0].tender_reference, "RFP-2026-NEW")

    def test_registry_uses_latest_lifecycle_state_per_tender(self) -> None:
        self.pipeline_repository.save_run(
            _pipeline_run(
                "PIPE-OLD",
                tender_reference="RFP-2026-IT",
                updated_at="2026-07-13T00:00:00+00:00",
            )
        )
        self.pipeline_repository.save_run(
            _pipeline_run(
                "PIPE-NEW",
                status=SupplierPipelineRunStatus.STARTED,
                tender_reference="RFP-2026-IT",
                updated_at="2026-07-14T00:00:00+00:00",
            )
        )

        result = self.registry_service.list_tenders()

        self.assertEqual(result.items[0].latest_pipeline_run_id, "PIPE-NEW")
        self.assertEqual(
            result.items[0].lifecycle_status,
            TenderLifecycleStatus.INTAKE_STARTED,
        )

    def test_portfolio_counts(self) -> None:
        self.pipeline_repository.save_run(_pipeline_run("PIPE-IT"))
        self.pipeline_repository.save_run(
            _pipeline_run(
                "PIPE-FAC",
                status=SupplierPipelineRunStatus.FAILED,
                tender_reference="RFP-2026-FAC",
            )
        )

        summary = self.registry_service.get_portfolio_summary()

        self.assertEqual(summary.total_tenders, 2)
        self.assertEqual(
            summary.counts_by_lifecycle_status["recommendation_ready"],
            1,
        )
        self.assertEqual(summary.failed_tenders, 1)
        self.assertEqual(summary.total_pipeline_runs, 2)
        self.assertEqual(summary.total_supplier_responses, 4)

    def test_registry_survives_repository_recreation(self) -> None:
        self.pipeline_repository.save_run(_pipeline_run("PIPE-001"))
        lifecycle = TenderLifecycleService(
            SQLiteSupplierPipelineRepository(self._database()),
            SQLiteAwardDecisionRepository(self._database()),
            ValidationService(SQLiteValidationRepository(self._database())),
        )
        registry = TenderRegistryService(
            SQLiteSupplierPipelineRepository(self._database()),
            lifecycle,
        )

        result = registry.list_tenders()

        self.assertEqual(result.total, 1)
        self.assertEqual(result.items[0].tender_reference, "RFP-2026-IT")

    def test_registry_without_status_uses_repository_pagination(self) -> None:
        repository = FakeTenderReferenceRepository(
            ["RFP-001", "RFP-002", "RFP-003"]
        )
        lifecycle = FakeTenderLifecycleService()
        registry = TenderRegistryService(repository, lifecycle)

        result = registry.list_tenders(limit=1, offset=1)

        self.assertEqual(result.total, 3)
        self.assertEqual([item.tender_reference for item in result.items], ["RFP-002"])
        self.assertEqual(
            repository.calls[-1],
            ("list", None, None, 1, 1, None),
        )
        self.assertEqual(lifecycle.resolved_references, ["RFP-002"])

    def test_registry_status_filter_preserves_total_after_filtering(self) -> None:
        repository = FakeTenderReferenceRepository(
            ["RFP-001", "RFP-002", "RFP-003"]
        )
        lifecycle = FakeTenderLifecycleService(
            failed_references={"RFP-002", "RFP-003"}
        )
        registry = TenderRegistryService(repository, lifecycle)

        result = registry.list_tenders(
            lifecycle_status=TenderLifecycleStatus.FAILED,
            limit=1,
            offset=0,
        )

        self.assertEqual(result.total, 2)
        self.assertEqual(len(result.items), 1)
        self.assertEqual(result.items[0].tender_reference, "RFP-002")
        self.assertEqual(
            repository.calls[-1],
            ("list", None, None, 3, 0, None),
        )
        self.assertEqual(
            lifecycle.resolved_references,
            ["RFP-001", "RFP-002", "RFP-003"],
        )

    def test_registry_search_pagination_is_database_backed(self) -> None:
        repository = FakeTenderReferenceRepository(
            ["RFP-IT-001", "RFP-IT-002", "RFP-FAC-001"]
        )
        registry = TenderRegistryService(repository, FakeTenderLifecycleService())

        result = registry.list_tenders(search="it", limit=1, offset=1)

        self.assertEqual(result.total, 2)
        self.assertEqual(result.items[0].tender_reference, "RFP-IT-002")
        self.assertEqual(
            repository.calls[-1],
            ("list", None, None, 1, 1, "it"),
        )

    def test_registry_date_range_pagination_is_database_backed(self) -> None:
        repository = FakeTenderReferenceRepository(["RFP-001", "RFP-002"])
        registry = TenderRegistryService(repository, FakeTenderLifecycleService())

        registry.list_tenders(
            start_at="2026-07-01T00:00:00+00:00",
            end_at="2026-07-31T00:00:00+00:00",
            limit=1,
            offset=0,
        )

        self.assertEqual(
            repository.calls[-1],
            (
                "list",
                "2026-07-01T00:00:00+00:00",
                "2026-07-31T00:00:00+00:00",
                1,
                0,
                None,
            ),
        )

    def test_action_queue_empty(self) -> None:
        queue = TenderActionQueueService(
            TenderRegistryService(
                FakeTenderReferenceRepository([]),
                FakeTenderLifecycleService(),
            )
        )

        result = queue.list_actions()
        summary = queue.get_summary()

        self.assertEqual(result.actions, [])
        self.assertEqual(result.total, 0)
        self.assertEqual(summary.total_actions, 0)

    def test_action_queue_generates_status_actions(self) -> None:
        queue = _fake_action_queue(
            {
                "RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION,
                "RFP-CHANGES": TenderLifecycleStatus.CHANGES_REQUESTED,
                "RFP-APPROVED": TenderLifecycleStatus.APPROVED_FOR_DECISION,
                "RFP-FAILED": TenderLifecycleStatus.FAILED,
                "RFP-STARTED": TenderLifecycleStatus.INTAKE_STARTED,
            }
        )

        actions = queue.list_actions(limit=10).actions
        by_reference = {action.tender_reference: action for action in actions}

        self.assertEqual(
            by_reference["RFP-PENDING"].action_type,
            TenderActionType.REVIEW_VALIDATION,
        )
        self.assertEqual(
            by_reference["RFP-CHANGES"].action_type,
            TenderActionType.REVIEW_REQUESTED_CHANGES,
        )
        self.assertEqual(
            by_reference["RFP-APPROVED"].action_type,
            TenderActionType.RECORD_FINAL_DECISION,
        )
        self.assertEqual(
            by_reference["RFP-FAILED"].action_type,
            TenderActionType.INVESTIGATE_FAILED_PIPELINE,
        )
        self.assertEqual(
            by_reference["RFP-STARTED"].action_type,
            TenderActionType.RESUME_STARTED_PIPELINE,
        )
        self.assertEqual(by_reference["RFP-APPROVED"].priority, TenderActionPriority.CRITICAL)
        self.assertEqual(by_reference["RFP-STARTED"].priority, TenderActionPriority.MEDIUM)

    def test_action_queue_warning_action_and_no_duplicate_warning(self) -> None:
        queue = _fake_action_queue(
            {"RFP-WARN": TenderLifecycleStatus.PENDING_VALIDATION},
            warnings={"RFP-WARN": ["missing_validation", "missing_decision"]},
        )

        actions = queue.list_actions().actions
        warning_actions = [
            action
            for action in actions
            if action.action_type is TenderActionType.REVIEW_WARNING
        ]

        self.assertEqual(len(actions), 2)
        self.assertEqual(len(warning_actions), 1)
        self.assertEqual(warning_actions[0].warning_count, 2)

    def test_action_queue_priority_sorting_filters_and_pagination(self) -> None:
        queue = _fake_action_queue(
            {
                "RFP-HIGH": TenderLifecycleStatus.PENDING_VALIDATION,
                "RFP-CRITICAL": TenderLifecycleStatus.FAILED,
                "RFP-MEDIUM": TenderLifecycleStatus.INTAKE_STARTED,
            },
            updated_at={
                "RFP-HIGH": "2026-07-14T00:00:00+00:00",
                "RFP-CRITICAL": "2026-07-13T00:00:00+00:00",
                "RFP-MEDIUM": "2026-07-15T00:00:00+00:00",
            },
        )

        result = queue.list_actions(limit=2, offset=0)
        high = queue.list_actions(priority=TenderActionPriority.HIGH)
        by_type = queue.list_actions(
            action_type=TenderActionType.INVESTIGATE_FAILED_PIPELINE
        )
        by_status = queue.list_actions(lifecycle_status=TenderLifecycleStatus.INTAKE_STARTED)
        search = queue.list_actions(search="medium")

        self.assertEqual(
            [action.tender_reference for action in result.actions],
            ["RFP-CRITICAL", "RFP-HIGH"],
        )
        self.assertEqual(result.total, 3)
        self.assertTrue(result.offset + len(result.actions) < result.total)
        self.assertEqual(high.actions[0].tender_reference, "RFP-HIGH")
        self.assertEqual(by_type.actions[0].tender_reference, "RFP-CRITICAL")
        self.assertEqual(by_status.actions[0].tender_reference, "RFP-MEDIUM")
        self.assertEqual(search.actions[0].tender_reference, "RFP-MEDIUM")

    def test_action_queue_timestamp_sorting_parses_iso_and_puts_invalid_last(self) -> None:
        queue = _fake_action_queue(
            {
                "RFP-NEW": TenderLifecycleStatus.PENDING_VALIDATION,
                "RFP-OLD": TenderLifecycleStatus.PENDING_VALIDATION,
                "RFP-INVALID": TenderLifecycleStatus.PENDING_VALIDATION,
                "RFP-MISSING": TenderLifecycleStatus.PENDING_VALIDATION,
            },
            updated_at={
                "RFP-OLD": "2026-07-13T00:00:00+00:00",
                "RFP-NEW": "2026-07-14T00:00:00Z",
                "RFP-INVALID": "not-a-timestamp",
                "RFP-MISSING": None,
            },
        )

        actions = queue.list_actions().actions

        self.assertEqual(
            [action.tender_reference for action in actions],
            ["RFP-NEW", "RFP-OLD", "RFP-INVALID", "RFP-MISSING"],
        )

    def test_action_queue_summary_counts(self) -> None:
        queue = _fake_action_queue(
            {
                "RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION,
                "RFP-APPROVED": TenderLifecycleStatus.APPROVED_FOR_DECISION,
                "RFP-FAILED": TenderLifecycleStatus.FAILED,
            },
            warnings={"RFP-PENDING": ["warning"]},
        )

        summary = queue.get_summary()

        self.assertEqual(summary.total_actions, 4)
        self.assertEqual(summary.critical_actions, 2)
        self.assertEqual(summary.high_priority_actions, 1)
        self.assertEqual(summary.tenders_requiring_validation, 1)
        self.assertEqual(summary.tenders_ready_for_final_decision, 1)
        self.assertEqual(summary.failed_tenders, 1)
        self.assertEqual(summary.tenders_with_warnings, 1)

    def test_action_management_sync_creates_records_and_is_idempotent(self) -> None:
        service = self._action_management_service(
            {"RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION}
        )

        first = service.sync_generated_actions()
        second = service.sync_generated_actions()

        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertEqual(first[0].action_id, second[0].action_id)
        self.assertEqual(first[0].state, TenderActionState.OPEN)
        self.assertEqual(
            [event.event_type for event in service.get_action_events(first[0].action_id)],
            ["action_created"],
        )

    def test_action_management_assignment_and_reassignment(self) -> None:
        service = self._action_management_service(
            {"RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION}
        )
        action_id = service.sync_generated_actions()[0].action_id

        assigned = service.assign_action(
            action_id,
            TenderActionAssignment(assigned_to="buyer_1"),
        )
        reassigned = service.assign_action(
            action_id,
            TenderActionAssignment(assigned_role="procurement_manager"),
        )

        self.assertEqual(assigned.assigned_to, "buyer_1")
        self.assertEqual(reassigned.assigned_to, "buyer_1")
        self.assertEqual(reassigned.assigned_role, "procurement_manager")
        with self.assertRaises(TenderActionInvalidTransitionError):
            service.assign_action(action_id, TenderActionAssignment())

    def test_action_management_acknowledgement_idempotency_and_conflict(self) -> None:
        service = self._action_management_service(
            {"RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION}
        )
        action_id = service.sync_generated_actions()[0].action_id

        acknowledged = service.acknowledge_action(
            action_id,
            acknowledged_by="buyer_1",
        )
        repeated = service.acknowledge_action(action_id, acknowledged_by="buyer_1")
        events = service.get_action_events(action_id)

        self.assertEqual(acknowledged.state, TenderActionState.ACKNOWLEDGED)
        self.assertEqual(repeated.acknowledged_by, "buyer_1")
        self.assertEqual(
            [event.event_type for event in events],
            ["action_created", "action_acknowledged"],
        )
        with self.assertRaises(TenderActionConflictError):
            service.acknowledge_action(action_id, acknowledged_by="buyer_2")

    def test_action_management_start_resolve_dismiss_reopen_transitions(self) -> None:
        service = self._action_management_service(
            {
                "RFP-START": TenderLifecycleStatus.INTAKE_STARTED,
                "RFP-DISMISS": TenderLifecycleStatus.PENDING_VALIDATION,
            }
        )
        records = service.sync_generated_actions()
        action_id = records[0].action_id
        dismiss_id = records[1].action_id

        started = service.start_action(action_id)
        resolved = service.resolve_action(action_id, resolution_note="Done.")
        reopened = service.reopen_action(action_id)
        dismissed = service.dismiss_action(dismiss_id, resolution_note="Not needed.")
        reopened_dismissed = service.reopen_action(dismiss_id)

        self.assertEqual(started.state, TenderActionState.IN_PROGRESS)
        self.assertEqual(resolved.state, TenderActionState.RESOLVED)
        self.assertEqual(resolved.resolution_note, "Done.")
        self.assertEqual(reopened.state, TenderActionState.OPEN)
        self.assertEqual(dismissed.state, TenderActionState.DISMISSED)
        self.assertEqual(reopened_dismissed.state, TenderActionState.OPEN)

    def test_action_management_invalid_transitions_and_closed_assignment(self) -> None:
        service = self._action_management_service(
            {"RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION}
        )
        action_id = service.sync_generated_actions()[0].action_id
        service.resolve_action(action_id)

        with self.assertRaises(TenderActionInvalidTransitionError):
            service.start_action(action_id)
        with self.assertRaises(TenderActionInvalidTransitionError):
            service.assign_action(
                action_id,
                TenderActionAssignment(assigned_to="buyer_1"),
            )

    def test_action_management_resolved_action_remains_resolved_after_sync(self) -> None:
        service = self._action_management_service(
            {"RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION}
        )
        action_id = service.sync_generated_actions()[0].action_id
        service.resolve_action(action_id)

        synced = service.sync_generated_actions()[0]

        self.assertEqual(synced.state, TenderActionState.RESOLVED)

    def test_action_management_sync_resolves_an_action_no_longer_needed(self) -> None:
        repository = SQLiteTenderActionRepository(self._database())
        service = TenderActionManagementService(
            _fake_action_queue({"RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION}),
            repository,
        )
        action_id = service.sync_generated_actions()[0].action_id
        service.assign_action(action_id, TenderActionAssignment(assigned_to="buyer_1"))
        replacement = TenderActionManagementService(
            _fake_action_queue({}),
            repository,
        )

        synced = replacement.sync_generated_actions()
        stored = replacement.get_action(action_id)
        events = replacement.get_action_events(action_id)

        self.assertEqual(synced, [])
        self.assertEqual(stored.assigned_to, "buyer_1")
        self.assertEqual(stored.state, TenderActionState.RESOLVED)
        self.assertIn("automatiquement", stored.resolution_note)
        self.assertEqual(
            [event.event_type for event in events],
            ["action_created", "action_assigned", "action_resolved"],
        )
        # Its reason is back: it opens again, and its delay starts over.
        reopened = service.sync_generated_actions()[0]
        self.assertEqual(reopened.state, TenderActionState.OPEN)
        self.assertEqual(
            service.get_action_events(action_id)[-1].event_type, "action_reopened"
        )

    def test_action_management_events_are_ordered(self) -> None:
        service = self._action_management_service(
            {"RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION}
        )
        action_id = service.sync_generated_actions()[0].action_id
        service.assign_action(action_id, TenderActionAssignment(assigned_to="buyer_1"))
        service.acknowledge_action(action_id, acknowledged_by="buyer_1")
        service.start_action(action_id)

        events = service.get_action_events(action_id)

        self.assertEqual(
            [event.event_type for event in events],
            [
                "action_created",
                "action_assigned",
                "action_acknowledged",
                "action_started",
            ],
        )
        self.assertEqual([event.sequence for event in events], [1, 2, 3, 4])

    def test_action_audit_service_records_management_and_reminder_events(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        audit_service = TenderActionAuditService(
            SQLiteTenderActionAuditRepository(self._database())
        )
        management = TenderActionManagementService(
            _fake_action_queue(
                {
                    "RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION,
                    "RFP-DISMISS": TenderLifecycleStatus.PENDING_VALIDATION,
                }
            ),
            action_repository,
            audit_service,
        )
        records = {
            record.tender_reference: record
            for record in management.sync_generated_actions()
        }
        action_id = records["RFP-PENDING"].action_id
        dismiss_id = records["RFP-DISMISS"].action_id
        management.assign_action(
            action_id,
            TenderActionAssignment(assigned_to="buyer_1", assigned_role="buyer"),
        )
        management.assign_action(
            action_id,
            TenderActionAssignment(assigned_role="lead_buyer"),
        )
        management.acknowledge_action(action_id, acknowledged_by="buyer_1")
        management.acknowledge_action(action_id, acknowledged_by="buyer_1")
        management.resolve_action(action_id, resolution_note="Done.")
        management.dismiss_action(dismiss_id, resolution_note="Not relevant.")

        record = action_repository.get(action_id)
        action_repository.save(
            replace(
                record,
                state=TenderActionState.OPEN,
                metadata={**record.metadata, "due_at": "2026-07-14T00:00:00+00:00"},
            )
        )
        reminder_service = TenderActionReminderService(
            action_repository,
            SQLiteTenderActionReminderRepository(self._database()),
            audit_service,
        )
        reminder_id = reminder_service.sync_reminders(
            now=_dt("2026-07-15T00:00:00+00:00")
        ).reminders[0].reminder_id
        reminder_service.acknowledge_reminder(reminder_id, acknowledged_by="buyer_1")
        reminder_service.acknowledge_reminder(reminder_id, acknowledged_by="buyer_1")
        reminder_service.dismiss_reminder(
            reminder_id,
            dismissed_by="manager_1",
            reason="Handled.",
        )

        timeline = audit_service.get_action_timeline(action_id)
        dismiss_timeline = audit_service.get_action_timeline(dismiss_id)

        self.assertEqual(
            [event.event_type for event in timeline.events],
            [
                "action_generated",
                "action_assigned",
                "action_reassigned",
                "action_acknowledged",
                "state_changed",
                "action_resolved",
                "state_changed",
                "reminder_created",
                "reminder_acknowledged",
                "reminder_dismissed",
            ],
        )
        self.assertEqual(
            [event.sequence for event in timeline.events],
            list(range(1, 11)),
        )
        self.assertEqual(timeline.events[0].performed_by, "system")
        self.assertEqual(timeline.events[4].payload["old_state"], "open")
        self.assertEqual(timeline.events[4].payload["new_state"], "acknowledged")
        self.assertEqual(
            [event.event_type for event in dismiss_timeline.events],
            ["action_generated", "action_dismissed", "state_changed"],
        )

    def test_action_audit_records_priority_and_metadata_changes_once(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        audit_service = TenderActionAuditService(
            SQLiteTenderActionAuditRepository(self._database())
        )
        queue = MutableActionQueue(
            priority=TenderActionPriority.HIGH,
            reason="Initial reason",
        )
        management = TenderActionManagementService(
            queue,
            action_repository,
            audit_service,
        )
        action_id = management.sync_generated_actions()[0].action_id
        queue.priority = TenderActionPriority.CRITICAL
        queue.reason = "Updated reason"

        management.sync_generated_actions()
        management.sync_generated_actions()

        timeline = audit_service.get_action_timeline(action_id)
        event_types = [event.event_type for event in timeline.events]
        priority_event = next(
            event for event in timeline.events if event.event_type == "priority_changed"
        )

        self.assertEqual(event_types.count("action_generated"), 1)
        self.assertEqual(event_types.count("priority_changed"), 1)
        self.assertEqual(event_types.count("metadata_updated"), 1)
        self.assertEqual(priority_event.payload["old_priority"], "high")
        self.assertEqual(priority_event.payload["new_priority"], "critical")

    def test_tender_sla_policy_selection_and_generation(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        sla_repository = SQLiteTenderSLARepository(self._database())
        service = TenderSLAService(action_repository, sla_repository)
        action = _analytics_action_record(
            "RFP-2026-IT",
            created_at="2026-07-13T00:00:00+00:00",
        )
        action_repository.save(action)

        sla = service.sync_action_sla(
            action,
            now=_dt("2026-07-13T01:00:00+00:00"),
        )
        policy = TenderSLAPolicyService().get_policy(
            priority=TenderActionPriority.HIGH,
            action_type=TenderActionType.REVIEW_VALIDATION,
        )

        self.assertEqual(policy.target_hours, 24)
        self.assertEqual(sla.status, TenderSLAStatus.HEALTHY)
        self.assertEqual(sla.sla_policy_id, "SLA_DEFAULT_HIGH")
        self.assertEqual(sla.remaining_seconds, 23 * 3600)
        self.assertEqual(sla.elapsed_seconds, 3600)

    def test_tender_sla_warning_breach_completion_and_escalation(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        audit_service = TenderActionAuditService(
            SQLiteTenderActionAuditRepository(self._database())
        )
        service = TenderSLAService(
            action_repository,
            SQLiteTenderSLARepository(self._database()),
            audit_service=audit_service,
        )
        action = _analytics_action_record(
            "RFP-2026-IT",
            due_at="2026-07-14T00:00:00+00:00",
        )
        action_repository.save(action)

        warning = service.sync_action_sla(
            action,
            now=_dt("2026-07-13T21:00:00+00:00"),
        )
        breached = service.sync_action_sla(
            action,
            now=_dt("2026-07-14T01:00:00+00:00"),
        )
        repeated = service.sync_action_sla(
            action,
            now=_dt("2026-07-14T02:00:00+00:00"),
        )
        resolved_action = replace(action, state=TenderActionState.RESOLVED)
        action_repository.save(resolved_action)
        completed = service.complete_action_sla(
            resolved_action,
            now=_dt("2026-07-14T03:00:00+00:00"),
        )
        summary = service.get_summary(now=_dt("2026-07-14T03:00:00+00:00"))
        timeline = audit_service.get_action_timeline(action.action_id)

        self.assertEqual(warning.status, TenderSLAStatus.WARNING)
        self.assertEqual(breached.status, TenderSLAStatus.BREACHED)
        self.assertEqual(breached.escalation_level, 1)
        self.assertEqual(repeated.escalation_level, 1)
        self.assertEqual(len(service.list_escalations(action.action_id)), 1)
        self.assertEqual(completed.status, TenderSLAStatus.COMPLETED)
        self.assertEqual(summary.completed, 1)
        self.assertIn(
            "sla_created",
            [event.event_type for event in timeline.events],
        )
        self.assertIn(
            "sla_breached",
            [event.event_type for event in timeline.events],
        )
        self.assertIn(
            "sla_escalated",
            [event.event_type for event in timeline.events],
        )
        self.assertIn(
            "sla_completed",
            [event.event_type for event in timeline.events],
        )

    def test_tender_sla_filtered_summary_uses_all_matching_records(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        sla_repository = SQLiteTenderSLARepository(self._database())
        action_repository.save(
            _analytics_action_record(
                "RFP-IT",
                assigned_to="buyer_1",
                assigned_role="buyer",
            )
        )
        action_repository.save(
            _analytics_action_record(
                "RFP-FAC",
                priority=TenderActionPriority.CRITICAL,
                assigned_to="buyer_2",
                assigned_role="manager",
            )
        )
        action_repository.save(
            _analytics_action_record(
                "RFP-OPS",
                priority=TenderActionPriority.MEDIUM,
                assigned_to="buyer_1",
                assigned_role="manager",
            )
        )
        sla_repository.create(
            _sla_record(
                "RFP-IT:review_validation",
                tender_reference="RFP-IT",
                priority=TenderActionPriority.HIGH,
                status=TenderSLAStatus.HEALTHY,
            )
        )
        sla_repository.create(
            _sla_record(
                "RFP-FAC:review_validation",
                tender_reference="RFP-FAC",
                priority=TenderActionPriority.CRITICAL,
                status=TenderSLAStatus.BREACHED,
                remaining_seconds=-7200,
                escalation_level=2,
            )
        )
        sla_repository.create(
            _sla_record(
                "RFP-OPS:review_validation",
                tender_reference="RFP-OPS",
                priority=TenderActionPriority.MEDIUM,
                status=TenderSLAStatus.WARNING,
            )
        )
        service = TenderSLAService(_NoRefreshActionRepository(), sla_repository)

        by_tender = service.get_summary(tender_reference="RFP-IT")
        by_priority = service.get_summary(priority=TenderActionPriority.CRITICAL)
        by_status = service.get_summary(status=TenderSLAStatus.WARNING)
        by_assignee = service.get_summary(assigned_to="buyer_1")
        by_role = service.get_summary(assigned_role="manager")
        overdue = service.get_summary(overdue_only=True)
        warning = service.get_summary(warning_only=True)
        combined = service.get_summary(
            assigned_to="buyer_1",
            priority=TenderActionPriority.MEDIUM,
            warning_only=True,
        )
        empty = service.get_summary(tender_reference="missing")
        page, total = service.list_slas(limit=1, offset=0, refresh=False)
        unfiltered = service.get_summary()

        self.assertEqual(by_tender.total_sla_records, 1)
        self.assertEqual(by_tender.healthy, 1)
        self.assertEqual(by_priority.breached, 1)
        self.assertEqual(by_status.warning, 1)
        self.assertEqual(by_assignee.total_sla_records, 2)
        self.assertEqual(by_role.total_sla_records, 2)
        self.assertEqual(overdue.breached, 1)
        self.assertEqual(warning.warning, 1)
        self.assertEqual(combined.total_sla_records, 1)
        self.assertEqual(empty.total_sla_records, 0)
        self.assertIsNone(empty.average_remaining_hours)
        self.assertIsNone(empty.average_overdue_hours)
        self.assertEqual(empty.highest_escalation_level, 0)
        self.assertEqual(len(page), 1)
        self.assertEqual(total, 3)
        self.assertEqual(unfiltered.total_sla_records, 3)

    def test_tender_sla_escalation_backfills_due_levels(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        service = TenderSLAService(
            action_repository,
            SQLiteTenderSLARepository(self._database()),
        )
        high = _analytics_action_record(
            "RFP-HIGH",
            due_at="2026-07-14T00:00:00+00:00",
        )
        medium = _analytics_action_record(
            "RFP-MED",
            priority=TenderActionPriority.MEDIUM,
            due_at="2026-07-14T00:00:00+00:00",
        )
        low = _analytics_action_record(
            "RFP-LOW",
            priority=TenderActionPriority.LOW,
            due_at="2026-07-14T00:00:00+00:00",
        )
        for action in [high, medium, low]:
            action_repository.save(action)

        high_sla = service.sync_action_sla(
            high,
            now=_dt("2026-07-15T06:00:00+00:00"),
        )
        repeated = service.sync_action_sla(
            high,
            now=_dt("2026-07-15T06:00:00+00:00"),
        )
        medium_sla = service.sync_action_sla(
            medium,
            now=_dt("2026-07-15T13:00:00+00:00"),
        )
        low_sla = service.sync_action_sla(
            low,
            now=_dt("2026-07-20T00:00:00+00:00"),
        )

        self.assertEqual(high_sla.escalation_level, 3)
        self.assertEqual(repeated.escalation_level, 3)
        self.assertEqual(
            [
                (event.previous_level, event.new_level)
                for event in service.list_escalations(high.action_id)
            ],
            [(0, 1), (1, 2), (2, 3)],
        )
        self.assertEqual(medium_sla.escalation_level, 2)
        self.assertEqual(low_sla.escalation_level, 1)

    def test_tender_sla_recalculation_preserves_breach_and_completion_timestamps(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        service = TenderSLAService(
            action_repository,
            SQLiteTenderSLARepository(self._database()),
        )
        action = _analytics_action_record(
            "RFP-RECALC",
            due_at="2026-07-14T00:00:00+00:00",
        )
        action_repository.save(action)
        breached = service.sync_action_sla(
            action,
            now=_dt("2026-07-14T01:00:00+00:00"),
        )
        later_due = replace(
            action,
            priority=TenderActionPriority.CRITICAL,
            metadata={"reason": "test", "due_at": "2026-07-20T00:00:00+00:00"},
        )
        action_repository.save(later_due)
        refreshed = service.sync_action_sla(
            later_due,
            now=_dt("2026-07-15T00:00:00+00:00"),
        )
        resolved = replace(later_due, state=TenderActionState.RESOLVED)
        action_repository.save(resolved)
        completed = service.complete_action_sla(
            resolved,
            now=_dt("2026-07-15T01:00:00+00:00"),
        )
        repeated = service.complete_action_sla(
            resolved,
            now=_dt("2026-07-16T01:00:00+00:00"),
        )

        self.assertEqual(refreshed.status, TenderSLAStatus.HEALTHY)
        self.assertEqual(refreshed.breached_at, breached.breached_at)
        self.assertEqual(refreshed.escalation_level, breached.escalation_level)
        self.assertEqual(refreshed.created_at, breached.created_at)
        self.assertEqual(completed.status, TenderSLAStatus.COMPLETED)
        self.assertEqual(repeated.completed_at, completed.completed_at)

    def test_tender_sla_replaces_invalid_due_date_with_valid_due_date(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        service = TenderSLAService(
            action_repository,
            SQLiteTenderSLARepository(self._database()),
        )
        action = _analytics_action_record(
            "RFP-DUE",
            created_at="2026-07-13T00:00:00+00:00",
            due_at="not-a-date",
        )
        action_repository.save(action)
        policy_due = service.sync_action_sla(
            action,
            now=_dt("2026-07-13T01:00:00+00:00"),
        )
        valid_due_action = replace(
            action,
            metadata={"reason": "test", "due_at": "2026-07-20T00:00:00+00:00"},
        )
        action_repository.save(valid_due_action)

        explicit_due = service.sync_action_sla(
            valid_due_action,
            now=_dt("2026-07-13T02:00:00+00:00"),
        )

        self.assertEqual(policy_due.due_at, "2026-07-14T00:00:00+00:00")
        self.assertEqual(explicit_due.due_at, "2026-07-20T00:00:00+00:00")
        self.assertEqual(explicit_due.created_at, policy_due.created_at)

    def test_tender_sla_completion_audit_once_when_record_missing(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        audit_service = TenderActionAuditService(
            SQLiteTenderActionAuditRepository(self._database())
        )
        service = TenderSLAService(
            action_repository,
            SQLiteTenderSLARepository(self._database()),
            audit_service=audit_service,
        )
        action = _analytics_action_record(
            "RFP-COMPLETE",
            state=TenderActionState.RESOLVED,
            due_at="2026-07-14T00:00:00+00:00",
        )
        action_repository.save(action)

        service.complete_action_sla(action, now=_dt("2026-07-15T00:00:00+00:00"))
        service.complete_action_sla(action, now=_dt("2026-07-16T00:00:00+00:00"))
        timeline = audit_service.get_action_timeline(action.action_id)

        self.assertEqual(
            [event.event_type for event in timeline.events].count("sla_completed"),
            1,
        )

    def test_action_management_creates_and_completes_sla(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        sla_service = TenderSLAService(
            action_repository,
            SQLiteTenderSLARepository(self._database()),
        )
        management = TenderActionManagementService(
            _fake_action_queue({"RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION}),
            action_repository,
            sla_service=sla_service,
        )

        action = management.sync_generated_actions()[0]
        resolved = management.resolve_action(action.action_id, resolution_note="Done.")
        sla = sla_service.get_sla(action.action_id, refresh=False)

        self.assertEqual(sla.action_id, action.action_id)
        self.assertEqual(resolved.state, TenderActionState.RESOLVED)
        self.assertEqual(sla.status, TenderSLAStatus.COMPLETED)

    def test_action_dashboard_empty_repository(self) -> None:
        dashboard = TenderActionDashboardService(
            SQLiteTenderActionRepository(self._database())
        ).get_dashboard(now=_dt("2026-07-15T00:00:00+00:00"))

        self.assertEqual(dashboard.total_managed_actions, 0)
        self.assertEqual(dashboard.open_actions, 0)
        self.assertEqual(dashboard.overdue_actions, 0)
        self.assertEqual(dashboard.actions_by_priority["critical"], 0)
        self.assertEqual(dashboard.actions_by_category["review_validation"], 0)
        self.assertEqual(dashboard.upcoming_due_actions, [])

    def test_action_dashboard_aggregates_managed_actions(self) -> None:
        repository = SQLiteTenderActionRepository(self._database())
        service = TenderActionManagementService(
            _fake_action_queue(
                {
                    "RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION,
                    "RFP-APPROVED": TenderLifecycleStatus.APPROVED_FOR_DECISION,
                    "RFP-FAILED": TenderLifecycleStatus.FAILED,
                    "RFP-STARTED": TenderLifecycleStatus.INTAKE_STARTED,
                }
            ),
            repository,
        )
        records = {record.tender_reference: record for record in service.sync_generated_actions()}
        repository.save(
            replace(
                records["RFP-PENDING"],
                assigned_to="buyer_1",
                assigned_role="buyer",
                metadata={**records["RFP-PENDING"].metadata, "due_at": "2026-07-14T00:00:00+00:00"},
            )
        )
        repository.save(
            replace(
                records["RFP-APPROVED"],
                state=TenderActionState.ACKNOWLEDGED,
                assigned_role="manager",
                metadata={**records["RFP-APPROVED"].metadata, "due_at": "2026-07-16T00:00:00+00:00"},
            )
        )
        repository.save(
            replace(
                records["RFP-FAILED"],
                state=TenderActionState.RESOLVED,
                metadata={**records["RFP-FAILED"].metadata, "due_at": "2026-07-13T00:00:00+00:00"},
            )
        )

        dashboard = TenderActionDashboardService(repository).get_dashboard(
            now=_dt("2026-07-15T00:00:00+00:00")
        )
        serialized = tender_action_dashboard_to_dict(dashboard)

        self.assertEqual(dashboard.total_managed_actions, 4)
        self.assertEqual(dashboard.open_actions, 2)
        self.assertEqual(dashboard.acknowledged_actions, 1)
        self.assertEqual(dashboard.completed_actions, 1)
        self.assertEqual(dashboard.overdue_actions, 1)
        self.assertEqual(dashboard.actions_by_priority["critical"], 2)
        self.assertEqual(dashboard.actions_by_assignee["buyer_1"], 1)
        self.assertEqual(dashboard.actions_by_assignee["unassigned"], 3)
        self.assertEqual(dashboard.actions_by_role["buyer"], 1)
        self.assertEqual(dashboard.actions_by_tender["RFP-PENDING"], 1)
        self.assertEqual(len(dashboard.upcoming_due_actions), 1)
        self.assertEqual(
            dashboard.upcoming_due_actions[0].tender_reference,
            "RFP-APPROVED",
        )
        self.assertEqual(serialized["upcoming_due_actions"][0]["state"], "acknowledged")

    def test_action_dashboard_excludes_completed_actions_from_overdue(self) -> None:
        repository = SQLiteTenderActionRepository(self._database())
        service = TenderActionManagementService(
            _fake_action_queue({"RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION}),
            repository,
        )
        record = service.sync_generated_actions()[0]
        repository.save(
            replace(
                record,
                state=TenderActionState.RESOLVED,
                metadata={**record.metadata, "due_at": "2026-07-14T00:00:00+00:00"},
            )
        )

        dashboard = TenderActionDashboardService(repository).get_dashboard(
            now=_dt("2026-07-15T00:00:00+00:00")
        )

        self.assertEqual(dashboard.completed_actions, 1)
        self.assertEqual(dashboard.overdue_actions, 0)
        self.assertEqual(dashboard.upcoming_due_actions, [])

    def test_action_report_empty_repository(self) -> None:
        report = TenderActionReportService(
            TenderActionDashboardService(SQLiteTenderActionRepository(self._database()))
        ).generate_report(generated_at=_dt("2026-07-15T00:00:00+00:00"))

        self.assertEqual(report.generated_at, "2026-07-15T00:00:00+00:00")
        self.assertEqual(report.dashboard_summary["total_managed_actions"], 0)
        self.assertEqual(report.priority_summary["critical"], 0)
        self.assertEqual(report.upcoming_due_actions, [])

    def test_action_report_json_and_csv_exports(self) -> None:
        repository = SQLiteTenderActionRepository(self._database())
        service = TenderActionManagementService(
            _fake_action_queue(
                {
                    "RFP-A": TenderLifecycleStatus.PENDING_VALIDATION,
                    "RFP-B": TenderLifecycleStatus.APPROVED_FOR_DECISION,
                    "RFP-C": TenderLifecycleStatus.FAILED,
                }
            ),
            repository,
        )
        records = {record.tender_reference: record for record in service.sync_generated_actions()}
        repository.save(
            replace(
                records["RFP-A"],
                assigned_to="z_buyer",
                assigned_role="buyer",
                metadata={**records["RFP-A"].metadata, "due_at": "2000-01-01T00:00:00+00:00"},
            )
        )
        repository.save(
            replace(
                records["RFP-B"],
                assigned_to="a_buyer",
                assigned_role="manager",
                metadata={**records["RFP-B"].metadata, "due_at": "2099-01-01T00:00:00+00:00"},
            )
        )
        dashboard_service = TenderActionDashboardService(repository)
        report_service = TenderActionReportService(dashboard_service)

        report = report_service.generate_report(
            generated_at=_dt("2026-07-15T00:00:00+00:00")
        )
        exported = tender_action_operational_report_to_dict(report)
        csv_text = tender_action_operational_report_to_csv(report)
        dashboard = dashboard_service.get_dashboard()

        self.assertEqual(
            exported["dashboard_summary"]["total_managed_actions"],
            dashboard.total_managed_actions,
        )
        self.assertEqual(exported["overdue_summary"]["overdue_actions"], 1)
        self.assertEqual(list(exported["assignee_summary"]), ["a_buyer", "unassigned", "z_buyer"])
        self.assertIn("section,key,value,action_id,tender_reference", csv_text)
        self.assertIn("dashboard_summary,total_managed_actions,3", csv_text)
        self.assertIn("upcoming_due_actions,1,,RFP-B:record_final_decision", csv_text)
        self.assertEqual(repository.count(), 3)

    def test_action_reminder_sync_empty_repository(self) -> None:
        service = TenderActionReminderService(
            SQLiteTenderActionRepository(self._database()),
            SQLiteTenderActionReminderRepository(self._database()),
        )

        result = service.sync_reminders(now=_dt("2026-07-15T00:00:00+00:00"))

        self.assertEqual(result.created, 0)
        self.assertEqual(result.reminders, [])

    def test_action_reminder_generates_upcoming_and_overdue(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        management = TenderActionManagementService(
            _fake_action_queue(
                {
                    "RFP-UPCOMING": TenderLifecycleStatus.PENDING_VALIDATION,
                    "RFP-OVERDUE": TenderLifecycleStatus.APPROVED_FOR_DECISION,
                    "RFP-FUTURE": TenderLifecycleStatus.INTAKE_STARTED,
                }
            ),
            action_repository,
        )
        records = {record.tender_reference: record for record in management.sync_generated_actions()}
        action_repository.save(
            replace(
                records["RFP-UPCOMING"],
                assigned_to="buyer_1",
                assigned_role="buyer",
                metadata={**records["RFP-UPCOMING"].metadata, "due_at": "2026-07-15T12:00:00+00:00"},
            )
        )
        action_repository.save(
            replace(
                records["RFP-OVERDUE"],
                metadata={**records["RFP-OVERDUE"].metadata, "due_at": "2026-07-14T00:00:00+00:00"},
            )
        )
        action_repository.save(
            replace(
                records["RFP-FUTURE"],
                metadata={**records["RFP-FUTURE"].metadata, "due_at": "2026-07-20T00:00:00+00:00"},
            )
        )
        service = TenderActionReminderService(
            action_repository,
            SQLiteTenderActionReminderRepository(self._database()),
        )

        result = service.sync_reminders(
            now=_dt("2026-07-15T00:00:00+00:00"),
            upcoming_window_hours=24,
        )
        by_tender = {reminder.tender_reference: reminder for reminder in result.reminders}

        self.assertEqual(result.created, 2)
        self.assertEqual(by_tender["RFP-UPCOMING"].reminder_type, TenderActionReminderType.UPCOMING_DUE)
        self.assertEqual(by_tender["RFP-OVERDUE"].reminder_type, TenderActionReminderType.OVERDUE)
        self.assertEqual(by_tender["RFP-OVERDUE"].priority, TenderActionPriority.CRITICAL)
        self.assertIn("overdue by", by_tender["RFP-OVERDUE"].message)
        self.assertIn("due in", by_tender["RFP-UPCOMING"].message)
        self.assertNotIn("RFP-FUTURE", by_tender)

    def test_action_reminder_excludes_resolved_and_dismissed_actions(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        management = TenderActionManagementService(
            _fake_action_queue(
                {
                    "RFP-RESOLVED": TenderLifecycleStatus.PENDING_VALIDATION,
                    "RFP-DISMISSED": TenderLifecycleStatus.APPROVED_FOR_DECISION,
                }
            ),
            action_repository,
        )
        records = {record.tender_reference: record for record in management.sync_generated_actions()}
        action_repository.save(
            replace(
                records["RFP-RESOLVED"],
                state=TenderActionState.RESOLVED,
                metadata={**records["RFP-RESOLVED"].metadata, "due_at": "2026-07-14T00:00:00+00:00"},
            )
        )
        action_repository.save(
            replace(
                records["RFP-DISMISSED"],
                state=TenderActionState.DISMISSED,
                metadata={**records["RFP-DISMISSED"].metadata, "due_at": "2026-07-14T00:00:00+00:00"},
            )
        )

        result = TenderActionReminderService(
            action_repository,
            SQLiteTenderActionReminderRepository(self._database()),
        ).sync_reminders(now=_dt("2026-07-15T00:00:00+00:00"))

        self.assertEqual(result.created, 0)
        self.assertEqual(result.reminders, [])

    def test_action_reminder_idempotency_and_acknowledgement(self) -> None:
        service = self._action_reminder_service_with_due_action()
        first = service.sync_reminders(now=_dt("2026-07-15T00:00:00+00:00"))
        second = service.sync_reminders(now=_dt("2026-07-15T00:00:00+00:00"))
        reminder_id = first.reminders[0].reminder_id

        acknowledged = service.acknowledge_reminder(
            reminder_id,
            acknowledged_by="buyer_1",
        )
        repeated_ack = service.acknowledge_reminder(
            reminder_id,
            acknowledged_by="buyer_1",
        )
        after_ack_sync = service.sync_reminders(now=_dt("2026-07-15T00:00:00+00:00"))
        events = service.list_reminder_events(reminder_id)

        self.assertEqual(first.created, 1)
        self.assertEqual(second.created, 0)
        self.assertEqual(second.unchanged, 1)
        self.assertEqual(acknowledged.state, TenderActionReminderState.ACKNOWLEDGED)
        self.assertEqual(repeated_ack.acknowledged_by, "buyer_1")
        self.assertEqual(after_ack_sync.reminders[0].state, TenderActionReminderState.ACKNOWLEDGED)
        self.assertEqual(
            [event.event_type for event in events],
            ["reminder_created", "reminder_acknowledged"],
        )
        with self.assertRaises(TenderActionReminderConflictError):
            service.acknowledge_reminder(reminder_id, acknowledged_by="buyer_2")

    def test_action_reminder_dismissal_persists_after_sync_and_recreation(self) -> None:
        service = self._action_reminder_service_with_due_action()
        reminder_id = service.sync_reminders(
            now=_dt("2026-07-15T00:00:00+00:00")
        ).reminders[0].reminder_id

        dismissed = service.dismiss_reminder(
            reminder_id,
            dismissed_by="manager_1",
            reason="Handled offline.",
        )
        after_sync = service.sync_reminders(now=_dt("2026-07-15T00:00:00+00:00"))
        recreated = TenderActionReminderService(
            SQLiteTenderActionRepository(self._database()),
            SQLiteTenderActionReminderRepository(self._database()),
        )

        self.assertEqual(dismissed.state, TenderActionReminderState.DISMISSED)
        self.assertEqual(dismissed.dismissal_reason, "Handled offline.")
        self.assertEqual(after_sync.reminders[0].state, TenderActionReminderState.DISMISSED)
        self.assertEqual(
            [event.event_type for event in recreated.list_reminder_events(reminder_id)],
            ["reminder_created", "reminder_dismissed"],
        )
        with self.assertRaises(TenderActionReminderInvalidOperationError):
            service.acknowledge_reminder(reminder_id, acknowledged_by="buyer_1")

    def test_action_analytics_empty_repository(self) -> None:
        result = TenderActionAnalyticsService(
            SQLiteTenderActionRepository(self._database()),
            SQLiteTenderActionReminderRepository(self._database()),
        ).get_analytics(now=_dt("2026-07-15T00:00:00+00:00"))
        payload = tender_action_analytics_result_to_dict(result)

        self.assertEqual(result.summary.total_actions, 0)
        self.assertEqual(result.summary.resolution_rate, 0.0)
        self.assertEqual(result.summary.overdue_rate, 0.0)
        self.assertIsNone(result.summary.average_resolution_time_hours)
        self.assertEqual(payload["by_state"], [])

    def test_action_analytics_summary_breakdowns_and_reminders(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        reminder_repository = SQLiteTenderActionReminderRepository(self._database())
        self._seed_analytics_actions(action_repository)
        reminder_service = TenderActionReminderService(action_repository, reminder_repository)
        reminders = reminder_service.sync_reminders(
            now=_dt("2026-07-15T00:00:00+00:00"),
            upcoming_window_hours=24,
        ).reminders
        reminder_service.acknowledge_reminder(
            reminders[0].reminder_id,
            acknowledged_by="buyer_1",
        )
        reminder_service.dismiss_reminder(
            reminders[1].reminder_id,
            dismissed_by="manager_1",
            reason="Handled.",
        )

        result = TenderActionAnalyticsService(
            action_repository,
            reminder_repository,
        ).get_analytics(now=_dt("2026-07-15T00:00:00+00:00"))

        self.assertEqual(result.summary.total_actions, 5)
        self.assertEqual(result.summary.open_actions, 2)
        self.assertEqual(result.summary.in_progress_actions, 1)
        self.assertEqual(result.summary.resolved_actions, 1)
        self.assertEqual(result.summary.dismissed_actions, 1)
        self.assertEqual(result.summary.overdue_actions, 1)
        self.assertEqual(result.summary.upcoming_due_actions, 1)
        self.assertEqual(result.summary.actions_without_due_date, 1)
        self.assertEqual(result.summary.acknowledged_reminders, 1)
        self.assertEqual(result.summary.dismissed_reminders, 1)
        self.assertEqual(result.summary.resolution_rate, 20.0)
        self.assertEqual(result.summary.overdue_rate, 33.33)
        self.assertEqual(result.summary.average_resolution_time_hours, 48.0)
        self.assertEqual(result.by_state[0].key, "open")
        self.assertEqual(result.by_priority[0].key, "high")
        self.assertEqual(result.by_action_type[0].key, "review_validation")
        self.assertEqual(result.by_assignee[0].key, "unassigned")
        self.assertEqual(result.by_role[0].key, "unassigned")

    def test_action_analytics_reminder_counts_respect_action_filters(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        reminder_repository = SQLiteTenderActionReminderRepository(self._database())
        self._seed_analytics_actions(action_repository)
        reminder_service = TenderActionReminderService(action_repository, reminder_repository)
        reminders = reminder_service.sync_reminders(
            now=_dt("2026-07-15T00:00:00+00:00"),
            upcoming_window_hours=24,
        ).reminders
        for reminder in reminders:
            if reminder.tender_reference == "RFP-OPEN-OVERDUE":
                reminder_service.acknowledge_reminder(
                    reminder.reminder_id,
                    acknowledged_by="buyer_1",
                )
            if reminder.tender_reference == "RFP-IN-PROGRESS":
                reminder_service.dismiss_reminder(
                    reminder.reminder_id,
                    dismissed_by="manager_1",
                    reason="Handled.",
                )
        service = TenderActionAnalyticsService(action_repository, reminder_repository)

        by_tender = service.get_analytics(
            tender_reference="RFP-OPEN-OVERDUE",
            now=_dt("2026-07-15T00:00:00+00:00"),
        )
        by_assignee = service.get_analytics(
            assigned_to="buyer_1",
            now=_dt("2026-07-15T00:00:00+00:00"),
        )
        by_state = service.get_analytics(
            state=TenderActionState.IN_PROGRESS,
            now=_dt("2026-07-15T00:00:00+00:00"),
        )
        empty = service.get_analytics(
            tender_reference="RFP-MISSING",
            now=_dt("2026-07-15T00:00:00+00:00"),
        )
        unfiltered = service.get_analytics(now=_dt("2026-07-15T00:00:00+00:00"))

        self.assertEqual(by_tender.summary.acknowledged_reminders, 1)
        self.assertEqual(by_tender.summary.dismissed_reminders, 0)
        self.assertEqual(by_assignee.summary.acknowledged_reminders, 1)
        self.assertEqual(by_assignee.summary.dismissed_reminders, 1)
        self.assertEqual(by_state.summary.acknowledged_reminders, 0)
        self.assertEqual(by_state.summary.dismissed_reminders, 1)
        self.assertEqual(empty.summary.active_reminders, 0)
        self.assertEqual(empty.summary.acknowledged_reminders, 0)
        self.assertEqual(empty.summary.dismissed_reminders, 0)
        self.assertEqual(unfiltered.summary.acknowledged_reminders, 1)
        self.assertEqual(unfiltered.summary.dismissed_reminders, 1)

    def test_action_analytics_reminder_counts_with_filter_combinations(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        reminder_repository = SQLiteTenderActionReminderRepository(self._database())
        self._seed_analytics_actions(action_repository)
        reminder_service = TenderActionReminderService(action_repository, reminder_repository)
        for reminder in reminder_service.sync_reminders(
            now=_dt("2026-07-15T00:00:00+00:00"),
            upcoming_window_hours=24,
        ).reminders:
            if reminder.tender_reference == "RFP-IN-PROGRESS":
                reminder_service.dismiss_reminder(
                    reminder.reminder_id,
                    dismissed_by="manager_1",
                )

        result = TenderActionAnalyticsService(
            action_repository,
            reminder_repository,
        ).get_analytics(
            state=TenderActionState.IN_PROGRESS,
            assigned_to="buyer_1",
            assigned_role="buyer",
            created_from=_dt("2026-07-11T00:00:00+00:00"),
            created_to=_dt("2026-07-11T23:59:59+00:00"),
            now=_dt("2026-07-15T00:00:00+00:00"),
        )

        self.assertEqual(result.summary.total_actions, 1)
        self.assertEqual(result.summary.dismissed_reminders, 1)
        self.assertEqual(result.summary.active_reminders, 0)

    def test_action_analytics_filters_and_utc_normalization(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        self._seed_analytics_actions(action_repository)
        service = TenderActionAnalyticsService(
            action_repository,
            SQLiteTenderActionReminderRepository(self._database()),
        )

        result = service.get_analytics(
            assigned_to="buyer_1",
            created_from=_dt("2026-07-10T23:00:00-01:00"),
            created_to=_dt("2026-07-11T01:00:00+01:00"),
            now=_dt("2026-07-15T00:00:00+00:00"),
        )

        self.assertEqual(result.summary.total_actions, 1)
        self.assertEqual(result.by_assignee[0].key, "buyer_1")
        with self.assertRaises(TenderActionAnalyticsError):
            service.get_analytics(
                created_from=_dt("2026-07-16T00:00:00+00:00"),
                created_to=_dt("2026-07-15T00:00:00+00:00"),
            )

    def test_action_analytics_trends_and_validation(self) -> None:
        action_repository = SQLiteTenderActionRepository(self._database())
        self._seed_analytics_actions(action_repository)
        service = TenderActionAnalyticsService(
            action_repository,
            SQLiteTenderActionReminderRepository(self._database()),
        )

        trends = service.get_trends(
            start_date=_date("2026-07-10"),
            end_date=_date("2026-07-13"),
        )
        payload = tender_action_trend_result_to_dict(trends)

        self.assertEqual(len(trends.points), 4)
        self.assertEqual(trends.points[0].date, "2026-07-10")
        self.assertEqual(trends.points[0].created, 2)
        self.assertEqual(trends.points[2].resolved, 1)
        self.assertEqual(trends.points[3].created, 0)
        self.assertEqual(payload["interval"], "day")
        with self.assertRaises(TenderActionAnalyticsError):
            service.get_trends(
                start_date=_date("2026-07-15"),
                end_date=_date("2026-07-14"),
            )
        with self.assertRaises(TenderActionAnalyticsError):
            service.get_trends(
                start_date=_date("2026-07-14"),
                end_date=_date("2026-07-15"),
                interval="week",
            )

    def test_action_analytics_trend_overdue_daily_rule(self) -> None:
        repository = SQLiteTenderActionRepository(self._database())
        records = [
            _analytics_action_record(
                "RFP-SAME-DAY",
                created_at="2026-07-10T00:00:00+00:00",
                updated_at="2026-07-10T00:00:00+00:00",
                due_at="2026-07-10T08:00:00+00:00",
            ),
            _analytics_action_record(
                "RFP-NOT-CREATED",
                created_at="2026-07-11T00:00:00+00:00",
                updated_at="2026-07-11T00:00:00+00:00",
                due_at="2026-07-10T08:00:00+00:00",
            ),
            _analytics_action_record(
                "RFP-DUE-BEFORE-CREATED",
                created_at="2026-07-10T12:00:00+00:00",
                updated_at="2026-07-10T12:00:00+00:00",
                due_at="2026-07-10T08:00:00+00:00",
            ),
            _analytics_action_record(
                "RFP-CLOSED",
                state=TenderActionState.RESOLVED,
                created_at="2026-07-10T00:00:00+00:00",
                updated_at="2026-07-10T12:00:00+00:00",
                due_at="2026-07-10T08:00:00+00:00",
            ),
        ]
        for record in records:
            repository.save(record)

        trends = TenderActionAnalyticsService(
            repository,
            SQLiteTenderActionReminderRepository(self._database()),
        ).get_trends(
            start_date=_date("2026-07-09"),
            end_date=_date("2026-07-11"),
        )

        self.assertEqual(trends.points[0].overdue, 0)
        self.assertEqual(trends.points[1].overdue, 2)
        self.assertEqual(trends.points[2].overdue, 3)

    def _database(self) -> EVADatabase:
        return EVADatabase(self.database_path)

    def _action_management_service(
        self,
        statuses: dict[str, TenderLifecycleStatus],
    ) -> TenderActionManagementService:
        return TenderActionManagementService(
            _fake_action_queue(statuses),
            SQLiteTenderActionRepository(self._database()),
        )

    def _action_reminder_service_with_due_action(self) -> TenderActionReminderService:
        action_repository = SQLiteTenderActionRepository(self._database())
        management = TenderActionManagementService(
            _fake_action_queue({"RFP-PENDING": TenderLifecycleStatus.PENDING_VALIDATION}),
            action_repository,
        )
        record = management.sync_generated_actions()[0]
        action_repository.save(
            replace(
                record,
                assigned_to="buyer_1",
                assigned_role="buyer",
                metadata={**record.metadata, "due_at": "2026-07-14T00:00:00+00:00"},
            )
        )
        return TenderActionReminderService(
            action_repository,
            SQLiteTenderActionReminderRepository(self._database()),
        )

    def _seed_analytics_actions(
        self,
        repository: SQLiteTenderActionRepository,
    ) -> None:
        records = [
            _analytics_action_record(
                "RFP-OPEN-OVERDUE",
                assigned_to="buyer_1",
                assigned_role="buyer",
                created_at="2026-07-10T00:00:00+00:00",
                updated_at="2026-07-10T00:00:00+00:00",
                due_at="2026-07-14T00:00:00+00:00",
            ),
            _analytics_action_record(
                "RFP-IN-PROGRESS",
                state=TenderActionState.IN_PROGRESS,
                assigned_to="buyer_1",
                assigned_role="buyer",
                created_at="2026-07-11T00:00:00+00:00",
                updated_at="2026-07-11T00:00:00+00:00",
                due_at="2026-07-15T12:00:00+00:00",
            ),
            _analytics_action_record(
                "RFP-NO-DUE",
                created_at="2026-07-11T00:00:00+00:00",
                updated_at="2026-07-11T00:00:00+00:00",
                due_at="not-a-date",
            ),
            _analytics_action_record(
                "RFP-RESOLVED",
                state=TenderActionState.RESOLVED,
                created_at="2026-07-10T00:00:00+00:00",
                updated_at="2026-07-12T00:00:00+00:00",
                due_at="2026-07-09T00:00:00+00:00",
            ),
            _analytics_action_record(
                "RFP-DISMISSED",
                state=TenderActionState.DISMISSED,
                created_at="2026-07-12T00:00:00+00:00",
                updated_at="2026-07-12T12:00:00+00:00",
                due_at="2026-07-09T00:00:00+00:00",
            ),
        ]
        for record in records:
            repository.save(record)

    def _create_validation(
        self,
        validation_id: str,
        status: ValidationStatus,
        pipeline_run_id: str,
    ) -> None:
        self.validation_service.create_validation_record(
            _validation_request(pipeline_run_id),
            validation_id=validation_id,
        )
        if status is not ValidationStatus.PENDING:
            self.validation_service.update_validation_decision(
                validation_id,
                ValidationDecision(
                    status=status,
                    decided_by="procurement_manager",
                    comments="Human validation decision.",
                ),
            )

    def _create_final_decision(
        self,
        status: AwardDecisionStatus,
        *,
        selected_supplier_name: str | None = "Acme Cloud",
        selected_supplier_email: str | None = "sales@acme-cloud.com",
    ) -> None:
        self._create_validation("VAL-001", ValidationStatus.APPROVED, "PIPE-001")
        self.pipeline_repository.save_run(_pipeline_run("PIPE-001", validation_id="VAL-001"))
        self.decision_service.create_decision(
            SupplierAwardDecision(
                validation_id="VAL-001",
                pipeline_run_id="PIPE-001",
                selected_supplier_name=selected_supplier_name,
                selected_supplier_email=selected_supplier_email,
                tender_reference="RFP-2026-IT",
                decided_by="procurement_director",
                decision_status=status,
                comments="Final human decision.",
            )
        )


def _pipeline_run(
    pipeline_run_id: str,
    *,
    status: SupplierPipelineRunStatus = SupplierPipelineRunStatus.COMPLETED,
    tender_reference: str = "RFP-2026-IT",
    supplier_count: int = 2,
    ranking_snapshot: dict | None = None,
    validation_id: str | None = None,
    updated_at: str = "2026-07-13T00:00:00+00:00",
) -> SupplierPipelineRun:
    return SupplierPipelineRun(
        pipeline_run_id=pipeline_run_id,
        email_count=2,
        procurement_email_count=2,
        detected_submission_count=2,
        ignored_email_count=0,
        supplier_count=supplier_count,
        best_supplier_name="Acme Cloud" if supplier_count else None,
        best_supplier_email="sales@acme-cloud.com" if supplier_count else None,
        tender_reference=tender_reference,
        ranking_snapshot=(
            {"best_supplier": {"supplier_name": "Acme Cloud"}}
            if ranking_snapshot is None and supplier_count
            else ranking_snapshot
        ),
        award_recommendation_snapshot=(
            {"recommended_supplier_name": "Acme Cloud"} if supplier_count else None
        ),
        validation_requested=validation_id is not None,
        validation_id=validation_id,
        status=status,
        error_type="RuntimeError" if status is SupplierPipelineRunStatus.FAILED else None,
        error_message="failed" if status is SupplierPipelineRunStatus.FAILED else None,
        created_at=updated_at,
        updated_at=updated_at,
    )


def _pipeline_event(
    pipeline_run_id: str,
    sequence: int,
    event_type: str,
):
    from src.supplier_pipeline import SupplierPipelineEvent

    return SupplierPipelineEvent(
        event_id=f"EVT-{pipeline_run_id}-{sequence}",
        pipeline_run_id=pipeline_run_id,
        event_type=event_type,
        created_at=f"2026-07-13T00:00:0{sequence}+00:00",
        sequence=sequence,
        payload={"event_type": event_type},
    )


def _validation_request(pipeline_run_id: str) -> ValidationRequest:
    return ValidationRequest(
        target_id="supplier:Acme Cloud",
        validation_type="supplier_award_recommendation",
        eva_response={
            "ranking_result": {
                "best_supplier": {
                    "supplier_name": "Acme Cloud",
                    "supplier_email": "sales@acme-cloud.com",
                    "tender_reference": "RFP-2026-IT",
                }
            },
            "award_recommendation": {
                "recommended_supplier_name": "Acme Cloud",
                "human_validation_required": True,
            },
        },
        metadata={"pipeline_run_id": pipeline_run_id},
    )


def _fake_action_queue(
    statuses: dict[str, TenderLifecycleStatus],
    *,
    warnings: dict[str, list[str]] | None = None,
    updated_at: dict[str, str | None] | None = None,
) -> TenderActionQueueService:
    references = list(statuses)
    return TenderActionQueueService(
        TenderRegistryService(
            FakeTenderReferenceRepository(references),
            FakeTenderLifecycleService(
                statuses=statuses,
                warnings=warnings or {},
                updated_at=updated_at or {},
            ),
        )
    )


class FakeTenderReferenceRepository:
    def __init__(self, references: list[str]) -> None:
        self.references = references
        self.calls = []

    def count_distinct_tender_references(
        self,
        *,
        search: str | None = None,
        start_at: str | None = None,
        end_at: str | None = None,
    ) -> int:
        return len(self._filtered(search))

    def list_distinct_tender_references_by_date_range(
        self,
        start_at: str | None,
        end_at: str | None,
        limit: int,
        offset: int,
        *,
        search: str | None = None,
    ) -> list[str]:
        self.calls.append(("list", start_at, end_at, limit, offset, search))
        return self._filtered(search)[offset : offset + limit]

    def count_runs(self) -> int:
        return len(self.references)

    def total_supplier_responses(self) -> int:
        return len(self.references) * 2

    def _filtered(self, search: str | None) -> list[str]:
        if not search:
            return list(self.references)
        return [
            reference
            for reference in self.references
            if search.lower() in reference.lower()
        ]


class FakeTenderLifecycleService:
    def __init__(
        self,
        failed_references: set[str] | None = None,
        statuses: dict[str, TenderLifecycleStatus] | None = None,
        warnings: dict[str, list[str]] | None = None,
        updated_at: dict[str, str | None] | None = None,
    ) -> None:
        self.failed_references = failed_references or set()
        self.statuses = statuses or {}
        self.warnings = warnings or {}
        self.updated_at = updated_at or {}
        self.resolved_references = []

    def get_lifecycle_summary(self, tender_reference: str) -> TenderLifecycleSummary:
        self.resolved_references.append(tender_reference)
        status = self.statuses.get(
            tender_reference,
            (
                TenderLifecycleStatus.FAILED
                if tender_reference in self.failed_references
                else TenderLifecycleStatus.RECOMMENDATION_READY
            ),
        )
        return TenderLifecycleSummary(
            tender_reference=tender_reference,
            lifecycle_status=status,
            latest_pipeline_run_id=f"PIPE-{tender_reference}",
            pipeline_run_count=1,
            supplier_count=2,
            best_supplier_name="Acme Cloud",
            validation_id=f"VAL-{tender_reference}",
            validation_status=(
                "pending"
                if status
                in {
                    TenderLifecycleStatus.PENDING_VALIDATION,
                    TenderLifecycleStatus.CHANGES_REQUESTED,
                    TenderLifecycleStatus.APPROVED_FOR_DECISION,
                }
                else None
            ),
            final_decision_id=None,
            final_decision_status=None,
            selected_supplier_name=None,
            created_at="2026-07-13T00:00:00+00:00",
            updated_at=(
                self.updated_at[tender_reference]
                if tender_reference in self.updated_at
                else "2026-07-13T00:00:00+00:00"
            ),
            warnings=self.warnings.get(tender_reference, []),
        )


class MutableActionQueue:
    def __init__(
        self,
        *,
        priority: TenderActionPriority,
        reason: str,
    ) -> None:
        self.priority = priority
        self.reason = reason

    def list_actions(self, *, limit: int = 50, offset: int = 0):
        action = TenderActionItem(
            action_id="RFP-MUTABLE:review_validation",
            tender_reference="RFP-MUTABLE",
            action_type=TenderActionType.REVIEW_VALIDATION,
            priority=self.priority,
            lifecycle_status=TenderLifecycleStatus.PENDING_VALIDATION,
            latest_pipeline_run_id="PIPE-MUTABLE",
            validation_id="VAL-MUTABLE",
            validation_status="pending",
            final_decision_status=None,
            best_supplier_name=None,
            warning_count=0,
            reason=self.reason,
            created_at="2026-07-20T00:00:00+00:00",
            updated_at="2026-07-20T00:00:00+00:00",
        )
        actions = [action][offset : offset + limit]
        return TenderActionQueueResult(actions=actions, total=1, limit=limit, offset=offset)


class _NoRefreshActionRepository:
    def get(self, action_id: str):
        return None

    def list(self, **kwargs):
        return []


def _dt(value: str):
    from datetime import datetime

    return datetime.fromisoformat(value)


def _date(value: str):
    from datetime import date

    return date.fromisoformat(value)


def _analytics_action_record(
    tender_reference: str,
    *,
    state: TenderActionState = TenderActionState.OPEN,
    priority: TenderActionPriority = TenderActionPriority.HIGH,
    action_type: TenderActionType = TenderActionType.REVIEW_VALIDATION,
    assigned_to: str | None = None,
    assigned_role: str | None = None,
    created_at: str = "2026-07-10T00:00:00+00:00",
    updated_at: str = "2026-07-10T00:00:00+00:00",
    due_at: str | None = None,
) -> TenderActionRecord:
    metadata = {"reason": "analytics test"}
    if due_at is not None:
        metadata["due_at"] = due_at
    return TenderActionRecord(
        action_id=f"{tender_reference}:{action_type.value}",
        tender_reference=tender_reference,
        action_type=action_type,
        priority=priority,
        lifecycle_status=TenderLifecycleStatus.PENDING_VALIDATION,
        state=state,
        assigned_to=assigned_to,
        assigned_role=assigned_role,
        acknowledged_by=None,
        acknowledged_at=None,
        resolution_note="",
        created_at=created_at,
        updated_at=updated_at,
        source_pipeline_run_id=None,
        validation_id=None,
        metadata=metadata,
    )


def _sla_record(
    action_id: str,
    *,
    tender_reference: str,
    priority: TenderActionPriority,
    status: TenderSLAStatus,
    remaining_seconds: int = 3600,
    escalation_level: int = 0,
) -> "TenderActionSLA":
    from src.tender import TenderActionSLA

    return TenderActionSLA(
        action_id=action_id,
        tender_reference=tender_reference,
        priority=priority,
        action_type=TenderActionType.REVIEW_VALIDATION,
        sla_policy_id=f"SLA_DEFAULT_{priority.value.upper()}",
        created_at="2026-07-13T00:00:00+00:00",
        due_at="2026-07-14T00:00:00+00:00",
        status=status,
        breached_at=(
            "2026-07-14T01:00:00+00:00"
            if status is TenderSLAStatus.BREACHED
            else None
        ),
        completed_at=(
            "2026-07-14T01:00:00+00:00"
            if status is TenderSLAStatus.COMPLETED
            else None
        ),
        remaining_seconds=remaining_seconds,
        elapsed_seconds=3600,
        escalation_level=escalation_level,
    )


if __name__ == "__main__":
    unittest.main()
