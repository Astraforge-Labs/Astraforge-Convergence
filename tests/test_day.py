# SPDX-License-Identifier: AGPL-3.0-only
"""The day of one person: the sentence, the line, the own list, what was made, memory, and that nobody else sees any of it."""

import calendar
import datetime
import json
import time
from unittest.mock import patch

from astraforge import access
from astraforge.day import PRIVATE, Clock, clock
from astraforge.errors import AppError, Conflict, Forbidden, NotFound
from tests.support import AppCase, openai_reply
from tests.test_ask import AskCase

TODAY = datetime.date.today
MONDAY = calendar.timegm((2027, 1, 11, 0, 0, 0))


def at(hours: float, offset: int = 0) -> Clock:
    """Monday 11 January 2027, in the person's own time."""
    return Clock(MONDAY + hours * 3600 - offset * 60, offset)


class DayCase(AskCase):
    def day(self, who, when: Clock | None = None) -> dict:
        with access.acting_as(who):
            return self.app.day.page(when or clock({}))

    def meeting(self, who, title: str, starts: float, ends: float, offset: int = 0, **more) -> str:
        with access.acting_as(who):
            return self.app.day.add_event(
                {"title": title, "starts": at(starts, offset).now, "ends": at(ends, offset).now, **more}
            )["id"]


class SentenceTests(DayCase):
    def setUp(self):
        super().setUp()
        self.noa = self.person("Noa Lind", ("qa", self.blue))  # someone for whom nothing waits

    def test_an_empty_first_day_shows_nothing_that_was_made_up(self):
        self.app.db.close()
        AppCase.setUp(self)
        with access.acting_as(access.LOCAL_PERSON):
            page = self.app.day.page(at(9))
        self.assertEqual(page["sentence"]["rule"], "first")
        self.assertEqual([page[k] for k in ("events", "todos", "talks", "made", "running", "suggestions")], [[]] * 6)

    def test_a_meeting_that_ended_is_asked_about_once(self):
        call = self.meeting(self.noa, "Call with the auditor", 10.5, 11)
        said = self.day(self.noa, at(11 + 5 / 60))["sentence"]
        self.assertEqual(
            (said["rule"], said["title"], said["about"]), ("after", "How did the call with the auditor go?", call)
        )
        self.assertIn("It ended 5 minutes ago.", said["text"])
        with access.acting_as(self.noa):
            made = self.app.day.answer(call, {"answer": "notes", "text": "She wants the list by Thursday"})
            self.assertEqual(self.app.day.open(made["id"])["title"], "Notes: Call with the auditor")
        self.assertNotEqual(self.day(self.noa, at(11.2))["sentence"]["rule"], "after")

    def test_later_means_an_hour_later(self):
        call = self.meeting(self.noa, "Gift cards", 10, 11)
        with access.acting_as(self.noa):
            self.app.day.answer(call, {"answer": "later"}, now=at(11.1).now)
        self.assertNotEqual(self.day(self.noa, at(11.5))["sentence"]["rule"], "after")
        self.assertEqual(self.day(self.noa, at(12.2))["sentence"]["title"], "How did “Gift cards” go?")
        self.assertNotEqual(self.day(self.noa, at(15))["sentence"]["rule"], "after")

    def test_what_ended_comes_before_what_starts_soon(self):
        self.meeting(self.noa, "Demo of the shop", 10, 11)
        self.meeting(self.noa, "Sprint planning", 11.25, 12)
        self.assertEqual(self.day(self.noa, at(11.05))["sentence"]["rule"], "after")
        self.meeting(self.lea, "Sprint planning", 11.25, 12)
        said = self.day(self.lea, at(11.05))["sentence"]  # Lea has late issues too, but the meeting is nearer
        self.assertEqual((said["rule"], said["title"]), ("soon", "“Sprint planning” starts in 12 minutes."))

    def test_time_zones_and_midnight(self):
        for offset in (0, 330, -480, 840, -720):
            with self.subTest(offset):
                for hour, hello in (
                    (8, "Good morning, Noa."),
                    (13, "Good afternoon, Noa."),
                    (19, "Good evening, Noa."),
                    (0.5, "Good evening, Noa."),
                ):
                    self.assertEqual(self.day(self.noa, at(hour, offset))["sentence"]["title"], hello)
        self.meeting(self.noa, "Late call", 23.5, 24.25, 330)
        self.assertEqual([e["title"] for e in self.day(self.noa, at(23, 330))["events"]], ["Late call"])
        self.assertEqual(
            [e["title"] for e in self.day(self.noa, at(24.1, 330))["events"]], ["Late call"]
        )  # it goes on after midnight
        self.assertEqual(self.day(self.noa, at(23, 330))["events"][0]["at"], "23:30")
        self.assertEqual(self.day(self.noa, at(-1, 330))["events"], [])  # still Sunday there

    def test_facts_become_the_sentence_and_nothing_else_does(self):
        with access.acting_as(self.lea), self.app.db.write() as db:
            db.execute("UPDATE issues SET due='2026-01-01' WHERE severity=4")
        said = self.day(self.lea, at(8.7))["sentence"]
        self.assertEqual(said["title"], "Good morning, Lea. Shop needs you first.")
        self.assertTrue(said["text"].startswith("One critical issue is late there."), said["text"])
        self.assertEqual(self.day(self.eve, at(8.7))["sentence"]["title"].count("Shop"), 0)

    def test_a_release_that_just_ended(self):
        with access.acting_as(self.lea), self.app.db.write() as db:
            db.execute("UPDATE releases SET state='done',finished=? WHERE id=?", (at(14).now, self.release))
        page = self.day(self.lea, at(14.2))
        self.assertEqual(page["sentence"]["title"], "2.4 reached Live.")
        self.assertEqual(
            [(e["at"], e["to"]) for e in page["events"] if e["title"] == "2.4 reached Live"],
            [("14:00", f"deploy/releases/{self.release}")],
        )

    def test_the_end_of_the_day(self):
        with access.acting_as(self.noa):
            first = self.app.day.add({"text": "Ask Lea about her holiday"})["id"]
            self.app.day.add({"text": "Write to Ben"})
            with patch("time.time", lambda: at(15).now):
                self.app.day.change(first, {"done": True})
            self.assertEqual(self.app.day.page(at(17.7))["sentence"]["title"], "One thing done, one thing open.")
            self.app.day.tomorrow(at(17.7))
            self.assertEqual([t["due"] for t in self.app.day.list(at(18)) if not t["done"]], ["2027-01-12"])

    def test_it_can_be_turned_off(self):
        with access.acting_as(self.noa):
            self.app.day.save_settings({"sentence": False, "suggestions": False})
        page = self.day(self.noa)
        self.assertEqual((page["sentence"]["title"], page["suggestions"]), ("What do you need?", []))

    def test_no_model_is_asked(self):
        with patch.object(self.app.models, "talk", side_effect=AssertionError("a model was asked")):
            self.day(self.lea)

    def test_a_conversation_that_stopped(self):
        with access.acting_as(self.eve):
            self.app.projects.delete(self.foreign)
            talk = self.app.chat.create(None)["id"]
            with self.app.db.write() as db:
                db.execute(
                    "INSERT INTO messages(conversation_id,role,content,created,finish) VALUES(?,'user','Gift cards',?,'complete')",
                    (talk, time.time()),
                )
        self.assertEqual(self.day(self.eve)["sentence"]["rule"], "unfinished")


class ListTests(DayCase):
    def test_a_tick_on_a_ticket_asks_about_the_ticket(self):
        with access.acting_as(self.ben):
            todo = self.app.day.add({"text": "Totals", "kind": "ticket", "record": self.task})["id"]
            self.assertEqual(self.app.day.list(clock({}))[0]["link"]["label"], "PAY-3")
            self.assertEqual(self.app.day.change(todo, {"done": True}), {"ticket": self.task})
            self.assertEqual(
                self.app.db.one("SELECT stage FROM tasks WHERE id=?", self.task)["stage"], 0
            )  # nothing happens to the ticket by itself
            self.assertEqual(self.app.day.change(todo, {"done": False}), {"ticket": None})

    def test_an_item_of_another_team_cannot_be_put_on_the_list(self):
        with access.acting_as(self.ben), self.assertRaises(NotFound):
            self.app.day.add({"text": "x", "kind": "ticket", "record": self.foreign_task})

    def test_a_link_goes_away_with_the_right(self):
        with access.acting_as(self.ben):
            self.app.day.add({"text": "Totals", "kind": "ticket", "record": self.task})
        self.people.take(self.ben.id, "developer", self.red)
        with access.acting_as(access.Actor(self.ben.id, "Ben Cole", {self.blue: frozenset({"app.use"})})):
            item = self.app.day.list(clock({}))[0]
        self.assertEqual((item["text"], item["link"]), ("Totals", None))

    def test_suggestions_need_a_yes_and_do_not_come_back(self):
        with access.acting_as(self.lea):
            self.app.tickets.comment(self.task, "@Ben Cole can you look?")
        page = self.day(self.ben)
        marks = {s["mark"].split(":")[0]: s for s in page["suggestions"]}
        self.assertEqual(set(marks), {"mention", "ticket"})
        self.assertIn("Lea named you", marks["mention"]["why"])
        self.assertEqual(page["todos"], [])
        with access.acting_as(self.ben):
            self.app.day.accept(marks["mention"]["mark"], clock({}))
            self.app.day.refuse(marks["ticket"]["mark"])
            with self.assertRaises(NotFound):
                self.app.day.accept("mention:made-up", clock({}))
        page = self.day(self.ben)
        self.assertEqual((page["suggestions"], [t["text"] for t in page["todos"]]), ([], ["Reply to Lea: Fix totals"]))

    def test_an_answer_ends_the_suggestion(self):
        with access.acting_as(self.lea):
            self.app.tickets.comment(self.free, "@Ben Cole can you look?")
        with access.acting_as(self.ben):
            self.app.tickets.comment(self.free, "Yes")
        self.assertNotIn("mention", {s["mark"].split(":")[0] for s in self.day(self.ben)["suggestions"]})

    def test_two_devices(self):
        with access.acting_as(self.ben):
            todo = self.app.day.add({"text": "Call Lea"})["id"]
            self.app.day.change(todo, {"due": "2027-02-01"})
            self.app.day.change(todo, {"done": True})  # the other device does not know the date, and does not remove it
            self.assertEqual([(t["due"], t["done"]) for t in self.app.day.list(clock({}))], [("2027-02-01", True)])


class MadeTests(DayCase):
    def test_a_document_is_private_until_it_is_shared(self):
        with access.acting_as(self.ben):
            made = self.app.day.keep({"kind": "document", "title": "Plan for Q1", "content": {"text": "SECRET"}})["id"]
        for who in (self.lea, self.eve):
            with access.acting_as(who):
                for work in (
                    lambda: self.app.day.open(made),
                    lambda: self.app.places.open("made", made),
                    lambda: self.app.day.discard(made),
                    lambda: self.app.day.rewrite(made, {"title": "x"}),
                    lambda: self.app.day.share(made, None),
                ):
                    with self.assertRaises(NotFound):
                        work()
        with access.acting_as(self.ben):
            with self.assertRaises(Forbidden):
                self.app.day.share(made, self.blue)
            self.app.day.share(made, self.red)
        with access.acting_as(self.lea):
            self.assertEqual(self.app.day.open(made)["content"], {"text": "SECRET"})
            self.assertEqual([m["title"] for m in self.app.day.shared()], ["Plan for Q1"])
            for work in (
                lambda: self.app.day.discard(made),
                lambda: self.app.day.rewrite(made, {"title": "x"}),
            ):  # reading only
                with self.assertRaises(NotFound):
                    work()
        with access.acting_as(self.eve), self.assertRaises(NotFound):
            self.app.day.open(made)
        with access.acting_as(self.ben):
            self.app.day.share(made, None)
        with access.acting_as(self.lea), self.assertRaises(NotFound):
            self.app.day.open(made)
        history = json.dumps(self.app.db.rows("SELECT * FROM activity")) if not self.app.db.shared else ""
        self.assertNotIn("Plan for Q1", history)

    def test_a_change_on_two_devices_is_not_lost(self):
        with access.acting_as(self.ben):
            made = self.app.day.keep({"kind": "document", "title": "A", "content": {"text": "one"}})["id"]
            self.assertEqual(self.app.day.rewrite(made, {"content": {"text": "two"}, "version": 1}), {"version": 2})
            with self.assertRaises(Conflict):
                self.app.day.rewrite(made, {"content": {"text": "three"}, "version": 1})

    def test_wrong_forms_are_refused(self):
        with access.acting_as(self.ben):
            for data in (
                {"kind": "document", "title": "", "content": {"text": "x"}},
                {"kind": "script", "title": "x", "content": {}},
                {"kind": "document", "title": "x", "content": {"text": 5}},
                {"kind": "document", "title": "x", "content": "x"},
                {"kind": "document", "title": "x", "content": {"text": "x" * 500_000}},
            ):
                with self.assertRaises(AppError):
                    self.app.day.keep(data)


class PrivacyTests(DayCase):
    def setUp(self):
        super().setUp()
        with access.acting_as(self.ben):
            day = self.app.day
            self.app.day.add({"text": "SECRET todo"})
            day.refuse("SECRET mark")
            day.remember("SECRET memory")
            day.keep({"kind": "document", "title": "SECRET document", "content": {"text": "SECRET"}})
            day.add_event({"title": "SECRET meeting", "starts": time.time() + 60, "ends": time.time() + 3600})
            day.save_settings({"from": 7})

    def test_nobody_else_sees_anything(self):
        admin = self.person("Admin", ("platform_admin", "*"))
        for who in (self.lea, admin):
            with self.subTest(who.name), access.acting_as(who):
                seen = [
                    self.app.day.page(clock({})),
                    self.app.day.memories(),
                    self.app.day.events(0, time.time() * 2),
                    self.app.history.list({}) if who.can("history.read") else "",
                ]
                self.assertNotIn("SECRET", json.dumps(seen))
                if self.app.db.shared:
                    for table in ("todos", "todo_refused", "memories", "made", "events", "person_settings"):
                        self.assertEqual(
                            [r for r in self.app.db.rows(f"SELECT * FROM {table}") if r["person_id"] != who.id],
                            [],
                            table,
                        )
        with access.acting_as(self.ben):
            self.assertIn("SECRET", json.dumps(self.day(self.ben)))

    def test_the_history_says_nothing_about_private_things(self):
        def events():
            with access.acting_as(access.SYSTEM):
                return self.app.db.one("SELECT count(*) AS n FROM activity")["n"]

        ask, before = lambda *a: self.call(self.ben, *a), events()
        todo = ask("POST", "/api/todos", {"text": "SECRET"})["id"]
        event = ask("POST", "/api/events", {"title": "SECRET", "starts": time.time(), "ends": time.time() + 60})["id"]
        memory, made = (
            ask("POST", "/api/memories", {"text": "SECRET"})["id"],
            ask("POST", "/api/made", {"kind": "document", "title": "SECRET", "content": {"text": "x"}})["id"],
        )
        with access.acting_as(self.ben):
            plan = self.app.plans.prepare({"do": "list.add", "text": "SECRET"})["id"]
        for method, path, body in (
            ("PUT", f"/api/todos/{todo}", {"done": True}),
            ("DELETE", f"/api/todos/{todo}", {}),
            ("POST", "/api/todos/tomorrow", {}),
            ("POST", "/api/suggestions", {"mark": "x"}),
            ("POST", f"/api/events/{event}/answer", {"answer": "nothing"}),
            ("DELETE", f"/api/events/{event}", {}),
            ("PUT", f"/api/memories/{memory}", {"text": "SECRET 2"}),
            ("DELETE", f"/api/memories/{memory}", {}),
            ("PUT", f"/api/made/{made}", {"title": "SECRET 2"}),
            ("DELETE", f"/api/made/{made}", {}),
            ("PUT", "/api/day/settings", {"to": 19}),
            ("POST", f"/api/plans/{plan}/stop", {}),
            ("POST", f"/api/plans/{plan}/no", {}),
        ):
            ask(method, path, body)
        self.assertEqual(events(), before)

    def test_a_colleague_cannot_change_it_by_its_id(self):
        ids = {}
        with access.acting_as(access.SYSTEM):
            for table in ("todos", "memories", "events", "made"):
                ids[table] = self.app.db.one(f"SELECT id FROM {table} WHERE person_id=?", self.ben.id)["id"]
        for method, path in (
            ("PUT", f"/api/todos/{ids['todos']}"),
            ("DELETE", f"/api/todos/{ids['todos']}"),
            ("PUT", f"/api/memories/{ids['memories']}"),
            ("DELETE", f"/api/memories/{ids['memories']}"),
            ("DELETE", f"/api/events/{ids['events']}"),
            ("POST", f"/api/events/{ids['events']}/answer"),
            ("GET", f"/api/made/{ids['made']}"),
            ("DELETE", f"/api/made/{ids['made']}"),
            ("POST", f"/api/made/{ids['made']}/share"),
        ):
            with self.subTest(path), self.assertRaises(NotFound):
                self.call(self.lea, method, path, {"text": "x", "answer": "nothing"})

    def test_the_private_things_of_someone_who_left_go_after_the_set_days(self):
        self.people.set_status(self.ben.id, "disabled")
        with access.acting_as(access.SYSTEM):
            now = time.time()
            self.assertEqual(self.app.day.clean(now), {"cleaned": 0})
            self.assertEqual(self.app.day.clean(now + 89 * 86400), {"cleaned": 0})
            self.assertEqual(self.app.day.clean(now + 91 * 86400), {"cleaned": 1})
            left = {t for t in PRIVATE if self.app.db.one(f"SELECT 1 AS ok FROM {t} WHERE person_id=?", self.ben.id)}
        self.assertEqual(left, set())
        with access.acting_as(self.lea):
            self.assertEqual(
                self.app.db.one("SELECT owner FROM tasks WHERE id=?", self.task)["owner"], "Ben Cole"
            )  # the work of the team stays

    def test_someone_who_comes_back_keeps_everything(self):
        self.people.set_status(self.ben.id, "disabled")
        with access.acting_as(access.SYSTEM):
            self.app.day.clean(time.time())
            self.app.db.one("SELECT 1 AS ok FROM leavers")
        self.people.set_status(self.ben.id, "active")
        with access.acting_as(access.SYSTEM):
            self.assertEqual(self.app.day.clean(time.time() + 91 * 86400), {"cleaned": 0})
        with access.acting_as(self.ben):
            self.assertEqual(len(self.app.day.memories()), 1)


class MemoryTests(DayCase):
    def ask(self, who) -> str:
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
                }
            )["id"]
        fake = self.online(lambda r: (200, openai_reply("Fine.")))
        with access.acting_as(who):
            list(self.app.chat.send(self.app.chat.create(model)["id"], model, "Hello", 330))
        return fake.requests[-1]["json"]["messages"][0]["content"]

    def test_the_model_gets_the_memory_of_this_person_only(self):
        for who, text in ((self.ben, "I work from Pune"), (self.lea, "LEA prefers tables")):
            with access.acting_as(who):
                self.app.day.remember(text)
        said = self.ask(self.ben)
        self.assertIn("I work from Pune", said)
        self.assertNotIn("LEA", said)

    def test_it_can_be_turned_off_changed_and_deleted(self):
        with access.acting_as(self.ben):
            one = self.app.day.remember("Old line")["id"]
            self.app.day.remember("New line", one)
            self.assertEqual(self.app.day.known(), "- New line")
            self.app.day.save_settings({"memory": False})
            self.assertEqual(self.app.day.known(), "")
            self.app.day.save_settings({"memory": True})
            self.app.day.forget("all")
            self.assertEqual(self.app.day.memories(), [])

    def test_a_long_memory_stays_small(self):
        with access.acting_as(self.ben):
            for i in range(60):
                self.app.day.remember(f"{i} " + "x" * 200)
            self.assertLess(len(self.app.day.known()), 2100)
            self.assertIn("59 x", self.app.day.known())


del AskCase, DayCase
