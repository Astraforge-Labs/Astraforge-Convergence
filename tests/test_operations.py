# SPDX-License-Identifier: AGPL-3.0-only
import contextlib
import io
import json
import os
import re
import time
import unittest
from importlib.util import find_spec
from unittest.mock import patch

from astraforge import monitor
from astraforge.errors import AppError, ServiceError
from astraforge.jobs import Worker
from astraforge.release import Release, activate, system
from tests.support import AppCase

PRIVATE = ("Asha", "asha@example.com", "sk-planted-key", "planted words", "198.51.100.7")


class ReleaseTests(AppCase):
    def work(self, name, seconds=0.6, until=None):
        release = Release(self.app.db, name)
        worker = Worker(self.app.jobs, 1, release.active, release.beat)
        worker.start()
        end = time.monotonic() + (
            30 if until else seconds
        )  # a slow computer may take longer, and a job that must run gets that time
        while time.monotonic() < end and not (until and until()):
            time.sleep(0.05)
        worker.stop(5)

    def test_only_the_active_release_runs_jobs(self):
        done = []
        self.app.jobs.handlers["count"] = lambda payload, job: done.append(job)
        activate(self.app.db, "blue")
        job = self.app.jobs.add("count", {})
        self.work("green")
        self.assertEqual(done, [])
        self.work("blue", until=lambda: done)
        self.assertEqual(done, [job])
        activate(self.app.db, "green")
        self.app.jobs.add("count", {})
        self.work("blue")
        self.assertEqual(len(done), 1)
        self.work("green", until=lambda: len(done) > 1)
        self.assertEqual(len(done), 2)

    def test_without_a_choice_every_server_works(self):
        self.assertTrue(Release(self.app.db, "any").active())
        with self.assertRaises(AppError):
            activate(self.app.db, "a b")

    def test_the_page_names_what_needs_attention(self):
        app = self.app
        app.release.beat()
        self.assertEqual([p for p in system(app)["problems"] if "sealed" not in p], [])
        activate(app.db, "gone")
        app.jobs.handlers["bad"] = lambda payload, job: (_ for _ in ()).throw(AppError("No."))
        app.jobs.add("bad", {})
        app.jobs.run(app.jobs.claim())
        with app.db.write() as db:
            db.execute(
                "INSERT INTO connections(id,connector,name,config,created,team_id,status) VALUES('c','github','x','{}',1,'personal','failing')"
            )
        app.release.started = time.time()
        with patch("astraforge.release.time.time", return_value=time.time() + 3 * 86400):
            found = system(app)
        text = " ".join(found["problems"])
        for words in ("1 jobs failed", "1 connections", "active release gone", "is late"):
            self.assertIn(words, text)
        self.assertEqual(found["dead"][0]["error"], "No.")


class LogTests(AppCase):
    @contextlib.contextmanager
    def lines(self):
        out = io.StringIO()
        with patch.object(monitor, "on", True), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            found = []
            yield found
        self.raw = out.getvalue()
        found += [json.loads(line) for line in self.raw.splitlines() if line.startswith("{")]

    @unittest.skipUnless(find_spec("argon2") and find_spec("waitress"), "needs the server packages")
    def test_a_request_can_be_followed_into_its_job_without_private_text(self):
        from astraforge.teamserver import Application, Settings, TeamGate

        app = self.app
        app.add_team_services("https://a.example.com")
        team = app.people.add_team("Payments", None)["id"]
        asha = app.people.add_person("Asha", "asha@example.com")
        app.people.give(asha, "tech_lead", team)
        settings = Settings("https://a.example.com")
        server = Application(app, TeamGate(app, settings), settings)
        session = app.accounts.session(asha)

        def ask(method, path, body=None, trace="", token=""):
            raw, seen = json.dumps(body or {}).encode(), []
            env = {
                "REQUEST_METHOD": method,
                "PATH_INFO": path,
                "QUERY_STRING": "",
                "REMOTE_ADDR": "198.51.100.7",
                "HTTP_HOST": "a.example.com",
                "HTTP_ORIGIN": "https://a.example.com",
                "CONTENT_TYPE": "application/json",
                "CONTENT_LENGTH": str(len(raw)),
                "HTTP_COOKIE": f"__Host-astraforge={session}",
                "HTTP_TRACEPARENT": trace,
                "wsgi.input": io.BytesIO(raw),
                **({"HTTP_AUTHORIZATION": token} if token else {}),
            }
            if path == "/metrics":
                env.pop("HTTP_COOKIE")
            parts = server(env, lambda status, headers: seen.append(status))
            body = b"".join(parts)
            getattr(parts, "close", lambda: None)()
            return int(seen[0].split()[0]), body

        trace = "ab" * 16
        with self.lines() as lines:
            app.jobs.handlers["scan"] = lambda payload, job: (_ for _ in ()).throw(ServiceError("planted words", 404))
            with patch.object(type(app.db), "shared", True):
                status, reply = ask(
                    "POST",
                    "/api/scans",
                    {"connection": "planted words", "repo": "sk-planted-key", "branch": "main"},
                    f"00-{trace}-{'cd' * 8}-01",
                )
            self.assertEqual(status, 200, reply)
            while job := app.jobs.claim():
                app.jobs.run(job)
            app.projects.list = lambda: 1 / 0
            self.assertEqual(ask("GET", "/api/projects")[0], 500)
            ask("GET", f"/api/projects/{asha}planted")
            ask("POST", "/api/tasks/x/move", {"stage": "sk-planted-key"})
        same = [line for line in lines if line["trace_id"] == trace]
        self.assertEqual(
            [(line["event"], line.get("kind") or line.get("route")) for line in same],
            [("request", "/api/scans"), ("job", "scan")],
        )
        self.assertIn("/api/projects/<id>", {line.get("route") for line in lines})
        self.assertTrue(any(line["event"] == "error" and line["error"] == "ZeroDivisionError" for line in lines))
        for private in (*PRIVATE, asha, session):
            self.assertNotIn(private, self.raw)
        self.assertEqual(ask("GET", "/metrics")[0], 404)
        with patch.dict(os.environ, {"ASTRAFORGE_METRICS_TOKEN": "a-long-enough-token"}):
            self.assertEqual(ask("GET", "/metrics", token="Bearer x")[0], 404)
            status, text = ask("GET", "/metrics", token="Bearer a-long-enough-token")
        self.assertEqual(status, 200)
        for line in text.decode().splitlines():
            self.assertRegex(line, r"^(# (HELP|TYPE) \w+ .+|\w+(\{(\w+=\"[^\"]*\",?)+\})? [-+0-9.e]+)$")
        self.assertRegex(
            text.decode(), r'astraforge_request_seconds_count\{method="POST",route="/api/scans",status="200"\} 1'
        )
        self.assertIn("astraforge_job_seconds_bucket", text.decode())
        for private in (*PRIVATE, asha):
            self.assertNotIn(private, text.decode())

    def test_a_new_field_needs_a_look_first(self):
        with self.assertRaises(ValueError):
            monitor.event("x", email="a@example.com")

    def test_a_wrong_trace_from_outside_is_replaced(self):
        for header in ("", "x", "00-" + "0" * 32 + "-" + "1" * 16 + "-01", "00-" + "A" * 32 + "-" + "1" * 16 + "-01"):
            self.assertTrue(re.fullmatch(r"[0-9a-f]{32}", monitor.begin(header)["trace"]))
            self.assertNotEqual(monitor.trace(), "0" * 32)


if __name__ == "__main__":
    unittest.main()
