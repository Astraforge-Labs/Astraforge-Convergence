# SPDX-License-Identifier: AGPL-3.0-only
"""The folders for each way to install, the pipeline template and the demonstration with teams."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import AppCase

ROOT = Path(__file__).resolve().parents[1]
KITS = ("linux", "windows", "container", "azure", "pipeline")


class GuideTests(unittest.TestCase):
    def test_each_kit_has_its_own_folder_guide_and_test(self):
        start = (ROOT / "docs/START_HERE.md").read_text(encoding="utf-8")
        for kit in KITS:
            with self.subTest(kit):
                self.assertIn(f"](../deploy/{kit}/README.md)", start)
                self.assertTrue(
                    any(p.name.lower().startswith(("test", "check")) for p in (ROOT / "deploy" / kit).iterdir())
                )

    def test_no_kit_needs_a_file_of_another(self):
        for kit in ("linux", "windows", "container"):
            for file in (ROOT / "deploy" / kit).rglob("*"):
                if file.is_file():
                    others = {
                        k
                        for k in ("linux", "windows", "azure")
                        if k != kit and re.search(rf"deploy[/\\]{k}[/\\]", file.read_text(encoding="utf-8"))
                    }
                    self.assertFalse(others, file)

    def test_an_update_waits_until_the_new_version_answers(self):
        text = (ROOT / "deploy/container/compose.yaml").read_text(encoding="utf-8")
        for name in ("app", "app-next"):
            part = re.search(rf"(?ms)^  {name}:.*?(?=^  [\w-]+:|\Z)", text)[0]
            self.assertIn("/health/ready", part, name)  # without it, "up --wait" waits for nothing

    def test_links_in_the_guides_lead_somewhere(self):
        for guide in [
            ROOT / "README.md",
            *(ROOT / "docs").glob("*.md"),
            *(ROOT / "docs/demo").glob("*.md"),
            *(ROOT / "deploy").rglob("*.md"),
        ]:
            text = guide.read_text(encoding="utf-8")
            for target in re.findall(r"\]\((?!https?:|#|mailto:)([^)\s]+)\)", text):
                path, _, part = target.partition("#")
                found = (guide.parent / path).resolve()
                with self.subTest(f"{guide.name}: {target}"):
                    self.assertTrue(found.exists())
                    if part and found.suffix == ".md":
                        heads = {
                            re.sub(r"[^\w -]", "", h).strip().lower().replace(" ", "-")
                            for h in re.findall(r"(?m)^#+ (.+)$", found.read_text(encoding="utf-8"))
                        }
                        self.assertIn(part, heads)


class StartTests(unittest.TestCase):
    """The start scripts with a simulated Docker. `deploy/container/test.sh` runs them with the real one on GitHub."""

    DOCKER = """import pathlib, sys
here, said = pathlib.Path(__file__).parent, " ".join(sys.argv[1:])
with open(here / "log", "a") as log: log.write(said + "\\n")
if "test -f /config/astraforge.env" in said: sys.exit(not (here / "made").exists())
if said.endswith("server check") and (here / "old").exists(): sys.exit("The database is older than this version.")
if said.endswith("run --rm -T setup"): (here / "made").touch()
if " logs " in said: print("Listening\\nNobody can sign in yet. Open https://localhost/#setup and use this code once:\\nCODE-1234")
"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.bin = Path(folder.name) / "my kit", Path(folder.name) / "bin"
        self.folder.mkdir()
        self.bin.mkdir()
        for name in ("start.sh", "start.ps1"):
            shutil.copy(ROOT / "deploy/container" / name, self.folder)
        (self.bin / "docker.py").write_text(self.DOCKER, encoding="utf-8")
        windows = os.name == "nt"
        command = self.bin / ("docker.cmd" if windows else "docker")
        command.write_text(
            f'@"{sys.executable}" "%~dp0docker.py" %*\n'
            if windows
            else f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/docker.py" "$@"\n'
        )
        command.chmod(0o755)
        self.how = (
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.folder / "start.ps1")]
            if windows
            else ["sh", str(self.folder / "start.sh")]
        )

    def start(self, *name):
        env = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}
        done = subprocess.run([*self.how, *name], capture_output=True, text=True, env=env, timeout=120)
        return done.returncode, done.stdout + done.stderr

    def test_the_first_start_sets_up_and_the_next_one_only_starts(self):
        code, said = self.start()
        self.assertEqual(code, 0, said)
        self.assertIn("https://localhost/#setup and enter this code: CODE-1234", said)
        self.assertEqual(
            (self.folder / ".env").read_bytes(), b"ASTRAFORGE_HOST=localhost\nASTRAFORGE_ADDRESS=127.0.0.1\n"
        )
        password = (self.folder / "secrets/postgres_password").read_bytes()
        self.assertRegex(password, rb"\A[0-9a-f]{48}\Z")
        self.assertEqual(self.start()[0], 0)
        self.assertEqual((self.folder / "secrets/postgres_password").read_bytes(), password)
        log = (self.bin / "log").read_text()
        self.assertEqual((log.count("run --rm -T setup\n"), log.count("up --detach --wait")), (1, 2))

    def test_a_newer_version_saves_a_backup_before_it_updates(self):
        (self.bin / "made").touch()
        self.assertEqual(self.start()[0], 0)
        self.assertNotIn("backup /backups", (self.bin / "log").read_text())
        (self.bin / "old").touch()
        self.assertEqual(self.start()[0], 0)
        steps = [
            next((n for n in ("before-update", "server update", "up --detach") if n in line), "")
            for line in (self.bin / "log").read_text().splitlines()
        ]
        self.assertEqual([s for s in steps if s], ["up --detach", "before-update", "server update", "up --detach"])

    def test_a_server_for_a_team_keeps_its_address(self):
        self.assertEqual(self.start("astraforge.example.com")[0], 0)
        self.assertEqual((self.folder / ".env").read_bytes(), b"ASTRAFORGE_HOST=astraforge.example.com\n")
        code, said = self.start("other.example.com")
        self.assertEqual(code, 1)
        self.assertIn("set up as astraforge.example.com", said)
        self.assertEqual(self.start("astraforge.example.com")[0], 0)


class PipelineTests(unittest.TestCase):
    TEMPLATE = ROOT / "deploy/pipeline/astraforge.yml"

    def check(self, text):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "deploy.yml"
            file.write_text(text, encoding="utf-8")
            return subprocess.run(
                ["sh", str(ROOT / "deploy/pipeline/check.sh"), str(file)], capture_output=True, text=True, timeout=30
            )

    @unittest.skipIf(sys.platform == "win32", "needs a shell")
    def test_it_stops_as_long_as_one_placeholder_is_left(self):
        text = self.TEMPLATE.read_text(encoding="utf-8")
        left = sorted(
            set(re.findall(r"<<[A-Z_]+>>", "\n".join(line for line in text.splitlines() if not line.startswith("#"))))
        )
        self.assertEqual(self.check(text).returncode, 1)
        for name in left:
            with self.subTest(name):
                filled = text
                for other in left:
                    filled = filled if other == name else filled.replace(other, "x")
                done = self.check(filled)
                self.assertEqual((done.returncode, name in done.stderr), (1, True))
        for name in left:
            text = text.replace(name, "x")
        self.assertEqual(self.check(text).returncode, 0)

    def test_the_guide_names_every_placeholder_and_nothing_else(self):
        names = lambda text: set(re.findall(r"<<([A-Z_]+)>>", text)) - {"NAME"}
        self.assertEqual(
            names(self.TEMPLATE.read_text(encoding="utf-8")),
            names((ROOT / "deploy/pipeline/README.md").read_text(encoding="utf-8")),
        )

    def test_production_waits_and_no_secret_stands_in_the_file(self):
        text = self.TEMPLATE.read_text(encoding="utf-8")
        self.assertEqual(
            re.findall(r"(?m)^  (\w[\w-]*):\n(?:    .*\n)*?    needs: ([\w-]+)", text),
            [("test-first", "ready"), ("development", "test-first"), ("test", "development"), ("production", "test")],
        )
        self.assertIn("environment: {name: production,", text)
        self.assertNotRegex(text, r"(?i)password[:=]\s*\S")
        used = set(re.findall(r"actions/checkout@([0-9a-f]{40})", text))
        self.assertEqual(len(used), 1)
        self.assertIn(used.pop(), (ROOT / ".github/workflows/check.yml").read_text(encoding="utf-8"))


class SetupTests(AppCase):
    def test_the_first_setup_names_what_modules_offer(self):
        steps = {s["id"]: s["done"] for s in self.app.request("GET", "/api/home", {})["steps"]}
        self.assertLessEqual({"project", "model", "connection", "scan"}, set(steps))
        self.assertFalse(any(steps.values()))


class TeamDemoTests(AppCase):
    def test_it_fills_an_empty_server_and_everyone_can_sign_in(self):
        if not self.app.db.shared:
            self.skipTest("needs the server edition")
        import base64
        import importlib.util
        import time

        from astraforge.accounts import code_at

        spec = importlib.util.spec_from_file_location("demo_teams", ROOT / "docs/demo/teams.py")
        demo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(demo)
        people = demo.fill(self.app)
        self.assertEqual(len(people), 6)
        for p in people:
            now = code_at(base64.b32decode(p["key"]), int(time.time() // 30) + 1)  # the code of this moment was used
            who = self.app.accounts.who(self.app.accounts.sign_in(p["address"], p["password"], now, p["name"]))
            self.assertEqual(who.name, p["name"])
        with self.assertRaises(SystemExit):
            demo.fill(self.app)
