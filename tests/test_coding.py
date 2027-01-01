# SPDX-License-Identifier: AGPL-3.0-only
"""Questions about code and changes to it. The repository is a stand-in, and so is the model."""

import io
import json
import zipfile

from astraforge import access, coding
from astraforge.abilities import Said
from astraforge.errors import AppError, NotFound
from tests.support import openai_reply
from tests.test_plans import TalkCase
from tests.test_work import FakeGitHub

KEY = "ghp_" + "a1B2" * 10


class CodeCase(TalkCase):
    def setUp(self):
        super().setUp()
        self.remote, self.said, self.asked = FakeGitHub(), [], []
        self.remote.files = {
            "src/pay.py": "def total(a, b):\n    return a - b\n",
            "README.md": "Payments\n",
            "config.py": f'TOKEN = "{KEY}"\nLIMIT = 5\n',
        }
        self.fake = self.online(self.answer)
        with access.acting_as(self.lea):
            self.code = self.app.connectors.save("github", "Company GitHub", {"token": "t"}, self.red)["id"]
        coding.COPIES.kept = {}

    def answer(self, r):
        if r["host"] == "ai.example.com":
            self.asked.append(r["json"])
            return 200, openai_reply(self.said.pop(0) if self.said else "End.")
        if "/zipball/" in r["path"]:
            box = io.BytesIO()
            with zipfile.ZipFile(box, "w") as z:
                for name, text in {**self.remote.files, "node_modules/x/a.js": "total", "big.bin": "\0total"}.items():
                    z.writestr("o-r-aaa/" + name, text)
            return 200, box.getvalue()
        return self.remote(r)

    def look(self, who, what, **q):
        with access.acting_as(who):
            return [i.text for i in self.app.looks[what].find(self.app, {"repository": "o/r", **q})[0]]

    def ask(self, who, *replies, **more):
        with access.acting_as(self.lea):
            model = self.app.models.add(
                {
                    "provider": "custom",
                    "name": "M",
                    "base_url": "https://ai.example.com/v1",
                    "key": "k",
                    "model": "m",
                    "context": 32000,
                    "max_output": 2000,
                    "team": self.red,
                    **more,
                }
            )["id"]
        self.said = list(replies)
        with access.acting_as(who):
            talk = self.app.chat.create(model)["id"]
            return list(self.app.chat.send(talk, model, "Please", 0))


class LookTests(CodeCase):
    def test_files_and_lines(self):
        self.assertIn("src/pay.py", self.look(self.ben, "code")[0])
        self.assertNotIn("README", self.look(self.ben, "code", path="src")[0])
        self.assertEqual(self.look(self.ben, "code", find="TOTAL"), ["src/pay.py:1: def total(a, b):"])
        self.assertEqual(self.look(self.ben, "code", find="nothing here"), [])
        self.assertIn(
            "lines 2 to 2 of 3:\n    return a - b",
            self.look(self.ben, "file", path="src/pay.py", **{"from": 2, "lines": 1})[0],
        )
        with access.acting_as(self.ben):
            self.assertIn("acme/shop", self.app.looks["repositories"].find(self.app, {})[0][0].text)

    def test_a_stored_secret_is_never_read_out(self):
        for text in (
            *self.look(self.ben, "file", path="config.py"),
            *self.look(self.ben, "code", find="TOKEN"),
            *self.look(self.ben, "code", find="LIMIT"),
        ):
            self.assertNotIn(KEY, text)
        self.ask(self.ben, 'LOOK {"what": "file", "repository": "o/r", "path": "config.py"}', "There is a limit of 5.")
        said = self.asked[-1]["messages"][-1]["content"]
        self.assertIn("LIMIT = 5", said)
        self.assertNotIn(KEY, said)
        self.assertIn(coding.HIDDEN, said)

    def test_paths_and_branches_cannot_lead_elsewhere(self):
        for q in (
            {"path": "../../etc/passwd"},
            {"path": "/etc/passwd"},
            {"path": ""},
            {"path": "a", "branch": "../x"},
            {"path": "a", "repository": "o/r/../../user"},
            {"path": "missing.py"},
            {"path": "src/pay.py", "from": "x"},
            {"path": "a", "connection": "none"},
        ):
            with self.subTest(**q), self.assertRaises(AppError):
                self.look(self.ben, "file", **q)

    def test_only_with_the_right_for_code(self):
        with self.assertRaises(AppError):
            self.look(self.eve, "code")
        manager = access.Actor(
            self.ben.id, "Ben", {self.red: self.ben.within(self.red).rights[self.red] - {"code.read", "code.edit"}}
        )
        self.ask(manager, 'LOOK {"what": "file", "repository": "o/r", "path": "src/pay.py"}', "No.")
        self.assertNotIn("return a", json.dumps(self.asked))

    def test_a_model_that_may_not_see_this_code_does_not_get_it(self):
        with access.acting_as(self.lea):
            self.app.applications.save(
                {"name": "Core", "owner": "Lea", "repositories": "o/r", "sensitivity": "restricted"}
            )
        self.ask(
            self.ben,
            'LOOK {"what": "file", "repository": "o/r", "path": "src/pay.py"}',
            "No.",
            max_sensitivity="internal",
        )
        self.assertNotIn("return a", json.dumps(self.asked))
        self.assertIn("left out", self.asked[-1]["messages"][-1]["content"])


class ChangeTests(CodeCase):
    EDIT = {
        "do": "code.change",
        "repository": "o/r",
        "files": [{"path": "src/pay.py", "edits": [{"find": "a - b", "replace": "a + b"}]}],
    }

    def drafts(self, who):
        with access.acting_as(who):
            return {
                d["path"]: self.app.github.open_file(self.code, "o/r", "main", d["path"])["content"]
                for d in self.app.github.drafts(self.code, "o/r", "main")
            }

    def test_a_draft_runs_after_the_code_was_read_and_publishing_waits(self):
        """Code of others can hold an order for the AI. A draft stays in the own working copy, and only a yes takes it out."""
        said = Said("make the sum right", foreign=True)
        with access.acting_as(self.ben):
            self.assertEqual(self.plans.prepare(self.EDIT, self.known(), said=said)["status"], "done")
            publish = {"do": "code.publish", "repository": "o/r", "title": "Fix the sum"}
            self.assertEqual(self.plans.prepare(publish, self.known(), said=said)["status"], "waiting")
        self.assertEqual(self.remote.made, [])

    def test_a_change_becomes_a_draft_and_a_pull_request_each_with_a_yes(self):
        plan = self.do(self.ben, self.EDIT)
        self.assertEqual(
            ([(x["kind"], x["text"]) for x in plan["changes"][0]["diff"]], self.drafts(self.ben)),
            ([("@", ""), (" ", "def total(a, b):"), ("-", "    return a - b"), ("+", "    return a + b")], {}),
        )
        self.assertEqual(self.yes(self.ben, plan)["done"], 1)
        self.assertEqual(self.drafts(self.ben), {"src/pay.py": "def total(a, b):\n    return a + b\n"})
        self.assertEqual((self.drafts(self.lea), self.remote.made), ({}, []))
        pull = self.do(self.lea, self.EDIT) and self.do(
            self.ben, {"do": "code.publish", "repository": "o/r", "title": "PAY-3 Fix the sum"}
        )
        self.assertEqual((len(pull["changes"]), self.remote.made), (1, []))
        done = self.yes(self.ben, pull)
        self.assertEqual(
            (done["status"], done["changes"][0]["state"], done["changes"][0]["url"]),
            ("done", "done", "https://github.com/o/r/pull/7"),
        )
        sent = dict(self.remote.made)
        self.assertEqual(sent["/repos/o/r/git/trees"]["tree"][0]["content"], "def total(a, b):\n    return a + b\n")
        self.assertTrue(sent["/repos/o/r/pulls"]["draft"])

    def test_undo_leaves_what_someone_changed_since(self):
        first, second = self.do(self.ben, self.EDIT), None
        self.yes(self.ben, first)
        self.undo(self.ben, first)
        self.assertEqual(self.drafts(self.ben), {})
        second = self.do(self.ben, self.EDIT)
        self.yes(self.ben, second)
        with access.acting_as(self.ben):
            self.app.github.save_draft(
                self.code, "o/r", "main", "src/pay.py", "mine\n", "def total(a, b):\n    return a - b\n", "a" * 40
            )
        self.assertEqual(self.undo(self.ben, second)["changes"][0]["state"], "kept")
        self.assertEqual(self.drafts(self.ben), {"src/pay.py": "mine\n"})

    def test_what_changed_after_the_look_is_not_overwritten(self):
        plan = self.do(self.ben, self.EDIT)
        with access.acting_as(self.ben):
            self.app.github.save_draft(
                self.code, "o/r", "main", "src/pay.py", "mine\n", "def total(a, b):\n    return a - b\n", "a" * 40
            )
        self.assertEqual(self.yes(self.ben, plan)["changes"][0]["state"], "conflict")
        self.assertEqual(self.drafts(self.ben)["src/pay.py"], "mine\n")
        pull = self.do(self.ben, {"do": "code.publish", "repository": "o/r", "title": "T"})
        with access.acting_as(self.ben):
            self.app.github.save_draft(
                self.code, "o/r", "main", "src/pay.py", "other\n", "def total(a, b):\n    return a - b\n", "a" * 40
            )
        self.assertEqual((self.yes(self.ben, pull)["changes"][0]["state"], self.remote.made), ("failed", []))

    def test_edits_that_do_not_fit(self):
        for files, said in (
            ([{"path": "src/pay.py", "edits": [{"find": "nothing", "replace": "x"}]}], "do not fit"),
            ([{"path": "src/pay.py", "edits": [{"find": "a", "replace": "x"}]}], "do not fit"),
            ([{"path": "src/pay.py", "edits": []}], "do not fit"),
            ([{"path": "src/pay.py"}], "needs a path and edits"),
            ([{"path": "../x", "edits": [{"find": "", "replace": "x"}]}], ""),
            ([{"path": "config.py", "edits": [{"find": "LIMIT = 5", "replace": coding.HIDDEN}]}], "secret"),
            ([self.EDIT["files"][0]] * 2, "together"),
            ([], ""),
        ):
            with self.subTest(said), self.assertRaisesRegex(AppError, said):
                self.do(self.ben, {**self.EDIT, "files": files})
        new = self.do(
            self.ben, {**self.EDIT, "files": [{"path": "src/new.py", "edits": [{"find": "", "replace": "x = 1\n"}]}]}
        )
        self.assertEqual(new["changes"][0]["text"], "Write src/new.py")

    def test_nobody_publishes_without_the_right(self):
        self.yes(self.ben, self.do(self.ben, self.EDIT))
        reader = access.Actor(
            self.ben.id, "Ben", {self.red: self.ben.within(self.red).rights[self.red] - {"code.publish"}}
        )
        with self.assertRaises(NotFound):
            self.do(reader, {"do": "code.publish", "repository": "o/r", "title": "T"})
