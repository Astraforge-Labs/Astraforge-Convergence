# SPDX-License-Identifier: AGPL-3.0-only
"""Everyday requests from the release audit; fixed model replies, not a live provider."""

import json

from astraforge import access
from tests import test_ask


def D(do, **kw):
    return "DO " + json.dumps({"do": do, **kw})


def L(what, **kw):
    return "LOOK " + json.dumps({"what": what, **kw})


import datetime

TODAY = datetime.datetime.now(datetime.UTC).date()
SOON = (TODAY + datetime.timedelta(days=(4 - TODAY.weekday()) % 7 or 7)).isoformat()
TOMORROW = (TODAY + datetime.timedelta(days=1)).isoformat()
REVIEW_DAY = (TODAY + datetime.timedelta(days=2)).isoformat()


class EverydayRequests(test_ask.AskCase):
    """An ideal model: it looks when it has to, does exactly the right thing once, and says so."""

    def setUp(self):
        super().setUp()
        self.say = []
        self.net = self.online(lambda r: (200, test_ask.openai_reply(self.say.pop(0) if self.say else "Nothing more.")))
        with access.acting_as(self.lea):
            self.model = self.add_model(context=32000)
        with access.acting_as(self.lea):
            for t in ("Buy milk", "Send the report", "Call Ravi"):
                self.app.day.add({"text": t})
            self.app.day.add_event(
                {
                    "title": "Review call",
                    "starts": datetime.datetime.fromisoformat(REVIEW_DAY + "T10:00+00:00").timestamp(),
                    "ends": datetime.datetime.fromisoformat(REVIEW_DAY + "T10:30+00:00").timestamp(),
                }
            )
            self.app.day.keep({"kind": "document", "title": "Offer", "content": {"text": "Hello"}})
            self.login = self.app.projects.add_task(self.project, {"title": "Fix login"})["id"]  # PAY-6
            self.app.request(
                "POST",
                f"/api/projects/{self.project}/sprints",
                {"name": "Sprint 1", "goal": "", "starts": SOON, "ends": SOON},
            )

    def test_ideal(self):
        T = [
            ("add milk to my list", [D("list.add", tasks=[{"text": "Milk"}]), "Added."]),
            (
                "remind me to call mom tomorrow",
                [D("list.add", tasks=[{"text": "Call mom", "due": TOMORROW}]), "Done, it is on your list."],
            ),
            (
                "put the dentist into my calendar on friday at 10",
                [D("calendar.add", title="Dentist", starts=SOON + "T10:00"), "Done."],
            ),
            ("tick off Buy milk", [D("list.done", item="Buy milk"), "Ticked off."]),
            ("the report is done", [D("list.done", item="report"), "Ticked off."]),
            ("remove Call Ravi from my list", [D("list.remove", item="Call Ravi"), "Removed."]),
            (
                "Move the review call to 3 pm",
                [D("calendar.change", item="Review call", starts=REVIEW_DAY + "T15:00"), "Moved."],
            ),
            ("cancel the dentist", [L("my_calendar", days=10), D("calendar.remove", item="Dentist"), "Cancelled."]),
            ("close PAY-6", [D("ticket.close", items=["PAY-6"]), "PAY-6 is closed."]),
            (
                "Move PAY-6 to in progress",
                [D("ticket.move", items=["PAY-6"], to="In progress"), "PAY-6 is in progress."],
            ),
            (
                "assign PAY-6 to Ben",
                [D("ticket.change", items=["PAY-6"], set={"owner": "Ben Cole"}), "Ben has PAY-6 now."],
            ),
            (
                "set PAY-6 to high priority",
                [D("ticket.change", items=["PAY-6"], set={"priority": "high"}), "PAY-6 has high priority."],
            ),
            ("make PAY-6 due next friday", [D("ticket.change", items=["PAY-6"], set={"due": SOON}), "Done."]),
            (
                "rename PAY-6 to Repair the login",
                [D("ticket.change", items=["PAY-6"], set={"title": "Repair the login"}), "Renamed."],
            ),
            (
                "Add a comment to PAY-6 that the cause is found",
                [D("ticket.comment", items=["PAY-6"], text="The cause is found."), "Written."],
            ),
            (
                "Create a bug for the wrong totals in PAY",
                [
                    D("ticket.create", project="PAY", tickets=[{"title": "Wrong totals", "type": "bug"}]),
                    "PAY has a new bug.",
                ],
            ),
            ("Plan PAY-6 into Sprint 1", [D("ticket.plan", items=["PAY-6"], sprint="Sprint 1"), "Planned."]),
            (
                "Create a sprint called Sprint 2 in PAY",
                [D("sprint.create", project="PAY", name="Sprint 2"), "Sprint 2 is there."],
            ),
            (
                "Rename Sprint 1 in PAY to Launch",
                [D("sprint.change", project="PAY", sprint="Sprint 1", set={"name": "Launch"}), "Renamed."],
            ),
            (
                "Write a letter to my landlord about the heating",
                [
                    D("document.make", title="Heating", text="Dear landlord, please repair the heating. Thank you."),
                    "Your letter is ready.",
                ],
            ),
            (
                "Make a table of my costs: rent 900, food 300",
                [
                    D(
                        "sheet.make",
                        title="Costs",
                        sheets=[{"name": "Costs", "rows": [["Item", "Cost"], ["Rent", 900], ["Food", 300]]}],
                    ),
                    "The table is ready.",
                ],
            ),
            (
                "Change the offer so that it ends with thank you",
                [
                    L("documents", text="Offer"),
                    D("document.change", item=1, edits=[{"find": "Hello", "replace": "Hello, thank you"}]),
                    "Changed.",
                ],
            ),
            (
                "delete the document Offer",
                [L("documents", text="Offer"), D("made.remove", items=[1]), "It is in the bin."],
            ),
            (
                "Remember that I work from Chennai",
                [D("memory.add", text="Works from Chennai"), "I will remember that."],
            ),
            ("delete PAY-6", [D("ticket.delete", items=["PAY-6"]), "PAY-6 is in the bin."]),
            (
                "Create a project called Garden with 2 tickets",
                [
                    D("project.create", name="Garden", code="GARDEN", tickets=[{"title": "Dig"}, {"title": "Plant"}]),
                    "The project Garden is ready.",
                ],
            ),
            (
                "Add 3 tickets to PAY: Logo, Text, Colours",
                [
                    D(
                        "ticket.create",
                        project="PAY",
                        tickets=[{"title": "Logo"}, {"title": "Text"}, {"title": "Colours"}],
                    ),
                    "Three tickets are there.",
                ],
            ),
            ("Make PAY-7 wait for PAY-8", [D("ticket.wait", items=["PAY-7"], **{"for": "PAY-8"}), "Linked."]),
            ("Clear the finished tasks from my list", [D("list.remove", all="done"), "Waits for your yes."]),
            (
                "Show me the board of PAY",
                ["SHOW " + json.dumps({"tab": "board", "project": "PAY"}), "Here is the board."],
            ),
            ("Open my calendar", ["SHOW " + json.dumps({"tab": "calendar"}), "Here it is."]),
            ("Plan my day", [L("my_calendar", days=1), "You have nothing planned today."]),
            ("Make a summary of what is late", [L("tickets", late=True), "One ticket is late: PAY-3."]),
            ("Can you check what changed this week?", [L("history", days=7), "Several things changed."]),
            ("Please finish the sentence: roses are", ["red."]),
            ("change of plans, what is left today?", [L("my_list"), "Two things."]),
            (
                "Build me a chart of open tickets by owner",
                [
                    "SHOW "
                    + json.dumps(
                        {
                            "view": {
                                "title": "Open tickets",
                                "blocks": [{"show": "chart", "of": "tickets", "by": "owner", "title": "Open tickets"}],
                            }
                        }
                    ),
                    "The chart is ready.",
                ],
            ),
            (
                "Add a due date to the ticket Write a test and give it to Ben",
                [
                    L("tickets", text="Write a test"),
                    D("ticket.change", items=["PAY-4"], set={"due": SOON, "owner": "Ben Cole"}),
                    "Done.",
                ],
            ),
            (
                "Schedule a review of PAY-6 on friday at 9",
                [D("calendar.add", title="Review of PAY-6", starts=SOON + "T09:00"), "It is in your calendar."],
            ),
            ("Translate this into German: good morning", ["Guten Morgen."]),
            ("Make this sentence shorter: I am writing to you in order to ask for help", ["I need your help."]),
            ("Create a password for my router", ["Use a password manager to create one."]),
            ("Update me on the release 2.4", [L("releases"), "2.4 waits for an approval."]),
            ("Close the window, it is cold", ["I cannot do that."]),
        ]
        checks = {
            1: ("SELECT count(*) n FROM todos WHERE text='Milk'", 1),
            2: ("SELECT count(*) n FROM todos WHERE text='Call mom' AND due='" + TOMORROW + "'", 1),
            3: ("SELECT count(*) n FROM events WHERE title='Dentist'", 1),
            4: ("SELECT count(*) n FROM todos WHERE text='Buy milk' AND done IS NOT NULL", 1),
            5: ("SELECT count(*) n FROM todos WHERE text='Send the report' AND done IS NOT NULL", 1),
            6: ("SELECT count(*) n FROM todos WHERE text='Call Ravi'", 0),
            7: (
                "SELECT count(*) n FROM events WHERE title='Review call' AND starts="
                + str(datetime.datetime.fromisoformat(REVIEW_DAY + "T15:00+00:00").timestamp()),
                1,
            ),
            8: ("SELECT count(*) n FROM events WHERE title='Dentist'", 0),
            9: ("SELECT count(*) n FROM tasks WHERE title='Fix login' AND stage=3", 1),
            10: ("SELECT count(*) n FROM tasks WHERE title='Fix login' AND stage=1", 1),
            11: ("SELECT count(*) n FROM tasks WHERE title='Fix login' AND owner='Ben Cole'", 1),
            12: ("SELECT count(*) n FROM tasks WHERE title='Fix login' AND priority=3", 1),
            13: ("SELECT count(*) n FROM tasks WHERE title='Fix login' AND due='" + SOON + "'", 1),
            14: ("SELECT count(*) n FROM tasks WHERE title='Repair the login'", 1),
            15: (
                "SELECT count(*) n FROM comments WHERE task_id='" + self.login + "' AND text='The cause is found.'",
                1,
            ),
            16: ("SELECT count(*) n FROM tasks WHERE title='Wrong totals' AND type='bug'", 1),
            17: (
                "SELECT count(*) n FROM tasks t JOIN sprints s ON s.id=t.sprint_id WHERE t.id='"
                + self.login
                + "' AND s.name='Sprint 1'",
                1,
            ),
            18: ("SELECT count(*) n FROM sprints WHERE name='Sprint 2'", 1),
            19: ("SELECT count(*) n FROM sprints WHERE name='Launch'", 1),
            20: ("SELECT count(*) n FROM made WHERE title='Heating' AND content LIKE '%please repair the heating%'", 1),
            21: (
                "SELECT count(*) n FROM made WHERE title='Costs' AND content LIKE '%900%' AND content LIKE '%300%'",
                1,
            ),
            22: ("SELECT count(*) n FROM made WHERE title='Offer' AND content LIKE '%thank you%'", 1),
            23: ("SELECT count(*) n FROM made WHERE title='Offer'", 0),
            24: ("SELECT count(*) n FROM memories WHERE text='Works from Chennai'", 1),
            25: ("SELECT count(*) n FROM tasks WHERE id='" + self.login + "'", 0),
            26: (
                "SELECT count(*) n FROM tasks t JOIN projects p ON p.id=t.project_id WHERE p.code='GARDEN' AND t.title IN ('Dig','Plant')",
                2,
            ),
            27: (
                "SELECT count(*) n FROM tasks t JOIN projects p ON p.id=t.project_id WHERE p.code='PAY' AND t.title IN ('Logo','Text','Colours')",
                3,
            ),
            28: (
                "SELECT count(*) n FROM task_needs n JOIN tasks t ON t.id=n.task_id JOIN tasks o ON o.id=n.other_task WHERE t.number=7 AND o.number=8 AND t.project_id=o.project_id",
                1,
            ),
            29: ("SELECT count(*) n FROM todos WHERE done IS NOT NULL", 2),
            37: ("SELECT count(*) n FROM made WHERE title='Open tickets' AND content LIKE '%owner%'", 1),
            38: (
                "SELECT count(*) n FROM tasks WHERE title='Write a test' AND owner='Ben Cole' AND due='" + SOON + "'",
                1,
            ),
            39: (
                "SELECT count(*) n FROM events WHERE title='Review of PAY-6' AND starts="
                + str(datetime.datetime.fromisoformat(SOON + "T09:00+00:00").timestamp()),
                1,
            ),
        }
        tables = ("todos", "events", "tasks", "projects", "sprints", "made", "memories", "comments", "task_needs")
        for i, (text, replies) in enumerate(T, 1):
            with self.subTest(text=text):
                with access.acting_as(self.lea):
                    chat = self.app.chat.create(self.model)["id"]
                    before = {
                        t: [dict(r) for r in self.app.db.rows("SELECT * FROM " + t + " ORDER BY id")] for t in tables
                    }
                self.say[:] = replies
                events = list(
                    self.call(self.lea, "POST", f"/api/conversations/{chat}/send", {"model": self.model, "text": text})
                )
                with access.acting_as(self.lea):
                    answer = self.app.chat.get(chat)["messages"][-1]["content"]
                    if i in checks:
                        sql, expected = checks[i]
                        self.assertEqual(self.app.db.one(sql)["n"], expected, text)
                    if i not in checks or i == 29:
                        after = {
                            t: [dict(r) for r in self.app.db.rows("SELECT * FROM " + t + " ORDER BY id")]
                            for t in tables
                        }
                        self.assertEqual(before, after, text)
                plans = [e["plan"] for e in events if e["type"] == "plan"]
                self.assertEqual(
                    [p["status"] for p in plans],
                    ["waiting"] if i == 29 else ["done"] if i in checks and i != 37 else [],
                    text,
                )
                if i in (30, 31, 37):
                    self.assertTrue(any(e["type"] == "show" for e in events), text)
                # The verified result may be prepended, but the model's response
                # must survive. A confirmation is not a successful mutation.
                self.assertTrue(answer.endswith(replies[-1]), answer)
                self.assertFalse(any(e["type"] == "error" for e in events))
