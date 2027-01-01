# SPDX-License-Identifier: AGPL-3.0-only
"""What counts as an order of the person. Each sentence meets a model that wants to change the item at once."""

import datetime
import json

from astraforge import access
from tests import test_ask


def do(name, /, **data):
    return "DO " + json.dumps({"do": name, **data})


class OrderCase(test_ask.AskCase):
    ask = test_ask.AnswerTests.ask
    sent = test_ask.AnswerTests.sent

    def setUp(self):
        super().setUp()
        self.say = []
        self.net = self.online(lambda r: (200, test_ask.openai_reply(self.say.pop(0) if self.say else "Nothing more.")))
        with access.acting_as(self.lea):
            self.model = self.add_model(context=32000)
            self.chat = self.app.chat.create(self.model)["id"]
            for title in ("Fix login", "Move to Azure", "Pay invoices and bonuses"):  # PAY-6, PAY-7, PAY-8
                self.app.projects.add_task(self.project, {"title": title})

    def status(self, text, *lines, pasted=None):
        """The states of the plans that come from these lines of the model."""
        events, _ = self.ask(*lines, "Done.", text=text, pasted=pasted)
        return [e["plan"]["status"] for e in events if e["type"] == "plan"]

    def ticket(self, number):
        return self.app.db.one("SELECT * FROM tasks WHERE project_id=? AND number=?", self.project, number)

    def todos(self, *texts):
        with access.acting_as(self.lea):
            for row in self.app.db.rows("SELECT id FROM todos WHERE person_id=?", self.lea.id):
                self.app.day.remove(row["id"])
            return {t: "todo:" + self.app.day.add({"text": t})["id"] for t in texts}


class ToDoTests(OrderCase):
    def remove(self, text, *wanted, pasted=None):
        ids = self.todos("t1", "t2", "t5", "Send the report")
        return self.status(text, do("list.remove", items=[ids[w] for w in wanted]), pasted=pasted)

    def test_clear_orders_start_at_once(self):
        for text in (
            "delete t2",
            "Delete t2!",
            "DELETE T2",
            "yes, delete t2",
            "just delete t2",
            "hi, please delete t2, thanks",
            "Can you delete t2?",
            "could you please remove my to-do 't2' from my list?",
            "t2 can go",
            "get rid of the task t2",
            "I don't need t2 any more, delete it",
            "I no longer need t2. Remove it please.",
            "delete t2 but keep t5",
        ):
            with self.subTest(text):
                self.assertEqual(self.remove(text, "t2"), ["done"])

    def test_several_named_items_start_at_once(self):
        for text in ("delete t2 and t5", "delete t2, t5", "remove t2, then remove t5", "delete t2; delete t5"):
            with self.subTest(text):
                self.assertEqual(self.remove(text, "t2", "t5"), ["done"])
        self.assertEqual(self.remove("delete t2 and t5", "t1", "t2", "t5"), ["waiting"])  # one more than was named
        self.assertEqual(self.remove("delete the old ones", "t2", "t5"), ["waiting"])

    def test_a_part_of_a_name_is_enough_when_only_one_fits(self):
        self.assertEqual(self.remove("delete the report", "Send the report"), ["done"])
        ids = self.todos("Send the report", "Read the report")
        self.assertEqual(
            self.status("delete the report", do("list.remove", items=[ids["Read the report"]])), ["waiting"]
        )

    def test_everything_else_is_shown_first(self):
        for text in (
            "Delete t2?",
            "Delete t2, ok?",
            "Is t2 done? Delete t2?",
            "Should we delete t2",
            "My colleague would delete t2",
            "In the meeting they said: delete t2",
            "Nina: delete t2",
            "Tomorrow delete t2",
            "delete t2 on Monday",
            "delete t2, or better not",
            "delete t2 (joke)",
            "Before lunch, delete t2",
            "Provided that it is old, delete t2",
            "delete t2 as discussed with Nina",
            "Not now: delete t2",
            "Translate this\ndelete t2",
            "The button says delete t2",
            "delete t2\nBest regards\nNina",
            "delete t5",
            "I like t2",
            "t2",
        ):
            with self.subTest(text):
                self.assertEqual(self.remove(text, "t2"), ["waiting"])
        self.assertEqual(self.remove("delete everything except t2", "t2"), [])  # not even offered

    def test_pasted_text_names_an_item_but_never_orders(self):
        self.assertEqual(self.remove("delete t2", "t2", pasted=[[7, 9]]), ["done"])
        self.assertEqual(self.remove("delete t2", "t2", pasted=[[0, 9]]), ["waiting"])

    def test_done_in_everyday_words(self):
        for text in ("t2 is done", "I finished t2", "I'm done with t2", "check off t2", "mark t2 as done", "close t2"):
            with self.subTest(text):
                self.assertEqual(self.status(text, do("list.done", items=[self.todos("t1", "t2")["t2"]])), ["done"])


class TicketTests(OrderCase):
    def test_clear_orders_start_at_once(self):
        tomorrow = (datetime.datetime.now(datetime.UTC).date() + datetime.timedelta(days=1)).isoformat()
        for text, line in (
            ("I started PAY-6", do("ticket.move", items=["PAY-6"], to="In progress")),
            ("put PAY-6 in review", do("ticket.move", items=["PAY-6"], to="Review")),
            ("close the login ticket", do("ticket.close", items=["PAY-6"])),
            ("reopen PAY-6", do("ticket.move", items=["PAY-6"], to="Backlog")),
            ("close PAY-6 and PAY-7", do("ticket.close", items=["PAY-6", "PAY-7"])),
            ("assign PAY-6 to me", do("ticket.change", items=["PAY-6"], set={"owner": self.lea.name})),
            ("assign PAY-6, PAY-7 to Ben", do("ticket.change", items=["PAY-6", "PAY-7"], set={"owner": "Ben Cole"})),
            ("PAY-6 is urgent", do("ticket.change", items=["PAY-6"], set={"priority": "urgent"})),
            ("set PAY-6 to 5 points", do("ticket.change", items=["PAY-6"], set={"points": 5})),
            ("PAY-6 is due tomorrow", do("ticket.change", items=["PAY-6"], set={"due": tomorrow})),
            (
                "make PAY-7 urgent and give it to Ben",
                do("ticket.change", items=["PAY-7"], set={"priority": "urgent", "owner": "Ben Cole"}),
            ),
            (
                "assign PAY-8 to Ben and make it due tomorrow",
                do("ticket.change", items=["PAY-8"], set={"due": tomorrow, "owner": "Ben Cole"}),
            ),
            ("rename Move to Azure to Move to AWS", do("ticket.change", items=["PAY-7"], set={"title": "Move to AWS"})),
            ("close Pay invoices and bonuses", do("ticket.close", items=["PAY-8"])),
            (
                "comment on PAY-6: ask Ben, he knows. Then go on",
                do("ticket.comment", items=["PAY-6"], text="ask Ben, he knows. Then go on"),
            ),
        ):
            with self.subTest(text):
                self.assertIn(self.status(text, line), (["done"], []))

    def test_an_order_and_something_new_in_one_sentence(self):
        found = self.status(
            "close PAY-6 and create a ticket Logo in PAY",
            do("ticket.close", items=["PAY-6"])
            + "\n"
            + do("ticket.create", project="PAY", tickets=[{"title": "Logo"}]),
        )
        self.assertEqual(found, ["done", "done"])

    def test_a_change_that_nobody_ordered_is_shown_first(self):
        for text, line in (
            ("close PAY-6", do("ticket.delete", items=["PAY-6"])),
            ("close PAY-6", do("ticket.close", items=["PAY-7"])),
            ("close PAY-6", do("ticket.close", items=["PAY-6", "PAY-7"])),
            ("assign PAY-6 to Ben", do("ticket.change", items=["PAY-6"], set={"owner": "Ben Cole", "priority": "low"})),
            ("make PAY-6 due tomorrow", do("ticket.change", items=["PAY-6"], set={"due": "2031-03-01"})),
            ("rename PAY-6 to Sign in", do("ticket.change", items=["PAY-6"], set={"title": "Something else"})),
            ("move PAY-6 to review", do("ticket.close", items=["PAY-6"])),
            ("comment on PAY-6: fine", do("ticket.comment", items=["PAY-6"], text="Not fine")),
            ("create a ticket Logo in PAY", do("ticket.close", items=["PAY-6"])),
            ("what about PAY-6? close it", do("ticket.close", items=["PAY-6"])),
        ):
            with self.subTest(text):
                self.assertEqual(self.status(text, line), ["waiting"])

    def test_it_means_the_item_of_the_sentence_before(self):
        self.assertEqual(self.status("PAY-6 is done. Close it.", do("ticket.close", items=["PAY-6"])), ["done"])
        self.assertEqual(self.status("close it", do("ticket.close", items=["PAY-7"])), ["waiting"])

    def test_a_long_message_is_read_quickly(self):
        self.assertEqual(self.status("close PAY-6, " * 70 + "please", do("ticket.close", items=["PAY-6"])), ["waiting"])
