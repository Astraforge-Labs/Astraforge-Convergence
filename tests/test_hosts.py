# SPDX-License-Identifier: AGPL-3.0-only
"""GitLab and Azure Repos have to pass the same tests as GitHub in test_work.py."""

import base64
import io
import json
import zipfile
from urllib.parse import parse_qs, unquote, urlsplit

from astraforge.errors import AppError, Conflict
from tests.support import AppCase

HEAD, NEW = "a" * 40, "c" * 40


def packed(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, text in files.items():
            archive.writestr("top/" + name, text)
    return out.getvalue()


class FakeGitLab:
    repo, connector, fields, pipeline, url = (
        "group/sub/shop",
        "gitlab",
        {"url": "https://git.example.com", "token": "t"},
        ".gitlab-ci.yml",
        "https://git.example.com/group/sub/shop/-/merge_requests/7",
    )

    def __init__(self):
        self.files, self.head, self.made, self.no_request = (
            {"src/a.py": "x = 1\n", "README.md": "Hi\n"},
            HEAD,
            [],
            False,
        )

    def published(self):
        body = self.made[0][1]
        return {
            "base": body["start_sha"],
            "branch": body["branch"],
            "files": {a["file_path"]: (a["action"] == "create", a["content"]) for a in body["actions"]},
            "draft": self.made[1][1]["title"].startswith("Draft: "),
        }

    def __call__(self, r):
        url = urlsplit(r["path"])
        assert url.path.startswith("/api/v4/projects/group%2Fsub%2Fshop"), r["path"]
        assert r["headers"]["PRIVATE-TOKEN"] == "t"
        path, q = (
            url.path.removeprefix("/api/v4/projects/group%2Fsub%2Fshop"),
            {k: v[0] for k, v in parse_qs(url.query).items()},
        )
        if r["method"] == "POST":
            if path == "/merge_requests" and self.no_request:
                return 403, {}
            self.made.append((path, r["json"]))
            return 201, {"iid": 7, "web_url": self.url, "id": "b" * 40}
        if path == "":
            return 200, {
                "default_branch": "main",
                "permissions": {"project_access": None, "group_access": {"access_level": 40}},
            }
        if path == "/repository/branches":
            return 200, [{"name": "main"}] if q["page"] == "1" else []
        if path.endswith("/statuses"):
            return 200, [{"name": "other-ci", "status": "success", "target_url": None, "description": None}]
        if path.startswith("/repository/commits/"):
            return 200, {"id": self.head}
        if path == "/repository/tree":
            return 200, [{"path": p, "type": "blob", "mode": "100644"} for p in self.files] + [
                {"path": "link", "type": "blob", "mode": "120000"},
                {"path": "src", "type": "tree", "mode": "040000"},
            ]
        if path.startswith("/repository/files/"):
            name = unquote(path.removeprefix("/repository/files/"))
            return (
                (
                    200,
                    {"encoding": "base64", "size": 5, "content": base64.b64encode(self.files[name].encode()).decode()},
                )
                if name in self.files
                else (404, {})
            )
        if path == "/pipelines":
            return 200, [
                {
                    "id": 5,
                    "iid": 2,
                    "ref": "fix/OR-1",
                    "status": "failed",
                    "web_url": "https://git.example.com/p/5",
                    "created_at": "2026-12-28T10:00:00.123Z",
                    "updated_at": "2026-12-28T10:05:00.123Z",
                }
            ]
        if path == "/pipelines/5/jobs":
            return 200, [
                {
                    "name": "test",
                    "status": "failed",
                    "web_url": "https://git.example.com/j/1",
                    "failure_reason": "script_failure",
                }
            ]
        if path == "/repository/archive.zip":
            assert q["sha"] == self.head
            return 200, packed(self.files)
        return 404, {}


class FakeAzure:
    repo, connector, fields, pipeline, url = (
        "My Shop/web",
        "azure-devops",
        {"organization": "acme", "token": "t"},
        "azure-pipelines.yml",
        "https://dev.azure.com/acme/My%20Shop/_git/web/pullrequest/7",
    )

    def __init__(self):
        self.files, self.head, self.made, self.no_request = (
            {"src/a.py": "x = 1\n", "README.md": "Hi\n"},
            HEAD,
            [],
            False,
        )

    def published(self):
        refs, push, pull = (b for _, b in self.made)
        assert refs[0]["oldObjectId"] == "0" * 40 and push["refUpdates"][0]["oldObjectId"] == refs[0]["newObjectId"]
        return {
            "base": refs[0]["newObjectId"],
            "branch": pull["sourceRefName"].removeprefix("refs/heads/"),
            "files": {
                c["item"]["path"][1:]: (c["changeType"] == "add", c["newContent"]["content"])
                for c in push["commits"][0]["changes"]
            },
            "draft": pull["isDraft"],
        }

    def __call__(self, r):
        url = urlsplit(r["path"])
        path, q = url.path, {k: v[0] for k, v in parse_qs(url.query).items()}
        assert path.startswith("/acme/My%20Shop/_apis/") and q["api-version"] == "7.1", r["path"]
        path = path.removeprefix("/acme/My%20Shop/_apis").removeprefix("/git/repositories/web")
        if r["method"] == "POST":
            if path == "/pullrequests" and self.no_request:
                return 403, {}
            self.made.append((path, r["json"]))
            return 201, {"pullRequestId": 7, "value": [], "_links": {"web": {"href": "https://dev.azure.com/run/1"}}}
        build = {
            "definition": {"name": "CI"},
            "sourceBranch": "refs/heads/fix/OR-1",
            "sourceVersion": self.head,
            "status": "completed",
            "result": "failed",
            "_links": {"web": {"href": "https://dev.azure.com/b/5"}},
            "queueTime": "2026-12-28T10:00:00.1234567Z",
            "finishTime": "2026-12-28T10:05:00.1234567Z",
        }
        if path == "":
            return 200, {"id": "r1", "defaultBranch": "refs/heads/main"}
        if path == "/refs":
            return 200, {
                "value": [{"name": "refs/heads/main", "objectId": self.head}]
                if "main".startswith(q["filter"].removeprefix("heads/"))
                else []
            }
        if path == "/items":
            if q.get("recursionLevel") and "$format" not in q:
                return 200, {
                    "value": [{"path": "/" + p, "gitObjectType": "blob"} for p in self.files]
                    + [
                        {"path": "/link", "gitObjectType": "blob", "isSymLink": True},
                        {"path": "/src", "gitObjectType": "tree"},
                    ]
                }
            if q.get("$format") == "zip":
                assert q["versionDescriptor.version"] == self.head and q["versionDescriptor.versionType"] == "commit"
                return 200, packed(self.files)
            name = q["path"][1:]
            return (200, self.files[name].encode()) if name in self.files else (404, {})
        if path == f"/commits/{self.head}/statuses":
            return 200, {
                "value": [
                    {"context": {"name": "other-ci"}, "state": "succeeded", "targetUrl": None, "description": None}
                ]
            }
        if path.startswith("/commits/"):
            return 200, {"commitId": path.rsplit("/", 1)[-1]}
        if path == "/build/builds":
            assert q["repositoryId"] == "r1"
            return 200, {"value": [build]}
        if path == "/build/definitions":
            return 200, {
                "value": [
                    {"id": 9, "name": "CI", "process": {"yamlFilename": "azure-pipelines.yml"}},
                    {"id": 10, "name": "Off", "queueStatus": "disabled"},
                ]
            }
        return 404, {}


class SameTests:
    Fake: type

    def setUp(self):
        super().setUp()
        self.remote = self.Fake()
        self.online(self.remote)
        self.connection = self.app.connectors.save(self.remote.connector, "", self.remote.fields)["id"]
        self.at = (self.connection, self.remote.repo, "main")
        self.code = self.app.github

    def edit(self, path, content):
        found = self.code.open_file(*self.at, path)
        self.code.save_draft(*self.at, path, content, found["original"], found["commit"])

    def test_edit_review_and_publish_two_files(self):
        self.assertEqual(self.code.branches(*self.at[:2]), {"default": "main", "branches": ["main"], "can_write": True})
        self.assertEqual([f["path"] for f in self.code.tree(*self.at)["files"]], ["src/a.py", "README.md"])
        self.edit("src/a.py", "x = 2\n")
        self.edit("src/new.py", "y = 1\n")
        ticket = self.code.prepare(*self.at, "Change x", "Why")
        self.assertEqual(self.remote.made, [])
        self.assertEqual(self.app.approvals.confirm(ticket["id"])["url"], self.remote.url)
        sent = self.remote.published()
        self.assertEqual(
            (sent["base"], sent["files"], sent["draft"]),
            (HEAD, {"src/a.py": (False, "x = 2\n"), "src/new.py": (True, "y = 1\n")}, True),
        )
        self.assertRegex(sent["branch"], r"^astraforge/change-x-[0-9a-f]{6}$")
        self.assertEqual(self.code.drafts(*self.at), [])

    def test_publish_uses_what_was_reviewed_not_later_edits(self):
        self.edit("src/a.py", "x = 2\n")
        ticket = self.code.prepare(*self.at, "T", "")
        self.edit("src/a.py", "x = 3\n")
        self.app.approvals.confirm(ticket["id"])
        self.assertEqual(self.remote.published()["files"]["src/a.py"][1], "x = 2\n")
        self.assertEqual(len(self.code.drafts(*self.at)), 1)

    def test_changed_branch_is_noticed(self):
        self.edit("src/a.py", "x = 2\n")
        ticket = self.code.prepare(*self.at, "T", "")
        self.remote.head = NEW
        with self.assertRaisesRegex(Conflict, "moved"):
            self.app.approvals.confirm(ticket["id"])
        self.code.prepare(*self.at, "T", "")
        self.remote.files["src/a.py"] = "someone else\n"
        with self.assertRaisesRegex(Conflict, "changed on main"):
            self.code.prepare(*self.at, "T", "")
        self.assertEqual(self.remote.made, [])

    def test_a_request_that_is_refused(self):
        self.edit("src/a.py", "x = 2\n")
        self.remote.no_request = True
        with self.assertRaisesRegex(AppError, "was created, but"):
            self.app.approvals.confirm(self.code.prepare(*self.at, "T", "")["id"])

    def test_checks_runs_and_pipelines(self):
        self.assertEqual(
            {(r["name"], r["result"]) for r in self.code.checks(*self.at)},
            {("other-ci", "success"), ("test" if self.remote.connector == "gitlab" else "CI", "failure")},
        )
        project = self.app.projects.create({"name": "O R", "code": "OR"})["id"]
        task = self.app.projects.add_task(project, {"title": "T"})["id"]
        runs = self.code.runs(*self.at[:2])
        self.assertEqual([(r["branch"], r["result"]) for r in runs], [("fix/OR-1", "failure")])
        self.assertEqual([x["status"] for x in self.app.tickets.page(task)["links"]], ["failure"])
        self.remote.files[self.remote.pipeline] = "x"
        flows = self.code.workflows(*self.at[:2])
        self.assertEqual(len(flows), 1)
        ticket = self.code.prepare_run(*self.at[:2], flows[0]["id"], "main")
        self.assertEqual(self.remote.made, [])
        self.app.approvals.confirm(ticket["id"])
        self.assertIn("main", json.dumps(self.remote.made[-1][1]))

    def test_scan(self):
        self.remote.files = {"src/a.py": 'db.execute("SELECT * FROM t WHERE id=" + name)\n'}
        found = self.app.cops.load(self.app.cops.scan(*self.at))
        self.assertEqual((found["commit_id"], [f["path"] for f in found["findings"]]), (HEAD, ["src/a.py"]))

    def test_pipeline_files_are_pointed_out(self):
        self.edit(self.remote.pipeline, "x: 1\n")
        self.assertEqual(self.code.prepare(*self.at, "T", "")["workflows"], [self.remote.pipeline])

    def test_unsafe_names(self):
        for path in ("../x", "/etc/passwd", "a//b", ".git/config", ".env", "keys/server.pem", "a\\b", ""):
            with self.subTest(path), self.assertRaises(AppError):
                self.code.open_file(*self.at, path)
        for repo in (
            "a",
            "../a",
            "a/../b",
            "a/b?x=1",
            "a/b#c",
            "/a/b",
            "a//b",
            "a/.git",
            "a/b\n",
            "a/b.",
            "a/b%2f",
            "",
        ):
            with self.subTest(repo), self.assertRaises(AppError):
                self.code.branches(self.connection, repo)


class GitLabTests(SameTests, AppCase):
    Fake = FakeGitLab


class AzureReposTests(SameTests, AppCase):
    Fake = FakeAzure
