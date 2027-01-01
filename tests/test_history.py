# SPDX-License-Identifier: AGPL-3.0-only
import base64
import contextlib
import datetime
import io
import json
import re
import sqlite3
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from astraforge import access, server
from astraforge.errors import AppError
from astraforge.history import EVENTS, History, changes, check_command, log
from astraforge.updates import FEATURES
from tests.modules import facts
from tests.support import AppCase, openai_reply
from tests.test_work import FakeGitHub

SECRET, WORDS = "sk-very-secret-0001", "the quick private sentence"

# Requests that change nothing that is kept, or only pass a question on. Reviewed by hand.
NO_EVENT = {
    "POST /api/room",
    "POST /api/kept/preview",
    "POST /api/models/discover",
    "POST /api/chatgpt/start",
    "POST /api/connections/<id>/test",
    "POST /api/connections/<id>/read",
    "POST /api/code/branches",
    "POST /api/code/tree",
    "POST /api/code/open",
    "POST /api/code/review",
    "POST /api/code/checks",
    "POST /api/scans/compare",
    "POST /api/deploy/build",
    "POST /api/deploy/runs",
    "POST /api/history/check",
    "POST /api/tasks/<id>/watch",
    "POST /api/notifications/seen",
    "PUT /api/notifications/settings",
    "POST /api/mail/test",
    "POST /api/connections/sign-in",
    "POST /api/feedback/link",
    "POST /api/feedback/<id>/vote",
    "POST /api/errors",
}
# What belongs to one person leaves no event, so that nobody can read it out of the history. tests/test_day.py checks this.
PRIVATE = {
    "PUT /api/day/settings",
    "POST /api/todos",
    "PUT /api/todos/<id>",
    "DELETE /api/todos/<id>",
    "POST /api/todos/tomorrow",
    "POST /api/suggestions",
    "POST /api/events",
    "DELETE /api/events/<id>",
    "PUT /api/events/<id>",
    "POST /api/events/<id>/answer",
    "POST /api/memories",
    "PUT /api/memories/<id>",
    "DELETE /api/memories/<id>",
    "POST /api/made",
    "PUT /api/made/<id>",
    "DELETE /api/made/<id>",
    "POST /api/made/<id>/versions/<name>",
    "POST /api/plans/<id>/no",
    "POST /api/plans/<id>/stop",
    "POST /api/views/<name>",
    "POST /api/made/<id>/report",
}
SEVERAL = {
    "POST /api/plans/<id>/yes",
    "POST /api/plans/<id>/undo",
    "POST /api/feedback/<id>/work",
}  # the plan and each of its changes, or the ticket that comes out of an idea. tests/test_plans.py and tests/test_ideas.py check this
SERVER_ONLY = {
    "POST /api/projects/<id>/guests",
    "DELETE /api/projects/<id>/guests/<person>",
    "DELETE /api/account/sessions/<id>",
    "DELETE /api/account/password",  # tests/test_sso_switch.py, because it needs a company sign-in
    "DELETE /api/account/ways/<id>",
    "PUT /api/closed/<kind>/<id>",
    "PUT /api/updates/teams/<id>",
    "POST /api/updates/release",
    "POST /api/connections/sign-in/finish",
    "POST /api/connections/github-app",
    "POST /api/tests/from-service",
    "POST /api/tokens",
    "DELETE /api/tokens/<id>",
    "POST /api/device",
    "POST /api/device/look",
    "POST /api/clients",
    "POST /api/clients/<id>/renew",
    "DELETE /api/clients/<id>",
    "POST /api/second/<id>/decide",
    "POST /api/identity/provisioning",
    "DELETE /api/identity/provisioning/<id>",
    "POST /api/identity/provisioning/<id>/resume",
    "POST /api/identity/providers",
    "PUT /api/identity/providers/<id>",
    "DELETE /api/identity/providers/<id>",
    "PUT /api/identity/providers/<id>/enabled",
    "PUT /api/identity/newcomers",
    "PUT /api/identity/only-company",
    "PUT /api/connections/<id>/access",
    "POST /api/account/password",
    "POST /api/account/sign-out-everywhere",
    "POST /api/people/<id>/reset",
}  # see test_guests.py, test_accounts.py, test_sso.py, test_scim.py, and test_updates.py. The example makes many events, see test_demo.py


class EveryChangeTests(AppCase):
    def setUp(self):
        super().setUp()
        github = FakeGitHub()

        def reply(r):
            if r["path"].split("?")[0].endswith("/actions/workflows"):
                return 200, {
                    "workflows": [{"id": 1, "name": "CI", "state": "active", "path": ".github/workflows/ci.yml"}]
                }
            if "/zipball/" in r["path"]:
                packed = io.BytesIO()
                with zipfile.ZipFile(packed, "w") as archive:
                    archive.writestr("o-r-1/src/a.py", "x = 1\n")
                return 200, packed.getvalue()
            if r["path"] == "/user":
                return 200, {}
            if r["host"] != "ai.example.com":
                return github(r)
            sent = json.dumps(r["json"])
            return 200, openai_reply(
                '[{"find": "", "replace": "new"}]' if "exact text copied" in sent else f"Answer: {WORDS}"
            )

        self.online(reply)
        self.used = set()

    def do(self, route, body=None, **parts):
        """Runs one request and expects exactly one event."""
        method, path = route.split(" ")
        self.used.add(route)
        before = self.events()
        path = re.sub(r"<(\w+)>", lambda m: parts[m[1]], path)
        result = server.dispatch(self.app, access.LOCAL_PERSON, method, path, body or {})
        if hasattr(result, "__next__"):
            list(result)
        while job := self.app.jobs.claim():
            self.app.jobs.run(job)
        self.assertEqual(self.events() - before, 1, route)
        return result

    def events(self):
        return self.app.db.one("SELECT count(*) AS n FROM activity")["n"]

    def test_every_change_makes_one_event_without_private_text(self):
        do, at = self.do, {}
        model = do(
            "POST /api/models",
            {"provider": "custom", "base_url": "https://ai.example.com/v1", "model": "m", "key": SECRET},
        )["id"]
        do(
            "PUT /api/models/<id>",
            {"name": "Better", "key": SECRET + "2", "context": 9000, "max_output": 2000},
            id=model,
        )
        do("POST /api/models/<id>/test", id=model)
        do("PUT /api/ai/policy", {"own_models": True, "unknown_as": "internal"})
        do("PUT /api/careful", {"rules": {"card": {"action": "hide"}}})
        do("POST /api/careful/wrong", {"kind": "card", "shape": "####"})
        do("PUT /api/ai/limits/<id>", {"tokens": 1000000}, id="personal")
        for on in (True, False):
            do("POST /api/ai/stop", {"on": on})
        do("PUT /api/appearance", {"name": "Acme", "brand": "#112233", "mode": "dark", "density": "compact"})
        talk = do("POST /api/conversations", {"model": model})["id"]
        do("POST /api/conversations/<id>/send", {"model": model, "text": WORDS}, id=talk)
        do("PUT /api/conversations/<id>", {"title": WORDS}, id=talk)
        do("DELETE /api/conversations/<id>", id=talk)
        do("POST /api/conversations/<id>/share", {"team": "personal"}, id=self.app.chat.create(model)["id"])
        own = do("POST /api/folders", {"name": WORDS, "instructions": WORDS})["id"]
        do("PUT /api/folders/<id>", {"name": WORDS + " 2"}, id=own)
        do("DELETE /api/folders/<id>", id=own)
        own = do("POST /api/my-files", {"name": WORDS + ".txt", "data": "eA=="})["id"]
        do("PUT /api/my-files/<id>", {"name": WORDS + " 2.txt"}, id=own)
        do("DELETE /api/my-files/<id>", id=own)
        shop = do("POST /api/applications", {"name": "Shop", "repositories": "o/r"})["id"]
        do("PUT /api/applications/<id>", {"name": "Shop", "owner": "Asha", "description": WORDS}, id=shop)
        do(
            "POST /api/applications/import",
            {"text": "apiVersion: backstage.io/v1\nkind: Component\nmetadata:\n  name: b"},
        )
        do("DELETE /api/applications/<id>", id=shop)
        project = do("POST /api/projects", {"name": "Rollout"})["id"]
        do("PUT /api/projects/<id>", {"name": "Rollout 2", "capacity": 5}, id=project)
        task = do("POST /api/projects/<id>/tasks", {"title": "One", "description": WORDS}, id=project)["id"]
        do("PUT /api/tasks/<id>", {"title": "One", "description": WORDS + " again", "version": 1, "points": 3}, id=task)
        do("POST /api/tasks/<id>/move", {"stage": 1}, id=task)
        do("PUT /api/projects/<id>/design", {"version": 0, "types": ["epic", "task"]}, id=project)
        do(
            "DELETE /api/views/<id>",
            id=do("POST /api/projects/<id>/views", {"name": "Mine", "settings": {}}, id=project)["id"],
        )
        do("POST /api/tasks/<id>/links", {"kind": "branch", "label": "x", "target": "y"}, id=task)
        do("POST /api/projects/<id>/import", {"items": [{"title": "From outside"}]}, id=project)
        do("POST /api/projects/<id>/assist", {"model": model, "question": WORDS}, id=project)
        do("DELETE /api/sprints/<id>", id=do("POST /api/projects/<id>/sprints", {"name": "Later"}, id=project)["id"])
        sprint = do("POST /api/projects/<id>/sprints", {"name": "One"}, id=project)["id"]
        do("PUT /api/sprints/<id>", {"name": "Two", "people": {"Asha": 5}}, id=sprint)
        do("POST /api/tasks/<id>/plan", {"sprint": sprint}, id=task)
        do("POST /api/sprints/<id>/start", id=sprint)
        do("POST /api/sprints/<id>/close", id=sprint)
        do("PUT /api/projects/<id>/shares", {"shares": "state"}, id=project)
        other = do("POST /api/projects/<id>/tasks", {"title": "Other"}, id=project)["id"]
        do("DELETE /api/needs/<id>", id=do("POST /api/tasks/<id>/needs", {"other": other}, id=task)["id"])
        comment = do("POST /api/tasks/<id>/comments", {"text": WORDS}, id=task)["id"]
        do("PUT /api/comments/<id>", {"text": WORDS + "."}, id=comment)
        do("DELETE /api/comments/<id>", id=comment)
        do(
            "DELETE /api/files/<id>",
            id=do(
                "POST /api/tasks/<id>/files",
                {"name": "a.txt", "data": base64.b64encode(WORDS.encode()).decode()},
                id=task,
            )["id"],
        )
        code = self.app.db.one("SELECT code FROM projects WHERE id=?", project)["code"]
        do(
            "POST /api/links",
            {"tickets": f"{code}-1", "kind": "report", "url": "https://ci.example.com/1", "label": "Report"},
        )
        do(
            "PUT /api/projects/<id>/channel",
            {"kind": "slack", "url": "https://hooks.slack.com/services/" + SECRET},
            id=project,
        )
        do("PUT /api/mail", {"host": "mail.example.com", "sender": "a@example.com", "password": SECRET})
        report = {
            "runs": [
                {
                    "tool": {"driver": {"name": "T"}},
                    "results": [
                        {
                            "ruleId": "R",
                            "message": {"text": "Weak hash"},
                            "locations": [{"physicalLocation": {"artifactLocation": {"uri": "a.py"}}}],
                        }
                    ],
                }
            ]
        }
        first = do("POST /api/scans/import", {"repo": "o/z", "branch": "main", "text": json.dumps(report)})["id"]
        issue = self.app.db.one("SELECT id FROM issues")["id"]
        do("POST /api/issues/<id>/mark", {"wrong": True}, id=issue)
        do("POST /api/issues/<id>/mark", {"wrong": False}, id=issue)
        do("PUT /api/issue-branch", {"repo": "o/z", "branch": "main"})
        do("PUT /api/issue-deadlines", {"4": 5, "3": 10, "2": 20, "1": 30})
        do("POST /api/issues/<id>/task", {"project": project}, id=issue)
        soon = (datetime.date.today() + datetime.timedelta(days=9)).isoformat()
        wish = do("POST /api/issues/<id>/exceptions", {"reason": WORDS, "until": soon}, id=issue)["id"]
        do("POST /api/exceptions/<id>/decide", {"yes": True}, id=wish)
        do("POST /api/exceptions/<id>/end", id=wish)
        with self.app.db.write() as db:
            db.execute("UPDATE issues SET joined_to='x'")
        do("POST /api/issues/<id>/split", id=issue)
        second = do(
            "POST /api/scans/import",
            {"repo": "o/z", "branch": "fix", "text": json.dumps({"runs": [{**report["runs"][0], "results": []}]})},
        )["id"]
        do("POST /api/proofs", {"before": first, "after": second})
        change = do(
            "POST /api/changes",
            {"kind": "access", "repo": "o/z", "commit": "b" * 40, "title": "Give access", "note": WORDS},
        )["id"]
        do("POST /api/changes/<id>/decide", {"yes": True}, id=change)
        do(
            "POST /api/tests",
            {"repo": "o/z", "commit": "b" * 40, "text": "<testsuite><testcase name='a'/></testsuite>"},
        )
        place = do("POST /api/environments", {"name": "Test", "repo": "o/z"})["id"]
        do("PUT /api/environments/<id>", {"name": "Test 2", "repo": "o/z", "approvals": 1}, id=place)
        do("POST /api/environments/<id>/lock", {"reason": ""}, id=place)
        until = datetime.datetime.now(datetime.UTC)
        do(
            "DELETE /api/freezes/<id>",
            id=do(
                "POST /api/freezes",
                {
                    "name": "Holidays",
                    "starts": until.isoformat(),
                    "ends": (until + datetime.timedelta(days=1)).isoformat(),
                },
            )["id"],
        )
        release = do("POST /api/releases", {"environment": place, "version": "1.0", "commit": "b" * 40})["id"]
        do("POST /api/releases/<id>/decide", {"yes": True}, id=release)
        do("POST /api/releases/<id>/start", id=release)
        do("POST /api/releases/<id>/finish", {"result": "done"}, id=release)
        urgent = do(
            "POST /api/releases",
            {"environment": place, "version": "1.1", "commit": "b" * 40, "emergency": True, "reason": WORDS},
        )["id"]
        do("POST /api/releases/<id>/decide", {"yes": True}, id=urgent)
        do("POST /api/releases/<id>/start", id=urgent)
        do("POST /api/releases/go", {"environment": "Test 2", "repo": "o/z", "commit": "b" * 40})
        do("POST /api/releases/<id>/finish", {"result": "failed"}, id=urgent)
        do("POST /api/releases/<id>/review", {"text": WORDS}, id=urgent)
        do("DELETE /api/environments/<id>", id=place)
        do("POST /api/bin/<id>/restore", id=do("DELETE /api/tasks/<id>", id=task)["id"])
        do("DELETE /api/bin/<id>", id=do("DELETE /api/tasks/<id>", id=task)["id"])
        do("DELETE /api/projects/<id>", id=project)
        connection = do("POST /api/connections", {"connector": "github", "fields": {"token": SECRET}})["id"]
        do(
            "PUT /api/connections/<id>",
            {"name": "Code", "allowed": ["o/r"], "fields": {"token": SECRET + "3"}},
            id=connection,
        )
        at = {"connection": connection, "repo": "o/r", "branch": "main"}
        do("POST /api/code/add", {**at, "path": "new.py", "content": WORDS})
        do("POST /api/code/discard", {**at, "path": "new.py"})
        do("POST /api/code/propose", {**at, "model": model, "request": WORDS, "content": "", "path": "a.py"})
        do(
            "POST /api/code/save",
            {**at, "path": "src/a.py", "content": WORDS, "original": "x = 1\n", "commit": "a" * 40},
        )
        ticket = do("POST /api/code/publish", {**at, "title": "Change", "body": WORDS})
        do("POST /api/approvals/<id>/confirm", id=ticket["id"])
        do(
            "POST /api/connections/<id>/prepare",
            {"operation": "create_issue", "params": {"owner": "o", "repo": "r", "title": "T", "body": WORDS}},
            id=connection,
        )
        do("POST /api/deploy/prepare", {**at, "workflow": 1})
        do("POST /api/scans", at)
        do("POST /api/scans/import", {"repo": "o/r", "branch": "main", "text": json.dumps({"runs": []})})
        do("DELETE /api/connections/<id>", id=connection)
        do("DELETE /api/models/<id>", id=model)
        do("POST /api/chatgpt/sign-out")
        division = do("POST /api/divisions", {"name": "D"})["id"]
        team = do("POST /api/teams", {"name": "T", "division": division})["id"]
        with access.acting_as(access.SYSTEM):
            person = self.app.people.add_person("Asha", "asha@example.com")
        do("POST /api/teams/<id>/members", {"person": person, "role": "developer"}, id=team)
        do("DELETE /api/teams/<id>/members/<person>/<role>", id=team, person=person, role="developer")
        do("POST /api/teams/<id>/invitations", {"name": "Ben", "email": "ben@example.com", "role": "qa"}, id=team)
        do("PUT /api/teams/<id>/totals-only", {"on": True}, id=team)
        do("DELETE /api/invitations/<id>", id=self.app.people.invitations(team)[0]["id"])
        do("PUT /api/people/<id>", {"status": "disabled"}, id=person)
        with access.acting_as(access.SYSTEM):
            after = self.app.people.add_person("Eve", "eve@example.com")
        do("POST /api/people/<id>/hand-over", {"to": after}, id=person)
        do("PUT /api/kept", {"chats": 30})
        role = do("POST /api/roles", {"name": "Reader", "permissions": ["work.read"]})["id"]
        do("PUT /api/roles/<id>", {"name": "Reader", "permissions": ["work.read", "scan.read"]}, id=role)
        do("DELETE /api/roles/<id>", id=role)
        with self.app.db.write() as db:
            db.execute(
                "INSERT INTO jobs(id,kind,payload,person_id,needed,run_after,created,status) VALUES('dead','jobs.clean','{}','local','',0,0,'dead')"
            )
        do("POST /api/jobs/<id>/retry", id="dead")
        do(
            "POST /api/made/<id>/share",
            {"team": "personal"},
            id=self.app.day.keep({"kind": "document", "title": WORDS, "content": {"text": WORDS}})["id"],
        )
        for f in facts():
            f.changes(self.do)
        said = self.do("POST /api/feedback", {"kind": "idea", "title": "An idea", "text": WORDS})["id"]
        self.do("PUT /api/feedback/<id>", {"state": "done", "answer": WORDS}, id=said)
        self.do("DELETE /api/feedback/<id>", id=said)
        with patch.dict(FEATURES, {"extra": ("Extra", "Of a module")}):
            self.do("PUT /api/updates/features/<name>", {"stage": "early"}, name="extra")
        self.assertEqual(
            self.changing()
            - self.used
            - NO_EVENT
            - PRIVATE
            - SEVERAL
            - SERVER_ONLY
            - {r for f in facts() for r in (*f.no_event, *f.elsewhere)},
            set(),
            "new routes need a line in this test",
        )
        everything = json.dumps(self.app.db.rows("SELECT * FROM activity"))
        for private in (SECRET, "private sentence"):
            self.assertNotIn(private, everything)

    @staticmethod
    def changing():
        return {f"{r.method} {r.path}" for r in server.ROUTES if r.method != "GET"}

    def test_every_event_name_is_used_and_known(self):
        code = "".join(
            p.read_text(encoding="utf-8") for p in Path(server.__file__).parent.rglob("*.py") if p.name != "history.py"
        )
        self.assertEqual([e for e in EVENTS if f'"{e}"' not in code], [])


class HistoryTests(AppCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.copy = Path(folder.name) / "copy"
        self.history = History(self.app.db, self.app.vault, str(self.copy))

    def add(self, count, team=""):
        with self.app.db.write() as db:
            for n in range(count):
                log(
                    db,
                    "project.created",
                    f"Project {n}",
                    team=team,
                    before={"points": n},
                    after={"points": n + 1, "description": "long text"},
                )

    @contextlib.contextmanager
    def tampering(self):
        """Someone with full rights on the database, who removes the protection first."""
        if self.app.db.shared:
            import os

            import psycopg
            from psycopg.conninfo import make_conninfo

            name = self.app.db.one("SELECT current_database() AS n")["n"]
            with psycopg.connect(make_conninfo(os.environ["ASTRAFORGE_TEST_PG"], dbname=name), autocommit=True) as db:
                db.execute("ALTER TABLE activity DISABLE TRIGGER USER; ALTER TABLE seals DISABLE TRIGGER USER")
                yield db
        else:
            db = sqlite3.connect(self.app.db.path, isolation_level=None)
            for name in ("activity_no_update", "activity_no_delete", "seals_no_update", "seals_no_delete"):
                db.execute(f"DROP TRIGGER {name}")
            yield db
            db.close()

    def test_before_and_after_show_only_what_changed(self):
        self.assertEqual(changes({"a": 1, "b": 2}, {"a": 1, "b": 3}), {"before": {"b": 2}, "after": {"b": 3}})
        self.add(1)
        found = self.history.list({})[0]
        self.assertEqual(
            (found["before"], found["after"], found["person"], found["event"]),
            ({"points": 0}, {"points": 1, "description": "(not shown)"}, "You", "project.created"),
        )

    def test_sealed_events_check_out(self):
        self.add(5)
        self.assertEqual(self.history.seal(), 5)
        self.add(3)
        self.assertEqual((self.history.seal(), self.history.seal()), (3, 0))
        self.assertEqual(self.history.check(), {"events": 8, "copied": 8, "problems": []})

    def check_after(self, *sql):
        self.add(6)
        self.history.seal()
        with self.tampering() as db:
            for statement in sql:
                db.execute(statement)
        return " ".join(self.history.check()["problems"])

    def test_a_changed_event_is_found(self):
        self.assertIn(
            "Event 3 was changed", self.check_after("UPDATE activity SET target='Other' WHERE target='Project 2'")
        )

    def test_a_removed_event_is_found(self):
        self.assertIn("Event 3 was removed", self.check_after("DELETE FROM activity WHERE target='Project 2'"))

    def test_an_event_removed_with_its_seal_is_found(self):
        self.assertIn(
            "Events 3 to 3 are missing",
            self.check_after("DELETE FROM seals WHERE number=3", "DELETE FROM activity WHERE target='Project 2'"),
        )

    def test_removing_the_newest_events_is_found_with_the_outside_copy(self):
        found = self.check_after(
            "DELETE FROM seals WHERE number>4", "DELETE FROM activity WHERE target IN ('Project 4','Project 5')"
        )
        self.assertIn("Event 5 is in the outside copy", found)

    def test_a_lost_outside_copy_is_found(self):
        self.add(2)
        self.history.seal()
        next(self.copy.glob("*.jsonl")).unlink()
        self.assertIn("missing from the outside copy", " ".join(self.history.check()["problems"]))

    def test_the_command(self):
        self.add(2)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(check_command(self.app.db, self.app.vault), 0)
            with self.tampering() as db:
                db.execute("UPDATE activity SET result='x' WHERE target='Project 1'")
            self.assertEqual(check_command(self.app.db, self.app.vault), 1)
        self.assertIn("Event 2 was changed.", out.getvalue())

    def test_events_that_were_never_sealed_are_found(self):
        self.add(1)
        with self.tampering() as db:
            db.execute(f"UPDATE activity SET time={time.time() - 1000}")
        self.assertIn("1 older events were never sealed", " ".join(self.history.check()["problems"]))

    def test_search_filter_and_pages(self):
        self.add(12)
        with self.app.db.write() as db:
            log(db, "team.created", "100% done_x")
        find = lambda **q: [r["target"] for r in self.history.list(q)]
        self.assertEqual(find(search="PROJECT 11"), ["Project 11"])
        self.assertEqual(find(search="100% done_"), ["100% done_x"])
        self.assertEqual(find(search="%"), ["100% done_x"])
        self.assertEqual(find(event="team.created"), ["100% done_x"])
        self.assertEqual(find(since="2100-01-01"), [])
        first = self.history.list({}, 5)
        self.assertEqual(
            [r["target"] for r in self.history.list({"older": str(first[-1]["id"])}, 5)],
            ["Project 7", "Project 6", "Project 5", "Project 4", "Project 3"],
        )
        with self.assertRaises(AppError):
            find(since="yesterday")

    def test_export_is_safe_for_spreadsheets(self):
        with self.app.db.write() as db:
            log(db, "team.created", '=HYPERLINK("http://x")')
        self.assertIn("\"'=HYPERLINK", self.history.export({"format": "csv"})["text"])
        self.assertEqual(
            json.loads(self.history.export({"format": "jsonl"})["text"])["target"], '=HYPERLINK("http://x")'
        )

    def test_people_see_the_history_of_their_teams_and_their_own(self):
        self.add(1, "a")
        self.add(1, "b")
        with access.acting_as(access.Actor("p", "P", {"a": frozenset({"history.read"})})):
            self.assertEqual({r["team"] for r in self.history.list({})}, {"a"})
            self.assertEqual(
                {json.loads(line)["team"] for line in self.history.export({"format": "jsonl"})["text"].splitlines()},
                {"a"},
            )


if __name__ == "__main__":
    unittest.main()
