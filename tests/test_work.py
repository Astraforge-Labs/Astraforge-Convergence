# SPDX-License-Identifier: AGPL-3.0-only
import base64
import io
import json
import tempfile
import unittest
import zipfile
from itertools import combinations
from pathlib import Path

from astraforge import cops, deploy, github, projects
from astraforge.errors import AppError, Conflict, NotFound, ServiceError
from tests.support import AppCase


class BoardTests(AppCase):
    def setUp(self):
        super().setUp()
        self.project = self.app.projects.create({"name": "Demo"})["id"]
        self.ids = [self.app.projects.add_task(self.project, {"title": t})["id"] for t in "abc"]

    def order(self, stage=0):
        return "".join(t["title"] for t in self.app.projects.get(self.project)["tasks"] if t["stage"] == stage)

    def test_move_within_and_between_columns(self):
        a, b, c = self.ids
        self.app.projects.move_task(c, 0, a)
        self.assertEqual(self.order(), "cab")
        self.app.projects.move_task(c, 0, None)
        self.assertEqual(self.order(), "abc")
        self.app.projects.move_task(b, 2, None)
        self.app.projects.move_task(a, 2, b)
        self.assertEqual((self.order(), self.order(2)), ("c", "ab"))

    def test_order_survives_thousands_of_moves(self):
        a, b, c = self.ids
        for _ in range(300):
            self.app.projects.move_task(c, 0, b)
            self.app.projects.move_task(b, 0, c)
        self.assertEqual(self.order(), "abc"[0] + "bc")
        positions = [t["position"] for t in self.app.projects.get(self.project)["tasks"]]
        self.assertEqual(len(set(positions)), 3)

    def test_old_edit_does_not_overwrite_a_newer_one(self):
        task = self.app.projects.get(self.project)["tasks"][0]
        self.app.projects.update_task(task["id"], {**task, "title": "new"})
        with self.assertRaises(Conflict):
            self.app.projects.update_task(task["id"], {**task, "title": "old"})
        with self.assertRaises(NotFound):
            self.app.projects.update_task("missing", task)

    def test_import_skips_items_already_there(self):
        items = [
            {"key": "A-1", "title": "One", "url": "https://x.example/1"},
            {"title": "Two", "url": "javascript:alert(1)"},
        ]
        self.assertEqual(self.app.projects.import_tasks(self.project, items), {"added": 2, "skipped": 0})
        self.assertEqual(self.app.projects.import_tasks(self.project, items[:1]), {"added": 0, "skipped": 1})
        self.assertNotIn("javascript:", json.dumps(self.app.projects.get(self.project)))

    def test_validation(self):
        for bad in (
            {"title": ""},
            {"title": "x", "priority": 9},
            {"title": "x", "due": "soon"},
            {"title": "x", "points": -1},
        ):
            with self.assertRaises(AppError):
                self.app.projects.add_task(self.project, bad)

    def test_assistant_suggestions(self):
        text, tasks = projects.split_suggestions(
            'Do this.\n```tasks\n[{"title": "One", "points": 3}, {"title": ""}]\n```'
        )
        self.assertEqual((text, [t["title"] for t in tasks]), ("Do this.", ["One"]))
        self.assertEqual(projects.split_suggestions("```tasks\nnot json\n```")[1], [])


def files(**named):
    return [(k.replace("__", "/").replace("_dot_", "."), v.encode()) for k, v in named.items()]


def scan(items, online=False):
    return cops.scan_files(items, online)


SQL = "rows = db.execute(f\"SELECT * FROM users WHERE name = '{name}'\")\n"


class ScannerTests(AppCase):
    CASES = {
        "python-sql-text": ("a.py", SQL.strip(), 'db.execute("SELECT * FROM users WHERE name = ?", (name,))'),
        "python-eval": ("a.py", "x = eval(text)", "x = ast.literal_eval(text)"),
        "python-shell": ("a.py", "run(cmd, shell=True)", "run([cmd])"),
        "python-yaml": ("a.py", "yaml.load(f)", "yaml.load(f, Loader=yaml.SafeLoader)"),
        "python-tls": ("a.py", "get(u, verify=False)", "get(u, verify=True)"),
        "js-inner-html": ("a.js", "node.innerHTML = text;", "if (node.innerHTML === text) {}"),
        "js-sql-text": (
            "a.ts",
            "db.query(`SELECT * FROM t WHERE id = ${id}`)",
            "db.query('SELECT * FROM t WHERE id = $1', [id])",
        ),
        "csharp-sql-text": (
            "a.cs",
            'var q = "SELECT * FROM t WHERE id = " + id;',
            'var q = "SELECT * FROM t WHERE id = @id";',
        ),
        "terraform-public": (
            "a.tf",
            "  public_network_access_enabled = true",
            "  public_network_access_enabled = false",
        ),
        "terraform-open-network": ("a.tf", '  cidr_blocks = ["0.0.0.0/0"]', '  cidr_blocks = ["10.0.0.0/8"]'),
        "workflow-unpinned": (
            ".github/workflows/a.yml",
            "      - uses: actions/checkout@v4",
            "      - uses: actions/checkout@" + "a" * 40,
        ),
        "workflow-injection": (
            ".github/workflows/a.yml",
            "        run: echo ${{ github.event.issue.title }}",
            "        run: echo $TITLE",
        ),
        "secret-aws-key": ("a.txt", "key = AKIA" + "Q" * 16, "key = from the vault"),
        "secret-password": ("a.py", 'password = "' + "hunter2hunter2" + '"', 'password = os.environ["PASSWORD"]'),
        "secret-github-token": ("a.txt", "ghp_" + "a" * 36, "ghp_short"),
    }

    def test_rules_find_the_problem_and_accept_the_fix(self):
        for rule, (path, bad, good) in self.CASES.items():
            with self.subTest(rule):
                self.assertIn(rule, [f["rule"] for f in cops.scan_text(path, bad)])
                self.assertNotIn(rule, [f["rule"] for f in cops.scan_text(path, good)])

    def test_placeholders_are_not_secrets(self):
        for value in ("{client_secret}", "${CLIENT_SECRET}"):
            self.assertEqual(cops.scan_text("a.json", f'"client_secret": "{value}"'), [])

    def test_secret_value_is_never_kept(self):
        value = "AKIA" + "Z" * 16
        self.assertNotIn("ZZZZ", json.dumps(scan([("a.txt", f"key = {value}".encode())])))

    def test_dependencies(self):
        def reply(r):
            if r["path"] == "/v1/querybatch":
                return 200, {
                    "results": [
                        {"vulns": [{"id": "GHSA-1"}]} if q["package"]["name"] == "badpkg" else {}
                        for q in r["json"]["queries"]
                    ]
                }
            return 200, {
                "id": "GHSA-1",
                "summary": "Bad thing",
                "database_specific": {"severity": "CRITICAL"},
                "affected": [
                    {
                        "package": {"name": "badpkg"},
                        "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "2.0"}]}],
                    }
                ],
            }

        fake = self.online(reply)
        found = scan(
            [("requirements.txt", b"BadPkg==1.0\ngood==1.0\nloose>=1\n"), ("secret.py", b"company_code = 1")], True
        )
        self.assertEqual(
            [(f["severity"], f["line"], f["advice"]) for f in found["findings"]], [(4, 1, "Fixed in 2.0.")]
        )
        self.assertNotIn("company_code", fake.requests[0]["raw"].decode())

    def test_failed_dependency_check_makes_the_scan_incomplete(self):
        self.online(lambda r: (500, {}))
        self.assertTrue(scan([("requirements.txt", b"a==1\n")], True)["problems"])

    def test_archive_links_are_not_followed(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            link = zipfile.ZipInfo("repo-1/link")
            link.external_attr = 0o120777 << 16
            archive.writestr(link, "/etc/passwd")
            archive.writestr("repo-1/src/a.py", "x = 1")
        self.assertEqual([p for p, _ in cops.zip_files(buffer.getvalue())], ["src/a.py"])
        with self.assertRaises(AppError):
            list(cops.zip_files(b"not a zip"))


class CompareTests(unittest.TestCase):
    def check(self, before, after, change_before=None, change_after=None):
        old, new = scan(before), scan(after)
        old.update(change_before or {})
        new.update(change_after or {})
        result = cops.compare(old, new)
        return result, sorted(i["result"] for i in result["items"])

    def test_real_fix(self):
        result, kinds = self.check(files(a_dot_py=SQL), files(a_dot_py="rows = safe(name)\n"))
        self.assertEqual((kinds, result["complete"]), (["fixed"], True))

    def test_line_moved_by_another_edit(self):
        self.assertEqual(self.check(files(a_dot_py=SQL), files(a_dot_py="# note\n\n" + SQL))[1], ["open"])

    def test_renamed_file(self):
        self.assertEqual(self.check(files(a_dot_py=SQL), files(b_dot_py=SQL))[1], ["open"])

    def test_same_problem_copied_to_a_new_file_is_new(self):
        self.assertEqual(self.check(files(a_dot_py=SQL), files(a_dot_py="ok = 1\n", b_dot_py=SQL))[1], ["fixed", "new"])

    def test_ignore_comment_is_not_a_fix(self):
        ignored = "# astraforge-ignore: python-sql-text because reasons\n" + SQL
        result, kinds = self.check(files(a_dot_py=SQL), files(a_dot_py=ignored))
        self.assertEqual((kinds, result["totals"]["fixed"]), (["suppressed"], 0))
        self.assertEqual(self.check(files(a_dot_py=ignored), files(a_dot_py=SQL))[1], ["new"])
        same_line = SQL.rstrip("\n") + "  # astraforge-ignore: python-sql-text because reasons\n"
        self.assertEqual(self.check(files(a_dot_py=SQL), files(a_dot_py=same_line))[1], ["suppressed"])

    def test_deleted_file_is_not_called_fixed(self):
        self.assertEqual(self.check(files(a_dot_py=SQL, c_dot_py="x = 1"), files(c_dot_py="x = 1"))[1], ["removed"])

    def test_two_identical_problems_one_fixed(self):
        self.assertEqual(self.check(files(a_dot_py=SQL + SQL), files(a_dot_py=SQL))[1], ["fixed", "open"])

    def test_failed_scan_on_either_side_never_says_fixed(self):
        for side in ("change_before", "change_after"):
            result, kinds = self.check(
                files(a_dot_py=SQL), files(a_dot_py="x = 1"), **{side: {"problems": ["A check failed."]}}
            )
            self.assertEqual((result["complete"], kinds), (False, ["unknown"]))

    def test_different_checks_are_not_compared(self):
        result, kinds = self.check(files(a_dot_py=SQL), files(a_dot_py="x = 1"), change_after={"checks": "other"})
        self.assertEqual(
            (result["complete"], kinds), (False, ["unknown"])
        )  # another version of the same checks proves nothing
        result, kinds = self.check(
            files(a_dot_py=SQL), files(a_dot_py="x = 1"), change_after={"checks": "sarif:Tool 1"}
        )
        self.assertEqual((result["complete"], kinds), (False, []))

    def test_fix_that_adds_a_problem(self):
        self.assertEqual(self.check(files(a_dot_py=SQL), files(a_dot_py="x = eval(name)\n"))[1], ["fixed", "new"])


class SarifTests(AppCase):
    def sarif(self, *results, **run):
        return json.dumps(
            {
                "version": "2.1.0",
                "runs": [
                    {
                        "tool": {
                            "driver": {
                                "name": "Tool",
                                "version": "1",
                                "rules": [
                                    {
                                        "id": "R1",
                                        "properties": {"security-severity": "9.8"},
                                        "shortDescription": {"text": "Bad"},
                                    }
                                ],
                            }
                        },
                        "results": list(results),
                        **run,
                    }
                ],
            }
        )

    def result(self, path="src/a.py", **extra):
        return {
            "ruleId": "R1",
            "message": {"text": "m"},
            "locations": [{"physicalLocation": {"artifactLocation": {"uri": path}, "region": {"startLine": 3}}}],
            **extra,
        }

    def test_import_and_compare(self):
        a = self.app.cops.import_sarif("o/r", "main", self.sarif(self.result()))
        b = self.app.cops.import_sarif("o/r", "fix", self.sarif())
        self.assertEqual(self.app.cops.load(a)["findings"][0]["severity"], 4)
        self.assertEqual(self.app.cops.compare(a, b)["totals"]["fixed"], 1)

    def test_unfinished_run_is_incomplete(self):
        a = self.app.cops.import_sarif("o/r", "main", self.sarif(self.result()))
        b = self.app.cops.import_sarif("o/r", "fix", self.sarif(invocations=[{"executionSuccessful": False}]))
        result = self.app.cops.compare(a, b)
        self.assertEqual((result["complete"], result["totals"]["fixed"]), (False, 0))

    def test_suppressed_and_wrong_files(self):
        scan_id = self.app.cops.import_sarif(
            "o/r", "main", self.sarif(self.result(suppressions=[{"kind": "inSource"}]))
        )
        self.assertTrue(self.app.cops.load(scan_id)["findings"][0]["suppressed"])
        for bad in ("{}", "[]", "nope", '{"runs":[{}]}'):
            with self.assertRaises(AppError):
                self.app.cops.import_sarif("o/r", "main", bad)


class CommandTests(unittest.TestCase):
    def test_scan_command_exit_codes(self):
        from contextlib import redirect_stdout

        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()) as out:
            path = Path(folder) / "a.py"
            path.write_text("x = 1\n", encoding="utf-8")
            self.assertEqual(cops.scan_folder_command(Path(folder), "high", False), 0)
            path.write_text(SQL, encoding="utf-8")
            self.assertEqual(cops.scan_folder_command(Path(folder), "high", False), 1)
            self.assertIn("a.py:1", out.getvalue())


class PipelineTests(unittest.TestCase):
    def test_every_combination_is_valid_yaml(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML is only needed for this test")
        built = 0
        for target in ("github", "azure"):
            for stack in deploy.STACKS:
                for size in range(1, 6):
                    for stages in combinations(deploy.STAGES, size):
                        try:
                            result = deploy.build(target, stack, list(stages), "main", "./deploy.ps1 -Name 'a b'")
                        except AppError:
                            continue
                        data, built = yaml.safe_load(result["text"]), built + 1
                        wanted = [s for s in deploy.STAGES if s in stages and s != "approve"]
                        if target == "github":
                            self.assertEqual(list(data["jobs"]), wanted)
                            self.assertEqual(data["permissions"], {"contents": "read"})
                            self.assertTrue(
                                all(j.get("needs", wanted[0]) in data["jobs"] for j in data["jobs"].values())
                            )
                            self.assertNotIn(
                                "workflow-unpinned", [f["rule"] for f in cops.scan_text(result["path"], result["text"])]
                            )
                        else:
                            self.assertEqual([s["stage"] for s in data["stages"]], wanted)
        self.assertGreater(built, 60)

    def test_unsafe_choices_are_refused(self):
        for stages, command, branch in (
            (["deploy"], "./x", "main"),
            (["approve"], "", "main"),
            (["test", "approve"], "", "main"),
            ([], "", "main"),
            (["build", "deploy"], "a\nb", "main"),
            (["build", "deploy"], "echo ${{ secrets.X }}", "main"),
            (["test"], "", "a'\nb"),
        ):
            with self.assertRaises(AppError):
                deploy.build("github", "python", stages, branch, command)

    def test_starters_pass_our_own_checks(self):
        for item in deploy.starters():
            self.assertEqual(cops.scan_text(item["name"], item["text"]), [], item["id"])


class FakeGitHub:
    statuses = 200, {"statuses": [{"context": "other-ci", "state": "success"}]}

    def __init__(self):
        self.files, self.head, self.made = {"src/a.py": "x = 1\n", "README.md": "Hi\n"}, "a" * 40, []

    def __call__(self, r):
        path = r["path"].split("?")[0]
        if r["method"] == "POST":
            self.made.append((path, r["json"]))
            return 201, {"sha": "b" * 40, "number": 7, "html_url": "https://github.com/o/r/pull/7"}
        if path == "/repos/o/r":
            return 200, {"default_branch": "main", "permissions": {"push": True}}
        if path.endswith("/branches"):
            return 200, [{"name": "main"}]
        if "/commits/" in path and path.endswith("/status"):
            return self.statuses
        if path.endswith("/actions/runs"):
            return 200, {"workflow_runs": [{"id": 5, "name": "CI", "html_url": "https://github.com/x"}]}
        if path.endswith("/actions/runs/5/jobs"):
            return 200, {
                "jobs": [
                    {
                        "name": "test",
                        "status": "completed",
                        "conclusion": "failure",
                        "steps": [{"name": "Unit tests", "conclusion": "failure"}],
                    }
                ]
            }
        if "/commits/" in path:
            return 200, {"sha": self.head, "commit": {"tree": {"sha": "t" * 40}}}
        if "/git/trees/" in path:
            return 200, {
                "tree": [{"path": p, "type": "blob", "mode": "100644", "size": 1} for p in self.files]
                + [{"path": "link", "type": "blob", "mode": "120000"}]
            }
        if "/contents/" in path:
            name = path.split("/contents/")[1]
            if name not in self.files:
                return 404, {}
            return 200, {
                "type": "file",
                "size": 5,
                "encoding": "base64",
                "content": base64.b64encode(self.files[name].encode()).decode(),
            }
        return 404, {}


class WorkbenchTests(AppCase):
    def setUp(self):
        super().setUp()
        self.remote = FakeGitHub()
        self.online(self.remote)
        self.connection = self.app.connectors.save("github", "", {"token": "t"})["id"]
        self.at = (self.connection, "o/r", "main")

    def edit(self, path, content):
        found = self.app.github.open_file(*self.at, path)
        self.app.github.save_draft(*self.at, path, content, found["original"], found["commit"])

    def test_edit_review_and_publish_two_files(self):
        self.assertEqual([f["path"] for f in self.app.github.tree(*self.at)["files"]], ["src/a.py", "README.md"])
        self.edit("src/a.py", "x = 2\n")
        self.edit("src/new.py", "y = 1\n")
        review = self.app.github.review(*self.at)
        self.assertEqual([(r["path"], r["new"]) for r in review], [("src/a.py", False), ("src/new.py", True)])
        ticket = self.app.github.prepare(*self.at, "Change x", "")
        self.assertEqual(self.remote.made, [])
        done = self.app.approvals.confirm(ticket["id"])
        self.assertEqual(done["url"], "https://github.com/o/r/pull/7")
        paths = [p for p, _ in self.remote.made]
        self.assertEqual([p.rsplit("/", 1)[-1] for p in paths], ["trees", "commits", "refs", "pulls"])
        self.assertTrue(self.remote.made[2][1]["ref"].startswith("refs/heads/astraforge/change-x-"))
        self.assertTrue(self.remote.made[3][1]["draft"])
        self.assertEqual(self.app.github.drafts(*self.at), [])

    def test_publish_uses_what_was_reviewed_not_later_edits(self):
        self.edit("src/a.py", "x = 2\n")
        ticket = self.app.github.prepare(*self.at, "T", "")
        self.edit("src/a.py", "x = 3\n")
        self.app.approvals.confirm(ticket["id"])
        self.assertEqual(self.remote.made[0][1]["tree"][0]["content"], "x = 2\n")
        self.assertEqual(len(self.app.github.drafts(*self.at)), 1)

    def test_changed_branch_is_noticed(self):
        self.edit("src/a.py", "x = 2\n")
        ticket = self.app.github.prepare(*self.at, "T", "")
        self.remote.head = "c" * 40
        with self.assertRaisesRegex(Conflict, "moved"):
            self.app.approvals.confirm(ticket["id"])
        self.app.github.prepare(*self.at, "T", "")  # same file content, so the draft is still good
        self.remote.files["src/a.py"] = "someone else\n"
        with self.assertRaisesRegex(Conflict, "changed on main"):
            self.app.github.prepare(*self.at, "T", "")
        self.assertEqual(self.remote.made, [])

    def test_check_results_and_a_missing_permission(self):
        rows = self.app.github.checks(*self.at)
        self.assertEqual(
            [(r["name"], r["result"], r["detail"]) for r in rows],
            [("CI: test", "failure", "Failed at: Unit tests"), ("other-ci", "success", "")],
        )
        self.remote.statuses = 403, {}
        self.assertEqual(self.app.github.checks(*self.at)[-1]["name"], "Some results are missing")

    def test_unsafe_paths(self):
        for path in ("../x", "/etc/passwd", "a//b", ".git/config", ".env", "keys/server.pem", "a\\b", ""):
            with self.assertRaises(AppError):
                self.app.github.open_file(*self.at, path)

    def test_workflow_changes_are_pointed_out(self):
        self.edit(".github/workflows/release.yml", "name: x\n")
        self.assertEqual(self.app.github.prepare(*self.at, "T", "")["workflows"], [".github/workflows/release.yml"])

    def test_model_edits_must_match_exactly(self):
        self.assertEqual(
            github.apply_edits("a = 1\nb = 1\n", '```json\n[{"find": "a = 1", "replace": "a = 2"}]\n```'),
            "a = 2\nb = 1\n",
        )
        for content, reply in (
            ("a\na\n", '[{"find": "a", "replace": "b"}]'),
            ("a", '[{"find": "z", "replace": "b"}]'),
            ("a", "Sure! Here you go"),
            ("a", '[{"find": "", "replace": "b"}]'),
        ):
            with self.assertRaises(ServiceError):
                github.apply_edits(content, reply)

    def test_diff_numbers(self):
        rows = github.diff("a\nb\nc\n", "a\nB\nc\n")
        self.assertEqual(
            [(r["kind"], r["number"], r["text"]) for r in rows[1:]],
            [(" ", 1, "a"), ("-", 2, "b"), ("+", 2, "B"), (" ", 3, "c")],
        )
