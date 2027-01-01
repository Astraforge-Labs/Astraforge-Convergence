# SPDX-License-Identifier: AGPL-3.0-only
"""How an answer ends: what it says, how it goes on, and what happens when something stops halfway. With a simulated model."""

import json
import time

from astraforge import access
from astraforge.errors import AppError, Conflict
from tests import test_ask
from tests.test_orders import OrderCase, do


def look(what, **data):
    return "LOOK " + json.dumps({"what": what, **data})


class AnswerCase(OrderCase):
    def objective(self):
        with access.acting_as(self.lea):
            return self.app.chat.get(self.chat)["objective"]

    def press(self, control, *replies):
        events, answer = self.ask(*replies, text="", control=control)
        return events, answer

    def plans(self, events):
        return [e["plan"] for e in events if e["type"] == "plan"]

    def titles(self, project="PAY"):
        return sorted(
            r["title"]
            for r in self.app.db.rows(
                "SELECT t.title FROM tasks t JOIN projects p ON p.id=t.project_id WHERE p.code=?", project
            )
        )


class GoOnTests(AnswerCase):
    def test_typed_words_always_reach_the_model(self):
        self.ask(
            do("project.create", name="Alpha", code="ALP"), "Done.", text="Create a project Alpha and nothing else"
        )
        for text in (
            "continue",
            "Continue the story with a dragon",
            "Go ahead and create a ticket Logo in PAY",
            "You decide on the name",
            "Mark the saved objective as done.",
        ):
            with self.subTest(text):
                before = len(self.net.requests)
                _, answer = self.ask("Here it goes on.", "Here it goes on.", "Here it goes on.", text=text)
                self.assertGreater(len(self.net.requests), before)
                self.assertIn("Here it goes on.", answer["content"])

    def test_a_typed_continue_goes_on_with_open_work(self):
        self.ask(do("list.add", text="a"), "Done.", "Done.", "Done.", text="Create 2 to-dos: a, b")
        self.assertFalse(self.objective()["complete"])
        events, _ = self.ask(do("list.add", text="b"), "Both are there.", text="continue please")
        self.assertEqual([p["status"] for p in self.plans(events)], ["done"])
        self.assertTrue(self.objective()["complete"])

    def test_a_look_up_is_no_standstill_after_a_yes(self):
        with access.acting_as(self.lea):
            self.app.day.save_settings({"ask": True})
        events, _ = self.ask(
            do("list.add", text="a"), "It waits for your yes.", text="Create a to-do a and a project Orders"
        )
        self.call(self.lea, "POST", f"/api/plans/{self.plans(events)[0]['id']}/yes")
        with access.acting_as(self.lea):
            self.app.day.save_settings({"ask": False})
        events, answer = self.press(
            "continue",
            look("projects"),
            look("tickets"),
            do("project.create", name="Orders", code="ORD"),
            "Orders is there.",
        )
        self.assertEqual([p["status"] for p in self.plans(events)], ["done"])  # the first request stays the order
        self.assertEqual(answer["content"], "Orders is there.")
        self.assertTrue(self.objective()["complete"])

    def test_after_a_limit_it_goes_on_without_another_yes(self):
        replies = [
            (200, test_ask.openai_reply(do("project.create", name="Limit", code="LIM"))),
            (429, {"error": {"code": "rate_limit"}}, {"Retry-After": "60"}),
        ]
        self.online(lambda r: replies.pop(0))
        self.ask(text="Create a project Limit and 2 to-dos")
        self.net = self.online(lambda r: (200, test_ask.openai_reply(self.say.pop(0) if self.say else "Done.")))
        events, _ = self.press("continue", do("list.add", tasks=[{"text": "a"}, {"text": "b"}]), "Done.")
        self.assertEqual([p["status"] for p in self.plans(events)], ["done"])
        self.assertTrue(self.objective()["complete"])

    def test_buttons_leave_a_trace(self):
        self.ask("I cannot.", "I cannot.", "I cannot.", text="Create a project and a reminder")
        events, answer = self.press("stop")
        self.assertEqual(self.objective()["resolution"], "stopped")
        self.assertIn("Stopped by you", answer["content"])
        with access.acting_as(self.lea):
            question = self.app.chat.get(self.chat)["messages"][-2]
        self.assertEqual((question["role"], question["work"]["control"]), ("user", "stop"))

    def test_a_button_without_open_work_says_so(self):
        before = len(self.net.requests)
        _, answer = self.press("continue")
        self.assertIn("nothing left to continue", answer["content"])
        self.assertEqual(len(self.net.requests), before)


class WordsTests(AnswerCase):
    """What the person reads is what the records say."""

    def test_a_missing_item_is_named_first(self):
        ids = self.todos("t1", "t2")
        _, answer = self.ask(do("list.remove", items=[ids["t1"]]), "Deleted t5.", text="Delete the to-do t5")
        self.assertTrue(
            answer["content"].startswith("No changes were made. I found no to-do called “t5”"), answer["content"]
        )

    def test_two_items_with_one_name_are_a_question(self):
        ids = self.todos("t1")
        with access.acting_as(self.lea):
            for _ in range(2):
                ids["t5"] = "todo:" + self.app.day.add({"text": "t5"})["id"]
        _, answer = self.ask(do("list.remove", items=[ids["t5"]]), "Deleted t5.", text="Delete the to-do t5")
        self.assertIn("2 to-dos fit to “t5”", answer["content"])

    def test_the_list_of_someone_else_is_not_revealed(self):
        with access.acting_as(self.ben):
            self.app.day.add({"text": "t5"})
        _, answer = self.ask(do("list.remove", item="t5"), "Deleted t5.", text="Delete the to-do t5")
        self.assertIn("I found no to-do called “t5”", answer["content"])

    def test_what_waits_is_not_called_done(self):
        ids = self.todos("t1", "t2")
        _, answer = self.ask(
            do("list.remove", items=list(ids.values())), "Both are in the bin.", text="Delete the old ones from my list"
        )
        self.assertTrue(
            answer["content"].startswith("Nothing has changed yet. This waits for your yes:"), answer["content"]
        )

    def test_a_reason_is_for_people(self):
        _, answer = self.ask(do("list.done", item="t9"), "Ticked off.", text="tick off t9")
        self.assertIn("No changes were made. Nothing there fits to “t9”.", answer["content"])
        self.assertNotIn("my_list", answer["content"])

    def test_background_work_is_not_called_open(self):
        tickets = [{"title": f"T{i}"} for i in range(25)]
        _, answer = self.ask(
            do("project.create", name="Big", code="BIG", tickets=tickets),
            "Big is ready.",
            text="Create a project Big with 25 tickets",
        )
        self.assertIn("This runs in the background.", answer["content"])
        self.assertNotIn("Still open", answer["content"])
        while job := self.app.jobs.claim():
            self.app.jobs.run(job)
        self.assertTrue(self.objective()["complete"])

    def test_left_out_work_is_named(self):
        for text, line, missing in (
            (
                "Create a project Demo with 2 tickets, a calendar event for the kickoff and a to-do to invite people",
                do("project.create", name="Demo", code="DEM", tickets=[{"title": "a"}, {"title": "b"}])
                + "\n"
                + do("calendar.add", title="Kickoff", starts="2031-01-10T10:00"),
                "1 to-do",
            ),
            (
                "Create 2 tickets in PAY and assign them to Ben Cole",
                do("ticket.create", project="PAY", tickets=[{"title": "c"}, {"title": "d"}]),
                "2 tickets are without an owner",
            ),
            (
                "Create 2 tickets in PAY with high priority, due on friday",
                do("ticket.create", project="PAY", tickets=[{"title": "e"}, {"title": "f"}]),
                "2 tickets are without the priority",
            ),
            (
                "Create a project Epos with an epic and 5 stories below it",
                do("project.create", name="Epos", code="EPO", tickets=[{"title": "Epic", "type": "epic"}]),
                "5 tickets",
            ),
            (
                "Create tickets for login, signup and payment in PAY",
                do("ticket.create", project="PAY", tickets=[{"title": "Login"}]),
                "2 tickets",
            ),
            (
                "Create a dozen tickets in PAY",
                do("ticket.create", project="PAY", tickets=[{"title": "One"}]),
                "11 tickets",
            ),
            ("Create a couple of sprints in PAY", do("sprint.create", project="PAY", name="X1"), "1 sprint"),
        ):
            with self.subTest(text):
                _, answer = self.ask(line, *["All of it is done."] * 4, text=text)
                self.assertFalse(self.objective()["complete"])
                self.assertIn(missing, answer["content"].split("\n\n")[0])

    def test_the_model_can_repair_what_is_missing(self):
        events, answer = self.ask(
            do("ticket.create", project="PAY", tickets=[{"title": "c"}, {"title": "d"}]),
            do("ticket.change", items=["PAY-9", "PAY-10"], set={"owner": "Ben Cole"}),
            "Both belong to Ben.",
            text="Create 2 tickets in PAY and assign them to Ben Cole",
        )
        self.assertEqual([p["status"] for p in self.plans(events)], ["done", "done"])
        self.assertEqual(answer["content"], "Both belong to Ben.")


class AgainTests(AnswerCase):
    def test_a_failed_step_can_be_tried_in_another_form(self):
        events, answer = self.ask(
            do("project.create", name="Payments two", code="PAY", tickets=[{"title": "a"}, {"title": "b"}]),
            do("project.create", name="Payments two", code="PAYT", tickets=[{"title": "a"}, {"title": "b"}]),
            "Done with the code PAYT.",
            text="Create a project called Payments two with 2 tickets",
        )
        self.assertEqual(self.titles("PAYT"), ["a", "b"])
        self.assertEqual(answer["content"], "Done with the code PAYT.")
        self.assertTrue(self.objective()["complete"])

    def test_an_uncertain_step_is_never_repeated(self):
        from astraforge.objectives import may_count

        self.assertFalse(may_count({"state": "failed"}))
        self.assertTrue(may_count({"state": "failed", "unsure": True}))

    def test_undo_takes_back_the_whole_request(self):
        self.ask(
            do("project.create", name="Trip", code="TRI"),
            do("list.add", text="Pack"),
            do("calendar.add", title="Train", starts="2031-01-10T10:00"),
            "All there.",
            text="Create a project Trip, a to-do and a calendar event",
        )
        events, _ = self.ask('DO {"do": "undo"}', "Taken back.", text="undo that")
        self.assertEqual(self.titles("TRI"), [])
        self.assertFalse(self.app.db.one("SELECT id FROM projects WHERE code='TRI'"))
        self.assertFalse(self.app.db.one("SELECT id FROM todos WHERE text='Pack'"))
        self.assertFalse(self.app.db.one("SELECT id FROM events WHERE title='Train'"))

    def test_undo_of_the_last_step_leaves_the_rest(self):
        self.ask(do("list.add", text="Pack"), do("list.add", text="Lock"), "Done.", text="Create 2 to-dos: Pack, Lock")
        self.ask('DO {"do": "undo"}', "Taken back.", text="undo the last step")
        with access.acting_as(self.lea):
            rows = [r["text"] for r in self.app.db.rows("SELECT text FROM todos WHERE text IN ('Pack','Lock')")]
        self.assertEqual(rows, ["Pack"])

    def test_asking_again_does_not_double_the_work(self):
        text, line = (
            "Create 2 tickets in PAY: Logo, Text",
            do("ticket.create", project="PAY", tickets=[{"title": "Logo"}, {"title": "Text"}]),
        )
        self.ask(line, "Done.", text=text)
        with access.acting_as(self.lea):
            question = self.app.chat.get(self.chat)["messages"][-2]["id"]
        with self.assertRaises(Conflict):
            self.ask(line, "Done.", text=text, instead=question)
        self.ask(line, "Done.", text=text, instead=question, earlier="undo")
        self.assertEqual([t for t in self.titles() if t in ("Logo", "Text")], ["Logo", "Text"])
        with access.acting_as(self.lea):
            question = self.app.chat.get(self.chat)["messages"][-2]["id"]
        self.ask(line, "Done.", text=text, instead=question, earlier="keep")
        self.assertEqual(len([t for t in self.titles() if t in ("Logo", "Text")]), 4)

    def test_a_changed_question_leaves_nothing_of_the_old_one(self):
        self.ask("I cannot.", "I cannot.", "I cannot.", text="Create a project Alpha and a reminder for monday")
        with access.acting_as(self.lea):
            question = self.app.chat.get(self.chat)["messages"][-2]["id"]
        self.ask("Paris.", text="What is the capital of France?", instead=question)
        self.assertIsNone(self.objective())
        self.assertFalse(self.app.db.rows("SELECT id FROM objectives WHERE request LIKE '%Alpha%'"))


class CrashTests(AnswerCase):
    """The app is stopped in the middle of a small plan."""

    def stop_after(self, n, plan):
        done = []

        def request(*args):
            if len(done) == n:
                raise SystemExit  # as when the process ends here
            done.append(args)
            return real(*args)

        real, self.app.request = self.app.request, request
        try:
            with access.acting_as(self.lea):
                self.app.plans.yes(plan)
        except SystemExit:
            pass
        finally:
            self.app.request = real

    def test_a_small_plan_goes_on_after_a_restart(self):
        with access.acting_as(self.lea):
            tickets = [{"title": f"T{i}"} for i in range(6)]
            plan = self.app.plans.prepare({"do": "project.create", "name": "Crash", "code": "CRA", "tickets": tickets})[
                "id"
            ]
        self.stop_after(3, plan)
        with access.acting_as(self.lea):
            self.assertEqual(self.app.plans.get(plan)["status"], "running")
        self.assertIsNone(self.app.jobs.claim())  # not at once, because the first worker may still be at it
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("UPDATE jobs SET run_after=? WHERE kind='plan'", (time.time() - 1,))
        while job := self.app.jobs.claim():
            self.app.jobs.run(job)
        with access.acting_as(self.lea):
            found = self.app.plans.get(plan)
            self.assertEqual(found["status"], "done")
            self.assertEqual([c["state"] for c in found["changes"]].count("failed"), 1)  # the one that is uncertain
            self.assertEqual(len(self.titles("CRA")), 5)
            self.assertEqual(self.app.plans.undo(plan)["status"], "undone")
        self.assertEqual(self.titles("CRA"), [])

    def test_a_finished_plan_leaves_no_job(self):
        with access.acting_as(self.lea):
            plan = self.app.plans.prepare({"do": "list.add", "text": "x"})["id"]
            self.app.plans.yes(plan)
        self.assertFalse(self.app.db.rows("SELECT id FROM jobs WHERE kind='plan'"))

    def test_a_message_needs_words_or_a_file(self):
        with self.assertRaises(AppError):
            self.ask("Hi", text=" ")
