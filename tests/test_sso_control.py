# SPDX-License-Identifier: AGPL-3.0-only
"""Several identity providers beside each other: tested before they count, switched on and off, and nobody locked out."""

import json
import time
from importlib.util import find_spec
from urllib.parse import parse_qs, urlsplit

from astraforge import access
from astraforge.errors import AppError, Conflict
from astraforge.server import dispatch
from tests import test_sso
from tests.test_sso_switch import WORD, SwitchTests

if find_spec("argon2"):  # without the server packages these tests are left out
    from astraforge.accounts import Refused
    from astraforge.sso import Tested, issuer_of

OKTA = "https://example.okta.com"


class ControlTests(SwitchTests):
    """Entra is `self.provider`, which is enabled. Okta is added here, and is not."""

    def setUp(self):
        super().setUp()
        self.okta_idp = test_sso.Provider(OKTA, "client-2")
        entra = self.idp
        self.online(lambda r: (self.okta_idp if r["host"] == "example.okta.com" else entra)(r))
        with access.acting_as(self.admin):
            self.okta = self.sso.save(
                {
                    "kind": "okta",
                    "name": "Okta SSO",
                    "place": "example.okta.com",
                    "client_id": "client-2",
                    "secret": "s2",
                }
            )["id"]

    def through(self, provider, **start):
        idp = self.okta_idp if provider == self.okta else self.idp
        address, browser = self.sso.start(provider, **start)
        query = {k: v[0] for k, v in parse_qs(urlsplit(address).query).items()}
        idp.nonce = query["nonce"]
        return self.sso.finish({"state": query["state"], "code": "c"}, browser, None)

    def enable(self, provider, on=True):
        with access.acting_as(self.admin):
            return self.sso.switch(provider, on)

    def try_okta(self):
        self.okta_idp.change = {"sub": "okta-asha", "groups": []}
        return self.through(self.okta, test=self.admin.id)

    def only(self, on=True, emergency=None):
        with access.acting_as(self.admin):
            return self.sso.only_company(on, [self.admin.id] if emergency is None else emergency)

    # -- a test before it counts --------------------------------------------------------
    def test_a_new_provider_is_off_until_a_test_has_passed(self):
        self.assertEqual([p["name"] for p in self.sso.public()], ["Company"])
        with self.assertRaisesRegex(Conflict, "Test the sign-in first"):
            self.enable(self.okta)
        with self.assertRaises(AppError):
            self.through(self.okta)  # nobody gets in through one that is off
        people, sessions = len(self.app.people.everyone()), self.count("sessions")
        found = self.try_okta()
        self.assertIsInstance(found, Tested)
        self.assertEqual((len(self.app.people.everyone()), self.count("sessions")), (people, sessions))
        self.assertIn("Asha Rao", found.lines[0])
        self.enable(self.okta)
        self.assertEqual([p["name"] for p in self.sso.public()], ["Company", "Okta SSO"])

    def test_a_test_with_a_wrong_secret_does_not_count(self):
        self.okta_idp.change = {"iss": "https://else.example.com"}
        with self.assertRaises(AppError):
            self.through(self.okta, test=self.admin.id)
        with self.assertRaises(Conflict):
            self.enable(self.okta)

    def test_other_credentials_have_to_be_tested_again(self):
        self.try_okta()
        with access.acting_as(self.admin):
            self.sso.save({"kind": "okta", "name": "Okta SSO", "place": OKTA, "client_id": "client-3"}, self.okta)
        with self.assertRaises(Conflict):
            self.enable(self.okta)
        shown = next(p for p in self.sso.list()["providers"] if p["id"] == self.okta)
        self.assertEqual((shown["tested"], shown["kind"], shown["place"]), (None, "okta", "example.okta.com"))
        self.assertNotIn("s2", json.dumps(self.sso.list()))

    def test_a_new_name_needs_no_new_test(self):
        self.try_okta()
        with access.acting_as(self.admin):
            self.sso.save({"kind": "okta", "name": "Okta", "place": OKTA, "client_id": "client-2"}, self.okta)
        self.enable(self.okta)

    def count(self, table):
        return self.app.db.one(f"SELECT count(*) AS n FROM {table}")["n"]

    def test_only_an_administrator_starts_a_test(self):
        ask = lambda who: self.ask(
            "POST",
            "/auth/sso/start",
            body={"provider": self.okta, "test": True},
            cookie=f"__Host-astraforge={self.session(who)}",
        )
        self.assertEqual(ask(self.asha).status, 403)
        self.assertEqual(self.ask("POST", "/auth/sso/start", body={"provider": self.okta, "test": True}).status, 403)
        self.assertEqual(ask(self.admin).status, 200)

    def test_the_page_after_a_test_signs_nobody_in(self):
        start = self.ask(
            "POST",
            "/auth/sso/start",
            body={"provider": self.okta, "test": True},
            cookie=f"__Host-astraforge={self.session(self.admin)}",
        )
        query = parse_qs(urlsplit(json.loads(start.body)["url"]).query)
        self.okta_idp.nonce = query["nonce"][0]
        self.okta_idp.change = {"name": "<script>alert(1)</script>"}
        back = self.ask(
            "GET",
            "/auth/sso/callback",
            f"state={query['state'][0]}&code=c",
            cookie=start.headers["Set-Cookie"].split(";")[0],
        )
        self.assertEqual(back.status, 200)
        self.assertNotIn(b"<script>", back.body)
        self.assertIn(b"Nobody was signed in", back.body)
        self.assertIn("Max-Age=0", back.headers["Set-Cookie"])

    # -- what the administrator types -----------------------------------------------------
    def test_the_address_is_made_from_what_people_know(self):
        tenant = "1b4e28ba-2fa1-11d2-883f-0016d3cca427"
        entra = f"https://login.microsoftonline.com/{tenant}/v2.0"
        for kind, place, issuer in (
            ("entra", tenant, entra),
            ("entra", f"  {tenant.upper()} ", entra),
            ("entra", entra, entra),
            ("okta", "example.okta.com", OKTA),
            ("okta", "https://example-admin.okta.com/", OKTA),
            ("okta", "https://example.okta.com/oauth2/default", OKTA + "/oauth2/default"),
            ("other", "https://id.example.com/realms/one", "https://id.example.com/realms/one"),
        ):
            with self.subTest(place=place):
                self.assertEqual(issuer_of(kind, place), issuer)
        for kind, place in (
            ("entra", "common"),
            ("entra", "contoso"),
            ("okta", ""),
            ("okta", "http://example.okta.com"),
        ):
            with self.subTest(place=place), self.assertRaises(AppError):
                issuer_of(kind, place)

    # -- two at the same time ---------------------------------------------------------------
    def test_both_open_the_same_account_after_each_was_connected(self):
        self.connect()
        self.try_okta()
        self.enable(self.okta)
        self.assertEqual(self.app.accounts.who(self.through(self.okta, connect=self.asha.id)).id, self.asha.id)
        self.assertEqual(self.app.accounts.who(self.through(self.okta)).id, self.asha.id)
        self.assertEqual(self.app.accounts.who(self.company()).id, self.asha.id)
        self.enable(self.provider, False)  # the company moves to Okta
        with self.assertRaises(AppError):
            self.company()
        self.assertEqual(self.app.accounts.who(self.through(self.okta)).id, self.asha.id)
        self.enable(self.provider)  # and back. The test from before still counts
        self.assertEqual(self.app.accounts.who(self.company()).id, self.asha.id)

    def test_connecting_the_second_one_without_a_password(self):
        token = self.connect()
        self.app.accounts.who(token)
        with access.acting_as(self.asha):
            self.app.accounts.drop_password()
        self.assertEqual(self.app.accounts.confirm(token, "", "", "1.1.1.1"), self.asha.id)
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("UPDATE sessions SET created=? WHERE person_id=?", (time.time() - 3600, self.asha.id))
        with self.assertRaisesRegex(Refused, "Sign in through your company again"):
            self.app.accounts.confirm(token, "", "", "1.1.1.1")  # an old session proves nothing

    def test_turning_one_off_says_who_is_shut_out(self):
        token = self.connect()
        self.app.accounts.who(token)
        with access.acting_as(self.asha):
            self.app.accounts.drop_password()
        entra = next(p for p in self.sso.list()["providers"] if p["id"] == self.provider)
        self.assertEqual((entra["people"], entra["shut_out"]), (1, [{"id": self.asha.id, "name": "Asha"}]))

    def test_everyone_from_the_company_starts_with_only_their_own_things(self):
        with access.acting_as(self.admin):
            self.sso.save({**self.settings, "add_people": True, "mappings": []}, self.provider)
        who = self.app.accounts.who(self.company("nobody-yet", name="Nia", email="nia@example.com"))
        self.assertEqual((who.name, set(who.rights)), ("Nia", {access.OWN}))
        self.assertFalse(who.can("work.read"))
        again = self.app.accounts.who(self.company("nobody-yet"))
        self.assertEqual((again.id, again.rights), (who.id, who.rights))  # the next sign-in takes nothing away

    def test_a_new_provider_lets_everyone_in_also_without_a_mapped_role(self):
        """Registering the app and adding people there is enough. Nobody has to be invited here first."""
        adds = lambda: next(p["add_people"] for p in self.sso.list()["providers"] if p["id"] == self.provider)
        with access.acting_as(self.admin):
            team = self.app.people.add_team("Warehouse", None)["id"]
            mapped = {**self.settings, "mappings": [{"value": "devs", "team": team, "role": "developer"}]}
            for choice, refused in (("nobody", True), ("mapped", True), ("everyone", False)):
                self.sso.save({**mapped, "add_people": choice}, self.provider)
                self.assertEqual(adds(), choice)
                with self.subTest(choice):
                    if refused:
                        with self.assertRaisesRegex(Refused, "nobody has given you access"):
                            self.company("nia", name="Nia", email="nia@example.com")
                    else:
                        who = self.app.accounts.who(self.company("nia", name="Nia", email="nia@example.com"))
            with self.assertRaises(AppError):
                self.sso.save({**mapped, "add_people": "some"}, self.provider)
        self.assertEqual((who.name, set(who.rights)), ("Nia", {access.OWN}))
        with access.acting_as(self.admin):
            new = {p["name"]: p["new"] for p in self.app.people.everyone()}
            self.assertEqual((new["Nia"], new["Ada"]), (True, False))
            token = self.company("nia")
            self.assertFalse(self.app.accounts.who(token).can("work.read", team))
            self.app.people.give(who.id, "developer", team)
            self.assertTrue(self.app.accounts.who(token).can("work.read", team))  # the same session, the next click
            self.assertFalse(next(p for p in self.app.people.everyone() if p["id"] == who.id)["new"])
            self.app.people.set_status(who.id, "disabled")
        with self.assertRaises(Refused):  # whoever was turned off here stays out
            self.company("nia")

    def test_everyone_starts_in_the_team_that_was_chosen(self):
        with access.acting_as(self.admin):
            people = self.app.people
            team = people.add_team("Everyone", None)["id"]
            self.assertEqual(people.newcomers(), {"team": access.OWN, "role": "member"})
            for place, role in ((team, "platform_admin"), (access.OWN, "developer"), ("*", "qa"), (team, "nothing")):
                with self.subTest(role), self.assertRaises(AppError):
                    people.set_newcomers(place, role)
            people.set_newcomers(team, "intern")
            self.sso.save({**self.settings, "add_people": "everyone", "mappings": []}, self.provider)
            who = self.app.accounts.who(self.company("nia", name="Nia", email="nia@example.com"))
            self.assertEqual(set(who.rights), {team})
            people.take(who.id, "intern", team)
            again = self.app.accounts.who(self.company("nia"))  # what somebody took away does not come back
            self.assertEqual(set(again.rights), {access.OWN})
            self.app.db.set_setting("newcomers", json.dumps({"team": "0" * 32, "role": "intern"}))
            self.assertEqual(people.newcomers()["team"], access.OWN)  # the team is gone
            for place, role in ((team, "intern"), (access.OWN, "member")):  # as the page sends it, also without a team
                with self.subTest(place):
                    dispatch(self.app, self.admin, "PUT", "/api/identity/newcomers", {"place": place, "role": role})
                    self.assertEqual(people.newcomers(), {"team": place, "role": role})

    # -- only the company sign-in ---------------------------------------------------------------
    def sign_in_here(self, email, key):
        return self.app.accounts.sign_in(email, WORD, self.code(key), "2.2.2.2")

    def test_company_sign_in_only(self):
        self.connect()
        mine, hers = self.session(self.admin), self.session(self.asha)
        self.assertEqual([p["name"] for p in self.sso.list()["only"]["shut_out"]], ["Ada"])  # unless she is kept
        self.only()
        self.assertIsNone(self.app.accounts.who(hers))  # came in with a password
        self.assertIsNotNone(self.app.accounts.who(mine))
        with self.assertRaisesRegex(Refused, "only the company sign-in"):
            self.sign_in_here("asha@example.com", self.key)
        with self.assertRaisesRegex(Refused, "not right"):  # a wrong password learns nothing about the rule
            self.app.accounts.sign_in("asha@example.com", "wrong", "000000", "2.2.2.2")
        self.assertEqual(self.app.accounts.who(self.company()).id, self.asha.id)
        with access.acting_as(self.admin), self.assertRaisesRegex(AppError, "only the company sign-in"):
            self.app.accounts.make_reset(self.asha.id)
        self.only(False)
        self.assertEqual(self.app.accounts.who(self.sign_in_here("asha@example.com", self.key)).id, self.asha.id)

    def test_it_needs_a_provider_and_emergency_administrators(self):
        for emergency, words in (
            ([], "one or two"),
            (["a", "b", "c"], "one or two"),
            ([self.asha.id], "administrator"),
        ):
            with self.subTest(emergency), self.assertRaisesRegex(AppError, words):
                self.only(emergency=emergency)
        self.enable(self.provider, False)
        with self.assertRaisesRegex(Conflict, "Enable a company sign-in first"):
            self.only()

    def test_two_emergency_administrators(self):
        bo, _ = self.another_admin("Bo")
        cy, _ = self.another_admin("Cy")  # an administrator, but not for the emergency
        self.only(emergency=[self.admin.id, bo.id])
        with access.acting_as(self.admin):
            self.app.people.set_status(bo.id, "disabled")  # one is left
        with access.acting_as(cy), self.assertRaisesRegex(Conflict, "emergency administrator"):
            self.app.people.set_status(self.admin.id, "disabled")
        with access.acting_as(cy), self.assertRaises(Conflict):
            self.app.people.take(self.admin.id, "platform_admin", "*")

    def another_admin(self, name):
        who, key = self.member(name, f"{name.lower()}@example.com", "developer", self.team)
        with access.acting_as(access.SETUP):
            self.app.people.give(who.id, "platform_admin", "*")
        return self.app.people.actor(who.id), key

    def test_the_last_way_in_stays(self):
        self.only()
        with self.assertRaisesRegex(Conflict, "last one that is enabled"):
            self.enable(self.provider, False)
        with access.acting_as(self.admin), self.assertRaisesRegex(Conflict, "last one that is enabled"):
            self.sso.remove(self.provider)
        token = self.connect(self.admin, "subject-ada")
        self.app.accounts.who(token)
        with access.acting_as(self.admin), self.assertRaisesRegex(Conflict, "administrator"):
            self.app.accounts.drop_password()

    def test_no_administrator_is_left_outside_when_a_provider_goes(self):
        token = self.connect(self.admin, "subject-ada")
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:  # as if both had no password any more
            db.execute("DELETE FROM credentials")
        self.app.accounts.who(token)
        with self.assertRaisesRegex(Conflict, "No administrator could sign in"):
            self.enable(self.provider, False)

    def test_the_way_back_from_the_server_itself(self):
        bo, _ = self.another_admin("Bo")
        self.only()
        self.assertFalse(self.app.accounts.ways.password_counts(bo.id))
        self.app.accounts.rescue("bo@example.com")
        self.assertTrue(self.app.accounts.ways.password_counts(bo.id))

    def test_it_stands_in_the_history(self):
        self.only()
        with access.acting_as(self.admin):
            self.enable(self.provider)
            events = {r["event"] for r in self.app.db.rows("SELECT event FROM activity")}
        self.assertLessEqual({"provider.saved", "provider.switched", "signin.only"}, events)


del SwitchTests  # its tests run in their own file
