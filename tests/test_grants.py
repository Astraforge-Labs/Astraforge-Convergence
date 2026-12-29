# SPDX-License-Identifier: AGPL-3.0-only
"""Signing in to other services instead of using a key, and change requests in ServiceNow. Everything here is simulated."""
import hashlib
import json
import unittest
from importlib.util import find_spec
from urllib.parse import parse_qs, urlsplit

from astraforge import access
from astraforge.errors import AppError, Conflict
from tests.test_people import PeopleCase


@unittest.skipUnless(find_spec("jwt"), "needs the server packages")
class SignInTests(PeopleCase):
    def setUp(self):
        super().setUp()
        self.lead, self.dev = self.person("Asha", ("tech_lead", self.red)), self.person("Ben", ("developer", self.red))
        self.clock, self.asked = 3600, []
        self.net = self.online(self.reply)

    def reply(self, r):
        if r["path"] in ("/oauth/token", "/api/oauth.v2.access"):
            form = r["json"] or {k: v[0] for k, v in parse_qs(r["raw"].decode()).items()}
            self.asked.append(form)
            return 200, {"ok": True, "access_token": f"access-{len(self.asked)}", "refresh_token": f"refresh-{len(self.asked)}", "expires_in": self.clock}
        if r["path"] == "/oauth/token/accessible-resources":
            return 200, [{"id": "cloud-1", "url": "https://acme.atlassian.net", "name": "acme"}]
        return 200, {"issues": [], "accountId": "1", "ok": True, "channels": []}

    def sign_in(self, service="jira", who=None, **more):
        address = self.call(who or self.lead, "POST", "/api/connections/sign-in", {"service": service, "client_id": "c1", "client_secret": "s3cret", **more})["url"]
        query = {k: v[0] for k, v in parse_qs(urlsplit(address).query).items()}
        return query, lambda person=None, **q: self.call(person or who or self.lead, "POST", "/api/connections/sign-in/finish", {"state": query["state"], "code": "abc", **q})["id"]

    def test_the_whole_way(self):
        query, finish = self.sign_in()
        self.assertEqual((query["code_challenge_method"], query["response_type"], "offline_access" in query["scope"]), ("S256", "code", True))
        self.assertNotIn("s3cret", json.dumps(query))
        with self.assertRaises(AppError):
            finish(self.person("Other", ("tech_lead", self.red)))
        with self.assertRaises(AppError):
            self.sign_in()[1](state="wrong")
        connection = finish()
        import base64
        self.assertEqual(base64.urlsafe_b64encode(hashlib.sha256(self.asked[0]["code_verifier"].encode()).digest()).rstrip(b"=").decode(), query["code_challenge"])
        with self.assertRaises(AppError):
            finish()
        self.call(self.dev, "POST", f"/api/connections/{connection}/read", {"operation": "issues", "params": {"jql": "x"}})
        self.assertEqual((self.net.requests[-1]["path"].split("?")[0], self.net.requests[-1]["headers"]["Authorization"]), ("/ex/jira/cloud-1/rest/api/3/search/jql", "Bearer access-1"))

    def test_tokens_refresh_once_under_load(self):
        from concurrent.futures import ThreadPoolExecutor
        self.clock = 30  # it runs out at once
        connection = self.sign_in()[1]()
        self.clock = 3600

        def use(_):
            with access.acting_as(self.dev):
                return self.app.connectors.token(self.app.connectors.get(connection))
        with ThreadPoolExecutor(3 if self.app.db.shared else 8) as pool:
            self.assertEqual(set(pool.map(use, range(24))), {"access-2"})
        self.assertEqual([f["grant_type"] for f in self.asked], ["authorization_code", "refresh_token"])
        self.assertEqual(self.asked[1]["refresh_token"], "refresh-1")

    def test_a_removed_persons_connection_stops(self):
        connection = self.sign_in("slack")[1]()
        read = lambda: self.call(self.dev, "POST", f"/api/connections/{connection}/read", {"operation": "channels"})  # noqa: E731
        read()
        with access.acting_as(access.LOCAL_PERSON):
            self.people.set_status(self.lead.id, "disabled")
        with self.assertRaisesRegex(AppError, "Asha signed in"):
            read()
        second = self.person("Cara", ("tech_lead", self.red))
        self.assertEqual(self.sign_in("slack", second, connection=connection)[1](), connection)
        read()

    def test_a_github_app_belongs_to_the_team(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()).decode()
        if not self.app.db.shared:
            with self.assertRaisesRegex(AppError, "server edition"):
                self.call(self.lead, "POST", "/api/connections/github-app", {"app_id": "5", "key": key})
            return
        made = []

        def reply(r):
            if r["path"] == "/app/installations":
                return 200, [{"id": 76, "account": {"login": "other"}}, {"id": 77, "account": {"login": "acme"}}]
            if r["path"] == "/app/installations/77/access_tokens":
                made.append(r)
                return 201, {"token": "ghs_1"}
            return 200, {"default_branch": "main"} if r["path"] == "/repos/acme/shop" else [{"name": "main"}]
        self.reply = reply
        self.net = self.online(lambda r: reply(r))
        with self.assertRaisesRegex(AppError, "other, acme"):  # it does not guess
            self.call(self.lead, "POST", "/api/connections/github-app", {"app_id": "5", "key": key})
        connection = self.call(self.lead, "POST", "/api/connections/github-app", {"app_id": "5", "key": key, "account": "Acme"})["id"]
        with access.acting_as(access.LOCAL_PERSON):
            self.people.set_status(self.lead.id, "disabled")
        for _ in range(3):
            self.call(self.dev, "POST", "/api/code/branches", {"connection": connection, "repo": "acme/shop"})
        self.assertEqual((len(made), self.net.requests[-1]["headers"]["Authorization"]), (1, "Bearer ghs_1"))
        with self.assertRaises(AppError):
            self.call(self.person("Dan", ("tech_lead", self.red)), "POST", "/api/connections/github-app", {"app_id": "5", "key": "no key"})


class ServiceNowTests(PeopleCase):
    def test_a_release_waits_for_the_approval_there(self):
        lead, dev = self.person("Asha", ("tech_lead", self.red)), self.person("Ben", ("developer", self.red))
        change = {"sys_id": "s1", "number": "CHG0030001", "state": "-4", "approval": "requested", "short_description": "Release"}

        def reply(r):
            if r["method"] == "POST":
                self.assertEqual(r["json"]["short_description"], "Release 1.0 to Live")
                return 201, {"result": change}
            return 200, {"result": [change] if "CHG0030001" in r["path"] else []}
        net = self.online(reply)
        connection = self.call(lead, "POST", "/api/connections", {"connector": "servicenow", "fields": {"instance": "dev1", "user": "u", "password": "p"}})["id"]
        place = self.call(lead, "POST", "/api/environments", {"name": "Live", "repo": "o/r", "needs_change": True})["id"]
        made = self.call(dev, "POST", "/api/releases", {"environment": place, "version": "1.0", "commit": "a" * 40})
        self.assertEqual(made["problems"], ["This environment needs a change request in ServiceNow."])
        ticket = self.call(lead, "POST", f"/api/releases/{made['id']}/outside/prepare", {"connection": connection})
        self.assertFalse([r for r in net.requests if r["method"] == "POST"])
        self.call(lead, "POST", f"/api/approvals/{ticket['id']}/confirm")
        with self.assertRaisesRegex(Conflict, "CHG0030001 is not approved"):
            self.call(lead, "POST", f"/api/releases/{made['id']}/start")
        change["approval"] = "approved"
        self.assertEqual(self.call(lead, "POST", f"/api/releases/{made['id']}/start"), {"state": "running"})
        self.assertEqual(self.call(dev, "GET", "/api/releases")["releases"][0]["outside"][0]["number"], "CHG0030001")
        second = self.call(dev, "POST", "/api/releases", {"environment": place, "version": "1.1", "commit": "b" * 40, "emergency": True, "reason": "It is down now"})["id"]
        for number in ("CHG1", "X", "INC0010001"):
            with self.assertRaises(AppError):
                self.call(dev, "POST", f"/api/releases/{second}/outside", {"connection": connection, "number": number})

    def test_an_emergency_and_a_failed_release_open_an_incident(self):
        lead, dev = self.person("Asha", ("tech_lead", self.red)), self.person("Ben", ("developer", self.red))
        there, sent = {}, []

        def reply(r):
            if r["method"] == "POST":
                sent.append((r["path"].split("?")[0], r["json"]))
                there[f"INC001000{len(sent)}"] = made = {"sys_id": f"s{len(sent)}", "number": f"INC001000{len(sent)}", "state": "1", "approval": "not requested", "short_description": r["json"]["short_description"]}
                return 201, {"result": made}
            return 200, {"result": [i for n, i in there.items() if n in r["path"]]}
        self.online(reply)
        connection = self.call(lead, "POST", "/api/connections", {"connector": "servicenow", "fields": {"instance": "dev1", "user": "u", "password": "p"}})["id"]
        place = self.call(lead, "POST", "/api/environments", {"name": "Test", "repo": "o/r"})["id"]
        ask = lambda **more: self.call(dev, "POST", "/api/releases", {"environment": place, "version": "1.0", "commit": "a" * 40, **more})["id"]  # noqa: E731

        def incident(release):
            ticket = self.call(lead, "POST", f"/api/releases/{release}/outside/prepare", {"connection": connection, "kind": "incident"})
            self.call(lead, "POST", f"/api/approvals/{ticket['id']}/confirm")
        normal, fast = ask(), ask(emergency=True, reason="Nobody can pay")
        with self.assertRaisesRegex(AppError, "emergency or to a failed"):
            incident(normal)
        incident(fast)
        self.assertEqual(sent[0], ("/api/now/table/incident", {"short_description": "Emergency release 1.0 to Test", "description": "Repository o/r\nCommit " + "a" * 40 + "\nNobody can pay", "urgency": "1", "correlation_id": fast}))
        with self.assertRaisesRegex(Conflict, "already"):
            incident(fast)
        for step, body in (("start", {}), ("finish", {"result": "failed"})):
            self.call(lead, "POST", f"/api/releases/{normal}/{step}", body)
        incident(normal)  # also after the end
        self.assertEqual((sent[1][1]["short_description"], sent[1][1]["urgency"]), ("Release 1.0 to Test failed", "2"))
        there["INC0010002"]["state"] = "6"
        self.assertEqual(self.call(dev, "POST", f"/api/releases/{normal}/outside", {"connection": connection, "number": "INC0010002"})["approval"], "resolved")
        with self.assertRaisesRegex(Conflict, "only an incident"):
            self.call(dev, "POST", f"/api/releases/{normal}/outside", {"connection": connection, "number": "CHG0010002"})
        shown = {r["id"]: r["outside"] for r in self.call(dev, "GET", "/api/releases")["releases"]}
        self.assertEqual([(o["number"], o["approval"]) for o in shown[normal] + shown[fast]], [("INC0010002", "resolved"), ("INC0010001", "new")])


del PeopleCase
