"""Automatic assignment and in-application reminders."""

import asyncio
import unittest
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

from fastapi import FastAPI

from src.auth.dependencies import get_account_service, get_current_principal
from src.api.dependencies import (
    ALIGN_ACTIONS,
    get_tender_action_management_service,
    get_tender_action_overview_service,
)
from src.auth.models import EVARole, UserAccount
from src.persistence import SQLiteTenderActionReminderRepository
from src.tender import (
    TenderActionAssignment,
    TenderActionManagementService,
    TenderActionQueueService,
    TenderActionReminderService,
    TenderActionState,
    TenderSLAStatus,
)
from src.tender.action_assignment import ActionAssigner
from src.tender.action_overview_service import TenderActionOverviewService
from tests.test_overview import OverviewTestCase


def account(user_id: str, *roles: EVARole, active: bool = True, new: bool = False) -> UserAccount:
    return UserAccount(
        user_id=user_id,
        email=f"{user_id}@example.test",
        display_name=user_id.title(),
        roles=roles,
        is_active=active,
        must_change_password=new,
        created_at="2026-01-01",
        updated_at="2026-01-01",
    )


class AssignmentTests(OverviewTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.accounts = [
            account("user-1", EVARole.BUYER, EVARole.VALIDATOR),
            account("nadia", EVARole.VALIDATOR),
            account("omar", EVARole.VALIDATOR),
        ]
        self.actions = TenderActionManagementService(
            TenderActionQueueService(self.registry),
            self.action_records,
            self.actions._audit_service,
            self.slas,
            ActionAssigner(lambda: self.accounts),
        )
        self.moment = self.now
        view = TenderActionOverviewService(
            self.action_records,
            self.registry,
            self.slas,
            accounts=lambda: self.accounts,
            clock=lambda: self.moment,
        )
        self.app.dependency_overrides[get_tender_action_overview_service] = lambda: view
        self.app.dependency_overrides[get_account_service] = lambda: None
        self.action_id = f"{self.reference}:review_validation"

    def assignee(self, action_id: str | None = None):
        record = self.action_records.get(action_id or self.action_id)
        return record.assigned_to, record.assigned_role

    def reminders(self, client) -> dict:
        response = client.get("/tenders/actions/reminders")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]

    def test_a_decision_goes_to_a_validator_who_is_not_the_buyer(self) -> None:
        self.submit()
        self.assertEqual(self.assignee(), ("nadia", None))
        # Synchronising again changes nothing and adds nothing to the history.
        events = len(self.action_records.get_events(self.action_id))
        self.actions.sync_generated_actions()
        self.assertEqual(len(self.action_records.get_events(self.action_id)), events)

    def test_the_least_busy_validator_is_chosen(self) -> None:
        self.submit()
        waiting = self.action_records.get(self.action_id)
        proposals = ActionAssigner(lambda: self.accounts).propose(
            [
                waiting,
                replace(waiting, action_id="B", tender_reference="AO-B", assigned_to=None),
                # The decision that follows stays with the same person.
                replace(waiting, action_id="C", assigned_to=None),
            ],
            {self.reference: "user-1", "AO-B": "user-1"},
        )
        self.assertEqual({key: item.assigned_to for key, item in proposals.items()}, {"B": "omar", "C": "nadia"})

    def test_the_home_page_names_the_person_a_decision_was_given_to(self) -> None:
        self.submit()
        self.actions.assign_action(self.action_id, TenderActionAssignment(assigned_to="omar"))
        (task,) = self.home_of(self.validator)["tasks"]
        self.assertEqual(task["given_to"], "Omar")

    def test_someone_who_never_signed_in_comes_last(self) -> None:
        self.accounts[1] = account("nadia", EVARole.VALIDATOR, new=True)
        self.submit()
        self.assertEqual(self.assignee(), ("omar", None))

    def test_a_correction_goes_back_to_the_buyer(self) -> None:
        self.decide(self.submit(), "changes_requested", "Préciser.")
        self.assertEqual(
            self.assignee(f"{self.reference}:review_requested_changes"), ("user-1", None)
        )

    def test_a_choice_made_by_a_person_is_kept_until_the_account_is_closed(self) -> None:
        self.submit()
        self.actions.assign_action(self.action_id, TenderActionAssignment(assigned_to="omar"))
        self.actions.sync_generated_actions()
        self.assertEqual(self.assignee(), ("omar", None))
        self.assertFalse(self.action_records.get(self.action_id).metadata["assigned_automatically"])

        self.accounts[2] = account("omar", EVARole.VALIDATOR, active=False)
        self.actions.sync_generated_actions()
        self.assertEqual(self.assignee(), ("nadia", None))

    def test_without_anyone_the_role_is_given_then_the_first_person_who_can(self) -> None:
        nadia = self.accounts[1]
        # The buyer is a validator too, but never decides on their own request.
        self.accounts[:] = [self.accounts[0]]
        self.submit()
        self.assertEqual(self.assignee(), (None, "validator"))
        self.accounts.append(nadia)
        self.actions.sync_generated_actions()
        self.assertEqual(self.assignee(), ("nadia", None))

    def test_an_action_already_taken_is_left_alone(self) -> None:
        self.accounts, people = [], self.accounts
        self.submit()
        record = self.action_records.get(self.action_id)
        self.action_records.save(replace(record, assigned_role=None, metadata={}))
        self.actions.acknowledge_action(self.action_id, acknowledged_by="someone")
        self.accounts = people
        self.actions.sync_generated_actions()
        self.assertEqual(self.assignee(), (None, None))

    def test_reminders_come_the_day_before_and_leave_with_the_action(self) -> None:
        validation = self.submit()
        self.actions.assign_action(self.action_id, TenderActionAssignment(assigned_role="validator", assigned_to=""))
        due = self.action_records.get(self.action_id).metadata["sla_due_at"]
        self.moment = self.now - timedelta(hours=2)
        self.assertEqual(self.reminders(self.validator)["reminders"], [])

        self.moment = self.now + timedelta(hours=1)
        (reminder,) = self.reminders(self.validator)["reminders"]
        self.assertEqual((reminder["due_at"], reminder["late"]), (due, False))
        self.assertEqual(reminder["validation_id"], validation)
        # The buyer waits: nothing to do for them.
        self.assertEqual(self.reminders(self.buyer)["reminders"], [])

        self.moment = self.now + timedelta(days=3)
        self.assertEqual(self.reminders(self.validator)["late_count"], 1)

        self.decide(validation, "approved")
        self.assertEqual(self.reminders(self.validator), {"reminders": [], "late_count": 0})

    def test_the_stored_reminders_know_the_due_date(self) -> None:
        self.submit()
        service = TenderActionReminderService(
            self.action_records, SQLiteTenderActionReminderRepository(self.database)
        )
        self.assertEqual(service.sync_reminders(now=self.now + timedelta(days=2)).created, 1)

    def test_an_action_opened_again_gets_a_new_delay(self) -> None:
        self.submit()
        first = self.slas.get_many_slas([self.action_id])[self.action_id]
        self.actions.resolve_action(self.action_id)
        reopened = self.actions.reopen_action(self.action_id)
        again = self.slas.get_many_slas([self.action_id])[self.action_id]
        self.assertIs(reopened.state, TenderActionState.OPEN)
        self.assertGreater(again.due_at, first.due_at)
        self.assertIsNot(again.status, TenderSLAStatus.COMPLETED)
        self.assertEqual(reopened.metadata["sla_due_at"], again.due_at)

    def test_the_actions_are_ready_before_the_answer_leaves(self) -> None:
        order: list[str] = []
        app = FastAPI()
        app.dependency_overrides[get_current_principal] = lambda: None
        app.dependency_overrides[get_tender_action_management_service] = lambda: SimpleNamespace(
            sync_generated_actions=lambda **_values: order.append("actions")
        )

        @app.post("/change", dependencies=[ALIGN_ACTIONS])
        def change() -> dict:
            order.append("change")
            return {}

        async def receive() -> dict:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: dict) -> None:
            if message["type"] == "http.response.start":
                order.append("answer")

        scope = {
            "type": "http", "method": "POST", "path": "/change", "raw_path": b"/change",
            "query_string": b"", "headers": [], "http_version": "1.1", "scheme": "http",
            "server": ("test", 80), "client": ("test", 1), "root_path": "",
        }  # fmt: skip
        asyncio.run(app(scope, receive, send))
        self.assertEqual(order, ["change", "actions", "answer"])


if __name__ == "__main__":
    unittest.main()
