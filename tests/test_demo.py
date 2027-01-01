# SPDX-License-Identifier: AGPL-3.0-only
"""The demonstration in docs/demo, and the first steps in the app, which holds no invented data."""

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from astraforge import access, cops, server
from astraforge.access import EVERYWHERE
from astraforge.db import Database
from astraforge.home import CORE
from tests.support import AppCase
from tests.test_people import PeopleCase

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("demo_shop", ROOT / "docs/demo/shop.py")
shop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shop)


class CleanAppTests(unittest.TestCase):
    def test_the_app_holds_no_invented_work(self):
        """Whoever installs AstraForge gets an empty workspace. Examples belong in docs/ and tests/."""
        self.assertFalse((ROOT / "astraforge/demo.py").exists())
        for path in (ROOT / "astraforge").rglob("*"):
            if path.suffix in (".py", ".js", ".html"):
                text = path.read_text("utf-8")
                for bad in (
                    r"Online shop",
                    r"example/online-shop",
                    r"/api/example\b",
                    r"Asha Rao|Ben Cole|Lena Ortiz|Sam Whitlock|Priya Nair",
                    r"(?i)lorem ipsum",
                    r"(?i)invented shop",
                ):
                    self.assertIsNone(re.search(bad, text), f"{path.name}: {bad}")

    def test_a_new_workspace_is_empty(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            app = server.App(Path(folder))
            self.addCleanup(app.db.close)
            for table in (
                "projects",
                "tasks",
                "applications",
                "scans",
                "issues",
                "models",
                "connections",
                "conversations",
                "test_runs",
                "releases",
            ):
                self.assertEqual(app.db.one(f"SELECT count(*) AS n FROM {table}")["n"], 0, table)


class DemoTests(AppCase):
    def test_it_shows_every_part(self):
        made = shop.fill(self.app)
        totals = self.app.cops.compare(made["before"], made["after"])["totals"]
        self.assertEqual(
            {k: v for k, v in totals.items() if v}, {"fixed": 2, "suppressed": 1, "removed": 1, "open": totals["open"]}
        )
        self.assertGreater(totals["open"], 0)
        board = self.app.projects.get(made["project"])
        self.assertEqual(len(board["tasks"]), len(shop.TICKETS))
        self.assertEqual([s["state"] for s in board["sprints"]], ["active"])
        covered = {t["number"]: t["state"] for t in self.app.quality.coverage(made["project"])["items"]}
        self.assertEqual((covered[1], covered[11]), ("passed", "failed"))
        if "reports" in self.app.parts:
            shown = {
                s["measure"]: s["total"]
                for s in self.app.part("reports").read(
                    {"measures": "added,done,days_to_done,issues_open,failed_tests", "scope": "team:personal"}
                )["series"]
            }
            self.assertEqual((shown["added"], shown["done"], shown["failed_tests"]), (17, 10, 25))
            self.assertTrue(shown["days_to_done"] > 1 and shown["issues_open"] >= 4)

    def test_the_mistakes_in_it_are_real(self):
        found = {
            (f["path"], f["rule"])
            for f in cops.scan_files([(p, t.encode()) for p, t in shop.FILES.items()], False)["findings"]
        }
        self.assertLessEqual(
            {"shop/search.py", "shop/payment.py", "shop/export.py", "shop/tokens.py", ".github/workflows/release.yml"},
            {p for p, _ in found},
        )

    def test_the_own_workspace_is_never_opened(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            own, demo = Path(folder) / "own", Path(folder) / "demo"
            code = "import runpy, sys; from astraforge import server; server.serve = lambda port, browser: print('serves', server.App().db.folder) or 0; sys.argv = ['shop.py', '--no-browser', '--folder', sys.argv[1]]; runpy.run_path(sys.argv.pop() and 'docs/demo/shop.py', run_name='__main__')"
            code = code.replace("sys.argv.pop() and 'docs/demo/shop.py'", "'docs/demo/shop.py'")
            run = lambda: subprocess.run(
                [sys.executable, "-c", code, str(demo)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                env={**os.environ, "ASTRAFORGE_DATA": str(own), "PYTHONPATH": str(ROOT)},
                timeout=120,
            )
            done = run()
            self.assertEqual(done.returncode, 0, done.stderr[-1500:])
            self.assertIn(f"serves {demo.resolve()}", done.stdout)
            self.assertFalse(own.exists())
            kept = Database(demo)
            self.assertEqual(kept.one("SELECT count(*) AS n FROM projects")["n"], 1)
            kept.close()
            again = run()
            self.assertEqual((again.returncode, "is not empty" in again.stderr), (1, True))


class FirstStepsTests(AppCase):
    def test_they_follow_the_work(self):
        done = lambda: {
            s["id"]
            for s in server.dispatch(self.app, access.LOCAL_PERSON, "GET", "/api/home", {})["steps"]
            if s["done"]
        }
        self.assertEqual(done(), set())
        self.app.projects.create({"name": "Mine"})
        self.add_model()
        self.assertEqual(done(), {"project", "model"})


class TeamStepsTests(PeopleCase):
    def test_each_person_gets_their_own(self):
        lead, admin = self.person("Lead", ("tech_lead", self.red)), self.person("Ada", ("platform_admin", EVERYWHERE))
        self.assertIn("project", [s["id"] for s in self.call(lead, "GET", "/api/home")["steps"]])
        self.assertEqual(
            [s["id"] for s in self.call(admin, "GET", "/api/home")["steps"] if s["id"] in CORE],
            ["teams"] * self.app.db.shared + ["model", "connection"],
        )


del PeopleCase
