# SPDX-License-Identifier: AGPL-3.0-only
import json

from astraforge import access, cops, demo, server
from astraforge.access import EVERYWHERE
from astraforge.errors import AppError, Conflict, Forbidden
from tests.support import AppCase
from tests.test_people import PeopleCase


class DemoTests(AppCase):
    def call(self, method, path, body=None):
        return server.dispatch(self.app, access.LOCAL_PERSON, method, path, body or {})

    def everything(self):
        with access.acting_as(access.SYSTEM):
            tables = ("projects", "tasks", "task_moves", "comments", "sprints", "scans", "findings", "issues", "repo_branches", "test_runs", "test_cases", "applications", "application_repos", "linked_work", "watchers")
            return {t: self.app.db.rows(f"SELECT * FROM {t} ORDER BY 1") for t in tables}

    def test_it_shows_every_part_and_leaves_nothing_behind(self):
        own = self.app.projects.create({"name": "My own"})["id"]
        self.app.projects.add_task(own, {"title": "Mine"})
        before = self.everything()
        made = self.call("POST", "/api/example")
        start = self.call("GET", "/api/home")["start"]
        self.assertEqual((start["example"], start["project"], start["may"]), (True, made["project"], True))
        with self.assertRaises(Conflict):
            self.call("POST", "/api/example")
        totals = self.app.cops.compare(made["before"], made["after"])["totals"]
        self.assertEqual({k: v for k, v in totals.items() if v}, {"fixed": 2, "suppressed": 1, "removed": 1, "open": totals["open"]})
        self.assertGreater(totals["open"], 0)
        with access.acting_as(access.SYSTEM):
            self.app.measures.count(again=True)
        shown = {s["measure"]: s["total"] for s in self.app.measures.read({"measures": "added,done,days_to_done,issues_open,failed_tests", "scope": "team:personal"})["series"]}
        self.assertEqual((shown["added"], shown["done"], shown["failed_tests"]), (18, 10, 25))
        self.assertTrue(shown["days_to_done"] > 1 and shown["issues_open"] >= 4)
        board = self.app.projects.get(made["project"])
        self.assertEqual(len(board["tasks"]), len(demo.TICKETS))
        self.assertEqual([s["state"] for s in board["sprints"]], ["active"])
        covered = {t["number"]: t["state"] for t in self.app.quality.coverage(made["project"])["items"]}
        self.assertEqual((covered[1], covered[11]), ("passed", "failed"))
        self.call("DELETE", "/api/example")
        self.assertEqual(self.everything(), before)
        with self.assertRaises(AppError):
            self.call("DELETE", "/api/example")
        self.assertFalse(self.call("GET", "/api/home")["start"]["example"])

    def test_the_mistakes_in_the_example_are_real(self):
        found = {(f["path"], f["rule"]) for f in cops.scan_files([(p, t.encode()) for p, t in demo.FILES.items()], False)["findings"]}
        self.assertLessEqual({"shop/search.py", "shop/payment.py", "shop/export.py", "shop/tokens.py", ".github/workflows/release.yml"}, {p for p, _ in found})

    def test_the_first_steps_follow_the_work(self):
        done = lambda: {s["id"] for s in self.call("GET", "/api/home")["start"]["steps"] if s["done"]}  # noqa: E731
        self.assertEqual(done(), set())
        self.call("POST", "/api/example")
        self.assertEqual(done(), set())  # the example is not their own work
        self.app.projects.create({"name": "Mine"})
        self.add_model()
        self.assertEqual(done(), {"project", "model"})


class TeamDemoTests(PeopleCase):
    def test_only_for_the_own_team(self):
        lead, dev, other = self.person("Lead", ("tech_lead", self.red)), self.person("Dev", ("developer", self.red)), self.person("Other", ("tech_lead", self.blue))
        self.call(lead, "POST", "/api/example")
        self.assertIn(demo.NAME, json.dumps(self.call(dev, "GET", "/api/projects")))
        self.assertEqual(self.call(other, "GET", "/api/projects"), [])
        with self.assertRaises(Forbidden):
            self.call(dev, "DELETE", "/api/example")
        with self.assertRaisesRegex(AppError, "no example"):
            self.call(other, "DELETE", "/api/example")
        both = self.person("Both", ("tech_lead", self.red), ("tech_lead", self.blue))
        with self.assertRaisesRegex(AppError, "Choose a team"):
            self.call(both, "POST", "/api/example")
        self.call(lead, "DELETE", "/api/example")
        admin = self.person("Ada", ("platform_admin", EVERYWHERE))
        self.assertEqual([s["id"] for s in self.call(admin, "GET", "/api/home")["start"]["steps"]], ["teams"] * self.app.db.shared + ["model", "connection"])
