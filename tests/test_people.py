# SPDX-License-Identifier: AGPL-3.0-only
import datetime
import json
import os
import re
import time
import unittest

from astraforge import access, people, server
from astraforge.access import EVERYWHERE, OWN, PERMISSIONS, Actor
from astraforge.errors import AppError, Conflict, Forbidden, NotFound
from tests.modules import facts
from tests.support import AppCase

CAN = {  # the reviewed table: what each role may do, beyond opening the app and seeing the team
    "executive": "report.read report.security report.release application.read model.read model.use ai.change",
    "manager": "report.read report.security report.release model.read model.use ai.change goal.run application.read work.read work.comment",
    "product_owner": "report.read report.release model.read model.use ai.change goal.run application.read work.read work.comment work.edit work.delete work.plan work.manage",
    "scrum_master": "report.read model.read model.use ai.change goal.run application.read work.read work.comment work.edit work.delete work.plan work.manage",
    "developer": "model.read model.use ai.change goal.run application.read work.read work.comment work.edit work.delete connection.read connection.use connection.own code.read code.edit code.publish scan.read scan.run pipeline.read release.ask",
    "qa": "model.read model.use ai.change goal.run application.read work.read work.comment work.edit work.delete connection.read connection.use code.read pipeline.read",
    "devops": "model.read model.use ai.change goal.run application.read work.read work.comment work.edit work.delete connection.read connection.use connection.own connection.change code.read code.edit code.publish scan.read scan.run pipeline.read pipeline.run change.review release.ask release.manage release.emergency",
    "tech_lead": "team.manage access.review report.read history.read evidence.read model.read model.use ai.change goal.run model.manage application.read application.manage work.read work.comment work.edit work.delete work.plan work.manage work.remove connection.read connection.use connection.own connection.change connection.manage code.read code.edit code.publish scan.read scan.run pipeline.read pipeline.run change.review release.ask release.approve release.manage release.emergency",
    "app_lead": "team.manage access.review report.read report.security report.release history.read evidence.read model.read model.use ai.change goal.run application.read application.manage work.read work.comment work.edit work.delete work.plan work.manage work.remove connection.read connection.use code.read scan.read pipeline.read release.ask release.approve",
    "champion": "model.read model.use ai.change goal.run application.read work.read work.comment work.edit work.delete connection.read connection.use code.read scan.read scan.run",
    "appsec_lead": "report.read report.security report.release history.read evidence.read model.read model.use ai.change goal.run application.read application.manage work.read work.comment work.edit work.delete connection.read connection.use code.read scan.read scan.run risk.approve pipeline.read change.review",
    "cloud_reviewer": "model.read model.use ai.change goal.run application.read work.read connection.read connection.use code.read scan.read pipeline.read change.review",
    "auditor": "model.read model.use report.read report.security report.release history.read history.export evidence.read evidence.export application.read work.read scan.read pipeline.read",
    "investigator": "application.read case.manage",
    "compliance": "model.read model.use access.review report.read report.security report.release history.read history.export evidence.read evidence.export application.read work.read work.comment scan.read pipeline.read ai.change",
    "intern": "model.read model.use ai.change application.read work.read work.comment work.edit code.read code.edit",
    "support": "model.read model.use ai.change goal.run application.read work.read work.comment work.edit work.delete",
    "team_owner": "team.manage access.review report.read model.read model.use ai.change goal.run application.read work.read work.comment work.edit work.delete work.plan work.manage",
    "partner": "work.read work.comment work.edit",
    "access_admin": "model.read model.use ai.change org.manage org.roles org.signin team.manage access.review history.read history.export",
    "member": "model.read model.use",
    "iam_admin": "application.read model.read work.read model.use ai.change goal.run work.comment connection.read connection.use connection.change connection.manage connection.own connection.identity history.read",
    "integration_owner": "app.ai model.read model.manage application.read connection.read connection.manage",
    "platform_admin": "model.read model.use ai.change app.manage app.system app.ai org.manage org.roles org.signin team.manage access.review history.read history.export model.read model.manage application.read application.manage connection.read connection.manage",
}

# Read before anyone has signed in, or only by services for administrators. They hold no work and no readable key.
OPEN_TABLES = {
    "ai_limits",
    "api_clients",
    "guests",
    "identities",
    "identity_providers",
    "invitations",
    "memberships",
    "role_mappings",
    "scim_members",
    "scim_users",
}


class PeopleCase(AppCase):
    def setUp(self):
        super().setUp()
        self.people = self.app.people
        self.red, self.blue = (self.people.add_team(n, None)["id"] for n in ("Red", "Blue"))

    def person(self, name, *roles) -> Actor:
        """roles: (role, team) pairs"""
        who = self.people.add_person(name, f"{name.lower().replace(' ', '.')}@example.com")
        for role, team in roles:
            self.people.give(who, role, team)
        return self.people.actor(who)

    def call(self, who, method, path, body=None):
        return server.dispatch(self.app, who, method, path, body or {})


class RoleTests(PeopleCase):
    def test_each_role_against_each_permission(self):
        self.assertEqual(set(CAN), set(people.BUILT_IN))
        self.assertEqual(len(CAN), 24)
        for role, text in CAN.items():
            allowed = set(text.split()) | {"app.use", *(["team.read"] if role != "member" else [])}
            who = self.person(role.title().replace("_", ""), (role, self.red))
            for permission in PERMISSIONS:
                with self.subTest(f"{role} {permission}"):
                    self.assertEqual(who.can(permission, self.red), permission in allowed)
                    self.assertFalse(who.can(permission, self.blue))

    def test_rights_removed_during_a_session_end_with_the_next_request(self):
        who = self.person("Asha", ("developer", self.red))
        self.call(who, "GET", "/api/projects")
        self.people.take(who.id, "developer", self.red)
        with self.assertRaises(Forbidden):
            self.call(self.people.actor(who.id), "GET", "/api/projects")
        self.people.set_status(who.id, "disabled")
        self.assertIsNone(self.people.actor(who.id))

    def test_a_role_with_an_end_date_ends(self):
        who = self.people.add_person("Audit", "audit@example.com")
        self.people.give(who, "auditor", self.red, ends=time.time() + 0.2)
        self.assertTrue(self.people.actor(who).can("history.read", self.red))
        time.sleep(0.25)
        self.assertFalse(self.people.actor(who).can("history.read", self.red))
        with self.assertRaises(AppError):
            self.people.give(who, "auditor", self.red, ends=time.time() - 1)

    def test_nobody_can_give_more_than_they_have(self):
        lead, other = self.person("Lead", ("tech_lead", self.red)), self.person("New")
        with access.acting_as(lead):
            self.people.give(other.id, "developer", self.red)
            for role, team, error in (
                ("platform_admin", self.red, Forbidden),
                ("app_lead", self.red, Forbidden),
                ("developer", self.blue, NotFound),
                ("developer", EVERYWHERE, NotFound),
            ):
                with self.subTest(f"{role} {team}"), self.assertRaises(error):
                    self.people.give(other.id, role, team)
                with self.subTest(f"invite {role} {team}"), self.assertRaises(error):
                    self.people.invite("X", "x@example.com", role, team)

    def test_somebody_new_starts_with_only_their_own_things(self):
        boss = self.person("Boss", ("platform_admin", EVERYWHERE))
        lead = self.person("Lead", ("tech_lead", self.red))
        with access.acting_as(lead), self.assertRaises(Forbidden):  # it is nobody's team
            self.people.invite("Nia", "nia@example.com", "member", OWN)
        with access.acting_as(boss):
            with self.assertRaisesRegex(AppError, "Choose a team for this role"):
                self.people.invite("Nia", "nia@example.com", "developer", OWN)
            secret = self.people.invite("Nia", "nia@example.com", "member", OWN)["secret"]
        nia = self.people.actor(self.people.accept(secret))
        self.assertEqual(nia.rights, {OWN: frozenset({"app.use", "model.read", "model.use"})})
        for method, path, body in (
            ("GET", "/api/home", None),
            ("POST", "/api/todos", {"text": "My first note"}),
            ("GET", "/api/conversations", None),
            ("GET", "/api/my-files", None),
        ):
            with self.subTest(path):
                self.call(nia, method, path, body)
        for path in (
            "/api/projects",
            "/api/connections",
            "/api/issues",
            "/api/releases",
            "/api/people",
            "/api/history",
        ):
            with self.subTest(path), self.assertRaises((Forbidden, NotFound)):
                self.call(nia, "GET", path)
        self.people.give(nia.id, "developer", self.red)  # from then on also what the role gives there
        self.assertTrue(self.people.actor(nia.id).can("work.edit", self.red))

    def test_two_rights_that_should_be_apart_are_named(self):
        who = self.person("Asha", ("developer", self.red))
        self.assertIsNone(self.people.give(who.id, "qa", self.red))
        said = self.people.give(who.id, "cloud_reviewer", self.red)["conflicts"]
        self.assertEqual(said, ["Asha now publishes code and decides about changes, in Red"])
        self.assertIsNone(self.people.give(who.id, "cloud_reviewer", self.blue))  # apart in different teams
        found = {p["name"]: p["conflicts"] for p in self.people.everyone()}
        self.assertEqual(found["Asha"], ["publishes code and decides about changes, in Red"])

    def test_custom_roles(self):
        role = self.people.save_role("Release helper", ["app.use", "team.read", "pipeline.read"])["id"]
        who = self.person("Rita", (role, self.red))
        self.assertTrue(who.can("pipeline.read", self.red))
        self.people.save_role("Release helper", ["app.use"], role)
        self.assertFalse(self.people.actor(who.id).can("pipeline.read", self.red))
        for bad in ([], ["made.up"], "app.use", None):
            with self.assertRaises(AppError):
                self.people.save_role("Bad", bad)
        with self.assertRaisesRegex(AppError, "Copy it"):
            self.people.save_role("Developer", ["org.manage"], "developer")
        with self.assertRaises(Conflict):
            self.people.save_role("Developer", ["app.use"])
        with self.assertRaises(Conflict):
            self.people.remove_role(role)
        self.people.take(who.id, role, self.red)
        self.people.remove_role(role)

    def test_why_someone_has_access(self):
        who = self.person(
            "Asha",
            ("developer", self.red),
            ("champion", self.red),
            ("appsec_lead", EVERYWHERE),
            ("developer", self.blue),
        )
        self.assertEqual(
            {(r["role"], r["everywhere"]) for r in self.people.why(who.id, "scan.run", self.red)},
            {("Developer", False), ("Security champion", False), ("AppSec lead", True)},
        )
        self.assertEqual(self.people.why(who.id, "pipeline.run", self.red), [])

    def test_the_last_administrator_stays(self):
        first = self.person("One", ("platform_admin", EVERYWHERE))
        for attempt in (
            lambda: self.people.take(first.id, "platform_admin", EVERYWHERE),
            lambda: self.people.set_status(first.id, "disabled"),
        ):
            with self.assertRaisesRegex(Conflict, "last platform administrator"):
                attempt()
        self.person("Two", ("platform_admin", EVERYWHERE))
        self.people.take(first.id, "platform_admin", EVERYWHERE)

    def test_invitations_work_once_and_only_while_the_inviter_may_give_the_role(self):
        lead = self.person("Lead", ("tech_lead", self.red))
        with access.acting_as(lead):
            one, two = (self.people.invite("New", "new@example.com", "developer", self.red)["secret"] for _ in range(2))
        self.assertNotIn(one, json.dumps(self.app.db.rows("SELECT * FROM invitations")))
        who = self.people.actor(self.people.accept(one))
        self.assertEqual(
            (who.name, who.can("code.edit", self.red), who.can("code.edit", self.blue)), ("New", True, False)
        )
        for bad in (one, "guess", ""):
            with self.assertRaises(NotFound):
                self.people.accept(bad)
        self.people.take(lead.id, "tech_lead", self.red)
        before = len(self.people.everyone())
        with self.assertRaises(AppError):
            self.people.accept(two)
        self.assertEqual(len(self.people.everyone()), before)

    def test_names_and_addresses_are_checked(self):
        for email in ("", "a", "a@b", "a@b.com\nBcc: x@y.com", '"<a@b.com>', "a b@c.com"):
            with self.subTest(email), self.assertRaises(AppError):
                self.people.add_person("X", email)
        with self.assertRaises(Conflict):
            self.people.add_team("Red", None)
        with self.assertRaises(NotFound):
            self.people.add_team("Green", "none")


class SeparationTests(PeopleCase):
    """Asha has every right in Red. Ben has every right in Blue. Neither may notice the other."""

    def setUp(self):
        super().setUp()
        role = self.people.save_role("Everything", sorted(PERMISSIONS))["id"]
        self.asha, self.ben = self.person("Asha", (role, self.red)), self.person("Ben", (role, self.blue))
        with access.acting_as(self.asha):
            app = self.app
            app.people.invite("Eve", "eve@example.com", "developer", self.red)
            self.invitation = app.people.invitations(self.red)[0]["id"]
            self.project = app.projects.create({"name": "SECRET plan"})["id"]
            self.task = app.projects.add_task(self.project, {"title": "SECRET task"})["id"]
            app.projects.link(self.task, "branch", "SECRET link", "x")
            self.comment = app.tickets.comment(self.task, "SECRET comment")["id"]
            self.file = app.tickets.attach(self.task, "SECRET.txt", b"SECRET")["id"]
            app.tickets.record(self.red, "SP-1", "run", "https://ci/SECRET", "SECRET run")
            app.notices.save_settings({"zone": "SECRET"})
            app.notices.save_channel(self.project, {"kind": "slack", "url": "https://hooks.slack.com/SECRET"})
            self.view = app.projects.save_view(self.project, {"name": "SECRET view", "shared": True, "settings": {}})[
                "id"
            ]
            self.sprint = app.planning.add(self.project, {"name": "SECRET sprint"})["id"]
            self.need = app.planning.wait_for(
                self.task, app.projects.add_task(self.project, {"title": "SECRET other"})["id"]
            )["id"]
            with app.db.write() as db:
                app.notices.tell(db, app.projects._task(db, self.task), "due", {self.asha.id})
            self.shop = app.applications.save({"name": "SECRET shop", "repositories": "SECRET/shop"})["id"]
            self.model = self.add_model(name="SECRET model")
            self.connection = app.connectors.save("github", "SECRET connection", {"token": "t"})["id"]
            self.scan = app.cops.import_sarif(
                "SECRET/repo",
                "main",
                json.dumps(
                    {
                        "runs": [
                            {
                                "tool": {"driver": {"name": "T"}},
                                "results": [
                                    {
                                        "ruleId": "R",
                                        "message": {"text": "SECRET"},
                                        "locations": [
                                            {
                                                "physicalLocation": {
                                                    "artifactLocation": {"uri": "SECRET.py"},
                                                    "region": {"startLine": 1},
                                                }
                                            }
                                        ],
                                    }
                                ],
                            }
                        ]
                    }
                ),
            )
            self.chat = app.chat.create(self.model)["id"]
            self.own_folder = app.chat.save_folder({"name": "SECRET folder", "instructions": "SECRET words"})["id"]
            self.own_note = app.day.keep(
                {"kind": "document", "title": "SECRET note", "content": {"text": "SECRET words"}}
            )["id"]
            self.own_file = app.files.add("SECRET own.txt", b"SECRET words", self.chat)["id"]
            app.chat.rename(self.chat, "SECRET talk")
            app.github.save_draft(self.connection, "o/r", "main", "SECRET.py", "x", None, "a" * 40)
            self.ticket = app.approvals.ask("workflow", "SECRET run", {}, self.red)["id"]
            app.jobs.handlers["noop"] = lambda payload, job: None
            self.job = app.jobs.add("noop", {"name": "SECRET"})
            self.issue = app.db.one("SELECT id FROM issues")["id"]
            self.wish = app.issues.ask(
                self.issue, "SECRET reason", str(datetime.date.today() + datetime.timedelta(days=5))
            )["id"]
            app.issues.deadlines(self.red, {"4": 1, "3": 2, "2": 3, "1": 4})
            self.change = app.reviews.ask(
                {
                    "kind": "access",
                    "repo": "SECRET/repo",
                    "commit": "c" * 40,
                    "title": "SECRET change",
                    "note": "SECRET",
                }
            )["id"]
            self.run_id = app.quality.add(
                {"repo": "SECRET/repo", "commit": "c" * 40, "text": "<t><testcase name='SP-1 SECRET'/></t>"}
            )["id"]
            self.place = app.releases.save_place({"name": "SECRET place", "repo": "SECRET/repo"})["id"]
            self.freeze = app.releases.freeze({"name": "SECRET freeze", "starts": "2026-01-01", "ends": "2026-12-31"})[
                "id"
            ]
            self.release = app.releases.ask({"environment": self.place, "version": "SECRET 1", "commit": "c" * 40})[
                "id"
            ]
            self.idea = app.feedback.add({"kind": "idea", "title": "SECRET idea"})["id"]
            with app.db.write() as db:
                db.execute("UPDATE feedback SET hidden=1")
                db.execute("INSERT INTO grant_attempts VALUES('h',?,'SECRET',1)", (self.asha.id,))
            self.proof = app.proofs.keep(app.cops.compare(self.scan, self.scan))["id"]
            for f in facts():
                for name, value in f.sample(self).items():
                    setattr(self, name, value)

    def test_new_records_belong_to_the_only_team(self):
        for table in ("applications", "projects", "models", "connections", "scans", "approvals"):
            with access.acting_as(self.asha):
                self.assertEqual(self.app.db.one(f"SELECT team_id FROM {table}")["team_id"], self.red, table)

    def test_with_two_teams_the_team_must_be_named(self):
        both = Actor("x", "X", {self.red: frozenset(PERMISSIONS), self.blue: frozenset(PERMISSIONS)})
        with access.acting_as(both):
            with self.assertRaisesRegex(AppError, "Choose a team"):
                self.app.projects.create({"name": "P"})
            self.app.projects.create({"name": "P", "team": self.blue})
        with access.acting_as(self.asha), self.assertRaises(NotFound):
            self.app.projects.create({"name": "P", "team": self.blue})

    def test_looking_at_one_team_limits_what_is_seen_and_where_new_records_go(self):
        both = self.person("Cy", ("tech_lead", self.red), ("tech_lead", self.blue))
        ask = lambda who, team, *rest: server.dispatch(self.app, who, *rest, team=team)
        made = ask(both, self.blue, "POST", "/api/projects", {"name": "Blue plan"})["id"]
        self.assertEqual([p["name"] for p in ask(both, self.blue, "GET", "/api/projects", {})], ["Blue plan"])
        self.assertEqual(len(ask(both, None, "GET", "/api/projects", {})), 2)
        with self.assertRaises(NotFound):
            ask(both, self.red, "GET", f"/api/projects/{made}", {})
        for team in (self.red, "missing", "*"):
            with self.subTest(team), self.assertRaisesRegex(NotFound, "That team does not exist"):
                ask(self.ben, team, "GET", "/api/projects", {})
        everywhere = self.person("Ada", ("platform_admin", EVERYWHERE), ("tech_lead", EVERYWHERE))
        with self.assertRaisesRegex(AppError, "Choose a team"):
            ask(everywhere, None, "POST", "/api/projects", {"name": "x"})
        with self.assertRaises(NotFound):
            ask(everywhere, None, "POST", "/api/projects", {"name": "x", "team": "missing"})
        ask(everywhere, self.blue, "POST", "/api/projects", {"name": "Ada plan"})
        self.assertEqual(len(ask(self.ben, None, "GET", "/api/projects", {})), 2)
        self.assertEqual(
            len(ask(everywhere, self.blue, "GET", "/api/people", {})), 4
        )  # organization screens are not limited

    def test_lists_of_the_other_team_are_empty(self):
        for path in (
            "/api/projects",
            "/api/models",
            "/api/connections",
            "/api/scans",
            "/api/conversations",
            "/api/history",
            "/api/applications",
        ):
            self.assertTrue(self.call(self.asha, "GET", path), path)
            self.assertNotIn("SECRET", json.dumps(self.call(self.ben, "GET", path)), path)

    def test_every_route_with_the_other_teams_record_says_not_found(self):
        code = {
            "connection": self.connection,
            "repo": "o/r",
            "branch": "main",
            "path": "SECRET.py",
            "content": "y",
            "original": None,
            "commit": "a" * 40,
            "workflow": 1,
            "title": "T",
        }
        attempts = [
            ("GET PUT DELETE", f"/api/applications/{self.shop}", {"name": "x"}),
            ("POST", "/api/projects", {"name": "x", "application": self.shop}),
            *(("PUT DELETE GET", f"/api/projects/{self.project}", {"name": "x"}),),
            ("POST", f"/api/projects/{self.project}/tasks", {"title": "x"}),
            ("POST", f"/api/projects/{self.project}/import", {"items": [{"title": "x"}]}),
            ("POST", f"/api/projects/{self.project}/assist", {"question": "x"}),
            ("PUT DELETE", f"/api/tasks/{self.task}", {"title": "x", "version": 1}),
            ("POST", f"/api/tasks/{self.task}/move", {"stage": 1}),
            ("POST", f"/api/tasks/{self.task}/links", {"kind": "branch"}),
            ("DELETE", f"/api/models/{self.model}", {}),
            ("PUT", f"/api/models/{self.model}", {}),
            ("POST", f"/api/models/{self.model}/test", {}),
            ("POST", "/api/models/discover", {"provider": "openai", "same_key_as": self.model}),
            ("GET PUT DELETE", f"/api/conversations/{self.chat}", {"title": "x"}),
            ("POST", "/api/room", {"conversation": self.chat, "model": self.model}),
            ("DELETE", f"/api/connections/{self.connection}", {}),
            ("POST", f"/api/connections/{self.connection}/test", {}),
            ("POST", f"/api/connections/{self.connection}/read", {"operation": "repos"}),
            ("POST", f"/api/connections/{self.connection}/prepare", {"operation": "create_issue"}),
            ("GET", f"/api/scans/{self.scan}", {}),
            ("POST", "/api/scans/compare", {"before": self.scan, "after": self.scan}),
            ("GET", f"/api/jobs/{self.job}", {}),
            ("GET", f"/api/teams/{self.red}/members", {}),
            ("POST", f"/api/teams/{self.red}/members", {"person": self.ben.id, "role": "developer"}),
            ("DELETE", f"/api/teams/{self.red}/members/{self.asha.id}/developer", {}),
            (
                "POST",
                f"/api/teams/{self.red}/invitations",
                {"name": "x", "email": "x@example.com", "role": "developer"},
            ),
            ("GET", f"/api/teams/{self.red}/invitations", {}),
            ("DELETE", f"/api/invitations/{self.invitation}", {}),
            ("GET", f"/api/teams/{self.red}/why", {"person": self.asha.id, "permission": "app.use"}),
            *(("POST", f"/api/code/{name}", code) for name in ("branches", "tree", "checks", "save", "add")),
            ("POST", "/api/deploy/runs", code),
            ("POST", "/api/deploy/prepare", code),
        ]
        for methods, path, body in attempts:
            for method in methods.split():
                with self.subTest(f"{method} {path}"):
                    with self.assertRaises(NotFound) as other:
                        self.call(self.ben, method, path, body)
                    missing = re.sub(
                        "|".join(
                            (
                                self.invitation,
                                self.shop,
                                self.project,
                                self.task,
                                self.model,
                                self.chat,
                                self.connection,
                                self.scan,
                                self.job,
                                self.red,
                            )
                        ),
                        "0" * 32,
                        json.dumps([path, body]),
                    )
                    with self.assertRaises(NotFound) as nothing:
                        self.call(self.ben, method, *json.loads(missing))
                    self.assertEqual(str(other.exception), str(nothing.exception))  # no hint that the record exists
        with self.assertRaises(Conflict):
            self.call(self.ben, "POST", f"/api/approvals/{self.ticket}/confirm")
        self.assertEqual(self.call(self.ben, "POST", "/api/code/review", code), [])
        with self.assertRaises(NotFound):
            list(
                self.call(self.ben, "POST", f"/api/conversations/{self.chat}/send", {"model": self.model, "text": "x"})
            )
        self.assertIn("SECRET", json.dumps(self.call(self.asha, "GET", f"/api/projects/{self.project}")))

    def test_a_right_in_one_team_does_not_count_in_another(self):
        cara = self.person("Cara", ("manager", self.red), ("cloud_reviewer", self.red), ("tech_lead", self.blue))
        self.assertTrue(self.call(cara, "GET", f"/api/projects/{self.project}"))
        for method, path, body in (
            ("PUT", f"/api/projects/{self.project}", {"name": "x"}),
            ("DELETE", f"/api/projects/{self.project}", {}),
            ("DELETE", f"/api/tasks/{self.task}", {}),
            ("POST", f"/api/tasks/{self.task}/move", {"stage": 1}),
            ("DELETE", f"/api/connections/{self.connection}", {}),
            ("DELETE", f"/api/models/{self.model}", {}),
            (
                "POST",
                "/api/code/save",
                {
                    "connection": self.connection,
                    "repo": "o/r",
                    "branch": "main",
                    "path": "a",
                    "content": "y",
                    "original": None,
                    "commit": "a" * 40,
                },
            ),
        ):
            with self.subTest(path), self.assertRaises(Forbidden):
                self.call(cara, method, path, body)

    def test_colleagues_share_work_but_not_chats_drafts_or_approvals(self):
        dan = self.person("Dan", ("tech_lead", self.red))
        self.assertIn("SECRET plan", json.dumps(self.call(dan, "GET", "/api/projects")))
        self.assertEqual(self.call(dan, "GET", "/api/conversations"), [])
        self.assertEqual(
            self.call(
                dan, "POST", "/api/code/review", {"connection": self.connection, "repo": "o/r", "branch": "main"}
            ),
            [],
        )
        with self.assertRaises(Conflict):
            self.call(dan, "POST", f"/api/approvals/{self.ticket}/confirm")

    @unittest.skipUnless(os.environ.get("ASTRAFORGE_TEST_PG"), "needs ASTRAFORGE_TEST_PG")
    def test_every_table_with_an_owner_has_a_row_rule(self):
        open_tables = {
            r["relname"]
            for r in self.app.db.rows("""SELECT DISTINCT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND c.relkind='r' AND NOT c.relrowsecurity AND a.attname IN ('person_id','team_id','project_id','task_id','secret_ref')""")
        }
        self.assertEqual(open_tables, OPEN_TABLES)

    @unittest.skipUnless(os.environ.get("ASTRAFORGE_TEST_PG"), "needs ASTRAFORGE_TEST_PG")
    def test_the_database_refuses_when_the_app_forgets_the_team(self):
        import psycopg

        tables = (
            "applications",
            "application_repos",
            "projects",
            "tasks",
            "task_links",
            "task_moves",
            "project_views",
            "comments",
            "watchers",
            "attachments",
            "linked_work",
            "notifications",
            "notice_settings",
            "project_channels",
            "sprints",
            "task_needs",
            "repo_branches",
            "issues",
            "issue_deadlines",
            "exceptions",
            "proofs",
            "changes",
            "test_runs",
            "test_cases",
            "task_tests",
            "environments",
            "freezes",
            "releases",
            "grant_attempts",
            "models",
            "connections",
            "scans",
            "findings",
            "conversations",
            "drafts",
            "approvals",
            "jobs",
            *(t for f in facts() for t in f.tables),
        )
        for table in tables:
            with access.acting_as(self.asha):
                self.assertTrue(self.app.db.rows(f"SELECT * FROM {table}"), table)
            with access.acting_as(self.ben):
                self.assertEqual(self.app.db.rows(f"SELECT * FROM {table}"), [], table)
                with self.app.db.write() as db:
                    self.assertEqual(db.execute(f"DELETE FROM {table}").rowcount, 0, table)
        for query in (
            f"INSERT INTO projects(id,name,created,team_id) VALUES('x','x',1,'{self.red}')",
            "INSERT INTO projects(id,name,created) VALUES('x','x',1)",
            f"INSERT INTO task_links VALUES('x','{self.task}','branch','x','x')",
            f"INSERT INTO conversations(id,title,created,updated,person_id) VALUES('x','x',1,1,'{self.asha.id}')",
        ):
            with (
                self.subTest(query),
                access.acting_as(self.ben),
                self.assertRaises(psycopg.errors.InsufficientPrivilege),
                self.app.db.write() as db,
            ):
                db.execute(query)
        with access.acting_as(Actor("", "", {})):
            self.assertEqual([t for t in tables if self.app.db.rows(f"SELECT * FROM {t}")], [])


if __name__ == "__main__":
    unittest.main()
