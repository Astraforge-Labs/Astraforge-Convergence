# SPDX-License-Identifier: AGPL-3.0-only
"""What each kind of person can do through the chat beyond tickets: boards, freezes, applications, sharing, colleagues."""

import json

from astraforge import access
from astraforge.errors import AppError, Forbidden, Missing
from tests import test_plans
from tests.test_ask import SARIF


class MoreActions(test_plans.YesTests.__base__):
    def run_(self, who, data, known=None):
        with access.acting_as(who):
            plan = self.app.plans.prepare(data, known or {})
            self.assertEqual(plan["status"], "waiting")
            return self.app.plans.yes(plan["id"])

    def undo(self, who, plan):
        with access.acting_as(who):
            self.assertEqual(self.app.plans.undo(plan["id"])["status"], "undone")

    def look(self, who, what, **q):
        with access.acting_as(who):
            items, total = self.app.looks[what].find(self.app, {**q, "offset": 0})
            return [i.text for i in items]

    def board(self):
        with access.acting_as(self.lea):
            return [s["name"] for s in self.app.projects.get(self.project)["design"]["states"]]

    def test_a_board_gets_and_loses_a_column(self):
        before = self.board()
        plan = self.run_(
            self.lea,
            {
                "do": "board.change",
                "project": "Payments",
                "add": [{"name": "Testing", "after": "In progress"}],
                "rename": {"Done": "Finished"},
            },
        )
        self.assertEqual(plan["done"], 1, plan)
        now = self.board()
        self.assertEqual(now.index("Testing"), before.index("In progress") + 1)
        self.assertIn("Finished", now)
        self.undo(self.lea, plan)
        self.assertEqual(self.board(), before)
        with self.assertRaisesRegex(AppError, "Move them first"), access.acting_as(self.lea):
            held = next(
                s["name"] for s in self.app.projects.get(self.project)["design"]["states"] if s["category"] == 0
            )
            self.app.plans.prepare({"do": "board.change", "project": "Payments", "remove": [held]}, {})

    def test_a_project_gets_another_name(self):
        plan = self.run_(self.lea, {"do": "project.change", "project": "Payments", "name": "Money"})
        self.assertTrue(self.app.db.one("SELECT 1 AS ok FROM projects WHERE name='Money' AND id=?", self.project))
        self.undo(self.lea, plan)
        self.assertTrue(self.app.db.one("SELECT 1 AS ok FROM projects WHERE name='Payments' AND id=?", self.project))

    def test_a_freeze_in_the_time_of_the_person(self):
        with access.acting_as(self.lea):
            plan = self.app.plans.prepare(
                {
                    "do": "freeze.add",
                    "name": "Holidays",
                    "starts": "2031-12-20",
                    "ends": "2031-12-31",
                    "environment": "Live",
                },
                {},
                330,
            )
            self.app.plans.yes(plan["id"])
            row = self.app.db.one("SELECT starts,ends FROM freezes WHERE name='Holidays'")
        self.assertEqual((row["starts"] + 330 * 60) % 86400, 0)  # midnight where the person is
        self.assertTrue(any("Holidays" in x and "Live" in x for x in self.look(self.lea, "environments")))
        ended = self.run_(self.lea, {"do": "freeze.end", "name": "Holidays"})
        self.assertEqual(ended["done"], 1)

    def test_an_application_changes_only_what_was_said(self):
        with access.acting_as(self.lea):
            made = self.app.applications.save(
                {"name": "Till", "repositories": "acme/till", "importance": 2, "owner": "Ben"}
            )["id"]
        plan = self.run_(self.lea, {"do": "application.change", "application": "Till", "set": {"owner": "Lea"}})
        with access.acting_as(self.lea):
            now = self.app.applications.get(made)
            self.assertEqual((now["owner"], now["repositories"], now["importance"]), ("Lea", ["acme/till"], 2))
        self.undo(self.lea, plan)
        with access.acting_as(self.lea):
            self.assertEqual(self.app.applications.get(made)["owner"], "Ben")

    def test_a_scan_from_an_attached_file(self):
        with access.acting_as(self.lea):
            file = self.app.files.add("scan.sarif", json.dumps(SARIF).encode())["id"]
        plan = self.run_(
            self.lea,
            {"do": "scan.import", "file": 1, "repository": "acme/new", "branch": "main"},
            {1: ["upload", file]},
        )
        self.assertEqual(plan["done"], 1, plan)
        self.assertTrue(self.app.db.one("SELECT 1 AS ok FROM scans WHERE repo='acme/new'"))
        with access.acting_as(self.ben), self.assertRaises(AppError):  # the file of someone else
            self.app.plans.prepare({"do": "scan.import", "file": 1, "repository": "acme/new"}, {1: ["upload", file]})

    def test_a_document_is_shared_and_taken_back(self):
        with access.acting_as(self.lea):
            self.app.day.keep({"kind": "document", "title": "Notes of today", "content": {"text": "Hello"}})
            team = next(t["name"] for t in self.app.people.structure()["teams"] if self.lea.can("work.edit", t["id"]))
        plan = self.run_(self.lea, {"do": "made.share", "item": "Notes of today", "team": team})

        def shared():
            with access.acting_as(self.lea):
                return self.app.db.one("SELECT shared FROM made WHERE title='Notes of today'")["shared"]

        self.assertEqual(shared(), 1)
        self.undo(self.lea, plan)
        self.assertEqual(shared(), 0)

    def test_the_own_day(self):
        plan = self.run_(self.lea, {"do": "day.change", "from": 7, "to": 15, "level": "ask"})
        with access.acting_as(self.lea):
            now = self.app.day.settings()
            self.assertEqual((now["from"], now["to"], now["level"]), (7, 15, "ask"))
            with self.assertRaisesRegex(AppError, "Only the person lets the AI do more"):
                self.app.plans.prepare({"do": "day.change", "level": "auto"}, {})
        self.undo(self.lea, plan)

    def test_who_is_in_the_team(self):
        found = self.look(self.lea, "people")
        self.assertTrue(any("Ben Cole" in x for x in found))
        self.assertFalse(any("@" in x for x in found))  # no address
        self.assertFalse(any(x.startswith("Eve ") for x in found))  # another team

    def test_an_unclear_name_is_a_question(self):
        with access.acting_as(self.lea), self.assertRaises(Missing) as found:
            self.app.plans.prepare({"do": "environment.lock", "environment": "nowhere", "reason": "x"}, {})
        self.assertIn("Which environment do you mean", found.exception.ask)

    def test_whoever_may_only_read_still_has_an_own_list(self):
        reader = access.Actor(
            self.ben.id, self.ben.name, {t: frozenset({"app.use", "model.use", "work.read"}) for t in self.ben.rights}
        )
        with access.acting_as(reader):
            self.assertIn("list.add", self.app.plans.able())
            self.assertNotIn("ticket.comment", self.app.plans.able())
            self.app.plans.yes(self.app.plans.prepare({"do": "list.add", "text": "Read the report"}, {})["id"])
            with self.assertRaises(Forbidden):
                self.app.plans.prepare({"do": "ticket.create", "project": "Payments", "title": "x"}, {})

    def test_test_results_and_a_plan_from_attached_files(self):
        from tests.test_security import JUNIT, plan

        commit = "a" * 40
        with access.acting_as(self.lea):
            tests = self.app.files.add("junit.xml", JUNIT.encode())["id"]
            infra = self.app.files.add("plan.json", plan().encode())["id"]
        known = {1: ["upload", tests], 2: ["upload", infra]}
        done = self.run_(
            self.lea, {"do": "tests.import", "file": 1, "repository": "acme/shop", "commit": commit}, known
        )
        self.assertEqual(done["done"], 1, done)
        self.assertTrue(self.app.db.one("SELECT 1 AS ok FROM test_runs WHERE repo='acme/shop' AND failed>0"))
        ask = {"do": "review.ask", "title": "New network", "repository": "acme/shop", "file": 2}
        with access.acting_as(self.lea), self.assertRaises(Missing) as found:
            self.app.plans.prepare({**ask, "commit": "abc1234"}, known)
        self.assertIn("40", found.exception.ask)
        done = self.run_(self.lea, {**ask, "commit": commit}, known)
        self.assertEqual(done["done"], 1, done)
        self.assertEqual(self.app.db.one("SELECT state FROM changes WHERE title='New network'")["state"], "asked")

    def test_this_chat_gets_a_name_and_a_folder(self):
        with access.acting_as(self.lea):
            chat = self.app.chat.create(None)["id"]
            for data in ({"do": "chat.name", "name": "Payments"}, {"do": "chat.folder", "folder": "Money"}):
                plan = self.app.plans.prepare(data, {}, conversation=chat)
                self.assertEqual(self.app.plans.yes(plan["id"])["done"], len(plan["changes"]), data)
            now, folder = self.app.chat.get(chat), self.app.chat.folders()[0]
            self.assertEqual((now["title"], now["folder_id"], folder["name"]), ("Payments", folder["id"], "Money"))
            again = self.app.plans.prepare({"do": "chat.folder", "folder": "money"}, {}, conversation=chat)
            self.assertEqual(len(again["changes"]), 1)  # the same folder, not a second one
            self.app.plans.undo(plan["id"])
            self.assertIsNone(self.app.chat.get(chat)["folder_id"])

    def test_own_files(self):
        with access.acting_as(self.lea):
            file = self.app.files.add("old.txt", b"Hello")["id"]
        self.run_(self.lea, {"do": "file.name", "file": "old.txt", "name": "Greeting"})
        with access.acting_as(self.lea):
            self.assertEqual(self.app.files.get(file)["name"], "Greeting.txt")
        with access.acting_as(self.ben), self.assertRaises(AppError):  # not a file of Ben
            self.app.plans.prepare({"do": "file.remove", "file": "Greeting.txt"}, {})
        self.run_(self.lea, {"do": "file.remove", "file": "greeting"})
        with access.acting_as(self.lea):
            self.assertEqual(self.app.files.list(), [])

    def test_only_whoever_runs_the_organization_adds_a_team(self):
        with access.acting_as(self.ben), self.assertRaises(AppError):
            self.app.plans.prepare({"do": "team.create", "name": "Mobile"}, {})
