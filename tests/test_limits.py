# SPDX-License-Identifier: AGPL-3.0-only
"""Refused attempts, too many requests, how long data stays, and long lists."""

import json
import time
from unittest.mock import patch

from astraforge import access, guard, web
from astraforge.access import EVERYWHERE
from astraforge.errors import AppError
from tests.test_people import PeopleCase


class Gate:
    """Lets one person in, without a sign-in."""

    origins = ("http://test",)

    def __init__(self, person):
        self.who = person

    def before(self, request):
        return None

    def person(self, request):
        return self.who


class GuardCase(PeopleCase):
    def setUp(self):
        super().setUp()
        if not self.app.db.shared:
            self.skipTest("The personal edition has one person.")
        self.ben, self.audit = (
            self.person("Ben", ("developer", self.red)),
            self.person("Audit", ("auditor", EVERYWHERE)),
        )
        self.admin = self.person("Admin", ("access_admin", EVERYWHERE))

    def ask(self, who, method, path, token=False):
        body = b"{}"
        request = web.Request(
            method,
            path,
            "",
            {"origin": "http://test", "content-type": "application/json", "content-length": "2"},
            lambda n: body,
            "10.0.0.1",
            token,
        )
        return web.respond(self.app, Gate(who), request)


class RefusedTests(GuardCase):
    def test_a_refused_attempt_is_in_the_history_once(self):
        for _ in range(3):
            self.assertEqual(self.ask(self.ben, "GET", "/api/people").status, 403)
        self.assertEqual(self.app.guard.write(), {"events": 1, "warnings": 0})
        self.ask(self.ben, "GET", "/api/people")
        self.assertEqual(self.app.guard.write()["events"], 0)  # the same within an hour adds nothing
        found = [e for e in self.call(self.audit, "GET", "/api/history") if e["event"] == "access.refused"]
        self.assertEqual(
            [(e["person"], e["target"], e["result"]) for e in found], [("Ben", "GET /api/people", "3 times")]
        )

    def test_administrators_hear_of_someone_who_searches(self):
        for _ in range(guard.MANY):
            self.ask(self.ben, "GET", "/api/people")
        for n in range(guard.SEARCHING):
            self.ask(self.ben, "GET", f"/api/tasks/{n:032x}")
        self.assertEqual(self.app.guard.write()["warnings"], 1)
        self.assertEqual(self.app.guard.write()["warnings"], 0)
        told = self.call(self.admin, "GET", "/api/notifications")["items"]
        self.assertEqual([n["kind"] for n in told], ["refused"])
        self.assertIn("Ben was refused 30 times", told[0]["title"])
        self.assertEqual(self.call(self.ben, "GET", "/api/notifications")["items"], [])

    def test_the_address_never_ends_up_in_the_history(self):
        self.ask(self.ben, "PUT", "/api/people/' OR 1=1 --")
        self.ask(self.ben, "PUT", "/api/' OR 1=1 --")
        self.app.guard.write()
        with access.acting_as(access.SYSTEM):
            self.assertNotIn("OR 1=1", json.dumps(self.app.db.rows("SELECT * FROM activity")))


class SpeedTests(GuardCase):
    def test_too_many_requests_wait(self):
        self.app.guard.limit = 5
        with patch("astraforge.guard.time.time", return_value=60_000_030.0):
            answers = [self.ask(self.ben, "GET", "/api/me") for _ in range(6)]
            self.assertEqual([a.status for a in answers], [200] * 5 + [429])
            self.assertEqual(answers[-1].headers["Retry-After"], "31")
            self.assertEqual(self.ask(self.audit, "GET", "/api/me").status, 200)  # others go on
            self.assertEqual(
                self.ask(self.ben, "GET", "/api/me", token=True).status, 200
            )  # and so does a script beside its person
        with patch("astraforge.guard.time.time", return_value=60_000_061.0):
            self.assertEqual(self.ask(self.ben, "GET", "/api/me").status, 200)

    def test_the_number_comes_from_the_settings(self):
        self.assertEqual(
            [
                guard.per_minute({}),
                guard.per_minute({"ASTRAFORGE_REQUESTS_PER_MINUTE": "5000"}),
                guard.per_minute({"ASTRAFORGE_REQUESTS_PER_MINUTE": "1"}),
            ],
            [600, 5000, 60],
        )
        with self.assertRaises(SystemExit):
            guard.per_minute({"ASTRAFORGE_REQUESTS_PER_MINUTE": "many"})


class KeptTests(PeopleCase):
    def test_old_data_goes_and_the_rest_stays(self):
        now, day = time.time(), 86400
        self.assertEqual(self.app.keep.clean(), {})  # at first everything stays
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            for name, age in (("old", 40), ("new", 5)):
                db.execute(
                    "INSERT INTO conversations(id,title,created,updated,person_id) VALUES(?,?,?,?,'someone')",
                    (name, name, now - age * day, now - age * day),
                )
                db.execute(
                    "INSERT INTO messages(conversation_id,role,content,created) VALUES(?,'user','x',?)", (name, now)
                )
                db.execute(
                    "INSERT INTO todos(id,person_id,text,done,created) VALUES(?,'someone',?,?,?)",
                    (name, name, now - age * day, now),
                )
            db.execute(
                "INSERT INTO todos(id,person_id,text,done,created) VALUES('open','someone','open',NULL,?)",
                (now - 900 * day,),
            )
        with access.acting_as(access.LOCAL_PERSON):
            self.app.keep.save({"chats": 30, "todos": "30"})
        self.assertEqual(self.app.keep.clean(), {"chats": 1, "todos": 1})
        with access.acting_as(access.SYSTEM):
            left = lambda table, column="id": {r[column] for r in self.app.db.rows(f"SELECT {column} FROM {table}")}
            self.assertEqual(
                (left("conversations"), left("messages", "conversation_id"), left("todos")),
                ({"new"}, {"new"}, {"new", "open"}),
            )
            events = self.app.db.rows("SELECT event,result FROM activity WHERE event LIKE 'keep.%' ORDER BY id")
        self.assertEqual(
            [tuple(e.values()) for e in events], [("keep.changed", "done"), ("keep.cleaned", "1 chats, 1 todos")]
        )

    def test_the_longest_rule_that_fits_counts_and_the_preview_is_the_result(self):
        now, day, red, blue = (
            time.time(),
            86400,
            self.person("Red", ("developer", self.red)),
            self.person("Blue", ("developer", self.blue)),
        )
        both = self.person("Both", ("developer", self.red), ("developer", self.blue))
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            for who in (red, blue, both):
                for age in (20, 100):
                    db.execute(
                        "INSERT INTO conversations(id,title,created,updated,person_id) VALUES(?,'t',1,?,?)",
                        (f"{who.name}{age}", now - age * day, who.id),
                    )
            db.execute(
                "INSERT INTO messages(conversation_id,role,content,created,work) VALUES('Red100','assistant','x',1,?)",
                (json.dumps({"levels": ["internal", "restricted"]}),),
            )
        with access.acting_as(access.LOCAL_PERSON):
            project = self.app.projects.create({"name": "P", "team": self.red})["id"]
            for title in ("done", "open"):
                task = self.app.projects.add_task(project, {"title": title})["id"]
                with access.acting_as(access.SYSTEM), self.app.db.write() as db:
                    db.execute("UPDATE tasks SET updated=1,stage=? WHERE id=?", (3 if title == "done" else 1, task))
            wish = {
                "chats": 7,
                "special": [
                    {"what": "chats", "team": self.blue, "days": 50},
                    {"what": "chats", "level": "restricted", "days": 0},
                    {"what": "tickets", "team": self.red, "days": 90},
                ],
            }
            before = self.app.keep.preview(wish)["gone"]
            self.assertEqual({g["id"]: g["count"] for g in before}, {"chats": 3, "tickets": 1})
            self.assertEqual(self.app.keep.special(), [])
            self.app.keep.save(wish)
        self.assertEqual(self.app.keep.clean(), {"chats": 3, "tickets": 1})
        with access.acting_as(access.SYSTEM):
            self.assertEqual(
                {r["id"] for r in self.app.db.rows("SELECT id FROM conversations")}, {"Red100", "Blue20", "Both20"}
            )
            self.assertEqual([r["title"] for r in self.app.db.rows("SELECT title FROM tasks")], ["open"])

    def test_a_hold_is_stronger_than_every_rule(self):
        ann, ben = self.person("Ann", ("developer", self.red)), self.person("Ben", ("developer", self.blue))
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            for who in (ann, ben):
                db.execute(
                    "INSERT INTO conversations(id,title,created,updated,person_id) VALUES(?,'t',1,1,?)",
                    (who.name, who.id),
                )
            db.execute(
                "INSERT INTO holds(id,number,kind,target,name,reason,state,by_id,by_name,created) VALUES('h',1,'team',?,'Red','r','counts','x','x',1)",
                (self.red,),
            )
        with access.acting_as(access.LOCAL_PERSON):
            self.assertEqual(
                (self.app.keep.preview({"chats": 7})["gone"][0]["count"], self.app.keep.preview({"chats": 7})["holds"]),
                (1, 1),
            )
            self.app.keep.save({"chats": 7})
        self.app.keep.clean()
        with access.acting_as(access.SYSTEM):
            self.assertEqual([r["id"] for r in self.app.db.rows("SELECT id FROM conversations")], ["Ann"])

    def test_only_sensible_times(self):
        with access.acting_as(access.LOCAL_PERSON):
            for wrong in (
                {"what": "usage", "team": self.red},
                {"what": "files", "level": "restricted"},
                {"what": "chats"},
                {"what": "chats", "team": "none"},
                {"what": "chats", "team": self.red, "days": 2},
                {"what": "chats", "level": "secret"},
                "x",
            ):
                with self.subTest(wrong), self.assertRaises(AppError):
                    self.app.keep.save({"special": [wrong]})
        with access.acting_as(access.LOCAL_PERSON):
            for wrong in ({"chats": 1}, {"usage": 5}, {"chats": 99999}, {"chats": "x"}, {"chats": -5}):
                with self.subTest(wrong), self.assertRaises(AppError):
                    self.app.keep.save(wrong)


class LongListTests(PeopleCase):
    def test_issues_come_in_parts(self):
        ben = self.person("Ben", ("developer", self.red))
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.executemany(
                """INSERT INTO issues(id,team_id,repo,mark,tool,rule,type,severity,title,advice,path,line,numbers,package,state,first_seen,last_seen,due,fingerprint,why)
                              VALUES(?,?,?,?,'t','r','Code',?,?,'','a.py',1,'[]','','open',0,0,'2999-01-01',?,'')""",
                [
                    (
                        f"{n:03}",
                        self.red,
                        "o/even" if n % 2 == 0 else "o/odd",
                        str(n),
                        1 + n % 4,
                        f"Issue 100% {n}",
                        str(n),
                    )
                    for n in range(100)
                ],
            )
        ask = lambda **q: self.call(ben, "GET", "/api/issues", q)
        first, second = ask(limit="60"), ask(limit="60", start="60")
        self.assertEqual(
            (first["total"], len(first["issues"]), len(second["issues"]), first["levels"]),
            (100, 60, 40, {"1": 25, "2": 25, "3": 25, "4": 25}),
        )
        self.assertEqual(len({i["id"] for i in first["issues"] + second["issues"]}), 100)
        self.assertEqual(
            [
                ask(text="100%")["total"],
                ask(text="100_")["total"],
                ask(repository="even")["total"],
                ask(level="4")["total"],
                ask(severity="3")["total"],
                ask(late="1")["total"],
                ask(limit="x", start="-1")["total"],
            ],
            [100, 0, 50, 25, 50, 0, 100],
        )


del PeopleCase
