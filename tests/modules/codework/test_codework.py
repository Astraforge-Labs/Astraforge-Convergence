# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import need

need("codework")

"""Work that was done at the code host finds its ticket: the same tests for GitHub, GitLab and Azure Repos."""
import hashlib
import hmac
import json
import time
import unittest
from urllib.parse import parse_qs, unquote, urlsplit

from astraforge import access, modules
from astraforge.errors import AppError, Conflict, Forbidden, NotFound, ServiceError
from astraforge.hosts import moment, utc
from tests.test_people import PeopleCase

NOW = time.time()


def stamp(ago):
    return utc(NOW - ago)


class FakeGitHub:
    connector, fields, repo = "github", {"token": "t"}, "acme/shop"
    pull_url, commit_url, branch = (
        "https://github.com/acme/shop/pull/7",
        "https://github.com/acme/shop/commit/",
        "https://github.com/acme/shop/tree/feature/PAY-1-pay",
    )

    def __init__(self):
        self.state, self.changed, self.down, self.no_runs, self.asked = "draft", 100, False, False, []

    def __call__(self, r):
        url = urlsplit(r["path"])
        path, q = unquote(url.path), {k: v[0] for k, v in parse_qs(url.query).items()}
        self.asked.append(path)
        if self.down:
            return 503, {}
        return self.answer(path, q)

    def answer(self, path, q):
        path = path.removeprefix("/repos/acme/shop")
        if path == "":
            return 200, {"default_branch": "main"}
        if path == "/branches":
            return 200, [{"name": n} for n in ("main", "feature/PAY-1-pay", "other-99")]
        if path == "/pulls":
            assert (q["state"], q["sort"], q["direction"]) == ("all", "updated", "desc")
            old = {
                "number": 1,
                "title": "PAY-3 long ago",
                "body": "",
                "head": {"ref": "x"},
                "state": "closed",
                "merged_at": None,
                "html_url": "https://github.com/acme/shop/pull/1",
                "updated_at": stamp(90 * 86400),
            }
            state = {
                "draft": {"state": "open", "draft": True},
                "open": {"state": "open"},
                "merged": {"state": "closed", "merged_at": stamp(self.changed)},
                "closed": {"state": "closed"},
            }[self.state]
            return 200, [
                {
                    "number": 7,
                    "title": "Pay with a card",
                    "body": None,
                    "head": {"ref": "feature/PAY-1-pay"},
                    "merged_at": None,
                    "html_url": self.pull_url,
                    "updated_at": stamp(self.changed),
                    **state,
                },
                old,
            ]
        if path == "/pulls/7/commits":
            return 200, [{"commit": {"message": "Start\n\nAlso pay-2"}}]
        if path == "/commits":
            assert q["sha"] == "main" and moment(q["since"]) < NOW
            return 200, [
                {
                    "sha": "a" * 40,
                    "html_url": self.commit_url + "a" * 40,
                    "commit": {"message": "PAY-2: fix the total\n\nLonger text", "committer": {"date": stamp(50)}},
                },
                {
                    "sha": "b" * 40,
                    "html_url": "x",
                    "commit": {"message": "No ticket", "committer": {"date": stamp(40)}},
                },
            ]
        if path == "/actions/runs":
            return (
                (403, {})
                if self.no_runs
                else (
                    200,
                    {
                        "workflow_runs": [
                            {
                                "name": "Tests",
                                "head_branch": "feature/PAY-1-pay",
                                "status": "completed",
                                "conclusion": "success",
                                "html_url": "https://github.com/acme/shop/actions/runs/5",
                                "created_at": stamp(60),
                                "updated_at": stamp(30),
                            }
                        ]
                    },
                )
            )
        raise AssertionError(path)


class FakeGitLab(FakeGitHub):
    connector, fields, repo = "gitlab", {"url": "https://git.example.com", "token": "t"}, "group/shop"
    pull_url, commit_url, branch = (
        "https://git.example.com/group/shop/-/merge_requests/7",
        "https://git.example.com/group/shop/-/commit/",
        "https://git.example.com/group/shop/-/tree/feature/PAY-1-pay",
    )

    def answer(self, path, q):
        path = path.removeprefix("/api/v4/projects/group/shop")
        if path == "":
            return 200, {"default_branch": "main"}
        if path == "/repository/branches":
            return 200, [{"name": n} for n in ("main", "feature/PAY-1-pay")]
        if path == "/merge_requests":
            assert (q["state"], q["order_by"]) == ("all", "updated_at") and moment(q["updated_after"]) < NOW
            state = {
                "draft": {"state": "opened", "draft": True},
                "open": {"state": "opened", "draft": False},
                "merged": {"state": "merged"},
                "closed": {"state": "closed"},
            }[self.state]
            return 200, [
                {
                    "iid": 7,
                    "title": "Pay with a card",
                    "description": None,
                    "source_branch": "feature/PAY-1-pay",
                    "web_url": self.pull_url,
                    "updated_at": stamp(self.changed),
                    **state,
                }
            ]
        if path == "/merge_requests/7/commits":
            return 200, [{"message": "Start\n\nAlso PAY-2"}]
        if path == "/repository/commits":
            assert q["ref_name"] == "main"
            return 200, [
                {
                    "id": "a" * 40,
                    "message": "PAY-2: fix the total\n",
                    "web_url": self.commit_url + "a" * 40,
                    "committed_date": stamp(50),
                }
            ]
        if path == "/pipelines":
            return (
                (403, {})
                if self.no_runs
                else (
                    200,
                    [
                        {
                            "id": 5,
                            "ref": "feature/PAY-1-pay",
                            "status": "success",
                            "web_url": "https://git.example.com/p/5",
                            "created_at": stamp(60),
                            "updated_at": stamp(30),
                        }
                    ],
                )
            )
        raise AssertionError(path)


class FakeAzure(FakeGitHub):
    connector, fields, repo = "azure-devops", {"organization": "acme", "token": "t"}, "Pay/shop"
    pull_url, commit_url, branch = (
        "https://dev.azure.com/acme/Pay/_git/shop/pullrequest/7",
        "https://dev.azure.com/acme/Pay/_git/shop/commit/",
        "https://dev.azure.com/acme/Pay/_git/shop?version=GBfeature%2FPAY-1-pay",
    )

    def answer(self, path, q):
        short = path.removeprefix("/acme/Pay/_apis/git/repositories/shop")
        if short == "":
            return 200, {"id": "r1", "defaultBranch": "refs/heads/main"}
        if short == "/refs":
            return 200, {"value": [{"name": "refs/heads/main"}, {"name": "refs/heads/feature/PAY-1-pay"}]}
        if short == "/pullrequests":
            over = self.state in ("merged", "closed")
            if q["searchCriteria.status"] == "all":
                assert q["searchCriteria.queryTimeRangeType"] == "closed" and moment(q["searchCriteria.minTime"]) < NOW
            wanted = over == (q["searchCriteria.status"] == "all")
            state = {
                "draft": {"status": "active", "isDraft": True},
                "open": {"status": "active", "isDraft": False},
                "merged": {"status": "completed", "closedDate": stamp(self.changed)},
                "closed": {"status": "abandoned", "closedDate": stamp(self.changed)},
            }[self.state]
            return 200, {
                "value": [
                    {
                        "pullRequestId": 7,
                        "title": "Pay with a card",
                        "sourceRefName": "refs/heads/feature/PAY-1-pay",
                        "creationDate": stamp(5000),
                        **state,
                    }
                ]
                if wanted
                else []
            }
        if short == "/pullRequests/7/commits":
            return 200, {"value": [{"comment": "Also PAY-2"}]}
        if short == "/commits":
            assert q["searchCriteria.itemVersion.version"] == "main"
            return 200, {
                "value": [{"commitId": "a" * 40, "comment": "PAY-2: fix the total", "committer": {"date": stamp(50)}}]
            }
        if path == "/acme/Pay/_apis/build/builds":
            return (
                (403, {})
                if self.no_runs
                else (
                    200,
                    {
                        "value": [
                            {
                                "definition": {"name": "Tests"},
                                "sourceBranch": "refs/heads/feature/PAY-1-pay",
                                "result": "succeeded",
                                "status": "completed",
                                "_links": {"web": {"href": "https://dev.azure.com/acme/Pay/_build/5"}},
                                "queueTime": stamp(60),
                                "finishTime": stamp(30),
                            }
                        ]
                    },
                )
            )
        raise AssertionError(path)


class CodeCase(PeopleCase):
    host = FakeGitHub

    def setUp(self):
        super().setUp()
        self.fake = self.host()
        self.net = self.online(self.fake)
        self.lead, self.dev, self.other = (
            self.person("Asha", ("tech_lead", self.red)),
            self.person("Ben", ("developer", self.red)),
            self.person("Eve", ("tech_lead", self.blue)),
        )
        self.project = self.call(self.lead, "POST", "/api/projects", {"name": "Payments", "code": "PAY"})["id"]
        self.tickets = [
            self.call(self.dev, "POST", f"/api/projects/{self.project}/tasks", {"title": f"T{n}"})["id"]
            for n in (1, 2, 3)
        ]
        elsewhere = self.call(self.other, "POST", "/api/projects", {"name": "Their pay", "code": "OTHER"})["id"]
        self.foreign = self.call(self.other, "POST", f"/api/projects/{elsewhere}/tasks", {"title": "Foreign"})["id"]
        self.connection = self.call(
            self.lead, "POST", "/api/connections", {"connector": self.host.connector, "fields": self.host.fields}
        )["id"]
        self.watch = self.call(
            self.dev, "POST", f"/api/connections/{self.connection}/repositories", {"repo": self.host.repo}
        )["id"]

    def look(self):
        with access.acting_as(access.SYSTEM):
            return self.app.part("codework").run(self.watch)

    def links(self, n):
        return {
            (w["kind"], w["target"]): (w["status"], w["label"])
            for w in self.call(self.dev, "GET", f"/api/tasks/{self.tickets[n - 1]}")["links"]
        }

    def watched(self):
        return self.call(self.dev, "GET", f"/api/connections/{self.connection}/repositories")[0]


class HostTests(CodeCase):
    def test_work_from_elsewhere_is_linked(self):
        self.look()
        one, two = self.links(1), self.links(2)
        self.assertEqual(
            {k: v[0] for k, v in one.items() if k[0] != "run"},
            {("branch", self.fake.branch): "", ("pull", self.fake.pull_url): "draft"},
        )
        self.assertEqual([v[0] for k, v in one.items() if k[0] == "run"], ["success"])
        self.assertEqual(
            {k: v[0] for k, v in two.items()},
            {("pull", self.fake.pull_url): "draft", ("commit", self.fake.commit_url + "a" * 40): ""},
        )  # the pull request holds a commit for the second ticket
        self.assertEqual(two["commit", self.fake.commit_url + "a" * 40][1], "aaaaaaaa PAY-2: fix the total")
        self.assertEqual(self.links(3), {})

    def test_a_pull_request_keeps_its_real_state(self):
        for n, state in enumerate(("draft", "open", "merged")):
            self.fake.state, self.fake.changed = state, 90 - 10 * n
            self.look()
            self.assertEqual(self.links(1)["pull", self.fake.pull_url][0], state)
        self.fake.state, self.fake.changed = "closed", 40
        self.look()
        self.assertEqual(self.links(1)["pull", self.fake.pull_url][0], "closed")
        events = [
            e
            for e in self.call(self.dev, "GET", f"/api/tasks/{self.tickets[0]}")["history"]
            if e["result"] in ("draft", "open", "merged", "closed")
        ]
        self.assertEqual([e["result"] for e in events], ["closed", "merged", "open", "draft"])
        before = len(self.call(self.dev, "GET", f"/api/tasks/{self.tickets[0]}")["history"])
        self.look()
        self.assertEqual(
            len(self.call(self.dev, "GET", f"/api/tasks/{self.tickets[0]}")["history"]), before
        )  # nothing new, nothing written

    @unittest.skipUnless("rules" in {m.id for m in modules.active()}, "needs the module rules")
    def test_a_merged_pull_request_can_move_the_ticket(self):
        self.call(
            self.lead,
            "POST",
            f"/api/projects/{self.project}/rules",
            {
                "name": "Merged means done",
                "trigger": "linked",
                "conditions": [{"field": "status", "sign": "is", "value": "merged"}],
                "actions": [{"do": "move", "value": "s3"}],
            },
        )
        self.look()
        self.work()
        self.assertEqual(self.stage(), 0)
        self.fake.state, self.fake.changed = "merged", 20
        self.look()
        self.work()
        self.assertEqual(self.stage(), 3)

    def stage(self):
        return next(
            t["stage"]
            for t in self.call(self.dev, "GET", f"/api/projects/{self.project}")["tasks"]
            if t["id"] == self.tickets[0]
        )

    def work(self):
        while job := self.app.jobs.claim():
            if job["kind"] == "rules":
                self.app.jobs.run(job)
            else:
                self.app.jobs._finish(job, "done")

    def test_an_outage_loses_nothing(self):
        self.look()
        before = self.cursor()
        self.fake.down = True
        with self.assertRaises(ServiceError):
            self.look()
        self.assertEqual(self.cursor(), before)
        self.assertTrue(self.watched()["error"])
        self.fake.down, self.fake.state, self.fake.changed = False, "merged", 5
        self.look()
        self.assertEqual((self.links(1)["pull", self.fake.pull_url][0], self.watched()["error"]), ("merged", ""))

    def cursor(self):
        with access.acting_as(access.SYSTEM):
            return self.app.db.one("SELECT cursor FROM code_watches")["cursor"]

    def test_a_key_that_may_not_read_pipelines(self):
        self.fake.no_runs = True
        self.look()
        self.assertEqual((self.links(1)["pull", self.fake.pull_url][0], self.watched()["error"]), ("draft", ""))

    def test_webhooks_need_the_secret(self):
        self.assertFalse(self.app.part("codework").rung(self.watch, b"{}", {}))
        made = self.call(self.dev, "POST", f"/api/repositories/{self.watch}/hook")
        secret, kind = made["secret"], self.host.connector
        head = lambda s, body: {
            "github": {"x-hub-signature-256": "sha256=" + hmac.new(s.encode(), body, hashlib.sha256).hexdigest()},
            "gitlab": {"x-gitlab-token": s},
            "azure-devops": {"x-astraforge-secret": s},
        }[kind]
        self.assertEqual(
            [
                self.app.part("codework").rung(self.watch, b"{}", h)
                for h in (head(secret, b"{}"), head("wrong", b"{}"), {})
            ],
            [True, False, False],
        )
        if kind == "github":
            self.assertFalse(self.app.part("codework").rung(self.watch, b"changed", head(secret, b"{}")))
        with access.acting_as(access.SYSTEM):
            calls = [r for r in self.app.db.rows("SELECT once FROM jobs WHERE kind='code'") if ":hook:" in r["once"]]
        self.assertEqual(len(calls), 1)  # only the right one starts anything
        self.assertNotIn(secret, json.dumps(self.watched()))
        self.assertTrue(self.watched()["hook"])


class GitLabTests(HostTests):
    host = FakeGitLab


class AzureTests(HostTests):
    host = FakeAzure


class RightsTests(CodeCase):
    def test_other_teams_see_and_change_nothing(self):
        for method, path in (
            ("GET", f"/api/connections/{self.connection}/repositories"),
            ("POST", f"/api/repositories/{self.watch}/run"),
            ("POST", f"/api/repositories/{self.watch}/hook"),
            ("DELETE", f"/api/repositories/{self.watch}"),
        ):
            with self.subTest(path), self.assertRaises(NotFound):
                self.call(self.other, method, path)
        self.fake.state = "open"
        real = self.fake.answer
        self.fake.answer = lambda path, q: (
            (200, [{"commit": {"message": "OTHER-1"}}]) if path.endswith("/pulls/7/commits") else real(path, q)
        )
        self.look()
        self.assertEqual(self.call(self.other, "GET", f"/api/tasks/{self.foreign}")["links"], [])

    def test_it_stops_when_its_owner_leaves(self):
        with access.acting_as(access.LOCAL_PERSON):
            self.people.set_status(self.dev.id, "disabled")
        self.fake.asked.clear()
        self.look()
        self.assertEqual(self.fake.asked, [])
        self.assertIn(
            "Ben may not use",
            self.call(self.lead, "GET", f"/api/connections/{self.connection}/repositories")[0]["error"],
        )

    def test_wrong_and_double_repositories(self):
        for bad in ("", "no-slash", "a/b/../c", "acme/shop?x=1"):
            with self.subTest(bad), self.assertRaises(AppError):
                self.call(self.dev, "POST", f"/api/connections/{self.connection}/repositories", {"repo": bad})
        with self.assertRaises(Conflict):
            self.call(self.dev, "POST", f"/api/connections/{self.connection}/repositories", {"repo": "acme/shop"})
        self.look()
        found = self.app.db.one("SELECT found FROM code_watches")["found"]
        self.assertGreater(found, 0)
        self.look()
        self.assertEqual(self.app.db.one("SELECT found FROM code_watches")["found"], found)
        with self.assertRaises(Forbidden):
            self.call(
                self.person("Q", ("auditor", self.red)),
                "POST",
                f"/api/connections/{self.connection}/repositories",
                {"repo": "acme/other"},
            )
        self.call(self.dev, "POST", f"/api/repositories/{self.watch}/hook")
        self.call(self.dev, "DELETE", f"/api/repositories/{self.watch}")
        with access.acting_as(access.SYSTEM):
            self.assertEqual(
                [
                    (r["event"], r["result"])
                    for r in self.app.db.rows("SELECT event,result FROM activity WHERE event LIKE 'code.%' ORDER BY id")
                ],
                [("code.watched", "on"), ("code.hook", "done"), ("code.watched", "off")],
            )
        self.assertEqual(self.look(), {"skipped": True})

    def test_the_chat_watches_one_after_a_yes(self):
        self.call(self.dev, "DELETE", f"/api/repositories/{self.watch}")
        ask = {"do": "repository.watch", "repository": self.host.repo}
        with access.acting_as(self.other), self.assertRaises(AppError):  # no connection of this team
            self.app.plans.prepare(ask, {})
        with access.acting_as(self.dev):
            plan = self.app.plans.prepare(ask, {})
            self.assertEqual(plan["status"], "waiting")
            self.assertEqual(self.app.plans.yes(plan["id"])["done"], 1)
            self.assertEqual(self.watched()["repo"], self.host.repo)
            self.app.plans.undo(plan["id"])
        self.assertEqual(self.call(self.dev, "GET", f"/api/connections/{self.connection}/repositories"), [])

    def test_the_schedule(self):
        with access.acting_as(access.SYSTEM):
            self.assertEqual(self.app.part("codework").plan(), {"repositories": 1})
            self.app.part("codework").plan()
            self.assertEqual(
                self.app.db.one("SELECT count(*) AS n FROM jobs WHERE kind='code'")["n"], 2
            )  # one from the start, one from the schedule


del PeopleCase, CodeCase
