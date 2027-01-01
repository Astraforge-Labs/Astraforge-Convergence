# SPDX-License-Identifier: AGPL-3.0-only
"""Change requests and incidents in ServiceNow. Everything here is simulated."""

from tests.modules import need

need("servicenow")

from astraforge.errors import AppError, Conflict
from tests.test_people import PeopleCase


class ServiceNowTests(PeopleCase):
    def test_a_release_waits_for_the_approval_there(self):
        lead, dev = self.person("Asha", ("tech_lead", self.red)), self.person("Ben", ("developer", self.red))
        change = {
            "sys_id": "s1",
            "number": "CHG0030001",
            "state": "-4",
            "approval": "requested",
            "short_description": "Release",
        }

        def reply(r):
            if r["method"] == "POST":
                self.assertEqual(r["json"]["short_description"], "Release 1.0 to Live")
                return 201, {"result": change}
            return 200, {"result": [change] if "CHG0030001" in r["path"] else []}

        net = self.online(reply)
        connection = self.call(
            lead,
            "POST",
            "/api/connections",
            {"connector": "servicenow", "fields": {"instance": "dev1", "user": "u", "password": "p"}},
        )["id"]
        place = self.call(lead, "POST", "/api/environments", {"name": "Live", "repo": "o/r", "checks": ["servicenow"]})[
            "id"
        ]
        made = self.call(dev, "POST", "/api/releases", {"environment": place, "version": "1.0", "commit": "a" * 40})
        self.assertEqual(made["problems"], ["This environment needs a change request in ServiceNow."])
        ticket = self.call(lead, "POST", f"/api/releases/{made['id']}/outside/prepare", {"connection": connection})
        self.assertFalse([r for r in net.requests if r["method"] == "POST"])
        self.call(lead, "POST", f"/api/approvals/{ticket['id']}/confirm")
        with self.assertRaisesRegex(Conflict, "CHG0030001 is not approved"):
            self.call(lead, "POST", f"/api/releases/{made['id']}/start")
        change["approval"] = "approved"
        self.assertEqual(self.call(lead, "POST", f"/api/releases/{made['id']}/start"), {"state": "running"})
        self.assertEqual(self.call(dev, "GET", "/api/releases")["releases"][0]["links"][0]["label"], "CHG0030001")
        second = self.call(
            dev,
            "POST",
            "/api/releases",
            {"environment": place, "version": "1.1", "commit": "b" * 40, "emergency": True, "reason": "It is down now"},
        )["id"]
        for number in ("CHG1", "X", "INC0010001"):
            with self.assertRaises(AppError):
                self.call(dev, "POST", f"/api/releases/{second}/outside", {"connection": connection, "number": number})

    def test_an_emergency_and_a_failed_release_open_an_incident(self):
        lead, dev = self.person("Asha", ("tech_lead", self.red)), self.person("Ben", ("developer", self.red))
        there, sent = {}, []

        def reply(r):
            if r["method"] == "POST":
                sent.append((r["path"].split("?")[0], r["json"]))
                there[f"INC001000{len(sent)}"] = made = {
                    "sys_id": f"s{len(sent)}",
                    "number": f"INC001000{len(sent)}",
                    "state": "1",
                    "approval": "not requested",
                    "short_description": r["json"]["short_description"],
                }
                return 201, {"result": made}
            return 200, {"result": [i for n, i in there.items() if n in r["path"]]}

        self.online(reply)
        connection = self.call(
            lead,
            "POST",
            "/api/connections",
            {"connector": "servicenow", "fields": {"instance": "dev1", "user": "u", "password": "p"}},
        )["id"]
        place = self.call(lead, "POST", "/api/environments", {"name": "Test", "repo": "o/r"})["id"]
        ask = lambda **more: self.call(
            dev, "POST", "/api/releases", {"environment": place, "version": "1.0", "commit": "a" * 40, **more}
        )["id"]

        def incident(release):
            ticket = self.call(
                lead, "POST", f"/api/releases/{release}/outside/prepare", {"connection": connection, "kind": "incident"}
            )
            self.call(lead, "POST", f"/api/approvals/{ticket['id']}/confirm")

        normal, fast = ask(), ask(emergency=True, reason="Nobody can pay")
        with self.assertRaisesRegex(AppError, "emergency or to a failed"):
            incident(normal)
        incident(fast)
        self.assertEqual(
            sent[0],
            (
                "/api/now/table/incident",
                {
                    "short_description": "Emergency release 1.0 to Test",
                    "description": "Repository o/r\nCommit " + "a" * 40 + "\nNobody can pay",
                    "urgency": "1",
                    "correlation_id": fast,
                },
            ),
        )
        with self.assertRaisesRegex(Conflict, "already"):
            incident(fast)
        for step, body in (("start", {}), ("finish", {"result": "failed"})):
            self.call(lead, "POST", f"/api/releases/{normal}/{step}", body)
        incident(normal)  # also after the end
        self.assertEqual((sent[1][1]["short_description"], sent[1][1]["urgency"]), ("Release 1.0 to Test failed", "2"))
        there["INC0010002"]["state"] = "6"
        self.assertEqual(
            self.call(
                dev, "POST", f"/api/releases/{normal}/outside", {"connection": connection, "number": "INC0010002"}
            )["approval"],
            "resolved",
        )
        with self.assertRaisesRegex(Conflict, "only an incident"):
            self.call(
                dev, "POST", f"/api/releases/{normal}/outside", {"connection": connection, "number": "CHG0010002"}
            )
        shown = {r["id"]: r["links"] for r in self.call(dev, "GET", "/api/releases")["releases"]}
        self.assertEqual(
            [(o["label"], o["note"]) for o in shown[normal] + shown[fast]],
            [("INC0010002", "resolved"), ("INC0010001", "new")],
        )

    def test_an_old_approval_is_read_again(self):
        lead, dev = self.person("Asha", ("tech_lead", self.red)), self.person("Ben", ("developer", self.red))
        change = {
            "sys_id": "s1",
            "number": "CHG0030001",
            "state": "-4",
            "approval": "approved",
            "short_description": "Release",
        }
        self.online(lambda r: (200, {"result": [change]}))
        connection = self.call(
            lead,
            "POST",
            "/api/connections",
            {"connector": "servicenow", "fields": {"instance": "dev1", "user": "u", "password": "p"}},
        )["id"]
        place = self.call(lead, "POST", "/api/environments", {"name": "Live", "repo": "o/r"})[
            "id"
        ]  # it is not required, but it was linked
        release = self.call(dev, "POST", "/api/releases", {"environment": place, "version": "1.0", "commit": "a" * 40})[
            "id"
        ]
        self.call(dev, "POST", f"/api/releases/{release}/outside", {"connection": connection, "number": "CHG0030001"})
        change["approval"] = "rejected"
        with self.assertRaisesRegex(Conflict, "CHG0030001 is not approved"):
            self.call(lead, "POST", f"/api/releases/{release}/start")


del PeopleCase
