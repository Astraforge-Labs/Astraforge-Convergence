# SPDX-License-Identifier: AGPL-3.0-only
"""Who may use a connection: the same answer for a click, the chat, a job in the background and the database itself."""

import time

from astraforge import access, outside
from astraforge.access import EVERYWHERE
from astraforge.errors import AppError, Forbidden, NotFound
from astraforge.people import BUILT_IN
from tests.test_people import PeopleCase

OKTA = {"connector": "okta", "name": "Directory", "fields": {"domain": "example.okta.com", "token": "t" * 20}}
CODE = {"connector": "github", "name": "Code", "fields": {"token": "x" * 20}}


class ConnectionAccessTests(PeopleCase):
    def setUp(self):
        super().setUp()
        if not self.app.db.shared:
            self.skipTest("The personal edition has one person.")
        self.lea, self.sam, self.dev, self.ivy, self.una = (
            self.person("Lea", ("tech_lead", self.red)),
            self.person("Sam", ("appsec_lead", self.red)),
            self.person("Dev", ("developer", self.red)),
            self.person("Ivy", ("iam_admin", self.red)),
            self.person("Una", ("auditor", self.red)),
        )
        self.code = self.ask(self.lea, "POST", "/api/connections", {**CODE, "team": self.red, "read_only": True})["id"]
        self.okta = self.ask(self.ivy, "POST", "/api/connections", {**OKTA, "team": self.red})["id"]
        self.online(lambda r: (200, [{"profile": {"login": "asha@example.com"}, "id": "1"}]))

    def ask(self, who, method, path, body=None):
        return self.call(self.people.actor(who.id), method, path, body)

    def agree(self, made, who=None):
        return self.ask(who or self.sam, "POST", f"/api/second/{made['waits']}/decide", {"yes": True})

    def allow(self, connection, *entries, who=None, guard=True):
        return self.ask(
            who or self.lea,
            "PUT",
            f"/api/connections/{connection}/access",
            {
                "guard": guard,
                "entries": [dict(zip(("kind", "who", "level", "ends"), e, strict=False)) for e in entries],
            },
        )

    def by_click(self, who):
        """What a page shows, and what a request by hand can do."""
        actor = self.people.actor(who.id)
        if not actor.can("connection.read"):
            return set()
        found = {c["id"] for c in self.ask(who, "GET", "/api/connections") if c["level"]}
        for c in (self.code, self.okta):
            with access.acting_as(actor):
                try:
                    opened = bool(self.app.connectors.get(c))
                except (NotFound, Forbidden):
                    opened = False
            self.assertEqual(opened, c in found, (who.name, c))
        return found

    def by_chat(self, who):
        with access.acting_as(self.people.actor(who.id)):
            return {c["id"] for c in outside.connected(self.app)}

    def sees(self, who):
        self.assertEqual(self.by_click(who), self.by_chat(who), who.name)
        return self.by_chat(who)

    # -- identity tools ----------------------------------------------------------------
    def test_identity_tools_are_only_for_iam_administrators(self):
        self.assertEqual(self.sees(self.ivy), {self.code, self.okta})
        for who in (self.lea, self.sam, self.dev):
            self.assertEqual(self.sees(who), {self.code}, who.name)
            for method, path, body in (
                ("POST", f"/api/connections/{self.okta}/read", {"operation": "users"}),
                ("GET", f"/api/connections/{self.okta}/access", None),
                ("PUT", f"/api/connections/{self.okta}", {"name": "Mine"}),
                ("DELETE", f"/api/connections/{self.okta}", None),
                ("POST", f"/api/connections/{self.okta}/test", None),
            ):
                with self.subTest(who=who.name, path=path), self.assertRaises((NotFound, Forbidden)):
                    self.ask(who, method, path, body)
        self.assertEqual(
            len(self.ask(self.ivy, "POST", f"/api/connections/{self.okta}/read", {"operation": "users"})), 1
        )

    def test_nobody_else_can_set_one_up_or_finds_it_in_the_catalogue(self):
        for who in (self.lea, self.dev):
            with self.assertRaises(Forbidden):
                self.ask(who, "POST", "/api/connections", {**OKTA, "team": self.red, "personal": who is self.dev})
            self.assertNotIn("okta", [c["id"] for c in self.ask(who, "GET", "/api/connectors")])
        self.assertIn("okta", [c["id"] for c in self.ask(self.ivy, "GET", "/api/connectors")])

    def test_the_database_itself_hides_it(self):
        with access.acting_as(self.people.actor(self.dev.id)):
            self.assertEqual([r["id"] for r in self.app.db.rows("SELECT id FROM connections")], [self.code])
        with access.acting_as(self.people.actor(self.ivy.id)):
            self.assertEqual(len(self.app.db.rows("SELECT id FROM connections")), 2)

    def test_one_auditor_may_read_for_a_while(self):
        role = ["role", "qa", "read"]  # an auditor has no right to use connections, so the list alone gives nothing
        self.allow(self.okta, ("person", self.una.id, "read"), role, who=self.ivy)
        self.assertEqual(self.sees(self.una), set())
        self.people.give(self.una.id, "qa", self.red)
        self.allow(self.okta, ("person", self.una.id, "read", time.time() + 3600), who=self.ivy)
        self.assertEqual(self.sees(self.una), {self.code, self.okta})
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("UPDATE connection_access SET ends=?", (time.time() - 1,))
        self.assertEqual(self.sees(self.una), {self.code})

    # -- a list for any connection --------------------------------------------------------
    def test_a_list_keeps_everyone_else_out(self):
        self.allow(self.code, ("role", "appsec_lead", "read"))
        self.assertEqual((self.sees(self.sam), self.sees(self.dev)), ({self.code}, set()))
        shown = self.ask(
            self.lea, "GET", "/api/connections", {"settings": "1"}
        )  # she sets it up, and is not on the list
        self.assertEqual([(c["level"], c["manage"]) for c in shown], [("", True)])
        self.assertEqual(self.by_chat(self.lea), set())
        with self.assertRaisesRegex(Forbidden, "not on its list"):
            self.ask(self.lea, "POST", f"/api/connections/{self.code}/read", {"operation": "repos"})
        self.assertEqual(
            self.ask(self.lea, "GET", f"/api/connections/{self.code}/access")["entries"][0]["name"], "AppSec lead"
        )
        self.agree(self.allow(self.code, guard=False))  # open for everyone again, and so for herself too
        self.assertEqual((self.sees(self.dev), self.sees(self.lea)), ({self.code}, {self.code}))

    def test_reading_is_not_changing(self):
        made = self.ask(self.lea, "PUT", f"/api/connections/{self.code}", {"read_only": False})
        self.agree(made)
        self.people.give(self.dev.id, "devops", self.red)
        write = {"operation": "create_issue", "params": {"owner": "acme", "repo": "pay", "title": "A", "body": "B"}}
        self.allow(self.code, ("person", self.dev.id, "read"))
        with self.assertRaisesRegex(Forbidden, "read through"):
            self.ask(self.dev, "POST", f"/api/connections/{self.code}/prepare", write)
        self.allow(self.code, ("person", self.dev.id, "change"))
        ticket = self.ask(self.dev, "POST", f"/api/connections/{self.code}/prepare", write)
        self.allow(self.code, ("person", self.dev.id, "read"))  # taken away while it waits
        with self.assertRaisesRegex(Forbidden, "read through"):
            self.ask(self.dev, "POST", f"/api/approvals/{ticket['id']}/confirm")

    def test_whoever_gives_themselves_access_needs_a_second_person(self):
        self.allow(self.code, ("role", "appsec_lead", "read"))
        for entries in ([("person", self.lea.id, "read")], [("role", "tech_lead", "change")]):
            with self.subTest(entries):
                made = self.allow(self.code, *entries)
                self.assertIn("waits", made)
                self.assertEqual(self.by_chat(self.lea), set())
                with self.assertRaises(AppError):  # nobody agrees with themselves
                    self.agree(made, self.lea)
        self.assertIn("waits", self.allow(self.code, guard=False))  # opening it for everyone is the same for her
        made = self.allow(self.code, ("person", self.lea.id, "read"))
        self.agree(made)
        self.assertEqual(self.sees(self.lea), {self.code})

    def test_only_people_and_roles_of_this_place(self):
        other = self.person("Bo", ("developer", self.blue))
        for entry in (
            ("person", other.id, "read"),
            ("role", "nothing", "read"),
            ("role", "qa", "own"),
            ("role", "qa", "read", 1),
        ):
            with self.subTest(entry), self.assertRaises(AppError):
                self.allow(self.code, entry)
        with self.assertRaises(NotFound):
            self.allow(self.code, ("role", "qa", "read"), who=other)

    # -- every role, by click and by chat -----------------------------------------------------
    def test_every_role_gets_the_same_by_click_and_by_chat(self):
        self.allow(self.code, ("role", "developer", "read"), ("role", "devops", "change"))
        reads = []
        for role, (name, rights) in BUILT_IN.items():
            who = self.person(name, (role, self.red))
            with self.subTest(role):
                found = self.sees(who) if "connection.use" in rights else self.by_chat(who)
                self.assertEqual(self.okta in found, "connection.identity" in rights)
                self.assertEqual(self.code in found, role in ("developer", "devops"))
                reads.append(self.code in found)
        self.assertEqual(sum(reads), 2)

    def test_it_stands_in_the_history(self):
        self.allow(self.code, ("role", "qa", "read"))
        with access.acting_as(access.SYSTEM):
            row = self.app.db.one(
                "SELECT new_values AS after FROM activity WHERE event='connection.access' ORDER BY id DESC LIMIT 1"
            )
        self.assertIn("QA engineer: read", row["after"])

    def test_every_place_everywhere(self):
        boss = self.person("Boss", ("iam_admin", EVERYWHERE))
        self.assertEqual(self.sees(boss), {self.code, self.okta})


del PeopleCase
