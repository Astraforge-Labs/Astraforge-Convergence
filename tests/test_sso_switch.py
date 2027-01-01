# SPDX-License-Identifier: AGPL-3.0-only
"""From a password to the company sign-in and back. The person stays the same, with their work and their roles."""

import base64
import json
import time
from importlib.util import find_spec
from urllib.parse import parse_qs, urlsplit

from astraforge import access
from astraforge.errors import AppError, Conflict, NotFound
from tests.test_sso import SignOnCase

if find_spec("argon2"):  # without the server packages these tests are left out
    from astraforge.accounts import Refused, code_at

WORD = "correct horse battery staple"


class SwitchTests(SignOnCase):
    def setUp(self):
        super().setUp()
        # the roles are managed in AstraForge: no groups, and nobody is added by the sign-in itself
        self.sso.save({**self.settings, "add_people": False, "mappings": []}, self.provider)
        self.used = {}
        a = self.app.accounts
        step = a.begin_setup(a.setup_code(), "Ada", "ada@example.com", WORD)
        self.admin = a.who(a.finish(step["ticket"], self.code(step["key"]), "1.1.1.1")[0])
        self.asha, self.key = self.member("Asha", "asha@example.com", "developer", self.team)

    def member(self, name, email, role, team):
        """Somebody who joined with a password and an authenticator."""
        a = self.app.accounts
        with access.acting_as(self.admin):
            secret = self.app.people.invite(name, email, role, team)["secret"]
        step = a.begin_join(secret, WORD)
        token, _ = a.finish(step["ticket"], self.code(step["key"]), "1.1.1.1")
        return a.who(token), step["key"]

    def code(self, key):
        self.used[key] = self.used.get(key, -2) + 1  # each code counts once, so the next one has to be newer
        return code_at(base64.b32decode(key), int(time.time() // 30) + self.used[key])

    def session(self, person):
        return self.app.accounts.session(person.id)

    def connect(self, who=None, subject="subject-1", **change):
        address, browser = self.sso.start(self.provider, (who or self.asha).id)
        query = {k: v[0] for k, v in parse_qs(urlsplit(address).query).items()}
        self.idp.nonce, self.idp.change = query["nonce"], {"sub": subject, "groups": [], **change}
        return self.sso.finish({"state": query["state"], "code": "c"}, browser, None)

    def company(self, subject="subject-1", **change):
        browser = self.begin()
        self.idp.change = {"sub": subject, "groups": [], **change}
        return self.sso.finish({"state": self.query["state"], "code": "c"}, browser, None)

    def test_the_same_person_with_the_same_work(self):
        with access.acting_as(self.asha):
            self.app.day.add({"text": "My own note"})
        with self.assertRaisesRegex(Refused, "connect your company sign-in"):
            self.company()  # the same address alone opens nothing
        self.assertEqual(self.app.accounts.who(self.connect()).id, self.asha.id)
        who = self.app.accounts.who(self.company())
        self.assertEqual((who.id, who.rights), (self.asha.id, self.asha.rights))
        with access.acting_as(who):
            self.assertEqual([t["text"] for t in self.app.db.rows("SELECT text FROM todos")], ["My own note"])
        people = {p["name"]: p for p in self.app.people.everyone()}
        self.assertEqual((len(people), people["Asha"]["signs_in"]), (2, ["password", "company"]))

    def test_roles_are_still_given_in_astraforge(self):
        self.connect()
        self.app.people.give(self.asha.id, "qa", self.team)
        self.assertTrue(self.app.accounts.who(self.company()).can("work.edit", self.team))
        self.app.people.take(self.asha.id, "qa", self.team)
        self.app.people.take(self.asha.id, "developer", self.team)
        with self.assertRaises(Refused):
            self.company()

    def test_a_company_account_has_one_owner(self):
        self.connect()
        with self.assertRaisesRegex(Refused, "belongs to another person"):
            self.connect(self.admin)
        with self.assertRaisesRegex(Refused, "connected to you already"):
            self.connect(subject="subject-2")
        self.assertEqual(self.app.accounts.who(self.company()).id, self.asha.id)

    def test_connecting_needs_the_password_and_this_browser(self):
        token = self.session(self.asha)
        cookie = f"__Host-astraforge={token}"
        body = {"provider": self.provider, "connect": True, "password": WORD, "code": "000000"}
        for cookies, more in (("", {}), (cookie, {}), (cookie, {"password": "wrong", "code": "123456"})):
            with self.subTest(more, cookies=bool(cookies)):
                answer = self.ask("POST", "/auth/sso/start", body={**body, **more}, cookie=cookies)
                self.assertEqual(answer.status, 401, answer.body)
        start = self.ask("POST", "/auth/sso/start", body={**body, "code": self.code(self.key)}, cookie=cookie)
        query = {k: v[0] for k, v in parse_qs(urlsplit(json.loads(start.body)["url"]).query).items()}
        self.idp.nonce, self.idp.change = query["nonce"], {"groups": []}
        call = f"state={query['state']}&code=c"
        self.assertEqual(self.ask("GET", "/auth/sso/callback", call).status, 401)  # somebody else has the link
        self.assertEqual(self.app.db.rows("SELECT * FROM identities"), [])

    def test_the_password_goes_only_when_the_company_sign_in_works(self):
        a = self.app.accounts
        self.connect()
        a.who(self.session(self.asha))
        with access.acting_as(self.asha), self.assertRaisesRegex(Conflict, "through your company first"):
            a.drop_password()
        a.who(self.company())
        with access.acting_as(self.asha):
            self.assertTrue(a.mine()["through_company"])
            a.drop_password()
            self.assertIsNone(a.mine()["login"])
            with self.assertRaisesRegex(Conflict, "only way"):
                self.sso.disconnect(self.provider)
        with self.assertRaises(Refused):
            a.sign_in("asha@example.com", WORD, self.code(self.key), "2.2.2.2")
        self.assertEqual(a.who(self.company()).id, self.asha.id)

    def test_one_administrator_keeps_a_password(self):
        a = self.app.accounts
        a.who(self.connect(self.admin, "subject-9"))
        with access.acting_as(self.admin), self.assertRaisesRegex(Conflict, "only administrator with a password"):
            a.drop_password()

    def test_the_way_back(self):
        a = self.app.accounts
        a.who(self.connect())
        with access.acting_as(self.asha):
            a.drop_password()
        with access.acting_as(self.admin):
            secret = a.make_reset(self.asha.id)["secret"]
        step = a.begin_reset(secret, "another fine long sentence")
        token, _ = a.finish(step["ticket"], self.code(step["key"]), "1.1.1.1")
        self.assertEqual(a.who(token).id, self.asha.id)
        with access.acting_as(self.asha):
            self.sso.disconnect(self.provider)
            self.assertFalse(self.sso.connected(self.asha.id)[0]["connected"])
            with self.assertRaises(NotFound):
                self.sso.disconnect(self.provider)
        with self.assertRaises(Refused):
            self.company()
        with access.acting_as(access.SYSTEM):
            rows = self.app.db.rows("SELECT event,result FROM activity WHERE event LIKE 'account.%' ORDER BY id")
        events = [r["event"] for r in rows]
        for event in ("account.connected", "account.password_off", "account.reset", "account.disconnected"):
            self.assertEqual(events.count(event), 1, event)
        self.assertNotIn(WORD, str(rows))

    def test_an_invitation_with_the_company_account(self):
        with access.acting_as(self.admin):
            secret = self.app.people.invite("Nora", "nora@example.com", "qa", self.team)["secret"]
        address, browser = self.sso.start(self.provider, invitation=secret)
        query = {k: v[0] for k, v in parse_qs(urlsplit(address).query).items()}
        self.idp.nonce, self.idp.change = query["nonce"], {"sub": "nora", "groups": [], "email": "n@else.example"}
        nora = self.app.accounts.who(self.sso.finish({"state": query["state"], "code": "c"}, browser, None))
        self.assertEqual((nora.name, set(nora.rights)), ("Nora", {self.team}))
        self.assertEqual(self.app.accounts.who(self.company("nora")).id, nora.id)
        address, browser = self.sso.start(self.provider, invitation=secret)  # it counts once
        query = {k: v[0] for k, v in parse_qs(urlsplit(address).query).items()}
        self.idp.nonce, self.idp.change = query["nonce"], {"sub": "mallory", "groups": []}
        with self.assertRaises(AppError):
            self.sso.finish({"state": query["state"], "code": "c"}, browser, None)

    def test_someone_disabled_in_between_gets_nothing(self):
        address, browser = self.sso.start(self.provider, self.asha.id)
        query = {k: v[0] for k, v in parse_qs(urlsplit(address).query).items()}
        self.idp.nonce = query["nonce"]
        self.app.people.set_status(self.asha.id, "disabled")
        with self.assertRaises(Refused):
            self.sso.finish({"state": query["state"], "code": "c"}, browser, None)

    def test_provisioning_finds_the_connected_person_later(self):
        self.sso.save({**self.settings, "add_people": False, "mappings": [], "match_claim": "oid"}, self.provider)
        self.connect(oid="o-7")
        row = self.app.db.one("SELECT external_id FROM people WHERE id=?", self.asha.id)
        self.assertEqual(row["external_id"], f"{self.provider}:o-7")


del SignOnCase  # its tests run in their own file
