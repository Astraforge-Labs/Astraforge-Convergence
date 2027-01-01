# SPDX-License-Identifier: AGPL-3.0-only
import os
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from astraforge import access, db
from astraforge.errors import AppError, Conflict
from astraforge.history import log
from tests.support import AppCase

ON_POSTGRES = bool(os.environ.get("ASTRAFORGE_TEST_PG"))


class BothDatabasesTests(AppCase):
    def together(self, work, count=8):
        """Runs `work(n)` at the same moment in several threads and returns results or errors."""

        def run(n):
            with access.acting_as(access.LOCAL_PERSON):
                try:
                    return work(n)
                except AppError as error:
                    return error

        with ThreadPoolExecutor(count) as pool:
            return list(pool.map(run, range(count)))

    def test_an_approval_runs_once_when_confirmed_many_times_at_once(self):
        ran = []
        self.app.approvals.handlers["workflow"] = lambda p: time.sleep(0.05) or ran.append(p) or {}
        ticket = self.app.approvals.ask("workflow", "Run it", {}, "personal")["id"]
        results = self.together(lambda n: self.app.approvals.confirm(ticket))
        self.assertEqual(len(ran), 1)
        self.assertEqual(sum(isinstance(r, Conflict) for r in results), 7)

    def test_moves_at_the_same_time_keep_a_clear_order(self):
        project = self.app.projects.create({"name": "P"})["id"]
        tasks = [self.app.projects.add_task(project, {"title": str(n)})["id"] for n in range(9)]
        self.together(lambda n: [self.app.projects.move_task(tasks[n], 1, None) for _ in range(5)])
        moved = [t for t in self.app.projects.get(project)["tasks"] if t["stage"] == 1]
        self.assertEqual((len(moved), len({t["position"] for t in moved})), (8, 8))

    def test_numbers_and_imports_do_not_repeat(self):
        project = self.app.projects.create({"name": "P"})["id"]
        items = [{"title": f"Item {n}", "url": f"https://x.example/{n}"} for n in range(10)]
        results = self.together(lambda n: self.app.projects.import_tasks(project, items))
        self.assertEqual(sum(r["added"] for r in results), 10)
        self.assertEqual(sorted(t["number"] for t in self.app.projects.get(project)["tasks"]), list(range(1, 11)))

    def test_text_times_and_keys_come_back_unchanged(self):
        text = "100% sure? ' \" ; -- ₹ हिन्दी 🚀\nline"
        project = self.app.projects.create({"name": "What? 50%"})["id"]
        self.app.projects.add_task(project, {"title": "T", "description": text})
        found = self.app.projects.get(project)
        self.assertEqual((found["name"], found["tasks"][0]["description"]), ("What? 50%", text))
        self.assertLess(abs(found["tasks"][0]["created"] - time.time()), 5)  # a short float would lose minutes
        ref = self.app.vault.put({"token": text})
        self.assertEqual(self.app.vault.get(ref), {"token": text})

    def test_a_failed_write_leaves_nothing_behind(self):
        with self.assertRaises(RuntimeError), self.app.db.write() as open_db:
            open_db.execute("INSERT INTO settings VALUES(?,?)", ("half", "done"))
            raise RuntimeError
        self.assertEqual(self.app.db.setting("half"), "")


class PersonalUpgradeTests(unittest.TestCase):
    def test_a_file_from_version_0_1_keeps_every_record(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            with closing(sqlite3.connect(Path(folder) / "astraforge.sqlite3")) as old:
                old.executescript(db.MIGRATIONS[0] + ";PRAGMA user_version=1;")
                old.execute("INSERT INTO projects(id,name,created) VALUES('p','Old plan',1)")
                old.execute(
                    "INSERT INTO tasks(id,project_id,number,title,position,created,updated) VALUES('t','p',1,'Old task',1,1,1)"
                )
                old.execute("INSERT INTO conversations VALUES('c','Old talk',NULL,1,1)")
                old.execute("INSERT INTO messages(conversation_id,role,content,created) VALUES('c','user','Hello',1)")
                old.execute("INSERT INTO secrets VALUES('s',x'50')")
                old.commit()
            data = db.Database(Path(folder))
            for table in ("projects", "tasks", "conversations", "messages", "secrets"):
                self.assertEqual(data.one(f"SELECT count(*) AS n FROM {table}")["n"], 1, table)
            self.assertEqual(data.one("SELECT title FROM tasks")["title"], "Old task")

    def test_data_from_a_newer_version_is_not_opened(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            with closing(sqlite3.connect(Path(folder) / "astraforge.sqlite3")) as new:
                new.execute("PRAGMA user_version=9999")
            with self.assertRaisesRegex(SystemExit, "newer version"):
                db.Database(Path(folder))


class PersonalCopyTests(unittest.TestCase):
    """A copy that cannot be used is no backup."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.copy = self.folder / "copy.bak"
        made = db.Database(self.folder / "one")
        made.set_setting("appearance", "mine")
        made.backup(self.copy)

    def test_a_copy_comes_back_in_an_empty_folder(self):
        db.Database.restore(self.copy, self.folder / "two")
        self.assertEqual(db.Database(self.folder / "two").setting("appearance"), "mine")
        if os.name != "nt":
            self.assertEqual((self.folder / "two" / "astraforge.sqlite3").stat().st_mode & 0o777, 0o600)

    def test_it_never_replaces_work(self):
        with self.assertRaisesRegex(SystemExit, "holds data already"):
            db.Database.restore(self.copy, self.folder / "one")

    def test_a_file_that_is_no_copy_is_refused(self):
        newer = self.folder / "newer.bak"
        newer.write_bytes(self.copy.read_bytes())
        with closing(sqlite3.connect(newer)) as file:
            file.execute("PRAGMA user_version=9999")
        other = self.folder / "other.bak"
        other.write_bytes(b"hello" * 2000)
        empty = self.folder / "empty.bak"
        empty.write_bytes(b"")
        for file, why in (
            (newer, "newer version"),
            (other, "damaged"),
            (empty, "damaged"),
            (self.folder / "x", "not found"),
        ):
            with self.subTest(file.name), self.assertRaisesRegex(SystemExit, why):
                db.Database.restore(file, self.folder / "three")
            self.assertFalse((self.folder / "three" / "astraforge.sqlite3").exists())

    def test_the_commands(self):
        from unittest.mock import patch

        from astraforge.__main__ import main

        with patch.dict(os.environ, {"ASTRAFORGE_DATA": str(self.folder / "four")}):
            os.environ.pop("ASTRAFORGE_DATABASE", None)
            self.assertEqual(main(["restore", str(self.copy)]), 0)
            self.assertEqual(main(["backup", str(self.folder / "again.bak")]), 0)
        self.assertTrue((self.folder / "again.bak").exists())


@unittest.skipUnless(ON_POSTGRES, "needs ASTRAFORGE_TEST_PG")
class PostgresTests(unittest.TestCase):
    def setUp(self):
        from astraforge import postgres
        from tests.pg import new_database

        self.pg = postgres
        self.owner, self.address = new_database()
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def open(self, owner=True):
        found = self.pg.PostgresDatabase(self.address, self.owner if owner else None, self.folder, size=3)
        self.addCleanup(found.close)
        return found

    def test_two_starts_at_once_prepare_the_tables_once(self):
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda n: self.pg.migrate(self.owner, "af_test_app"), range(4)))
        rows = self.open().rows("SELECT number FROM schema_version ORDER BY number")
        self.assertEqual([r["number"] for r in rows], list(range(1, len(db.MIGRATIONS) + 1)))

    def test_the_app_starts_without_the_owner_once_the_tables_exist(self):
        with self.assertRaisesRegex(SystemExit, "server update"):
            self.open(owner=False)
        self.open()
        self.open(owner=False)

    def test_an_open_link_to_the_database_is_said(self):
        from astraforge.postgres import open_link

        for host, mode, open_ in (
            ("db.example.com", "", True),
            ("db.example.com", "require", True),
            ("db.example.com", "verify-full", False),
            ("", "", False),
            ("/run/postgresql", "", False),
            ("127.0.0.1", "disable", False),
        ):
            with self.subTest(host, mode=mode):
                self.assertEqual(open_link(host, mode), open_)

    def test_a_strong_account_is_refused(self):
        self.pg.migrate(self.owner, "af_test_app")
        with self.assertRaisesRegex(SystemExit, "does not own"):
            self.pg.PostgresDatabase(self.owner, None, self.folder)

    def test_the_app_account_cannot_change_tables_or_history(self):
        import psycopg

        data = self.open()
        with data.write() as open_db:
            log(open_db, "team.created", "something")
        for query in (
            "DROP TABLE tasks",
            "ALTER TABLE tasks ADD COLUMN x TEXT",
            "TRUNCATE activity",
            "DELETE FROM activity",
            "ALTER TABLE activity DISABLE TRIGGER ALL",
            "UPDATE schema_version SET number=0",
            "CREATE TABLE x(a TEXT)",
        ):
            with self.subTest(query), self.assertRaises(psycopg.errors.InsufficientPrivilege), data.write() as open_db:
                open_db.execute(query)
        with psycopg.connect(self.owner) as owner, self.assertRaises(psycopg.errors.IntegrityConstraintViolation):
            owner.execute("DELETE FROM activity")

    def test_the_placeholder_change_leaves_quoted_text_alone(self):
        self.assertEqual(
            self.pg.placeholders("SELECT '?''?' WHERE a=? AND b LIKE '5%'"), "SELECT '?''?' WHERE a=%s AND b LIKE '5%%'"
        )
        self.assertEqual(self.open().rows("SELECT '5%' AS a, '?' AS b"), [{"a": "5%", "b": "?"}])

    def test_unusable_text_is_a_clear_error(self):
        with self.assertRaisesRegex(AppError, "cannot be stored"):
            self.open().set_setting("a", "b\x00c")

    def test_the_translation_leaves_no_sqlite_types(self):
        for script in db.MIGRATIONS:
            self.assertNotRegex(self.pg.translate(script), r"\bREAL\b|\bBLOB\b|RAISE\(|AUTOINCREMENT|COLLATE NOCASE")
