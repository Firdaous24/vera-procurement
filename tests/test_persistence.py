import tempfile
import unittest
import sqlite3
from dataclasses import replace
from pathlib import Path

from src.decision import (
    AwardDecisionStatus,
    DuplicateAwardDecisionError,
    SupplierAwardDecision,
    SupplierAwardDecisionService,
)
from src.orchestrator import OrchestrationEvent, OrchestrationRun, OrchestrationRunStatus
from src.persistence import (
    EVADatabase,
    SQLiteAwardDecisionRepository,
    SQLiteOrchestrationRepository,
    SQLiteSupplierPipelineRepository,
    SQLiteTenderActionAuditRepository,
    SQLiteTenderActionRepository,
    SQLiteTenderActionReminderRepository,
    SQLiteTenderSLARepository,
    SQLiteValidationRepository,
)
from src.supplier_pipeline import (
    SupplierPipelineEvent,
    SupplierPipelineRun,
    SupplierPipelineRunStatus,
)
from src.tender import (
    TenderActionHistoryEvent,
    TenderActionAuditEvent,
    TenderActionPriority,
    TenderActionRecord,
    TenderActionReminderEvent,
    TenderActionReminderRecord,
    TenderActionReminderState,
    TenderActionReminderType,
    TenderActionState,
    TenderActionSLA,
    TenderActionType,
    TenderSLAEscalationEvent,
    TenderSLAService,
    TenderSLAStatus,
    TenderLifecycleStatus,
)
from src.validation import (
    ValidationDecision,
    ValidationRequest,
    ValidationService,
    ValidationStatus,
)


class PersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = str(Path(self.temp_dir.name) / "eva-test.db")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_validation_survives_service_recreation(self) -> None:
        validation_service = self._validation_service()
        validation_service.create_validation_record(
            _validation_request(),
            validation_id="VAL-001",
        )

        recreated = self._validation_service()
        record = recreated.get_validation_record("VAL-001")

        self.assertEqual(record.validation_id, "VAL-001")
        self.assertEqual(record.status, ValidationStatus.PENDING)
        self.assertEqual(record.request.target_id, "supplier:Acme Cloud")

    def test_database_health_check(self) -> None:
        database = self._database()

        self.assertTrue(database.health_check())

    def test_sqlite_connection_pragmas_are_configured(self) -> None:
        database = self._database()
        connection = database.connect()
        try:
            foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
            busy_timeout = connection.execute("PRAGMA busy_timeout").fetchone()[0]
            journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        finally:
            connection.close()

        self.assertEqual(foreign_keys, 1)
        self.assertEqual(busy_timeout, 5000)
        self.assertEqual(str(journal_mode).lower(), "wal")

    def test_decision_survives_service_recreation(self) -> None:
        validation_service = self._validation_service()
        self._create_approved_validation(validation_service, "VAL-001")
        decision_service = self._decision_service(validation_service)
        created = decision_service.create_decision(
            _decision(validation_id="VAL-001"),
            decision_id="DEC-001",
        )

        recreated = self._decision_service(self._validation_service())
        record = recreated.get_decision("DEC-001")

        self.assertEqual(record, created)
        self.assertEqual(record.selected_supplier_name, "Acme Cloud")

    def test_approved_validation_can_create_decision_after_recreation(self) -> None:
        validation_service = self._validation_service()
        self._create_approved_validation(validation_service, "VAL-001")

        recreated_validation = self._validation_service()
        recreated_decisions = self._decision_service(recreated_validation)
        record = recreated_decisions.create_decision(
            _decision(validation_id="VAL-001"),
            decision_id="DEC-001",
        )

        self.assertEqual(record.validation_snapshot["status"], "approved")
        self.assertEqual(record.validation_id, "VAL-001")

    def test_duplicate_decision_protection_survives_restart(self) -> None:
        validation_service = self._validation_service()
        self._create_approved_validation(validation_service, "VAL-001")
        first_service = self._decision_service(validation_service)
        first_service.create_decision(
            _decision(validation_id="VAL-001"),
            decision_id="DEC-001",
        )

        restarted_service = self._decision_service(self._validation_service())
        same = restarted_service.create_decision(_decision(validation_id="VAL-001"))

        self.assertEqual(same.decision_id, "DEC-001")
        with self.assertRaises(DuplicateAwardDecisionError):
            restarted_service.create_decision(
                _decision(
                    validation_id="VAL-001",
                    selected_supplier_name="Bravo IT",
                    selected_supplier_email="bid@bravo-it.com",
                )
            )

    def test_decision_pipeline_link_survives_service_recreation(self) -> None:
        validation_service = self._validation_service()
        self._create_approved_validation(
            validation_service,
            "VAL-001",
            pipeline_run_id="PIPE-001",
        )
        pipeline_repository = self._supplier_pipeline_repository()
        pipeline_repository.save_run(_supplier_pipeline_run(pipeline_run_id="PIPE-001"))
        decision_service = self._decision_service(validation_service)
        created = decision_service.create_decision(
            _decision(validation_id="VAL-001", pipeline_run_id="PIPE-001"),
            decision_id="DEC-001",
        )

        recreated = self._decision_service(self._validation_service())
        record = recreated.get_decision_by_pipeline_run_id("PIPE-001")

        self.assertEqual(record, created)
        self.assertEqual(record.pipeline_run_id, "PIPE-001")

    def test_award_decision_schema_upgrade_adds_pipeline_run_id(self) -> None:
        connection = sqlite3.connect(self.database_path)
        try:
            connection.execute(
                """
                CREATE TABLE award_decisions (
                    decision_id TEXT PRIMARY KEY,
                    validation_id TEXT NOT NULL UNIQUE,
                    decision_status TEXT NOT NULL,
                    tender_reference TEXT,
                    record_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.commit()
        finally:
            connection.close()

        database = self._database()
        upgraded = database.connect()
        try:
            columns = {
                row["name"]
                for row in upgraded.execute(
                    "PRAGMA table_info(award_decisions)"
                ).fetchall()
            }
        finally:
            upgraded.close()

        self.assertIn("pipeline_run_id", columns)

    def test_lookup_and_filtering_work_after_restart(self) -> None:
        validation_service = self._validation_service()
        self._create_approved_validation(validation_service, "VAL-001", "RFP-A")
        self._create_approved_validation(validation_service, "VAL-002", "RFP-B")
        decision_service = self._decision_service(validation_service)
        first = decision_service.create_decision(
            _decision(validation_id="VAL-001", tender_reference="ignored"),
            decision_id="DEC-001",
        )
        decision_service.create_decision(
            _decision(validation_id="VAL-002", tender_reference="ignored"),
            decision_id="DEC-002",
        )

        restarted = self._decision_service(self._validation_service())

        self.assertEqual(restarted.get_decision_by_validation_id("VAL-001"), first)
        self.assertEqual(
            restarted.get_decisions_by_tender_reference("RFP-A"),
            [first],
        )

    def test_orchestration_run_survives_repository_recreation(self) -> None:
        repository = self._orchestration_repository()
        run = _orchestration_run(run_id="RUN-001")
        repository.save_run(run)
        repository.save_event(_orchestration_event("RUN-001", 1, "request_received"))
        repository.save_event(_orchestration_event("RUN-001", 2, "run_completed"))

        recreated = self._orchestration_repository()

        self.assertEqual(recreated.get_run("RUN-001"), run)
        self.assertEqual(
            [event.event_type for event in recreated.get_events("RUN-001")],
            ["request_received", "run_completed"],
        )

    def test_orchestration_filtering_by_status_and_operation(self) -> None:
        repository = self._orchestration_repository()
        completed = _orchestration_run(
            run_id="RUN-COMPLETED",
            status=OrchestrationRunStatus.COMPLETED,
            selected_operation="supplier_comparison",
        )
        failed = _orchestration_run(
            run_id="RUN-FAILED",
            status=OrchestrationRunStatus.FAILED,
            selected_operation="recommendation_generation",
        )
        repository.save_run(completed)
        repository.save_run(failed)

        recreated = self._orchestration_repository()

        self.assertEqual(
            recreated.list_runs_by_status_paginated(
                OrchestrationRunStatus.COMPLETED,
                limit=10,
                offset=0,
            ),
            [completed],
        )
        self.assertEqual(
            recreated.list_runs_by_operation_paginated(
                "recommendation_generation",
                limit=10,
                offset=0,
            ),
            [failed],
        )

    def test_orchestration_pagination_and_counts(self) -> None:
        repository = self._orchestration_repository()
        repository.save_run(
            _orchestration_run(
                run_id="RUN-001",
                created_at="2026-07-13T00:00:01+00:00",
            )
        )
        repository.save_run(
            _orchestration_run(
                run_id="RUN-002",
                created_at="2026-07-13T00:00:02+00:00",
            )
        )
        repository.save_run(
            _orchestration_run(
                run_id="RUN-003",
                created_at="2026-07-13T00:00:03+00:00",
            )
        )

        page = repository.list_runs_paginated(limit=2, offset=1)

        self.assertEqual(repository.count_runs(), 3)
        self.assertEqual([run.run_id for run in page], ["RUN-002", "RUN-003"])

    def test_orchestration_status_operation_and_date_pagination(self) -> None:
        repository = self._orchestration_repository()
        old_completed = _orchestration_run(
            run_id="RUN-OLD-COMPLETED",
            status=OrchestrationRunStatus.COMPLETED,
            selected_operation="supplier_comparison",
            created_at="2026-01-01T00:00:00+00:00",
        )
        new_completed = _orchestration_run(
            run_id="RUN-NEW-COMPLETED",
            status=OrchestrationRunStatus.COMPLETED,
            selected_operation="supplier_comparison",
            created_at="2026-07-13T00:00:00+00:00",
        )
        failed = _orchestration_run(
            run_id="RUN-FAILED",
            status=OrchestrationRunStatus.FAILED,
            selected_operation="recommendation_generation",
            created_at="2026-07-14T00:00:00+00:00",
        )
        repository.save_run(old_completed)
        repository.save_run(new_completed)
        repository.save_run(failed)

        by_status = repository.list_runs_by_status_paginated(
            OrchestrationRunStatus.COMPLETED,
            limit=10,
            offset=0,
            start_at="2026-07-01T00:00:00+00:00",
        )
        by_operation = repository.list_runs_by_operation_paginated(
            "supplier_comparison",
            limit=10,
            offset=0,
            end_at="2026-07-13T23:59:59+00:00",
        )
        by_date = repository.list_runs_by_date_range(
            "2026-07-13T00:00:00+00:00",
            "2026-07-14T23:59:59+00:00",
            limit=10,
            offset=0,
        )

        self.assertEqual(by_status, [new_completed])
        self.assertEqual(by_operation, [old_completed, new_completed])
        self.assertEqual(by_date, [new_completed, failed])
        self.assertEqual(
            repository.count_runs(
                status=OrchestrationRunStatus.COMPLETED,
                start_at="2026-07-01T00:00:00+00:00",
            ),
            1,
        )

    def test_orchestration_cleanup_dry_run_and_real_delete(self) -> None:
        repository = self._orchestration_repository()
        old_completed = _orchestration_run(
            run_id="RUN-OLD-COMPLETED",
            status=OrchestrationRunStatus.COMPLETED,
            created_at="2026-01-01T00:00:00+00:00",
        )
        old_failed = _orchestration_run(
            run_id="RUN-OLD-FAILED",
            status=OrchestrationRunStatus.FAILED,
            created_at="2026-01-02T00:00:00+00:00",
        )
        old_started = _orchestration_run(
            run_id="RUN-OLD-STARTED",
            status=OrchestrationRunStatus.STARTED,
            created_at="2026-01-03T00:00:00+00:00",
        )
        new_completed = _orchestration_run(
            run_id="RUN-NEW-COMPLETED",
            status=OrchestrationRunStatus.COMPLETED,
            created_at="2026-07-13T00:00:00+00:00",
        )
        for run in [old_completed, old_failed, old_started, new_completed]:
            repository.save_run(run)
            repository.save_event(
                _orchestration_event(run.run_id, 1, "request_received")
            )

        preview = repository.count_runs_older_than("2026-06-01T00:00:00+00:00")

        self.assertTrue(preview.dry_run)
        self.assertEqual(preview.runs_matched, 2)
        self.assertEqual(preview.events_deleted, 2)
        self.assertEqual(repository.count_runs(), 4)

        deleted = repository.delete_runs_older_than("2026-06-01T00:00:00+00:00")
        recreated = self._orchestration_repository()

        self.assertFalse(deleted.dry_run)
        self.assertEqual(deleted.runs_deleted, 2)
        self.assertEqual(deleted.events_deleted, 2)
        self.assertIsNone(recreated.get_run("RUN-OLD-COMPLETED"))
        self.assertIsNone(recreated.get_run("RUN-OLD-FAILED"))
        self.assertIsNotNone(recreated.get_run("RUN-OLD-STARTED"))
        self.assertIsNotNone(recreated.get_run("RUN-NEW-COMPLETED"))
        self.assertEqual(recreated.get_events("RUN-OLD-COMPLETED"), [])

    def test_orchestration_cleanup_rejects_started_status(self) -> None:
        repository = self._orchestration_repository()

        with self.assertRaises(ValueError):
            repository.delete_runs_older_than(
                "2026-06-01T00:00:00+00:00",
                [OrchestrationRunStatus.STARTED],
            )

    def test_supplier_pipeline_run_survives_repository_recreation(self) -> None:
        repository = self._supplier_pipeline_repository()
        run = _supplier_pipeline_run(pipeline_run_id="PIPE-001")
        repository.save_run(run)
        repository.save_event(
            _supplier_pipeline_event("PIPE-001", 1, "pipeline_received")
        )
        repository.save_event(
            _supplier_pipeline_event("PIPE-001", 2, "pipeline_completed")
        )

        recreated = self._supplier_pipeline_repository()

        self.assertEqual(recreated.get_run("PIPE-001"), run)
        self.assertEqual(
            [event.event_type for event in recreated.get_events("PIPE-001")],
            ["pipeline_received", "pipeline_completed"],
        )

    def test_supplier_pipeline_pagination_and_filters(self) -> None:
        repository = self._supplier_pipeline_repository()
        completed = _supplier_pipeline_run(
            pipeline_run_id="PIPE-COMPLETED",
            status=SupplierPipelineRunStatus.COMPLETED,
            tender_reference="RFP-2026-IT",
            created_at="2026-07-13T00:00:01+00:00",
        )
        failed = _supplier_pipeline_run(
            pipeline_run_id="PIPE-FAILED",
            status=SupplierPipelineRunStatus.FAILED,
            tender_reference="RFP-2026-FAC",
            created_at="2026-07-13T00:00:02+00:00",
        )
        second_it = _supplier_pipeline_run(
            pipeline_run_id="PIPE-IT-2",
            status=SupplierPipelineRunStatus.COMPLETED,
            tender_reference="RFP-2026-IT",
            created_at="2026-07-13T00:00:03+00:00",
        )
        repository.save_run(completed)
        repository.save_run(failed)
        repository.save_run(second_it)

        page = repository.list_runs_paginated(limit=2, offset=1)
        by_status = repository.list_runs_by_status_paginated(
            SupplierPipelineRunStatus.COMPLETED,
            limit=10,
            offset=0,
        )
        by_tender = repository.list_runs_by_tender_reference_paginated(
            "RFP-2026-IT",
            limit=10,
            offset=0,
        )

        self.assertEqual(repository.count_runs(), 3)
        self.assertEqual(
            [run.pipeline_run_id for run in page],
            ["PIPE-FAILED", "PIPE-IT-2"],
        )
        self.assertEqual(by_status, [completed, second_it])
        self.assertEqual(by_tender, [completed, second_it])
        self.assertEqual(
            repository.count_runs(tender_reference="RFP-2026-IT"),
            2,
        )

    def test_supplier_pipeline_tender_latest_helpers(self) -> None:
        repository = self._supplier_pipeline_repository()
        repository.save_run(
            _supplier_pipeline_run(
                pipeline_run_id="PIPE-OLD",
                tender_reference="RFP-2026-IT",
                created_at="2026-07-13T00:00:01+00:00",
            )
        )
        repository.save_run(
            _supplier_pipeline_run(
                pipeline_run_id="PIPE-NEW",
                tender_reference="RFP-2026-IT",
                created_at="2026-07-14T00:00:01+00:00",
            )
        )
        repository.save_run(
            _supplier_pipeline_run(
                pipeline_run_id="PIPE-OTHER",
                tender_reference="RFP-2026-FAC",
                created_at="2026-07-15T00:00:01+00:00",
            )
        )

        recreated = self._supplier_pipeline_repository()
        runs = recreated.list_runs_by_tender_reference_newest("RFP-2026-IT")
        latest = recreated.get_latest_run_by_tender_reference("RFP-2026-IT")

        self.assertEqual(
            [run.pipeline_run_id for run in runs],
            ["PIPE-NEW", "PIPE-OLD"],
        )
        self.assertIsNotNone(latest)
        self.assertEqual(latest.pipeline_run_id, "PIPE-NEW")

    def test_supplier_pipeline_distinct_tender_reference_helpers(self) -> None:
        repository = self._supplier_pipeline_repository()
        repository.save_run(
            _supplier_pipeline_run(
                pipeline_run_id="PIPE-IT-OLD",
                tender_reference="RFP-2026-IT",
                created_at="2026-07-13T00:00:01+00:00",
            )
        )
        repository.save_run(
            _supplier_pipeline_run(
                pipeline_run_id="PIPE-IT-NEW",
                tender_reference="RFP-2026-IT",
                created_at="2026-07-15T00:00:01+00:00",
            )
        )
        repository.save_run(
            _supplier_pipeline_run(
                pipeline_run_id="PIPE-FAC",
                tender_reference="RFP-2026-FAC",
                created_at="2026-07-14T00:00:01+00:00",
            )
        )

        recreated = self._supplier_pipeline_repository()
        references = recreated.list_distinct_tender_references(limit=10, offset=0)
        searched = recreated.list_distinct_tender_references(
            limit=10,
            offset=0,
            search="fac",
        )
        by_date = recreated.list_distinct_tender_references_by_date_range(
            "2026-07-14T00:00:00+00:00",
            None,
            limit=10,
            offset=0,
        )

        self.assertEqual(recreated.count_distinct_tender_references(), 2)
        self.assertEqual(references, ["RFP-2026-IT", "RFP-2026-FAC"])
        self.assertEqual(searched, ["RFP-2026-FAC"])
        self.assertEqual(by_date, ["RFP-2026-IT", "RFP-2026-FAC"])
        self.assertEqual(recreated.total_supplier_responses(), 6)

    def test_award_decision_latest_by_tender_reference(self) -> None:
        validation_service = self._validation_service()
        decision_service = self._decision_service(validation_service)
        self._create_approved_validation(
            validation_service,
            "VAL-001",
            tender_reference="RFP-2026-IT",
        )
        self._create_approved_validation(
            validation_service,
            "VAL-002",
            tender_reference="RFP-2026-IT",
        )
        decision_service.create_decision(
            _decision(validation_id="VAL-001"),
            decision_id="DEC-001",
        )
        decision_service.create_decision(
            _decision(validation_id="VAL-002"),
            decision_id="DEC-002",
        )

        latest = SQLiteAwardDecisionRepository(
            self._database()
        ).get_latest_by_tender_reference("RFP-2026-IT")

        self.assertIsNotNone(latest)
        self.assertEqual(latest.decision_id, "DEC-002")

    def test_supplier_pipeline_snapshot_persistence(self) -> None:
        repository = self._supplier_pipeline_repository()
        run = _supplier_pipeline_run(
            pipeline_run_id="PIPE-001",
            ranking_snapshot={"best_supplier": {"supplier_name": "Acme Cloud"}},
            award_recommendation_snapshot={
                "recommended_supplier_name": "Acme Cloud"
            },
            validation_id="VAL-001",
        )
        repository.save_run(run)

        recreated = self._supplier_pipeline_repository().get_run("PIPE-001")

        self.assertIsNotNone(recreated)
        self.assertEqual(
            recreated.ranking_snapshot["best_supplier"]["supplier_name"],
            "Acme Cloud",
        )
        self.assertEqual(recreated.validation_id, "VAL-001")

    def test_tender_action_record_and_events_survive_repository_recreation(self) -> None:
        repository = self._tender_action_repository()
        record = _tender_action_record("RFP-2026-IT:review_validation")
        repository.save(record)
        repository.save_event(
            _tender_action_event(record.action_id, 1, "action_created")
        )
        repository.save_event(
            _tender_action_event(record.action_id, 2, "action_acknowledged")
        )

        recreated = self._tender_action_repository()

        self.assertEqual(recreated.get(record.action_id), record)
        self.assertEqual(
            [event.event_type for event in recreated.get_events(record.action_id)],
            ["action_created", "action_acknowledged"],
        )

    def test_tender_action_update_preserves_created_at_and_events(self) -> None:
        repository = self._tender_action_repository()
        original = _tender_action_record(
            "RFP-2026-IT:review_validation",
            state=TenderActionState.OPEN,
        )
        repository.save(original)
        repository.save_event(
            _tender_action_event(original.action_id, 1, "action_created")
        )
        updated = _tender_action_record(
            "RFP-2026-IT:review_validation",
            state=TenderActionState.ACKNOWLEDGED,
            assigned_to="buyer_1",
            created_at="2026-07-14T00:00:00+00:00",
            updated_at="2026-07-14T00:00:00+00:00",
        )

        repository.save(updated)
        stored = repository.get(original.action_id)
        events = repository.get_events(original.action_id)

        self.assertEqual(stored.created_at, original.created_at)
        self.assertEqual(stored.updated_at, updated.updated_at)
        self.assertEqual(stored.state, TenderActionState.ACKNOWLEDGED)
        self.assertEqual(stored.assigned_to, "buyer_1")
        self.assertEqual([event.event_type for event in events], ["action_created"])

    def test_tender_action_listing_filters_and_pagination(self) -> None:
        repository = self._tender_action_repository()
        repository.save(
            _tender_action_record(
                "RFP-2026-IT:review_validation",
                assigned_to="buyer_1",
                assigned_role="buyer",
                tender_reference="RFP-2026-IT",
                state=TenderActionState.ACKNOWLEDGED,
                priority=TenderActionPriority.HIGH,
                action_type=TenderActionType.REVIEW_VALIDATION,
            )
        )
        repository.save(
            _tender_action_record(
                "RFP-2026-FAC:investigate_failed_pipeline",
                tender_reference="RFP-2026-FAC",
                state=TenderActionState.OPEN,
                priority=TenderActionPriority.CRITICAL,
                action_type=TenderActionType.INVESTIGATE_FAILED_PIPELINE,
            )
        )

        by_state = repository.list(state=TenderActionState.ACKNOWLEDGED)
        by_priority = repository.list(priority=TenderActionPriority.CRITICAL)
        by_assignee = repository.list(assigned_to="buyer_1")
        page = repository.list(limit=1, offset=1)

        self.assertEqual(repository.count(), 2)
        self.assertEqual(len(by_state), 1)
        self.assertEqual(by_priority[0].tender_reference, "RFP-2026-FAC")
        self.assertEqual(by_assignee[0].assigned_role, "buyer")
        self.assertEqual(len(page), 1)

    def test_tender_action_dashboard_aggregations(self) -> None:
        repository = self._tender_action_repository()
        repository.save(
            _tender_action_record(
                "RFP-2026-IT:review_validation",
                assigned_to="buyer_1",
                assigned_role="buyer",
                tender_reference="RFP-2026-IT",
                priority=TenderActionPriority.HIGH,
                action_type=TenderActionType.REVIEW_VALIDATION,
                metadata={"due_at": "2026-07-14T00:00:00+00:00"},
            )
        )
        repository.save(
            _tender_action_record(
                "RFP-2026-FAC:investigate_failed_pipeline",
                tender_reference="RFP-2026-FAC",
                state=TenderActionState.RESOLVED,
                priority=TenderActionPriority.CRITICAL,
                action_type=TenderActionType.INVESTIGATE_FAILED_PIPELINE,
                metadata={"due_at": "2026-07-12T00:00:00+00:00"},
            )
        )

        self.assertEqual(repository.count_by_state()["open"], 1)
        self.assertEqual(repository.count_by_state()["resolved"], 1)
        self.assertEqual(repository.count_by_priority()["high"], 1)
        self.assertEqual(repository.count_by_action_type()["review_validation"], 1)
        self.assertEqual(repository.count_by_assigned_to()["buyer_1"], 1)
        self.assertEqual(repository.count_by_assigned_to()["unassigned"], 1)
        self.assertEqual(repository.count_by_assigned_role()["buyer"], 1)
        self.assertEqual(repository.count_by_tender_reference()["RFP-2026-IT"], 1)
        self.assertEqual(len(repository.list_due_candidate_records()), 1)

    def test_tender_action_reminder_record_and_events_survive_recreation(self) -> None:
        action_repository = self._tender_action_repository()
        action_repository.save(_tender_action_record("RFP-2026-IT:review_validation"))
        repository = self._tender_action_reminder_repository()
        reminder = _tender_action_reminder_record(
            "RFP-2026-IT:review_validation:upcoming_due:2026-07-14T00:00:00+00:00"
        )
        repository.save(reminder)
        repository.save_event(
            _tender_action_reminder_event(reminder.reminder_id, 1, "reminder_created")
        )

        recreated = self._tender_action_reminder_repository()

        self.assertEqual(recreated.get(reminder.reminder_id), reminder)
        self.assertEqual(
            [event.event_type for event in recreated.get_events(reminder.reminder_id)],
            ["reminder_created"],
        )

    def test_tender_action_reminder_upsert_preserves_handling_state_and_events(self) -> None:
        self._tender_action_repository().save(
            _tender_action_record("RFP-2026-IT:review_validation")
        )
        repository = self._tender_action_reminder_repository()
        reminder = _tender_action_reminder_record(
            "RFP-2026-IT:review_validation:overdue:2026-07-14T00:00:00+00:00",
            state=TenderActionReminderState.ACKNOWLEDGED,
            acknowledged_by="buyer_1",
            acknowledged_at="2026-07-14T01:00:00+00:00",
        )
        repository.save(reminder)
        repository.save_event(
            _tender_action_reminder_event(reminder.reminder_id, 1, "reminder_created")
        )
        refreshed = _tender_action_reminder_record(
            reminder.reminder_id,
            state=TenderActionReminderState.ACTIVE,
            message="Updated message",
            created_at="2026-07-15T00:00:00+00:00",
            updated_at="2026-07-15T00:00:00+00:00",
        )

        repository.save(refreshed)
        stored = repository.get(reminder.reminder_id)

        self.assertEqual(stored.created_at, reminder.created_at)
        self.assertEqual(stored.state, TenderActionReminderState.ACKNOWLEDGED)
        self.assertEqual(stored.acknowledged_by, "buyer_1")
        self.assertEqual(stored.message, "Updated message")
        self.assertEqual(
            [event.event_type for event in repository.get_events(reminder.reminder_id)],
            ["reminder_created"],
        )

    def test_tender_action_reminder_filters(self) -> None:
        action_repository = self._tender_action_repository()
        action_repository.save(_tender_action_record("RFP-2026-IT:review_validation"))
        action_repository.save(
            _tender_action_record(
                "RFP-2026-FAC:record_final_decision",
                tender_reference="RFP-2026-FAC",
                action_type=TenderActionType.RECORD_FINAL_DECISION,
                priority=TenderActionPriority.CRITICAL,
            )
        )
        repository = self._tender_action_reminder_repository()
        repository.save(
            _tender_action_reminder_record(
                "RFP-2026-IT:review_validation:upcoming_due:2026-07-14T00:00:00+00:00",
                assigned_to="buyer_1",
                assigned_role="buyer",
            )
        )
        repository.save(
            _tender_action_reminder_record(
                "RFP-2026-FAC:record_final_decision:overdue:2026-07-14T00:00:00+00:00",
                tender_reference="RFP-2026-FAC",
                reminder_type=TenderActionReminderType.OVERDUE,
                state=TenderActionReminderState.DISMISSED,
            )
        )

        self.assertEqual(repository.count(), 2)
        self.assertEqual(len(repository.list(state=TenderActionReminderState.DISMISSED)), 1)
        self.assertEqual(len(repository.list(reminder_type=TenderActionReminderType.OVERDUE)), 1)
        self.assertEqual(len(repository.list(tender_reference="RFP-2026-IT")), 1)
        self.assertEqual(len(repository.list(assigned_to="buyer_1")), 1)
        self.assertEqual(len(repository.list(assigned_role="buyer")), 1)

    def test_tender_action_analytics_read_helpers(self) -> None:
        action_repository = self._tender_action_repository()
        action_repository.save(
            _tender_action_record(
                "RFP-2026-IT:review_validation",
                assigned_to="buyer_1",
                created_at="2026-07-10T00:00:00+00:00",
                updated_at="2026-07-10T00:00:00+00:00",
            )
        )
        action_repository.save(
            _tender_action_record(
                "RFP-2026-FAC:review_validation",
                tender_reference="RFP-2026-FAC",
                state=TenderActionState.RESOLVED,
                created_at="2026-07-12T00:00:00+00:00",
                updated_at="2026-07-13T00:00:00+00:00",
            )
        )
        reminder_repository = self._tender_action_reminder_repository()
        reminder_repository.save(
            _tender_action_reminder_record(
                "RFP-2026-IT:review_validation:overdue:2026-07-14T00:00:00+00:00",
                state=TenderActionReminderState.ACTIVE,
            )
        )
        reminder_repository.save(
            _tender_action_reminder_record(
                "RFP-2026-FAC:review_validation:overdue:2026-07-14T00:00:00+00:00",
                action_id="RFP-2026-FAC:review_validation",
                tender_reference="RFP-2026-FAC",
                state=TenderActionReminderState.DISMISSED,
            )
        )

        filtered = action_repository.list_for_analytics(
            created_from="2026-07-11T00:00:00+00:00"
        )
        reminder_counts = reminder_repository.count_by_state()
        scoped_counts = reminder_repository.count_by_state_for_action_ids(
            {"RFP-2026-IT:review_validation"}
        )

        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0].tender_reference, "RFP-2026-FAC")
        self.assertEqual(reminder_counts["active"], 1)
        self.assertEqual(reminder_counts["dismissed"], 1)
        self.assertEqual(scoped_counts["active"], 1)
        self.assertNotIn("dismissed", scoped_counts)
        self.assertEqual(reminder_repository.count_by_state_for_action_ids(set()), {})

    def test_tender_action_audit_events_ordering_and_recreation(self) -> None:
        repository = self._tender_action_audit_repository()
        second = _tender_action_audit_event(
            "AUD-002",
            "RFP-2026-IT:review_validation",
            "RFP-2026-IT",
            "action_acknowledged",
            sequence=2,
            created_at="2026-07-13T00:00:02+00:00",
        )
        first = _tender_action_audit_event(
            "AUD-001",
            "RFP-2026-IT:review_validation",
            "RFP-2026-IT",
            "action_generated",
            sequence=1,
            created_at="2026-07-13T00:00:01+00:00",
        )
        other = _tender_action_audit_event(
            "AUD-003",
            "RFP-2026-FAC:review_validation",
            "RFP-2026-FAC",
            "action_generated",
            sequence=1,
        )
        repository.save_event(second)
        repository.save_event(first)
        repository.save_event(other)

        recreated = self._tender_action_audit_repository()
        action_timeline = recreated.get_action_timeline(
            "RFP-2026-IT:review_validation"
        )
        tender_timelines = recreated.get_tender_timeline("RFP-2026-IT")

        self.assertEqual(recreated.count(), 3)
        self.assertEqual(recreated.count(event_type="action_generated"), 2)
        self.assertEqual(recreated.next_sequence("RFP-2026-IT:review_validation"), 3)
        self.assertEqual(
            [event.audit_event_id for event in action_timeline.events],
            ["AUD-001", "AUD-002"],
        )
        self.assertEqual(len(tender_timelines), 1)
        self.assertEqual(tender_timelines[0].tender_reference, "RFP-2026-IT")

    def test_tender_action_audit_append_only_constraints(self) -> None:
        repository = self._tender_action_audit_repository()
        first = _tender_action_audit_event(
            "AUD-001",
            "RFP-2026-IT:review_validation",
            "RFP-2026-IT",
            "action_generated",
            sequence=1,
        )
        duplicate_id = _tender_action_audit_event(
            "AUD-001",
            "RFP-2026-IT:review_validation",
            "RFP-2026-IT",
            "action_assigned",
            sequence=2,
        )
        duplicate_sequence = _tender_action_audit_event(
            "AUD-002",
            "RFP-2026-IT:review_validation",
            "RFP-2026-IT",
            "action_assigned",
            sequence=1,
        )

        repository.save_event(first)

        with self.assertRaises(sqlite3.IntegrityError):
            repository.save_event(duplicate_id)
        with self.assertRaises(sqlite3.IntegrityError):
            repository.save_event(duplicate_sequence)
        self.assertEqual(repository.count(), 1)
        self.assertEqual(
            repository.get_action_timeline(
                "RFP-2026-IT:review_validation"
            ).events[0].event_type,
            "action_generated",
        )

    def test_tender_action_audit_atomic_append_allocates_sequences(self) -> None:
        repository = self._tender_action_audit_repository()

        first = repository.append_event(
            audit_event_id="AUD-001",
            action_id="RFP-2026-IT:review_validation",
            tender_reference="RFP-2026-IT",
            event_type="action_generated",
            performed_by="system",
            performed_role="system",
            created_at="2026-07-13T00:00:00+00:00",
            payload={},
        )
        second = repository.append_event(
            audit_event_id="AUD-002",
            action_id="RFP-2026-IT:review_validation",
            tender_reference="RFP-2026-IT",
            event_type="action_assigned",
            performed_by="buyer_1",
            performed_role="buyer",
            created_at="2026-07-13T00:00:01+00:00",
            payload={},
        )

        self.assertEqual(first.sequence, 1)
        self.assertEqual(second.sequence, 2)

    def test_tender_sla_record_and_escalations_survive_recreation(self) -> None:
        self._tender_action_repository().save(
            _tender_action_record("RFP-2026-IT:review_validation")
        )
        repository = self._tender_sla_repository()
        record = _tender_action_sla("RFP-2026-IT:review_validation")
        escalation = _tender_sla_escalation(record.action_id)

        repository.create(record)
        repository.save_escalation(escalation)
        recreated = self._tender_sla_repository()

        self.assertEqual(recreated.get(record.action_id), record)
        self.assertEqual(recreated.count(status=TenderSLAStatus.HEALTHY), 1)
        self.assertEqual(recreated.list()[0].action_id, record.action_id)
        self.assertEqual(
            recreated.list_escalations(record.action_id)[0],
            escalation,
        )

    def test_tender_sla_get_many_handles_matches_missing_and_empty_ids(self) -> None:
        self._tender_action_repository().save(
            _tender_action_record("RFP-2026-IT:review_validation")
        )
        self._tender_action_repository().save(
            _tender_action_record(
                "RFP-2026-FAC:record_final_decision",
                tender_reference="RFP-2026-FAC",
                action_type=TenderActionType.RECORD_FINAL_DECISION,
                priority=TenderActionPriority.CRITICAL,
            )
        )
        repository = self._tender_sla_repository()
        first = _tender_action_sla("RFP-2026-IT:review_validation")
        second = _tender_action_sla(
            "RFP-2026-FAC:record_final_decision",
            tender_reference="RFP-2026-FAC",
            action_type=TenderActionType.RECORD_FINAL_DECISION,
            priority=TenderActionPriority.CRITICAL,
        )
        repository.create(first)
        repository.create(second)

        records = repository.get_many(
            [
                second.action_id,
                "missing",
                first.action_id,
            ]
        )

        self.assertEqual(repository.get_many([]), {})
        self.assertEqual(set(records), {first.action_id, second.action_id})
        self.assertEqual(records[first.action_id], first)
        self.assertEqual(records[second.action_id], second)

    def test_tender_sla_service_bulk_lookup_delegates_once(self) -> None:
        repository = _CountingSLARepository(
            {
                "A": _tender_action_sla("A"),
                "B": _tender_action_sla("B"),
            }
        )
        service = TenderSLAService(_NoopActionRepository(), repository)

        records = service.get_many_slas(["A", "B", "missing"])

        self.assertEqual(repository.get_many_calls, 1)
        self.assertEqual(set(records), {"A", "B"})

    def test_tender_sla_update_preserves_created_at_and_filters(self) -> None:
        action_repository = self._tender_action_repository()
        action_repository.save(
            _tender_action_record(
                "RFP-2026-IT:review_validation",
                assigned_to="buyer_1",
                assigned_role="buyer",
            )
        )
        action_repository.save(
            _tender_action_record(
                "RFP-2026-FAC:record_final_decision",
                tender_reference="RFP-2026-FAC",
                action_type=TenderActionType.RECORD_FINAL_DECISION,
                priority=TenderActionPriority.CRITICAL,
            )
        )
        repository = self._tender_sla_repository()
        original = _tender_action_sla("RFP-2026-IT:review_validation")
        repository.create(original)
        repository.update(
            _tender_action_sla(
                "RFP-2026-IT:review_validation",
                status=TenderSLAStatus.BREACHED,
                priority=TenderActionPriority.HIGH,
                created_at="2026-07-15T00:00:00+00:00",
            )
        )
        repository.create(
            _tender_action_sla(
                "RFP-2026-FAC:record_final_decision",
                tender_reference="RFP-2026-FAC",
                action_type=TenderActionType.RECORD_FINAL_DECISION,
                priority=TenderActionPriority.CRITICAL,
                status=TenderSLAStatus.WARNING,
            )
        )

        stored = repository.get(original.action_id)

        self.assertEqual(stored.created_at, original.created_at)
        self.assertEqual(stored.status, TenderSLAStatus.BREACHED)
        self.assertEqual(len(repository.list(overdue_only=True)), 1)
        self.assertEqual(len(repository.list(warning_only=True)), 1)
        self.assertEqual(len(repository.list(assigned_to="buyer_1")), 1)
        self.assertEqual(len(repository.list(assigned_role="buyer")), 1)

    def test_tender_sla_escalation_level_is_unique_per_action(self) -> None:
        self._tender_action_repository().save(
            _tender_action_record("RFP-2026-IT:review_validation")
        )
        repository = self._tender_sla_repository()
        record = _tender_action_sla(
            "RFP-2026-IT:review_validation",
            status=TenderSLAStatus.BREACHED,
        )
        first = _tender_sla_escalation(record.action_id)
        duplicate_level = TenderSLAEscalationEvent(
            event_id="SLA-ESC-002",
            action_id=record.action_id,
            tender_reference=record.tender_reference,
            previous_level=0,
            new_level=1,
            reason="Duplicate level.",
            created_at="2026-07-15T01:00:00+00:00",
            performed_by="system",
        )

        repository.update_with_escalations(record, [first])

        with self.assertRaises(sqlite3.IntegrityError):
            repository.save_escalation(duplicate_level)

        self.assertEqual(repository.get(record.action_id).escalation_level, 1)
        self.assertEqual(len(repository.list_escalations(record.action_id)), 1)

    def test_tender_sla_atomic_update_rolls_back_on_escalation_failure(self) -> None:
        self._tender_action_repository().save(
            _tender_action_record("RFP-2026-IT:review_validation")
        )
        repository = self._tender_sla_repository()
        original = _tender_action_sla(
            "RFP-2026-IT:review_validation",
            status=TenderSLAStatus.BREACHED,
        )
        repository.update_with_escalations(
            original,
            [_tender_sla_escalation(original.action_id)],
        )
        conflicting = _tender_sla_escalation(original.action_id)
        updated = _tender_action_sla(
            original.action_id,
            status=TenderSLAStatus.BREACHED,
            created_at=original.created_at,
        )
        updated = replace(updated, escalation_level=2)

        with self.assertRaises(sqlite3.IntegrityError):
            repository.update_with_escalations(updated, [conflicting])

        stored = repository.get(original.action_id)
        self.assertEqual(stored.escalation_level, 1)
        self.assertEqual(len(repository.list_escalations(original.action_id)), 1)

    def _database(self) -> EVADatabase:
        return EVADatabase(self.database_path)

    def _validation_service(self) -> ValidationService:
        return ValidationService(SQLiteValidationRepository(self._database()))

    def _decision_service(
        self,
        validation_service: ValidationService,
    ) -> SupplierAwardDecisionService:
        return SupplierAwardDecisionService(
            validation_service,
            SQLiteAwardDecisionRepository(self._database()),
            self._supplier_pipeline_repository(),
        )

    def _orchestration_repository(self) -> SQLiteOrchestrationRepository:
        return SQLiteOrchestrationRepository(self._database())

    def _supplier_pipeline_repository(self) -> SQLiteSupplierPipelineRepository:
        return SQLiteSupplierPipelineRepository(self._database())

    def _tender_action_repository(self) -> SQLiteTenderActionRepository:
        return SQLiteTenderActionRepository(self._database())

    def _tender_action_reminder_repository(self) -> SQLiteTenderActionReminderRepository:
        return SQLiteTenderActionReminderRepository(self._database())

    def _tender_action_audit_repository(self) -> SQLiteTenderActionAuditRepository:
        return SQLiteTenderActionAuditRepository(self._database())

    def _tender_sla_repository(self) -> SQLiteTenderSLARepository:
        return SQLiteTenderSLARepository(self._database())

    def _create_approved_validation(
        self,
        validation_service: ValidationService,
        validation_id: str,
        tender_reference: str = "RFP-2026-IT",
        pipeline_run_id: str | None = None,
    ) -> None:
        validation_service.create_validation_record(
            _validation_request(
                tender_reference=tender_reference,
                pipeline_run_id=pipeline_run_id,
            ),
            validation_id=validation_id,
        )
        validation_service.update_validation_decision(
            validation_id,
            ValidationDecision(
                status=ValidationStatus.APPROVED,
                decided_by="procurement_manager",
                comments="Approved.",
            ),
        )


def _validation_request(
    tender_reference: str = "RFP-2026-IT",
    pipeline_run_id: str | None = None,
) -> ValidationRequest:
    return ValidationRequest(
        target_id="supplier:Acme Cloud",
        validation_type="supplier_award_recommendation",
        requested_by="procurement",
        eva_response={
            "ranking_result": {
                "best_supplier": {
                    "supplier_name": "Acme Cloud",
                    "supplier_email": "sales@acme-cloud.com",
                    "tender_reference": tender_reference,
                    "overall_score": 100.0,
                }
            },
            "award_recommendation": {
                "recommended_supplier_name": "Acme Cloud",
                "human_validation_required": True,
            },
        },
        metadata=(
            {"pipeline_run_id": pipeline_run_id}
            if pipeline_run_id is not None
            else {}
        ),
    )


def _decision(
    *,
    validation_id: str,
    selected_supplier_name: str | None = "Acme Cloud",
    selected_supplier_email: str | None = "sales@acme-cloud.com",
    tender_reference: str | None = "RFP-2026-IT",
    pipeline_run_id: str | None = None,
) -> SupplierAwardDecision:
    return SupplierAwardDecision(
        validation_id=validation_id,
        pipeline_run_id=pipeline_run_id,
        selected_supplier_name=selected_supplier_name,
        selected_supplier_email=selected_supplier_email,
        tender_reference=tender_reference,
        decided_by="procurement_director",
        decision_status=AwardDecisionStatus.AWARDED,
        comments="Approved for award after validation.",
        metadata={"committee": "procurement"},
    )


def _orchestration_run(
    *,
    run_id: str,
    status: OrchestrationRunStatus = OrchestrationRunStatus.COMPLETED,
    selected_operation: str = "purchasing_need_analysis",
    created_at: str = "2026-07-13T00:00:00+00:00",
) -> OrchestrationRun:
    return OrchestrationRun(
        run_id=run_id,
        request_text="Need laptops",
        requested_operation=None,
        selected_operation=selected_operation,
        inferred=True,
        routing_reason="defaulted_to_purchasing_need_analysis",
        workflow_name="EVAPurchasingNeedWorkflow",
        request_metadata={"department": "IT"},
        validation_requested=False,
        validation_id=None,
        response_request_id="REQ-001",
        source_ids=["PN1"],
        confidence_score=0.9,
        status=status,
        error_type="RuntimeError" if status == OrchestrationRunStatus.FAILED else None,
        error_message="failed" if status == OrchestrationRunStatus.FAILED else None,
        created_at=created_at,
        updated_at="2026-07-13T00:00:01+00:00",
    )


def _orchestration_event(
    run_id: str,
    sequence: int,
    event_type: str,
) -> OrchestrationEvent:
    return OrchestrationEvent(
        event_id=f"EVT-{run_id}-{sequence}",
        run_id=run_id,
        event_type=event_type,
        created_at=f"2026-07-13T00:00:0{sequence}+00:00",
        sequence=sequence,
        payload={"event_type": event_type},
    )


def _supplier_pipeline_run(
    *,
    pipeline_run_id: str,
    status: SupplierPipelineRunStatus = SupplierPipelineRunStatus.COMPLETED,
    tender_reference: str | None = "RFP-2026-IT",
    created_at: str = "2026-07-13T00:00:00+00:00",
    ranking_snapshot: dict | None = None,
    award_recommendation_snapshot: dict | None = None,
    validation_id: str | None = None,
) -> SupplierPipelineRun:
    return SupplierPipelineRun(
        pipeline_run_id=pipeline_run_id,
        email_count=2,
        procurement_email_count=2,
        detected_submission_count=2,
        ignored_email_count=0,
        supplier_count=2,
        best_supplier_name="Acme Cloud",
        best_supplier_email="sales@acme-cloud.com",
        tender_reference=tender_reference,
        ranking_snapshot=ranking_snapshot or {
            "best_supplier": {"supplier_name": "Acme Cloud"}
        },
        award_recommendation_snapshot=award_recommendation_snapshot or {
            "recommended_supplier_name": "Acme Cloud"
        },
        validation_requested=validation_id is not None,
        validation_id=validation_id,
        status=status,
        error_type="RuntimeError" if status == SupplierPipelineRunStatus.FAILED else None,
        error_message="failed" if status == SupplierPipelineRunStatus.FAILED else None,
        created_at=created_at,
        updated_at=created_at,
    )


def _supplier_pipeline_event(
    pipeline_run_id: str,
    sequence: int,
    event_type: str,
) -> SupplierPipelineEvent:
    return SupplierPipelineEvent(
        event_id=f"PIPE-EVT-{pipeline_run_id}-{sequence}",
        pipeline_run_id=pipeline_run_id,
        event_type=event_type,
        created_at=f"2026-07-13T00:00:0{sequence}+00:00",
        sequence=sequence,
        payload={"event_type": event_type},
    )


def _tender_action_record(
    action_id: str,
    *,
    tender_reference: str = "RFP-2026-IT",
    action_type: TenderActionType = TenderActionType.REVIEW_VALIDATION,
    priority: TenderActionPriority = TenderActionPriority.HIGH,
    lifecycle_status: TenderLifecycleStatus = TenderLifecycleStatus.PENDING_VALIDATION,
    state: TenderActionState = TenderActionState.OPEN,
    assigned_to: str | None = None,
    assigned_role: str | None = None,
    created_at: str = "2026-07-13T00:00:00+00:00",
    updated_at: str = "2026-07-13T00:00:00+00:00",
    metadata: dict | None = None,
) -> TenderActionRecord:
    return TenderActionRecord(
        action_id=action_id,
        tender_reference=tender_reference,
        action_type=action_type,
        priority=priority,
        lifecycle_status=lifecycle_status,
        state=state,
        assigned_to=assigned_to,
        assigned_role=assigned_role,
        acknowledged_by=None,
        acknowledged_at=None,
        resolution_note="",
        created_at=created_at,
        updated_at=updated_at,
        source_pipeline_run_id="PIPE-001",
        validation_id="VAL-001",
        metadata=metadata or {"reason": "test"},
    )


def _tender_action_event(
    action_id: str,
    sequence: int,
    event_type: str,
) -> TenderActionHistoryEvent:
    return TenderActionHistoryEvent(
        event_id=f"ACT-EVT-{sequence}",
        action_id=action_id,
        event_type=event_type,
        created_at=f"2026-07-13T00:00:0{sequence}+00:00",
        sequence=sequence,
        payload={"event_type": event_type},
    )


def _tender_action_reminder_record(
    reminder_id: str,
    *,
    action_id: str = "RFP-2026-IT:review_validation",
    tender_reference: str = "RFP-2026-IT",
    reminder_type: TenderActionReminderType = TenderActionReminderType.UPCOMING_DUE,
    state: TenderActionReminderState = TenderActionReminderState.ACTIVE,
    priority: TenderActionPriority = TenderActionPriority.HIGH,
    action_type: TenderActionType = TenderActionType.REVIEW_VALIDATION,
    action_state: TenderActionState = TenderActionState.OPEN,
    assigned_to: str | None = None,
    assigned_role: str | None = None,
    due_at: str = "2026-07-14T00:00:00+00:00",
    message: str = "Reminder message",
    acknowledged_by: str | None = None,
    acknowledged_at: str | None = None,
    dismissed_by: str | None = None,
    dismissed_at: str | None = None,
    dismissal_reason: str = "",
    created_at: str = "2026-07-13T00:00:00+00:00",
    updated_at: str = "2026-07-13T00:00:00+00:00",
) -> TenderActionReminderRecord:
    return TenderActionReminderRecord(
        reminder_id=reminder_id,
        action_id=action_id,
        tender_reference=tender_reference,
        reminder_type=reminder_type,
        state=state,
        priority=priority,
        action_priority=priority,
        action_type=action_type,
        action_state=action_state,
        assigned_to=assigned_to,
        assigned_role=assigned_role,
        due_at=due_at,
        message=message,
        acknowledged_by=acknowledged_by,
        acknowledged_at=acknowledged_at,
        dismissed_by=dismissed_by,
        dismissed_at=dismissed_at,
        dismissal_reason=dismissal_reason,
        created_at=created_at,
        updated_at=updated_at,
        metadata={"source_due_at": due_at},
    )


def _tender_action_reminder_event(
    reminder_id: str,
    sequence: int,
    event_type: str,
) -> TenderActionReminderEvent:
    return TenderActionReminderEvent(
        event_id=f"REM-EVT-{sequence}",
        reminder_id=reminder_id,
        event_type=event_type,
        created_at=f"2026-07-13T00:00:0{sequence}+00:00",
        sequence=sequence,
        payload={"event_type": event_type},
    )


def _tender_action_audit_event(
    audit_event_id: str,
    action_id: str,
    tender_reference: str,
    event_type: str,
    *,
    sequence: int = 1,
    created_at: str = "2026-07-13T00:00:00+00:00",
) -> TenderActionAuditEvent:
    return TenderActionAuditEvent(
        audit_event_id=audit_event_id,
        action_id=action_id,
        tender_reference=tender_reference,
        event_type=event_type,
        performed_by="buyer_1",
        performed_role="buyer",
        created_at=created_at,
        sequence=sequence,
        payload={"event_type": event_type},
    )


def _tender_action_sla(
    action_id: str,
    *,
    tender_reference: str = "RFP-2026-IT",
    action_type: TenderActionType = TenderActionType.REVIEW_VALIDATION,
    priority: TenderActionPriority = TenderActionPriority.HIGH,
    status: TenderSLAStatus = TenderSLAStatus.HEALTHY,
    created_at: str = "2026-07-13T00:00:00+00:00",
) -> TenderActionSLA:
    return TenderActionSLA(
        action_id=action_id,
        tender_reference=tender_reference,
        priority=priority,
        action_type=action_type,
        sla_policy_id=f"SLA_DEFAULT_{priority.value.upper()}",
        created_at=created_at,
        due_at="2026-07-14T00:00:00+00:00",
        status=status,
        breached_at=(
            "2026-07-15T00:00:00+00:00"
            if status is TenderSLAStatus.BREACHED
            else None
        ),
        completed_at=(
            "2026-07-15T00:00:00+00:00"
            if status is TenderSLAStatus.COMPLETED
            else None
        ),
        remaining_seconds=-3600 if status is TenderSLAStatus.BREACHED else 3600,
        elapsed_seconds=3600,
        escalation_level=1 if status is TenderSLAStatus.BREACHED else 0,
    )


def _tender_sla_escalation(action_id: str) -> TenderSLAEscalationEvent:
    return TenderSLAEscalationEvent(
        event_id="SLA-ESC-001",
        action_id=action_id,
        tender_reference="RFP-2026-IT",
        previous_level=0,
        new_level=1,
        reason="SLA breached.",
        created_at="2026-07-15T00:00:00+00:00",
        performed_by="system",
    )


class _NoopActionRepository:
    def get(self, action_id: str):
        return None

    def list(self, **kwargs):
        return []


class _CountingSLARepository:
    def __init__(self, records: dict[str, TenderActionSLA]) -> None:
        self.records = records
        self.get_many_calls = 0

    def create(self, record: TenderActionSLA) -> None:
        self.records[record.action_id] = record

    def update(self, record: TenderActionSLA) -> None:
        self.records[record.action_id] = record

    def get(self, action_id: str) -> TenderActionSLA | None:
        return self.records.get(action_id)

    def get_many(self, action_ids: list[str]) -> dict[str, TenderActionSLA]:
        self.get_many_calls += 1
        return {
            action_id: self.records[action_id]
            for action_id in action_ids
            if action_id in self.records
        }

    def list(self, **kwargs):
        return list(self.records.values())

    def count(self, **kwargs):
        return len(self.records)

    def save_escalation(self, event: TenderSLAEscalationEvent) -> None:
        pass

    def update_with_escalations(
        self,
        record: TenderActionSLA,
        escalation_events: "list[TenderSLAEscalationEvent]",
    ) -> None:
        self.records[record.action_id] = record

    def list_escalations(self, action_id: str):
        return []


if __name__ == "__main__":
    unittest.main()
