# SPDX-License-Identifier: AGPL-3.0-only
"""The folders for each way to install, the pipeline template and the demonstration with teams."""
import re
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
                self.assertTrue(any(p.name.lower().startswith(("test", "check")) for p in (ROOT / "deploy" / kit).iterdir()))

    def test_no_kit_needs_a_file_of_another(self):
        for kit in ("linux", "windows", "container"):
            for file in (ROOT / "deploy" / kit).rglob("*"):
                if file.is_file():
                    others = {k for k in ("linux", "windows", "azure") if k != kit and re.search(rf"deploy[/\\]{k}[/\\]", file.read_text(encoding="utf-8"))}
                    self.assertFalse(others, file)

    def test_an_update_waits_until_the_new_version_answers(self):
        text = (ROOT / "deploy/container/compose.yaml").read_text(encoding="utf-8")
        for name in ("app", "app-next"):
            part = re.search(rf"(?ms)^  {name}:.*?(?=^  [\w-]+:|\Z)", text)[0]
            self.assertIn("/health/ready", part, name)  # without it, "up --wait" waits for nothing

    def test_links_in_the_guides_lead_somewhere(self):
        for guide in [ROOT / "README.md", *(ROOT / "docs").glob("*.md"), *(ROOT / "docs/demo").glob("*.md"), *(ROOT / "deploy").rglob("*.md")]:
            text = guide.read_text(encoding="utf-8")
            for target in re.findall(r"\]\((?!https?:|#|mailto:)([^)\s]+)\)", text):
                path, _, part = target.partition("#")
                found = (guide.parent / path).resolve()
                with self.subTest(f"{guide.name}: {target}"):
                    self.assertTrue(found.exists())
                    if part and found.suffix == ".md":
                        heads = {re.sub(r"[^\w -]", "", h).strip().lower().replace(" ", "-") for h in re.findall(r"(?m)^#+ (.+)$", found.read_text(encoding="utf-8"))}
                        self.assertIn(part, heads)


class PipelineTests(unittest.TestCase):
    TEMPLATE = ROOT / "deploy/pipeline/astraforge.yml"

    def check(self, text):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "deploy.yml"
            file.write_text(text, encoding="utf-8")
            return subprocess.run(["sh", str(ROOT / "deploy/pipeline/check.sh"), str(file)], capture_output=True, text=True, timeout=30)

    @unittest.skipIf(sys.platform == "win32", "needs a shell")
    def test_it_stops_as_long_as_one_placeholder_is_left(self):
        text = self.TEMPLATE.read_text(encoding="utf-8")
        left = sorted(set(re.findall(r"<<[A-Z_]+>>", "\n".join(line for line in text.splitlines() if not line.startswith("#")))))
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
        names = lambda text: set(re.findall(r"<<([A-Z_]+)>>", text)) - {"NAME"}  # noqa: E731
        self.assertEqual(names(self.TEMPLATE.read_text(encoding="utf-8")), names((ROOT / "deploy/pipeline/README.md").read_text(encoding="utf-8")))

    def test_production_waits_and_no_secret_stands_in_the_file(self):
        text = self.TEMPLATE.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(?m)^  (\w[\w-]*):\n(?:    .*\n)*?    needs: ([\w-]+)", text), [("test-first", "ready"), ("development", "test-first"), ("test", "development"), ("production", "test")])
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


class DatabaseTests(AppCase):
    def test_a_large_question_needs_no_shared_memory(self):
        """In a container with 64 MB of it, parallel helpers have stopped a whole PostgreSQL."""
        if not self.app.db.shared:
            self.skipTest("needs the server edition")
        self.assertEqual(self.app.db.one("SELECT current_setting('max_parallel_workers_per_gather') AS n")["n"], "0")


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
