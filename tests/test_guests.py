# SPDX-License-Identifier: AGPL-3.0-only
"""Roles for one project, and managers who see only totals."""

import time

from astraforge import access
from astraforge.access import EVERYWHERE, LEVELS
from astraforge.errors import AppError, Conflict, Forbidden, NotFound
from astraforge.server import ROUTES
from tests.test_people import PeopleCase


class GuestTests(PeopleCase):
    def setUp(self):
        super().setUp()
        if not self.app.db.shared:
            self.skipTest("The personal edition has one person.")
        self.lea, self.dev, self.gil = (
            self.person("Lea", ("tech_lead", self.red)),
            self.person("Dev", ("developer", self.red)),
            self.person("Gil"),
        )
        with access.acting_as(self.lea):
            self.pay, self.other = (
                self.app.projects.create({"name": n, "team": self.red})["id"] for n in ("Pay", "Other")
            )
            self.task, self.hidden = (
                self.app.projects.add_task(p, {"title": f"Ticket of {p[:4]}"})["id"] for p in (self.pay, self.other)
            )

    def ask(self, who, method, path, body=None):
        return self.call(self.people.actor(who.id), method, path, body)

    def join(self, level="work", **more):
        self.ask(self.lea, "POST", f"/api/projects/{self.pay}/guests", {"person": self.gil.id, "level": level, **more})

    def test_a_guest_sees_one_project_and_nothing_else(self):
        self.assertFalse(self.people.actor(self.gil.id).can("app.use"))
        self.join()
        self.assertEqual([p["id"] for p in self.ask(self.gil, "GET", "/api/projects")], [self.pay])
        self.assertEqual(self.ask(self.gil, "GET", f"/api/tasks/{self.task}")["id"], self.task)
        made = self.ask(self.gil, "POST", f"/api/projects/{self.pay}/tasks", {"title": "From outside"})["id"]
        self.ask(self.gil, "POST", f"/api/tasks/{made}/comments", {"text": "@Lea please look"})
        for method, path in (
            ("GET", f"/api/projects/{self.other}"),
            ("GET", f"/api/tasks/{self.hidden}"),
            ("POST", f"/api/projects/{self.other}/tasks"),
        ):
            with self.assertRaises(NotFound):
                self.ask(self.gil, method, path, {"title": "x"})
        with access.acting_as(
            self.people.actor(self.gil.id)
        ):  # the database itself shows nothing else, whatever a check in the app forgets
            for table in (
                "scans",
                "issues",
                "releases",
                "connections",
                "models",
                "applications",
                "shelves",
                "test_runs",
                "changes",
            ):
                self.assertEqual(self.app.db.rows(f"SELECT 1 AS x FROM {table}"), [], table)
            self.assertEqual({r["id"] for r in self.app.db.rows("SELECT id FROM projects")}, {self.pay})
        with self.assertRaises((Forbidden, NotFound)):
            self.ask(self.gil, "DELETE", f"/api/tasks/{made}")

    def test_each_level_gives_what_it_says(self):
        may = {"see": (0, 0), "comment": (1, 0), "work": (1, 1), "lead": (1, 1)}
        for level, (comment, change) in may.items():
            self.join(level)
            for able, method, path, body in (
                (comment, "POST", f"/api/tasks/{self.task}/comments", {"text": "Hi"}),
                (
                    change,
                    "PUT",
                    f"/api/tasks/{self.task}",
                    {"title": "New", "version": self.ask(self.lea, "GET", f"/api/tasks/{self.task}")["version"]},
                ),
            ):
                if able:
                    self.ask(self.gil, method, path, body)
                else:
                    with self.assertRaises(Forbidden):
                        self.ask(self.gil, method, path, body)
        self.assertEqual(self.people.actor(self.gil.id).rights, {})
        for _, rights in LEVELS.values():
            self.assertTrue(rights <= {"app.use", "work.read", "work.comment", "work.edit", "work.plan"})

    def test_every_list_is_empty_or_refused_for_a_guest(self):
        """Every address that only reads and needs no record. Nothing of the team may be in an answer."""
        with access.acting_as(self.lea):
            self.app.projects.add_task(self.other, {"title": "SECRET plan"})
        self.join("lead")
        seen = 0
        for r in ROUTES:
            if r.method == "GET" and "<" not in r.path:
                try:
                    answer = self.ask(self.gil, "GET", r.path, {"q": "SECRET", "text": "SECRET"})
                except AppError:
                    continue
                seen += 1
                text = repr(answer.body if hasattr(answer, "body") else answer)
                for word in ("SECRET", self.other, self.hidden):
                    self.assertNotIn(word, text, r.path)
        self.assertGreater(seen, 15)

    def test_the_parts_for_the_company_are_closed(self):
        self.join()
        for path in ("/api/feedback", "/api/requests", "/api/mailbox", "/api/goals", "/api/talk", "/api/talk/people"):
            if any(r.path == path for r in ROUTES):
                with self.assertRaisesRegex(Forbidden, "one project", msg=path):
                    self.ask(self.gil, "GET", path)
        self.assertFalse(
            {"requests", "mailbox", "goals", "talk"}
            & {m["id"] for m in self.ask(self.gil, "GET", "/api/status")["modules"]}
        )

    def test_it_ends(self):
        with self.assertRaises(AppError):
            self.join(ends=time.time() - 5)
        self.join(ends=time.time() + 60)
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("UPDATE guests SET ends=?", (time.time() - 1,))
        self.assertFalse(self.people.actor(self.gil.id).can("app.use"))
        with access.acting_as(
            access.Actor(self.gil.id, "Gil", {}, {self.red: frozenset({"work.read"})})
        ):  # an old session cannot read either
            self.assertEqual(self.app.db.rows("SELECT id FROM projects"), [])
        self.join()
        self.ask(self.lea, "DELETE", f"/api/projects/{self.pay}/guests/{self.gil.id}")
        with self.assertRaises(Forbidden):
            self.ask(self.gil, "GET", "/api/projects")

    def test_who_may_add_one(self):
        for who in (self.dev, self.gil):
            with self.assertRaises((Forbidden, NotFound)):
                self.ask(who, "POST", f"/api/projects/{self.pay}/guests", {"person": self.gil.id, "level": "work"})
        with self.assertRaises(Conflict):
            self.ask(self.lea, "POST", f"/api/projects/{self.pay}/guests", {"person": self.dev.id, "level": "work"})
        with self.assertRaises(AppError):
            self.join("team.manage")
        eve = self.person("Eve", ("tech_lead", self.blue))
        for method, path in (
            ("GET", f"/api/projects/{self.pay}/guests"),
            ("DELETE", f"/api/projects/{self.pay}/guests/{self.gil.id}"),
        ):
            with self.assertRaises(NotFound):
                self.ask(eve, method, path)

    def test_confidential_items_stay_hidden_until_someone_names_the_guest(self):
        self.join()
        with access.acting_as(self.lea):
            self.app.closed.set("ticket", self.task, True, [])
        with self.assertRaises(NotFound):
            self.ask(self.gil, "GET", f"/api/tasks/{self.task}")
        with access.acting_as(self.lea):
            self.app.closed.set("ticket", self.task, True, [self.gil.id])
        self.assertEqual(self.ask(self.gil, "GET", f"/api/tasks/{self.task}")["id"], self.task)
        for method, path, body in (
            ("PUT", f"/api/closed/ticket/{self.task}", {"closed": True, "people": []}),
            ("POST", f"/api/projects/{self.pay}/tasks", {"title": "x", "confidential": [self.gil.id]}),
        ):
            with self.assertRaises(Forbidden):  # and a guest hides nothing from the team
                self.ask(self.gil, method, path, body)

    def test_a_guest_hears_about_this_project_only(self):
        self.join()
        for task in (self.task, self.hidden):
            self.ask(self.lea, "POST", f"/api/tasks/{task}/comments", {"text": "@Gil have a look"})
        self.assertEqual(
            [n["place"] for n in self.ask(self.gil, "GET", "/api/notifications")["items"]],
            [f"orchestrator/{self.pay}/ticket/{self.task}"],
        )
        self.ask(self.lea, "PUT", f"/api/tasks/{self.task}", {"title": "x", "owner": "Gil", "version": 1})
        with access.acting_as(self.lea):
            self.assertEqual(
                self.app.db.one("SELECT owner_id FROM tasks WHERE id=?", self.task)["owner_id"], self.gil.id
            )

    def test_a_role_in_the_team_counts_for_each_of_its_projects(self):
        self.join()
        with access.acting_as(self.lea):
            self.people.give(self.gil.id, "developer", self.red)
        actor = self.people.actor(self.gil.id)
        self.assertEqual((actor.guest, actor.can("code.read", self.red)), ({}, True))

    def test_an_invitation_for_one_project(self):
        ada = self.person("Ada", ("platform_admin", EVERYWHERE), ("tech_lead", self.red))
        made = self.ask(
            ada,
            "POST",
            f"/api/projects/{self.pay}/guests",
            {"name": "Pat", "email": "pat@partner.example", "level": "comment"},
        )
        self.assertEqual(len(self.ask(self.lea, "GET", f"/api/projects/{self.pay}/guests")["waiting"]), 1)
        actor = self.people.actor(self.people.accept(made["secret"]))
        self.assertEqual(
            (actor.rights, actor.can("work.comment", self.red), actor.can("team.read", self.red)), ({}, True, False)
        )
        waits = self.ask(
            self.lea,
            "POST",
            f"/api/projects/{self.pay}/guests",
            {"name": "Quin", "email": "quin@partner.example", "level": "see"},
        )
        self.assertIn("waits", waits)  # nobody but an administrator makes accounts alone
        with access.acting_as(access.SETUP):
            self.people.take(ada.id, "tech_lead", self.red)
        made = self.ask(
            ada, "POST", f"/api/second/{waits['waits']}/decide", {"yes": True}
        )  # who agrees need not see the project
        self.assertTrue(self.people.actor(self.people.accept(made["secret"])).can("work.read", self.red))

    def test_a_manager_can_be_kept_to_totals(self):
        max_ = self.person("Max", ("manager", self.red))
        self.assertTrue(self.ask(max_, "GET", f"/api/tasks/{self.task}"))
        with self.assertRaises(Forbidden):
            self.ask(max_, "PUT", f"/api/teams/{self.red}/totals-only", {"on": False})
        self.ask(self.lea, "PUT", f"/api/teams/{self.red}/totals-only", {"on": True})
        with self.assertRaises((Forbidden, NotFound)):
            self.ask(max_, "GET", f"/api/tasks/{self.task}")
        actor = self.people.actor(max_.id)
        self.assertEqual(
            (actor.can("report.read", self.red), [p["name"] for p in self.people.who_can("work.read", self.red)]),
            (True, ["Dev", "Lea"]),
        )
        with access.acting_as(actor):
            self.assertEqual(self.app.db.rows("SELECT id FROM tasks"), [])
        self.assertEqual(self.ask(self.dev, "GET", f"/api/tasks/{self.task}")["id"], self.task)  # only managers


class WriteTests(PeopleCase):
    def setUp(self):
        super().setUp()
        if not self.app.db.shared:
            self.skipTest("The personal edition has one person.")
        self.lea, self.sam, self.pia = (
            self.person("Lea", ("tech_lead", self.red)),
            self.person("Sam", ("appsec_lead", self.red)),
            self.person("Pia", ("developer", self.red)),
        )

    def ask(self, who, method, path, body=None):
        return self.call(self.people.actor(who.id), method, path, body)

    def connect(self, who, **more):
        return self.ask(
            who,
            "POST",
            "/api/connections",
            {"connector": "github", "name": "Code", "team": self.red, "fields": {"token": "x" * 20}, **more},
        )

    def state(self, connection):
        with access.acting_as(self.lea):
            row = self.app.connectors.get(connection)
        return row["read_only"], row["allowed"]

    def agree(self, made, yes=True):
        return self.ask(self.sam, "POST", f"/api/second/{made['waits']}/decide", {"yes": yes})

    def test_it_only_reads_until_someone_agrees(self):
        made = self.connect(self.lea, allowed=["acme/pay"])
        self.assertEqual(self.state(made["id"]), (True, ["acme/pay"]))
        with self.assertRaises(AppError):
            self.ask(self.lea, "POST", f"/api/second/{made['waits']}/decide", {"yes": True})
        self.agree(made)
        self.assertEqual(self.state(made["id"]), (False, ["acme/pay"]))
        wider = self.ask(self.lea, "PUT", f"/api/connections/{made['id']}", {"allowed": ["acme/pay", "acme/shop"]})
        self.assertEqual(self.state(made["id"]), (False, ["acme/pay"]))
        self.agree(wider, False)
        self.assertEqual(self.state(made["id"]), (False, ["acme/pay"]))
        self.assertNotIn(
            "waits",
            self.ask(self.lea, "PUT", f"/api/connections/{made['id']}", {"allowed": ["acme/pay"], "name": "Same"}),
        )

    def test_reading_and_own_ones_need_nobody(self):
        self.assertNotIn("waits", self.connect(self.lea, read_only=True))
        self.assertNotIn("waits", self.connect(self.pia, personal=True))

    def test_an_old_question_does_not_open_a_changed_connection(self):
        made = self.connect(self.lea)
        self.ask(self.lea, "PUT", f"/api/connections/{made['id']}", {"allowed": ["acme/one"], "read_only": True})
        with self.assertRaises(Conflict):
            self.agree(made)
        self.assertEqual(self.state(made["id"]), (True, ["acme/one"]))

    def test_a_saved_key_never_goes_to_another_address(self):
        made = self.ask(
            self.lea,
            "POST",
            "/api/connections",
            {
                "connector": "jira",
                "name": "Work",
                "team": self.red,
                "read_only": True,
                "fields": {"site": "acme", "email": "a@example.com", "token": "k"},
            },
        )
        with self.assertRaisesRegex(AppError, "Only the key"):
            self.ask(self.lea, "PUT", f"/api/connections/{made['id']}", {"fields": {"site": "attacker"}})
