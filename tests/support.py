# SPDX-License-Identifier: AGPL-3.0-only
"""Stand-ins for outside services. No test reaches the internet."""

from __future__ import annotations

import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from astraforge import access, net
from astraforge.db import Database
from astraforge.server import App


class FakeInternet:
    """Answers every outbound request. `reply` gets a request dict and returns (status, body, headers)."""

    def __init__(self, reply):
        self.requests: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def respond(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                request = {
                    "method": self.command,
                    "host": self.headers["Host"],
                    "path": self.path,
                    "headers": dict(self.headers),
                    "raw": raw,
                }
                try:
                    request["json"] = json.loads(raw) if raw else None
                except ValueError:
                    request["json"] = None
                outer.requests.append(request)
                status, body, headers = (*reply(request), {})[:3]
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                for name, value in {"Content-Length": str(len(data)), **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = respond

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.patch = patch.object(
            net,
            "_connection",
            lambda url, private, timeout: http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10),
        )

    def __enter__(self):
        self.patch.start()
        return self

    def __exit__(self, *exc):
        self.patch.stop()
        self.server.shutdown()
        self.server.server_close()


def open_database(folder: Path) -> Database:
    """SQLite, or a new PostgreSQL database when ASTRAFORGE_TEST_PG holds an administrator's address."""
    if not os.environ.get("ASTRAFORGE_TEST_PG"):
        return Database(folder)
    from astraforge.postgres import PostgresDatabase
    from tests.pg import new_database

    owner, app = new_database()
    return PostgresDatabase(app, owner, folder, size=4)


def open_protector(folder: Path):
    if not os.environ.get("ASTRAFORGE_TEST_PG"):
        return None
    from astraforge.keys import Envelope, FileKeys

    FileKeys.create(folder / "master.json")
    return Envelope(FileKeys(folder / "master.json"))


class AppCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        folder = Path(self.folder.name)
        if os.environ.get("ASTRAFORGE_TEST_PG"):
            from tests import pg

            self.addCleanup(pg.drop, pg.made())  # runs last, after the connection is closed
        self.app = App(db=open_database(folder), protector=open_protector(folder))
        self.addCleanup(self.app.db.close)
        if self.app.guard:
            self.app.guard.limit = (
                10**9
            )  # a test sends thousands of requests in a minute, and each has to reach its own check. test_limits sets the real one
        self.app.jobs.person = lambda person: (
            access.LOCAL_PERSON if person == "local" else self.app.people.actor(person)
        )
        person = access.acting_as(access.LOCAL_PERSON)  # tests that call a service directly act as the built-in person
        person.__enter__()
        self.addCleanup(person.__exit__, None, None, None)

    def tearDown(self):
        self.folder.cleanup()

    def online(self, reply) -> FakeInternet:
        fake = FakeInternet(reply)
        fake.__enter__()
        self.addCleanup(fake.__exit__)
        return fake

    def add_model(self, provider="custom", **extra):
        data = {
            "provider": provider,
            "base_url": "https://ai.example.com/v1" if provider == "custom" else "",
            "key": "test-key",
            "model": "test-model",
            "context": 4096,
            "max_output": 1024,
            **extra,
        }
        return self.app.models.add(data)["id"]


def sse(*events) -> bytes:
    return b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events) + b"data: [DONE]\n\n"


def openai_reply(text: str, reason: str = "stop") -> bytes:
    return sse({"choices": [{"delta": {"content": text}}]}, {"choices": [{"delta": {}, "finish_reason": reason}]})
