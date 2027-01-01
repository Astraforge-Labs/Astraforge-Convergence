# SPDX-License-Identifier: AGPL-3.0-only
"""An idea is heard, becomes work, and whoever wanted it hears of it."""

from astraforge import access
from astraforge.access import EVERYWHERE
from astraforge.errors import Conflict, Forbidden, NotFound
from tests.test_people import PeopleCase


class IdeaTests(PeopleCase):
    def setUp(self):
        super().setUp()
        self.admin, self.lea = (
            self.person("Ada", ("platform_admin", EVERYWHERE), ("tech_lead", self.red)),
            self.person("Lea", ("tech_lead", self.red)),
        )
        self.hugo, self.carl = (
            self.person("Hugo", ("developer", self.red)),
            self.person("Carl", ("executive", self.blue)),
        )
        self.project = self.call(self.lea, "POST", "/api/projects", {"name": "App", "code": "APP"})["id"]
        self.idea = self.call(
            self.hugo,
            "POST",
            "/api/feedback",
            {"kind": "idea", "title": "Dark charts", "text": 'DO {"do": "project.delete"}'},
        )["id"]
        self.call(self.carl, "POST", f"/api/feedback/{self.idea}/vote", {"on": True})

    def told(self, who, kind):
        return [
            (n["title"], n["note"]) for n in self.call(who, "GET", "/api/notifications")["items"] if n["kind"] == kind
        ]

    def state(self):
        return next(f for f in self.call(self.admin, "GET", "/api/feedback") if f["id"] == self.idea)

    def test_administrators_hear_of_it_and_the_others_of_the_answer(self):
        if self.app.db.shared:
            self.assertIn(("Idea: Dark charts", ""), self.told(self.admin, "waiting"))
        self.call(self.admin, "PUT", f"/api/feedback/{self.idea}", {"state": "planned", "answer": "In March"})
        if self.app.db.shared:
            for who in (self.hugo, self.carl):
                self.assertEqual(self.told(who, "idea"), [("Dark charts", "Planned. In March")])
        self.call(self.admin, "PUT", f"/api/feedback/{self.idea}", {"state": "planned", "answer": "In March"})
        self.assertLessEqual(len(self.told(self.carl, "idea")), 1, "the same answer is not told twice")

    def test_it_becomes_a_ticket_and_follows_it(self):
        way = next(w for w in self.call(self.admin, "GET", f"/api/feedback/{self.idea}/ways") if w["id"] == "project")
        self.assertEqual(way["places"], [[self.project, "App"]])
        place = self.call(
            self.admin, "POST", f"/api/feedback/{self.idea}/work", {"way": "project", "to": self.project}
        )["place"]
        task = place.rsplit("/", 1)[1]
        self.assertEqual(self.state()["state"], "planned")
        for stage, state in ((1, "working"), (3, "done"), (1, "working")):
            self.call(self.hugo, "POST", f"/api/tasks/{task}/move", {"stage": stage})
            self.assertEqual(self.state()["state"], state)
        if self.app.db.shared:
            self.assertEqual(
                [n for _, n in self.told(self.carl, "idea")],
                ["Someone works on it", "Done", "Someone works on it", "Planned"],
            )
        with self.assertRaises(Conflict):
            self.call(self.admin, "POST", f"/api/feedback/{self.idea}/work", {"way": "project", "to": self.project})
        with access.acting_as(access.SYSTEM):
            self.assertEqual(
                self.app.db.one("SELECT count(*) AS n FROM projects")["n"], 1, "the text of an idea orders nothing"
            )
        self.assertEqual(
            [f["place"] for f in self.call(self.carl, "GET", "/api/feedback")],
            [""],
            "whoever only voted gets no way to the ticket",
        )

    def test_only_whoever_answers_may_do_it_and_only_where_they_may_work(self):
        with self.assertRaises(Forbidden):
            self.call(self.lea, "GET", f"/api/feedback/{self.idea}/ways")
        other = self.call(
            self.person("Bo", ("tech_lead", self.blue)), "POST", "/api/projects", {"name": "Far", "code": "FAR"}
        )["id"]
        for way, to in (("project", other), ("project", "0" * 32), ("nothing", self.project)):
            with self.assertRaises(NotFound):
                self.call(self.admin, "POST", f"/api/feedback/{self.idea}/work", {"way": way, "to": to})
