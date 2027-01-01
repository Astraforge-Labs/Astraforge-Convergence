# SPDX-License-Identifier: AGPL-3.0-only
import json
import socket
import threading
import time
from contextlib import nullcontext
from unittest.mock import patch

from astraforge import access
from astraforge.access import EVERYWHERE
from astraforge.errors import AppError, ServiceError
from astraforge.history import log
from tests.modules import need
from tests.modules.purview import ID
from tests.test_people import PeopleCase


class FeedTests(PeopleCase):
    def setUp(self):
        need("feed")
        super().setUp()
        if not self.app.db.shared:
            self.skipTest("the history is sealed on the server")
        self.down = False
        self.net = self.online(
            lambda r: (
                503 if self.down else 200,
                {"access_token": "t", "expires_in": 3600} if r["host"] == "login.microsoftonline.com" else {},
            )
        )
        self.ada, self.feed = self.person("Ada", ("platform_admin", EVERYWHERE)), self.app.part("feed")

    def save(self, **data):
        with access.acting_as(self.ada):
            return self.feed.save(
                {"on": True, "kind": "https", "address": "https://logs.example.com/events", "secret": "tok", **data}
            )

    def note(self, *titles):
        for title in titles:
            with access.acting_as(self.ada), self.app.db.write() as db:
                log(db, "task.added", title, team=self.red)
        self.app.history.seal()

    def sent(self):
        return [e["target"] for r in self.net.requests if r["path"].startswith("/events") for e in r["json"]]

    def test_nothing_is_lost_when_the_tool_is_away(self):
        self.note("Before")
        self.save()
        self.note("One", "Two")
        self.feed.send()
        self.assertEqual(self.sent(), ["The feed for security tools", "One", "Two"])
        self.down = True
        self.note(*(f"T{n}" for n in range(450)))
        self.assertEqual(self.feed.send(), 0)
        with access.acting_as(self.ada):
            self.assertEqual((self.feed.show()["waiting"], "503" in self.feed.show()["error"]), (450, True))
        self.down = False
        self.net.requests.clear()
        self.assertEqual(self.feed.send(), 450)
        self.assertEqual(self.sent(), [f"T{n}" for n in range(450)])
        self.assertEqual(self.feed.send(), 0)

    def test_someone_is_told_when_it_is_away_for_hours(self):
        self.save()
        self.down = True
        self.note("One")
        self.feed.send()
        with patch("astraforge.modules.feed.time.time", return_value=time.time() + 7 * 3600):
            self.feed.send()
            self.feed.send()
        with access.acting_as(self.ada):
            self.assertEqual([n["title"][:17] for n in self.app.notices.list()["items"]], ["The security tool"])

    def test_the_forms_that_splunk_and_sentinel_want(self):
        self.save(kind="splunk", address="https://splunk.example.com:8088")
        with access.acting_as(self.ada):
            self.feed.test()
        r = self.net.requests[-1]
        self.assertEqual(
            (r["path"], r["headers"]["Authorization"], r["json"]["event"]["event"]),
            ("/services/collector/event", "Splunk tok", "feed.test"),
        )
        with access.acting_as(self.ada):
            self.feed._store(
                self.feed._checked(
                    {
                        "on": True,
                        "kind": "sentinel",
                        "address": "https://x.westeurope-1.ingest.monitor.azure.com",
                        "tenant": ID,
                        "client": ID,
                        "rule": "dcr-" + "a" * 32,
                        "stream": "Custom-AstraForge_CL",
                        "secret": "s",
                    }
                )
            )
            self.feed.test()
        r = self.net.requests[-1]
        self.assertEqual(
            r["path"], f"/dataCollectionRules/dcr-{'a' * 32}/streams/Custom-AstraForge_CL?api-version=2023-01-01"
        )
        self.assertEqual(
            (r["headers"]["Authorization"], r["json"][0]["Event"], "TimeGenerated" in r["json"][0]),
            ("Bearer t", "feed.test", True),
        )

    def test_syslog_has_its_length_in_front(self):
        got, server = [], socket.create_server(("127.0.0.1", 0))

        def listen():
            link, _ = server.accept()
            while data := link.recv(65536):
                got.append(data)

        thread = threading.Thread(target=listen, daemon=True)
        thread.start()
        self.save(kind="syslog", address=f"tls://127.0.0.1:{server.getsockname()[1]}")

        class Plain:  # the certificate is checked by Python's own code
            def __init__(self, raw):
                self.sendall, self.unwrap = raw.sendall, lambda: None

        with patch.object(type(self.feed), "_safe", staticmethod(lambda raw, name: nullcontext(Plain(raw)))):
            self.note("Ünicode ticket\nwith a line")
            self.assertEqual(self.feed.send(), 2)
        thread.join(5)
        server.close()
        data = b"".join(got)
        lines = []
        while data:
            size, _, data = data.partition(b" ")
            lines.append(data[: int(size)].decode())
            data = data[int(size) :]
        self.assertEqual(len(lines), 2)
        self.assertRegex(lines[1], r"^<110>1 \S+Z \S+ astraforge - task.added - \{")
        self.assertEqual(json.loads(lines[1][lines[1].index("{") :])["target"], "Ünicode ticket\nwith a line")

    def test_a_server_with_a_wrong_certificate_gets_nothing(self):
        server = socket.create_server(("127.0.0.1", 0))
        threading.Thread(target=lambda: server.accept()[0].close(), daemon=True).start()
        self.save(kind="syslog", address=f"tls://127.0.0.1:{server.getsockname()[1]}")
        with access.acting_as(self.ada), self.assertRaises(ServiceError):
            self.feed.test()
        server.close()

    def test_to_stop_or_move_it_needs_two_people_and_the_secret_goes_nowhere_else(self):
        self.save()
        self.person("Bo", ("platform_admin", EVERYWHERE))
        for change in ({"on": False}, {"address": "https://evil.example.com/events"}, {"kind": "splunk"}):
            self.assertIn("waits", self.save(**change))
        with self.assertRaisesRegex(AppError, "secret again"):
            self.save(address="https://evil.example.com/events", secret="")
        self.assertEqual(self.feed.settings()["address"], "https://logs.example.com/events")
        for bad in (
            {"address": "http://logs.example.com"},
            {"kind": "syslog", "address": "udp://x:1"},
            {"kind": "sentinel"},
            {"kind": "carrier pigeon"},
            {"address": "https://u:p@x.example.com"},
            {"address": "https://x:port"},
        ):
            with self.assertRaises(AppError, msg=str(bad)):
                self.save(**bad)

    def test_confidential_titles_stay_here(self):
        self.save()
        with access.acting_as(self.ada), self.app.db.write() as db:
            log(db, "task.added", "Secret merger", team=self.red, item="t1")
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("INSERT INTO named VALUES('ticket','t1',?,1)", (self.ada.id,))
        self.app.history.seal()
        self.feed.send()
        self.assertIn("Something confidential", self.sent())
        self.assertNotIn("Secret merger", self.sent())
