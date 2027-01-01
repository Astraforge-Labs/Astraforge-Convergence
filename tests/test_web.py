# SPDX-License-Identifier: AGPL-3.0-only
"""The same promises for both web servers."""

import http.client
import ipaddress
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import urlsplit

from astraforge import access, server, web
from astraforge.errors import AppError, ServiceError
from tests.support import AppCase


class Contract:
    """Mixed into one test class for each server. `start` returns the port, `gate` lets everyone in as the built-in person."""

    def setUp(self):
        super().setUp()
        self.port = self.start()
        self.base = {
            "Host": f"127.0.0.1:{self.port}",
            "Origin": f"http://127.0.0.1:{self.port}",
            "Content-Type": "application/json",
        }

    def link(self):
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(link.close)
        return link

    def ask(self, method, path, body=None, **changes):
        link = self.link()
        headers = {
            k: v
            for k, v in {**self.base, **{k.replace("_", "-"): v for k, v in changes.items()}}.items()
            if v is not None
        }
        link.request(method, path, body if body is None or isinstance(body, bytes) else json.dumps(body), headers)
        reply = link.getresponse()
        return reply.status, reply.read(), reply.headers

    def test_requests_and_errors(self):
        self.assertEqual(self.ask("GET", "/api/projects")[:2], (200, b"[]"))
        self.assertEqual(self.ask("POST", "/api/projects", {"name": "Größe"})[0], 200)
        self.assertEqual(json.loads(self.ask("GET", "/api/projects")[1])[0]["name"], "Größe")
        for status, method, path, body in (
            (400, "POST", "/api/projects", {"name": ""}),
            (400, "POST", "/api/projects", b"{bad"),
            (400, "POST", "/api/projects", b"[]"),
            (400, "POST", "/api/projects", b'{"a":' + b"[" * 200000 + b"]" * 200000 + b"}"),  # nested too deep to read
            (404, "GET", "/api/none", None),
            (404, "PUT", "/api/projects", {}),
            (404, "GET", "/none", None),
            (404, "POST", "/", {}),
        ):
            with self.subTest(path=path, body=str(body)[:40]):
                found = self.ask(method, path, body)
                self.assertEqual(found[0], status)
                self.assertTrue(json.loads(found[1])["error"])

    def test_requests_from_other_websites_are_refused(self):
        for change in (
            {"Origin": "https://evil.example"},
            {"Origin": None},
            {"Origin": "null"},
            {"Content_Type": "text/plain"},
        ):
            self.assertEqual(self.ask("POST", "/api/projects", {"name": "x"}, **change)[0], 403)
        self.assertEqual(self.app.projects.list(), [])

    def test_wrong_host_is_refused(self):
        self.assertIn(self.ask("GET", "/api/status", Host="evil.example")[0], (403, 421))

    def test_every_reply_carries_the_safety_headers(self):
        for path in ("/", "/api/projects", "/none", "/js/app.js"):
            headers = self.ask("GET", path)[2]
            for name, value in web.HEADERS.items():
                self.assertEqual(headers[name], value, path)

    def test_files_outside_the_page_folder_stay_private(self):
        for path in (
            "/../server.py",
            "/%2e%2e/server.py",
            "/js/../../db.py",
            "//etc/passwd",
            "/js",
            "/js/app.js%00.txt",
        ):
            self.assertIn(self.ask("GET", path)[0], (400, 404), path)

    def test_unexpected_errors_hide_the_details(self):
        def broken():
            raise RuntimeError("password=hunter2")

        self.app.projects.list = broken
        status, body, _ = self.ask("GET", "/api/projects")
        self.assertEqual(status, 500)
        self.assertNotIn(b"hunter2", body)
        self.assertIn(b"Reference", body)

    def test_a_too_large_body_is_refused_before_it_is_read(self):
        with socket.create_connection(("127.0.0.1", self.port), 10) as link:
            link.sendall(
                f"POST /api/projects HTTP/1.1\r\nHost: {self.base['Host']}\r\nOrigin: {self.base['Origin']}\r\n"
                f"Content-Type: application/json\r\nContent-Length: {web.MAX_BODY + 1}\r\n\r\n".encode()
            )
            self.assertIn(link.recv(200).split()[1], (b"400", b"413"))

    def test_streamed_events_arrive_one_by_one(self):
        second, seen = threading.Event(), []

        def events():
            yield {"n": 1}
            seen.append(second.wait(5))
            yield {"n": 2}
            raise ServiceError("It stopped.")

        self.app.chat.send = lambda *args, **more: events()
        link = self.link()
        link.request("POST", "/api/conversations/x/send", "{}", self.base)
        reply = link.getresponse()
        self.assertEqual(json.loads(reply.readline()), {"n": 1})  # arrives while the second event does not exist yet
        self.assertEqual(seen, [])
        second.set()
        self.assertEqual(
            [json.loads(line) for line in reply.read().splitlines()],
            [{"n": 2}, {"type": "error", "error": "It stopped."}],
        )

    def test_a_stream_ends_when_the_visitor_leaves(self):
        closed = threading.Event()

        def events():
            try:
                for _ in range(2000):
                    yield {"text": "x" * 20000}
                    time.sleep(0.002)
            finally:
                closed.set()

        self.app.chat.send = lambda *args, **more: events()
        link = self.link()
        link.request("POST", "/api/conversations/x/send", "{}", self.base)
        link.getresponse().readline()
        link.sock.shutdown(socket.SHUT_RDWR) if link.sock else None
        link.close()
        self.assertTrue(closed.wait(15))


class PersonalServerTests(Contract, AppCase):
    def start(self):
        running = server.make_server(self.app, 0)
        running.gate.person = lambda request: access.LOCAL_PERSON
        threading.Thread(target=running.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(running.server_close)
        self.addCleanup(running.shutdown)
        return running.server_port


@unittest.skipUnless(find_spec("waitress"), "needs the server packages")
class TeamServerTests(Contract, AppCase):
    def start(self):
        from astraforge import teamserver

        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        settings = teamserver.Settings(
            f"http://127.0.0.1:{port}", port=port, proxies=(ipaddress.ip_network("10.0.0.0/8"),)
        )
        gate = teamserver.TeamGate(self.app, settings)
        gate.person = lambda request: access.LOCAL_PERSON
        self.application = teamserver.Application(self.app, gate, settings)
        running = teamserver.create(self.application)
        threading.Thread(target=running.run, daemon=True).start()
        self.addCleanup(running.close)
        return port

    def test_nobody_gets_in_without_a_session(self):
        from astraforge.teamserver import TeamGate

        self.app.add_team_services("http://127.0.0.1")
        self.application.gate = TeamGate(self.app, self.application.settings)
        for path, status in (("/api/projects", 401), ("/", 200), ("/js/app.js", 401), ("/source.zip", 401)):
            self.assertEqual(self.ask("GET", path)[0], status)

    def test_health(self):
        self.assertEqual(self.ask("GET", "/health/live", Host="10.1.1.1")[0], 200)
        self.assertEqual(self.ask("GET", "/health/ready")[0], 200)
        self.app.db.one = lambda *args: 1 / 0
        self.assertEqual(self.ask("GET", "/health/ready")[:2], (503, b'{"status": "not ready"}'))

    def test_open_requests_finish_when_the_server_stops(self):
        go, done = threading.Event(), []
        self.app.projects.list = lambda: go.wait(5) and [{"name": "finished"}]
        open_request = threading.Thread(target=lambda: done.append(self.ask("GET", "/api/projects")[:2]))
        open_request.start()
        while not self.application.busy.count:
            time.sleep(0.01)
        self.assertFalse(self.application.busy.stop(0.05))
        self.assertEqual(self.ask("GET", "/api/status")[0], 503)
        self.assertEqual(self.ask("GET", "/health/ready")[0], 503)
        go.set()
        self.assertTrue(self.application.busy.stop(5))
        open_request.join()
        self.assertEqual(done, [(200, b'[{"name": "finished"}]')])


@unittest.skipUnless(find_spec("waitress"), "needs the server packages")
class ProxyTests(unittest.TestCase):
    def test_only_our_proxies_are_believed(self):
        from astraforge.teamserver import client_address

        ours = (ipaddress.ip_network("10.0.0.0/8"),)
        for peer, header, wanted in (
            ("203.0.113.5", "1.2.3.4", "203.0.113.5"),
            ("10.0.0.2", "198.51.100.7", "198.51.100.7"),
            ("10.0.0.2", "1.1.1.1, 198.51.100.7", "198.51.100.7"),
            ("10.0.0.2", "1.1.1.1, 198.51.100.7, 10.0.0.9", "198.51.100.7"),
            ("10.0.0.2", "", "10.0.0.2"),
            ("10.0.0.2", "junk", "10.0.0.2"),
        ):
            self.assertEqual(client_address(peer, header, ours), wanted)

    def test_settings(self):
        from astraforge.teamserver import Settings

        good = Settings.from_environment(
            {
                "ASTRAFORGE_URL": "https://a.example.com/",
                "ASTRAFORGE_LISTEN": "0.0.0.0:9000",
                "ASTRAFORGE_TRUSTED_PROXIES": "10.0.0.1, 172.16.0.0/12",
            }
        )
        self.assertEqual(
            (good.url, good.host, good.port, len(good.proxies)), ("https://a.example.com", "0.0.0.0", 9000, 2)
        )
        for bad in (
            {},
            {"ASTRAFORGE_URL": "http://a.example.com"},
            {"ASTRAFORGE_URL": "https://a.example.com/path"},
            {"ASTRAFORGE_URL": "https://u:p@a.example.com"},
            {"ASTRAFORGE_URL": "https://a.example.com", "ASTRAFORGE_LISTEN": "x"},
            {"ASTRAFORGE_URL": "https://a.example.com", "ASTRAFORGE_TRUSTED_PROXIES": "*"},
        ):
            with self.assertRaises(SystemExit):
                Settings.from_environment(bad)


@unittest.skipUnless(os.environ.get("ASTRAFORGE_TEST_PG") and sys.platform != "win32", "needs ASTRAFORGE_TEST_PG")
class ProcessTests(unittest.TestCase):
    def test_start_and_clean_stop(self):
        from tests.pg import new_database

        owner, address = new_database()
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        env = {
            **os.environ,
            "ASTRAFORGE_DATABASE": address,
            "ASTRAFORGE_DATABASE_OWNER": owner,
            "ASTRAFORGE_URL": f"http://127.0.0.1:{port}",
            "ASTRAFORGE_LISTEN": f"127.0.0.1:{port}",
        }
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env["ASTRAFORGE_KEY_FILE"] = os.path.join(folder.name, "keys.json")
        subprocess.run(
            [sys.executable, "-m", "astraforge", "keys", "create", env["ASTRAFORGE_KEY_FILE"]],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        process = subprocess.Popen(
            [sys.executable, "-m", "astraforge"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
        self.addCleanup(process.kill)
        self.assertIn("for teams", process.stdout.readline())
        self.assertIn(urlsplit(env["ASTRAFORGE_URL"]).netloc, process.stdout.readline())
        self.assertTrue(
            any("/#setup" in process.stdout.readline() for _ in range(10))
        )  # a job may write a line in between
        self.assertGreater(len(process.stdout.readline().strip()), 20)
        link = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        for _ in range(50):
            try:
                link.request("GET", "/health/ready")
                break
            except ConnectionRefusedError:
                link.close()
                time.sleep(0.1)
        self.assertEqual(link.getresponse().status, 200)
        link.close()
        process.send_signal(signal.SIGTERM)
        output, _ = process.communicate(timeout=20)
        self.assertEqual((process.returncode, output.splitlines()[-1]), (0, "AstraForge stopped."))


class NameTests(AppCase):
    """An organization can give the product and its four sections own names."""

    def save(self, **more):
        return server.dispatch(
            self.app,
            access.LOCAL_PERSON,
            "PUT",
            "/api/appearance",
            {"name": "Acme Hub", "brand": "#112233", "mode": "light", "density": "compact", **more},
        )

    def names(self):
        return server.dispatch(self.app, access.LOCAL_PERSON, "GET", "/api/status", {})["settings"].get("sections")

    def test_names_are_kept_and_cleaned(self):
        self.save(sections={"cops": "  Security   desk ", "deploy": " "})
        self.assertEqual(self.names(), {"cops": "Security desk"})
        self.save()  # an older page does not send them
        self.assertEqual(self.names(), {"cops": "Security desk"})
        self.save(sections={"cops": "x" * 99})
        self.assertEqual(len(self.names()["cops"]), 30)
        self.save(sections={})
        self.assertEqual(self.names(), {})

    def test_wrong_names_are_refused(self):
        for bad in ({"other": "x"}, {"cops": ["x"]}, {"cops": None}, ["cops"], "cops", {"__proto__": "x"}):
            with self.subTest(bad), self.assertRaisesRegex(AppError, "names of sections"):
                self.save(sections=bad)

    def test_every_page_takes_the_name_from_one_place(self):
        for path in (Path(server.__file__).parent / "web/js").glob("*.js"):
            if path.name != "ui.js":
                self.assertNotRegex(path.read_text("utf-8"), "Astra (Orchestrator|Workbench|Cops|Deploy)", path.name)
