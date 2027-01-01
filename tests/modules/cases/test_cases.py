# SPDX-License-Identifier: AGPL-3.0-only
import io
import json
import time
import unittest
import zipfile
from unittest.mock import patch

from astraforge import access
from astraforge.access import EVERYWHERE
from astraforge.errors import AppError, Conflict, Forbidden, NotFound
from astraforge.rowrules import WATCHED
from tests.modules import need
from tests.test_people import PeopleCase

DAY = 86400


class Both(PeopleCase):
    def setUp(self):
        need("cases")
        super().setUp()
        self.ira, self.lee = (
            self.person("Ira", ("investigator", EVERYWHERE)),
            self.person("Lee", ("investigator", EVERYWHERE)),
        )
        self.sam, self.ann = self.person("Sam", ("tech_lead", self.red)), self.person("Ann", ("tech_lead", self.blue))
        self.holds, self.cases = self.app.part("cases").holds, self.app.part("cases").cases
        self.pg = self.app.db.shared

    def everything(self, sql, *args):
        with access.acting_as(access.SYSTEM):
            return self.app.db.rows(sql, *args)

    def write(self, sql, *args):
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute(sql, args)

    def talk(self, who, *said, at=None):
        with access.acting_as(who):
            chat = self.app.chat.create(None)["id"]
            with self.app.db.write() as db:
                for n, text in enumerate(said):
                    db.execute(
                        "INSERT INTO messages(conversation_id,role,content,created) VALUES(?,?,?,?)",
                        (chat, "assistant" if n % 2 else "user", text, at or time.time()),
                    )
        return chat

    def hold(self, target, kind="person", agree=True, **more):
        with access.acting_as(self.ira):
            made = self.holds.start({"kind": kind, "target": target, "reason": "A court asked", **more})
        if agree:
            with access.acting_as(self.lee):
                self.app.second.decide(made["waits"], True)
        return made

    def case(self, *people, **more):
        with access.acting_as(self.ira):
            waits = self.cases.ask(
                {
                    "title": "Leak",
                    "reason": "A report",
                    "people": [p.id for p in people],
                    "first": "2020-01-01",
                    "last": "2100-01-01",
                    **more,
                }
            )["waits"]
        with access.acting_as(self.lee):
            return self.app.second.decide(waits, True)["id"]


class HoldTests(Both):
    def setUp(self):
        super().setUp()
        if not self.pg:
            self.skipTest("the database of the server keeps the copies")

    def kept(self, kind=None):
        return [
            (r["kind"], json.loads(r["data"]))
            for r in self.everything("SELECT kind,data FROM held_copies ORDER BY id")
            if kind in (None, r["kind"])
        ]

    def test_nothing_of_a_person_on_hold_is_gone_whatever_deletes_it(self):
        chat, other = self.talk(self.sam, "The plan is secret", "Fine"), self.talk(self.ann, "Not on hold")
        with access.acting_as(self.sam):
            day = self.app.day
            made = day.keep({"kind": "document", "title": "Notes", "content": {"text": "First words"}})["id"]
            todo, event = (
                day.add({"text": "Burn it"})["id"],
                day.add_event({"title": "Meet", "starts": 2e9, "ends": 2e9 + 60})["id"],
            )
            memory, file = day.remember("I like tea")["id"], self.app.files.add("a.txt", b"the content")["id"]
        self.hold(self.sam.id)
        with access.acting_as(self.sam):
            day.rewrite(made, {"content": {"text": "Other words"}, "version": 1})
            day.change(todo, {"text": "Read it"})
            for item in (day.discard(made), day.remove(todo), day.remove_event(event)):
                self.app.bin.discard(item)
            day.forget(memory)
            self.app.chat.delete(chat)
            self.app.files.remove(file)
        with access.acting_as(self.ann):
            self.app.chat.delete(other)
        kept = self.kept()
        text = json.dumps(kept)
        for words in (
            "The plan is secret",
            "Fine",
            "First words",
            "Other words",
            "Burn it",
            "Read it",
            "Meet",
            "I like tea",
            "a.txt",
        ):
            self.assertIn(words, text)
        self.assertNotIn("Not on hold", text)
        stored = next(d["stored_id"] for k, d in kept if k == "files")
        self.app.store.clean(time.time() + 10 * DAY)
        self.assertEqual(self.app.store.get(stored), b"the content")

    def test_retention_and_leaving_do_not_reach_it_either(self):
        self.talk(self.sam, "Old words")
        self.hold(self.sam.id)
        self.write("UPDATE conversations SET updated=1")
        with access.acting_as(access.LOCAL_PERSON):
            self.app.keep.save({"chats": 7})
        self.app.keep.clean()
        self.assertEqual(len(self.everything("SELECT id FROM conversations")), 1)  # the rule leaves it alone
        self.write("UPDATE people SET status='disabled' WHERE id=?", self.sam.id)
        with access.acting_as(access.SYSTEM):
            self.app.day.clean(time.time() + 1)
            self.app.day.clean(time.time() + 4000 * DAY)
        self.assertEqual(
            [d["content"] for k, d in self.kept("messages")]
            or [r["content"] for r in self.everything("SELECT content FROM messages")],
            ["Old words"],
        )

    def test_a_team_and_a_project_keep_their_work_and_their_people(self):
        with access.acting_as(self.sam):
            project = self.app.projects.create({"name": "Pay", "team": self.red})["id"]
            task = self.app.projects.add_task(project, {"title": "Pay out", "description": "To whom"})["id"]
            self.app.tickets.comment(task, "Ask Lee first")
        self.hold(self.red, "team")
        chat = self.talk(self.sam, "In the team")
        with access.acting_as(access.LOCAL_PERSON):
            self.write("DELETE FROM memberships WHERE person_id=?", self.sam.id)  # who leaves the team stays on hold
        self.write("DELETE FROM conversations WHERE id=?", chat)
        self.write("DELETE FROM projects WHERE id=?", project)
        self.assertEqual([k for k, _ in self.kept()], ["conversations", "messages", "projects", "tasks", "comments"])
        self.assertIn("Ask Lee first", json.dumps(self.kept()))

    def test_the_end_needs_two_people_and_deletes_only_what_no_other_hold_needs(self):
        one, two = self.hold(self.sam.id)["id"], self.hold(self.red, "team")["id"]
        self.write("DELETE FROM conversations WHERE id=?", self.talk(self.sam, "Words"))
        for hold, left in ((one, 2), (two, 0)):
            with access.acting_as(self.lee):
                waits = self.holds.end(hold, "It is over")["waits"]
                with self.assertRaisesRegex(AppError, "Someone else"):
                    self.app.second.decide(waits, True)
            self.assertEqual(len(self.kept()), 2)
            with access.acting_as(self.ira):
                self.app.second.decide(waits, True)
            self.assertEqual(len(self.kept()), left)

    def test_it_counts_at_once_and_ends_when_nobody_agrees(self):
        waits = self.hold(self.sam.id, agree=False)["waits"]
        self.write("DELETE FROM conversations WHERE id=?", self.talk(self.sam, "Quickly gone"))
        self.assertEqual(len(self.kept()), 2)
        with access.acting_as(self.lee):
            self.app.second.decide(waits, False)
        self.assertEqual(self.kept(), [])
        self.hold(self.ann.id, agree=False)
        self.assertEqual(self.holds.look(), 0)
        self.write("UPDATE seconds SET expires=1")
        self.write("UPDATE holds SET created=1")
        self.assertEqual(self.holds.look(), 1)

    def test_each_table_has_its_trigger_and_nobody_reads_a_copy_directly(self):
        tables = {
            r["name"]
            for r in self.everything(
                "SELECT c.relname AS name FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid WHERE t.tgname='held'"
            )
        }
        self.assertEqual(tables, {*WATCHED, "shelf_items", "shelf_versions", "talks", "talk_messages", "talk_files"})
        self.hold(self.sam.id)
        self.write("DELETE FROM conversations WHERE id=?", self.talk(self.sam, "Words"))
        for who in (self.sam, self.ira, access.LOCAL_PERSON):
            with access.acting_as(who):
                for table in ("held_copies", "holds", "cases"):
                    self.assertEqual(self.app.db.rows(f"SELECT 1 AS ok FROM {table}"), [])


class CaseTests(Both):
    def test_only_two_people_open_one_and_only_they_read_it(self):
        chat = self.talk(self.sam, "I sent the list to a friend", "Why?")
        with access.acting_as(self.ira):
            waits = self.cases.ask(
                {
                    "title": "Leak",
                    "reason": "A report",
                    "people": [self.sam.id],
                    "first": "2020-01-01",
                    "last": "2100-01-01",
                }
            )["waits"]
            with self.assertRaisesRegex(AppError, "Someone else"):
                self.app.second.decide(waits, True)
        with access.acting_as(self.lee):
            case = self.app.second.decide(waits, True)["id"]
            self.assertEqual([i["title"] for i in self.cases.search(case)["items"]], ["New conversation"])
            self.assertIn("I sent the list", self.cases.read(case, f"chats:{chat}")["text"])
        third, admin = (
            self.person("Third", ("investigator", EVERYWHERE)),
            self.person("Ada", ("platform_admin", EVERYWHERE)),
        )
        with access.acting_as(third):
            self.assertEqual(self.cases.page()["cases"], [])
            for work in (
                lambda: self.cases.search(case),
                lambda: self.cases.read(case, f"chats:{chat}"),
                lambda: self.cases.export(case),
                lambda: self.cases.end(case),
            ):
                with self.assertRaises(NotFound):
                    work()
        for who in (admin, self.sam):
            with self.assertRaises(Forbidden):
                self.call(who, "GET", "/api/cases")
        told = [r["event"] for r in self.everything("SELECT event FROM activity WHERE item=? ORDER BY id", case)]
        self.assertEqual(told[-3:], ["case.opened", "case.searched", "case.read"])
        self.assertNotIn(
            "Sam",
            json.dumps(
                self.everything(
                    "SELECT target,result,old_values,new_values FROM activity WHERE event LIKE 'case.%' OR event LIKE 'second.%'"
                )
            ),
        )

    def test_nobody_goes_alone_and_the_one_it_is_about_never_sees_the_request(self):
        with access.acting_as(self.ira):
            with self.assertRaisesRegex(Conflict, "two people"):  # the only other one is the one it is about
                self.cases.ask(
                    {"title": "x", "reason": "y", "people": [self.lee.id], "first": "2020-01-01", "last": "2100-01-01"}
                )
            with self.assertRaisesRegex(AppError, "themselves"):
                self.cases.ask(
                    {"title": "x", "reason": "y", "people": [self.ira.id], "first": "2020-01-01", "last": "2100-01-01"}
                )
        third = self.person("Third", ("investigator", EVERYWHERE))
        with access.acting_as(self.ira):
            waits = self.cases.ask(
                {"title": "x", "reason": "y", "people": [self.lee.id], "first": "2020-01-01", "last": "2100-01-01"}
            )["waits"]
            self.holds.start({"kind": "person", "target": self.lee.id, "reason": "y"})
        with access.acting_as(self.lee):
            self.assertEqual((self.app.second.list(), self.holds.list()), ([], []))
            with self.assertRaises(NotFound):
                self.app.second.decide(waits, False)
        with access.acting_as(third):
            self.assertEqual(len(self.app.second.list()), 2)
            self.app.second.decide(waits, True)
        self.assertEqual(
            [
                r["person_id"]
                for r in self.everything("SELECT DISTINCT person_id FROM notifications WHERE kind='waiting'")
            ],
            [third.id],
        )

    def test_the_limits_hold_for_the_list_a_single_item_and_the_export(self):
        noon = 1790000000  # 2026-09-21
        inside, outside, words = (
            self.talk(self.sam, "The list went out", at=noon),
            self.talk(self.sam, "The list again", at=noon + 40 * DAY),
            self.talk(self.sam, "Something private", at=noon),
        )
        ann = self.talk(self.ann, "The list of Ann", at=noon)
        with access.acting_as(self.sam):
            self.app.day.remember("The list")
        case = self.case(self.sam, first="2026-09-01", last="2026-09-30", words="LIST", what=["chats"])
        with access.acting_as(self.ira):
            self.assertEqual([i["id"] for i in self.cases.search(case)["items"]], [f"chats:{inside}"])
            for other in (outside, words, ann, "x"):
                with self.assertRaises(NotFound):
                    self.cases.read(case, f"chats:{other}")
            packed = zipfile.ZipFile(io.BytesIO(self.cases.export(case).body))
            text = packed.read("items.json").decode()
            self.assertIn("The list went out", text)
            for never in ("again", "Something private", "of Ann"):
                self.assertNotIn(never, text)
            self.assertIn("SHA256SUMS", packed.namelist())

    def test_it_ends_by_itself_and_tells_the_person(self):
        chat, case = self.talk(self.sam, "Words"), self.case(self.sam, days=5)
        with patch("astraforge.modules.cases.cases.time.time", return_value=time.time() + 6 * DAY):
            with access.acting_as(self.ira):
                for work in (
                    lambda: self.cases.search(case),
                    lambda: self.cases.read(case, f"chats:{chat}"),
                    lambda: self.cases.export(case),
                ):
                    with self.assertRaisesRegex(Conflict, "has ended"):
                        work()
            self.assertEqual(self.cases.look(), 1)
        self.assertEqual(self.cases.look(), 0)
        self.assertEqual(
            [r["person_id"] for r in self.everything("SELECT person_id FROM notifications WHERE kind='privacy'")],
            [self.sam.id],
        )
        silent = self.case(self.ann, tell=False)
        with access.acting_as(self.ira):
            self.cases.end(silent)
        self.assertEqual(len(self.everything("SELECT 1 AS ok FROM notifications WHERE kind='privacy'")), 1)

    def test_what_a_hold_kept_is_found_and_files_come_with_the_export(self):
        if not self.pg:
            self.skipTest("the database of the server keeps the copies")
        self.hold(self.sam.id)
        chat = self.talk(self.sam, "I will delete this", "Sure")
        with access.acting_as(self.sam):
            file = self.app.files.add("list.txt", b"all names")["id"]
            self.app.chat.delete(chat)
            self.app.files.remove(file)
        case = self.case(self.sam, words="delete names")
        with access.acting_as(self.lee):
            found = self.cases.search(case)["items"]
            self.assertEqual({(i["kind"], i["gone"]) for i in found}, {("chats", "deleted"), ("files", "deleted")})
            self.assertIn("I will delete this", self.cases.read(case, f"chats.deleted:{chat}")["text"])
            packed = zipfile.ZipFile(io.BytesIO(self.cases.export(case).body))
            self.assertEqual([packed.read(n) for n in packed.namelist() if n.startswith("files/")], [b"all names"])

    def test_wrong_wishes_are_refused(self):
        good = {"title": "x", "reason": "y", "people": [self.sam.id], "first": "2026-01-01", "last": "2026-02-01"}
        with access.acting_as(self.ira):
            for bad in (
                {"title": ""},
                {"reason": " "},
                {"people": []},
                {"people": "all"},
                {"people": ["nobody"]},
                {"first": "yesterday"},
                {"last": "2025-01-01"},
                {"days": 91},
                {"days": -1},
                {"what": []},
                {"what": ["everything"]},
            ):
                with self.assertRaises(AppError, msg=str(bad)):
                    self.cases.ask({**good, **bad})
            for bad in ({"kind": "company"}, {"target": "nobody"}, {"reason": ""}):
                with self.assertRaises(AppError, msg=str(bad)):
                    self.holds.start({"kind": "person", "target": self.sam.id, "reason": "x", **bad})


if __name__ == "__main__":
    unittest.main()
