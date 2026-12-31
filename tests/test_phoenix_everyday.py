# SPDX-License-Identifier: AGPL-3.0-only
"""Everyday requests from the release audit; fixed model replies, not a live provider."""
import json
import time
from astraforge import access
from tests import test_ask

def D(do, **kw):
    return "DO " + json.dumps({"do": do, **kw})
def L(what, **kw):
    return "LOOK " + json.dumps({"what": what, **kw})
import datetime
SOON = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()
class EverydayRequests(test_ask.AskCase):
    """An ideal model: it looks when it has to, does exactly the right thing once, and says so."""
    def setUp(self):
        super().setUp()
        self.say = []
        self.net = self.online(lambda r: (200, test_ask.openai_reply(self.say.pop(0) if self.say else "Nothing more.")))
        with access.acting_as(self.lea):
            self.model = self.add_model(context=32000)
        with access.acting_as(self.lea):
            for t in ("Buy milk", "Send the report", "Call Ravi"): self.app.day.add({"text": t})
            for i, t in enumerate(("Dentist", "Review call")): self.app.day.add_event({"title": t, "starts": time.time() + 86400 * (i + 1), "ends": time.time() + 86400 * (i + 1) + 1800})
            self.app.day.keep({"kind": "document", "title": "Offer", "content": {"text": "Hello"}})
            self.login = self.app.projects.add_task(self.project, {"title": "Fix login"})["id"]  # PAY-6
            self.app.request("POST", f"/api/projects/{self.project}/sprints", {"name": "Sprint 1", "goal": "", "starts": SOON, "ends": SOON})
    def test_ideal(self):
        T = [
          ("add milk to my list", [D("list.add", tasks=[{"text": "Milk"}]), "Added."]),
          ("remind me to call mom tomorrow", [D("list.add", tasks=[{"text": "Call mom", "due": SOON}]), "Done, it is on your list."]),
          ("put the dentist into my calendar on friday at 10", [D("calendar.add", title="Dentist", starts=SOON + "T10:00"), "Done."]),
          ("tick off Buy milk", [D("list.done", item="Buy milk"), "Ticked off."]),
          ("the report is done", [D("list.done", item="report"), "Ticked off."]),
          ("remove Call Ravi from my list", [D("list.remove", item="Call Ravi"), "Removed."]),
          ("Move the review call to 3 pm", [D("calendar.change", item="Review call", starts=SOON + "T15:00"), "Moved."]),
          ("cancel the dentist", [L("my_calendar", days=10), D("calendar.remove", items=[1]), "Cancelled."]),
          ("close PAY-6", [D("ticket.close", items=["PAY-6"]), "PAY-6 is closed."]),
          ("Move PAY-6 to in progress", [D("ticket.move", items=["PAY-6"], to="In progress"), "PAY-6 is in progress."]),
          ("assign PAY-6 to Ben Cole", [D("ticket.change", items=["PAY-6"], set={"owner": "Ben Cole"}), "Ben has PAY-6 now."]),
          ("set PAY-6 to high priority", [D("ticket.change", items=["PAY-6"], set={"priority": "high"}), "PAY-6 has high priority."]),
          ("make PAY-6 due next friday", [D("ticket.change", items=["PAY-6"], set={"due": SOON}), "Done."]),
          ("rename PAY-6 to Repair the login", [D("ticket.change", items=["PAY-6"], set={"title": "Repair the login"}), "Renamed."]),
          ("Add a comment to PAY-6 that the cause is found", [D("ticket.comment", items=["PAY-6"], text="The cause is found."), "Written."]),
          ("Create a bug for the wrong totals in PAY", [D("ticket.create", project="PAY", tickets=[{"title": "Wrong totals", "type": "bug"}]), "PAY has a new bug."]),
          ("Plan PAY-6 into Sprint 1", [D("ticket.plan", items=["PAY-6"], sprint="Sprint 1"), "Planned."]),
          ("Create a sprint called Sprint 2 in PAY", [D("sprint.create", project="PAY", name="Sprint 2"), "Sprint 2 is there."]),
          ("Rename Sprint 1 in PAY to Launch", [D("sprint.change", project="PAY", sprint="Sprint 1", set={"name": "Launch"}), "Renamed."]),
          ("Write a letter to my landlord about the heating", [D("document.make", title="Heating", text="Dear landlord, ..."), "Your letter is ready."]),
          ("Make a table of my costs: rent 900, food 300", [D("sheet.make", title="Costs", sheets=[{"name": "Costs", "rows": [["Item", "Cost"], ["Rent", 900], ["Food", 300]]}]), "The table is ready."]),
          ("Change the offer so that it ends with thank you", [L("documents", text="Offer"), D("document.change", item=1, edits=[{"find": "Hello", "replace": "Hello, thank you"}]), "Changed."]),
          ("delete the document Offer", [L("documents", text="Offer"), D("made.remove", items=[1]), "It is in the bin."]),
          ("Remember that I work from Chennai", [D("memory.add", text="Works from Chennai"), "I will remember that."]),
          ("delete PAY-6", [D("ticket.delete", items=["PAY-6"]), "PAY-6 is in the bin."]),
          ("Create a project called Garden with 2 tickets", [D("project.create", name="Garden", code="GARDEN", tickets=[{"title": "Dig"}, {"title": "Plant"}]), "The project Garden is ready."]),
          ("Add 3 tickets to PAY: Logo, Text, Colours", [D("ticket.create", project="PAY", tickets=[{"title": "Logo"}, {"title": "Text"}, {"title": "Colours"}]), "Three tickets are there."]),
          ("Make PAY-7 wait for PAY-8", [D("ticket.wait", items=["PAY-7"], **{"for": "PAY-8"}), "Linked."]),
          ("Clear the finished tasks from my list", [D("list.remove", all="done"), "Waits for your yes."]),
          ("Show me the board of PAY", ['SHOW ' + json.dumps({"page": "board", "project": "PAY"}), "Here is the board."]),
          ("Open my calendar", ['SHOW ' + json.dumps({"page": "calendar"}), "Here it is."]),
          ("Plan my day", [L("my_calendar", days=1), "You have nothing planned today."]),
          ("Make a summary of what is late", [L("tickets", late=True), "One ticket is late: PAY-3."]),
          ("Can you check what changed this week?", [L("history", days=7), "Several things changed."]),
          ("Please finish the sentence: roses are", ["red."]),
          ("change of plans, what is left today?", [L("my_list"), "Two things."]),
          ("Build me a chart of open tickets by owner", ['SHOW ' + json.dumps({"view": {"title": "Open tickets", "blocks": [{"show": "chart", "of": "tickets", "by": "owner", "title": "Open tickets"}]}}), "The chart is ready."]),
          ("Add a due date to the ticket Write a test and give it to Ben", [L("tickets", text="Write a test"), D("ticket.change", items=["PAY-4"], set={"due": SOON, "owner": "Ben Cole"}), "Done."]),
          ("Schedule a review of PAY-6 on friday at 9", [D("calendar.add", title="Review of PAY-6", starts=SOON + "T09:00"), "It is in your calendar."]),
          ("Translate this into German: good morning", ["Guten Morgen."]),
          ("Make this sentence shorter: I am writing to you in order to ask for help", ["I need your help."]),
          ("Create a password for my router", ["Use a password manager to create one."]),
          ("Update me on the release 2.4", [L("releases"), "2.4 waits for an approval."]),
          ("Close the window, it is cold", ["I cannot do that."]),
        ]
        for text, replies in T:
            with self.subTest(text=text):
                with access.acting_as(self.lea):
                    chat = self.app.chat.create(self.model)["id"]
                self.say[:] = replies
                events = list(self.call(self.lea, "POST", f"/api/conversations/{chat}/send",
                                        {"model": self.model, "text": text}))
                with access.acting_as(self.lea):
                    answer = self.app.chat.get(chat)["messages"][-1]["content"]
                # The verified result may be prepended, but the model's response
                # must survive. A confirmation is not a successful mutation.
                self.assertTrue(answer.endswith(replies[-1]), answer)
                self.assertFalse(any(e["type"] == "error" for e in events))
