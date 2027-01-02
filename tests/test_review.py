# SPDX-License-Identifier: AGPL-3.0-only
"""Tests for the points of docs/security/ASVS.md that no other test shows, and a check of that document itself."""

import ast
import base64
import io
import json
import re
import sys
import time
import unittest
import zipfile
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from astraforge import access, cops, server, web
from astraforge.errors import AppError
from tests.support import AppCase
from tests.test_people import PeopleCase

ROOT = Path(__file__).resolve().parent.parent
CODE = {p: p.read_text(encoding="utf-8") for p in sorted((ROOT / "astraforge").glob("*.py"))}
PAGE = {p: p.read_text(encoding="utf-8") for p in sorted((ROOT / "astraforge").rglob("web/**/*.js"))}


class CodeTests(unittest.TestCase):
    """Reads the source. A new use of something risky has to be looked at here first."""

    def names(self):
        for path, text in CODE.items():
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.Call):
                    yield path.name, ast.unparse(node.func), node
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    for name in node.names:
                        yield (
                            path.name,
                            "import " + (f"{node.module}." if isinstance(node, ast.ImportFrom) else "") + name.name,
                            node,
                        )

    def test_no_shell_and_no_code_from_text(self):
        for file, name, node in self.names():
            self.assertNotIn(
                name,
                {
                    "eval",
                    "exec",
                    "os.system",
                    "os.popen",
                    "import pickle",
                    "import marshal",
                    "import shelve",
                    "yaml.load",
                },
                file,
            )
            self.assertFalse(any(k.arg == "shell" for k in getattr(node, "keywords", ())), file)
        self.assertEqual(
            {f for f, n, _ in self.names() if n == "import subprocess"}, {"install.py", "sandbox.py", "papers.py"}
        )  # papers reads a file of someone else in a process of its own, with fixed arguments

    def test_sql_built_from_text_is_marked_and_explained(self):
        planted = cops.scan_text("a.py", 'db.execute(f"SELECT * FROM t WHERE name={name}")')
        self.assertIn("python-sql-text", {f["rule"] for f in planted})
        for path, text in CODE.items():
            with self.subTest(path.name):
                self.assertEqual(
                    [
                        f["line"]
                        for f in cops.scan_text(path.name, text)
                        if f["rule"] == "python-sql-text" and not f["suppressed"]
                    ],
                    [],
                )
            for line in text.splitlines():
                if "# astraforge-ignore: python-sql-text" in line:
                    self.assertRegex(line, r"python-sql-text \S+ \S+")  # with a reason

    def test_secrets_come_from_a_safe_source(self):
        self.assertEqual(
            {f for f, n, _ in self.names() if n == "import random"}, {"jobs.py", "views.py"}
        )  # only for the length of a pause, and for the days of a forecast
        self.assertTrue(
            {"accounts.py", "tokens.py", "people.py", "sso.py"}
            <= {f for f, n, _ in self.names() if n == "secrets.token_urlsafe"}
        )

    def test_weak_hashes_are_not_used(self):
        for path, text in CODE.items():
            for number, line in enumerate(text.splitlines(), 1):
                if (
                    re.search(r"\b(md5|sha1)\b", line, re.I) and path.name != "rules.py"
                ):  # it holds examples of the mistake
                    self.assertRegex(
                        path.name, "accounts.py", f"{path.name}:{number}"
                    )  # authenticator apps use HMAC-SHA-1, see RFC 6238

    def test_the_page_uses_no_risky_parts(self):
        for path, text in PAGE.items():
            for word in (
                "innerHTML",
                "outerHTML",
                "insertAdjacentHTML",
                "document.write",
                "postMessage",
                "eval(",
                "new Function",
                "createContextualFragment",
                "srcdoc",
            ):
                self.assertNotIn(word, text, path.name)

    def test_the_page_loads_nothing_from_elsewhere(self):
        for path in (ROOT / "astraforge").rglob("web/**/*"):
            if path.suffix in (".html", ".css", ".js"):
                self.assertFalse(
                    re.findall(
                        r"""(?:src|href|url|import|from)\s*[=(]?\s*["']?(?:https?:)?//""",
                        path.read_text(encoding="utf-8"),
                    ),
                    path.name,
                )

    def test_what_the_browser_keeps(self):
        kept = {k for text in PAGE.values() for k in re.findall(r"""remember\("(\w+)""", text)}
        self.assertLessEqual(
            kept,
            {
                "look",
                "calendar",
                "calendarHidden",
                "team",
                "conversation",
                "report",
                "summary",
                "dashboard",
                "project",
                "model",
                "repo",
                "branch",
                "connection",
                "view",
                "board",
                "filter",
                "side",
                "list",
                "code",
                "scan",
                "place",
                "pipeline",
                "steps",
                "menu",
                "menuOpen",
                "talk",
                "robot",  # only whether it sleeps, is awake or is hidden
            },
            "look at each new name: it must not hold work or keys",
        )

    def test_password_fields(self):
        for path, text in PAGE.items():
            self.assertNotRegex(text, r"onpaste|autocomplete: \"off\"[^}]*type: \"password\"", path.name)
        self.assertIn('type: "password"', PAGE[ROOT / "astraforge" / "web" / "js" / "signin.js"])

    def test_no_secret_travels_in_an_address(self):
        for r in server.ROUTES:
            self.assertNotRegex(
                r.path, r"token>|secret>|password>|key>$" if r.path != "/api/tickets/<key>" else "secret", r.path
            )


class ReadingTests(AppCase):
    def test_reading_changes_nothing(self):
        ids = {"projects": self.app.projects.create({"name": "P"})["id"]}
        with access.acting_as(access.SYSTEM):
            tables = (
                [r["name"] for r in self.app.db.rows("SELECT name FROM sqlite_master WHERE type='table'")]
                if not self.app.db.shared
                else ["projects", "tasks", "activity", "models", "connections", "settings", "feedback", "issues"]
            )
            state = lambda: {t: self.app.db.rows(f"SELECT * FROM {t}") for t in tables if t != "jobs"}
            before = state()
        for r in server.ROUTES:
            if r.method == "GET":
                try:
                    server.dispatch(
                        self.app,
                        access.LOCAL_PERSON,
                        "GET",
                        re.sub(r"<\w+>", ids.get(r.path.split("/")[2], "0" * 32), r.path),
                        {},
                    )
                except (AppError, KeyError, ValueError, TypeError):
                    pass
        with access.acting_as(access.SYSTEM):
            after = state()
        self.assertEqual([t for t in tables if t != "jobs" and before[t] != after[t]], [])

    def test_extra_fields_change_nothing(self):
        project = self.app.projects.create({"name": "P", "id": "0" * 32, "team_id": "other", "created": 1})["id"]
        row = self.app.db.one("SELECT * FROM projects")
        self.assertTrue(
            row["id"] == project != "0" * 32 and row["team_id"] == access.PERSONAL_TEAM and row["created"] > 1
        )
        task = self.app.projects.add_task(project, {"title": "T", "project_id": "x", "number": 99, "version": 7})["id"]
        row = self.app.db.one("SELECT * FROM tasks WHERE id=?", task)
        self.assertEqual((row["project_id"], row["number"], row["version"]), (project, 1, 1))

    def test_wrong_types_never_break_the_server(self):
        gate = type(
            "Open",
            (),
            {"before": lambda s, r: None, "person": lambda s, r: access.LOCAL_PERSON, "origins": ("http://x",)},
        )()
        project = self.app.projects.create({"name": "P"})["id"]
        fields = set(re.findall(r"""q(?:\.get\(|\[)"(\w+)\"""", CODE[ROOT / "astraforge" / "server.py"])) | {
            "name",
            "title",
            "items",
            "settings",
        }
        seen = set()
        for value in (None, 5, -1, True, "x", "\x00", [], [None], {}, {"a": []}, [[1]], 1e300, "\ud800"):
            body = json.dumps(dict.fromkeys(fields, value)).encode()
            for r in server.ROUTES:
                if r.method in ("POST", "PUT") and not r.path.startswith(
                    ("/api/chatgpt", "/api/conversations", "/api/measures/count")
                ):
                    path = re.sub(r"<\w+>", project if "/projects/" in r.path else "0" * 32, r.path)
                    reply = web.respond(
                        self.app,
                        gate,
                        web.Request(
                            r.method,
                            path,
                            "",
                            {
                                "origin": "http://x",
                                "content-type": "application/json",
                                "content-length": str(len(body)),
                            },
                            lambda n: body,
                            "::1",
                        ),
                    )
                    if reply.status == 500:
                        seen.add(f"{r.method} {r.path} {value!r}")
        self.assertEqual(seen, set())

    def test_a_packed_bomb_is_refused(self):
        def pack(count, size):
            packed = io.BytesIO()
            with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
                for n in range(count):
                    archive.writestr(f"o-r-1/big{n}.py", b"\n" * size)
            return packed.getvalue()

        one = pack(1, 50_000_000)
        self.assertLess(len(one), 100_000)
        with patch.object(zipfile.ZipFile, "read", side_effect=AssertionError("it must not be read")):
            result = cops.scan_files(cops.zip_files(one), False)
        self.assertEqual(result["problems"], ["big0.py is too large to check."])
        with patch.object(cops, "MAX_TOTAL", 1_000_000), self.assertRaisesRegex(AppError, "larger than the scan limit"):
            list(cops.zip_files(pack(30, 100_000)))


@unittest.skipUnless(find_spec("argon2") and find_spec("waitress"), "needs the server packages")
class ServerTests(PeopleCase):
    def setUp(self):
        super().setUp()
        from astraforge.teamserver import Application, Settings, TeamGate

        self.app.add_team_services("https://a.example.com")
        settings = Settings("https://a.example.com")
        self.gate = TeamGate(self.app, settings)
        self.site = Application(self.app, self.gate, settings)

    def ask(self, method="GET", path="/", body=b"", **headers):
        kept = {}

        def start(status, head):
            kept.update(status=int(status[:3]), headers={k.lower(): v for k, v in head})

        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "HTTP_HOST": "a.example.com",
            "HTTP_ORIGIN": "https://a.example.com",
            "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": io.BytesIO(body),
            "REMOTE_ADDR": "198.51.100.9",
            **headers,
        }
        parts = self.site(environ, start)
        text = b"".join(parts)
        getattr(parts, "close", lambda: None)()
        return kept["status"], text, kept["headers"]

    def test_the_session_cookie(self):
        cookie = self.gate.pages.set.format("x")
        for part in ("__Host-astraforge=", "HttpOnly", "SameSite=Strict", "Secure", "Path=/"):
            self.assertIn(part, cookie)
        self.assertNotIn("Domain", cookie)

    def test_the_headers_of_the_server(self):
        for path in ("/", "/api/projects", "/health/live", "/js/ui.js", "/none"):
            _, _, headers = self.ask(path=path)
            with self.subTest(path):
                self.assertGreaterEqual(int(headers["strict-transport-security"].split("=")[1]), 31536000)
                self.assertIn("frame-ancestors 'none'", headers["content-security-policy"])
                self.assertIn("base-uri 'none'", headers["content-security-policy"])
                self.assertEqual(
                    (headers["x-content-type-options"], headers["referrer-policy"], headers["cache-control"]),
                    ("nosniff", "no-referrer", "no-store"),
                )

    def test_no_other_origin_is_allowed(self):
        for method in ("GET", "OPTIONS", "POST"):
            _, _, headers = self.ask(method, "/api/projects", HTTP_ORIGIN="https://evil.example")
            self.assertFalse([h for h in headers if h.startswith("access-control")])

    def test_other_methods_are_refused(self):
        for method in ("TRACE", "OPTIONS", "CONNECT", "PATCH"):
            self.assertGreaterEqual(self.ask(method, "/api/projects")[0], 400)

    def test_sign_out_clears_the_browser(self):
        _, _, headers = self.ask("POST", "/auth/sign-out", b"{}")
        self.assertIn("Max-Age=0", headers["set-cookie"])
        self.assertIn('"cache"', headers["clear-site-data"])

    def test_refused_requests_are_counted(self):
        from astraforge import monitor

        self.ask(path="/api/projects")
        self.assertRegex(monitor.measures.text({}), r'astraforge_request_seconds_count\{[^}]*status="401"')

    def test_refused_sign_ins_are_kept(self):
        from astraforge.accounts import code_at

        code = self.app.accounts.setup_code()
        step = self.app.accounts.begin_setup(code, "Ann", "ann@example.com", "violet kettle sings")
        self.app.accounts.finish(step["ticket"], code_at(base64.b32decode(step["key"]), int(time.time() // 30)), "c")
        self.assertEqual(
            self.ask(
                "POST",
                "/auth/sign-in",
                json.dumps({"email": "ann@example.com", "password": "wrong", "code": "1"}).encode(),
            )[0],
            401,
        )
        with access.acting_as(access.SYSTEM):
            self.assertEqual(len(self.app.db.rows("SELECT 1 AS x FROM activity WHERE event='account.failed'")), 1)

    def test_common_passwords(self):
        for weak in (
            "password1234",
            "Password!2027",
            "123456789012",
            "qwertyuiop12",
            "aaaaaaaaaaaa",
            "abcabcabcabc",
            "111111222222",
            "abcdefghijkl",
            "iloveyou1234",
            "letmein12345",
            "administrator",
            "welcome12345",
            "987654321098",
        ):
            with self.subTest(weak), self.assertRaises(AppError):
                self.app.accounts._new_password(weak, "someone@example.com")

    def test_passwords_are_taken_as_they_are(self):
        for good in (
            " violet kettle sings ",
            "ümläut straße 日本語 paß",
            "x9" + "fjdkslaghtyrueiwo" * 14,
            "only small letters here",
            "🙂🙃🐙🦊 kettle six",
        ):
            kept = self.app.accounts._new_password(good, "someone@example.com")
            self.assertTrue(self.app.accounts.hasher.verify(kept, good))
            from argon2.exceptions import VerifyMismatchError

            with self.assertRaises(VerifyMismatchError):
                self.app.accounts.hasher.verify(kept, good.strip() if good != good.strip() else good.swapcase() + "x")

    def test_passwords_are_stored_with_argon2id(self):
        kept = self.app.accounts._new_password("violet kettle sings", "a@example.com")
        memory, rounds = map(int, re.match(r"\$argon2id\$v=19\$m=(\d+),t=(\d+)", kept).groups())
        self.assertTrue(memory >= 19456 and rounds >= 2)


class PageTests(unittest.TestCase):
    def test_sign_out_is_on_every_page(self):
        """The bar at the top stays while the page below it changes."""
        text = (ROOT / "astraforge" / "web" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertRegex(
            re.sub(r"\s+", "", text),  # however the formatter has wrapped it
            r'if\(shared\)\{\$\("#themeBtn"\)\.after\(h\("button",\{[^}]*id:"outBtn","aria-label":"Signout"',
        )


class DocumentTests(unittest.TestCase):
    def test_the_list_is_complete_and_its_tests_exist(self):
        text = (ROOT / "docs" / "security" / "ASVS.md").read_text(encoding="utf-8")
        guide = (ROOT / "docs" / "MODULES.md").read_text(encoding="utf-8")
        rows = re.findall(r"^\| ([\d.]+) \| ([^|]+) \| ([^|]+) \| (.+) \|$", text, re.M)
        self.assertEqual((len(rows), len({r[0] for r in rows})), (253, 253))
        self.assertEqual({r[2] for r in rows}, {"Tested", "Read", "Your setup", "Gap", "Does not apply"})
        for word, count in re.findall(r"^\| ([A-Z][\w ]+) \| (\d+) \|$", text, re.M):
            self.assertEqual(sum(r[2] == word for r in rows), int(count), word)
        for point, _, state, proof in rows:
            for module, name in re.findall(r"`(\w+)\.(test_\w+)`", proof):
                with self.subTest(point, test=name):
                    files = [
                        f
                        for f in (
                            ROOT / "tests" / f"test_{module}.py",
                            ROOT / "tests" / "modules" / module / f"test_{module}.py",
                        )
                        if f.is_file()
                    ]
                    if not files and f"| `{module}` |" in guide:
                        continue  # that module was left out, with its tests
                    self.assertIn(f"def {name}(", files[0].read_text(encoding="utf-8") if files else "")
            self.assertEqual(state == "Tested", "`" in proof, point)

    def test_the_tests_that_github_names_exist(self):
        guide = (ROOT / "docs" / "MODULES.md").read_text(encoding="utf-8")
        for path in (ROOT / ".github" / "workflows").glob("*.yml"):
            for name in re.findall(r"\btests(?:\.\w+)+", path.read_text(encoding="utf-8")):
                module = re.match(r"tests\.modules\.(\w+)\.", name)
                if module and f"| `{module[1]}` |" in guide and not (ROOT / "tests" / "modules" / module[1]).is_dir():
                    continue  # that module was left out, with its tests
                self.assertTrue((ROOT / (name.replace(".", "/") + ".py")).is_file(), f"{path.name}: {name}")

    def test_versions_and_links(self):
        from astraforge import __version__

        self.assertIn(f'version = "{__version__}"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn(f"## {__version__}", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        for page in [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md"), *(ROOT / "lab").glob("*.md")]:
            for link in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", page.read_text(encoding="utf-8")):
                if "://" not in link and not link.startswith("mailto:"):
                    with self.subTest(page.name, link=link):
                        self.assertTrue((page.parent / link).exists())

    def test_the_parts_list(self):
        sys.path.insert(0, str(ROOT / "tools"))
        self.addCleanup(sys.path.remove, str(ROOT / "tools"))
        import build_release

        parts = build_release.parts()
        names = {c["name"] for c in parts["components"]}
        self.assertLessEqual(
            {"waitress", "psycopg", "cryptography", "pyjwt", "argon2-cffi", "Lucide icons", "Mona Sans"}, names
        )
        self.assertTrue(all(c["hashes"] for c in parts["components"] if "purl" in c))
        wanted = len(
            re.findall(r"^[A-Za-z0-9][^\n]*==", (ROOT / "requirements-server.txt").read_text(encoding="utf-8"), re.M)
        )
        self.assertEqual(sum("purl" in c for c in parts["components"]), wanted)


if __name__ == "__main__":
    unittest.main()
