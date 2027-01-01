# SPDX-License-Identifier: AGPL-3.0-only
"""Whoever asks another team sees the own request and nothing of the work there."""

from tests.modules import need

need("requests")

import json
import time

from astraforge import access
from astraforge.abilities import Ability
from astraforge.errors import AppError, Conflict, Forbidden, NotFound
from astraforge.modules.requests.service import A_DAY
from tests.test_people import PeopleCase


class Desk(PeopleCase):
    def setUp(self):
        super().setUp()
        self.owner, self.agent = (
            self.person("Olga", ("team_owner", self.red)),
            self.person("Hugo", ("support", self.red)),
        )
        self.carl, self.dev = (
            self.person("Carl", ("executive", self.blue)),
            self.person("Dev", ("developer", self.blue)),
        )
        self.project = self.call(self.owner, "POST", "/api/projects", {"name": "Help", "code": "HLP"})["id"]
        self.desk = self.call(
            self.owner,
            "POST",
            "/api/request-desks",
            {
                "project": self.project,
                "name": "IT support",
                "about": "Laptops",
                "forms": [{"name": "Broken", "asks": ["Which device?"]}, {"name": "Something else"}],
            },
        )["id"]

    def ask(self, who=None, **more):
        return self.call(
            who or self.dev,
            "POST",
            f"/api/requests/{self.desk}",
            {
                "kind": "Broken",
                "title": "No picture",
                "text": "It is dark.",
                "answers": {"Which device?": "Screen 4", "Other": "x"},
                **more,
            },
        )["id"]

    def told(self, who):
        return [(n["kind"], n["title"], n["note"]) for n in self.call(who, "GET", "/api/notifications")["items"]]

    def task(self, request):
        return (
            self.app.db.one("SELECT t.* FROM tasks t JOIN requests r ON r.task_id=t.id WHERE r.id=?", request)
            if not self.app.db.shared
            else self.whole("SELECT t.* FROM tasks t JOIN requests r ON r.task_id=t.id WHERE r.id=?", request)
        )

    def whole(self, query, *values):
        with access.acting_as(access.SYSTEM):
            return self.app.db.one(query, *values)


class RequestTests(Desk):
    def test_a_request_becomes_a_ticket_and_the_two_sides_see_different_things(self):
        request = self.ask()
        task = self.task(request)
        self.assertEqual(
            (
                task["title"],
                "Broken, asked by Dev" in task["description"],
                "Which device? Screen 4" in task["description"],
                "Other" in task["description"],
            ),
            ("No picture", True, True, False),
        )
        self.assertIn(("waiting", "Request: No picture", ""), self.told(self.agent))
        self.call(self.agent, "POST", f"/api/tasks/{task['id']}/comments", {"text": "He breaks everything"})
        mine = self.call(self.dev, "GET", f"/api/requests/{request}")
        self.assertEqual((mine["own"], mine["ticket"], mine["says"]), (True, "", "Waiting"))
        self.assertNotIn("breaks everything", json.dumps(mine))
        with self.assertRaises(NotFound):
            self.call(self.dev, "GET", f"/api/tasks/{task['id']}")
        self.assertIn(task["id"], self.call(self.agent, "GET", f"/api/requests/{request}")["ticket"])

    def test_nobody_else_learns_of_it(self):
        request, seen = self.ask(), []
        for who in (self.carl, self.person("Mia", ("tech_lead", self.blue))):
            self.assertNotIn("No picture", json.dumps(self.call(who, "GET", "/api/requests")))
            for method, path, body in (("GET", "", {}), ("POST", "/words", {"text": "x"}), ("POST", "/withdraw", {})):
                for item in (request, "0" * 32):
                    with self.assertRaises(NotFound) as refused:
                        self.call(who, method, f"/api/requests/{item}{path}", body)
                    seen.append(str(refused.exception))
        self.assertEqual(len(set(seen)), 1, "a request of someone else looks like one that does not exist")

    def test_the_person_hears_of_answers_and_of_the_state(self):
        request = self.ask()
        self.call(self.agent, "POST", f"/api/requests/{request}/words", {"text": "Which cable?"})
        self.assertIn(("request", "No picture", "Which cable?"), self.told(self.dev))
        self.call(self.dev, "POST", f"/api/requests/{request}/words", {"text": "The blue one"})
        self.assertIn("Dev wrote: No picture", [t[1] for t in self.told(self.agent)])
        task = self.task(request)["id"]
        self.call(self.agent, "POST", f"/api/tasks/{task}/move", {"stage": 1})
        self.assertEqual(self.call(self.dev, "GET", f"/api/requests/{request}")["state"], "working")
        self.call(self.agent, "POST", f"/api/tasks/{task}/move", {"stage": 3})
        self.assertEqual([t[2] for t in self.told(self.dev) if t[0] == "request"][:1], ["Done"])
        with self.assertRaises(Conflict):
            self.call(self.dev, "POST", f"/api/requests/{request}/withdraw")

    def test_who_only_watches_the_team_cannot_answer(self):
        request, viewer = self.ask(), self.person("Vic", ("auditor", self.red))
        self.assertFalse(self.call(viewer, "GET", f"/api/requests/{request}")["may"])
        with self.assertRaises(NotFound):
            self.call(viewer, "POST", f"/api/requests/{request}/words", {"text": "x"})

    def test_only_the_team_decides_that_it_takes_requests(self):
        for who, error in ((self.agent, Forbidden), (self.person("Lea", ("tech_lead", self.blue)), NotFound)):
            with self.assertRaises(error):
                self.call(who, "PUT", f"/api/request-desks/{self.desk}", {"name": "Mine"})
        with self.assertRaises(NotFound):
            self.call(
                self.person("Tim", ("tech_lead", self.blue)),
                "POST",
                "/api/request-desks",
                {"project": self.project, "name": "Mine"},
            )
        self.call(self.owner, "PUT", f"/api/request-desks/{self.desk}", {"name": "IT support", "open": False})
        self.assertEqual(self.call(self.dev, "GET", "/api/requests")["desks"], [])
        with self.assertRaises(NotFound):
            self.call(self.dev, "POST", f"/api/requests/{self.desk}", {"kind": "Something else", "title": "x"})

    def test_a_confidential_project_takes_none(self):
        if not self.app.db.shared:
            self.skipTest("nothing is confidential on SQLite")
        secret = self.call(self.owner, "POST", "/api/projects", {"name": "Quiet", "code": "QUI"})["id"]
        self.call(self.owner, "PUT", f"/api/closed/project/{secret}", {"closed": True, "people": []})
        with self.assertRaises(AppError):
            self.call(self.owner, "POST", "/api/request-desks", {"project": secret, "name": "Quiet"})

    def test_limits_and_wrong_forms(self):
        for body in (
            {"kind": "Unknown", "title": "x"},
            {"kind": "Broken", "title": " "},
            {"kind": ["Broken"], "title": "x"},
        ):
            with self.assertRaises(AppError):
                self.call(self.dev, "POST", f"/api/requests/{self.desk}", body)
        for forms in ([], [{"name": ""}], [{"name": "A"}, {"name": "a"}], "x", [{"name": "A", "asks": "x"}], [1]):
            with self.assertRaises(AppError):
                self.call(self.owner, "PUT", f"/api/request-desks/{self.desk}", {"name": "x", "forms": forms})
        for _ in range(A_DAY):
            self.ask()
        with self.assertRaises(AppError):
            self.ask()
        self.ask(self.carl)

    def test_the_chat_sends_one_only_with_a_yes(self):
        if not self.app.db.shared:
            self.skipTest("alone there is no other team")
        from astraforge.abilities import Said

        with access.acting_as(self.dev):
            told = "\n".join(i.text for i in self.app.looks["requests"].find(self.app, {})[0])
            self.assertIn("IT support", told)
            plan = self.app.plans.prepare(
                {"do": "request.send", "to": "it support", "title": "New keyboard"},
                {},
                0,
                said=Said("i need a new keyboard from it support", "i need a new keyboard from it support"),
            )
            self.assertEqual(plan["status"], "waiting")
            self.assertEqual(self.call(self.dev, "GET", "/api/requests")["own"], [])
        self.call(self.dev, "POST", f"/api/plans/{plan['id']}/yes")
        self.assertEqual([r["title"] for r in self.call(self.dev, "GET", "/api/requests")["own"]], ["New keyboard"])

    def test_the_chat_withdraws_only_an_own_one(self):
        from astraforge.modules.requests import withdraw_own

        self.app.plans.abilities.setdefault(
            "request.withdraw", Ability("Withdraw", "app.use", "", withdraw_own, asks="They stop.")
        )
        self.call(self.dev, "POST", f"/api/requests/{self.desk}", {"kind": "Broken", "title": "Old mouse"})
        with access.acting_as(self.carl), self.assertRaises(AppError):
            self.app.plans.prepare({"do": "request.withdraw", "request": "Old mouse"}, {})
        with access.acting_as(self.dev):
            plan = self.app.plans.prepare({"do": "request.withdraw", "request": "mouse"}, {})
        self.call(self.dev, "POST", f"/api/plans/{plan['id']}/yes")
        self.assertEqual(self.call(self.dev, "GET", "/api/requests")["own"][0]["state"], "withdrawn")

    def test_a_ticket_that_is_deleted_leaves_the_request_readable(self):
        request = self.ask()
        self.call(self.owner, "DELETE", f"/api/tasks/{self.task(request)['id']}")
        self.assertEqual(self.call(self.dev, "GET", f"/api/requests/{request}")["title"], "No picture")
        self.assertEqual(self.call(self.agent, "GET", f"/api/requests/{request}")["ticket"], "")
        self.assertLess(time.time() - self.call(self.dev, "GET", "/api/requests")["own"][0]["created"], 60)
