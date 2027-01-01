# SPDX-License-Identifier: AGPL-3.0-only
"""Parts that can be left out: what keeps the core and the modules apart, and what happens when one is missing."""

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from astraforge import access, db, modules, server, web
from astraforge.errors import Conflict, NotFound
from astraforge.modules import Change, Module
from astraforge.routing import Routes
from astraforge.rowrules import TEAM, rule
from tests.support import AppCase, open_database

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / "astraforge"


def made(name, **more):
    return Module(**{"id": name, "name": name, "about": "", "start": lambda app: None, **more})


class BorderTests(unittest.TestCase):
    def test_the_core_does_not_know_any_module(self):
        for path in CODE.glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    named = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                    self.assertFalse([n for n in named if n.startswith(("modules.", "astraforge.modules."))], path.name)
        for path in (CODE / "web").rglob("*.js"):
            self.assertNotIn("/modules/", path.read_text(encoding="utf-8").replace("`/modules/${id}/", ""), path.name)

    def test_a_module_uses_only_the_core_and_what_it_names(self):
        for m in modules.active():
            for path in (modules.FOLDER / m.id).rglob("*.py"):
                depth = len(path.relative_to(modules.FOLDER / m.id).parts)
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                    if isinstance(node, ast.ImportFrom) and node.level == depth + 1 and node.module:
                        self.assertIn(node.module.split(".")[0], m.needs, path)
                    if (
                        isinstance(node, ast.ImportFrom) and node.level
                    ):  # also those inside a function, which would fail only when it runs
                        base = path.parents[node.level - 1].joinpath(*(node.module or "").split("."))
                        self.assertTrue(base.is_dir() or base.with_suffix(".py").is_file(), f"{path}:{node.lineno}")
                    if isinstance(node, ast.ImportFrom) and node.level == depth + 2:
                        self.assertNotIn(
                            node.module,
                            ("server", "teamserver", "postgres"),
                            f"{path}: these start the app or need packages",
                        )

    def test_the_menu_names_real_things(self):
        icons = (CODE / "web" / "icons.svg").read_text(encoding="utf-8")
        for m in modules.active():
            for shown in filter(None, (m.page, m.tab)):
                for name in filter(None, (shown.script, shown.style)):
                    self.assertEqual(web.static(f"/modules/{m.id}/{name}").status, 200)
            if m.tab:
                self.assertIn(m.tab.place, ("orchestrator", "settings"))
                self.assertIn(m.tab.permission, {"", *access.PERMISSIONS})
            for place, script in (("release", m.release), ("connection", m.connection)):
                if script:
                    self.assertRegex(
                        web.static(f"/modules/{m.id}/{script}").body.decode(), rf"export (async )?function {place}\("
                    )
            if m.page:
                self.assertIn(f'id="i-{m.page.icon}"', icons)
                self.assertLessEqual(set(m.page.permission.split(" ")), access.PERMISSIONS.keys())

    def test_only_files_for_the_browser_are_served(self):
        for path in (
            "/modules/reports/measures.py",
            "/modules/reports/../measures.py",
            "/modules/reports/web/page.js",
            "/modules/nothing/page.js",
            "/modules/../server.py",
            "/modules/reports/%2e%2e/measures.py",
            "/modules/__init__.py",
            "/modules/reports/",
        ):
            with self.subTest(path), self.assertRaises(NotFound):
                web.static(path)


class ChoiceTests(unittest.TestCase):
    def active(self, found, off=""):
        """What `active` answers for a folder with these modules."""
        modules.active.cache_clear()
        self.addCleanup(modules.active.cache_clear)
        with (
            patch.object(modules, "names", lambda: sorted(found)),
            patch.object(
                modules, "import_module", lambda name: type("Package", (), {"module": found[name.rsplit(".", 1)[1]]})
            ),
            patch.dict(os.environ, {"ASTRAFORGE_WITHOUT": off}),
        ):
            return [m.id for m in modules.active()]

    def test_each_module_comes_after_what_it_needs(self):
        found = {"alpha": made("alpha", needs=("zulu",)), "beta": made("beta", needs=("alpha",)), "zulu": made("zulu")}
        self.assertEqual(self.active(found), ["zulu", "alpha", "beta"])
        self.assertEqual(self.active(found, "beta"), ["zulu", "alpha"])
        self.assertEqual(self.active({}), [])

    def test_mistakes_stop_the_start(self):
        a, b = made("alpha", needs=("beta",)), made("beta")
        for found, off, message in (
            ({"alpha": a, "beta": b}, "beta", "alpha needs beta"),
            ({"beta": b}, "reprots", "unknown module: reprots"),
            ({"other": b}, "", "must have the id other"),
            ({"alpha": a, "beta": made("beta", needs=("alpha",))}, "", "need each other"),
        ):
            with self.subTest(message), self.assertRaisesRegex(SystemExit, message):
                self.active(found, off)

    def test_two_owners_for_one_name_stop_the_start(self):
        routes = Routes()
        routes("GET", "/api/things/<thing>", "app.use")(lambda app, q, thing: {})
        for wrong in (
            made("alpha", routes=routes),
            made("alpha", events={"taken": "x"}),
            made("alpha", switch=("taken", "x", "x")),
        ):
            core = Routes()
            core("GET", "/api/things/<id>", "app.use")(lambda app, q, id: {})
            with (
                patch.object(modules, "active", lambda wrong=wrong: (wrong,)),
                self.assertRaisesRegex(SystemExit, "names that are taken"),
            ):
                modules.join(core, {"taken": "x"}, {"taken": ("x", "x")})


class TableTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def with_steps(self, *steps):
        return patch.object(modules, "active", lambda: (made("notes", changes=steps),))

    def again(self, data):
        """Starts once more on the same data."""
        if not data.shared:
            return db.Database(self.folder)
        from astraforge.postgres import PostgresDatabase

        return PostgresDatabase(self.address, self.owner, self.folder, size=2)

    def open(self):
        if os.environ.get("ASTRAFORGE_TEST_PG"):
            from tests.pg import new_database

            self.owner, self.address = new_database()
            from astraforge.postgres import PostgresDatabase

            return PostgresDatabase(self.address, self.owner, self.folder, size=2)
        return open_database(self.folder)

    def test_a_module_has_its_own_tables_and_steps(self):
        first = Change(
            "CREATE TABLE notes(id TEXT PRIMARY KEY, team_id TEXT NOT NULL, size REAL);", rule("notes", TEAM)
        )
        second = Change("ALTER TABLE notes ADD COLUMN title TEXT NOT NULL DEFAULT '';")
        with self.with_steps(first):
            data = self.open()
            with access.acting_as(access.SYSTEM), data.write() as open_db:
                open_db.execute("INSERT INTO notes VALUES('n','red',1.5)")
            data.close()
        with patch.object(modules, "active", lambda: ()):  # left out for a while: nothing is lost
            self.again(data).close()
        with self.with_steps(first, second):
            data = self.again(data)
            self.addCleanup(data.close)
            with access.acting_as(access.SYSTEM):
                self.assertEqual(
                    data.rows("SELECT * FROM notes"), [{"id": "n", "team_id": "red", "size": 1.5, "title": ""}]
                )
            self.assertEqual(
                [
                    (r["module"], r["number"])
                    for r in data.rows("SELECT module,number FROM module_versions ORDER BY number")
                ],
                [("notes", 1), ("notes", 2)],
            )
            if data.shared:
                with access.acting_as(access.Actor("x", "X", {"blue": frozenset(access.PERMISSIONS)})):
                    self.assertEqual(data.rows("SELECT * FROM notes"), [])
        with self.with_steps(first), self.assertRaisesRegex(SystemExit, "newer version of the module notes"):
            self.again(data)

    def test_a_step_that_fails_leaves_nothing_behind(self):
        with patch.object(modules, "active", lambda: ()):
            data = self.open()
            data.close()
        with (
            self.with_steps(Change("CREATE TABLE notes(id TEXT PRIMARY KEY); INSERT INTO nowhere VALUES(1);")),
            self.assertRaises(Exception),
        ):
            self.again(data)
        with self.with_steps(Change("CREATE TABLE notes(id TEXT PRIMARY KEY);")):
            data = self.again(data)
            self.addCleanup(data.close)
            self.assertEqual(data.rows("SELECT * FROM notes"), [])

    @unittest.skipUnless(os.environ.get("ASTRAFORGE_TEST_PG"), "needs ASTRAFORGE_TEST_PG")
    def test_the_app_account_waits_for_the_owner(self):
        from astraforge.postgres import PostgresDatabase

        with patch.object(modules, "active", lambda: ()):
            self.open().close()
        with (
            self.with_steps(Change("CREATE TABLE notes(id TEXT PRIMARY KEY);")),
            self.assertRaisesRegex(SystemExit, "server update"),
        ):
            PostgresDatabase(self.address, None, self.folder, size=2)


class HookTests(AppCase):
    @unittest.skipUnless(find_spec("argon2") and find_spec("waitress"), "needs the server packages")
    def test_a_message_reaches_only_a_name_that_is_there(self):
        from astraforge.teamserver import Settings, TeamGate

        self.app.add_team_services("https://a.example.com")
        gate, got = TeamGate(self.app, Settings("https://a.example.com")), []
        self.app.hooks["mine"] = lambda id, raw, headers: got.append((id, raw)) or headers.get("x-key") == "right"

        def send(path, key="right"):
            return web.respond(
                self.app,
                gate,
                web.Request(
                    "POST",
                    path,
                    "",
                    {"host": "a.example.com", "content-length": "2", "x-key": key},
                    lambda n: b"{}",
                    "198.51.100.1",
                ),
            ).status

        self.assertEqual(
            [
                send("/hooks/mine/7"),
                send("/hooks/mine/7", "wrong"),
                send("/hooks/other/7"),
                send("/hooks/mine/7/8"),
                send("/hooks/mine"),
            ],
            [200, 401, 404, 404, 404],
        )
        self.assertEqual(got, [("7", b"{}")] * 2)

    def test_the_core_tells_and_does_not_mind_who_listens(self):
        seen = []
        self.app.tell("nobody.listens", a=1)
        self.app.listen("test.happened", lambda **facts: seen.append(facts))
        self.app.tell("test.happened", team="t")
        self.assertEqual(seen, [{"team": "t"}])

    def test_work_that_a_missing_module_left_behind_ends_with_a_reason(self):
        self.app.jobs.handlers["old.work"] = lambda payload, job: None
        self.app.approvals.accept("old_change", "connection.change", lambda payload: {})
        self.addCleanup(access.APPROVAL_RIGHTS.pop, "old_change")
        with access.acting_as(access.LOCAL_PERSON):
            ticket = self.app.approvals.ask("old_change", "Change", {}, "personal")["id"]
            self.app.jobs.add("old.work", {})
        del self.app.jobs.handlers["old.work"], self.app.approvals.handlers["old_change"]
        self.app.jobs.run(self.app.jobs.claim())
        self.assertIn("not in this copy", self.app.jobs.dead()[0]["error"])
        self.assertEqual(self.app.db.rows("SELECT * FROM app_errors"), [])  # it is not a fault of the program
        with access.acting_as(access.LOCAL_PERSON), self.assertRaisesRegex(Conflict, "not in this copy"):
            self.app.approvals.confirm(ticket)

    def test_what_happens_to_a_ticket_is_told_inside_the_same_write(self):
        def call(method, path, **body):
            return server.dispatch(self.app, access.LOCAL_PERSON, method, path, body)

        seen = []
        self.app.projects.listeners.append(lambda db, task, event, more: seen.append((event, more)))
        project = call("POST", "/api/projects", name="P", code="PAY")["id"]
        task = call("POST", f"/api/projects/{project}/tasks", title="T")["id"]
        call("POST", f"/api/tasks/{task}/move", stage=1)
        call("POST", f"/api/tasks/{task}/comments", text="Hello")
        with access.acting_as(access.LOCAL_PERSON):
            self.app.tickets.record("personal", "PAY-1", "pull", "https://x.example/1", "PR 1", "open")
        self.assertEqual(
            seen, [("added", {}), ("moved", {}), ("commented", {}), ("linked", {"label": "PR 1", "status": "open"})]
        )

        def refuse(*_):
            raise Conflict("Not today.")

        self.app.projects.listeners.append(refuse)
        with self.assertRaisesRegex(Conflict, "Not today"):
            call("POST", f"/api/tasks/{task}/move", stage=2)
        self.assertEqual(
            self.app.db.one("SELECT stage FROM tasks WHERE id=?", task)["stage"], 1
        )  # nothing is half done

    def test_the_page_learns_which_modules_are_here(self):
        shown = server.dispatch(self.app, access.LOCAL_PERSON, "GET", "/api/status", {})["modules"]
        self.assertEqual([m["id"] for m in shown], [m.id for m in modules.active()])
        json.dumps(shown)


SMALL = """
import json, sys, tempfile
from pathlib import Path
from astraforge import access, history, server, updates, web
from astraforge.errors import Conflict, NotFound
app = server.App(Path(sys.argv[1]))
ask = lambda method, path, **body: server.dispatch(app, access.LOCAL_PERSON, method, path, body)
assert ask("GET", "/api/status")["modules"] == [], "no module is shown"
for path in ("/api/measures", "/api/measures/read", "/api/projects/x/sync", "/api/projects/x/rules", "/api/connections/x/repositories", "/api/evidence", "/api/improve", "/api/lab-ideas"):
    try: ask("GET", path)
    except NotFound: pass
    else: raise AssertionError(path)
try: web.static("/modules/reports/page.js")
except NotFound: pass
else: raise AssertionError("the script is served")
assert not {"dashboard.saved", "sync.saved", "evidence.exported", "improve.sorted", "release.linked", "rule.saved", "code.watched"} & set(history.EVENTS) and not updates.FEATURES and not app.hooks and app.projects.listeners == [app.feedback.moved] and not app.releases.checks and not app.home_cards
ask("GET", "/api/home")
project = ask("POST", "/api/projects", name="Plan")["id"]
ask("POST", f"/api/projects/{project}/tasks", title="Works without any module")
place = ask("POST", "/api/environments", name="Live", repo="o/r")["id"]
release = ask("POST", "/api/releases", environment=place, version="1.0", commit="a" * 40)["id"]
ask("POST", f"/api/releases/{release}/start"); ask("POST", f"/api/releases/{release}/finish", result="done")
assert ask("GET", "/api/releases")["releases"][0]["state"] == "done"
while job := app.jobs.claim(): app.jobs.run(job)
print(len(app.db.rows("SELECT * FROM jobs WHERE status='dead'")), "failed;", len(server.ROUTES), "routes")
"""


class Small(unittest.TestCase):
    def run_small(self, folder: Path, code: str = SMALL, **more):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data:
            kept = {k: v for k, v in os.environ.items() if not k.startswith("ASTRAFORGE_")}
            return subprocess.run(
                [sys.executable, "-W", "ignore", "-c", code, data],
                cwd=folder,
                env={**kept, "PYTHONPATH": str(folder), "PYTHONIOENCODING": "utf-8", **more},
                capture_output=True,
                text=True,
                timeout=120,
            )


class WithoutTests(Small):
    def test_the_app_works_when_every_module_is_switched_off(self):
        done = self.run_small(ROOT, ASTRAFORGE_WITHOUT=",".join(modules.names()))
        self.assertEqual((done.returncode, done.stdout[:9]), (0, "0 failed;"), done.stderr[-1500:])

    @unittest.skipUnless(find_spec("psycopg"), "needs the server packages")
    def test_the_settings_file_of_a_server_counts(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as conf:
            (Path(conf) / "astraforge.env").write_text(
                f"ASTRAFORGE_WITHOUT={','.join(modules.names())}\n", encoding="utf-8"
            )
            kept = {k: v for k, v in os.environ.items() if not k.startswith("ASTRAFORGE_")}
            done = subprocess.run(
                [sys.executable, "-m", "astraforge", "--config", conf, "modules"],
                cwd=ROOT,
                env=kept,
                capture_output=True,
                text=True,
                timeout=60,
            )
        self.assertEqual(
            [line.split()[1] for line in done.stdout.splitlines()], ["off"] * len(modules.names()), done.stderr
        )

    def test_the_app_works_without_any_single_module(self):
        """A module may need another one only when it says so."""
        for name in modules.names():
            others = [m.id for m in modules.active() if name in m.needs]
            code = "import sys; from pathlib import Path; from astraforge import access, server; app = server.App(Path(sys.argv[1])); p = server.dispatch(app, access.LOCAL_PERSON, 'POST', '/api/projects', {'name': 'P'})['id']; server.dispatch(app, access.LOCAL_PERSON, 'POST', f'/api/projects/{p}/tasks', {'title': 'T'}); server.dispatch(app, access.LOCAL_PERSON, 'GET', '/api/home', {}); print('ok')"
            with self.subTest(name):
                done = self.run_small(ROOT, code, ASTRAFORGE_WITHOUT=",".join([name, *others]))
                self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stderr[-1500:])

    def test_the_app_works_when_every_folder_is_deleted(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as copy:
            shutil.copytree(CODE, Path(copy) / "astraforge", ignore=shutil.ignore_patterns("__pycache__"))
            for name in modules.names():
                shutil.rmtree(Path(copy) / "astraforge" / "modules" / name)
            done = self.run_small(Path(copy))
        self.assertEqual((done.returncode, done.stdout[:9]), (0, "0 failed;"), done.stderr[-1500:])


NOTES = """
import sys
from pathlib import Path
from astraforge import access, server, web
app = server.App(Path(sys.argv[1]))
ask = lambda method, path, **body: server.dispatch(app, access.LOCAL_PERSON, method, path, body)
ask("POST", "/api/notes", text="Bring cake")
assert [n["text"] for n in ask("GET", "/api/notes")] == ["Bring cake"]
assert ask("GET", "/api/history")[0]["event"] == "note.added"
assert next(m for m in ask("GET", "/api/status")["modules"] if m["id"] == "notes")["page"]["label"] == "Notes"
assert b"export async function open" in web.static("/modules/notes/page.js").body
print("ok")
"""


class GuideTests(Small):
    def test_the_example_in_the_guide_works(self):
        guide = (ROOT / "docs" / "MODULES.md").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as copy:
            shutil.copytree(CODE, Path(copy) / "astraforge", ignore=shutil.ignore_patterns("__pycache__"))
            for name, text in re.findall(r"`(astraforge/modules/notes/[\w/.]+)`\n\n```\w+\n(.*?)```", guide, re.S):
                (Path(copy) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(copy) / name).write_text(text, encoding="utf-8")
            done = self.run_small(Path(copy), code=NOTES)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stderr[-1500:])

    def test_the_guide_names_every_module(self):
        guide = (ROOT / "docs" / "MODULES.md").read_text(encoding="utf-8")
        for m in modules.active():
            self.assertIn(f"| `{m.id}` |", guide)
