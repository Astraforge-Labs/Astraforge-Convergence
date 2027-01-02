# SPDX-License-Identifier: AGPL-3.0-only
import base64
import json
import time
import unittest
from importlib.util import find_spec
from urllib.parse import parse_qs, urlsplit

from astraforge import web
from astraforge.errors import AppError, Conflict, ServiceError
from tests.support import AppCase

ISSUER, CLIENT = "https://login.example.com/tenant", "client-1"


class Provider:
    """A small OpenID Connect provider that can also misbehave."""

    def __init__(self, issuer=ISSUER, client=CLIENT):
        from cryptography.hazmat.primitives.asymmetric import rsa

        self.issuer, self.client = issuer, client
        self.keys = {"k1": rsa.generate_private_key(public_exponent=65537, key_size=2048)}
        self.change, self.head, self.forms, self.fetched, self.kid, self.alg, self.config = (
            {},
            {},
            [],
            0,
            "k1",
            "RS256",
            {},
        )

    def __call__(self, r):
        import jwt

        path = r["path"]
        if path.endswith("/openid-configuration"):
            return 200, {
                "issuer": self.issuer,
                "authorization_endpoint": self.issuer + "/authorize",
                "token_endpoint": self.issuer + "/token",
                "jwks_uri": self.issuer + "/keys",
                "end_session_endpoint": self.issuer + "/logout",
                "token_endpoint_auth_methods_supported": ["client_secret_post"],
                **self.config,
            }
        if path.endswith("/keys"):
            self.fetched += 1
            return 200, {
                "keys": [
                    {**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(k.public_key())), "kid": n, "use": "sig"}
                    for n, k in self.keys.items()
                ]
            }
        form = {k: v[0] for k, v in parse_qs(r["raw"].decode()).items()}
        self.forms.append(form)
        now = time.time()
        claims = {
            "iss": self.issuer,
            "aud": self.client,
            "sub": "subject-1",
            "exp": now + 300,
            "iat": now,
            "nonce": self.nonce,
            "name": "Asha Rao",
            "email": "asha@example.com",
            "groups": ["devs"],
            **self.change,
        }
        key = self.keys.get(self.kid) or next(iter(self.keys.values()))
        if self.alg == "none":
            token = jwt.encode(
                {k: v for k, v in claims.items() if v is not None}, None, algorithm="none", headers={"kid": self.kid}
            )
        elif self.alg == "HS256":  # signed with the public key as if it were a shared secret
            token = jwt.encode(claims, "x" * 40, algorithm="HS256", headers={"kid": self.kid})
        else:
            token = jwt.encode(
                {k: v for k, v in claims.items() if v is not None},
                key,
                algorithm=self.alg,
                headers={"kid": self.kid, **self.head},
            )
        return 200, {"id_token": token, "access_token": "a", "token_type": "Bearer"}


@unittest.skipUnless(find_spec("argon2") and find_spec("jwt") and find_spec("waitress"), "needs the server packages")
class SignOnCase(AppCase):
    def setUp(self):
        super().setUp()
        from astraforge.teamserver import Settings, TeamGate

        self.idp = Provider()
        self.online(self.idp)
        app = self.app
        app.add_team_services("https://a.example.com")
        self.sso = app.sso
        self.gate = TeamGate(app, Settings("https://a.example.com"))
        self.team = app.people.add_team("Payments", None)["id"]
        self.settings = {
            "name": "Company",
            "issuer": ISSUER,
            "client_id": CLIENT,
            "secret": "the-secret",
            "add_people": True,
            "mappings": [{"value": "devs", "team": self.team, "role": "developer"}],
        }
        self.provider = self.sso.save(self.settings)["id"]
        with app.db.write() as db:  # as after a test that has passed, see test_sso_control
            db.execute("UPDATE identity_providers SET tested=1,enabled=1")

    def begin(self):
        address, browser = self.sso.start(self.provider)
        self.query = {k: v[0] for k, v in parse_qs(urlsplit(address).query).items()}
        self.idp.nonce = self.query["nonce"]
        return browser

    def sign_in(self, **query):
        browser = self.begin()
        return self.app.accounts.who(
            self.sso.finish({"state": self.query["state"], "code": "c", **query}, browser, None)
        )

    def refused(self, **query):
        from astraforge.accounts import Refused

        with self.assertRaises(Refused):
            self.sign_in(**query)

    def people(self):
        return [p["name"] for p in self.app.people.everyone()]

    def ask(self, method, path, query="", body=None, cookie=""):
        raw = json.dumps(body or {}).encode()
        return web.respond(
            self.app,
            self.gate,
            web.Request(
                method,
                path,
                query,
                {
                    "host": "a.example.com",
                    "origin": "https://a.example.com",
                    "content-type": "application/json",
                    "content-length": str(len(raw)),
                    "cookie": cookie,
                },
                lambda n: raw,
                "198.51.100.1",
            ),
        )


class SignOnTests(SignOnCase):
    def test_a_mapped_person_gets_exactly_the_mapped_role(self):
        who = self.sign_in()
        self.assertEqual((who.name, set(who.rights)), ("Asha Rao", {self.team}))
        self.assertTrue(who.can("code.edit", self.team))
        form = self.idp.forms[0]
        challenge = (
            base64.urlsafe_b64encode(__import__("hashlib").sha256(form["code_verifier"].encode()).digest())
            .decode()
            .rstrip("=")
        )
        self.assertEqual(
            (challenge, self.query["code_challenge_method"], form["client_secret"], form["redirect_uri"]),
            (self.query["code_challenge"], "S256", "the-secret", "https://a.example.com/auth/sso/callback"),
        )
        self.assertEqual(self.sign_in().id, who.id)
        self.assertEqual(self.people(), ["Asha Rao"])

    def test_someone_without_a_mapping_gets_nothing_and_is_not_stored(self):
        for change in ({"groups": ["others"]}, {"groups": None}, {"groups": {"devs": 1}}, {"groups": "dev"}):
            self.idp.change = change
            with self.subTest(change):
                self.refused()
        self.assertEqual(self.people(), [])

    def test_wrong_tokens_are_refused(self):
        now = time.time()
        for change in (
            {"iss": "https://evil.example"},
            {"iss": ISSUER + "/"},
            {"aud": "other"},
            {"aud": [CLIENT, "other"]},
            {"aud": [CLIENT, "other"], "azp": "other"},
            {"nonce": "other"},
            {"nonce": None},
            {"exp": now - 120},
            {"exp": None},
            {"iat": None},
            {"iat": now + 600},
            {"nbf": now + 600},
            {"sub": None},
        ):
            self.idp.change = change
            with self.subTest(change):
                self.refused()
        self.idp.change = {}
        for alg in ("none", "HS256"):
            self.idp.alg = alg
            with self.subTest(alg):
                self.refused()
        self.assertEqual(self.people(), [])

    def test_a_token_signed_by_someone_else_is_refused(self):
        self.sign_in()
        self.idp.keys = Provider().keys  # the name of the key is the same, the key is not
        self.refused()

    def test_new_keys_are_found_without_a_restart_but_not_on_every_request(self):
        self.sign_in()
        self.idp.keys["k2"], self.idp.kid = Provider().keys["k1"], "k2"
        self.assertTrue(self.sign_in())
        fetched = self.idp.fetched
        self.idp.kid = "unknown"
        for _ in range(3):
            self.refused()
        self.assertEqual(self.idp.fetched, fetched)

    def test_state_belongs_to_one_browser_and_one_try(self):
        from astraforge.accounts import Refused

        for change, cookie in (({}, None), ({}, "other"), ({"state": "x"}, "own"), ({"state": None}, "own")):
            browser = self.begin()
            with self.subTest(change=change, cookie=cookie), self.assertRaises(Refused):
                self.sso.finish(
                    {"state": self.query["state"], "code": "c", **change}, browser if cookie == "own" else cookie, None
                )
        browser = self.begin()
        self.sso.finish({"state": self.query["state"], "code": "c"}, browser, None)
        with self.assertRaises(Refused):
            self.sso.finish({"state": self.query["state"], "code": "c"}, browser, None)
        self.refused(iss="https://evil.example")
        self.refused(error="access_denied")

    def test_group_changes_apply_at_the_next_sign_in_and_hand_given_roles_stay(self):
        who = self.sign_in()
        other = self.app.people.add_team("Checkout", None)["id"]
        self.app.people.give(who.id, "qa", other)
        self.idp.change = {"groups": []}
        after = self.sign_in()
        self.assertEqual(set(after.rights), {other})
        self.app.people.take(who.id, "qa", other)
        self.refused()

    def test_the_last_administrator_is_kept(self):
        self.sso.save(
            {**self.settings, "mappings": [{"value": "devs", "team": "*", "role": "platform_admin"}]}, self.provider
        )
        self.assertTrue(self.sign_in().can("org.manage"))
        self.idp.change = {"groups": []}
        self.assertTrue(self.sign_in().can("org.manage"))
        self.assertTrue(self.app.history.list({"event": "membership.kept"}))

    def test_same_email_never_joins_two_people(self):
        local = self.app.people.add_person("Asha local", "asha@example.com")
        self.app.people.give(local, "platform_admin", "*")
        from astraforge.accounts import Refused

        with self.assertRaisesRegex(Refused, "Sign in the way you did before"):  # and no second, empty account either
            self.sign_in()
        self.app.people.give(self.app.people.add_person("Ada", "ada@example.com"), "platform_admin", "*")
        self.app.people.set_status(local, "disabled")
        with self.assertRaisesRegex(Refused, "nobody has given you access"):  # a new account is no way around that
            self.sign_in()
        self.assertEqual(self.people(), ["Ada", "Asha local"])

    def test_two_people_without_the_expected_identifier_stay_two(self):
        """A provider that does not send the claim which matches provisioned people must never mix them up."""
        for choice in ("everyone", "mapped"):
            self.sso.save({**self.settings, "add_people": choice, "match_claim": "oid"}, self.provider)
            for missing in ({}, {"oid": None}, {"oid": ""}, {"oid": ["x"]}):
                with self.subTest(choice=choice, missing=missing):
                    who = []
                    for name in ("Lea", "Dev"):
                        sub = f"{name}-{choice}-{json.dumps(missing)}"
                        email = f"{abs(hash(sub))}@example.com"
                        self.idp.change = {"sub": sub, "name": name, "email": email, **missing}
                        who.append(self.sign_in())
                    self.assertEqual([w.name for w in who], ["Lea", "Dev"])
                    self.assertNotEqual(who[0].id, who[1].id)

    def test_only_provisioned_people_when_adding_is_off(self):
        self.sso.save({**self.settings, "add_people": False, "match_claim": "oid"}, self.provider)
        self.idp.change = {"oid": "o-1"}
        self.refused()
        known = self.app.people.add_person("Asha", "a@example.com", f"{self.provider}:o-1")
        self.assertEqual(self.sign_in().id, known)
        self.app.people.set_status(known, "disabled")
        self.refused()

    def test_a_provisioned_person_without_a_mapped_group_stays_out_where_only_groups_open_the_door(self):
        self.app.people.add_person("Ben", "ben@example.com", f"{self.provider}:o-2")
        self.idp.change = {"sub": "ben", "oid": "o-2", "email": "ben@example.com", "groups": []}
        for choice in ("nobody", "mapped"):
            with self.subTest(choice):
                self.sso.save({**self.settings, "add_people": choice, "match_claim": "oid"}, self.provider)
                self.refused()
        self.sso.save({**self.settings, "add_people": "everyone", "match_claim": "oid"}, self.provider)
        self.assertEqual(self.sign_in().name, "Ben")

    def test_somebody_with_an_account_hears_that_also_where_nobody_new_is_added(self):
        """It said only that nobody had given them access, and an administrator looked for the mistake in the wrong place."""
        self.app.people.add_person("Ben", "ben@example.com")
        self.idp.change = {"sub": "ben", "oid": "o-2", "email": "Ben@example.com", "groups": []}
        for choice in ("nobody", "mapped", "everyone"):
            with self.subTest(choice):
                self.sso.save({**self.settings, "add_people": choice}, self.provider)
                with self.assertRaisesRegex(Exception, "account with your address here already"):
                    self.sign_in()
        self.assertEqual(self.people().count("Ben"), 1)

    def test_too_many_entra_groups_is_explained(self):
        self.idp.change = {"groups": None, "_claim_names": {"groups": "src1"}}
        with self.assertRaisesRegex(AppError, "app roles"):
            self.sign_in()

    def test_nested_roles(self):
        self.sso.save({**self.settings, "claim": "realm_access.roles"}, self.provider)
        self.idp.change = {"groups": None, "realm_access": {"roles": ["devs"]}}
        self.assertTrue(self.sign_in())

    def test_settings_are_checked_and_the_secret_is_not_shown(self):
        self.assertNotIn("the-secret", json.dumps([self.sso.list(), self.app.history.list({})]))
        for change in (
            {"issuer": "http://login.example.com"},
            {"client_id": ""},
            {"claim": "a b"},
            {"mappings": [{"value": "x", "team": "missing", "role": "qa"}]},
            {"mappings": [{"value": "x", "team": "*", "role": "missing"}]},
        ):
            with self.subTest(change), self.assertRaises(AppError):
                self.sso.save({**self.settings, **change})
        with self.assertRaisesRegex(ServiceError, "issuer is"):
            self.sso.save({**self.settings, "issuer": ISSUER + "/other"})
        self.idp.config = {"token_endpoint": "http://login.example.com/token"}
        with self.assertRaises(ServiceError):
            self.sso.save(self.settings)
        self.idp.config = {}
        self.sign_in()
        self.sso.cache.clear()
        self.idp.config = {"issuer": "https://new.example.com"}
        with self.assertRaises(Conflict):
            self.sso.save({**self.settings, "issuer": "https://new.example.com"}, self.provider)

    def test_turning_a_provider_off_or_removing_it_ends_its_sessions(self):
        from astraforge.accounts import code_at

        browser = self.begin()
        session = self.sso.finish({"state": self.query["state"], "code": "c"}, browser, None)
        with self.assertRaisesRegex(Conflict, "No administrator could sign in"):
            self.sso.switch(self.provider, False)
        a = self.app.accounts
        step = a.begin_setup(a.setup_code(), "Ada", "ada@example.com", "correct horse battery staple")
        a.finish(step["ticket"], code_at(base64.b32decode(step["key"]), int(time.time() // 30)), "1.1.1.1")
        self.sso.switch(self.provider, False)
        self.assertIsNone(self.app.accounts.who(session))
        self.assertEqual(self.sso.public(), [])
        with self.assertRaises(AppError):
            self.begin()
        self.sso.remove(self.provider)
        self.assertEqual(self.app.db.rows("SELECT * FROM memberships WHERE source LIKE 'sso:%'"), [])

    def test_the_whole_way_through_the_server(self):
        self.assertEqual(
            json.loads(self.ask("GET", "/auth/look").body)["providers"], [{"id": self.provider, "name": "Company"}]
        )
        start = self.ask("POST", "/auth/sso/start", body={"provider": self.provider})
        trip = start.headers["Set-Cookie"]
        self.assertIn("SameSite=Lax", trip)
        query = urlsplit(json.loads(start.body)["url"]).query
        self.idp.nonce = parse_qs(query)["nonce"][0]
        state = parse_qs(query)["state"][0]
        self.assertEqual(self.ask("GET", "/auth/sso/callback", f"state={state}&code=c").status, 401)  # another browser
        start = self.ask("POST", "/auth/sso/start", body={"provider": self.provider})
        query = parse_qs(urlsplit(json.loads(start.body)["url"]).query)
        self.idp.nonce = query["nonce"][0]
        back = self.ask(
            "GET",
            "/auth/sso/callback",
            f"state={query['state'][0]}&code=c",
            cookie=start.headers["Set-Cookie"].split(";")[0],
        )
        self.assertEqual(back.status, 200, back.body)
        self.assertIn("SameSite=Strict", back.headers["Set-Cookie"])
        cookie = back.headers["Set-Cookie"].split(";")[0]
        self.assertEqual(json.loads(self.ask("GET", "/api/me", cookie=cookie).body)["name"], "Asha Rao")
        out = json.loads(self.ask("POST", "/auth/sign-out", cookie=cookie).body)
        self.assertTrue(out["next"].startswith(ISSUER + "/logout?client_id=client-1&post_logout_redirect_uri="))
        self.assertEqual(self.ask("GET", "/api/me", cookie=cookie).status, 401)

    def test_the_error_page_shows_no_text_from_the_address(self):
        page = self.ask("GET", "/auth/sso/callback", "state=x&error=%3Cscript%3E&error_description=%3Cimg%3E").body
        self.assertNotIn(b"<script>", page)
        self.assertNotIn(b"<img>", page)


if __name__ == "__main__":
    unittest.main()
