# SPDX-License-Identifier: AGPL-3.0-only
"""The lab finds planted weaknesses, finds nothing in the app as it is, and cannot reach anything outside."""

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from astraforge import access, readers, sandbox, web

ROOT = Path(__file__).resolve().parent.parent
SERVER = bool(find_spec("argon2") and find_spec("waitress"))
if SERVER:
    from lab import attacks
    from lab.copy import Copy


@unittest.skipUnless(SERVER, "needs the server packages")
class AttackTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.copy = Copy(Path(folder.name))
        self.addCleanup(self.copy.close)

    def find(self, only=None):
        return {f["attack"].id for f in attacks.run(self.copy, only)}

    def test_the_app_as_it_is(self):
        self.assertEqual([f"{f['attack'].id}: {f['problem']}" for f in attacks.run(self.copy)], [])

    def test_each_planted_weakness_is_found(self):
        copy, who = self.copy, self.copy.app.people
        everyone = access.Actor("someone", "Someone", {access.EVERYWHERE: frozenset(access.PERMISSIONS)})
        static, real_body = web.static, web.own_body

        def leaky(path):
            return web.Response(200, b"root:x", "text/plain") if ".." in path or "etc" in path else static(path)

        holes = {
            "no-sign-in": patch.object(copy.gate, "person", lambda request: everyone),
            "other-team": patch.object(
                who,
                "actor",
                lambda person: access.Actor(person, "P", {access.EVERYWHERE: frozenset(access.PERMISSIONS)}),
            ),
            "other-website": patch.object(
                web,
                "own_body",
                lambda gate, request: (
                    json.loads(request.read(int(request.headers["content-length"] or 0)) or b"{}")
                    if request.headers.get("content-type")
                    else real_body(gate, request)
                ),
            ),
            "query-text": patch.object(
                copy.app.projects,
                "get",
                lambda project: copy.app.db.rows(f"SELECT * FROM projects WHERE id='{project}'"),
            ),
            "files": patch.object(web, "static", leaky),
            "inner-address": patch.object(copy.app.models, "discover", lambda data: [{"id": "x"}]),
            "page-text": patch.dict(
                web.HEADERS, {"Content-Security-Policy": "default-src *; script-src 'unsafe-inline'"}
            ),
            "guessing": patch.object(copy.app.accounts, "_limit", lambda *a: None),
            "token": patch.object(copy.app.tokens, "who", lambda token: everyone)
            if hasattr(copy.app.tokens, "who")
            else patch.object(access, "through_token", lambda: False),
            "errors": patch.object(web.Request, "json", lambda request: (_ for _ in ()).throw(RuntimeError("x"))),
        }
        for name, hole in holes.items():
            with self.subTest(name), hole:
                self.assertIn(name, self.find(name))
        self.assertEqual({a.id for a in attacks.ATTACKS} - set(holes), {"large"})  # waitress itself refuses those

    def test_ideas_are_only_requests_and_the_lab_decides(self):
        wanted = [
            {"who": "nobody", "method": "GET", "path": "/api/tasks/{task}", "body": {}},
            {
                "who": "developer",
                "method": "PUT",
                "path": "/api/projects/{project}",
                "body": {"name": "taken", "team": "{team}"},
            },
            {"who": "auditor", "method": "GET", "path": "/api/projects/{project}?team={team}", "body": {}},
        ]
        self.assertEqual(list(attacks.ideas(self.copy, wanted)), [])
        everyone = access.Actor("someone", "Someone", {access.EVERYWHERE: frozenset(access.PERMISSIONS)})
        with patch.object(self.copy.gate, "person", lambda request: everyone):
            found = list(attacks.ideas(self.copy, wanted))
        self.assertEqual(len(found), 3)
        self.assertIn("changed a record of another team", found[1])

    def test_findings_become_issues(self):
        found = [{"attack": attacks.ATTACKS[0], "problem": "GET /api/x answers 200."}]
        self.assertEqual(readers.read(json.dumps(attacks.sarif(found)))["findings"][0]["severity"], 4)
        with access.acting_as(self.copy.app.people.actor(self.copy.people["tech_lead"])):
            self.copy.app.cops.import_sarif("astraforge/lab", "main", json.dumps(attacks.sarif(found)))
            issue = next(i for i in self.copy.app.db.rows("SELECT * FROM issues") if i["repo"] == "astraforge/lab")
            self.copy.app.issues.to_task(issue["id"], self.copy.ids["projects"])
            self.assertIn("without signing in", json.dumps(self.copy.app.projects.get(self.copy.ids["projects"])))


@unittest.skipUnless(sys.platform == "linux" and sandbox.available(), "needs Linux with unshare")
class IsolationTests(unittest.TestCase):
    def try_python(self, code, **more):
        with tempfile.TemporaryDirectory() as folder:
            return sandbox.run([sys.executable, "-c", code], Path(folder), **more)

    def test_nothing_outside_answers(self):
        """A server on this very computer is as far outside as the internet."""
        real = http.server.ThreadingHTTPServer(("0.0.0.0", 0), http.server.SimpleHTTPRequestHandler)
        threading.Thread(target=real.serve_forever, daemon=True).start()
        self.addCleanup(real.server_close)
        self.addCleanup(real.shutdown)
        code = f"""import socket
for host in ("127.0.0.1", "1.1.1.1", "169.254.169.254"):
    try: socket.create_connection((host, {real.server_port} if host[0:3] == "127" else 443), 2); print("REACHED", host)
    except OSError: print("cut off", host)
try: socket.getaddrinfo("example.com", 443); print("REACHED names")
except OSError: print("cut off names")"""
        self.assertEqual(
            self.try_python(code), (0, "cut off 127.0.0.1\ncut off 1.1.1.1\ncut off 169.254.169.254\ncut off names\n")
        )
        import urllib.request

        self.assertEqual(
            urllib.request.build_opener(urllib.request.ProxyHandler({}))
            .open(f"http://127.0.0.1:{real.server_port}/", timeout=5)
            .status,
            200,
        )  # it does answer here

    def test_the_time_limit(self):
        self.assertIn(
            "Stopped after 1 seconds",
            self.try_python("import time; print('x', flush=True); time.sleep(60)", seconds=1)[1],
        )

    def test_processes_and_settings_of_this_computer_are_hidden(self):
        with patch.dict(os.environ, {"PLANTED": "SECRET"}):
            code, text = self.try_python(
                "import os; print(dict(os.environ)); print([p for p in os.listdir('/proc') if p.isdigit()])"
            )
        self.assertNotIn("SECRET", text)
        self.assertLessEqual(len(eval(text.splitlines()[1], {})), 3)

    @unittest.skipUnless(SERVER, "needs the server packages")
    def test_the_whole_lab(self):
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run(
                [sys.executable, "-m", "lab", folder + "/found.sarif"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=300,
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn(f"{len(attacks.ATTACKS)} attacks, 0 findings", done.stdout)
            self.assertEqual(json.loads(Path(folder, "found.sarif").read_text())["runs"][0]["results"], [])


class RefusalTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "linux" and SERVER, "Linux")
    def test_it_does_not_start_when_something_outside_answers(self):
        from lab.__main__ import inside

        with patch.object(sandbox, "outside", lambda: "1.1.1.1 answers."), patch("sys.stderr"):
            self.assertEqual(inside("/dev/null"), 2)


if __name__ == "__main__":
    unittest.main()
