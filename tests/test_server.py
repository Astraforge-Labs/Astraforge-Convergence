# SPDX-License-Identifier: AGPL-3.0-only
import http.client
import io
import json
import os
import re
import threading
import unittest
import zipfile
from pathlib import Path

from astraforge.server import make_server
from astraforge.web import WEB
from tests.support import AppCase, openai_reply


class ServerTests(AppCase):
    def setUp(self):
        super().setUp()
        self.server = make_server(self.app, 0)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = {"Cookie": f"astraforge_{self.port}={self.app.key}"}

    def ask(self, method, path, body=None, **headers):
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        sent = {"Host": f"127.0.0.1:{self.port}", **self.cookie}
        if method != "GET":
            sent |= {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
        sent |= {k.replace("_", "-"): v for k, v in headers.items()}
        link.request(
            method, path, None if body is None else json.dumps(body), {k: v for k, v in sent.items() if v is not None}
        )
        reply = link.getresponse()
        data = reply.read()
        link.close()
        return reply.status, data, reply.headers

    def test_only_the_unlocked_browser_gets_in(self):
        self.assertEqual(self.ask("GET", "/api/status", Cookie=None)[0], 401)
        self.assertEqual(self.ask("GET", "/", Cookie=None)[0], 401)
        self.assertEqual(self.ask("GET", "/?key=wrong", Cookie=None)[0], 403)
        status, _, headers = self.ask("GET", f"/?key={self.app.key}", Cookie=None)
        self.assertEqual((status, headers["Location"]), (303, "/"))
        self.assertIn("HttpOnly; SameSite=Strict", headers["Set-Cookie"])
        self.assertEqual(self.ask("GET", "/api/status")[0], 200)

    def test_other_websites_cannot_send_requests(self):
        self.assertEqual(self.ask("GET", "/api/status", Host="evil.example")[0], 403)
        for headers in ({"Origin": "https://evil.example"}, {"Origin": None}, {"Content-Type": "text/plain"}):
            self.assertEqual(
                self.ask(
                    "POST", "/api/projects", {"name": "x"}, **{k.replace("-", "_"): v for k, v in headers.items()}
                )[0],
                403,
            )
        self.assertEqual(self.app.projects.list(), [])

    def test_static_files_and_policy(self):
        status, page, headers = self.ask("GET", "/")
        self.assertEqual(status, 200)
        self.assertNotIn("unsafe", headers["Content-Security-Policy"])
        self.assertIsNone(re.search(rb"\sstyle=|\son\w+=|https?://", page))
        for path in ("/../server.py", "/%2e%2e/server.py", "/js/../../db.py", "/missing.js"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)

    def test_interface_never_builds_html_from_text(self):
        for path in (WEB / "js").glob("*.js"):
            self.assertIsNone(
                re.search(
                    r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(", path.read_text(encoding="utf-8")
                ),
                path.name,
            )

    def test_errors(self):
        self.assertEqual(self.ask("GET", "/api/nothing")[0], 404)
        self.assertEqual(self.ask("POST", "/api/code/tree", {})[0], 400)
        status, body, _ = self.ask("POST", "/api/projects", {"name": ""})
        self.assertEqual((status, json.loads(body)["error"]), (400, "Enter a project name."))

    def test_streamed_answer(self):
        model = self.add_model()
        self.online(lambda r: (200, openai_reply("Hello")))
        chat = json.loads(self.ask("POST", "/api/conversations", {"model": model})[1])["id"]
        status, body, _ = self.ask("POST", f"/api/conversations/{chat}/send", {"model": model, "text": "Hi"})
        self.assertEqual((status, [json.loads(l)["type"] for l in body.splitlines()]), (200, ["start", "text", "done"]))

    def test_refused_answer_is_a_normal_error(self):
        model = self.add_model()
        self.online(lambda r: (401, {}))
        chat = json.loads(self.ask("POST", "/api/conversations", {"model": model})[1])["id"]
        status, body, _ = self.ask("POST", f"/api/conversations/{chat}/send", {"model": model, "text": "Hi"})
        self.assertEqual(status, 502)
        self.assertIn("did not accept the key", json.loads(body)["error"])

    def test_source_code_is_offered(self):
        names = zipfile.ZipFile(io.BytesIO(self.ask("GET", "/source.zip")[1])).namelist()
        for wanted in ("astraforge/server.py", "astraforge/web/js/app.js", "LICENSE", "README.md"):
            self.assertIn("astraforge-source/" + wanted, names)

    def test_activity_cannot_be_edited(self):
        self.app.projects.create({"name": "x"})
        for sql in ("DELETE FROM activity", "UPDATE activity SET result='x'"):
            with self.assertRaises(self.app.db.changed_history), self.app.db.write() as db:
                db.execute(sql)

    @unittest.skipIf(
        os.environ.get("ASTRAFORGE_TEST_PG"), "the personal edition's command; the server edition uses pg_dump"
    )
    def test_backup_opens_and_refuses_to_overwrite(self):
        self.app.projects.create({"name": "Kept"})
        target = Path(self.folder.name) / "copy.sqlite3"
        self.app.db.backup(target)
        import sqlite3
        from contextlib import closing

        with closing(sqlite3.connect(target)) as db:
            self.assertEqual(db.execute("SELECT name FROM projects").fetchone()[0], "Kept")
        with self.assertRaises(SystemExit):
            self.app.db.backup(target)
