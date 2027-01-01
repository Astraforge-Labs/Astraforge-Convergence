# SPDX-License-Identifier: AGPL-3.0-only
"""Goals that go on for days. Scans are imported results, and the clock is moved by hand."""

import datetime
import json
import time

from astraforge import access
from astraforge.errors import AppError, NotFound
from tests.test_ask import SARIF, AskCase

SOON = str(datetime.date.today() + datetime.timedelta(days=5))


def sarif(silenced=(), without=()):
    """The two problems of the shop. One can be gone, or only silenced."""
    found = json.loads(json.dumps(SARIF))
    run = found["runs"][0]
    run["results"] = [
        {**r, **({"suppressions": [{"kind": "inSource"}]} if r["ruleId"] in silenced else {})}
        for r in run["results"]
        if r["ruleId"] not in without
    ]
    return json.dumps(found)


class GoalCase(AskCase):
    def setUp(self):
        super().setUp()
        self.goals = self.app.part("goals")
        with access.acting_as(self.lea):
            self.app.releases.finish(self.release, {"result": "stopped"})

    def start(self, **data) -> str:
        with access.acting_as(self.lea):
            return self.goals.add({"severity": "critical", "due": SOON, **data})["id"]

    def look(self, goal: str) -> dict:
        with access.acting_as(self.lea):
            self.goals.go_on(goal)
            return self.goals.show(goal)

    def yes(self, shown: dict) -> None:
        plan = next(s["plan"] for s in shown["steps"] if s["plan"])
        done = self.call(self.lea, "POST", f"/api/plans/{plan}/yes")
        self.assertEqual(done["status"], "done", done)

    def ticket(self) -> str:
        with access.acting_as(self.lea):
            return self.app.issues.get(self.issue)["task"]["id"]

    def finish(self, task: str) -> None:
        with access.acting_as(self.ben):
            self.app.projects.move_task(task, 3, None)
        time.sleep(0.01)

    def scan(self, text: str, commit: str = "d" * 40) -> None:
        with access.acting_as(self.lea):
            self.app.cops.import_sarif("acme/shop", "main", text, commit=commit)

    def now(self, shown: dict) -> str:
        return next((s["title"] for s in shown["steps"] if s["state"] == "now"), "")


class MilestoneTests(GoalCase):
    def test_from_the_question_to_the_release(self):
        """Find our critical issues, give them to the owners, prove the fixes, and tell me when we can release."""
        goal = self.start(environment="Live", version="2.5")
        shown = self.look(goal)
        self.assertEqual((shown["state"], self.now(shown)), ("waiting", f"Give them to the owners, due {SOON}"))
        self.assertIn("1 issue found", [e["text"] for e in shown["events"]])
        self.assertEqual(len(shown["steps"]), 6)
        self.yes(shown)
        shown = self.look(goal)
        self.assertEqual(
            (shown["state"], self.now(shown), shown["steps"][2]["note"]),
            ("running", "Wait for the fixes", "0 of 1 are finished"),
        )
        self.finish(self.ticket())
        shown = self.look(goal)
        self.assertEqual(self.now(shown), "Prove the fixes with a new scan")
        self.assertIn("Scan acme/shop again", shown["needs"])

        # The owner has only switched off the warning. That does not count.
        self.scan(sarif(silenced=("R1",)))
        shown = self.look(goal)
        self.assertEqual(shown["steps"][3]["results"][0]["result"], "silenced")
        self.assertIn("switched off", shown["needs"])
        self.yes(shown)
        shown = self.look(goal)
        self.assertEqual(self.now(shown), "Wait for the fixes")
        with access.acting_as(self.lea):
            page = self.app.tickets.page(self.ticket())
        self.assertEqual(page["stage"], 1)
        self.assertIn("The warning was switched off", page["comments"][-1]["text"])

        # A real fix.
        self.finish(self.ticket())
        self.scan(sarif(without=("R1",)), "e" * 40)
        shown = self.look(goal)
        self.assertEqual(shown["steps"][3]["results"][0]["result"], "fixed")
        with access.acting_as(self.lea):
            proof = self.app.proofs.read(shown["steps"][3]["proofs"][0])
        self.assertTrue(proof["valid"])
        self.assertEqual(self.now(shown), "Ask for the release 2.5 to Live")

        # Something stands in the way, until the change for this commit is reviewed.
        self.assertIn("Say yes to ask for the release 2.5", shown["needs"], shown["steps"][4]["note"])
        self.yes(shown)
        shown = self.look(goal)
        self.assertEqual(
            (self.now(shown), shown["steps"][5]["note"], shown["state"]),
            ("A person approves", "The release waits for an approval", "running"),
        )
        with access.acting_as(self.lea):
            release = next(r for r in self.app.releases.overview()["releases"] if r["version"] == "2.5")
        self.assertEqual((release["commit"], release["state"]), ("e" * 40, "asked"))
        boss = self.person("Boss", ("tech_lead", self.red))
        with access.acting_as(boss):
            self.app.releases.decide(release["id"], True)
        shown = self.look(goal)
        self.assertEqual(shown["state"], "done")
        self.assertIn("You can release. Approved by Boss", [e["text"] for e in shown["events"]])
        with access.acting_as(self.lea):
            self.assertIn("reached", self.app.notices.list()["items"][0]["title"])

    def test_nothing_happens_twice(self):
        goal = self.start()
        for _ in range(4):
            shown = self.look(goal)
        with access.acting_as(self.lea):
            self.assertEqual(self.app.db.one("SELECT count(*) AS n FROM plans")["n"], 1)
            self.assertEqual(self.app.db.one("SELECT count(*) AS n FROM tasks WHERE title LIKE 'Fix:%'")["n"], 0)
        self.yes(shown)
        for _ in range(4):
            shown = self.look(goal)
        with access.acting_as(self.lea):
            self.assertEqual(self.app.db.one("SELECT count(*) AS n FROM tasks WHERE title LIKE 'Fix:%'")["n"], 1)
        self.assertEqual(
            len([e for e in shown["events"] if "finished" in e["text"]]), 1
        )  # waiting is written down once

    def test_each_step_goes_on_after_a_restart(self):
        from astraforge.server import App

        goal = self.start()
        self.look(goal)
        again = App(db=self.app.db, protector=self.app.vault.protector if self.app.db.shared else None)
        with access.acting_as(self.lea):
            self.assertEqual(again.part("goals").show(goal)["state"], "waiting")
            self.assertEqual(self.app.db.one("SELECT count(*) AS n FROM plans")["n"], 1)

    def test_a_ticket_that_was_deleted_is_made_again(self):
        goal = self.start()
        self.yes(self.look(goal))
        self.look(goal)
        with access.acting_as(self.lea):
            self.app.projects.delete_task(self.ticket())
        self.assertEqual(self.now(self.look(goal)), f"Give them to the owners, due {SOON}")


class StateTests(GoalCase):
    def state(self, goal, state, who=None):
        return self.call(who or self.lea, "POST", f"/api/goals/{goal}/state", {"state": state})

    def test_pause_go_on_and_stop(self):
        goal = self.start()
        plan = next(s["plan"] for s in self.look(goal)["steps"] if s["plan"])
        self.state(goal, "paused")
        self.assertEqual(self.look(goal)["state"], "paused")
        self.state(goal, "running")
        self.assertEqual(self.look(goal)["state"], "waiting")
        self.state(goal, "stopped")
        with access.acting_as(self.lea):
            self.assertEqual(
                self.app.plans.get(plan)["status"], "refused"
            )  # nothing of it can be started by accident later
        for state in ("running", "paused", "done", "x"):
            with self.subTest(state), self.assertRaises(AppError):
                self.state(goal, state)

    def test_a_no_waits_for_the_person(self):
        goal = self.start()
        plan = next(s["plan"] for s in self.look(goal)["steps"] if s["plan"])
        self.call(self.lea, "POST", f"/api/plans/{plan}/no")
        shown = self.look(goal)
        self.assertEqual((shown["state"], "You said no" in shown["needs"]), ("waiting", True))

    def test_someone_without_access_stops_the_goal(self):
        with access.acting_as(self.ben):
            goal = self.goals.add({"steps": [{"kind": "tickets", "where": {"under": "PAY-1"}}]})["id"]
        with access.acting_as(access.SYSTEM):
            self.goals._all()
        self.people.set_status(self.ben.id, "disabled")
        with access.acting_as(access.SYSTEM):
            self.goals._all()
            row = self.app.db.one("SELECT state,events FROM goals WHERE id=?", goal)
        self.assertEqual(row["state"], "stopped")
        self.assertIn("no access any more", row["events"])

    def test_only_the_owner_until_it_is_shared(self):
        goal = self.start(title="SECRET goal")
        for who in (self.ben, self.eve):
            with self.assertRaises(NotFound):
                self.call(who, "GET", f"/api/goals/{goal}")
            self.assertNotIn("SECRET", json.dumps(self.call(who, "GET", "/api/goals")))
        self.call(self.lea, "POST", f"/api/goals/{goal}/share", {"team": self.red})
        shown = self.call(self.ben, "GET", f"/api/goals/{goal}")
        self.assertEqual((shown["own"], [s["plan"] for s in shown["steps"]]), (False, [None] * 4))
        for method, path, body in (
            ("POST", "/state", {"state": "stopped"}),
            ("PUT", "", {"title": "x"}),
            ("POST", "/share", {}),
        ):
            with self.assertRaises(NotFound):
                self.call(self.ben, method, f"/api/goals/{goal}{path}", body)
        with self.assertRaises(NotFound):
            self.call(self.eve, "GET", f"/api/goals/{goal}")

    def test_other_steps(self):
        with access.acting_as(self.lea):
            goal = self.goals.add(
                {
                    "title": "Epic",
                    "ends": "2020-01-01",
                    "steps": [
                        {"kind": "tickets", "where": {"under": "PAY-1"}},
                        {"kind": "do", "change": {"do": "ticket.comment", "items": ["PAY-1"], "text": "All done"}},
                        {"kind": "until", "date": "2020-01-02"},
                    ],
                }
            )["id"]
        shown = self.look(goal)
        self.assertEqual(shown["steps"][0]["note"], "2 tickets still open")
        self.assertIn("The date 2020-01-01 has passed", [e["text"] for e in shown["events"]])
        for task in (self.task, self.feature):
            self.finish(task)
        shown = self.look(goal)
        self.yes(shown)
        self.assertEqual(self.look(goal)["state"], "done")

    def test_project_goal_tracks_actual_tickets_not_empty_search_results(self):
        with access.acting_as(self.lea):
            goal = self.goals.add(
                {"title": "Finish Payments", "ends": SOON, "steps": [{"kind": "project_done", "project": "PAY"}]}
            )["id"]
        shown = self.look(goal)
        self.assertEqual(shown["state"], "running")
        self.assertIn("remain open", shown["steps"][0]["note"])
        with access.acting_as(self.lea):
            for row in self.app.projects.get(self.project)["tasks"]:
                if row["stage"] < 3:
                    self.app.projects.move_task(row["id"], 3, None)
        self.assertEqual(self.look(goal)["state"], "done")

    def test_project_goal_does_not_count_deleted_or_inaccessible_tickets_as_done(self):
        with access.acting_as(self.lea):
            goal = self.goals.add({"title": "Finish Payments", "steps": [{"kind": "project_done", "project": "PAY"}]})[
                "id"
            ]
            for row in self.app.projects.get(self.project)["tasks"]:
                if row["stage"] < 3:
                    self.app.projects.move_task(row["id"], 3, None)
            self.app.projects.delete(self.project)
        self.assertEqual(self.look(goal)["state"], "waiting")
        with access.acting_as(self.eve), self.assertRaises(AppError):
            self.goals.add({"steps": [{"kind": "project_done", "project_id": self.project}]})

    def test_import_can_create_project_tickets_and_read_only_goal_on_one_yes(self):
        with access.acting_as(self.lea):
            file = self.app.files.add("checklist.csv", b"Title\nReview release\nVerify tests\n")
            plan = self.app.plans.prepare(
                {
                    "do": "plan.import_checklist",
                    "file": 1,
                    "name": "Release readiness",
                    "code": "READY",
                    "track_goal": True,
                },
                {1: ["upload", file["id"], "File", file["name"]]},
            )
            self.assertEqual((plan["status"], plan["total"]), ("waiting", 4))
            self.assertEqual(self.goals.list()["goals"], [])
        done = self.call(self.lea, "POST", f"/api/plans/{plan['id']}/yes")
        self.assertEqual((done["status"], done["done"]), ("done", 4))
        with access.acting_as(self.lea):
            goal = self.goals.list()["goals"][0]["id"]
            project = self.app.db.one("SELECT id FROM projects WHERE code='READY'")["id"]
        self.assertEqual(self.look(goal)["state"], "running")
        with access.acting_as(self.lea):
            for t in self.app.projects.get(project)["tasks"]:
                self.app.projects.move_task(t["id"], 3, None)
        self.assertEqual(self.look(goal)["state"], "done")

    def test_wrong_goals_are_refused_at_the_start(self):
        with access.acting_as(self.lea):
            for data in (
                {"steps": [{"kind": "x"}]},
                {"steps": "x"},
                {"steps": [1]},
                {"steps": [{"kind": "until", "date": "soon"}]},
                {"steps": [{"kind": "tickets", "where": {}}]},
                {"steps": [{"kind": "tickets", "where": {"under": "x"}}]},
                {"steps": [{"kind": "do", "change": {"do": "release.approve"}}]},
                {"steps": [{"kind": "do", "change": {"do": "goal.start"}}]},
                {"severity": "huge"},
                {"environment": "Mars", "version": "1"},
                {"environment": "Live"},
                {"due": "x"},
                {"steps": [{"kind": "until", "date": "2027-01-01"}] * 13},
            ):
                with self.subTest(data), self.assertRaises(AppError):
                    self.goals.add(data)

    def test_the_ai_starts_one_with_a_yes(self):
        with access.acting_as(self.lea):
            plan = self.app.plans.prepare(
                {"do": "goal.start", "severity": "critical", "due": SOON, "environment": "live", "version": "3"}
            )
            self.assertEqual(
                [f[2] for f in plan["changes"][0]["fields"]],
                [
                    "Find the critical issues",
                    f"Give them to the owners, due {SOON}",
                    "Wait for the fixes",
                    "Prove the fixes with a new scan",
                    "Ask for the release 3 to Live",
                    "A person approves",
                ],
            )
            self.assertEqual(self.goals.list()["goals"], [])
        self.call(self.lea, "POST", f"/api/plans/{plan['id']}/yes")
        with access.acting_as(self.lea):
            self.assertEqual(len(self.goals.list()["goals"]), 1)
            self.assertEqual(self.goals.running()[0]["text"], "Find the critical issues")


del AskCase, GoalCase
