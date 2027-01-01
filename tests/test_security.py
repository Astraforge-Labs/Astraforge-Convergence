# SPDX-License-Identifier: AGPL-3.0-only
"""Issues from scanners, fix verification, exceptions, change review, releases and tests."""

import datetime
import json
import unittest
from unittest.mock import patch

from astraforge import access, readers, reviews
from astraforge.errors import AppError, Conflict, Forbidden, NotFound
from astraforge.releases import Check
from tests.test_people import PeopleCase

A, B = "a" * 40, "b" * 40
SOON = (datetime.date.today() + datetime.timedelta(days=30)).isoformat()


def sarif(*places, tool="Tool", version="1", done=True):
    """places: (rule, path, line, text)"""
    return json.dumps(
        {
            "runs": [
                {
                    "tool": {"driver": {"name": tool, "version": version}},
                    "invocations": [{"executionSuccessful": done}],
                    "results": [
                        {
                            "ruleId": r,
                            "level": "error",
                            "message": {"text": t},
                            "locations": [
                                {"physicalLocation": {"artifactLocation": {"uri": p}, "region": {"startLine": n}}}
                            ],
                        }
                        for r, p, n, t in places
                    ],
                }
            ]
        }
    )


TRIVY = {
    "SchemaVersion": 2,
    "Results": [
        {
            "Target": "requirements.txt",
            "Vulnerabilities": [
                {
                    "VulnerabilityID": "CVE-2026-0001",
                    "PkgName": "flask",
                    "InstalledVersion": "1.0",
                    "FixedVersion": "2.0",
                    "Severity": "CRITICAL",
                    "Title": "Bad",
                }
            ],
        },
        {
            "Target": "main.tf",
            "Misconfigurations": [
                {
                    "ID": "AVD-1",
                    "Title": "Open bucket",
                    "Severity": "HIGH",
                    "Status": "FAIL",
                    "CauseMetadata": {"StartLine": 3, "Resource": "b"},
                },
                {"ID": "AVD-2", "Status": "PASS"},
            ],
            "Secrets": [
                {"RuleID": "aws", "Severity": "CRITICAL", "Title": "AWS key", "StartLine": 9, "Match": "TOPSECRET"}
            ],
        },
    ],
}
CYCLONE = {
    "bomFormat": "CycloneDX",
    "components": [{"bom-ref": "x", "name": "flask", "version": "1.0"}],
    "vulnerabilities": [
        {"id": "CVE-2026-0001", "ratings": [{"severity": "critical"}], "affects": [{"ref": "x"}]},
        {"id": "CVE-9", "analysis": {"state": "not_affected"}},
    ],
}
CHECKOV = {
    "check_type": "terraform",
    "results": {
        "passed_checks": [{"file_path": "/ok.tf"}],
        "failed_checks": [
            {
                "check_id": "CKV_1",
                "check_name": "Encrypt it",
                "file_path": "/main.tf",
                "file_line_range": [4, 9],
                "resource": "aws_x.y",
                "severity": None,
            }
        ],
    },
}
LEAKS = [
    {
        "RuleID": "aws-key",
        "Description": "AWS",
        "File": "main.tf",
        "StartLine": 9,
        "Secret": "TOPSECRET",
        "Match": "k=TOPSECRET",
        "Fingerprint": "f",
    }
]
DOJO = {
    "name": "Pentest",
    "findings": [
        {"title": "Weak login", "severity": "High", "cwe": 287, "file_path": "login.py"},
        {"title": "Gone", "severity": "Low", "active": False},
    ],
}


class Base(PeopleCase):
    def setUp(self):
        super().setUp()
        self.lead, self.dev = (
            self.person("Asha Rao", ("tech_lead", self.red)),
            self.person("Ben Cole", ("developer", self.red)),
        )
        self.sec, self.ops, self.other = (
            self.person("Sara", ("appsec_lead", self.red)),
            self.person("Omar", ("devops", self.red)),
            self.person("Eve", ("tech_lead", self.blue)),
        )

    def scan(self, text, branch="main", commit="", repo="o/r", who=None):
        return self.call(
            who or self.dev,
            "POST",
            "/api/scans/import",
            {
                "repo": repo,
                "branch": branch,
                "text": text if isinstance(text, str) else json.dumps(text),
                "commit": commit,
            },
        )["id"]

    def issues(self, state="open", who=None):
        return self.call(who or self.dev, "GET", "/api/issues", {"state": state})["issues"]


class ReaderTests(unittest.TestCase):
    def test_every_format(self):
        for data, count, tool in (
            (TRIVY, 3, "Trivy"),
            (CYCLONE, 1, "CycloneDX"),
            (CHECKOV, 1, "Checkov"),
            ([CHECKOV], 1, "Checkov"),
            (LEAKS, 1, "Gitleaks"),
            (DOJO, 1, "Pentest"),
            (json.loads(sarif(("R", "a", 1, "x"))), 1, "Tool 1"),
        ):
            with self.subTest(tool):
                found = readers.read(json.dumps(data))
                self.assertEqual((len(found["findings"]), found["checks"]), (count, "sarif:" + tool))
                self.assertNotIn("TOPSECRET", json.dumps(found))
                self.assertEqual(found, readers.read(json.dumps(data)))

    def test_wrong_files(self):
        for text in (
            "",
            "nope",
            "1",
            "null",
            "[1]",
            "{}",
            '{"findings": [1]}',
            '{"SchemaVersion":2,"Results":[{"Vulnerabilities":[{}]}]}',
            '{"bomFormat":"CycloneDX","vulnerabilities":[1]}',
            '{"check_type":"x","results":{"failed_checks":[{}]}}',
        ):
            with self.subTest(text), self.assertRaises(AppError):
                readers.read(text)


class IssueTests(Base):
    def test_a_second_import_changes_nothing(self):
        first = self.scan(TRIVY)
        before = self.app.db.rows("SELECT * FROM issues ORDER BY id")
        self.assertEqual(self.scan(TRIVY), first)
        self.assertEqual(self.app.db.rows("SELECT * FROM issues ORDER BY id"), before)
        self.assertEqual([len(before), self.app.db.one("SELECT count(*) AS n FROM scans")["n"]], [3, 1])

    def test_joined_issues_show_why_and_can_be_split(self):
        self.scan(TRIVY)
        self.scan(CYCLONE)
        self.scan(LEAKS)
        shown = self.issues()
        self.assertEqual(len(shown), 3)
        flask = next(i for i in shown if "flask" in i["title"])
        self.assertEqual(
            [(a["tool"], a["why"]) for a in flask["also"]], [("CycloneDX", "Trivy found CVE-2026-0001 in flask too.")]
        )
        secret = next(i for i in shown if i["type"] == "Secret")
        self.assertEqual(secret["also"][0]["why"], "Trivy found a secret in the same line.")
        self.call(self.dev, "POST", f"/api/issues/{flask['also'][0]['id']}/split")
        self.scan({**CYCLONE, "serialNumber": "2"})
        self.assertEqual(len(self.issues()), 4)
        with self.assertRaises(Conflict):
            self.call(self.dev, "POST", f"/api/issues/{flask['id']}/split")

    def test_deadlines_follow_severity_and_importance(self):
        self.call(
            self.lead,
            "POST",
            "/api/applications",
            {"name": "Shop", "repositories": "o/r", "importance": 4, "owner": "Asha Rao"},
        )
        self.scan(TRIVY)
        self.scan(TRIVY, repo="o/other")
        day = lambda n: (datetime.datetime.now(datetime.UTC).date() + datetime.timedelta(days=n)).isoformat()
        due = lambda: {(i["repo"], i["severity"], i["due"], i["owner"]) for i in self.issues()}
        self.assertEqual(
            due(),
            {
                ("o/r", 4, day(4), "Asha Rao"),
                ("o/r", 3, day(15), "Asha Rao"),
                ("o/other", 4, day(7), None),
                ("o/other", 3, day(30), None),
            },
        )
        self.call(self.sec, "PUT", "/api/issue-deadlines", {"4": 2, "3": 10, "2": 90, "1": 180})
        self.assertIn(("o/other", 4, day(2), None), due())
        with self.assertRaises(Forbidden):
            self.call(self.dev, "PUT", "/api/issue-deadlines", {"4": 2, "3": 10, "2": 90, "1": 180})

    def test_other_branches_and_partial_scans_fix_nothing(self):
        one, two = ("R1", "a.py", 1, "one"), ("R2", "b.py", 2, "two")
        self.scan(sarif(one, two))
        self.scan(sarif(), branch="fix/login")
        self.assertEqual(len(self.issues()), 2)
        self.scan(sarif(one, done=False))
        self.assertIn("did not finish", next(i for i in self.issues() if i["path"] == "b.py")["note"])
        self.scan(sarif(one, version="2"))  # a changed version proves nothing by itself
        self.assertIn("new version", next(i for i in self.issues() if i["path"] == "b.py")["note"])
        self.scan(sarif(one, tool="Other"))
        self.assertEqual(len(self.issues()), 3)
        self.scan(sarif(one, ("R3", "c.py", 3, "three"), version="2"))
        self.assertEqual({i["path"] for i in self.issues("fixed")}, {"b.py"})
        self.scan(sarif(one, two, version="2"))
        back = next(i for i in self.issues() if i["path"] == "b.py")
        self.assertEqual((back["fixed_at"], len(self.issues("fixed"))), (None, 1))

    def test_a_renamed_file_keeps_its_issue(self):
        self.scan(sarif(("R1", "old/a.py", 1, "one")))
        first = self.issues()[0]["id"]
        self.scan(sarif(("R1", "new/a.py", 7, "one")))
        self.assertEqual([(i["id"], i["path"], i["line"]) for i in self.issues("all")], [(first, "new/a.py", 7)])

    def test_the_main_branch(self):
        self.scan(sarif(("R1", "a", 1, "x")), branch="develop")
        self.assertEqual(len(self.issues()), 1)
        self.scan(sarif(("R1", "a", 1, "x"), ("R2", "b", 1, "y")), branch="main")
        self.assertEqual(len(self.issues()), 2)
        self.scan(sarif(), branch="develop")
        self.assertEqual(len(self.issues()), 2)
        self.call(self.dev, "PUT", "/api/issue-branch", {"repo": "o/r", "branch": "develop"})
        self.scan(sarif(("R9", "a", 1, "z")), branch="develop")
        self.assertEqual({i["rule"] for i in self.issues()}, {"Tool:R9"})
        self.assertEqual(
            self.call(self.dev, "GET", "/api/issue-branches"),
            [
                {
                    "team": self.red,
                    "team_name": "Red",
                    "repo": "o/r",
                    "branch": "develop",
                    "chosen": True,
                    "branches": ["develop", "main"],
                }
            ],
        )
        self.assertEqual(self.call(self.other, "GET", "/api/issue-branches"), [])

    def test_an_issue_becomes_a_ticket(self):
        self.scan(TRIVY)
        project = self.call(self.lead, "POST", "/api/projects", {"name": "P"})["id"]
        issue = self.issues()[0]
        made = self.call(self.dev, "POST", f"/api/issues/{issue['id']}/task", {"project": project})
        shown = self.call(self.dev, "GET", f"/api/issues/{issue['id']}")
        self.assertEqual((shown["task"]["id"], shown["task"]["title"][:4]), (made["id"], "Fix:"))
        theirs = self.call(self.other, "POST", "/api/projects", {"name": "Q"})["id"]
        with self.assertRaises(NotFound):
            self.call(self.dev, "POST", f"/api/issues/{issue['id']}/task", {"project": theirs})
        self.assertEqual(self.issues(who=self.other), [])

    def test_a_signed_result(self):
        before, after = self.scan(sarif(("R1", "a", 1, "x"))), self.scan(sarif(), branch="fix")
        proof = self.call(self.dev, "POST", "/api/proofs", {"before": before, "after": after})["id"]
        shown = self.call(self.sec, "GET", f"/api/proofs/{proof}")
        self.assertEqual((shown["valid"], shown["totals"]["fixed"], shown["by"]), (True, 1, "Ben Cole"))
        with access.acting_as(self.dev), self.app.db.write() as db:
            db.execute(
                "UPDATE proofs SET content=? WHERE id=?",
                (
                    json.dumps(
                        {**json.loads(db.execute("SELECT content FROM proofs").fetchone()["content"]), "by": "Someone"}
                    ),
                    proof,
                ),
            )
        self.assertFalse(self.call(self.sec, "GET", f"/api/proofs/{proof}")["valid"])


class ExceptionTests(Base):
    def setUp(self):
        super().setUp()
        self.scan(TRIVY)
        self.issue = self.issues()[0]["id"]

    def ask(self, who=None, until=SOON, reason="We block it at the gateway"):
        return self.call(
            who or self.dev, "POST", f"/api/issues/{self.issue}/exceptions", {"reason": reason, "until": until}
        )["id"]

    def state(self):
        return self.call(self.dev, "GET", f"/api/issues/{self.issue}")["state"]

    def test_nobody_approves_their_own(self):
        wish = self.ask(self.sec)
        with self.assertRaisesRegex(AppError, "Someone else"):
            self.call(self.sec, "POST", f"/api/exceptions/{wish}/decide", {"yes": True})
        with self.assertRaises(Forbidden):
            self.call(self.dev, "POST", f"/api/exceptions/{wish}/decide", {"yes": True})
        second = self.person("Tom", ("appsec_lead", self.red))
        self.call(second, "POST", f"/api/exceptions/{wish}/decide", {"yes": True, "note": "Fine until then"})
        self.assertEqual(self.state(), "accepted")
        with self.assertRaises(Conflict):
            self.call(second, "POST", f"/api/exceptions/{wish}/decide", {"yes": False})

    def test_an_ended_exception_opens_the_issue_again(self):
        self.call(self.sec, "POST", f"/api/exceptions/{self.ask()}/decide", {"yes": True})
        end = datetime.date.fromisoformat(SOON)
        with access.acting_as(access.SYSTEM):
            check = self.app.issues.check
            self.assertEqual(
                [
                    check(end - datetime.timedelta(days=9)),
                    check(end - datetime.timedelta(days=7)),
                    check(end - datetime.timedelta(days=6)),
                    check(end),
                ],
                [
                    {"ended": 0, "reminded": 0},
                    {"ended": 0, "reminded": 1},
                    {"ended": 0, "reminded": 0},
                    {"ended": 1, "reminded": 0},
                ],
            )
        self.assertEqual(self.state(), "open")
        self.assertEqual(
            [n["kind"] for n in self.call(self.dev, "GET", "/api/notifications")["items"]], ["decided"] * 3
        )
        self.scan({**TRIVY, "Results": TRIVY["Results"][::-1]})
        self.assertEqual(self.state(), "open")

    def test_limits(self):
        far = (datetime.date.today() + datetime.timedelta(days=400)).isoformat()
        for more in ({"until": far}, {"until": "2020-01-01"}, {"until": "x"}, {"reason": " "}):
            with self.subTest(more), self.assertRaises(AppError):
                self.ask(**more)
        wish = self.ask()
        with self.assertRaises(Conflict):
            self.ask()
        self.call(self.dev, "POST", f"/api/exceptions/{wish}/end")
        self.assertEqual(self.state(), "open")
        with self.assertRaises(NotFound):
            self.call(
                self.person("Zed", ("appsec_lead", self.blue)), "POST", f"/api/exceptions/{wish}/decide", {"yes": True}
            )


def plan(*changes, **more):
    return json.dumps(
        {
            "format_version": "1.2",
            "timestamp": datetime.datetime.now(datetime.UTC).isoformat().replace("+00:00", "Z"),
            "resource_changes": [
                {"address": a, "type": a.split(".")[0], "change": {"actions": actions, "after": after}}
                for a, actions, after in changes
            ],
            **more,
        }
    )


class ChangeTests(Base):
    def ask(self, commit=A, who=None, kind="infrastructure", text=None, **more):
        return self.call(
            who or self.dev,
            "POST",
            "/api/changes",
            {
                "kind": kind,
                "repo": "o/r",
                "commit": commit,
                "title": "New network",
                "text": plan() if text is None else text,
                **more,
            },
        )["id"]

    def decide(self, change, who=None, yes=True, note=""):
        self.call(who or self.lead, "POST", f"/api/changes/{change}/decide", {"yes": yes, "note": note})

    def get(self, change):
        return self.call(self.dev, "GET", f"/api/changes/{change}")

    def test_policies(self):
        cases = [
            (("aws_security_group.a", ["create"], {"ingress": [{"cidr_blocks": ["0.0.0.0/0"]}]}), "every address"),
            (("aws_security_group_rule.e", ["create"], {"type": "egress", "cidr_blocks": ["0.0.0.0/0"]}), None),
            (("azurerm_storage_account.s", ["update"], {"public_network_access_enabled": True}), "internet"),
            (("aws_db_instance.d", ["delete", "create"], {}), "replaces"),
            (("aws_db_instance.d", ["delete"], None), "deletes"),
            (("aws_db_instance.d", ["create"], {"storage_encrypted": False, "password": "TOPSECRET"}), "encryption"),
            (("azurerm_role_assignment.r", ["create"], {"role_definition_name": "Owner"}), "role Owner"),
            (("aws_s3_bucket.b", ["create"], {"acl": "public-read"}), "bucket public"),
            (("aws_s3_bucket.b", ["create"], {"acl": "private"}), None),
            (("aws_iam_policy.p", ["create"], {"policy": '{"Statement":[{"Action": "*"}]}'}), "every action"),
            (("aws_instance.i", ["no-op"], {"public_network_access_enabled": True}), None),
        ]
        for change, words in cases:
            with self.subTest(change[0]):
                found = reviews.read_plan(plan(change))
                text = " ".join(f["text"] for f in found["findings"])
                self.assertIn(words, text) if words else self.assertEqual(text, "")
                self.assertNotIn("TOPSECRET", json.dumps(found))

    def test_bicep(self):
        base = "/subscriptions/x/resourceGroups/g/providers/"
        found = reviews.read_plan(
            json.dumps(
                {
                    "status": "Succeeded",
                    "changes": [
                        {
                            "resourceId": base + "Microsoft.Storage/storageAccounts/shop",
                            "changeType": "Modify",
                            "after": {
                                "properties": {"publicNetworkAccess": "Enabled", "supportsHttpsTrafficOnly": False}
                            },
                            "delta": [{"path": "properties.x", "propertyChangeType": "Delete"}],
                        },
                        {"resourceId": base + "Microsoft.Sql/servers/s/databases/d", "changeType": "Delete"},
                        {"resourceId": base + "Microsoft.Web/sites/w", "changeType": "NoChange"},
                        {"resourceId": base + "Microsoft.Web/sites/u", "changeType": "Unsupported"},
                    ],
                }
            )
        )
        self.assertEqual(
            [(i["item"], i["type"], i["actions"]) for i in found["items"]],
            [
                ("shop", "Microsoft.Storage/storageAccounts", ["update"]),
                ("s/d", "Microsoft.Sql/servers/databases", ["delete"]),
                ("u", "Microsoft.Web/sites", ["unknown"]),
            ],
        )
        text = " ".join(f["text"] for f in found["findings"])
        for words in (
            "internet",
            "encryption",
            "removes the setting",
            "deletes something that keeps data",
            "could not say",
        ):
            self.assertIn(words, text)

    def test_wrong_plans(self):
        for text in ("", "{}", "[]", '{"resource_changes":[{}]}', plan(errored=True), plan(complete=False)):
            with self.subTest(text[:40]), self.assertRaises(AppError):
                reviews.read_plan(text)

    def test_a_new_commit_ends_an_approval(self):
        first = self.ask()
        self.decide(first)
        self.assertEqual(self.get(first)["state"], "approved")
        second = self.ask(B)
        self.assertEqual((self.get(first)["state"], self.get(second)["state"]), ("replaced", "asked"))
        with self.assertRaisesRegex(Conflict, "newer commit"):
            self.decide(first)
        third = self.ask(B, branch="other")
        self.assertEqual(self.get(second)["state"], "asked")
        self.decide(third, yes=False)

    def test_an_old_plan(self):
        change = self.ask(text=plan(timestamp="2026-01-01T00:00:00Z"))
        self.assertTrue(self.get(change)["old"])
        with self.assertRaisesRegex(Conflict, "more than a day old"):
            self.decide(change)
        self.decide(change, yes=False)

    def test_who_decides(self):
        self.call(
            self.lead, "POST", "/api/applications", {"name": "Shop", "repositories": "o/r", "reviewers": ["Omar"]}
        )
        change = self.ask(who=self.lead, text=plan(("aws_db_instance.d", ["delete"], None)))
        with self.assertRaisesRegex(AppError, "Someone else"):
            self.decide(change)
        with self.assertRaisesRegex(AppError, "Omar"):
            self.decide(change, self.sec)
        with self.assertRaises(Forbidden):
            self.decide(change, self.dev)
        with self.assertRaisesRegex(AppError, "Say why"):
            self.decide(change, self.ops)
        self.decide(change, self.ops, note="It is empty")
        self.assertEqual(self.get(change)["decided_name"], "Omar")
        with self.assertRaises(NotFound):
            self.call(self.other, "GET", f"/api/changes/{change}")

    def test_pipeline_and_access_changes(self):
        change = self.ask(
            kind="pipeline", text="on: pull_request_target\njobs:\n  a:\n    steps:\n      - uses: some/action@main\n"
        )
        self.assertTrue(self.get(change)["findings"])
        for more in ({"kind": "access"}, {"kind": "x"}, {"commit": "abc"}):
            with self.assertRaises(AppError):
                self.ask(**more)


JUNIT = """<testsuites><testsuite name="s"><testcase classname="pay.Login" name="test_PAY_1_works"/><testcase classname="pay" name="PAY-2 breaks"><failure message="no">x</failure></testcase>
<testcase name="other"><skipped/></testcase><testcase name="x"><properties><property name="ticket" value="PAY-3"/></properties></testcase></testsuite></testsuites>"""


class QualityTests(Base):
    def setUp(self):
        super().setUp()
        self.project = self.call(self.lead, "POST", "/api/projects", {"name": "Payments", "code": "PAY"})["id"]
        for n in range(4):
            self.call(self.lead, "POST", f"/api/projects/{self.project}/tasks", {"title": f"T{n + 1}", "type": "story"})

    def add(self, text=JUNIT, commit=A, **more):
        return self.call(
            self.dev, "POST", "/api/tests", {"repo": "o/r", "commit": commit, "branch": "main", "text": text, **more}
        )

    def test_coverage(self):
        made = self.add()
        self.assertEqual(
            {k: made[k] for k in ("passed", "failed", "skipped", "tickets")},
            {"passed": 2, "failed": 1, "skipped": 1, "tickets": 3},
        )
        read = lambda: [t["state"] for t in self.call(self.dev, "GET", f"/api/projects/{self.project}/tests")["items"]]
        self.assertEqual(read(), ["passed", "failed", "passed", "untested"])
        self.add(JUNIT.replace('<failure message="no">x</failure>', ""), B)
        self.assertEqual(read(), ["passed", "passed", "passed", "untested"])
        self.assertEqual(self.call(self.dev, "GET", f"/api/tests/{made['id']}")["cases"][0]["message"], "no")
        with self.assertRaises(NotFound):
            self.call(self.other, "GET", f"/api/tests/{made['id']}")

    def test_dangerous_and_wrong_files(self):
        for text in (
            "",
            "<a>",
            "<a/>",
            "{}",
            '<!DOCTYPE x [<!ENTITY a "b">]><t><testcase name="&a;"/></t>',
            '<!DOCTYPE x SYSTEM "file:///etc/passwd"><t><testcase name="a"/></t>',
        ):
            with self.subTest(text), self.assertRaises(AppError):
                self.add(text)

    def test_testrail_and_azure(self):
        def reply(r):
            if "get_tests" in r["path"]:
                return 200, {
                    "tests": [
                        {"id": 1, "title": "Sign in", "status_id": 1, "refs": "PAY-1"},
                        {"id": 2, "title": "Pay", "status_id": 5, "refs": None},
                        {"id": 3, "title": "Later", "status_id": 3},
                    ]
                }
            return 200, {
                "value": [
                    {"id": 7, "testCase": {"name": "PAY-2 refund"}, "outcome": "Failed", "automatedTestName": "a.b"}
                ]
            }

        self.online(reply)
        rail = self.call(
            self.lead,
            "POST",
            "/api/connections",
            {
                "connector": "testrail",
                "fields": {"url": "https://acme.testrail.io", "email": "a@example.com", "token": "t"},
            },
        )["id"]
        azure = self.call(
            self.lead,
            "POST",
            "/api/connections",
            {"connector": "azure-devops", "fields": {"organization": "acme", "token": "t"}},
        )["id"]
        made = self.call(self.dev, "POST", "/api/tests/from-service", {"connection": rail, "run": "5", "repo": "o/r"})
        self.assertEqual((made["passed"], made["failed"], made["skipped"], made["tickets"]), (1, 1, 1, 1))
        self.assertEqual(
            self.call(
                self.dev, "POST", "/api/tests/from-service", {"connection": azure, "project": "Shop", "run": "9"}
            )["failed"],
            1,
        )
        kept = self.app.db.rows("SELECT repo,branch,name FROM test_runs ORDER BY created")
        self.assertEqual([r["repo"] for r in kept][0], "o/r")
        self.assertNotEqual(kept[1]["repo"], "")  # without a repository it stands under the name of the connection


class ReleaseCase(Base):
    def setUp(self):
        super().setUp()
        self.test, self.live = self.place("Test", 0, 0), self.place("Production", 1, 1, needs_tests=True)

    def place(self, name, position, approvals, **more):
        return self.call(
            self.ops,
            "POST",
            "/api/environments",
            {"name": name, "repo": "o/r", "position": position, "approvals": approvals, **more},
        )["id"]

    def ask(self, where, commit=A, who=None, **more):
        return self.call(
            who or self.dev, "POST", "/api/releases", {"environment": where, "version": "1.0", "commit": commit, **more}
        )

    def do(self, who, release, what, **body):
        return self.call(who, "POST", f"/api/releases/{release}/{what}", body)

    def ship(self, where, commit=A):
        release = self.ask(where, commit)["id"]
        if where == self.live:
            self.do(self.lead, release, "decide", yes=True)
        self.do(self.ops, release, "start")
        self.do(self.ops, release, "finish", result="done")
        return release

    def good(self, commit=A):
        self.call(
            self.dev, "POST", "/api/tests", {"repo": "o/r", "commit": commit, "text": "<t><testcase name='a'/></t>"}
        )

    def shown(self, release):
        return next(r for r in self.call(self.dev, "GET", "/api/releases")["releases"] if r["id"] == release)


class ReleaseTests(ReleaseCase):
    def test_only_an_approved_commit_is_released(self):
        self.good()
        self.ship(self.test)
        release = self.ask(self.live)
        self.assertEqual(release["problems"], [])
        for who in (self.ops,):
            with self.assertRaisesRegex(Conflict, "approved"):
                self.do(who, release["id"], "start")
        with self.assertRaises(Forbidden):
            self.do(self.ops, release["id"], "decide", yes=True)
        self.do(self.lead, release["id"], "decide", yes=True)
        self.call(
            self.dev,
            "POST",
            "/api/changes",
            {"kind": "access", "repo": "o/r", "commit": A, "title": "Late", "note": "x"},
        )
        with self.assertRaisesRegex(Conflict, "waiting for review"):
            self.do(self.ops, release["id"], "start")
        with self.assertRaises(Conflict):
            self.ask(self.live, B)

    def test_the_result_is_kept_as_it_was_reported(self):
        self.call(self.lead, "POST", "/api/projects", {"name": "Payments", "code": "PAY"})
        project = self.call(self.lead, "GET", "/api/projects")[0]["id"]
        task = self.call(self.lead, "POST", f"/api/projects/{project}/tasks", {"title": "Faster payments"})["id"]
        for result in ("done", "failed", "stopped"):
            release = self.ask(self.test, version=f"PAY-1 {result}")["id"]
            self.do(self.ops, release, "start")
            self.do(self.ops, release, "finish", result=result)
            self.assertEqual(self.shown(release)["state"], result)
        links = self.call(self.dev, "GET", f"/api/tasks/{task}")["links"]
        self.assertEqual(
            {w["label"].split()[1]: w["status"] for w in links if w["kind"] == "deployment"},
            {r: r for r in ("done", "failed", "stopped")},
        )

    def test_a_module_can_hold_back_a_release(self):
        class Quiet(Check):
            id, title, open, asked = "quiet", "Needs a quiet hour", False, []

            def problems(self, db, release, required):
                return ["It is not quiet."] if required and not self.open else []

            def refresh(self, release):
                self.asked.append(release)

            def links(self, where, teams):
                return {release: [{"label": "Clock", "url": "https://clock.example", "note": "loud"}]}

        quiet = self.app.releases.checks["quiet"] = Quiet()
        with self.assertRaisesRegex(NotFound, "not part of this copy"):
            self.call(
                self.ops,
                "PUT",
                f"/api/environments/{self.test}",
                {"name": "Test", "repo": "o/r", "checks": ["nothing"]},
            )
        release = self.ask(self.test)["id"]  # nobody requires it yet
        self.call(
            self.ops, "PUT", f"/api/environments/{self.test}", {"name": "Test", "repo": "o/r", "checks": ["quiet"]}
        )
        with self.assertRaisesRegex(Conflict, "It is not quiet"):
            self.do(self.ops, release, "start")
        page = self.call(self.dev, "GET", "/api/releases")
        self.assertIn({"id": "quiet", "title": "Needs a quiet hour"}, page["checks"])
        self.assertEqual(
            [
                page["releases"][0]["links"][0]["label"],
                [p["checks"] for p in page["environments"] if p["id"] == self.test],
            ],
            ["Clock", [["quiet"]]],
        )
        quiet.open = True
        self.do(self.ops, release, "start")
        self.assertEqual(quiet.asked, [release, release])

    def test_a_missing_check_never_opens_the_gate(self):
        with patch.dict(self.app.releases.checks, {"quiet": Check()}):
            self.call(
                self.ops, "PUT", f"/api/environments/{self.test}", {"name": "Test", "repo": "o/r", "checks": ["quiet"]}
            )
        release = self.ask(self.test)
        self.assertIn("requires the check quiet", release["problems"][0])
        with self.assertRaisesRegex(Conflict, "requires the check quiet"):
            self.do(self.ops, release["id"], "start")
        self.call(
            self.ops, "PUT", f"/api/environments/{self.test}", {"name": "Test two", "repo": "o/r", "checks": ["quiet"]}
        )  # other changes stay possible
        with self.assertRaisesRegex(Conflict, "requires the check quiet"):
            self.do(self.ops, release["id"], "start")
        self.call(
            self.ops, "PUT", f"/api/environments/{self.test}", {"name": "Test", "repo": "o/r", "checks": []}
        )  # fewer checks, so a second person agrees
        with self.assertRaisesRegex(Conflict, "requires the check quiet"):
            self.do(self.ops, release["id"], "start")
        self.call(
            self.lead,
            "POST",
            f"/api/second/{self.call(self.lead, 'GET', '/api/second')[0]['id']}/decide",
            {"yes": True},
        )
        self.do(self.ops, release["id"], "start")

    def test_the_box_of_older_versions_still_counts(self):
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("UPDATE environments SET needs_change=1 WHERE id=?", (self.test,))
        with patch.dict(self.app.releases.checks, clear=True):
            self.assertIn("requires the check servicenow", self.ask(self.test)["problems"][0])
            self.call(
                self.ops, "PUT", f"/api/environments/{self.test}", {"name": "Test", "repo": "o/r", "needs_change": True}
            )
        with access.acting_as(access.SYSTEM):
            row = self.app.db.one("SELECT checks,needs_change FROM environments WHERE id=?", self.test)
        self.assertEqual(
            (row["checks"], row["needs_change"]), ('["servicenow"]', 1)
        )  # an older version that still runs sees it too

    def test_everything_that_stands_in_the_way(self):
        problems = self.ask(self.live, B)["problems"]
        self.assertEqual(
            problems, ["There are no test results for this commit.", "This commit was not released to Test yet."]
        )
        self.call(self.dev, "POST", "/api/tests", {"repo": "o/r", "commit": A, "text": JUNIT})
        self.call(self.ops, "POST", f"/api/environments/{self.test}/lock", {"reason": "Being repaired"})
        now = datetime.datetime.now(datetime.UTC)
        freeze = self.call(
            self.ops,
            "POST",
            "/api/freezes",
            {
                "name": "Year end",
                "starts": (now - datetime.timedelta(hours=1)).isoformat(),
                "ends": (now + datetime.timedelta(hours=1)).isoformat(),
            },
        )["id"]
        release = self.ask(self.test)
        self.assertEqual(release["problems"], ["Test is locked by Omar: Being repaired", "Freeze: Year end."])
        with self.assertRaisesRegex(Conflict, "Year end"):
            self.do(self.ops, release["id"], "start")
        self.call(self.ops, "DELETE", f"/api/freezes/{freeze}")
        self.call(self.ops, "POST", f"/api/environments/{self.test}/lock", {})
        self.do(self.ops, release["id"], "start")
        with access.acting_as(self.dev), self.app.db.read() as db:
            self.assertEqual(self.app.quality.missing(db, self.red, "o/r", A), ["Tests: 1 tests failed."])

    def test_the_emergency_path_stays_visible(self):
        self.call(self.ops, "POST", f"/api/environments/{self.live}/lock", {"reason": "Audit"})
        with self.assertRaises(AppError):
            self.ask(self.live, who=self.lead, emergency=True, reason="now")
        release = self.ask(self.live, who=self.lead, emergency=True, reason="Customers cannot pay")["id"]
        with self.assertRaises(Conflict):
            self.do(self.lead, release, "start")
        second = self.person("Lea", ("app_lead", self.red))
        self.do(second, release, "decide", yes=True)
        self.do(self.lead, release, "start")
        self.do(self.lead, release, "finish", result="done")
        shown = self.shown(release)
        self.assertEqual((shown["emergency"], shown["needs_review"], len(shown["problems"])), (True, True, 3))
        with self.assertRaisesRegex(AppError, "Someone else"):
            self.do(self.lead, release, "review", text="It was all fine")
        self.assertIn("releases", [c["id"] for c in self.call(second, "GET", "/api/home")["cards"] if c["count"]])
        self.do(second, release, "review", text="A payment key had expired")
        self.assertEqual(
            (
                self.shown(release)["needs_review"],
                self.shown(release)["emergency"],
                self.shown(release)["reviewed_name"],
            ),
            (False, True, "Lea"),
        )

    def test_the_pipeline_starts_only_with_the_approved_commit(self):
        head = {"sha": A}

        def reply(r):
            if r["path"].endswith("/dispatches"):
                return 204, b""
            return 200, {"sha": head["sha"], "commit": {"tree": {"sha": "t"}}}

        net = self.online(reply)
        made = self.call(self.lead, "POST", "/api/connections", {"connector": "github", "fields": {"token": "t"}})
        connection = made["id"]
        if "waits" in made:  # a connection that may start something needs a second person
            self.call(self.sec, "POST", f"/api/second/{made['waits']}/decide", {"yes": True})
        self.call(
            self.ops,
            "PUT",
            f"/api/environments/{self.test}",
            {"name": "Test", "repo": "o/r", "connection": connection, "workflow": 5},
        )
        release = self.ask(self.test)["id"]
        ticket = self.do(self.ops, release, "start")
        self.assertIn(A, json.dumps(ticket["details"]))
        head["sha"] = B
        with self.assertRaisesRegex(Conflict, "newer commit"):
            self.call(self.ops, "POST", f"/api/approvals/{ticket['id']}/confirm")
        self.assertFalse([r for r in net.requests if r["method"] == "POST"])
        head["sha"] = A
        self.call(self.ops, "POST", f"/api/approvals/{self.do(self.ops, release, 'start')['id']}/confirm")
        self.assertEqual(
            [r["path"] for r in net.requests if r["method"] == "POST"], ["/repos/o/r/actions/workflows/5/dispatches"]
        )
        self.assertEqual(self.shown(release)["state"], "running")


class HomeTests(Base):
    def cards(self, who):
        return {c["id"]: c for c in self.call(who, "GET", "/api/home")["cards"]}

    def test_what_a_card_says(self):
        yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        project = self.call(self.lead, "POST", "/api/projects", {"name": "Payments"})["id"]
        for title, due in (("Late one", yesterday), ("Later one", "2099-01-01"), ("No date", None)):
            self.call(
                self.lead,
                "POST",
                f"/api/projects/{project}/tasks",
                {"title": title, "due": due, "owner": self.dev.name},
            )
        self.assertEqual(
            {i["text"].split(" ", 1)[1]: i["late"] for i in self.cards(self.dev)["mine"]["items"]},
            {"Late one": True, "Later one": False, "No date": False},
        )
        self.scan(TRIVY)
        with self.app.db.write() as db:
            db.execute("UPDATE issues SET due=? WHERE severity=4", (yesterday,))
        with self.app.db.read() as db:
            late = {r["id"] for r in db.execute("SELECT id FROM issues WHERE severity=4").fetchall()}
        self.assertEqual({i["id"] for i in self.issues() if i["late"]}, late)
        self.assertEqual({i["severity"]: i["late"] for i in self.cards(self.sec)["issues"]["items"]}.get(4), True)
        place = self.call(self.ops, "POST", "/api/environments", {"name": "Test", "repo": "o/calm"})["id"]
        release = self.call(self.dev, "POST", "/api/releases", {"environment": place, "version": "1.0", "commit": A})[
            "id"
        ]
        self.assertNotIn("ready", self.cards(self.sec))
        self.assertEqual(self.cards(self.ops)["ready"]["items"][0]["note"], "Approved, start it")
        self.call(self.ops, "POST", f"/api/releases/{release}/start")
        self.assertEqual(self.cards(self.ops)["ready"]["items"][0]["note"], "Running")
        counts = [c["count"] == 0 for c in self.call(self.ops, "GET", "/api/home")["cards"]]
        self.assertEqual(counts, sorted(counts))  # empty cards come last

    def test_each_role_has_a_first_page(self):
        self.scan(TRIVY)
        wanted = {
            "developer": "mine",
            "qa": "failing",
            "devops": "changes",
            "tech_lead": "releases",
            "app_lead": "sprints",
            "scrum_master": "sprints",
            "manager": "totals",
            "champion": "issues",
            "appsec_lead": "exceptions",
            "cloud_reviewer": "changes",
            "platform_admin": None,
        }
        for role, card in wanted.items():
            page = self.call(self.person(f"Person {role}", (role, self.red)), "GET", "/api/home")
            with self.subTest(role):
                self.assertTrue(card is None or card in [c["id"] for c in page["cards"]])
        self.assertEqual(
            sum(c["count"] for c in self.call(self.other, "GET", "/api/home")["cards"] if c["id"] != "totals"), 0
        )

    def test_a_manager_sees_numbers_only(self):
        self.scan(TRIVY)
        page = json.dumps(self.call(self.person("Mia", ("manager", self.red)), "GET", "/api/home"))
        self.assertIn("3 open security issues", page)
        for word in ("flask", "o/r", "Blue"):
            self.assertNotIn(word, page)


del PeopleCase
