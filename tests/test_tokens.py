# SPDX-License-Identifier: AGPL-3.0-only
import contextlib
import io
import json
import re
import tempfile
import time
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from astraforge import access, client, modules, server, web
from astraforge.errors import AppError
from astraforge.openapi import describe
from tests.support import AppCase


class ApiFileTests(unittest.TestCase):
    def test_the_published_file_matches_the_routes(self):
        published = json.loads((Path(__file__).parents[1] / "docs/openapi.json").read_text(encoding="utf-8"))
        here = {m.id for m in modules.active()}
        published["paths"] = {
            p: kept
            for p, methods in published["paths"].items()
            if (kept := {k: v for k, v in methods.items() if v.get("x-module") in (None, *here)})
        }
        self.assertEqual(published, json.loads(json.dumps(describe(server.ROUTES))), "run: python -m tests.test_tokens")

    def test_every_path_leads_to_a_route_and_has_its_own_name(self):
        names = []
        for path, methods in describe(server.ROUTES)["paths"].items():
            for method, item in methods.items():
                names.append(item["operationId"])
                real = re.sub(r"{\w+}", "x", path).replace("/api/v1/", "/api/")
                self.assertTrue(
                    any(
                        r.match(method.upper(), real) is not None and list(r.permissions) == item["x-permissions"]
                        for r in server.ROUTES
                    ),
                    path,
                )
        self.assertEqual(len(names), len(set(names)))


@unittest.skipUnless(find_spec("argon2") and find_spec("jwt") and find_spec("waitress"), "needs the server packages")
class TokenTests(AppCase):
    def setUp(self):
        super().setUp()
        from astraforge.teamserver import Settings, TeamGate

        self.app.add_team_services("https://a.example.com")
        self.gate = TeamGate(self.app, Settings("https://a.example.com"))
        self.red, self.blue = (self.app.people.add_team(n, None)["id"] for n in ("Red", "Blue"))
        self.asha = self.app.people.add_person("Asha", "asha@example.com")
        self.app.people.give(self.asha, "tech_lead", self.red)
        self.session = self.app.accounts.session(self.asha)

    def ask(self, method, path, body=None, token=None, cookie=None, **headers):
        raw = json.dumps(body or {}).encode()
        head = {"host": "a.example.com", "content-type": "application/json", "content-length": str(len(raw)), **headers}
        if token:
            head["authorization"] = "Bearer " + token
        if cookie:
            head |= {"cookie": "__Host-astraforge=" + cookie, "origin": "https://a.example.com"}
        reply = web.respond(self.app, self.gate, web.Request(method, path, "", head, lambda n: raw, "c"))
        return reply.status, json.loads(reply.body) if isinstance(reply.body, bytes) else None

    def form(self, path, **fields):
        raw = urlencode(fields).encode()
        reply = web.respond(
            self.app,
            self.gate,
            web.Request(
                "POST", path, "", {"host": "a.example.com", "content-length": str(len(raw))}, lambda n: raw, "c"
            ),
        )
        return reply.status, json.loads(reply.body)

    def make(self, *scopes, days=1):
        status, value = self.ask(
            "POST", "/api/tokens", {"name": "Script", "scopes": list(scopes), "days": days}, cookie=self.session
        )
        self.assertEqual(status, 200, value)
        return value["token"]

    def test_a_token_does_what_its_owner_may_do_within_its_scope(self):
        token = self.make("work.read", "work.manage")
        self.assertEqual(self.ask("POST", "/api/v1/projects", {"name": "P"}, token)[0], 200)
        self.assertEqual([p["name"] for p in self.ask("GET", "/api/v1/projects", token=token)[1]], ["P"])
        self.assertEqual(self.ask("GET", "/api/v1/scans", token=token)[0], 403)  # the owner may, the token may not
        with self.assertRaises(AssertionError):
            self.make("org.manage")

    def test_it_never_has_more_than_its_owner_has_now(self):
        token = self.make("work.read", "scan.read")
        self.app.people.take(self.asha, "tech_lead", self.red)
        self.app.people.give(self.asha, "devops", self.blue)
        self.assertEqual(self.ask("GET", "/api/v1/projects", token=token), (200, []))
        actor = self.app.tokens.who("Bearer " + token)
        self.assertEqual(set(actor.rights), {self.blue})
        for scopes in access.PERMISSIONS:
            owner = self.app.people.actor(self.asha)
            self.assertLessEqual(actor.can(scopes), owner.can(scopes))
        self.app.people.set_status(self.asha, "disabled")
        self.assertEqual(self.ask("GET", "/api/v1/projects", token=token)[0], 401)

    def test_a_token_cannot_make_tokens_approve_changes_or_change_the_account(self):
        token = self.make(*sorted(access.PERMISSIONS.keys() - access.ORGANIZATION - access.DECIDES))
        for right in access.DECIDES:
            self.assertEqual(
                self.ask("POST", "/api/tokens", {"name": "Script", "scopes": [right], "days": 1}, cookie=self.session)[
                    0
                ],
                400,
            )
        with (
            access.acting_as(access.SYSTEM),
            self.app.db.write() as db,
        ):  # one from before this rule has none of them either
            db.execute("UPDATE api_tokens SET scopes=?", (json.dumps(sorted(access.PERMISSIONS)),))
        self.assertFalse(any(self.app.tokens.who("Bearer " + token).can(right) for right in access.DECIDES))
        for path in (
            "/api/v1/releases/x/decide",
            "/api/v1/changes/x/decide",
            "/api/v1/exceptions/x/decide",
            "/api/v1/issues/x/mark",
        ):
            self.assertEqual(self.ask("POST", path, {"yes": True}, token=token)[0], 403)
        for method, path in (
            ("POST", "/api/tokens"),
            ("GET", "/api/tokens"),
            ("POST", "/api/device"),
            ("POST", "/api/account/password"),
            ("POST", "/api/account/sign-out-everywhere"),
            ("GET", "/api/people"),
            ("GET", "/api/clients"),
        ):
            with self.subTest(path):
                self.assertIn(self.ask(method, path, token=token)[0], (401, 403))
        ticket = self.app.approvals.ask("workflow", "Run", {}, self.red)
        self.assertEqual(self.ask("POST", f"/api/approvals/{ticket['id']}/confirm", token=token)[0], 400)

    def test_wrong_ended_and_revoked_tokens(self):
        token = self.make("work.read")
        listed = self.ask("GET", "/api/tokens", cookie=self.session)[1]
        self.assertNotIn(token, json.dumps(listed))
        for wrong in ("x", "afp_wrong", token + "x", token[:-1]):
            self.assertEqual(self.ask("GET", "/api/v1/projects", token=wrong)[0], 401)
        self.assertEqual(
            self.ask("GET", "/api/v1/projects", cookie=self.session, authorization="Bearer x")[0], 401
        )  # the cookie does not help a wrong token
        later = time.time() + 2 * 86400
        with patch("astraforge.tokens.time.time", side_effect=lambda: later):
            self.assertEqual(self.ask("GET", "/api/v1/projects", token=token)[0], 401)
        self.ask("DELETE", f"/api/tokens/{listed[0]['id']}", cookie=self.session)
        self.assertEqual(self.ask("GET", "/api/v1/projects", token=token)[0], 401)
        with access.acting_as(access.SYSTEM):
            self.assertEqual(self.app.db.rows("SELECT * FROM api_tokens"), [])

    def test_only_hashes_are_stored(self):
        token, made = self.make("work.read"), self.app.tokens.add_client("Pipeline", ["scan.run"])
        started = self.form("/oauth/device", client_name="CLI")[1]
        with access.acting_as(access.SYSTEM):
            stored = json.dumps(
                [
                    self.app.db.rows(f"SELECT * FROM {t}")
                    for t in ("api_tokens", "api_clients", "device_codes", "activity")
                ]
            )
        for secret in (
            token,
            made["client_secret"],
            started["device_code"],
            started["user_code"],
            started["user_code"].replace("-", ""),
        ):
            self.assertNotIn(secret, stored)

    def test_a_service_account_has_its_own_roles(self):
        made = self.app.tokens.add_client("Pipeline", ["scan.run", "scan.read"])
        ask = lambda secret: self.form(
            "/oauth/token", grant_type="client_credentials", client_id=made["client_id"], client_secret=secret
        )
        self.assertEqual(ask("wrong"), (401, {"error": "invalid_client"}))
        token = ask(made["client_secret"])[1]["access_token"]
        self.assertEqual(self.ask("GET", "/api/v1/scans", token=token)[0], 403)  # no role yet
        self.app.people.give(made["person"], "champion", self.red)
        self.assertEqual(
            self.ask("POST", "/api/v1/scans/import", {"repo": "o/r", "branch": "main", "text": '{"runs": []}'}, token)[
                0
            ],
            200,
        )
        self.assertEqual(self.ask("GET", "/api/v1/projects", token=token)[0], 403)  # the role may, the scope may not
        self.app.tokens.remove_client(made["client_id"])
        self.assertEqual(self.ask("GET", "/api/v1/scans", token=token)[0], 401)
        self.assertEqual(ask(made["client_secret"])[0], 401)

    def test_device_sign_in(self):
        started = self.form("/oauth/device", client_name="VS Code", scope="work.read")[1]
        poll = lambda: self.form(
            "/oauth/token",
            grant_type="urn:ietf:params:oauth:grant-type:device_code",
            device_code=started["device_code"],
        )
        self.assertEqual(poll()[1]["error"], "authorization_pending")
        self.assertEqual(poll()[1]["error"], "slow_down")
        code = started["user_code"].lower()
        self.assertEqual(
            self.ask("POST", "/api/device/look", {"code": code}, cookie=self.session)[1],
            {"name": "VS Code", "scopes": ["app.use", "work.read"]},
        )
        self.assertEqual(self.ask("POST", "/api/device", {"code": code}, cookie=self.session)[0], 200)
        self.assertEqual(self.ask("POST", "/api/device", {"code": code}, cookie=self.session)[0], 404)
        status, reply = poll()
        self.assertEqual(status, 200)
        self.assertEqual(self.ask("GET", "/api/v1/projects", token=reply["access_token"])[0], 200)
        self.assertEqual(poll()[1]["error"], "expired_token")

    def test_guessing_device_codes_is_limited(self):
        started = self.form("/oauth/device")[1]
        for _ in range(10):
            self.assertEqual(self.ask("POST", "/api/device/look", {"code": "BBBBBBBB"}, cookie=self.session)[0], 404)
        self.assertEqual(
            self.ask("POST", "/api/device/look", {"code": started["user_code"]}, cookie=self.session)[0], 429
        )

    def test_the_command_line(self):
        def internet(r):
            path, _, query = r["path"].partition("?")
            head = {k.lower(): v for k, v in r["headers"].items()} | {"host": "a.example.com"}
            reply = web.respond(
                self.app, self.gate, web.Request(r["method"], path, query, head, lambda n: r["raw"], "c")
            )
            return reply.status, reply.body, {}

        self.online(internet)

        def confirm(seconds):
            code = re.search(r"code: (\S+)", out.getvalue())[1]
            self.ask("POST", "/api/device", {"code": code}, cookie=self.session)

        with (
            tempfile.TemporaryDirectory() as folder,
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(client.login("https://a.example.com/", Path(folder), False, confirm), 0)
            self.assertEqual(client.api("POST", "projects", '{"name": "From here"}', None, Path(folder)), 0)
            self.assertEqual(client.api("GET", "/projects", None, None, Path(folder)), 0)
            self.assertEqual(client.api("GET", "missing", None, None, Path(folder)), 1)
            client.logout(Path(folder))
            self.assertEqual(client.api("GET", "projects", None, None, Path(folder)), 1)
            with self.assertRaises(AppError):
                client.login("http://a.example.com", Path(folder), False)
        self.assertIn('"name": "From here"', out.getvalue())


if __name__ == "__main__":  # writes the published file again
    target = Path(__file__).parents[1] / "docs/openapi.json"
    target.write_text(
        json.dumps(describe(server.ROUTES), indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    print("Wrote", target)
