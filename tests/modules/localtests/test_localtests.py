# SPDX-License-Identifier: AGPL-3.0-only
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from astraforge import access, sandbox
from astraforge.errors import AppError, ServiceError
from tests.modules import need
from tests.support import AppCase

CLOSED = sandbox.available() if os.name != "nt" else False


class LocalTestsTests(AppCase):
    def setUp(self):
        need("localtests")
        super().setUp()
        from astraforge.modules.localtests import service

        self.module, self.part = service, self.app.part("localtests")
        self.mine = Path(tempfile.mkdtemp()).resolve()
        (self.mine / "tests").mkdir()
        (self.mine / "tests" / "__init__.py").touch()

    def project(self):
        if self.app.db.shared:
            self.skipTest("Only the personal edition runs them.")
        with access.acting_as(access.LOCAL_PERSON):
            return self.app.projects.create({"name": "Pay", "code": "PAY"})["id"]

    def write(self, text, name="tests/test_a.py"):
        (self.mine / name).write_text(text, encoding="utf-8")

    def test_a_server_never_runs_them(self):
        if not self.app.db.shared:
            self.skipTest("for the server edition")
        for act in (
            lambda: self.part.show("x"),
            lambda: self.part.save("x", {"folder": str(self.mine)}),
            lambda: self.part.start("x"),
        ):
            with access.acting_as(access.LOCAL_PERSON), self.assertRaisesRegex(AppError, "personal edition"):
                act()

    @unittest.skipUnless(CLOSED, "needs Linux with unshare")
    def test_a_run_in_the_app(self):
        project = self.project()
        self.write(
            "import unittest\nclass T(unittest.TestCase):\n    def test_PAY_1_pays(self): pass\n    def test_bad(self): self.fail('no')\n"
        )
        with access.acting_as(access.LOCAL_PERSON):
            task = self.app.projects.add_task(project, {"title": "Pays"})["id"]
            self.assertEqual(
                self.part.save(project, {"folder": str(self.mine)})["command"], "python3 -m unittest discover -v"
            )
            self.part.start(project)
            with self.assertRaises(AppError):
                self.part.start(project)
        self.app.jobs.run(self.app.jobs.claim())
        with access.acting_as(access.LOCAL_PERSON):
            now = self.part.show(project)["set"]
            self.assertEqual(now["state"], "failed", now["text"])
            run = self.app.quality.run(now["run_id"])
            self.assertEqual(
                (run["commit"], {c["name"]: c["result"] for c in run["cases"]}),
                ("", {"test_PAY_1_pays": "passed", "test_bad": "failed"}),
            )
            self.assertEqual(
                next(t for t in self.app.quality.coverage(project)["items"] if t["id"] == task)["state"], "passed"
            )

    @unittest.skipUnless(CLOSED, "needs Linux with unshare")
    def test_what_a_test_cannot_reach(self):
        secret = Path(tempfile.mkdtemp())
        (secret / "data").write_text("SECRET")
        self.write("API=SECRET", ".env")
        (self.mine / "out").symlink_to(secret)
        self.write(f"""import os, socket, unittest
class T(unittest.TestCase):
    def test_network(self):
        with self.assertRaises(OSError): socket.create_connection(("1.1.1.1", 443), 2)
    def test_home(self):  # Python itself may lie in it, and nothing else of it is there
        self.assertFalse(os.path.exists({str(Path(__file__).resolve()) if str(Path(__file__).resolve()).startswith("/home") else "/home/x"!r}))
        self.assertLess(len(os.listdir("/home")), 2)
    def test_data(self): self.assertFalse(os.path.exists({str(secret / "data")!r}))
    def test_keys(self): self.assertFalse(os.path.exists(".env") or os.path.lexists("out"))
    def test_original(self): self.assertFalse(os.path.exists({str(self.mine)!r}) and os.access({str(self.mine)!r}, os.W_OK) and os.path.samefile(".", {str(self.mine)!r}))
    def test_environment(self): self.assertNotIn("SECRET_OF_THE_APP", os.environ)
""")
        with mock.patch.dict(os.environ, {"SECRET_OF_THE_APP": "x"}):
            done = self.module.run_tests(self.mine, "python3 -m unittest discover -v", "", (secret,))
        self.assertEqual(
            {c["name"]: c["result"] for c in done["cases"]},
            dict.fromkeys(
                ("test_network", "test_home", "test_data", "test_keys", "test_original", "test_environment"), "passed"
            ),
            done["text"],
        )

    @unittest.skipUnless(CLOSED, "needs Linux with unshare")
    def test_one_that_never_ends_or_never_stops_talking(self):
        began = time.time()
        done = self.module.run_tests(self.mine, "sleep 60", "", seconds=1)
        self.assertEqual(done["cases"][0]["result"], "failed")
        with mock.patch.object(sandbox, "MOST", 100_000):
            code, text = sandbox.run(["yes"], self.mine, 30)
        self.assertIn("writes too much", text)
        self.assertLess(len(text), 200_000)
        self.assertLess(time.time() - began, 20)

    def test_results_that_a_test_leaves_behind(self):
        xml, outside = '<testsuite><testcase name="a" classname="b"/></testsuite>', Path(tempfile.mkdtemp())
        (outside / "x.xml").write_text(xml.replace('"a"', '"outside"'))
        self.write(xml, "ours.xml")
        self.write(
            '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><testsuite><testcase name="&e;"/></testsuite>',
            "bad.xml",
        )
        self.write(xml.replace('"a"', '"old"'), "old.xml")
        os.utime(self.mine / "old.xml", (1, 1))
        if os.name != "nt":
            (self.mine / "link.xml").symlink_to(outside / "x.xml")
            (self.mine / "linked").symlink_to(outside)
        self.assertEqual([c["name"] for c in self.module.results(self.mine, time.time() - 5)], ["a"])

    def test_which_folder(self):
        project = self.project()
        with access.acting_as(access.LOCAL_PERSON):
            for wrong in (
                "",
                "relative",
                "../..",
                str(self.mine / "missing"),
                str(Path.home()),
                str(Path(self.mine.anchor)),
                str(self.app.db.folder),
                str(self.app.db.folder.parent),
            ):
                with self.assertRaises(AppError, msg=wrong):
                    self.part.save(project, {"folder": wrong})
            for data in ({"command": "'"}, {"image": "--privileged"}, {"image": "a b"}):
                with self.assertRaises(AppError, msg=str(data)):
                    self.part.save(project, {"folder": str(self.mine), **data})

    @unittest.skipIf(os.name == "nt", "needs sh")
    def test_a_container_is_closed_too(self):
        """Docker is not here, so a stand-in notes how it is called."""
        place = Path(tempfile.mkdtemp())
        program = place / "docker"
        program.write_text(
            f"#!/bin/sh\necho \"$@\" >> {place}/calls\n[ -f {place}/broken ] && exit 125\necho 'test_x (a.T) ... ok'\n"
        )
        program.chmod(program.stat().st_mode | stat.S_IXUSR)
        with (
            mock.patch.dict(os.environ, {"PATH": f"{place}{os.pathsep}/usr/bin:/bin"}),
            mock.patch.object(sandbox, "available", lambda: False),
        ):
            done = self.module.run_tests(self.mine, "python3 -m unittest; rm -rf /", "python:3.12")
            self.assertEqual([c["name"] for c in done["cases"]], ["test_x"])
            call = (place / "calls").read_text()
            for part in (
                "--network none",
                "--read-only",
                "--cap-drop ALL",
                "no-new-privileges",
                "--pull never",
                "--pids-limit",
                "--memory",
            ):
                self.assertIn(part, call)
            self.assertEqual(call.count("--volume"), 1)
            (place / "broken").touch()
            with self.assertRaisesRegex(ServiceError, "docker pull python:3.12"):
                self.module.run_tests(self.mine, "x", "python:3.12")
        with (
            mock.patch.dict(os.environ, {"PATH": str(self.mine)}),
            mock.patch.object(sandbox, "available", lambda: False),
            self.assertRaisesRegex(ServiceError, "Docker Desktop"),
        ):
            self.module.run_tests(self.mine, "x", "python:3.12")
