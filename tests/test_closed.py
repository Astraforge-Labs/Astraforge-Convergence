# SPDX-License-Identifier: AGPL-3.0-only
"""Confidential items, roles in a division, own connections, and handing over when someone leaves."""

import json
import re

from astraforge import access, server
from astraforge.access import EVERYWHERE
from astraforge.errors import AppError, Conflict, Forbidden, NotFound
from astraforge.web import Response
from tests.test_people import PeopleCase

WORD = "Zebrafinch"  # stands only in what is confidential
FINDING = {
    "fingerprint": "f1",
    "rule": "secret-key",
    "type": "Secret",
    "severity": 4,
    "title": f"{WORD} key in the code",
    "advice": "Replace it.",
    "path": "a.py",
    "line": 3,
    "context": "key",
    "suppressed": False,
}


class ClosedCase(PeopleCase):
    def setUp(self):
        super().setUp()
        if not self.app.db.shared:
            self.skipTest("The personal edition has one person.")
        self.lead, self.ben, self.sec, self.sec2, self.audit = (
            self.person(n, (r, self.red))
            for n, r in (
                ("Lead", "tech_lead"),
                ("Ben", "developer"),
                ("Sec", "appsec_lead"),
                ("Sara", "appsec_lead"),
                ("Audit", "auditor"),
            )
        )
        self.admin = self.person("Admin", ("platform_admin", EVERYWHERE))
        self.boss = self.person("Boss", ("tech_lead", EVERYWHERE))
        self.eve = self.person("Eve", ("tech_lead", self.blue))
        self.project = self.call(
            self.lead, "POST", "/api/projects", {"name": "Payments", "code": "PAY", "team": self.red}
        )["id"]
        self.task = self.call(
            self.lead,
            "POST",
            f"/api/projects/{self.project}/tasks",
            {"title": f"{WORD} is leaking", "description": WORD, "owner": "Ben"},
        )["id"]

    def close(self, kind, item, *people, who=None):
        return self.call(
            who or self.lead, "PUT", f"/api/closed/{kind}/{item}", {"closed": True, "people": [p.id for p in people]}
        )

    def scan(self, *findings, branch="main", tool="astraforge-1"):
        with access.acting_as(access.SYSTEM):
            return self.app.cops._store(
                "acme/shop",
                branch,
                "c" * 40,
                {"findings": list(findings), "paths": ["a.py"], "checks": tool, "problems": []},
                self.red,
            )

    def issue(self):
        self.scan(FINDING)
        return self.call(self.sec, "GET", "/api/issues")["issues"][0]["id"]

    def anywhere(self, who, ids, word=WORD) -> list[str]:
        """Every request that only reads, with every id that fits, and whether the word stands in an answer."""
        found = []
        for r in server.ROUTES:
            if r.method != "GET":
                continue
            names = re.findall(r"<(\w+)>", r.path)
            for i in ids if names else [""]:
                path = re.sub(r"<kind>", "ticket", r.path)
                path = re.sub(r"<\w+>", i, path)
                try:
                    answer = self.call(
                        who, "GET", path, {"q": word, "team": self.red, "project": self.project, "text": word}
                    )
                except AppError as exc:
                    answer = str(exc)
                except (KeyError, ValueError, TypeError):
                    continue
                if word in (
                    answer.body.decode("utf-8", "replace")
                    if isinstance(answer, Response)
                    else json.dumps(answer, default=str)
                ):
                    found.append(r.path)
        return found


class ConfidentialTests(ClosedCase):
    def test_only_named_people_see_a_ticket_in_any_answer(self):
        self.call(self.ben, "POST", f"/api/tasks/{self.task}/comments", {"text": f"{WORD} again"})
        self.close("ticket", self.task, self.sec)
        ids = [self.task, self.project, self.red, self.ben.id]
        for who in (self.ben, self.audit, self.admin, self.boss, self.eve, self.sec2):
            with self.subTest(who.name):
                self.assertEqual(self.anywhere(who, ids), [])
                with self.assertRaises((NotFound, Forbidden)):
                    self.call(who, "GET", f"/api/tasks/{self.task}")
                with self.assertRaises((NotFound, Forbidden)):
                    self.call(who, "PUT", f"/api/closed/ticket/{self.task}", {"closed": True, "people": [who.id]})
        for who in (self.lead, self.sec):
            self.assertIn("/api/projects/<id>", self.anywhere(who, ids))
        self.assertEqual(
            {p["name"] for p in self.call(self.sec, "GET", f"/api/closed/ticket/{self.task}")["people"]},
            {"Lead", "Sec"},
        )
        told = [e for e in self.call(self.audit, "GET", "/api/history") if e["event"] == "item.closed"]
        self.assertEqual(
            [(e["target"], e["person"]) for e in told], [("A confidential ticket", "Lead")]
        )  # that it happened is no secret

    def test_nobody_changes_what_they_cannot_see(self):
        self.close("ticket", self.task)
        for method, path, body in (
            ("PUT", f"/api/tasks/{self.task}", {"title": "x", "version": 1}),
            ("DELETE", f"/api/tasks/{self.task}", {}),
            ("POST", f"/api/tasks/{self.task}/move", {"stage": 1}),
            ("POST", f"/api/tasks/{self.task}/comments", {"text": "x"}),
            ("POST", f"/api/tasks/{self.task}/watch", {"on": True}),
        ):
            with self.subTest(path), self.assertRaises(NotFound):
                self.call(self.boss, method, path, body)
        with self.assertRaisesRegex(Conflict, "confidential"):
            self.call(self.boss, "DELETE", f"/api/projects/{self.project}")

    def test_messages_reach_only_named_people(self):
        self.assertEqual([n["kind"] for n in self.call(self.ben, "GET", "/api/notifications")["items"]], ["assigned"])
        self.close("ticket", self.task, self.sec)
        self.assertEqual(self.call(self.ben, "GET", "/api/notifications")["items"], [])  # also what was told before
        self.call(self.lead, "POST", f"/api/tasks/{self.task}/comments", {"text": "@Ben @Sec look"})
        self.assertEqual(self.call(self.ben, "GET", "/api/notifications")["items"], [])
        self.assertEqual([n["kind"] for n in self.call(self.sec, "GET", "/api/notifications")["items"]], ["mentioned"])

    def test_made_confidential_from_the_start(self):
        made = self.call(
            self.lead,
            "POST",
            f"/api/projects/{self.project}/tasks",
            {"title": f"{WORD} two", "owner": "Ben", "confidential": [self.sec.id, self.eve.id]},
        )["id"]
        self.assertEqual(
            {p["name"] for p in self.call(self.sec, "GET", f"/api/closed/ticket/{made}")["people"]}, {"Lead", "Sec"}
        )  # Eve is in another team
        self.assertEqual(
            [n["title"] for n in self.call(self.ben, "GET", "/api/notifications")["items"]], [f"{WORD} is leaking"]
        )

    def test_a_confidential_project_takes_its_tickets_along(self):
        self.close("project", self.project, self.sec)
        for who in (self.ben, self.audit, self.boss, self.admin):
            self.assertEqual(self.anywhere(who, [self.task, self.project, self.red]), [])
            self.assertNotIn(
                "Payments", json.dumps(self.call(who, "GET", "/api/projects")) if who.can("work.read") else ""
            )
        self.assertEqual(len(self.call(self.sec, "GET", f"/api/projects/{self.project}")["tasks"]), 1)
        self.call(self.lead, "PUT", f"/api/closed/project/{self.project}", {"closed": False})
        self.assertEqual(len(self.call(self.ben, "GET", f"/api/projects/{self.project}")["tasks"]), 1)

    def test_in_the_bin_and_back(self):
        self.close("ticket", self.task, self.sec)
        self.call(self.lead, "DELETE", f"/api/tasks/{self.task}")
        self.assertEqual(self.call(self.boss, "GET", "/api/bin"), [])
        item = self.call(self.sec, "GET", "/api/bin")[0]["id"]
        with self.assertRaises(NotFound):
            self.call(self.boss, "POST", f"/api/bin/{item}/restore")
        self.call(self.sec, "POST", f"/api/bin/{item}/restore")
        self.assertEqual(self.anywhere(self.ben, [self.task, self.project]), [])

    def test_a_sprint_report_leaves_it_out(self):
        sprint = self.call(
            self.lead,
            "POST",
            f"/api/projects/{self.project}/sprints",
            {"name": "One", "starts": "2026-01-01", "ends": "2026-01-14"},
        )["id"]
        self.call(self.lead, "POST", f"/api/tasks/{self.task}/plan", {"sprint": sprint})
        self.call(self.lead, "POST", f"/api/sprints/{sprint}/start")
        self.close("ticket", self.task)  # the report of the start knows it already
        self.call(self.boss, "POST", f"/api/sprints/{sprint}/close", {})
        with access.acting_as(access.SYSTEM):
            self.assertNotIn(WORD, json.dumps(self.app.db.rows("SELECT * FROM sprints")))
            self.assertIsNone(
                self.app.db.one("SELECT sprint_id FROM tasks WHERE id=?", self.task)["sprint_id"]
            )  # but it moved on

    def test_an_issue_stays_confidential_in_every_later_scan(self):
        self.close("ticket", self.task)
        issue = self.issue()
        with self.assertRaises(Forbidden):
            self.close("issue", issue, who=self.lead)  # hiding a problem is for those who answer for the risk
        self.close("issue", issue, self.sec2, who=self.sec)
        scans = [
            self.scan(FINDING),
            self.scan(FINDING, branch="other"),
            self.scan({**FINDING, "rule": "sarif", "fingerprint": "f2"}, tool="sarif:other 1"),
        ]
        self.call(self.sec, "POST", "/api/proofs", {"before": scans[0], "after": scans[0]})
        with access.acting_as(access.SYSTEM):
            self.assertNotIn(WORD, json.dumps(self.app.db.rows("SELECT * FROM proofs")))
        lena = self.person("Lena", ("tech_lead", self.red))
        for who in (self.ben, lena, self.audit, self.admin, self.boss):
            with self.subTest(who.name):
                self.assertEqual([p for p in self.anywhere(who, [issue, self.red, *scans[:2]])], [])
        with access.acting_as(access.SYSTEM):
            self.assertEqual(self.app.db.one("SELECT count(*) AS n FROM issues WHERE fingerprint='f1'")["n"], 1)

    def test_a_confidential_issue_still_counts(self):
        issue = self.issue()
        self.set("UPDATE issues SET due='2020-01-01' WHERE id=?", issue)
        ops = self.person("Ops", ("devops", self.red))
        env = self.call(
            ops, "POST", "/api/environments", {"name": "Live", "repo": "acme/shop", "approvals": 0, "team": self.red}
        )["id"]
        self.close("issue", issue, who=self.sec)
        with self.assertRaises(AppError) as seen:
            self.call(
                ops,
                "POST",
                f"/api/releases/{self.call(ops, 'POST', '/api/releases', {'environment': env, 'version': '1', 'commit': 'a' * 40})['id']}/start",
            )
        self.assertIn("1 critical issue is past the deadline", str(seen.exception))
        self.assertNotIn(WORD, str(seen.exception))

    def test_nobody_hides_an_issue_to_decide_alone(self):
        issue = self.issue()
        self.close("issue", issue, who=self.sec)
        with self.assertRaisesRegex(Conflict, "second person"):
            self.call(self.sec, "POST", f"/api/issues/{issue}/mark", {"wrong": True})
        self.close("issue", issue, self.sec2, who=self.sec)
        waits = self.call(self.sec, "POST", f"/api/issues/{issue}/mark", {"wrong": True, "note": WORD})
        self.assertIn("waits", waits)
        with access.acting_as(access.SYSTEM):
            self.assertNotIn(WORD, json.dumps(self.app.db.rows("SELECT * FROM seconds")))
        self.call(self.sec2, "POST", f"/api/second/{waits['waits']}/decide", {"yes": True})
        self.assertEqual(self.call(self.sec, "GET", f"/api/issues/{issue}")["state"], "wrong")

    def test_a_ticket_from_a_confidential_issue_is_confidential(self):
        issue = self.issue()
        self.close("issue", issue, self.sec2, who=self.sec)
        made = self.call(self.sec, "POST", f"/api/issues/{issue}/task", {"project": self.project})
        self.assertEqual(
            {p["name"] for p in self.call(self.sec, "GET", f"/api/closed/ticket/{made['id']}")["people"]},
            {"Sec", "Sara"},
        )

    def test_a_token_decides_nothing_here(self):
        with access.using_token(), self.assertRaises(Forbidden):
            self.close("ticket", self.task)

    def set(self, query, *values):
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute(query, values)


class AreaTests(ClosedCase):
    def test_the_database_keeps_areas_apart_when_the_app_forgets(self):
        self.issue()
        self.call(
            self.lead,
            "POST",
            "/api/environments",
            {"name": "Live", "repo": "acme/shop", "approvals": 1, "team": self.red},
        )
        product, executive = (
            self.person("Product", ("product_owner", self.red)),
            self.person("Total", ("executive", self.red)),
        )
        for who, table, sees in (
            (product, "issues", 0),
            (product, "environments", 0),
            (product, "findings", 0),
            (product, "tasks", 1),
            (executive, "tasks", 0),
            (executive, "issues", 0),
            (executive, "projects", 0),
            (self.sec, "issues", 1),
            (self.lead, "environments", 1),
            (self.eve, "tasks", 0),
        ):
            with self.subTest(f"{who.name} {table}"), access.acting_as(who):
                self.assertEqual(self.app.db.one(f"SELECT count(*) AS n FROM {table}")["n"], sees)

    def test_everything_ends_with_its_part(self):
        self.issue()
        product = self.person("Product", ("product_owner", self.red))
        count = lambda db: db.execute("SELECT count(*) AS n FROM issues").fetchone()["n"]
        with access.acting_as(product), self.app.db.write() as db:
            with self.app.db.everything(db):
                with self.app.db.everything(db):
                    self.assertEqual(count(db), 1)
                self.assertEqual(count(db), 1)
            self.assertEqual(count(db), 0)
            try:
                with self.app.db.everything(db):
                    raise ValueError
            except ValueError:
                self.assertEqual(count(db), 0)


class DivisionTests(ClosedCase):
    def setUp(self):
        super().setUp()
        self.shops = self.call(self.admin, "POST", "/api/divisions", {"name": "Shops"})["id"]
        self.web = self.call(self.admin, "POST", "/api/teams", {"name": "Web", "division": self.shops})["id"]

    def test_a_role_counts_in_every_team_of_the_division(self):
        anna = self.person("Anna")
        self.call(self.admin, "POST", f"/api/teams/{self.shops}/members", {"person": anna.id, "role": "product_owner"})
        later = self.call(self.admin, "POST", "/api/teams", {"name": "Mobile", "division": self.shops})["id"]
        anna = self.people.actor(anna.id)
        self.assertEqual([anna.can("work.manage", t) for t in (self.web, later, self.red)], [True, True, False])
        self.assertIn("Anna", [p["name"] for p in self.people.who_can("work.read", later)])
        self.assertEqual(
            self.call(self.admin, "GET", f"/api/teams/{later}/why", {"person": anna.id, "permission": "work.read"})[0][
                "division"
            ],
            "Shops",
        )
        self.assertEqual(
            [m["name"] for m in self.call(self.admin, "GET", f"/api/teams/{self.shops}/members")], ["Anna"]
        )
        self.call(self.admin, "DELETE", f"/api/teams/{self.shops}/members/{anna.id}/product_owner")
        self.assertFalse(self.people.actor(anna.id).can("work.read", later))

    def test_only_an_administrator_gives_it(self):
        lead = self.person("Weblead", ("tech_lead", self.web))
        for method, path, body in (
            ("GET", "members", {}),
            ("POST", "members", {"person": lead.id, "role": "developer"}),
            ("POST", "invitations", {"name": "X", "email": "x@example.com", "role": "developer"}),
        ):
            with self.subTest(path), self.assertRaises(NotFound):
                self.call(lead, method, f"/api/teams/{self.shops}/{path}", body)

    def test_a_right_for_the_organization_does_not_come_from_a_division(self):
        max_ = self.person("Max")
        self.call(self.admin, "POST", f"/api/teams/{self.shops}/members", {"person": max_.id, "role": "platform_admin"})
        actor = self.people.actor(max_.id)
        self.assertFalse(actor.can("org.manage"))
        with self.assertRaises((Forbidden, NotFound)):
            self.call(actor, "GET", "/api/people")


class OwnConnectionTests(ClosedCase):
    def own(self, who, **more):
        return self.call(
            who,
            "POST",
            "/api/connections",
            {
                "connector": "github",
                "name": "Mine",
                "fields": {"token": "ghp_x"},
                "team": self.red,
                "personal": True,
                **more,
            },
        )["id"]

    def test_nobody_else_sees_or_uses_it(self):
        mine = self.own(self.ben)
        self.assertEqual([c["id"] for c in self.call(self.ben, "GET", "/api/connections")], [mine])
        for who in (self.lead, self.boss, self.admin):
            with self.subTest(who.name):
                self.assertEqual(self.call(who, "GET", "/api/connections"), [])
                for method, path in (("POST", "/read"), ("POST", "/test"), ("DELETE", "")):
                    with self.assertRaises((NotFound, Forbidden)):
                        self.call(who, method, f"/api/connections/{mine}{path}", {"operation": "repos"})
        self.call(self.ben, "DELETE", f"/api/connections/{mine}")

    def test_the_right_for_one_is_not_the_right_for_the_other(self):
        with self.assertRaises((Forbidden, NotFound)):
            self.own(self.ben, personal=False)
        with self.assertRaises((Forbidden, NotFound)):
            self.own(self.sec)  # reads through the connections of the team
        shared = self.own(self.lead, personal=False)
        with self.assertRaises(Forbidden):
            self.call(self.ben, "DELETE", f"/api/connections/{shared}")


class HandOverTests(ClosedCase):
    def test_work_goes_on_when_someone_leaves(self):
        shared = self.call(
            self.lead,
            "POST",
            "/api/connections",
            {"connector": "github", "name": "Team", "fields": {"token": "ghp_a"}, "team": self.red},
        )["id"]
        mine = self.call(
            self.lead,
            "POST",
            "/api/connections",
            {"connector": "github", "name": "Mine", "fields": {"token": "ghp_b"}, "team": self.red, "personal": True},
        )["id"]
        self.close("ticket", self.task)
        with self.assertRaisesRegex(Conflict, "still works here"):
            self.call(self.admin, "POST", f"/api/people/{self.lead.id}/hand-over", {"to": self.sec.id})
        self.call(self.admin, "PUT", f"/api/people/{self.lead.id}", {"status": "disabled"})
        owns = self.call(self.admin, "GET", f"/api/people/{self.lead.id}/owns")
        self.assertEqual((owns["connections"], owns["personal"], owns["confidential"]), (1, 1, 1))
        second = self.person("Admin two", ("access_admin", EVERYWHERE))
        waits = self.call(self.admin, "POST", f"/api/people/{self.lead.id}/hand-over", {"to": self.sec.id})["waits"]
        self.call(second, "POST", f"/api/second/{waits}/decide", {"yes": True})
        self.assertEqual(self.call(self.sec, "GET", f"/api/tasks/{self.task}")["title"], f"{WORD} is leaking")
        with access.acting_as(access.SYSTEM):
            self.assertEqual(self.app.db.one("SELECT owner FROM connections WHERE id=?", shared)["owner"], "Sec")
            self.assertIsNone(self.app.db.one("SELECT 1 AS x FROM connections WHERE id=?", mine))
            self.assertNotIn(
                WORD, json.dumps(self.app.db.rows("SELECT * FROM activity WHERE event='person.handed_over'"))
            )

    def test_no_administrator_gets_in_with_the_sign_in_of_someone_else(self):
        self.person("Admin two", ("access_admin", EVERYWHERE))
        self.close("ticket", self.task, self.ben)
        self.assertIn("waits", self.call(self.admin, "POST", f"/api/people/{self.ben.id}/reset"))
        mine = self.call(
            self.lead,
            "POST",
            "/api/connections",
            {"connector": "github", "name": "Mine", "fields": {"token": "ghp_b"}, "team": self.red, "personal": True},
        )["id"]
        with self.assertRaisesRegex(AppError, "belongs to one person"):
            self.call(self.lead, "POST", f"/api/connections/{mine}/repositories", {"repo": "acme/shop"})

    def test_no_administrator_gets_confidential_items(self):
        self.close("ticket", self.task)
        root = self.person("Root", ("platform_admin", EVERYWHERE), ("tech_lead", EVERYWHERE))
        self.call(root, "PUT", f"/api/people/{self.lead.id}", {"status": "disabled"})
        self.call(root, "POST", f"/api/people/{self.lead.id}/hand-over", {"to": root.id})
        with self.assertRaises(NotFound):
            self.call(root, "GET", f"/api/tasks/{self.task}")


del PeopleCase
