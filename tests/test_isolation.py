# SPDX-License-Identifier: AGPL-3.0-only
"""Someone of every role in one team tries every request with the records of another team.

The answer must be the same as for a record that does not exist: same status, same text, same amount of work.
"""

import json
import re
import time
import unittest
from importlib.util import find_spec
from unittest.mock import patch

from astraforge import access, day, people, server, web
from astraforge.errors import ServiceError
from tests.modules import facts
from tests.test_people import SeparationTests as Records

HOST = "a.example.com"
KIND = {
    "closed": "task",
    "feedback": "idea",
    "applications": "shop",
    "projects": "project",
    "tasks": "task",
    "issues": "issue",
    "exceptions": "wish",
    "changes": "change",
    "tests": "run_id",
    "environments": "place",
    "freezes": "freeze",
    "releases": "release",
    "proofs": "proof",
    "sprints": "sprint",
    "needs": "need",
    "comments": "comment",
    "files": "file",
    "my-files": "own_file",
    "made": "own_note",
    "folders": "own_folder",
    "views": "view",
    "models": "model",
    "conversations": "chat",
    "connections": "connection",
    "scans": "scan",
    "jobs": "job",
    "tickets": "key",
    "approvals": "ticket",
    "teams": "red",
    "invitations": "invitation",
    "people": "who",
    "roles": "own_role",
}
OPEN = {
    "GET /api/status",
    "GET /api/me",
    "GET /api/account",
    "POST /api/history/check",
    "POST /api/chatgpt/start",
}  # only about the person who asks or, for the last two, without any record. The example belongs to the own team and answers differently the second time; test_demo.py tries another team


@unittest.skipUnless(find_spec("argon2") and find_spec("waitress"), "needs the server packages")
class IsolationTests(Records):
    def setUp(self):
        super().setUp()
        from astraforge.teamserver import Settings, TeamGate

        self.app.add_team_services(f"https://{HOST}")
        self.gate = TeamGate(self.app, Settings(f"https://{HOST}"))
        self.who, self.key = self.asha.id, "SP-1"
        self.own_role = self.app.people.save_role("Shared role", ["work.read"])["id"]
        self.calls = 0
        # The day page says what time it is. Both requests of a pair get the same time, so a minute that passes between them is not taken for a leak.
        started, clock = time.time(), day.Clock
        held = patch.object(day, "Clock", lambda moment, offset: clock(started, offset))
        held.start()
        self.addCleanup(held.stop)
        for name in ("read", "write"):
            real = getattr(self.app.db, name)

            def counted(real=real):
                self.calls += 1
                return real()

            setattr(self.app.db, name, counted)

    def ask(self, session, method, path, body, team=None):
        raw = json.dumps(body).encode()
        headers = {
            "host": HOST,
            "origin": f"https://{HOST}",
            "content-type": "application/json",
            "content-length": str(len(raw)),
            "cookie": f"__Host-astraforge={session}",
        }
        if team:
            headers["astraforge-team"] = team
        before = self.calls
        reply = web.respond(
            self.app,
            self.gate,
            web.Request(
                method,
                path,
                "&".join(f"{k}={v}" for k, v in body.items() if isinstance(v, str)) if method == "GET" else "",
                headers,
                lambda n: raw,
                "198.51.100.1",
            ),
        )
        text = (reply.body if isinstance(reply.body, bytes) else b"".join(reply.body)).decode("utf-8", "replace")
        text = re.sub(r"[0-9a-f]{32}", "an id", re.sub(r"\bN\d+\b", "N", text))
        text = re.sub(
            r'"key": "[\w-]{43}"', '"key": "a new key"', text
        )  # a machine gets a random one, as it gets a random id
        text = re.sub(
            r'"at": \d+\.\d+', '"at": now', text
        )  # the clock of the server, which says nothing about the record
        return reply.status, text, self.calls - before

    def body(self, of):
        """Everything a request could name, all from the other team."""
        return {
            "connection": of("connection"),
            "repo": "SECRET/repo",
            "branch": "main",
            "path": "SECRET.py",
            "content": "x",
            "original": None,
            "commit": "a" * 40,
            "workflow": 1,
            "title": "T",
            "name": f"N{self.made}",
            "model": of("model"),
            "conversation": of("chat"),
            "folder": of("own_folder"),
            "files": [of("own_file")],
            "text": "hello",
            "question": "what",
            "request": "do",
            "before": of("scan"),
            "after": of("scan"),
            "same_key_as": of("model"),
            "provider": "openai",
            "application": of("shop"),
            "stage": 1,
            "kind": "branch",
            "label": "l",
            "target": "t",
            "version": 1,
            "items": [{"title": "x"}],
            "operation": "repos",
            "params": {},
            "person": of("who"),
            "role": "developer",
            "permission": "app.use",
            "email": "x@example.com",
            "status": "disabled",
            "permissions": ["work.read"],
            "team": of("red"),
            "team_id": of("red"),
            "item": of("project"),
            "search": "SECRET",
            "connector": "github",
            "fields": {"token": "t"},
            "context": 9000,
            "max_output": 1000,
            "points": 1,
            "division": None,
            "format": "jsonl",
            "brand": "#112233",
            "mode": "dark",
            "density": "compact",
            "data": "eA==",
            "url": "https://ci.example.com/1",
            "tickets": "SP-1",
            "q": "SECRET",
            "on": True,
            "settings": {},
            "host": "mail.example.com",
            "number": "CHG0000001",
            "states": {"a": "s0"},
            "types": {"a": "task"},
            "choice": {"title": "here"},
            "service": "slack",
            "client_id": "c",
            "until": "2027-02-02",
            "reason": "a good reason",
            "yes": True,
            "note": "x",
            "project": of("project"),
            "run": "1",
            "environment": of("place"),
            "starts": "2027-01-01",
            "ends": "2027-01-02",
            "result": "stopped",
            "decisions": [],
            "wrong": True,
            "emergency": False,
            "sprint": of("sprint"),
            "to": of("sprint"),
            "other": of("task"),
            "shares": "state",
            "trigger": "daily",
            "actions": [{"do": "priority", "value": "4"}],
            "scope": f"team:{of('red')}",
            "share": of("red"),
            "measure": "done",
            "measures": "done",
            "group": "early",
            "state": "open",
            "sender": "a@example.com",
            "zone": "",
        }

    def red_data(self):
        with access.acting_as(self.asha):
            return json.dumps(
                [
                    self.app.db.rows(f"SELECT * FROM {t} WHERE team_id=? ORDER BY 1", self.red)
                    for t in (
                        "applications",
                        "projects",
                        "models",
                        "connections",
                        "scans",
                        "memberships",
                        "pull_requests",
                    )
                ]
                + [
                    self.app.db.rows(f"SELECT * FROM {t} WHERE person_id=? ORDER BY 1", self.asha.id)
                    for t in ("conversations", "files", "drafts", "approvals")
                ]
                + [self.app.projects.get(self.project)],
                default=str,
            )

    def test_every_role_with_every_request(self):
        before, routes = self.red_data(), [r for r in server.ROUTES if f"{r.method} {r.path}" not in OPEN]
        compared, seen, self.made = 0, {}, 0
        ids = {**KIND, **{k: v for f in facts() for k, v in f.ids.items()}}
        for role in people.BUILT_IN:
            person = self.member(role)
            for r, named in ((r, named) for r in routes for named in (True, False)):
                kind = r.path.split("/")[2]

                def fill(of, kind=kind, r=r, named=named):
                    path = (
                        re.sub("<id>|<key>", of(ids.get(kind, "project")), r.path)
                        .replace("<person>", of("who"))
                        .replace("<role>", "developer")
                        .replace("<name>", "rules")
                        .replace("<kind>", "ticket")
                    )
                    self.made += 1
                    return path, {k: v for k, v in self.body(of).items() if named or k not in ("team", "team_id")}

                answers = []
                for of in (lambda name: getattr(self, name), lambda name: "0" * 32):
                    session = self.app.accounts.session(
                        person
                    )  # a new one, because one of the requests signs the person out
                    answers.append(self.ask(session, r.method, *fill(of)))
                other, missing = answers
                with self.subTest(f"{role}: {r.method} {r.path} {named}"):
                    seen[other[0]] = seen.get(other[0], 0) + 1
                    self.assertNotIn(
                        "SECRET",
                        other[1].replace("SECRET.py", "").replace("SECRET/repo", "")
                        if r.path.startswith("/api/deploy/build")
                        else other[1],
                    )
                    self.assertNotEqual(other[0], 500)
                    self.assertEqual(other[:2], missing[:2])
                    self.assertEqual(other[2], missing[2], "a different amount of work can be measured")
                compared += 1
        self.assertNotIn(429, seen, "the limit for requests must not hide the check behind it")
        self.assertEqual(self.red_data(), before)
        self.assertEqual(compared, 24 * 2 * len(routes))
        self.assertLess(
            seen.get(400, 0), compared * 0.12, "most requests must reach the check, not stop at a wrong value"
        )

    def member(self, role):
        who = self.app.people.add_person("Blue " + role.replace("_", " "), f"{role}@example.com")
        self.app.people.give(who, role, self.blue)
        return who

    def test_every_role_inside_its_own_team(self):
        """Without the right nothing happens, also with the real records of the own team. With it no request breaks the server."""
        self.made, refused, seen = 0, 0, {}
        sample = {k: v for k, v in vars(self).items() if isinstance(v, str)}
        ids = {**KIND, **{k: v for f in facts() for k, v in f.ids.items()}}

        def send(person, r):
            self.made += 1
            path = (
                re.sub("<id>|<key>", sample.get(ids.get(r.path.split("/")[2], "project"), "0" * 32), r.path)
                .replace("<person>", self.who)
                .replace("<role>", "developer")
                .replace("<name>", "rules")
                .replace("<kind>", "ticket")
            )
            return self.ask(self.app.accounts.session(person), r.method, path, self.body(lambda name: sample[name]))

        actors = {role: self.app.people.actor(self.inside(role)) for role in people.BUILT_IN}
        before = self.red_data()
        for role, actor in actors.items():
            for r in server.ROUTES:
                if not all(actor.can(p) for p in r.permissions):
                    status, text, _ = send(actor.id, r)
                    refused += 1
                    with self.subTest(f"{role}: {r.method} {r.path}"):
                        self.assertEqual((status, "do not have access" in text), (403, True))
        self.assertEqual(self.red_data(), before)
        self.assertGreater(refused, 2000)
        with patch("astraforge.net._connection", side_effect=ServiceError("No network in this test.")):
            for role, actor in actors.items():
                for r in server.ROUTES:
                    if all(actor.can(p) for p in r.permissions) and f"{r.method} {r.path}" not in OPEN:
                        status = send(actor.id, r)[0]
                        seen[status] = seen.get(status, 0) + 1
                        with self.subTest(f"{role}: {r.method} {r.path} with the right"):
                            self.assertNotEqual(status, 500)
        self.assertGreater(seen[200], 400)

    def inside(self, role):
        who = self.app.people.add_person("Red " + role.replace("_", " "), f"red.{role}@example.com")
        self.app.people.give(who, role, self.red)
        return who

    def test_an_administrator_of_one_team_is_not_an_administrator_of_the_organization(self):
        session = self.app.accounts.session(self.member("platform_admin"))
        for method, path, body in (
            ("PUT", f"/api/people/{self.who}", {"status": "disabled"}),
            ("POST", f"/api/people/{self.who}/reset", {}),
            ("GET", "/api/people", {}),
            ("POST", "/api/teams", {"name": "x"}),
            ("DELETE", f"/api/roles/{self.own_role}", {}),
            ("PUT", "/api/appearance", {"name": "x"}),
            ("GET", "/api/jobs", {}),
        ):
            with self.subTest(path):
                self.assertEqual(self.ask(session, method, path, body)[0], 403)

    def test_looking_at_the_other_team_is_refused(self):
        session = self.app.accounts.session(self.member("tech_lead"))
        self.ask(session, "GET", "/api/me", {})  # the first request of a session writes down its device
        for r in server.ROUTES:
            if r.method == "GET" and "<" not in r.path:
                other, missing = (self.ask(session, "GET", r.path, {}, team) for team in (self.red, "0" * 32))
                with self.subTest(r.path):
                    self.assertEqual((other[0], other[1:]), (404, missing[1:]))


del Records

if __name__ == "__main__":
    unittest.main()
