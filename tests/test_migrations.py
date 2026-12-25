"""The database follows the code by numbered changes, and never loses anything."""

import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from src.persistence import EVADatabase, PersistenceError
from src.persistence.database import MIGRATIONS
from src.persistence.migrations import Migration


def add_color(connection) -> None:
    connection.execute("ALTER TABLE users ADD COLUMN color TEXT")


def fail(connection) -> None:
    connection.execute("CREATE TABLE half_done (id TEXT)")
    raise sqlite3.OperationalError("disk full")


COLOR = Migration(2, "color of the users", add_color)


class MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "eva.db"

    def run_sql(self, sql: str, path: Path | None = None) -> list:
        connection = sqlite3.connect(path or self.path)
        try:
            rows = connection.execute(sql).fetchall()
            connection.commit()
            return rows
        finally:
            connection.close()

    def open(self, *more: Migration) -> EVADatabase:
        with patch("src.persistence.database.MIGRATIONS", (*MIGRATIONS, *more)):
            return EVADatabase(self.path)

    def copies(self) -> list[Path]:
        return sorted((self.folder / "backups").glob("*.db"))

    def add_user(self) -> None:
        self.run_sql(
            "INSERT INTO users VALUES ('U', 'a@example.test', 'Amal', 'buyer', 1, 0, 'x', 'x', NULL)"
        )

    def test_a_new_database_needs_no_copy(self) -> None:
        self.open()
        self.open()
        self.assertEqual(
            self.run_sql("SELECT version FROM schema_migrations"),
            [(item.version,) for item in MIGRATIONS],
        )
        self.assertEqual(self.copies(), [])

    def test_versions_follow_each_other(self) -> None:
        self.assertEqual(
            [item.version for item in MIGRATIONS], list(range(1, len(MIGRATIONS) + 1))
        )

    def test_a_change_is_applied_once_after_a_copy(self) -> None:
        self.open()
        self.add_user()

        self.open(COLOR)
        self.open(COLOR)

        self.assertEqual(self.run_sql("SELECT email, color FROM users"), [("a@example.test", None)])
        self.assertEqual(len(self.copies()), 1)
        former = self.run_sql("SELECT * FROM users", self.copies()[0])
        self.assertEqual((len(former), len(former[0])), (1, 9))

    def test_a_database_from_before_the_numbers_is_completed(self) -> None:
        self.open()
        self.add_user()
        self.run_sql("DROP TABLE schema_migrations")
        self.run_sql("DROP TABLE offer_score_entries")

        self.open()

        self.assertEqual(self.run_sql("SELECT count(*) FROM users"), [(1,)])
        self.assertEqual(self.run_sql("SELECT count(*) FROM offer_score_entries"), [(0,)])
        self.assertEqual(len(self.copies()), 1)

    def test_a_failed_change_leaves_the_database_as_it_was(self) -> None:
        self.open()
        self.add_user()

        with self.assertRaisesRegex(PersistenceError, "disk full"):
            self.open(COLOR, Migration(3, "fails", fail))

        self.assertEqual(self.run_sql("SELECT max(version) FROM schema_migrations"), [(1,)])
        self.assertEqual(len(self.run_sql("SELECT * FROM users")[0]), 9)
        self.assertEqual(
            self.run_sql("SELECT 1 FROM sqlite_master WHERE name = 'half_done'"), []
        )

    def test_nothing_changes_when_the_copy_fails(self) -> None:
        self.open()
        (self.folder / "backups").write_text("not a folder")

        with self.assertRaisesRegex(PersistenceError, "was not changed"):
            self.open(COLOR)

        self.assertEqual(self.run_sql("SELECT max(version) FROM schema_migrations"), [(1,)])

    def test_an_older_application_refuses_a_newer_database(self) -> None:
        self.open(COLOR)
        with self.assertRaisesRegex(PersistenceError, "more recent version"):
            self.open()

    def test_two_servers_starting_together_apply_a_change_once(self) -> None:
        self.open()
        problems: list[BaseException] = []

        def start() -> None:
            try:
                EVADatabase(self.path)
            except BaseException as exc:  # noqa: BLE001
                problems.append(exc)

        with patch("src.persistence.database.MIGRATIONS", (*MIGRATIONS, COLOR)):
            threads = [threading.Thread(target=start) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(30)

        self.assertEqual(problems, [])
        self.assertEqual(self.run_sql("SELECT count(*) FROM schema_migrations"), [(2,)])


if __name__ == "__main__":
    unittest.main()
