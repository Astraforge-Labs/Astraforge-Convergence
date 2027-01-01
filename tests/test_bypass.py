# SPDX-License-Identifier: AGPL-3.0-only
"""Ways around the rules that were found by attacking AstraForge. Each one was possible once, and has to fail for good."""

import json
import os
import shutil
import subprocess
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from astraforge import access
from astraforge.access import EVERYWHERE
from astraforge.connector import fits
from astraforge.errors import AppError, Conflict, Forbidden, NotFound
from tests.test_people import PeopleCase

A, B = "a" * 40, "b" * 40


class BypassCase(PeopleCase):
    def setUp(self):
        super().setUp()
        self.ops, self.lead, self.other = (
            self.person(n, (r, self.red)) for n, r in (("Ops", "devops"), ("Lead", "tech_lead"), ("Other", "tech_lead"))
        )
        self.place = {"name": "Live", "repo": "acme/shop", "approvals": 1, "team": self.red}
        self.env = self.call(self.ops, "POST", "/api/environments", self.place)["id"]

    def asked(self, who=None, commit=A, **more):
        return self.call(
            who or self.ops,
            "POST",
            "/api/releases",
            {"environment": self.env, "version": "1", "commit": commit, **more},
        )["id"]

    def approved(self, **more):
        release = self.asked(**more)
        self.call(self.lead, "POST", f"/api/releases/{release}/decide", {"yes": True})
        self.assertEqual(self.state(release), "approved")
        return release

    def state(self, release):
        with access.acting_as(access.SYSTEM):
            return self.app.db.one("SELECT state FROM releases WHERE id=?", release)["state"]

    def start(self, release, who=None):
        return self.call(who or self.ops, "POST", f"/api/releases/{release}/start")

    def change(self, who=None, **values):
        return self.call(who or self.ops, "PUT", f"/api/environments/{self.env}", {**self.place, **values})

    def waiting(self, who):
        return [w for w in self.call(who, "GET", "/api/second") if not w["own"]]

    def agree(self, who, yes=True):
        return self.call(who, "POST", f"/api/second/{self.waiting(who)[0]['id']}/decide", {"yes": yes})

    def set(self, query, *values):
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute(query, values)


class ProtectionTests(BypassCase):
    def test_nobody_weakens_a_protection_alone(self):
        weaker = {"approvals": 0}, {"days": 30}, {"alone": True}, {"position": 3}, {"repo": "acme/other"}
        for values in weaker:
            with self.subTest(values):
                self.assertIn("waits", self.change(**values))
                self.assertEqual(self.call(self.ops, "GET", "/api/releases")["environments"][0]["approvals"], 1)
        with self.assertRaisesRegex(AppError, "Someone else"):
            self.call(
                self.ops,
                "POST",
                f"/api/second/{self.call(self.ops, 'GET', '/api/second')[0]['id']}/decide",
                {"yes": True},
            )
        self.assertNotIn("waits", self.change(approvals=2))  # stronger needs nobody

    def test_a_second_person_agrees_and_both_are_in_the_history(self):
        self.change(approvals=0)
        self.agree(self.lead)
        self.assertEqual(self.call(self.ops, "GET", "/api/releases")["environments"][0]["approvals"], 0)
        with access.acting_as(access.SYSTEM):
            row = self.app.db.one(
                "SELECT person,result FROM activity WHERE event='environment.changed' ORDER BY id DESC LIMIT 1"
            )
        self.assertEqual((row["person"], "Asked by Ops" in row["result"]), ("Lead", True))
        self.assertEqual(self.waiting(self.lead), [])

    def test_refused_and_taken_back_requests_change_nothing(self):
        self.change(approvals=0)
        self.agree(self.lead, yes=False)
        self.change(approvals=0)
        mine = self.call(self.ops, "GET", "/api/second")[0]
        self.call(self.ops, "POST", f"/api/second/{mine['id']}/decide", {"yes": False})
        self.assertEqual(self.call(self.ops, "GET", "/api/releases")["environments"][0]["approvals"], 1)
        with self.assertRaises(Conflict):
            self.call(self.lead, "POST", f"/api/second/{mine['id']}/decide", {"yes": True})

    def test_a_request_of_someone_who_lost_the_right_is_not_carried_out(self):
        self.change(approvals=0)
        wish = self.waiting(self.lead)[0]["id"]
        self.people.take(self.ops.id, "devops", self.red)
        with self.assertRaisesRegex(Conflict, "may not do it any more"):
            self.call(self.lead, "POST", f"/api/second/{wish}/decide", {"yes": True})

    def test_removing_unlocking_and_adding_open_doors_wait_too(self):
        self.assertIn("waits", self.call(self.ops, "DELETE", f"/api/environments/{self.env}"))
        self.call(self.lead, "POST", f"/api/environments/{self.env}/lock", {"reason": "Audit"})
        self.assertIn("waits", self.call(self.ops, "POST", f"/api/environments/{self.env}/lock", {}))
        self.assertNotIn(
            "waits", self.call(self.lead, "POST", f"/api/environments/{self.env}/lock", {})
        )  # whoever locked it
        self.assertIn("waits", self.change(name="Old"))  # the name would be free for a place without rules
        freeze = self.call(
            self.lead,
            "POST",
            "/api/freezes",
            {"name": "Year end", "starts": "2026-01-01", "ends": "2026-12-31", "team": self.red},
        )["id"]
        self.assertIn("waits", self.call(self.ops, "DELETE", f"/api/freezes/{freeze}"))

    def test_another_team_neither_sees_nor_decides(self):
        blue = self.person("Blue", ("tech_lead", self.blue))
        self.change(approvals=0)
        self.assertEqual(self.call(blue, "GET", "/api/second"), [])
        with self.assertRaises(NotFound):
            self.call(blue, "POST", f"/api/second/{self.waiting(self.lead)[0]['id']}/decide", {"yes": True})

    def test_alone_in_a_team_it_goes_on_and_says_so(self):
        for who, role in ((self.lead, "tech_lead"), (self.other, "tech_lead")):
            self.people.take(who.id, role, self.red)
        self.assertNotIn("waits", self.change(approvals=0))
        with access.acting_as(access.SYSTEM):
            self.assertEqual(self.app.db.one("SELECT count(*) AS n FROM activity WHERE event='second.nobody'")["n"], 1)


class ReleaseTests(BypassCase):
    def test_an_approval_ends(self):
        def older(release):
            self.set(
                "UPDATE releases SET approved=? WHERE id=?",
                json.dumps([{"id": self.lead.id, "name": "Lead", "time": time.time() - 8 * 86400, "commit": A}]),
                release,
            )

        cases = {
            "older than 7 days": older,
            "was changed after the approval": lambda r: self.change(branch="other"),
            "may not approve releases any more": lambda r: self.people.take(self.lead.id, "tech_lead", self.red),
            "critical security issue was found": lambda r: self.set(
                "INSERT INTO issues(id,team_id,repo,mark,fingerprint,tool,rule,type,severity,title,advice,path,line,numbers,package,state,first_seen,last_seen,due) VALUES('i',?,'acme/shop','m','f','t','r','x',4,'Hole','a','p',1,'','','open',?,?,'2099-01-01')",
                self.red,
                time.time() + 1,
                time.time() + 1,
            ),
        }
        for reason, happens in cases.items():
            with self.subTest(reason):
                self.people.give(self.lead.id, "tech_lead", self.red)
                release = self.approved()
                happens(release)
                with self.assertRaisesRegex(Conflict, reason):
                    self.start(release)
                self.assertEqual(self.state(release), "asked")
                self.call(self.ops, "POST", f"/api/releases/{release}/finish", {"result": "stopped"})

    def test_the_hour_ends_old_approvals_by_itself(self):
        release = self.approved()
        self.set("UPDATE environments SET days=1")
        with (
            patch("astraforge.releases.time.time", return_value=time.time() + 2 * 86400),
            access.acting_as(access.SYSTEM),
        ):
            self.assertEqual(self.app.releases.expire(), {"ended": 1})
        self.assertEqual(self.state(release), "asked")

    def test_the_stricter_rule_counts(self):
        release = self.approved()
        self.change(approvals=2)
        with self.assertRaisesRegex(Conflict, "more approvals"):
            self.start(release)
        self.call(self.ops, "POST", f"/api/releases/{release}/finish", {"result": "stopped"})
        self.change(approvals=1)
        self.agree(self.lead)
        self.change(approvals=2)
        release = self.asked()
        self.change(approvals=1)
        self.agree(self.lead)  # two were needed when it was asked for
        self.call(self.lead, "POST", f"/api/releases/{release}/decide", {"yes": True})
        self.assertEqual(self.state(release), "asked")
        self.call(self.other, "POST", f"/api/releases/{release}/decide", {"yes": True})
        self.start(release)

    def test_an_emergency_needs_a_second_person_unless_the_place_says_otherwise(self):
        urgent = {"emergency": True, "reason": "Payments are down"}
        release = self.asked(**urgent)
        self.assertEqual(self.state(release), "asked")
        with self.assertRaises(Conflict):
            self.start(release)
        mine = self.asked(self.other, **urgent)
        with self.assertRaisesRegex(AppError, "Someone else"):
            self.call(self.other, "POST", f"/api/releases/{mine}/decide", {"yes": True})
        self.call(self.lead, "POST", f"/api/releases/{release}/decide", {"yes": True})
        self.start(release)
        self.change(alone=True)
        self.agree(self.lead)
        self.assertEqual(self.state(self.asked(commit=B, **urgent)), "approved")
        dev = self.person("Dev", ("developer", self.red))
        self.assertEqual(self.state(self.asked(dev, commit=B, **urgent)), "asked")  # only named people may do it alone

    def test_a_pipeline_goes_on_only_with_an_approved_release_of_that_commit(self):
        ask = lambda commit, name="live": self.call(
            self.ops, "POST", "/api/releases/go", {"repo": "Acme/Shop", "environment": name, "commit": commit}
        )
        with self.assertRaisesRegex(Conflict, "no approved release"):
            ask(A)
        release = self.asked()
        with self.assertRaisesRegex(Conflict, "no approved release"):
            ask(A)
        self.call(self.lead, "POST", f"/api/releases/{release}/decide", {"yes": True})
        with self.assertRaisesRegex(Conflict, "no approved release"):
            ask(B)
        self.assertEqual(ask(A)["release"], release)
        self.assertEqual(self.state(release), "running")
        self.assertTrue(ask(A)["go"])  # a second job of the same run
        self.call(self.lead, "POST", f"/api/environments/{self.env}/lock", {"reason": "Stop"})
        with self.assertRaisesRegex(Conflict, "locked"):
            ask(A)
        self.call(self.lead, "POST", f"/api/environments/{self.env}/lock", {})
        with (
            patch("astraforge.releases.time.time", return_value=time.time() + 7 * 3600),
            self.assertRaisesRegex(Conflict, "too long ago"),
        ):
            ask(A)
        self.call(self.ops, "POST", f"/api/releases/{release}/finish", {"result": "done"})
        with self.assertRaises(Conflict):
            ask(A)
        with self.assertRaises(NotFound):
            ask(A, "nowhere")

    def test_the_pipeline_of_an_environment_starts_only_through_a_release(self):
        self.set(
            "INSERT INTO connections(id,connector,name,config,created,team_id,status) VALUES('c','github','Code','{}',1,?,'working')",
            self.red,
        )
        self.set("UPDATE environments SET connection_id='c',workflow=7")
        with patch.object(
            self.app.github,
            "workflows",
            return_value=[{"id": 7, "name": "Deploy", "path": "d.yml"}, {"id": 8, "name": "Test", "path": "t.yml"}],
        ):
            with self.assertRaisesRegex(Conflict, "Ask for a release"):
                self.call(
                    self.ops,
                    "POST",
                    "/api/deploy/prepare",
                    {"connection": "c", "repo": "acme/shop", "workflow": 7, "branch": "main"},
                )
            self.call(
                self.ops,
                "POST",
                "/api/deploy/prepare",
                {"connection": "c", "repo": "acme/shop", "workflow": 8, "branch": "main"},
            )
        self.assertIn(
            "waits", self.change(connection="c", workflow=8)
        )  # pointing it elsewhere would set the real one free
        self.assertIn(
            "waits",
            self.call(
                self.ops,
                "POST",
                "/api/environments",
                {**self.place, "name": "Live two", "approvals": 0, "connection": "c", "workflow": 7},
            ),
        )
        self.assertNotIn(
            "waits",
            self.call(
                self.ops,
                "POST",
                "/api/environments",
                {**self.place, "name": "Test", "approvals": 0, "connection": "c", "workflow": 8},
            ),
        )


class IdentityTests(BypassCase):
    def setUp(self):
        super().setUp()
        self.admin, self.second = (self.person(n, ("platform_admin", EVERYWHERE)) for n in ("Root", "Rita"))

    def rights(self, who, team=None):
        return self.people.actor(who.id).rights.get(team or self.red, frozenset())

    def test_an_administrator_gives_themselves_nothing(self):
        for role in ("manager", "tech_lead"):
            self.assertIn(
                "waits",
                self.call(
                    self.admin, "POST", f"/api/teams/{self.red}/members", {"person": self.admin.id, "role": role}
                ),
            )
        self.assertEqual(self.rights(self.admin), frozenset())
        small = self.call(self.admin, "POST", "/api/roles", {"name": "Helper", "permissions": ["app.use"]})["id"]
        with access.acting_as(access.LOCAL_PERSON):
            self.people.give(self.admin.id, small, self.red)
        self.assertIn(
            "waits",
            self.call(
                self.admin, "PUT", f"/api/roles/{small}", {"name": "Helper", "permissions": ["app.use", "work.read"]}
            ),
        )
        self.assertEqual(self.rights(self.admin), {"app.use"})
        self.agree(self.second)
        self.assertIn("work.read", self.rights(self.admin))

    def test_strong_roles_need_a_second_administrator_and_others_do_not(self):
        new = self.person("New")
        self.assertNotIn(
            "waits",
            self.call(self.admin, "POST", f"/api/teams/{self.red}/members", {"person": new.id, "role": "developer"}),
        )
        self.assertIn(
            "waits",
            self.call(self.admin, "POST", f"/api/teams/{self.red}/members", {"person": new.id, "role": "appsec_lead"}),
        )
        self.assertNotIn("risk.approve", self.rights(new))
        self.agree(self.second)
        self.assertIn("risk.approve", self.rights(new))

    def test_a_team_lead_makes_no_second_account(self):
        made = self.call(
            self.lead,
            "POST",
            f"/api/teams/{self.red}/invitations",
            {"name": "My other me", "email": "me2@example.com", "role": "developer"},
        )
        self.assertNotIn("secret", made)
        self.assertEqual(self.call(self.lead, "GET", f"/api/teams/{self.red}/invitations"), [])
        self.assertIn("secret", self.agree(self.admin))  # the administrator passes the link on
        self.assertNotIn(
            "waits",
            self.call(
                self.admin,
                "POST",
                f"/api/teams/{self.red}/invitations",
                {"name": "Dev", "email": "dev@example.com", "role": "developer"},
            ),
        )

    def test_a_serious_finding_is_not_called_harmless_by_one_person(self):
        self.set(
            "INSERT INTO issues(id,team_id,repo,mark,fingerprint,tool,rule,type,severity,title,advice,path,line,numbers,package,state,first_seen,last_seen,due) VALUES('i',?,'acme/shop','m','f','t','r','x',4,'Hole','a','p',1,'','','open',1,1,'2099-01-01')",
            self.red,
        )
        one, two = (self.person(n, ("appsec_lead", self.red)) for n in ("Sec", "Sue"))
        self.assertIn("waits", self.call(one, "POST", "/api/issues/i/mark", {"wrong": True, "note": "Test code"}))
        self.assertEqual(self.call(one, "GET", "/api/issues/i")["state"], "open")
        self.agree(two)
        self.assertEqual(self.call(one, "GET", "/api/issues/i")["state"], "wrong")

    def test_a_scrum_master_does_not_delete_a_project(self):
        scrum = self.person("Scrum", ("scrum_master", self.red))
        project = self.call(scrum, "POST", "/api/projects", {"name": "Shop", "team": self.red})["id"]
        self.call(scrum, "POST", f"/api/projects/{project}/tasks", {"title": "One"})
        with self.assertRaises(Forbidden):
            self.call(scrum, "DELETE", f"/api/projects/{project}")
        empty = self.call(scrum, "POST", "/api/projects", {"name": "Empty", "team": self.red})["id"]
        self.call(scrum, "DELETE", f"/api/projects/{empty}")
        self.call(self.lead, "DELETE", f"/api/projects/{project}")

    def test_what_a_service_account_asked_its_owner_does_not_approve(self):
        robot = self.person("Robot", ("devops", self.red))
        self.set(
            "INSERT INTO api_clients(id,name,person_id,secret_hash,scopes,created,owner_id,owner) VALUES('r','Robot',?,'h','[]',1,?,'Lead')",
            robot.id,
            self.lead.id,
        )
        release = self.asked(robot)
        with self.assertRaisesRegex(AppError, "Someone else"):
            self.call(self.lead, "POST", f"/api/releases/{release}/decide", {"yes": True})
        self.call(self.other, "POST", f"/api/releases/{release}/decide", {"yes": True})

    def test_a_token_decides_nothing(self):
        self.change(approvals=0)
        with access.using_token(), self.assertRaisesRegex(AppError, "token"):
            self.agree(self.lead)
        self.assertEqual(self.waiting(self.lead)[0]["title"], "Change the environment Live")


class ConnectionTests(BypassCase):
    def connect(self, connector="github", **more):
        return self.call(
            self.lead,
            "POST",
            "/api/connections",
            {
                "connector": connector,
                "name": "Code",
                "team": self.red,
                "fields": {"token": "t", "site": "acme", "email": "a@example.com"},
                **more,
            },
        )["id"]

    def test_what_a_limit_covers(self):
        for allowed, connector, place, fine in (
            (["acme/shop"], "github", "Acme/Shop", True),
            (["acme/shop"], "github", "acme/shop2", False),
            (["acme/*"], "github", "acme/x", True),
            (["acme/*"], "github", "acme2/x", False),
            (["acme/*"], "github", "acme/../other/x", False),
            (["PAY"], "jira", "PAY-12", True),
            (["PAY"], "jira", "PAYROLL-1", False),
            (["PAY"], "jira", "", False),
            (["g/p"], "gitlab", "g/p#4", True),
            (["g/p"], "gitlab", "17", False),
            ([], "github", "any/thing", True),
        ):
            with self.subTest(f"{allowed} {place}"):
                self.assertEqual(fits(allowed, connector, place), fine)

    def test_a_limited_connection_opens_only_its_repositories(self):
        code = self.connect(allowed=["acme/shop"])
        fake = self.online(
            lambda r: (
                (200, [{"full_name": n, "default_branch": "main"} for n in ("acme/shop", "acme/secret")])
                if r["path"].startswith("/user/repos")
                else (200, [])
            )
        )
        found = self.call(self.ops, "POST", f"/api/connections/{code}/read", {"operation": "repos"})
        self.assertEqual([r["title"] for r in found], ["acme/shop"])
        before = len(fake.requests)
        for method, path, body in (
            (
                "POST",
                f"/api/connections/{code}/read",
                {"operation": "issues", "params": {"owner": "acme", "repo": "secret"}},
            ),
            (
                "POST",
                f"/api/connections/{code}/prepare",
                {"operation": "create_issue", "params": {"owner": "acme", "repo": "secret", "title": "x"}},
            ),
            ("POST", "/api/code/branches", {"connection": code, "repo": "acme/secret"}),
            ("POST", "/api/code/tree", {"connection": code, "repo": "acme/secret", "branch": "main"}),
        ):
            with self.subTest(path), self.assertRaisesRegex(Forbidden, "limited"):
                self.call(self.ops, method, path, body)
        self.assertEqual(len(fake.requests), before)

    def test_reading_only_is_checked_again_when_the_change_is_sent(self):
        code = self.connect()
        ask = {"operation": "create_issue", "params": {"owner": "acme", "repo": "shop", "title": "x"}}
        ticket = self.call(self.ops, "POST", f"/api/connections/{code}/prepare", ask)
        self.call(self.lead, "PUT", f"/api/connections/{code}", {"read_only": True})
        fake = self.online(lambda r: (200, {}))
        with self.assertRaisesRegex(Forbidden, "reading only"):
            self.call(self.ops, "POST", f"/api/approvals/{ticket['id']}/confirm")
        with self.assertRaisesRegex(Forbidden, "reading only"):
            self.call(self.ops, "POST", f"/api/connections/{code}/prepare", ask)
        self.assertEqual(fake.requests, [])

    def test_a_key_is_replaced_in_place_and_a_wrong_one_is_not_kept(self):
        code = self.connect()
        answer = {"status": 200}
        fake = self.online(lambda r: (answer["status"], []))
        self.call(self.lead, "PUT", f"/api/connections/{code}", {"fields": {"token": "fresh"}})
        self.call(self.ops, "POST", f"/api/connections/{code}/read", {"operation": "repos"})
        self.assertEqual(fake.requests[-1]["headers"]["Authorization"], "Bearer fresh")
        answer["status"] = 401
        with self.assertRaises(AppError):
            self.call(self.lead, "PUT", f"/api/connections/{code}", {"fields": {"token": "wrong"}})
        answer["status"] = 200
        self.call(self.ops, "POST", f"/api/connections/{code}/read", {"operation": "repos"})
        self.assertEqual(fake.requests[-1]["headers"]["Authorization"], "Bearer fresh")
        self.assertNotIn("fresh", json.dumps(self.call(self.lead, "GET", "/api/connections")))

    def test_limits_are_checked_when_they_are_written(self):
        for connector, allowed in (
            ("github", ["no-slash"]),
            ("github", ["a/../b"]),
            ("jira", ["PAY-1"]),
            ("slack", ["x"]),
        ):
            with self.subTest(allowed), self.assertRaises(AppError):
                self.app.connectors.limits(connector, allowed)
        with self.assertRaises(Forbidden):
            self.call(self.ops, "PUT", f"/api/connections/{self.connect()}", {"allowed": []})


@unittest.skipUnless(shutil.which("sh") and shutil.which("curl") and os.name != "nt", "needs sh and curl")
class PipelineScriptTests(unittest.TestCase):
    """The script that a pipeline runs, against a server that answers in different ways."""

    def ask(self, status, body, *words, **env):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
                seen.append((self.path, self.headers.get("Authorization"), raw))
                data = json.dumps({"access_token": "short"} if self.path == "/oauth/token" else body).encode()
                self.send_response(200 if self.path == "/oauth/token" else status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        script = Path(__file__).parents[1] / "deploy/pipeline/ask.sh"
        done = subprocess.run(
            ["sh", str(script), *words],
            capture_output=True,
            text=True,
            timeout=60,
            env={
                "PATH": os.environ["PATH"],
                "NO_PROXY": "127.0.0.1",
                "ASTRAFORGE_URL": f"http://127.0.0.1:{server.server_port}",
                **env,
            },
        )
        return done, seen

    def test_only_a_yes_lets_the_pipeline_go_on(self):
        done, seen = self.ask(
            200,
            {"go": True, "release": "ab12", "version": "1"},
            "Live",
            "acme/shop",
            A,
            ASTRAFORGE_CLIENT_ID="c",
            ASTRAFORGE_CLIENT_SECRET="s",
        )
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ab12"), done.stderr)
        self.assertEqual([s[0] for s in seen], ["/oauth/token", "/api/v1/releases/go"])
        self.assertEqual(
            (seen[1][1], json.loads(seen[1][2])),
            ("Bearer short", {"environment": "Live", "repo": "acme/shop", "commit": A}),
        )
        for status in (400, 401, 403, 404, 409, 500):
            done, _ = self.ask(
                status, {"error": "There is no approved release."}, "Live", "acme/shop", A, ASTRAFORGE_TOKEN="t"
            )
            self.assertEqual((done.returncode, done.stdout, "no approved release" in done.stderr), (1, "", True))
        done, _ = self.ask(200, {}, "Live", 'acme/"shop', A, ASTRAFORGE_TOKEN="t")
        self.assertEqual(done.returncode, 2)

    def test_no_answer_is_a_no(self):
        done = subprocess.run(
            ["sh", str(Path(__file__).parents[1] / "deploy/pipeline/ask.sh"), "Live", "a/b", A],
            capture_output=True,
            text=True,
            timeout=60,
            env={
                "PATH": os.environ["PATH"],
                "NO_PROXY": "127.0.0.1",
                "ASTRAFORGE_URL": "http://127.0.0.1:9",
                "ASTRAFORGE_TOKEN": "t",
            },
        )
        self.assertEqual((done.returncode, done.stdout), (1, ""))


del PeopleCase, BypassCase

if __name__ == "__main__":
    unittest.main()
