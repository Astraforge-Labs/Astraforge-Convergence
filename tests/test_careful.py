# SPDX-License-Identifier: AGPL-3.0-only
import json
import time

from astraforge import access
from astraforge.access import EVERYWHERE
from astraforge.careful import Sensitive, shape
from astraforge.errors import AppError, Forbidden, NotFound, ServiceError
from astraforge.github import apply_edits
from tests.support import openai_reply
from tests.test_people import PeopleCase

KEY = (
    "-----BEGIN "
    + "PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEF\nAASCBKcwggSjAgEAAoIBAQ\n-----END "
    + "PRIVATE KEY-----"
)
PLANTED = {  # what must be found, and the kind
    KEY: "key",
    KEY.split("-----END")[0]: "key",
    "AKIA" + "ABCDEFGHIJKLMNOP": "token",
    "ghp_" + "a1" * 18: "token",
    "abC8Q~" + "a1B2" * 8: "token",
    "eyJhbGciOiJIUzI1" + ".eyJzdWIiOiIxMjM0" + ".abcdefghijklmnop": "token",
    "password: Sommer2026!": "password",
    "my password is Karth1k#99, thanks": "password",
    '{"client_secret": "zu8-ab_99Xx"}': "password",
    "postgres://app:pa55wd@db/x": "password",
    "api_key='abc 123 def'": "password",
    "4111 1111 1111 1111": "card",
    "5500-0000-0000-0004": "card",
    "3400 000000 00009": "card",
    "DE89 3704 0044 0532 0130 00": "iban",
    "GB82WEST12345698765432 AND MORE": "iban",
    "123-45-6789": "person",
    "2341 2341 2346": "person",
    "ABCPE1234F": "person",
    "AB 12 34 56 C": "person",
}
HARMLESS = (
    "the password is wrong",
    "Password reset is needed",
    "password = os.environ['X']",
    "password=self.password",
    "password=getpass()",
    "secret: ${{ secrets.X }}",
    "password: <your password>",
    "password: changeme",
    "token=example",
    "1767139200000",
    "4111 1111 1111 1112",
    "build 20261231123456",
    "DE89 3704 0044 0532 0130 01",
    "PAY-1234",
    "2341 2341 2341",
    "555-0100",
    "https://example.com/a:b@c",
    'DO {"do": "ticket.move", "items": [7, 8], "to": "Done"}',
    "3f2504e0-4f89-41d3-9a0c-0305e82c3301",
)


class CarefulTests(PeopleCase):
    def setUp(self):
        super().setUp()
        self.net = self.online(lambda r: (200, openai_reply(self.says)))
        self.says = "Fine."
        self.lea, self.ada = (
            self.person("Lea", ("tech_lead", self.red)),
            self.person("Ada", ("platform_admin", EVERYWHERE)),
        )
        with access.acting_as(self.lea):
            self.model = self.add_model(context=32000, max_sensitivity="internal")
            self.chat = self.app.chat.create(self.model)["id"]
        self.careful = self.app.careful

    def rules(self, **data):
        with access.acting_as(self.ada):
            return self.careful.save(data)

    def send(self, text, **more):
        return list(
            self.call(
                self.lea, "POST", f"/api/conversations/{self.chat}/send", {"model": self.model, "text": text, **more}
            )
        )

    def test_nobody_has_to_choose_a_team_before_a_question(self):
        """A new person has their own place and one team, a manager has two teams, and an administrator has all."""
        with access.acting_as(self.ada):
            shared = self.add_model(context=32000, max_sensitivity="internal", team="*")
        control, model = self.app.models.control, self.app.models.get
        done = lambda who: {s["id"]: s["done"] for s in self.call(who, "GET", "/api/home")["steps"]}
        self.assertTrue(done(self.person("Kim", ("tech_lead", self.blue)))["model"])  # one for everyone counts
        new = self.person("New", ("member", access.OWN))
        dev = self.person("Dev", ("member", access.OWN), ("developer", self.red))
        two = self.person("Marc", ("manager", self.red), ("manager", self.blue))
        for who, teams in (
            (new, {access.OWN}),
            (dev, {self.red}),
            (two, {self.red, self.blue}),
            (self.ada, {EVERYWHERE}),
        ):
            with self.subTest(who.name):
                with access.acting_as(who):
                    self.assertIn(control.team_for(model(shared)), teams)
                    talk = self.app.chat.create(shared)["id"]
                asked = {"model": shared, "text": "How are you?"}
                said = list(self.call(who, "POST", f"/api/conversations/{talk}/send", asked))
                self.assertNotIn("error", json.dumps(said))
        with access.acting_as(self.ada):
            names = {r["team_name"] for r in control.usage()["rows"]}
            self.assertLessEqual({"The whole organization", "People without a team"}, names)  # she sets the limits
            control.set_limit(self.red, 1, None)
        with access.acting_as(two):  # one team has used up its month, and the other one has not
            self.assertEqual(control.team_for(model(shared)), self.blue)
        with access.acting_as(dev), self.assertRaisesRegex(Forbidden, "reached its AI limit"):
            control.allow(model(shared), control.team_for(model(shared)), "internal")

    def test_without_a_chosen_team_the_strictest_rule_of_all_teams_counts(self):
        two = self.person("Marc", ("manager", self.red), ("manager", self.blue))
        self.rules(rules={"card": {"action": "warn", "upto": "restricted"}}, teams={self.blue: {"card": "hide"}})
        text, hidden = "Card 4111 1111 1111 1111", self.careful.clean
        with access.acting_as(two):
            self.assertNotIn("4111", hidden(text, self.red, "internal")[0])
        with access.acting_as(two.within(self.red)):
            self.assertIn("4111", hidden(text, self.red, "internal")[0])

    def reached(self) -> str:
        return "".join(json.dumps(r["json"], ensure_ascii=False) for r in self.net.requests)

    def events(self, action):
        with access.acting_as(access.SYSTEM):
            return self.app.db.rows("SELECT * FROM activity WHERE event=?", action)

    def test_what_is_found_and_what_is_not(self):
        for text, kind in PLANTED.items():
            self.assertEqual([k for *_, k in self.careful.find(f"Look: {text}")], [kind], text)
        for text in HARMLESS:
            self.assertEqual(self.careful.find(text), [], text)

    def test_long_and_strange_text_is_quick(self):
        started = time.monotonic()
        for text in (
            "-----BEGIN PRIVATE " + "KEY-----",
            "1 ",
            "a",
            "DE89 ",
            "eyJa",
            "password ",
            "a.b.",
            "http://",
            "A1B2 ",
            "password:",
            "4",
            "- ",
        ):
            self.careful.find(text * (200_000 // len(text)))
        self.assertLess(time.monotonic() - started, 20)

    def test_a_hidden_value_reaches_no_model_and_is_not_kept(self):
        for text in (t for t, k in PLANTED.items() if k in ("key", "token", "password")):
            events = self.send(f"Look: {text}")
            self.assertTrue(events[0]["hidden"], text)
        reached = self.reached()
        with access.acting_as(self.lea):
            kept = json.dumps(self.app.chat.get(self.chat))
        for value in (
            "Sommer2026!",
            "Karth1k#99",
            "zu8-ab_99Xx",
            "pa55wd",
            "abc 123 def",
            "MIIEvQIBADAN",
            "AKIAABCDEF",
            "ghp_a1a1",
        ):
            self.assertNotIn(value, reached)
            self.assertNotIn(value, kept)
        self.assertIn("[password hidden]", reached)
        history = json.dumps(self.events("careful.found"))
        self.assertIn("a password", history)
        self.assertNotIn("Sommer", history)

    def test_a_card_number_goes_only_after_a_look(self):
        with self.assertRaises(Sensitive) as caught:
            self.send("Pay with 4111 1111 1111 1111")
        self.assertEqual(
            caught.exception.more["careful"],
            [{"kind": "card", "name": "a card number", "shape": "#### #### #### ####"}],
        )
        self.assertNotIn("4111", self.reached())
        self.send("Pay with 4111 1111 1111 1111", sure=True)
        self.assertIn("4111 1111 1111 1111", self.reached())
        self.assertEqual(len(self.events("careful.found")), 1)

    def test_files_old_messages_and_the_planning_help_are_looked_at_too(self):
        with access.acting_as(self.lea):
            file = self.app.files.add("notes.txt", b"The password: Sommer2026! and 4111 1111 1111 1111")["id"]
            project = self.app.projects.create({"name": "Pay", "team": self.red})["id"]
        with self.assertRaises(Sensitive):
            self.send("Read this", files=[file])
        self.send("Read this", files=[file], sure=True)
        self.rules(rules={"card": {"action": "hide"}})  # from now on also what stands in the chat already
        self.net.requests.clear()
        self.send("And now?")
        self.call(
            self.lea,
            "POST",
            f"/api/projects/{project}/assist",
            {"model": self.model, "question": "password: Sommer2026! card 4111 1111 1111 1111"},
        )
        self.assertIn("[card number hidden]", self.reached())
        self.assertNotIn("Sommer2026", self.reached())
        self.assertNotIn("4111 1111", self.reached())

    def test_an_answer_with_a_key_is_cleaned(self):
        self.says = f"Use this: {'AKIA' + 'ABCDEFGHIJKLMNOP'} and password: Example77"
        events = self.send("Hi")
        self.assertEqual(events[-2]["text"], "Use this: [access key or token hidden] and password: Example77")
        with access.acting_as(self.lea):
            self.assertNotIn("AKIA", json.dumps(self.app.chat.get(self.chat)))

    def test_the_level_of_the_model_and_the_team_count(self):
        self.rules(rules={"card": {"action": "block", "upto": "public"}}, teams={self.red: {"iban": "block"}})
        self.send("4111 1111 1111 1111")  # this model may see internal data, so the rule is not for it
        with self.assertRaisesRegex(Forbidden, "a bank account number"):
            self.send("DE89 3704 0044 0532 0130 00", sure=True)
        self.assertNotIn("DE89", self.reached())
        self.assertEqual(self.events("careful.stopped")[0]["result"], "a bank account number")

    def test_own_patterns_and_forms_that_are_none(self):
        self.rules(
            own=[{"name": "Employee number", "mask": "EMP-######"}],
            fine=["4111 1111 #### ####"],
            rules={"own:Employee number": {"action": "hide"}},
        )
        self.send("EMP-123456 paid 4111 1111 1111 1111, not EMP-1234567")
        self.assertIn("[Employee number hidden] paid 4111 1111 1111 1111, not EMP-1234567", self.reached())
        for bad in (
            {"own": [{"name": "x", "mask": "##"}]},
            {"own": [{"name": "", "mask": "####"}]},
            {"own": "x"},
            {"rules": {"card": {"action": "maybe"}}},
            {"teams": {"nothing": {}}},
            {"own": [{"name": "a", "mask": "####"}] * 2},
            {"fine": ["(a+)+$"]},
        ):
            with self.assertRaises(AppError):
                self.rules(**bad)
        with access.acting_as(self.lea):
            self.careful.wrong("card", "#### ####")
            with self.assertRaises(NotFound):
                self.careful.wrong("something", "x")
        self.assertEqual((self.events("careful.wrong")[0]["result"], shape("Ab1-ä9(")), ("#### ####", "@@#-@#@"))

    def test_a_weaker_rule_needs_a_second_person_and_a_stricter_one_does_not(self):
        bo = self.person("Bo", ("platform_admin", EVERYWHERE))
        self.assertIn("kinds", self.rules(rules={"card": {"action": "hide"}}))
        waits = self.rules(rules={"card": {"action": "off"}})["waits"]
        self.assertEqual(self.careful.rules()["rules"]["card"]["action"], "hide")
        with access.acting_as(bo):
            self.app.second.decide(waits, True)
        self.assertEqual(self.careful.rules()["rules"]["card"]["action"], "off")
        self.assertIn("waits", self.rules(fine=["####-####"]))
        self.assertIn("waits", self.rules(rules={"token": {"action": "hide", "upto": "public"}}))

    def test_sharing_looks_too(self):
        with access.acting_as(self.lea):
            make = lambda text: self.app.day.keep({"kind": "document", "title": "Notes", "content": {"text": text}})[
                "id"
            ]
            secret, card, clean = make('password: "Sommer 2026"'), make("4111 1111 1111 1111"), make("Nothing")
            with self.assertRaisesRegex(AppError, "Take it out"):
                self.app.day.share(secret, self.red, True)
            with self.assertRaises(Sensitive):
                self.app.day.share(card, self.red)
            self.app.day.share(card, self.red, True)
            self.app.day.share(clean, self.red)
            with self.assertRaisesRegex(AppError, "Take it out"):
                self.app.day.rewrite(clean, {"content": {"text": "password: Sommer2026"}, "version": 1})
            self.assertEqual(self.app.day.open(clean)["content"]["text"], "Nothing")

    def test_a_model_cannot_overwrite_what_was_hidden_from_it(self):
        edit = json.dumps([{"find": "a = 1", "replace": "a = 1\nkey = '[password hidden]'"}])
        with self.assertRaisesRegex(ServiceError, "hidden from the model"):
            apply_edits("a = 1", edit)
        self.assertEqual(apply_edits("[password hidden]\na = 1", edit).count("hidden"), 2)
        self.says = 'DO {"do": "list.add", "tasks": [{"text": "Use [password hidden]"}]}'
        self.send("Put it on my list")
        with access.acting_as(self.lea):
            self.assertEqual(self.app.db.rows("SELECT id FROM todos"), [])

    def test_only_who_sets_the_ai_rules_sees_them(self):
        for method in ("GET", "PUT"):
            with self.assertRaises(Forbidden):
                self.call(self.lea, method, "/api/careful", {})
