# SPDX-License-Identifier: AGPL-3.0-only
import base64
import json
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from unittest.mock import patch

from astraforge import access
from astraforge.errors import AppError, Conflict, NotFound
from tests.support import AppCase

PASSWORD = "maple river quiet lantern"


@unittest.skipUnless(find_spec("argon2") and find_spec("cryptography"), "needs the server packages")
class AccountCase(AppCase):
    def setUp(self):
        super().setUp()
        from argon2 import PasswordHasher

        from astraforge import accounts

        self.module = accounts
        self.app.add_team_services("https://a.example.com")
        self.accounts = accounts.Accounts(
            self.app.db, self.app.vault, self.app.people, PasswordHasher(time_cost=1, memory_cost=64, parallelism=1)
        )
        self.app.accounts = self.app.sso.accounts = self.accounts
        self.clock = time.time()
        for target in ("astraforge.accounts.time.time",):
            fake = patch(target, side_effect=lambda: self.clock)
            fake.start()
            self.addCleanup(fake.stop)

    def code(self, key, steps=0):
        return self.module.code_at(base64.b32decode(key), int(self.clock // 30) + steps)

    def first(self, email="admin@example.com"):
        step = self.accounts.begin_setup(self.accounts.setup_code(), "Admin", email, PASSWORD)
        self.key = step["key"]
        self.session, self.codes = self.accounts.finish(step["ticket"], self.code(self.key), "c")
        self.clock += 60
        return self.accounts.who(self.session)


class AccountTests(AccountCase):
    def test_setup_makes_one_administrator_and_works_once(self):
        code = self.accounts.setup_code()
        with self.assertRaises(self.module.Refused):
            self.accounts.begin_setup("guess", "A", "a@example.com", PASSWORD)
        one, two = (self.accounts.begin_setup(code, n, f"{n}@example.com", PASSWORD) for n in ("one", "two"))
        self.accounts.finish(one["ticket"], self.code(one["key"]), "c")
        with self.assertRaises(Conflict):
            self.accounts.finish(two["ticket"], self.code(two["key"]), "c")
        self.assertIsNone(self.accounts.setup_code())
        self.assertEqual([p["name"] for p in self.app.people.everyone()], ["one"])

    def test_the_first_administrator_can_work(self):
        admin = self.first()
        self.assertTrue(admin.can("org.manage", access.EVERYWHERE))
        with access.acting_as(admin):
            self.assertEqual(self.accounts.mine()["recovery_codes"], 10)

    def test_a_person_sees_where_they_are_signed_in_and_ends_one(self):
        from astraforge.server import dispatch

        admin = self.first()
        other, foreign = (
            self.accounts.session(admin.id),
            self.accounts.session(self.app.people.add_person("Eve", "eve@example.com")),
        )
        self.accounts.who(foreign, "x")
        self.accounts.who(other, "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605 Safari/604.1")
        self.accounts.who(
            self.session, "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0"
        )
        rows = dispatch(self.app, admin, "GET", "/api/account", {})["sessions"]
        self.assertIn(("Safari on iPhone", False), {(r["device"], r["this"]) for r in rows})
        self.assertEqual(sum(r["this"] for r in rows), 1)
        self.assertNotIn("token_hash", rows[0])
        with access.acting_as(access.SYSTEM):
            hers = self.app.db.one("SELECT id FROM sessions WHERE token_hash=?", self.module.digest(foreign))["id"]
        for wrong in (hers, "", "0" * 32):
            with access.acting_as(admin), self.assertRaises(NotFound):
                self.accounts.end_one(wrong)
        dispatch(self.app, admin, "DELETE", "/api/account/sessions/" + next(r["id"] for r in rows if not r["this"]), {})
        self.assertEqual(
            (self.accounts.who(other), self.accounts.who(foreign).name, self.accounts.who(self.session).name),
            (None, "Eve", "Admin"),
        )

    def test_leaked_passwords_are_refused_without_asking_anyone(self):
        import hashlib
        import tempfile

        self.assertTrue(self.module.leaked("1234567890Qwerty"))
        self.assertFalse(self.module.leaked(PASSWORD, {}))
        words = [f"word number {n}" for n in range(300)]
        lines = sorted(hashlib.sha1(w.encode()).hexdigest().upper() + f":{n}" for n, w in enumerate(words))
        for end in ("\n", "\r\n"):
            with tempfile.NamedTemporaryFile("w", newline="", suffix=".txt") as file:
                file.write(end.join(lines) + end)
                file.flush()
                env = {"ASTRAFORGE_LEAKED": file.name}
                self.assertEqual([w for w in words if not self.module.leaked(w, env)], [])
                self.assertEqual([w for w in range(300) if self.module.leaked(f"another {w}", env)], [])
        self.assertFalse(self.module.leaked("x", {"ASTRAFORGE_LEAKED": "/nowhere"}))
        with patch.object(self.module, "leaked", return_value=True), self.assertRaisesRegex(AppError, "stolen"):
            self.accounts.begin_setup(self.accounts.setup_code(), "A", "a@example.com", PASSWORD)

    def test_every_refusal_looks_the_same(self):
        self.first()
        answers = set()
        for email, password, code in (
            ("nobody@example.com", PASSWORD, "123456"),
            ("admin@example.com", "wrong", self.code(self.key)),
            ("admin@example.com", PASSWORD, "000000"),
            ("admin@example.com", PASSWORD, ""),
            ("", "", ""),
            ("admin@example.com", None, None),
        ):
            with self.assertRaises(self.module.Refused) as refused:
                self.accounts.sign_in(email, password, code, f"client {email} {password} {code}")
            answers.add((refused.exception.status, str(refused.exception)))
        self.assertEqual(len(answers), 1)

    def test_a_missing_account_takes_the_same_work(self):
        self.first()
        checked = []
        check = self.accounts._password_is
        self.accounts._password_is = lambda stored, password: checked.append(stored) or check(stored, password)
        for email in ("nobody@example.com", "admin@example.com"):
            with self.assertRaises(self.module.Refused):
                self.accounts.sign_in(email, "x", "1", "c")
        self.assertEqual(len(checked), 2)
        self.assertEqual(checked[0].split("$")[:4], checked[1].split("$")[:4])  # the same settings, so the same time

    def test_a_code_works_once_also_at_the_same_moment(self):
        self.first()
        code = self.code(self.key)

        def attempt(n):
            try:
                return bool(self.accounts.sign_in("Admin@Example.com ", PASSWORD, code, f"c{n}"))
            except AppError:
                return False

        with ThreadPoolExecutor(6) as pool:
            self.assertEqual(sum(pool.map(attempt, range(6))), 1)
        self.clock += 5
        self.assertFalse(attempt(9))

    def test_codes_from_long_ago_or_later_are_refused_and_small_clock_differences_are_fine(self):
        self.first()
        for steps, works in ((-3, False), (3, False), (-1, True)):
            self.clock += 300
            try:
                self.accounts.sign_in("admin@example.com", PASSWORD, self.code(self.key, steps), f"c{steps}")
                self.assertTrue(works, steps)
            except self.module.Refused:
                self.assertFalse(works, steps)

    def test_recovery_codes_work_once_and_are_stored_as_hashes(self):
        self.first()
        with access.acting_as(access.SYSTEM):
            stored = json.dumps(
                self.app.db.rows("SELECT * FROM recovery_codes")
                + self.app.db.rows("SELECT * FROM credentials")
                + self.app.db.rows("SELECT * FROM sessions")
            )
        for secret in (*self.codes, self.codes[0].replace("-", ""), PASSWORD, self.session, self.key):
            self.assertNotIn(secret, stored)
        self.assertTrue(self.accounts.sign_in("admin@example.com", PASSWORD, self.codes[0].upper(), "c"))
        with self.assertRaises(self.module.Refused):
            self.accounts.sign_in("admin@example.com", PASSWORD, self.codes[0], "c")

    def test_attempts_are_limited_and_recover(self):
        self.first()
        for _ in range(5):
            with self.assertRaises(self.module.Refused):
                self.accounts.sign_in("admin@example.com", "wrong", "1", "thief")
        with self.assertRaises(self.module.TooMany):
            self.accounts.sign_in("admin@example.com", PASSWORD, self.code(self.key), "thief")
        self.assertTrue(
            self.accounts.sign_in("admin@example.com", PASSWORD, self.code(self.key), "owner")
        )  # another address is not locked out
        for n in range(5):
            with self.assertRaises(self.module.Refused):
                self.accounts.sign_in("nobody@example.com", "x", "1", "other")
        with self.assertRaises(self.module.TooMany):  # the limit does not show whether the account exists
            self.accounts.sign_in("nobody@example.com", "x", "1", "other")
        self.clock += 901
        self.assertTrue(self.accounts.sign_in("admin@example.com", PASSWORD, self.code(self.key), "thief"))

    def test_sessions_change_end_and_expire(self):
        admin = self.first()
        old = self.session
        new = self.accounts.sign_in("admin@example.com", PASSWORD, self.code(self.key), "c", old)
        self.assertNotEqual(old, new)
        self.assertIsNone(self.accounts.who(old))
        for _ in range(3):
            self.clock += 25 * 60
            self.assertEqual(self.accounts.who(new).id, admin.id)
        self.clock += 31 * 60
        self.assertIsNone(self.accounts.who(new))  # idle
        new = self.accounts.sign_in("admin@example.com", PASSWORD, self.code(self.key), "c")
        for _ in range(8 * 3 - 1):
            self.clock += 20 * 60
            self.accounts.who(new)
        self.assertIsNotNone(self.accounts.who(new))
        self.clock += 21 * 60
        self.assertIsNone(self.accounts.who(new))  # eight hours in total
        self.assertIsNone(self.accounts.who("guess"))
        self.assertIsNone(self.accounts.who(None))

    def join(self, name):
        with access.acting_as(self.first()):
            secret = self.app.people.invite(
                name, f"{name}@example.com", "developer", self.app.people.add_team(name, None)["id"]
            )["secret"]
        step = self.accounts.begin_join(secret, PASSWORD)
        return step, *self.accounts.finish(step["ticket"], self.code(step["key"]), "c")

    def test_an_invited_person_joins_and_a_disabled_one_is_out_at_once(self):
        step, session, _ = self.join("asha")
        who = self.accounts.who(session)
        self.assertTrue(who.can("code.edit"))
        self.app.people.set_status(who.id, "disabled")
        self.assertIsNone(self.accounts.who(session))
        self.app.people.set_status(who.id, "active")
        self.assertIsNone(self.accounts.who(session))  # the old session does not come back
        self.app.people.set_status(who.id, "disabled")
        self.clock += 60
        with self.assertRaises(self.module.Refused):
            self.accounts.sign_in("asha@example.com", PASSWORD, self.code(step["key"]), "c")

    def test_a_reset_link_replaces_everything_once(self):
        step, session, codes = self.join("asha")
        who = self.accounts.who(session)
        first, second = self.accounts.make_reset(who.id)["secret"], self.accounts.make_reset(who.id)["secret"]
        with self.assertRaises(NotFound):
            self.accounts.begin_reset(first, PASSWORD)  # a newer link replaces it
        new = self.accounts.begin_reset(second, "orbit copper meadow whistle")
        self.assertIsNotNone(self.accounts.who(session))  # nothing changes until the reset is finished
        self.accounts.finish(new["ticket"], self.code(new["key"]), "c")
        self.assertIsNone(self.accounts.who(session))
        self.clock += 60
        for password, code in (
            (PASSWORD, self.code(new["key"])),
            ("orbit copper meadow whistle", self.code(step["key"])),
            ("orbit copper meadow whistle", codes[0]),
        ):
            with self.assertRaises(self.module.Refused):
                self.accounts.sign_in("asha@example.com", password, code, password + code)
        self.assertTrue(
            self.accounts.sign_in("asha@example.com", "orbit copper meadow whistle", self.code(new["key"]), "c")
        )
        with self.assertRaises(NotFound):
            self.accounts.begin_reset(second, PASSWORD)

    def test_changing_the_password_needs_both_factors_and_ends_all_sessions(self):
        admin = self.first()
        with access.acting_as(admin):
            with self.assertRaises(AppError):
                self.accounts.change_password("wrong", "orbit copper meadow whistle", self.code(self.key), "c")
            with self.assertRaises(AppError):
                self.accounts.change_password(PASSWORD, "orbit copper meadow whistle", "000000", "c")
            self.accounts.change_password(PASSWORD, "orbit copper meadow whistle", self.code(self.key), "c")
        self.assertIsNone(self.accounts.who(self.session))

    def test_weak_passwords(self):
        for password in (
            "short",
            "aaaaaaaaaaaaaa",
            "Password123456!",
            "astraforge rocks",
            "admin-user-2026xx",
            "x" * 300,
            None,
        ):
            with self.subTest(password), self.assertRaises(AppError):
                self.accounts._new_password(password, "admin.user@example.com")

    def test_an_enrolment_ends_after_its_time_and_after_wrong_codes(self):
        step = self.accounts.begin_setup(self.accounts.setup_code(), "A", "a@example.com", PASSWORD)
        for _ in range(5):
            with self.assertRaises(self.module.Refused):
                self.accounts.finish(step["ticket"], "000000", "c")
        with self.assertRaises(self.module.TooMany):
            self.accounts.finish(step["ticket"], self.code(step["key"]), "c")
        self.clock += 901
        with self.assertRaises(NotFound):
            self.accounts.finish(step["ticket"], self.code(step["key"]), "c")
        with access.acting_as(access.SYSTEM):
            self.accounts.clean()
            self.assertEqual(self.app.db.rows("SELECT ref FROM secrets WHERE ref LIKE 'enrol-%'"), [])


@unittest.skipUnless(find_spec("argon2") and find_spec("waitress"), "needs the server packages")
class GateTests(AccountCase):
    def setUp(self):
        super().setUp()
        from astraforge import teamserver, web

        self.web, self.gate = web, teamserver.TeamGate(self.app, teamserver.Settings("https://a.example.com"))

    def ask(self, method, path, body=None, cookie=None, origin="https://a.example.com"):
        raw = json.dumps(body or {}).encode()
        headers = {
            "host": "a.example.com",
            "origin": origin,
            "content-type": "application/json",
            "content-length": str(len(raw)),
            "cookie": f"__Host-astraforge={cookie}" if cookie else "",
        }
        return self.web.respond(
            self.app, self.gate, self.web.Request(method, path, "", headers, lambda n: raw, "198.51.100.1")
        )

    def test_the_whole_way_in_and_out(self):
        self.assertIn(b"signin.js", self.ask("GET", "/").body)
        step = json.loads(
            self.ask(
                "POST",
                "/auth/setup",
                {"secret": self.accounts.setup_code(), "name": "A", "email": "a@example.com", "password": PASSWORD},
            ).body
        )
        done = self.ask("POST", "/auth/finish", {"ticket": step["ticket"], "code": self.code(step["key"])})
        cookie = done.headers["Set-Cookie"]
        self.assertEqual(cookie.split("; ")[1:], ["HttpOnly", "SameSite=Strict", "Path=/", "Secure"])
        token = cookie.split("; ")[0].split("=", 1)[1]
        self.assertEqual(json.loads(self.ask("GET", "/api/me", cookie=token).body)["name"], "A")
        self.assertIn(b"app.js", self.ask("GET", "/", cookie=token).body)
        self.assertIn("Max-Age=0", self.ask("POST", "/auth/sign-out", cookie=token).headers["Set-Cookie"])
        self.assertEqual(self.ask("GET", "/api/me", cookie=token).status, 401)

    def test_nothing_else_is_public(self):
        for path in (
            "/api/me",
            "/api/projects",
            "/index.html",
            "/js/app.js",
            "/js/orchestrator.js",
            "/source.zip",
            "/api/none",
        ):
            self.assertEqual(self.ask("GET", path).status, 401, path)
        self.assertEqual(self.ask("POST", "/", {}).status, 404)
        for path in self.gate.PUBLIC:
            self.assertEqual(self.ask("GET", path).status, 200, path)
        self.app.db.set_setting("appearance", json.dumps({"name": "Acme", "brand": "#112233", "secret": "x"}))
        self.assertEqual(
            json.loads(self.ask("GET", "/auth/look").body), {"name": "Acme", "brand": "#112233", "providers": []}
        )

    def test_another_website_cannot_sign_someone_in_or_out(self):
        for path in ("/auth/sign-in", "/auth/sign-out", "/auth/setup", "/auth/finish"):
            for origin in ("https://evil.example", "null", None):
                self.assertEqual(self.ask("POST", path, origin=origin).status, 403, path)
        self.assertEqual(self.ask("GET", "/auth/sign-out").status, 404)
