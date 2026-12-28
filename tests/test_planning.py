# SPDX-License-Identifier: AGPL-3.0-only
import datetime
import sqlite3
import tempfile
import unittest
from pathlib import Path

from astraforge import access
from astraforge.db import MIGRATIONS, Database
from astraforge.errors import AppError, Conflict, Forbidden, NotFound
from tests.test_tickets import TicketCase


class PlanningTests(TicketCase):
    def sprint(self, name="S1", **more):
        return self.call(self.asha, "POST", f"/api/projects/{self.project}/sprints", {"name": name, **more})["id"]

    def add(self, title, who=None, project=None, **more):
        return self.call(who or self.asha, "POST", f"/api/projects/{project or self.project}/tasks", {"title": title, **more})["id"]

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
        a, b, c = self.add("a", points=3, owner="Asha Rao", sprint_id=sprint), self.add("b", points=2, sprint_id=sprint), self.add("c", points=1)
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
        self.assertEqual([[t["title"] for t in report[k]] for k in ("finished", "unfinished", "added", "taken_out")], [["a"], ["c"], ["c"], ["b"]])
        self.assertEqual((self.order(sprint), self.order(later)), (["a"], ["c"]))
        self.call(self.ben, "PUT", f"/api/tasks/{a}", {"title": "renamed", "points": 99, "version": self.page(task=a)["version"]})
        kept = next(s for s in self.call(self.ben, "GET", f"/api/projects/{self.project}")["sprints"] if s["id"] == sprint)
        self.assertEqual(kept["end_report"], report)
        for call in (lambda: self.plan(b, sprint), lambda: self.call(self.asha, "PUT", f"/api/sprints/{sprint}", {"name": "x"}), lambda: self.call(self.asha, "DELETE", f"/api/sprints/{sprint}")):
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
        shown = lambda: self.page(self.ben)["needs"][0]  # noqa: E731
        blocked = lambda: next(t["blocked"] for t in self.call(self.ben, "GET", f"/api/projects/{self.project}")["tasks"] if t["id"] == self.task)  # noqa: E731
        self.assertEqual({k: shown()[k] for k in ("id", "project_id", "project", "title", "stage", "due", "number")}, {"id": None, "project_id": None, "project": "Another team", "title": "A ticket of another team", "stage": None, "due": None, "number": None})
        self.assertFalse(blocked())
        self.call(lead, "PUT", f"/api/projects/{theirs}/shares", {"shares": "state"})
        self.assertEqual((shown()["title"], shown()["progress"], shown()["due"], blocked()), ("A ticket of another team", "Not started", None, True))
        self.call(lead, "PUT", f"/api/projects/{theirs}/shares", {"shares": "title"})
        self.assertEqual((shown()["title"], shown()["project"], shown()["due"]), ("Hidden ticket", "Another team", "2027-01-05"))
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
            self.assertEqual([(s["name"], s["state"], s["people"]) for s in db.rows("SELECT * FROM sprints")], [("Sprint 7", "active", '{"Team": 20}')])
            self.assertEqual([(t["title"], t["sprint_id"]) for t in db.rows("SELECT * FROM tasks ORDER BY project_id,rank")], [("a", "p"), ("b", "p"), ("c", None)])
            db.close()


class RuleTests(TicketCase):
    def rule(self, name, trigger, *actions, who=None, **more):
        return self.call(who or self.asha, "POST", f"/api/projects/{self.project}/rules", {"name": name, "trigger": trigger, "actions": [{"do": d, "value": v} for d, v in actions], **more})["id"]

    def run_jobs(self):
        n = 0
        while job := self.app.jobs.claim():
            self.app.jobs.run(job)
            n += 1
            self.assertLess(n, 200, "rules never stop")
        with access.acting_as(access.SYSTEM):
            self.assertEqual(self.app.db.rows("SELECT error FROM jobs WHERE status='dead'"), [])

    def runs(self):
        return [(r["rule"], r["result"]) for r in reversed(self.call(self.asha, "GET", f"/api/projects/{self.project}/rules")["runs"])]

    def move(self, stage, task=None):
        self.call(self.ben, "POST", f"/api/tasks/{task or self.task}/move", {"stage": stage})
        self.run_jobs()

    def test_a_rule_does_its_work_under_its_own_name(self):
        self.rule("Hand over", "moved", ("assign", "Ben Cole"), ("priority", "4"), ("comment", "Please review"), conditions=[{"field": "category", "sign": "is", "value": "2"}])
        self.move(1)
        self.assertEqual(self.runs(), [])
        self.move(2)
        page = self.page()
        self.assertEqual((page["owner"], page["priority"], [c["author"] for c in page["comments"]], page["watchers"]), ("Ben Cole", 4, ["Rule: Hand over"], 0))
        self.assertEqual(self.runs(), [("Hand over", "done")])
        self.assertIn("Rule: Hand over", [e["person"] for e in page["history"]])
        self.assertIn("assigned", self.notices(self.ben))

    def test_a_loop_stops_and_names_the_rule(self):
        self.rule("Forward", "moved", ("move", "s2"), conditions=[{"field": "state", "sign": "is", "value": "s1"}])
        self.rule("Back", "moved", ("move", "s1"), conditions=[{"field": "state", "sign": "is", "value": "s2"}])
        self.move(1)
        self.assertEqual(self.runs(), [("Forward", "done"), ("Back", "done"), ("Forward", "stopped")])

    def test_a_long_chain_stops_too(self):
        for n in range(8):
            self.rule(f"Step {n}", "changed", ("assign", f"Person {n}"), conditions=[{"field": "owner", "sign": "is", "value": f"Person {n - 1}"}] if n else [{"field": "owner", "sign": "is", "value": "Start"}])
        self.call(self.ben, "PUT", f"/api/tasks/{self.task}", {"title": "x", "owner": "Start", "version": 1})
        self.run_jobs()
        self.assertEqual(self.runs(), [(f"Step {n}", "done") for n in range(5)] + [("Step 5", "stopped")])

    def test_many_rules_cannot_flood_a_ticket(self):
        for n in range(8):  # each one starts all the others
            self.rule(f"Step {n}", "commented", ("comment", "again"))
        self.call(self.ben, "POST", f"/api/tasks/{self.task}/comments", {"text": "x"})
        self.run_jobs()
        self.assertEqual(len(self.page()["comments"]), 61)

    def test_a_rule_cannot_do_what_its_owner_cannot(self):
        chief = self.person("Cy", ("scrum_master", self.red))
        self.rule("Old", "moved", ("priority", "4"), who=chief)
        self.people.take(chief.id, "scrum_master", self.red)
        self.move(1)
        self.assertEqual((self.runs(), self.page()["priority"]), ([("Old", "refused")], 2))
        self.people.give(chief.id, "auditor", self.red)
        self.move(2)
        self.assertEqual(self.runs()[-1], ("Old", "refused"))
        with self.assertRaises(Forbidden):
            self.rule("x", "moved", ("priority", "4"), who=self.ben)

    def test_rules_respect_the_board(self):
        self.rule("Finish", "commented", ("move", "s3"))
        design = self.call(self.asha, "GET", f"/api/projects/{self.project}")["design"]
        self.call(self.asha, "PUT", f"/api/projects/{self.project}/design", {**design, "moves": {"s0": ["s1"]}})
        self.call(self.ben, "POST", f"/api/tasks/{self.task}/comments", {"text": "x"})
        self.run_jobs()
        self.assertEqual((self.runs(), self.page()["stage"]), ([("Finish", "failed")], 0))

    def test_linked_work_starts_a_rule_once(self):
        self.rule("Broken", "linked", ("tell", "Ben Cole"), conditions=[{"field": "status", "sign": "contains", "value": "fail"}])
        for _ in range(2):
            self.call(self.asha, "POST", "/api/links", {"tickets": "PAY-1", "kind": "run", "url": "https://ci/1", "status": "failure", "time": 5})
            self.run_jobs()
        self.assertEqual((self.runs(), self.notices(self.ben)), ([("Broken", "done")], ["rule"]))

    def test_each_comparison(self):
        due = lambda n: (datetime.date.today() + datetime.timedelta(days=n)).isoformat()  # noqa: E731
        cases = [("is", "type", "task", True), ("is", "type", "bug", False), ("is_not", "type", "bug", True), ("is_not", "type", "task", False), ("at_least", "priority", "2", True), ("at_least", "priority", "3", False), ("at_most", "priority", "2", True),
                 ("at_most", "priority", "1", False), ("at_least", "due_in", "3", True), ("at_least", "due_in", "4", False), ("at_most", "due_in", "3", True), ("at_most", "due_in", "2", False), ("at_most", "age", "0", True), ("at_least", "age", "1", False)]
        with self.app.db.write() as db:
            db.execute("UPDATE tasks SET due=?,priority=2 WHERE id=?", (due(3), self.task))
        for n, (sign, field, value, _) in enumerate(cases):
            self.rule(f"Rule {n:02}", "moved", ("tell", "owner"), conditions=[{"field": field, "sign": sign, "value": value}])
        self.move(1)
        self.assertEqual(sorted(name for name, _ in self.runs()), [f"Rule {n:02}" for n, case in enumerate(cases) if case[3]])

    def test_every_day(self):
        self.rule("Late", "daily", ("priority", "4"), conditions=[{"field": "due_in", "sign": "at_most", "value": "0"}])
        with self.app.db.write() as db:
            db.execute("UPDATE tasks SET due='2020-01-01'")
        for _ in range(2):
            with access.acting_as(access.SYSTEM):
                self.app.rules.daily()
            self.run_jobs()
        self.assertEqual(self.runs(), [("Late", "done")])

    def test_wrong_rules(self):
        for more in ({"trigger": "x"}, {"name": ""}, {"actions": []}, {"actions": [{"do": "move", "value": "gone"}]}, {"actions": [{"do": "delete", "value": "x"}]}, {"conditions": [{"field": "x", "sign": "is", "value": "1"}]}, {"conditions": [{"field": "age", "sign": "at_least", "value": "x"}]}):
            with self.subTest(more), self.assertRaises(AppError):
                self.call(self.asha, "POST", f"/api/projects/{self.project}/rules", {"name": "R", "trigger": "moved", "actions": [{"do": "comment", "value": "x"}], **more})


del TicketCase
