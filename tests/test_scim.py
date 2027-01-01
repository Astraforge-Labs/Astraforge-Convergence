# SPDX-License-Identifier: AGPL-3.0-only
"""Requests in the form that Entra ID, Okta and SailPoint send them, taken from their public documentation."""

import base64
import json
import re
import time
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote, urlencode

from astraforge import access, web
from tests.support import AppCase

PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
CORE = "urn:ietf:params:scim:schemas:core:2.0:User"
WORK = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"


@unittest.skipUnless(find_spec("argon2") and find_spec("jwt") and find_spec("waitress"), "needs the server packages")
class ScimCase(AppCase):
    everyone = False

    def setUp(self):
        super().setUp()
        from astraforge.teamserver import Settings, TeamGate

        app = self.app
        app.add_team_services("https://a.example.com")
        self.gate = TeamGate(app, Settings("https://a.example.com"))
        self.team = app.people.add_team("Payments", None)["id"]
        with app.db.write() as db:
            db.execute(
                "INSERT INTO identity_providers(id,name,issuer,client_id,claim,match_claim,add_people,enabled,created) VALUES('idp','Entra','https://i.example.com','c','groups','oid',0,1,1)"
            )
            app.sso.directory.save(db, "idp", [{"value": "AF Developers", "team": self.team, "role": "developer"}])
        self.client = app.scim.add_client(
            {"name": "Tool", "provider": None if self.everyone else "idp", "everyone": self.everyone}
        )
        self.token = self.client["token"]

    def send(self, method, path, body=None, headers=None, wanted=None, **query):
        raw = json.dumps(body).encode() if body is not None else b""
        head = {
            "host": "a.example.com",
            "authorization": f"Bearer {self.token}",
            "content-type": "application/scim+json",
            "content-length": str(len(raw)),
            **(headers or {}),
        }
        reply = web.respond(
            self.app,
            self.gate,
            web.Request(method, "/scim/v2/" + path, urlencode(query), head, lambda n: raw, "198.51.100.1"),
        )
        value = json.loads(reply.body) if reply.body else None
        if wanted:
            self.assertEqual(reply.status, wanted, value)
        self.last = reply
        return value

    def add(self, who, **more):
        return self.send(
            "POST",
            "Users",
            {
                "schemas": [CORE],
                "userName": f"{who}@example.com",
                "externalId": f"o-{who}",
                "active": True,
                "displayName": who.title(),
                "emails": [{"primary": True, "type": "work", "value": f"{who}@example.com"}],
                **more,
            },
            wanted=201,
        )

    def ops(self, path, *operations, wanted=200, **more):
        return self.send("PATCH", path, {"schemas": [PATCH], "Operations": list(operations)}, wanted=wanted, **more)

    def rights(self, person):
        who = self.app.people.actor(person)
        return who and set(who.rights)


class EntraTests(ScimCase):
    def test_a_person_from_first_look_to_removal(self):
        self.assertEqual(self.send("GET", "Users", filter='externalId eq "o-asha"', wanted=200)["totalResults"], 0)
        asha = self.add(
            "asha",
            **{
                "schemas": [CORE, WORK],
                "name": {"formatted": "Asha Rao", "familyName": "Rao", "givenName": "Asha"},
                "title": "Engineer",
                WORK: {"employeeNumber": "7", "department": "Payments"},
            },
        )
        self.assertEqual(self.last.headers["Location"], f"https://a.example.com/scim/v2/Users/{asha['id']}")
        self.assertEqual(
            self.send("GET", "Users", filter='externalId eq "o-asha"', wanted=200)["Resources"][0]["id"], asha["id"]
        )
        after = self.ops(
            f"Users/{asha['id']}",
            {"op": "Replace", "path": 'emails[type eq "work"].value', "value": "asha.rao@example.com"},
            {"op": "Add", "path": "name.givenName", "value": "Asha M"},
            {"op": "Replace", "path": WORK + ":department", "value": "Platform"},
            {"op": "Add", "path": 'phoneNumbers[type eq "work"].value', "value": "1"},
            {"op": "Remove", "path": "title"},
        )
        self.assertEqual(
            (
                after["emails"][0]["value"],
                after["name"]["givenName"],
                after[WORK]["department"],
                after["phoneNumbers"],
                "title" in after,
            ),
            ("asha.rao@example.com", "Asha M", "Platform", [{"type": "work", "value": "1"}], False),
        )
        session = self.app.accounts.session(asha["id"])
        self.assertIsNotNone(self.app.accounts.who(session))
        self.assertFalse(
            self.ops(f"Users/{asha['id']}", {"op": "Replace", "path": "active", "value": "False"})["active"]
        )
        self.assertIsNone(self.app.accounts.who(session))
        self.assertTrue(self.ops(f"Users/{asha['id']}", {"op": "Replace", "path": "active", "value": "True"})["active"])
        self.send("DELETE", f"Users/{asha['id']}", wanted=204)
        self.assertIsNone(self.last.body or None)
        self.send("GET", f"Users/{asha['id']}", wanted=404)
        self.assertIsNone(self.app.people.actor(asha["id"]))
        self.assertEqual(self.add("asha")["id"], asha["id"])  # someone who comes back keeps their account and history

    def test_a_pushed_group_gives_the_mapped_role(self):
        asha, ben = self.add("asha")["id"], self.add("ben")["id"]
        self.assertEqual(
            self.send(
                "GET", "Groups", excludedAttributes="members", filter='displayName eq "AF Developers"', wanted=200
            )["totalResults"],
            0,
        )
        group = self.send(
            "POST",
            "Groups",
            {
                "schemas": ["urn:ietf:params:scim:schemas:core:2.0:Group"],
                "externalId": "g-1",
                "displayName": "AF Developers",
                "meta": {"resourceType": "Group"},
            },
            wanted=201,
        )["id"]
        self.ops(f"Groups/{group}", {"op": "Add", "path": "members", "value": [{"$ref": None, "value": asha}]})
        self.ops(f"Groups/{group}", {"op": "Add", "path": "members", "value": [{"value": ben}]})
        self.assertEqual((self.rights(asha), self.rights(ben)), ({self.team}, {self.team}))
        self.assertNotIn("members", self.send("GET", f"Groups/{group}", excludedAttributes="members", wanted=200))
        self.ops(f"Groups/{group}", {"op": "Remove", "path": "members", "value": [{"value": asha}]})
        self.assertEqual((self.rights(asha), self.rights(ben)), (set(), {self.team}))
        self.ops(f"Groups/{group}", {"op": "Replace", "path": "displayName", "value": "Renamed"})
        self.assertEqual(self.rights(ben), set())
        self.ops(f"Groups/{group}", {"op": "Replace", "path": "displayName", "value": "AF Developers"})
        self.send("DELETE", f"Groups/{group}", wanted=204)
        self.assertEqual(self.rights(ben), set())

    def test_sign_in_finds_the_provisioned_person(self):
        asha = self.add("asha")["id"]
        self.assertEqual(
            self.app.db.one("SELECT external_id FROM people WHERE id=?", asha)["external_id"], "idp:o-asha"
        )

    def test_it_sees_only_its_own_people_and_groups(self):
        self.app.people.add_person("Local", "local@example.com")
        self.assertEqual(self.send("GET", "Users", wanted=200)["totalResults"], 0)
        self.assertEqual(self.send("GET", "Groups", wanted=200)["totalResults"], 0)
        other = self.app.db.one("SELECT id FROM people WHERE name='Local'")["id"]
        self.send("GET", f"Users/{other}", wanted=404)
        self.ops(f"Users/{other}", {"op": "Replace", "path": "active", "value": "False"}, wanted=404)
        self.send("GET", "Groups/everywhere.platform_admin", wanted=404)


class OktaTests(ScimCase):
    def test_a_person(self):
        self.assertEqual(
            self.send("GET", "Users", filter='userName eq "asha@example.com"', startIndex=1, count=100, wanted=200)[
                "Resources"
            ],
            [],
        )
        asha = self.add("asha", name={"givenName": "Asha", "familyName": "Rao"}, password="ignored", groups=[])
        self.assertNotIn("password", asha)
        changed = self.send(
            "PUT",
            f"Users/{asha['id']}",
            {**asha, "name": {"givenName": "Asha", "familyName": "Iyer"}, "displayName": "Asha Iyer"},
            wanted=200,
        )
        self.assertEqual((changed["displayName"], self.app.people.actor(asha["id"]).name), ("Asha Iyer", "Asha Iyer"))
        self.assertFalse(self.ops(f"Users/{asha['id']}", {"op": "replace", "value": {"active": False}})["active"])
        self.assertEqual(
            self.send("POST", "Users", {"userName": "ASHA@example.com"}, wanted=409)["scimType"], "uniqueness"
        )

    def test_group_push(self):
        asha = self.add("asha")["id"]
        group = self.send(
            "POST",
            "Groups",
            {"displayName": "AF Developers", "members": [{"value": asha, "display": "asha@example.com"}]},
            wanted=201,
        )
        self.assertEqual(self.rights(asha), {self.team})
        self.ops(
            f"Groups/{group['id']}", {"op": "replace", "value": {"id": group["id"], "displayName": "AF Developers"}}
        )
        self.assertEqual(self.rights(asha), {self.team})
        self.ops(
            f"Groups/{group['id']}",
            {"op": "remove", "path": f'members[value eq "{asha}"]'},
            {"op": "add", "path": "members", "value": []},
        )
        self.assertEqual(self.rights(asha), set())
        self.ops(f"Groups/{group['id']}", {"op": "replace", "path": "members", "value": [{"value": asha}]})
        self.assertEqual(self.rights(asha), {self.team})
        self.send("PUT", f"Groups/{group['id']}", {"displayName": "AF Developers", "members": []}, wanted=200)
        self.assertEqual(self.rights(asha), set())
        self.ops(f"Groups/{group['id']}", {"op": "add", "path": "members", "value": [{"value": "missing"}]}, wanted=400)


class SailPointTests(ScimCase):
    everyone = True

    def setUp(self):
        super().setUp()
        for form, headers in (
            ({"client_id": self.client["client_id"], "client_secret": self.client["client_secret"]}, {}),
            (
                {},
                {
                    "authorization": "Basic "
                    + base64.b64encode(f"{self.client['client_id']}:{self.client['client_secret']}".encode()).decode()
                },
            ),
        ):
            reply = self.get_token({"grant_type": "client_credentials", **form}, headers)
            self.assertEqual(reply.status, 200)
        self.token = json.loads(reply.body)["access_token"]

    def get_token(self, form, headers=None):
        raw = urlencode(form).encode()
        return web.respond(
            self.app,
            self.gate,
            web.Request(
                "POST",
                "/scim/token",
                "",
                {
                    "host": "a.example.com",
                    "content-type": "application/x-www-form-urlencoded",
                    "content-length": str(len(raw)),
                    **(headers or {}),
                },
                lambda n: raw,
                "c",
            ),
        )

    def test_wrong_clients_get_no_token(self):
        for form in (
            {"grant_type": "client_credentials", "client_id": self.client["client_id"], "client_secret": "x"},
            {"grant_type": "client_credentials"},
            {
                "grant_type": "password",
                "client_id": self.client["client_id"],
                "client_secret": self.client["client_secret"],
            },
        ):
            self.assertEqual(self.get_token(form).status, 401)

    def test_aggregation_reads_every_account_and_entitlement_in_pages(self):
        for n in range(7):
            self.app.people.add_person(f"Person {n}", f"p{n}@example.com")
        seen, start = [], 1
        while True:
            page = self.send("GET", "Users", startIndex=start, count=3, wanted=200)
            seen += [u["userName"] for u in page["Resources"]]
            start += page["itemsPerPage"]
            if start > page["totalResults"]:
                break
        self.assertEqual(seen, [f"p{n}@example.com" for n in range(7)])
        names = {g["displayName"] for g in self.send("GET", "Groups", count=200, wanted=200)["Resources"]}
        self.assertTrue({"Payments: Developer", "Payments: Auditor", "Everywhere: Platform administrator"} <= names)

    def test_access_is_given_and_removed_through_entitlements(self):
        asha = self.add("asha")["id"]
        group = self.send("GET", "Groups", filter='displayName eq "Payments: Developer"', wanted=200)["Resources"][0][
            "id"
        ]
        self.ops(f"Groups/{group}", {"op": "add", "path": "members", "value": [{"value": asha}]})
        self.assertEqual(self.rights(asha), {self.team})
        self.assertEqual(self.send("GET", f"Users/{asha}", wanted=200)["groups"][0]["display"], "Payments: Developer")
        self.ops(f"Groups/{group}", {"op": "remove", "path": f'members[value eq "{asha}"]'})
        self.assertEqual(self.rights(asha), set())
        self.send("DELETE", f"Groups/{group}", wanted=400)
        self.send("POST", "Groups", {"displayName": "New"}, wanted=400)

    def test_the_last_administrator_cannot_be_removed(self):
        admin = self.app.people.add_person("Admin", "admin@example.com")
        self.app.people.give(admin, "platform_admin", "*")
        self.ops(f"Users/{admin}", {"op": "replace", "path": "active", "value": False}, wanted=409)
        self.ops(
            "Groups/everywhere.platform_admin", {"op": "remove", "path": f'members[value eq "{admin}"]'}, wanted=409
        )
        self.assertTrue(self.app.people.actor(admin).can("org.manage"))


class GuideTests(ScimCase):
    """Runs every request that docs/PROVISIONING.md shows, in the same order."""

    everyone = True

    def test_the_requests_of_the_guide(self):
        text = (Path(__file__).parents[1] / "docs/PROVISIONING.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```http\n(\w+) (\S+?)(\?[^\n]*)?\n(.*?)```", text, re.S)
        self.assertEqual(len(blocks), 7)
        names, rights = {"CLIENT_ID": self.client["client_id"], "CLIENT_SECRET": self.client["client_secret"]}, []
        for method, path, query, rest in blocks:
            for name, value in names.items():
                path, rest = path.replace(name, value), rest.replace(name, value)
            body = rest.split("\n\n", 1)[-1].strip().encode()
            headers = {
                "host": "a.example.com",
                "content-length": str(len(body)),
                "authorization": f"Bearer {names.get('TOKEN', '')}",
            }
            reply = web.respond(
                self.app,
                self.gate,
                web.Request(method, path, quote(query[1:], safe="=&") if query else "", headers, lambda n: body, "c"),
            )
            self.assertLess(reply.status, 300, (method, path, reply.body))
            value = json.loads(reply.body)
            if path.endswith("/token"):
                names["TOKEN"] = value["access_token"]
            elif path.endswith("/Groups"):
                names["GROUP_ID"] = value["Resources"][0]["id"]
            elif method == "POST":
                names["USER_ID"] = value["id"]
            elif method == "PATCH":
                rights.append(self.rights(names["USER_ID"]))
        self.assertEqual(rights, [{self.team}, set(), None])


class ProtocolTests(ScimCase):
    everyone = True

    def test_what_the_server_says_about_itself(self):
        self.assertTrue(self.send("GET", "ServiceProviderConfig", wanted=200)["patch"]["supported"])
        self.assertEqual(self.send("GET", "ResourceTypes", wanted=200)["totalResults"], 2)
        self.assertEqual(
            {s["id"] for s in self.send("GET", "Schemas", wanted=200)["Resources"]},
            {CORE, WORK, "urn:ietf:params:scim:schemas:core:2.0:Group"},
        )
        self.assertEqual(self.send("GET", "Schemas/" + CORE, wanted=200)["name"], "User")
        for path in ("Nothing", "Users/x/y", "Bulk", ""):
            self.assertEqual(
                self.send("GET", path, wanted=404)["schemas"], ["urn:ietf:params:scim:api:messages:2.0:Error"]
            )

    def test_no_or_wrong_token(self):
        for header in ("", "Bearer ", "Bearer x", "Basic " + self.token, self.token):
            self.send("GET", "Users", headers={"authorization": header}, wanted=401)
        self.send(
            "GET",
            "Users",
            headers={
                "authorization": "",
                "cookie": "__Host-astraforge=" + self.app.accounts.session(self.add("asha")["id"]),
            },
            wanted=401,
        )
        self.app.scim.remove_client(self.client["id"])
        self.send("GET", "Users", wanted=401)

    def test_tokens_are_stored_as_hashes(self):
        with access.acting_as(access.SYSTEM):
            stored = json.dumps(self.app.db.rows("SELECT * FROM scim_clients"))
        for secret in (self.client["token"], self.client["client_secret"]):
            self.assertNotIn(secret, stored)

    def test_filters(self):
        for name in ("asha", "ben", "cara"):
            self.add(name, title="Lead" if name == "ben" else "Engineer")
        self.ops(
            "Users/" + self.send("GET", "Users", filter='userName eq "cara@example.com"')["Resources"][0]["id"],
            {"op": "replace", "path": "active", "value": False},
        )
        for text, names in (
            ('userName eq "ASHA@EXAMPLE.COM"', "asha"),
            ('userName sw "b" or title co "engin"', "asha ben cara"),
            ("active eq false", "cara"),
            ('not (active eq false) and title eq "Engineer"', "asha"),
            ('emails[type eq "work" and value co "ben"]', "ben"),
            ('emails.value ew "a@example.com"', "asha cara"),
            ('emails[type eq "work"].value sw "cara"', "cara"),
            ("externalId pr", "asha ben cara"),
            ("nickName pr", ""),
            ('title ne "Lead"', "asha cara"),
            ('meta.created gt "2000-01-01T00:00:00Z"', "asha ben cara"),
            (CORE + ':userName eq "ben@example.com"', "ben"),
        ):
            with self.subTest(text):
                self.assertEqual(
                    " ".join(
                        sorted(
                            u["displayName"].lower()
                            for u in self.send("GET", "Users", filter=text, wanted=200)["Resources"]
                        )
                    ),
                    names,
                )
        for text in (
            "userName",
            'userName xx "a"',
            "userName eq",
            '(userName eq "a"',
            'userName eq "a" and',
            'a eq "b" c',
            "userName eq 'a'",
            "x" * 3000,
            "(" * 1900,
        ):
            with self.subTest(text[:30]):
                self.assertEqual(self.send("GET", "Users", filter=text, wanted=400)["scimType"], "invalidFilter")

    def test_versions(self):
        asha = self.add("asha")
        etag = asha["meta"]["version"]
        self.ops(f"Users/{asha['id']}", {"op": "replace", "path": "title", "value": "Lead"}, headers={"if-match": etag})
        self.ops(
            f"Users/{asha['id']}",
            {"op": "replace", "path": "title", "value": "Other"},
            headers={"if-match": etag},
            wanted=412,
        )

    def test_wrong_requests(self):
        asha = self.add("asha")["id"]
        self.send("POST", "Users", {"displayName": "No name"}, wanted=400)
        self.send("PATCH", f"Users/{asha}", {}, wanted=400)
        for operation in (
            {"op": "move", "path": "title"},
            {"op": "remove"},
            {"op": "replace", "value": "x"},
            {"op": "replace", "path": "active", "value": "maybe"},
            {"op": "replace", "path": "name.a.b.c", "value": 1},
        ):
            with self.subTest(operation):
                self.ops(f"Users/{asha}", operation, wanted=200 if operation.get("path") == "name.a.b.c" else 400)
        self.send("GET", "Users", startIndex="x", wanted=400)
        self.assertEqual(self.send("GET", "Users", count=0, wanted=200)["Resources"], [])

    def test_a_run_that_would_remove_too_many_people_pauses(self):
        people = [self.add(f"p{n}")["id"] for n in range(20)]
        done = [
            self.ops(f"Users/{p}", {"op": "replace", "path": "active", "value": False}, wanted=None) for p in people
        ]
        self.assertEqual(sum(1 for d in done if d.get("active") is False), 10)
        self.assertEqual(done[-1]["status"], "503")
        self.assertEqual(self.send("POST", "Users", {"userName": "new@example.com"}, wanted=503)["status"], "503")
        self.send("GET", "Users", wanted=200)
        self.assertTrue(self.app.scim.clients()["clients"][0]["paused"])
        self.assertTrue(self.app.history.list({"event": "provisioning.paused"}))
        self.app.scim.resume(self.client["id"])
        self.ops(f"Users/{people[-1]}", {"op": "replace", "path": "active", "value": False})
        later = time.time() + 7200
        with patch("astraforge.scim.time.time", side_effect=lambda: later):
            gone = 0
            for p in people:
                gone += (
                    self.ops(f"Users/{p}", {"op": "replace", "path": "active", "value": False}, wanted=None).get(
                        "status"
                    )
                    != "503"
                )
        self.assertTrue(gone)


if __name__ == "__main__":
    unittest.main()
