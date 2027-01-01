# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import need

need("rules")

import datetime

from astraforge import access
from astraforge.errors import AppError, Forbidden
from tests.test_tickets import TicketCase


class RuleTests(TicketCase):
    def rule(self, name, trigger, *actions, who=None, **more):
        return self.call(
            who or self.asha,
            "POST",
            f"/api/projects/{self.project}/rules",
            {"name": name, "trigger": trigger, "actions": [{"do": d, "value": v} for d, v in actions], **more},
        )["id"]

    def run_jobs(self):
        n = 0
        while job := self.app.jobs.claim():
            self.app.jobs.run(job)
            n += 1
            self.assertLess(n, 200, "rules never stop")
        with access.acting_as(access.SYSTEM):
            self.assertEqual(self.app.db.rows("SELECT error FROM jobs WHERE status='dead'"), [])

    def runs(self):
        return [
            (r["rule"], r["result"])
            for r in reversed(self.call(self.asha, "GET", f"/api/projects/{self.project}/rules")["runs"])
        ]

    def move(self, stage, task=None):
        self.call(self.ben, "POST", f"/api/tasks/{task or self.task}/move", {"stage": stage})
        self.run_jobs()

    def test_a_rule_does_its_work_under_its_own_name(self):
        self.rule(
            "Hand over",
            "moved",
            ("assign", "Ben Cole"),
            ("priority", "4"),
            ("comment", "Please review"),
            conditions=[{"field": "category", "sign": "is", "value": "2"}],
        )
        self.move(1)
        self.assertEqual(self.runs(), [])
        self.move(2)
        page = self.page()
        self.assertEqual(
            (page["owner"], page["priority"], [c["author"] for c in page["comments"]], page["watchers"]),
            ("Ben Cole", 4, ["Rule: Hand over"], 0),
        )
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
            self.rule(
                f"Step {n}",
                "changed",
                ("assign", f"Person {n}"),
                conditions=[{"field": "owner", "sign": "is", "value": f"Person {n - 1}"}]
                if n
                else [{"field": "owner", "sign": "is", "value": "Start"}],
            )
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
        self.rule(
            "Broken",
            "linked",
            ("tell", "Ben Cole"),
            conditions=[{"field": "status", "sign": "contains", "value": "fail"}],
        )
        for _ in range(2):
            self.call(
                self.asha,
                "POST",
                "/api/links",
                {"tickets": "PAY-1", "kind": "run", "url": "https://ci/1", "status": "failure", "time": 5},
            )
            self.run_jobs()
        self.assertEqual((self.runs(), self.notices(self.ben)), ([("Broken", "done")], ["rule"]))

    def test_each_comparison(self):
        due = lambda n: (datetime.date.today() + datetime.timedelta(days=n)).isoformat()
        cases = [
            ("is", "type", "task", True),
            ("is", "type", "bug", False),
            ("is_not", "type", "bug", True),
            ("is_not", "type", "task", False),
            ("at_least", "priority", "2", True),
            ("at_least", "priority", "3", False),
            ("at_most", "priority", "2", True),
            ("at_most", "priority", "1", False),
            ("at_least", "due_in", "3", True),
            ("at_least", "due_in", "4", False),
            ("at_most", "due_in", "3", True),
            ("at_most", "due_in", "2", False),
            ("at_most", "age", "0", True),
            ("at_least", "age", "1", False),
        ]
        with self.app.db.write() as db:
            db.execute("UPDATE tasks SET due=?,priority=2 WHERE id=?", (due(3), self.task))
        for n, (sign, field, value, _) in enumerate(cases):
            self.rule(
                f"Rule {n:02}", "moved", ("tell", "owner"), conditions=[{"field": field, "sign": sign, "value": value}]
            )
        self.move(1)
        self.assertEqual(
            sorted(name for name, _ in self.runs()), [f"Rule {n:02}" for n, case in enumerate(cases) if case[3]]
        )

    def test_every_day(self):
        self.rule("Late", "daily", ("priority", "4"), conditions=[{"field": "due_in", "sign": "at_most", "value": "0"}])
        with self.app.db.write() as db:
            db.execute("UPDATE tasks SET due='2020-01-01'")
        for _ in range(2):
            with access.acting_as(access.SYSTEM):
                self.app.part("rules").daily()
            self.run_jobs()
        self.assertEqual(self.runs(), [("Late", "done")])

    def test_wrong_rules(self):
        for more in (
            {"trigger": "x"},
            {"name": ""},
            {"actions": []},
            {"actions": [{"do": "move", "value": "gone"}]},
            {"actions": [{"do": "delete", "value": "x"}]},
            {"conditions": [{"field": "x", "sign": "is", "value": "1"}]},
            {"conditions": [{"field": "age", "sign": "at_least", "value": "x"}]},
        ):
            with self.subTest(more), self.assertRaises(AppError):
                self.call(
                    self.asha,
                    "POST",
                    f"/api/projects/{self.project}/rules",
                    {"name": "R", "trigger": "moved", "actions": [{"do": "comment", "value": "x"}], **more},
                )


del TicketCase
