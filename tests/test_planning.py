# SPDX-License-Identifier: AGPL-3.0-only
import sqlite3
import tempfile
import unittest
from pathlib import Path

from astraforge.db import MIGRATIONS, Database
from astraforge.errors import Conflict, Forbidden, NotFound
from tests.test_tickets import TicketCase


class PlanningTests(TicketCase):
    def sprint(self, name="S1", **more):
        return self.call(self.asha, "POST", f"/api/projects/{self.project}/sprints", {"name": name, **more})["id"]

    def add(self, title, who=None, project=None, **more):
        return self.call(
            who or self.asha, "POST", f"/api/projects/{project or self.project}/tasks", {"title": title, **more}
        )["id"]

    def plan(self, task, sprint=None, before=None):
        self.call(self.asha, "POST", f"/api/tasks/{task}/plan", {"sprint": sprint, "before": before})

    def order(self, sprint=None):
        tasks = self.call(self.asha, "GET", f"/api/projects/{self.project}")["tasks"]
        return [t["title"] for t in sorted(tasks, key=lambda t: (t["rank"], t["number"])) if t["sprint_id"] == sprint]

    def test_order_in_the_backlog_and_in_sprints(self):
        a, b, c = (self.add(t) for t in "abc")
        self.plan(c, before=a)
        self.plan(b, before=self.task)
        self.assertEqual(self.order(), ["b", "Fix the login", "c", "a"])
        sprint = self.sprint()
        self.plan(a, sprint)
        self.plan(b, sprint, before=a)
        self.assertEqual((self.order(sprint), self.order()), (["b", "a"], ["Fix the login", "c"]))
        for _ in range(60):  # until no room is left between two neighbours
            self.plan(c, sprint, before=a)
            self.plan(b, sprint, before=a)
        self.assertEqual(self.order(sprint), ["c", "b", "a"])

    def test_a_sprint_from_start_to_report(self):
        sprint, later = self.sprint(people={"Asha Rao": 5, "Ben Cole": 3, "": 9}), self.sprint("S2")
        a, b, c = (
            self.add("a", points=3, owner="Asha Rao", sprint_id=sprint),
            self.add("b", points=2, sprint_id=sprint),
            self.add("c", points=1),
        )
        report = self.call(self.asha, "POST", f"/api/sprints/{sprint}/start")
        self.assertEqual((report["points"], report["capacity"], len(report["tickets"])), (5, 8, 2))
        with self.assertRaisesRegex(Conflict, "Close S1 first"):
            self.call(self.asha, "POST", f"/api/sprints/{later}/start")
        self.plan(c, sprint)
        self.plan(b)
        self.call(self.ben, "POST", f"/api/tasks/{a}/move", {"stage": 3})
        self.assertEqual(self.app.projects.list()[0]["sprint"], "S1")
        report = self.call(self.asha, "POST", f"/api/sprints/{sprint}/close", {"to": later})
        self.assertEqual((report["planned"], report["done"], report["people"]), (5, 3, {"Asha Rao": 3}))
        self.assertEqual(
            [[t["title"] for t in report[k]] for k in ("finished", "unfinished", "added", "taken_out")],
            [["a"], ["c"], ["c"], ["b"]],
        )
        self.assertEqual((self.order(sprint), self.order(later)), (["a"], ["c"]))
        self.call(
            self.ben,
            "PUT",
            f"/api/tasks/{a}",
            {"title": "renamed", "points": 99, "version": self.page(task=a)["version"]},
        )
        kept = next(
            s for s in self.call(self.ben, "GET", f"/api/projects/{self.project}")["sprints"] if s["id"] == sprint
        )
        self.assertEqual(kept["end_report"], report)
        for call in (
            lambda: self.plan(b, sprint),
            lambda: self.call(self.asha, "PUT", f"/api/sprints/{sprint}", {"name": "x"}),
            lambda: self.call(self.asha, "DELETE", f"/api/sprints/{sprint}"),
        ):
            with self.assertRaises(Conflict):
                call()
        with self.assertRaises(Forbidden):
            self.call(self.ben, "POST", f"/api/sprints/{later}/start")

    def test_a_dependency_shows_only_what_the_other_team_allows(self):
        lead = self.person("Lee", ("tech_lead", self.blue))
        both = self.person("Pat", ("developer", self.red), ("developer", self.blue))
        theirs = self.call(lead, "POST", "/api/projects", {"name": "Hidden plan"})["id"]
        needed = self.add("Hidden ticket", lead, theirs, due="2027-01-05")
        with self.assertRaises(NotFound):
            self.call(self.ben, "POST", f"/api/tasks/{self.task}/needs", {"other": needed})
        link = self.call(both, "POST", f"/api/tasks/{self.task}/needs", {"other": needed})["id"]
        shown = lambda: self.page(self.ben)["needs"][0]
        blocked = lambda: next(
            t["blocked"]
            for t in self.call(self.ben, "GET", f"/api/projects/{self.project}")["tasks"]
            if t["id"] == self.task
        )
        self.assertEqual(
            {k: shown()[k] for k in ("id", "project_id", "project", "title", "stage", "due", "number")},
            {
                "id": None,
                "project_id": None,
                "project": "Another team",
                "title": "A ticket of another team",
                "stage": None,
                "due": None,
                "number": None,
            },
        )
        self.assertFalse(blocked())
        self.call(lead, "PUT", f"/api/projects/{theirs}/shares", {"shares": "state"})
        self.assertEqual(
            (shown()["title"], shown()["progress"], shown()["due"], blocked()),
            ("A ticket of another team", "Not started", None, True),
        )
        self.call(lead, "PUT", f"/api/projects/{theirs}/shares", {"shares": "title"})
        self.assertEqual(
            (shown()["title"], shown()["project"], shown()["due"]), ("Hidden ticket", "Another team", "2027-01-05")
        )
        self.assertEqual(self.page(both)["needs"][0]["project"], "Hidden plan")
        self.assertEqual(self.page(lead, needed)["needed_by"][0]["title"], "A ticket of another team")
        self.call(lead, "POST", f"/api/tasks/{needed}/move", {"stage": 3})
        self.assertFalse(blocked())
        with self.assertRaisesRegex(Conflict, "wait for each other"):
            self.call(both, "POST", f"/api/tasks/{needed}/needs", {"other": self.task})
        with self.assertRaises(NotFound):
            self.call(lead, "DELETE", f"/api/needs/{link}")
        self.call(self.ben, "DELETE", f"/api/needs/{link}")
        self.assertEqual(self.page(self.ben)["needs"], [])


class UpgradeTests(unittest.TestCase):
    def test_a_sprint_from_an_older_version_keeps_its_tickets(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            old = sqlite3.connect(Path(folder) / "astraforge.sqlite3")
            for script in MIGRATIONS[:13]:
                old.executescript(script)
            old.executescript("""PRAGMA user_version=13; INSERT INTO projects(id,name,sprint,capacity,created) VALUES('p','P','Sprint 7',20,1),('q','Q','',0,1);
                INSERT INTO tasks(id,project_id,number,title,position,created,updated) VALUES('b','p',2,'b',1,1,1),('a','p',1,'a',2,1,1),('c','q',1,'c',1,1,1)""")
            old.close()
            db = Database(Path(folder))
            self.assertEqual(
                [(s["name"], s["state"], s["people"]) for s in db.rows("SELECT * FROM sprints")],
                [("Sprint 7", "active", '{"Team": 20}')],
            )
            self.assertEqual(
                [(t["title"], t["sprint_id"]) for t in db.rows("SELECT * FROM tasks ORDER BY project_id,rank")],
                [("a", "p"), ("b", "p"), ("c", None)],
            )
            db.close()


del TicketCase
