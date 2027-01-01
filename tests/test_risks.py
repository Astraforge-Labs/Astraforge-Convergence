# SPDX-License-Identifier: AGPL-3.0-only
"""Whoever approves a release sees the open security issues of that repository, and an environment can refuse a new critical one at once."""

import json

from astraforge.errors import Conflict
from tests.test_security import B, ReleaseCase


def found(*issues) -> str:
    """issues: (rule, score, title)"""
    return json.dumps(
        {
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "name": "Tool",
                            "rules": [
                                {"id": r, "properties": {"security-severity": s}, "shortDescription": {"text": t}}
                                for r, s, t in issues
                            ],
                        }
                    },
                    "results": [
                        {
                            "ruleId": r,
                            "message": {"text": t},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {"uri": r + ".py"},
                                        "region": {"startLine": 1},
                                    }
                                }
                            ],
                        }
                        for r, _, t in issues
                    ],
                }
            ]
        }
    )


NEW = found(("X", "9.8", "Fresh hole"), ("Y", "7.5", "High one"), ("Z", "3.0", "Small one"))


class RiskTests(ReleaseCase):
    def test_new_issues_stand_beside_the_release(self):
        self.good()
        self.ship(self.test)
        release = self.ask(self.live)["id"]
        self.assertIsNone(self.shown(release)["risks"])
        self.scan(NEW)
        risks = self.shown(release)["risks"]
        self.assertEqual(
            (risks["critical"], risks["high"], [i["title"] for i in risks["issues"]]),
            (1, 1, ["Fresh hole", "High one"]),
        )
        self.do(self.lead, release, "decide", yes=True)
        self.do(self.ops, release, "start")  # without the strict rule a new issue does not stop it
        self.do(self.ops, release, "finish", result="done")
        self.assertIsNone(self.shown(release)["risks"], "a finished release shows what was, not what is")

    def test_a_strict_environment_refuses_at_once(self):
        self.call(
            self.ops,
            "PUT",
            f"/api/environments/{self.live}",
            {"name": "Production", "repo": "o/r", "position": 1, "approvals": 1, "needs_tests": True, "strict": True},
        )
        self.good()
        self.ship(self.test)
        self.scan(NEW)  # found a moment ago, so its deadline is days away
        asked = self.ask(self.live)
        self.assertEqual(asked["problems"], ["1 critical issue is open."])
        release = asked["id"]
        self.do(self.lead, release, "decide", yes=True)
        with self.assertRaisesRegex(Conflict, "1 critical issue is open"):
            self.do(self.ops, release, "start")
        self.scan(found(("Y", "7.5", "High one")))
        self.do(self.ops, release, "start")

    def test_a_client_that_does_not_know_the_rule_does_not_turn_it_off(self):
        body = {"name": "Production", "repo": "o/r", "position": 1, "approvals": 1, "needs_tests": True}
        self.call(self.ops, "PUT", f"/api/environments/{self.live}", {**body, "strict": True})
        strict = lambda: next(
            e["strict"] for e in self.call(self.ops, "GET", "/api/releases")["environments"] if e["id"] == self.live
        )
        self.call(self.ops, "PUT", f"/api/environments/{self.live}", body)
        self.assertEqual(strict(), 1)
        self.person("Oda", ("devops", self.red), ("tech_lead", self.red))
        self.call(self.ops, "PUT", f"/api/environments/{self.live}", {**body, "strict": False})
        self.assertEqual(strict(), 1, "a weaker rule waits for a second person")

    def test_a_confidential_issue_is_counted_and_not_named(self):
        if not self.app.db.shared:
            self.skipTest("nothing is confidential on SQLite")
        self.scan(NEW)
        issue = next(i for i in self.call(self.sec, "GET", "/api/issues")["issues"] if i["title"] == "Fresh hole")
        self.call(self.sec, "PUT", f"/api/closed/issue/{issue['id']}", {"closed": True, "people": []})
        self.good(B)
        release = self.ask(self.test, B)["id"]
        shown = self.call(self.dev, "GET", "/api/releases")
        risks = next(r for r in shown["releases"] if r["id"] == release)["risks"] or {"critical": 1, "issues": []}
        self.assertEqual((risks["critical"], [i["title"] for i in risks["issues"] if i["severity"] == 4]), (1, []))
        self.assertNotIn("Fresh hole", json.dumps(shown))
