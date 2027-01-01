# SPDX-License-Identifier: AGPL-3.0-only
"""Runs the real commands against a real PostgreSQL: install, work, back up, restore into an empty database."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from astraforge import access
from astraforge.db import Database
from tests.test_work import SQL


@unittest.skipUnless(
    os.environ.get("ASTRAFORGE_TEST_PG") and shutil.which("pg_dump"), "needs ASTRAFORGE_TEST_PG and pg_dump"
)
class InstallTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.name = Path(folder.name), "af_inst_" + uuid.uuid4().hex[:8]
        self.config = self.folder / "config"
        self.admin = os.environ["ASTRAFORGE_TEST_PG"]

        def drop():
            with psycopg.connect(self.admin, autocommit=True) as db:
                db.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(self.name)))
                for role in ("owner", "app"):
                    db.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(f"{self.name}_{role}")))

        self.drop = drop
        self.addCleanup(drop)

    def run_it(self, *args, fails=False, **env):
        clean = {k: v for k, v in os.environ.items() if not k.startswith("ASTRAFORGE_")}
        done = subprocess.run(
            [sys.executable, "-m", "astraforge", "--config", str(self.config), *map(str, args)],
            env={**clean, **env},
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(bool(done.returncode), fails, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def init(self, **more):
        return self.run_it(
            "server",
            "init",
            "--url",
            "https://a.example.com",
            "--database",
            self.name,
            ASTRAFORGE_POSTGRES_ADMIN=self.admin,
            **more,
        )

    def settings(self):
        text = (self.config / "astraforge.env").read_text() + (self.config / "owner.env").read_text()
        return dict(line.split("=", 1) for line in text.splitlines() if "=" in line and not line.startswith("#"))

    def open(self):
        from astraforge.keys import Envelope, FileKeys
        from astraforge.postgres import PostgresDatabase
        from astraforge.server import App

        app = App(
            self.folder,
            PostgresDatabase(self.settings()["ASTRAFORGE_DATABASE"], None, self.folder, 2),
            Envelope(FileKeys(self.config / "keys.json")),
        )
        self.addCleanup(app.db.close)
        return app

    def fill(self):
        app = self.open()
        with access.acting_as(access.SETUP):
            team = app.people.add_team("Payments", None)["id"]
            person = app.people.add_person("Asha", "asha@example.com")
            app.people.give(person, "tech_lead", team)
        with access.acting_as(app.people.actor(person)):
            app.projects.create({"name": "Rollout"})
            app.connectors.save("github", "GitHub", {"token": "the-saved-key"})
        app.history.seal()
        app.db.close()
        return person

    def test_install_backup_and_restore(self):
        import psycopg

        out = self.init()
        self.assertIn("The server is set up", out)
        settings = self.settings()
        for secret in (settings["ASTRAFORGE_DATABASE"], settings["ASTRAFORGE_DATABASE_OWNER"]):
            self.assertNotIn(re.search(r"password=(\S+)", secret)[1], out)
        if sys.platform != "win32":
            self.assertEqual(
                {p.name: oct(p.stat().st_mode)[-3:] for p in self.config.iterdir()},
                {"astraforge.env": "600", "owner.env": "600", "keys.json": "600"},
            )
        self.assertNotIn("owner", (self.config / "astraforge.env").read_text())
        self.assertIn(
            "exists already",
            self.run_it(
                "server", "init", "--url", "https://b.example.com", fails=True, ASTRAFORGE_POSTGRES_ADMIN=self.admin
            ),
        )
        self.assertIn("Ready to start", self.run_it("server", "check"))
        self.assertIn("up to date", self.run_it("server", "update"))
        person = self.fill()
        file = self.folder / "one.dump"
        self.run_it("backup", file)
        self.assertNotIn(b"the-saved-key", file.read_bytes())
        self.assertIn("exists already", self.run_it("backup", file, fails=True))
        self.assertIn("already has tables", self.run_it("restore", file, fails=True))
        with psycopg.connect(settings["ASTRAFORGE_DATABASE_OWNER"], autocommit=True) as db:
            db.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        broken = self.folder / "broken.dump"
        broken.write_bytes(file.read_bytes()[:-2000])
        self.assertIn("The restore failed", self.run_it("restore", broken, fails=True))
        self.assertIn("all in order", self.run_it("restore", file))  # the failed try left the database empty
        self.assertIn("Ready to start", self.run_it("server", "check"))
        app = self.open()
        with access.acting_as(app.people.actor(person)):
            self.assertEqual([p["name"] for p in app.projects.list()], ["Rollout"])
            self.assertEqual(
                app.vault.get(app.db.one("SELECT secret_ref FROM connections")["secret_ref"]),
                {"token": "the-saved-key"},
            )
            with self.assertRaises(psycopg.Error), app.db.write() as db:
                db.execute("DELETE FROM activity")  # the limits of the app account came back too
        with access.acting_as(access.Actor("x", "X", {})):
            self.assertEqual(app.db.rows("SELECT * FROM projects"), [])

    def test_the_way_back_in_for_a_locked_out_administrator(self):
        self.init()
        person = self.fill()
        app = self.open()
        with access.acting_as(access.SYSTEM), app.db.write() as db:
            db.execute("INSERT INTO credentials VALUES(?,'asha@example.com','x','none',0,0)", (person,))
        self.assertIn("No active person", self.run_it("server", "rescue", "nobody@example.com", fails=True))
        self.assertFalse(app.people.actor(person).can("org.manage"))
        said = self.run_it("server", "rescue", "Asha@example.com")
        secret = re.search(r"#reset=(\S+)", said)[1]
        self.assertTrue(app.people.actor(person).can("org.manage"))
        self.assertTrue(app.accounts.begin_reset(secret, "violet harbour lantern seven"))
        with access.acting_as(access.SYSTEM):
            self.assertEqual(app.db.one("SELECT count(*) AS n FROM activity WHERE event='account.rescued'")["n"], 1)

    def test_an_encrypted_backup(self):
        """The program here only swaps every byte. A real one is age or gpg, and AstraForge treats all of them the same."""
        import psycopg

        self.init()
        self.fill()
        swap = self.folder / "swap.py"
        swap.write_text("import sys\nsys.stdout.buffer.write(bytes(b ^ 90 for b in sys.stdin.buffer.read()))")
        through, file = f"{sys.executable} {swap}", self.folder / "one.sealed"
        self.assertIn(", encrypted", self.run_it("backup", file, "--through", through))
        self.assertNotIn(b"PGDMP", file.read_bytes())
        self.assertNotIn(b"Payments", file.read_bytes())
        for bad in (
            "cat",
            f"{sys.executable} -c 1",
            f"{sys.executable} -c 'import sys;sys.exit(3)'",
            "no-such-program",
        ):
            with self.subTest(bad):
                self.run_it("backup", self.folder / "two.sealed", "--through", bad, fails=True)
                self.assertFalse((self.folder / "two.sealed").exists())
        with psycopg.connect(self.settings()["ASTRAFORGE_DATABASE_OWNER"], autocommit=True) as db:
            db.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        self.run_it("restore", file, fails=True)  # still closed
        cut = self.folder / "cut.sealed"
        cut.write_bytes(file.read_bytes()[:-20])
        self.assertIn("The restore failed", self.run_it("restore", cut, "--through", through, fails=True))
        self.assertRegex(self.run_it("restore", file, "--through", through), r"Restored in \d+ seconds")

    def test_a_restore_with_the_wrong_master_key_says_so(self):
        import psycopg

        self.init()
        self.fill()
        self.run_it("backup", self.folder / "one.dump")
        with psycopg.connect(self.settings()["ASTRAFORGE_DATABASE_OWNER"], autocommit=True) as db:
            db.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        (self.config / "keys.json").unlink()
        self.run_it("keys", "create", self.config / "keys.json")
        self.assertIn("do not open with this master key", self.run_it("restore", self.folder / "one.dump", fails=True))
        self.assertIn("PROBLEM  Saved keys", self.run_it("server", "check", fails=True))

    def test_nothing_is_left_behind_when_the_setup_cannot_start(self):
        self.run_it("server", "init", "--url", "http://a.example.com", fails=True, ASTRAFORGE_POSTGRES_ADMIN=self.admin)
        self.run_it(
            "server",
            "init",
            "--url",
            "https://a.example.com",
            fails=True,
            ASTRAFORGE_POSTGRES_ADMIN="postgresql://nobody:x@127.0.0.1:1/x",
        )
        self.assertFalse(self.config.exists() and any(self.config.iterdir()))
        self.assertIn("cannot be read", self.run_it("server", "check", fails=True))

    def test_a_personal_edition_moves_into_a_team(self):
        from astraforge.server import App

        source = self.folder / "personal"
        with access.acting_as(access.LOCAL_PERSON):
            old = App(source, Database(source))
            shop = old.applications.save({"name": "Shop", "repositories": "o/r"})["id"]
            project = old.projects.create({"name": "My plan", "application": shop})["id"]
            old.projects.add_task(project, {"title": "One", "owner": "You"})
            old.connectors.save("github", "Mine", {"token": "moved-key"})
            old.cops._store(
                "o/r",
                "main",
                "a" * 40,
                {
                    "checks": "x",
                    "problems": [],
                    "paths": ["a.py"],
                    "findings": [
                        {
                            "fingerprint": "f",
                            "rule": "r",
                            "type": "t",
                            "severity": 3,
                            "title": SQL,
                            "advice": "a",
                            "path": "a.py",
                            "line": 1,
                            "context": "",
                            "suppressed": False,
                        }
                    ],
                },
                access.PERSONAL_TEAM,
            )
            talk = old.chat.create(None)["id"]
            with old.db.write() as db:
                db.execute(
                    "INSERT INTO messages(conversation_id,role,content,created) VALUES(?,?,?,1)",
                    (talk, "user", "hello"),
                )
            paper = old.files.add("lease.txt", b"three months", talk)["id"]
        self.init()
        person = self.fill()
        self.assertIn(
            "The team does not exist",
            self.run_it("move", source, "--team", "Other", "--person", "asha@example.com", fails=True),
        )
        self.assertIn("1 projects", self.run_it("move", source, "--team", "payments", "--person", "Asha@example.com"))
        self.assertIn(
            "nothing was moved",
            self.run_it("move", source, "--team", "payments", "--person", "asha@example.com", fails=True),
        )
        app = self.open()
        with access.acting_as(app.people.actor(person)):
            self.assertEqual(sorted(p["name"] for p in app.projects.list()), ["My plan", "Rollout"])
            tasks = app.projects.get(project)["tasks"]
            self.assertEqual([t["owner"] for t in tasks], [app.people.actor(person).name])  # no longer "You"
            self.assertEqual(app.applications.get(shop)["scans"][0]["findings"], 1)
            self.assertEqual(app.chat.get(talk)["messages"][0]["content"], "hello")
            self.assertEqual((app.files.list()[0]["name"], app.files.content(paper)), ("lease.txt", b"three months"))
            mine = next(c for c in app.connectors.list() if c["name"] == "Mine")
            self.assertEqual(
                app.vault.get(app.db.one("SELECT secret_ref FROM connections WHERE id=?", mine["id"])["secret_ref"]),
                {"token": "moved-key"},
            )
            self.assertIn("project.created", json.dumps(app.history.list({"search": "My plan"})))
        app.history.seal()
        self.assertEqual(app.history.check()["problems"], [])

    def test_files_move_to_a_folder(self):
        self.init()
        person = self.fill()
        app, place = self.open(), self.folder / "files"
        with access.acting_as(app.people.actor(person)):
            paper = app.files.add("lease.txt", b"three months")["id"]
        outside = {"ASTRAFORGE_FILES": f"folder:{place}"}
        self.assertIn("OK       Place for files", self.run_it("server", "check", **outside))
        self.assertIn("1 files moved. New files go to: folder.", self.run_it("server", "files", **outside))
        self.assertIn("0 files moved", self.run_it("server", "files", **outside))
        with patch.dict(os.environ, outside):
            self.assertEqual(len([f for f in place.rglob("*") if f.is_file()]), 1)
            again = self.open()
            with access.acting_as(again.people.actor(person)):
                self.assertEqual(again.files.content(paper), b"three months")


if __name__ == "__main__":
    unittest.main()
