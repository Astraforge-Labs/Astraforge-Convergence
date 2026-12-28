# SPDX-License-Identifier: AGPL-3.0-only
import contextlib
import io
import json
import os
import tempfile
import time
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from astraforge import __version__, access, ed25519, server, updates
from astraforge.access import EVERYWHERE
from astraforge.errors import AppError, Forbidden, NotFound
from tests.support import AppCase
from tests.test_people import PeopleCase

PLANTED = ("ghp_planted0123456789", "Ada Lovelace", "ada@example.com")


class FeedbackTests(PeopleCase):
    def setUp(self):
        super().setUp()
        self.one, self.two, self.admin = self.person("One", ("developer", self.red)), self.person("Two", ("manager", self.blue)), self.person("Ada", ("platform_admin", EVERYWHERE))

    def test_votes_states_and_answers(self):
        box = self.app.feedback
        with access.acting_as(self.one):
            idea = box.add({"kind": "idea", "title": "<b>Bold</b>", "text": "<script>x</script>"})["id"]
        with access.acting_as(self.two):
            box.vote(idea, True)
            box.vote(idea, True)
            seen = box.list()[0]
            self.assertEqual((seen["title"], seen["votes"], seen["voted"], seen["own"], seen["author"]), ("<b>Bold</b>", 2, True, False, ""))
            with self.assertRaises(Forbidden):
                box.remove(idea)
        with access.acting_as(self.admin):
            box.review(idea, {"state": "planned", "answer": "Next month", "hidden": True})
            self.assertEqual(box.list()[0]["author"], "One")
        with access.acting_as(self.two):
            self.assertEqual(box.list(), [])
            with self.assertRaises(NotFound):
                box.vote(idea, True)
        with access.acting_as(self.one):
            self.assertEqual((box.list()[0]["state"], box.list()[0]["answer"]), ("planned", "Next month"))
            box.remove(idea)
            for bad in ({"kind": "rant", "title": "x"}, {"kind": "idea", "title": " "}):
                with self.assertRaises(AppError):
                    box.add(bad)

    def test_nothing_leaves_by_itself(self):
        with patch("astraforge.net._connection", side_effect=AssertionError("nothing may be sent")), access.acting_as(self.one):
            idea = self.app.feedback.add({"kind": "problem", "title": "T", "text": "text"})["id"]
            with access.acting_as(self.admin):
                draft = self.app.feedback.prepare(idea)
                self.assertNotIn("One", json.dumps(draft))
                url = self.app.feedback.link({"title": "A&B", "body": "x\ny"})["url"]
        self.assertTrue(url.startswith("https://github.com/Astraforge-Labs/") and "A%26B" in url)


class ErrorTests(AppCase):
    def test_a_failing_request_is_counted_without_its_content(self):
        def broken(*args):
            raise RuntimeError(" ".join(PLANTED))
        with patch.object(self.app.projects, "all", broken, create=True), patch.object(self.app.feedback, "list", broken), contextlib.redirect_stderr(io.StringIO()) as log:
            for _ in range(3):
                with self.assertRaises(RuntimeError):
                    server.dispatch(self.app, access.LOCAL_PERSON, "GET", "/api/feedback", {"note": PLANTED[0]})
        row = self.app.errors.list()[0]
        self.assertEqual((row["type"], row["side"], row["count"], row["admin"]), ("RuntimeError", "server", 3, 1))
        self.assertRegex(row["place"], r"^test_updates\.py:\d+$")
        self.clean(log.getvalue())

    def clean(self, more=""):
        with access.acting_as(access.SYSTEM):
            kept = json.dumps(self.app.db.rows("SELECT * FROM app_errors")) + more
        for text in PLANTED:
            for word in text.split():
                self.assertNotIn(word, kept)

    def test_the_browser_cannot_plant_text(self):
        for kind, place in ((PLANTED[0], PLANTED[1]), ("AdaLovelace", "ada.js:12"), ("TypeError", "ticket.js:12"), ("TypeError", "ghp_planted0123456789.js:1")):
            server.dispatch(self.app, access.LOCAL_PERSON, "POST", "/api/errors", {"type": kind, "place": place, "message": " ".join(PLANTED), "stack": PLANTED[0]})
        self.assertEqual({(r["type"], r["place"], r["count"]) for r in self.app.errors.list()}, {("Error", "unknown", 2), ("TypeError", "ticket.js:12", 1), ("TypeError", "unknown", 1)})
        self.clean()
        for _ in range(60):
            self.app.errors.from_browser({"type": "RangeError", "place": ""})
        self.assertLess(sum(r["count"] for r in self.app.errors.list()), 30)

    def test_jobs_count_and_old_groups_go(self):
        self.app.jobs.handlers["bad"] = lambda payload, job: {}[PLANTED[0]]
        self.app.jobs.add("bad", {})
        self.app.jobs.run(self.app.jobs.claim())
        self.assertEqual([(r["type"], r["side"]) for r in self.app.errors.list()], [("KeyError", "job")])
        with access.acting_as(access.SYSTEM):
            self.assertEqual(self.app.errors.clean(), {"removed": 0})
            with self.app.db.write() as db:
                db.execute("UPDATE app_errors SET hour=hour-721")
            self.assertEqual(self.app.errors.clean(), {"removed": 1})


class RolloutTests(PeopleCase):
    def setUp(self):
        super().setUp()
        self.updates = self.app.updates
        self.admin = self.person("Ada", ("platform_admin", EVERYWHERE))
        self.dev = self.person("Dev", ("developer", self.red))
        with access.acting_as(self.admin):
            self.updates.set_group(self.red, "early")
            self.updates.set_group(self.blue, "stable")

    def stage(self, feature, stage):
        with access.acting_as(self.admin):
            self.updates.set_feature(feature, stage)

    def test_a_feature_reaches_one_group_after_the_other(self):
        for stage, red, green, blue in (("off", 0, 0, 0), ("early", 1, 0, 0), ("standard", 1, 1, 0), ("stable", 1, 1, 1)):
            self.stage("rules", stage)
            with access.acting_as(self.admin):
                self.assertEqual([self.updates.on("rules", t) for t in (self.red, "another", self.blue)], [bool(x) for x in (red, green, blue)])
                may = self.updates.allowed("rules")
                self.assertEqual([may(t) for t in (self.red, "another", self.blue)], [bool(x) for x in (red, green, blue)])
        self.stage("sync", "off")
        with access.acting_as(self.dev):
            self.assertEqual(self.updates.features(), ["rules", "dashboards"])
            with self.assertRaisesRegex(Forbidden, "not turned on"):
                self.updates.need("sync", self.red)
        self.stage("dashboards", "off")
        with access.acting_as(self.dev):
            self.assertEqual(self.app.measures.scopes()["teams"], [])

    def errors(self, count, hours_ago):
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("INSERT INTO app_errors VALUES('E',?,'1','server','none',?,?,0)", (f"x.py:{hours_ago}", int((time.time() - hours_ago * 3600) // 3600), count))

    def watch(self, later=0):
        with access.acting_as(access.SYSTEM):
            return self.updates.watch(time.time() + later)["stopped"]

    def test_a_rise_of_errors_stops_the_rollout(self):
        self.stage("rules", "off")
        self.stage("rules", "early")
        for hour in range(2, 25):
            self.errors(2, hour)
        self.errors(5, 0)
        self.assertEqual(self.watch(), [])  # a few more are normal
        self.errors(40, -1)
        self.assertEqual(self.watch(3600), ["rules"])
        self.assertEqual(self.watch(3600), [])
        with access.acting_as(self.admin):
            feature = next(f for f in self.updates.page()["features"] if f["id"] == "rules")
            self.assertEqual(feature["stage"], "off")
            self.assertIn("Errors rose from", feature["stopped"])
            self.assertIn("was stopped", json.dumps(self.app.notices.list()))

    def test_errors_do_not_undo_a_step_back(self):
        self.stage("rules", "early")  # it was on for everyone, so this is a step back
        self.errors(500, 0)
        self.assertEqual(self.watch(), [])


class SignatureTests(unittest.TestCase):
    def test_the_examples_of_the_standard(self):
        for secret, public, message, sign in (
            ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60", "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "", "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
            ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb", "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72", "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
        ):
            secret, message = bytes.fromhex(secret), bytes.fromhex(message)
            self.assertEqual((ed25519.public(secret).hex(), ed25519.sign(secret, message).hex()), (public, sign))
            self.assertTrue(ed25519.valid(bytes.fromhex(public), message, bytes.fromhex(sign)))
            self.assertFalse(ed25519.valid(bytes.fromhex(public), message + b"x", bytes.fromhex(sign)))
            for at in (0, 31, 32, 63):
                self.assertFalse(ed25519.valid(bytes.fromhex(public), message, bytes(b ^ (i == at) for i, b in enumerate(bytes.fromhex(sign)))))

    @unittest.skipUnless(find_spec("cryptography"), "compares with the cryptography package")
    def test_it_agrees_with_another_library(self):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        for n in range(15):
            secret, message = os.urandom(32), os.urandom(n * 13)
            other = Ed25519PrivateKey.from_private_bytes(secret)
            key, sign = other.public_key().public_bytes_raw(), other.sign(message)
            self.assertEqual((ed25519.public(secret), ed25519.sign(secret, message)), (key, sign))
            broken = bytearray(sign)
            broken[n * 4 % 64] ^= 1 << n % 8
            try:
                other.public_key().verify(bytes(broken), message)
                right = True
            except InvalidSignature:
                right = False
            self.assertEqual(ed25519.valid(key, message, bytes(broken)), right)
        # A signature whose number was made larger by the order of the group is a copy and has to be refused.
        larger = sign[:32] + (int.from_bytes(sign[32:], "little") + ed25519.L).to_bytes(32, "little")
        self.assertFalse(ed25519.valid(key, message, larger))


class ReleaseTests(AppCase):
    def setUp(self):
        super().setUp()
        self.package = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.secret = os.urandom(32)
        self.make()
        self.enterContext(patch.dict(os.environ, {"ASTRAFORGE_RELEASE_KEYS": ed25519.public(self.secret).hex()}))

    def make(self, **about):
        (self.package / "app-9.9.9.whl").write_bytes(b"the app")
        (self.package / "parts.json").write_bytes(b"{}")
        (self.package / "release.json").write_text(json.dumps({"version": "9.9.9", "security": True, "deadline": "2020-01-01", **about}))
        with patch.dict(os.environ, {"ASTRAFORGE_RELEASE_PRIVATE_KEY": self.secret.hex()}), contextlib.redirect_stdout(io.StringIO()):
            updates.command("sign", self.package)

    def check(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            return updates.command("check", self.package), out.getvalue() + err.getvalue()

    def test_a_good_release_passes_and_a_changed_one_is_refused(self):
        self.assertEqual(self.check()[0], 0)
        changes = {
            "a changed file": lambda: (self.package / "app-9.9.9.whl").write_bytes(b"the bad app"),
            "one more file": lambda: (self.package / "extra.py").write_text("x"),
            "a missing file": lambda: (self.package / "parts.json").unlink(),
            "a changed list": lambda: (self.package / "release.json").write_text((self.package / "release.json").read_text().replace("9.9.9\"", "9.9.8\"")),
            "no signature": lambda: (self.package / "release.json.sig").unlink(),
            "another key": lambda: (self.package / "release.json.sig").write_text(ed25519.sign(os.urandom(32), (self.package / "release.json").read_bytes()).hex()),
            "an older version": lambda: self.make(version="0.0.1"),
            "a link": lambda: ((self.package / "parts.json").unlink(), (self.package / "parts.json").symlink_to("/etc/hostname")),
        }
        for name, change in changes.items():
            with self.subTest(name):
                for left in self.package.iterdir():
                    left.unlink()
                self.make()
                change()
                code, text = self.check()
                self.assertEqual(code, 1)
                self.assertIn("REFUSED", text)

    def test_the_app_knows_a_late_security_fix(self):
        listed, sign = (self.package / "release.json").read_text(), (self.package / "release.json.sig").read_text()
        with self.assertRaisesRegex(AppError, "not valid"):
            self.app.updates.tell(listed + " ", sign)
        known = self.app.updates.tell(listed, sign)
        self.assertEqual((known["version"], known["newer"], known["late"], known["security"]), ("9.9.9", True, True, True))
        self.assertIn("should have been installed", json.dumps(server.system(self.app)["problems"]))
        with patch.dict(os.environ, {"ASTRAFORGE_RELEASE_KEYS": ""}), self.assertRaisesRegex(AppError, "No key"):
            self.app.updates.tell(listed, sign)
        self.assertFalse(updates.newer(__version__, __version__))


if __name__ == "__main__":
    unittest.main()
