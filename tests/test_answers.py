# SPDX-License-Identifier: AGPL-3.0-only
"""How an answer ends: what it says, how it goes on, and what happens when something stops halfway. With a simulated model."""

import json
import time

from astraforge import access
from astraforge.ask import named_once
from astraforge.errors import AppError, Conflict
from tests import test_ask
from tests.support import openai_reply, sse
from tests.test_orders import OrderCase, do


def look(what, **data):
    return "LOOK " + json.dumps({"what": what, **data})


def parts(*items):
    """The list with which a model starts larger work: area, action, count and names of each part."""
    return look(
        "objective",
        items=[{"area": a, "action": b, "count": c, "names": list(n)} for a, b, c, *n in items],
    )


class AnswerCase(OrderCase):
    SIZE = 32000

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
        two = parts(("Personal to-dos", "create", 2, "a", "b"))
        self.ask(two, do("list.add", text="a"), "Done.", "Done.", "Done.", text="Create 2 to-dos: a, b")
        self.assertFalse(self.objective()["complete"])
        events, _ = self.ask(do("list.add", text="b"), "Both are there.", text="continue please")
        self.assertEqual([p["status"] for p in self.plans(events)], ["done"])
        self.assertTrue(self.objective()["complete"])

    def test_a_look_up_is_no_standstill_after_a_yes(self):
        with access.acting_as(self.lea):
            self.app.day.save_settings({"level": "ask"})
        events, _ = self.ask(
            parts(("Personal to-dos", "create", 1), ("Project", "create", 1, "Orders")),
            do("list.add", text="a"),
            "It waits for your yes.",
            text="Create a to-do a and a project Orders",
        )
        self.call(self.lea, "POST", f"/api/plans/{self.plans(events)[0]['id']}/yes")
        with access.acting_as(self.lea):
            self.app.day.save_settings({"level": "normal"})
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
        two = parts(("Project", "create", 1), ("Calendar reminders", "create", 1))
        self.ask(two, "I cannot.", "I cannot.", "I cannot.", text="Create a project and a reminder")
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


class BrokenTests(AnswerCase):
    """An answer that ends in the middle. A person must never be left with a question and nothing below it."""

    def talk(self, *replies, text="How far are we?"):
        """Each reply is the whole answer of the provider, as it comes over the line. Gives the error and the saved messages."""
        left, error = list(replies), None
        self.net = self.online(lambda r: (200, left.pop(0)))
        with access.acting_as(self.lea):
            try:
                list(self.app.chat.send(self.chat, self.model, text))
            except AppError as exc:
                error = str(exc)
            return error, self.app.chat.shown(self.chat)["messages"], left

    def test_a_broken_answer_is_asked_for_once_more(self):
        error, messages, left = self.talk(sse({"choices": []}), openai_reply("Two of five are done."))
        self.assertEqual((error, left), (None, []))
        self.assertEqual([m["content"] for m in messages], ["How far are we?", "Two of five are done."])

    def test_the_reason_stays_below_the_question(self):
        found = openai_reply(look("tickets"))
        error, messages, left = self.talk(found, sse({"choices": []}), sse({"choices": []}), openai_reply("Too late"))
        self.assertIn("stopped before finishing", error)
        self.assertEqual(len(left), 1)  # one more attempt, and not many
        self.assertEqual((messages[-1]["role"], messages[-1]["finish"]), ("assistant", "failed"))
        self.assertIn("stopped before finishing", messages[-1]["content"])

    def test_words_that_were_read_already_are_kept_and_not_asked_again(self):
        half = sse({"choices": [{"delta": {"content": "We have done two of the five tickets, and "}}]})
        _, messages, left = self.talk(half, openai_reply("Another answer"))
        self.assertEqual(len(left), 1)
        self.assertRegex(messages[-1]["content"], r"(?s)^We have done two.*stopped before finishing")
        self.assertEqual(messages[-1]["finish"], "failed")


class NameTests(AnswerCase):
    """The page shows the name of an item where its number stands, so the name must not stand there twice."""

    REFS = {
        "3": ["ticket", "a", "PAY-3", "Fix the totals"],
        "4": ["project", "b", "Parcel tracking", "Parcel tracking"],
        "5": ["ticket", "c", "PAY-5", "No sound"],
    }

    def test_a_name_stands_once(self):
        for text, page, copy in (
            ("It is PAY-3 — Fix the totals [3]. Go on.", "It is [3] — Fix the totals. Go on.", "It is PAY-3 — Fix the totals. Go on."),
            ("Moved PAY-3 “Fix the totals” [3] to Ben.", "Moved [3] “Fix the totals” to Ben.", "Moved PAY-3 “Fix the totals” to Ben."),
            ("In the Parcel tracking [4] backlog", "In the [4] backlog", "In the Parcel tracking backlog"),
            ("The comment on PAY-5 [5] waits.", "The comment on [5] waits.", "The comment on PAY-5 waits."),
            ("**PAY-3** is late, **PAY-5** is not [5].", "**PAY-3** is late, **[5]** is not.", "**PAY-3** is late, **PAY-5** is not."),
            ("| PAY-3 | Fix the totals [3] |", "| [3] | Fix the totals |", "| PAY-3 | Fix the totals |"),
            ("PAY-3 ([3]) is late", "[3] is late", "PAY-3 is late"),
        ):  # fmt: skip
            with self.subTest(text):
                self.assertEqual(named_once(text, self.REFS), page)
                self.assertEqual(named_once(text, self.REFS, plain_text=True), copy)

    def test_other_numbers_stay_where_they_are(self):
        for text in (
            "The totals are wrong [3].",
            "PAY-3 is late. Ask Ben about [3] first.",
            "PAY-33 [3] and PAY-5 [9]",
            "Write `PAY-3 [3]` here",
            "[PAY-3](https://example.com) [3] now",
        ):
            with self.subTest(text):
                self.assertEqual(named_once(text, self.REFS), text)

    def test_the_page_and_a_copy_show_it_once(self):
        self.ask(look("tickets", text="login"), "It is PAY-6 Fix login [1].", text="Which ticket is about login?")
        with access.acting_as(self.lea):
            shown = self.app.chat.shown(self.chat)["messages"][-1]
            kept = self.app.chat.get(self.chat)["messages"][-1]
        self.assertEqual((shown["content"], shown["plain"]), ("It is [1] Fix login.", "It is PAY-6 Fix login."))
        self.assertEqual(kept["content"], "It is PAY-6 Fix login [1].")  # the model reads its own words

    def test_the_model_reads_the_points(self):
        with access.acting_as(self.lea):
            self.app.projects.add_task(self.project, {"title": "Small one", "points": 2})
        self.ask(look("tickets", text="Small"), "Fine.", text="What is the shortest?")
        self.assertIn("2 points", json.dumps(self.sent()))


class WordsTests(AnswerCase):
    """What the person reads is what the records say."""

    def test_a_wrong_item_is_not_deleted(self):
        """The model takes t1 for t5. The person never spoke of t1, so nothing happens without a yes."""
        ids = self.todos("t1", "t2")
        events, answer = self.ask(do("list.remove", items=[ids["t1"]]), "Deleted t5.", text="Delete the to-do t5")
        self.assertEqual([p["status"] for p in self.plans(events)], ["waiting"])
        self.assertTrue(
            answer["content"].startswith("Nothing has changed yet. This waits for your yes"), answer["content"]
        )

    def test_the_list_of_someone_else_is_not_revealed(self):
        with access.acting_as(self.ben):
            self.app.day.add({"text": "t5"})
        _, answer = self.ask(do("list.remove", item="t5"), "Deleted t5.", text="Delete the to-do t5")
        self.assertIn("No changes were made. Nothing there fits to “t5”.", answer["content"])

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
            parts(("Project", "create", 1, "Big"), ("Board tickets", "create", 25)),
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
        """The model names the parts of a request. What the records do not show in the end is said first, whatever the model claims."""
        kickoff = do("calendar.add", title="Kickoff", starts="2031-01-10T10:00")
        two = lambda *names: do("ticket.create", project="PAY", tickets=[{"title": n} for n in names])
        tickets, todos, events = "Board tickets", "Personal to-dos", "Calendar reminders"
        for wanted, line, missing in (
            (
                [("Project", "create", 1, "Demo"), (tickets, "create", 2), (events, "create", 1), (todos, "create", 1)],
                do("project.create", name="Demo", code="DEM", tickets=[{"title": "a"}, {"title": "b"}])
                + "\n"
                + kickoff,
                "1 to-do",
            ),
            ([(tickets, "create", 2), (tickets, "change", 2)], two("c", "d"), "2 tickets to change"),
            (
                [("Project", "create", 1, "Epos"), (tickets, "create", 6)],
                do("project.create", name="Epos", code="EPO", tickets=[{"title": "Epic", "type": "epic"}]),
                "5 tickets",
            ),
            ([(tickets, "create", 3, "Login", "Signup", "Payment")], two("Login"), "2 tickets (Signup, Payment)"),
            ([(tickets, "create", 12)], two("One"), "11 tickets"),
            ([("Sprints", "create", 2)], do("sprint.create", project="PAY", name="X1"), "1 sprint"),
        ):
            with self.subTest(missing):
                _, answer = self.ask(parts(*wanted), line, *["All of it is done."] * 4, text="Do all of it")
                self.assertFalse(self.objective()["complete"])
                self.assertEqual(answer["content"].split("\n\n")[0], f"Still open: {missing}.")

    def test_other_names_for_the_same_work_leave_nothing_open(self):
        """A model calls a move a change, a sprint "other work" and a ticket by its key. That is no open work."""
        plan = do("ticket.plan", items=["PAY-6", "PAY-7"], sprint="X1")
        for wanted, line in (
            ([("Sprints", "create", 1, "the first sprint")], do("sprint.create", project="PAY", name="X1")),
            ([("Board tickets", "change", 2, "PAY-6", "PAY-7")], plan),
            ([("Other requested work", "change", 1)], do("board.change", project="PAY", add=["Testing"])),
            ([("Project", "change", 1, "the board")], do("board.change", project="PAY", add=["Check"])),
            ([("Sprints", "move", 1)], do("ticket.plan", items=["PAY-8"], sprint="X1")),
        ):
            with self.subTest(wanted):
                _, answer = self.ask(parts(*wanted), line, "It is done.", text="do it")
                self.assertEqual(answer["content"], "It is done.")
                self.assertTrue(self.objective()["complete"])

    def test_the_model_can_correct_its_list(self):
        _, answer = self.ask(
            parts(("Board tickets", "create", 3)),
            do("ticket.create", project="PAY", tickets=[{"title": "c"}, {"title": "d"}]),
            parts(("Board tickets", "create", 2)),
            "Two tickets are there.",
            text="make tickets for c and d",
        )
        self.assertEqual(answer["content"], "Two tickets are there.")
        self.assertTrue(self.objective()["complete"])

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
            parts(("Project", "create", 1, "Payments two"), ("Board tickets", "create", 2)),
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
        two = parts(("Project", "create", 1, "Alpha"), ("Calendar reminders", "create", 1))
        self.ask(two, "I cannot.", "I cannot.", "I cannot.", text="Create a project Alpha and a reminder for monday")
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
