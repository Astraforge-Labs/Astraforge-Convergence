# SPDX-License-Identifier: AGPL-3.0-only
"""The sync engine with a tracker in memory that can fail at any step, and then with the formats of Jira and Azure Boards."""
import hashlib
import hmac
import json
import random
import re
import unittest
from importlib.util import find_spec
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

from astraforge import access, trackers
from astraforge.errors import AppError, Conflict, Forbidden, NotFound, ServiceError
from tests.test_people import PeopleCase

STATES = {"To Do": "s0", "Doing": "s1", "Checking": "s2", "Finished": "s3"}
TYPES = {"Task": "task", "Bug": "bug", "Story": "story"}


class Store:
    """The other side. Each write gets a new version, and `broken` makes the next calls fail."""

    def __init__(self):
        self.items, self.notes, self.clock, self.broken, self.writes, self.lose = {}, {}, 1000.0, 0, 0, 0

    def tick(self):
        self.clock += 1
        return self.clock

    def fail(self):
        if self.broken:
            self.broken -= 1
            raise ServiceError("Down", 503)

    def add(self, title, mark="", **more):
        number = str(len(self.items) + 1)
        self.items[number] = {"id": number, "key": f"X-{number}", "url": f"https://t.example.com/X-{number}", "title": title, "description": "", "state": "To Do", "type": "Task", "priority": 2, "owner": "", "owner_id": "", "due": None, "points": 0, "parent": "", "sprint": None, "mark": mark, "updated": self.tick(), **more}
        self.items[number]["version"] = str(self.items[number]["updated"])
        return number

    def set(self, number, **values):
        self.items[number].update(values, updated=self.tick())
        self.items[number]["version"] = str(self.items[number]["updated"])


class Memory(trackers.Tracker):
    store: Store

    def changed(self, since, now):
        self.store.fail()
        rows = [dict(i) for i in self.store.items.values()]
        random.shuffle(rows)  # order never matters
        for at in range(0, len(rows), 3):
            self.store.fail()
            yield rows[at:at + 3] + rows[at:at + 1]  # and a repeat changes nothing

    def get(self, item):
        self.store.fail()
        return dict(self.store.items[item]) if item in self.store.items else None

    def find_mark(self, mark):
        self.store.fail()
        return next((dict(i) for i in self.store.items.values() if i["mark"] == mark), None)

    def _lost(self):
        self.store.writes += 1
        if self.store.lose:  # it worked, but the answer never arrives
            self.store.lose -= 1
            raise ServiceError("Lost", None)

    def create(self, values, mark):
        self.store.fail()
        number = self.store.add(mark=mark, **self.put(values))
        self._lost()
        return number

    def update(self, item, values, version):
        self.store.fail()
        if self.store.items[item]["version"] != version:
            raise ServiceError("Someone was faster", 409)
        self.store.set(item, **self.put(values))
        self._lost()

    @staticmethod
    def put(values):
        return {**values, "sprint": sprint(values["sprint"]) if values["sprint"] else None} if "sprint" in values else values

    def comments(self, item):
        self.store.fail()
        return list(self.store.notes.get(item, []))

    def comment(self, item, text):
        self.store.fail()
        self.store.notes.setdefault(item, []).append({"id": str(self.store.tick()), "author": "Us", "text": text, "time": 5.0})
        self._lost()
        return self.store.notes[item][-1]["id"]

    def past(self, item):
        return {"moves": [{"time": 100.0, "from": "To Do", "to": "Doing"}], "files": [{"id": "1", "name": "a.txt", "size": 2}, {"id": "2", "name": "a.exe", "size": 2}, {"id": "3", "name": "big.txt", "size": 10**9}]}

    def file(self, file, limit):
        return b"hi"

    def _sprints(self):
        return {"Sprint 9": 9}

    def look(self):
        return {"types": list(TYPES), "states": list(STATES)}


def sprint(name, over=False):
    return {"name": name, "over": over, "starts": "2026-12-21", "ends": "2027-01-04", "goal": "Ship"}


class SyncCase(PeopleCase):
    connector, fields = "jira", {"site": "acme", "email": "a@example.com", "token": "t"}

    def setUp(self):
        super().setUp()
        self.lead, self.dev = self.person("Asha Rao", ("tech_lead", self.red)), self.person("Ben Cole", ("developer", self.red))
        self.project = self.call(self.lead, "POST", "/api/projects", {"name": "Payments", "code": "PAY"})["id"]
        self.connection = self.call(self.lead, "POST", "/api/connections", {"connector": self.connector, "fields": self.fields})["id"]
        self.settings = {"connection": self.connection, "project": "PAY", "states": STATES, "types": TYPES, "comments": True, "files": True, "send_new": True, "people": {"Ben Cole": "u-ben"}}

    def save(self, who=None, **more):
        self.id = self.call(who or self.lead, "PUT", f"/api/projects/{self.project}/sync", {**self.settings, **more})["id"]
        return self.id

    def sync(self, tries=1):
        with access.acting_as(access.SYSTEM):
            for _ in range(tries):
                try:
                    return self.app.syncs.run(self.id)
                except ServiceError:
                    continue
        return None

    def tasks(self):
        return {t["title"]: t for t in self.call(self.dev, "GET", f"/api/projects/{self.project}")["tasks"]}

    def edit(self, which, **values):
        t = self.tasks()[which]
        self.call(self.dev, "PUT", f"/api/tasks/{t['id']}", {**{k: t[k] for k in ("title", "description", "owner", "priority", "points", "due", "version")}, **values})

    def move(self, title, state):
        self.call(self.dev, "POST", f"/api/tasks/{self.tasks()[title]['id']}/move", {"state": state})

    def problems(self):
        return self.call(self.dev, "GET", f"/api/projects/{self.project}/sync")["problems"]


class EngineTests(SyncCase):
    def setUp(self):
        super().setUp()
        self.store = Store()
        self.app.syncs.trackers = {"jira": type("T", (Memory,), {"store": self.store})}
        self.settings["points_field"] = "points"
        self.save()

    def test_items_move_both_ways_and_there_is_no_loop(self):
        self.store.add("From there", state="Doing", owner="Ben", owner_id="u-ben", priority=4)
        self.call(self.dev, "POST", f"/api/projects/{self.project}/tasks", {"title": "From here", "owner": "Ben Cole", "points": 3})
        self.assertEqual(self.sync(), {"new_here": 1, "new_there": 1, "here": 0, "there": 0, "conflicts": 0, "errors": 0})
        there = self.tasks()["From there"]
        self.assertEqual((there["state"], there["owner"], there["priority"]), ("s1", "Ben Cole", 4))
        self.assertEqual((self.store.items["2"]["title"], self.store.items["2"]["owner"]), ("From here", "u-ben"))
        writes, versions = self.store.writes, {k: t["version"] for k, t in self.tasks().items()}
        for _ in range(3):
            self.assertEqual(sum(self.sync().values()), 0)
        self.assertEqual((self.store.writes, {k: t["version"] for k, t in self.tasks().items()}), (writes, versions))
        self.store.set("1", state="Finished", title="Renamed there")
        self.edit("From here", title="Renamed here", due="2027-01-05")
        self.move("Renamed here", "s2")
        self.sync()
        self.assertEqual((self.tasks()["Renamed there"]["state"], self.store.items["2"]["title"], self.store.items["2"]["due"], self.store.items["2"]["state"]), ("s3", "Renamed here", "2027-01-05", "Checking"))
        self.assertEqual(sum(self.sync().values()), 0)

    def test_history_and_files_come_along(self):
        self.store.add("Old one", state="Doing")
        self.sync()
        task = self.tasks()["Old one"]["id"]
        self.assertEqual([f["name"] for f in self.call(self.dev, "GET", f"/api/tasks/{task}")["files"]], ["a.txt"])
        with access.acting_as(self.dev):
            self.assertIn(100.0, [r["time"] for r in self.app.db.rows("SELECT time FROM task_moves WHERE task_id=?", task)])

    def test_double_edits_lose_nothing(self):
        self.store.add("One")
        self.sync()
        self.store.set("1", title="There", description="new text")
        self.edit("One", title="Here", priority=4)
        self.assertEqual(self.sync()["conflicts"], 1)
        self.assertEqual((self.store.items["1"]["title"], self.store.items["1"]["priority"], self.tasks()["Here"]["description"]), ("There", 4, "new text"))
        problem = self.problems()[0]
        self.assertEqual((problem["state"], problem["conflict"]), ("conflict", {"title": {"here": "Here", "there": "There"}}))
        self.assertEqual(self.sync()["conflicts"], 1)
        for choice in ({}, {"title": "x"}, {"title": "here", "due": "here"}):
            with self.assertRaises(AppError):
                self.call(self.dev, "POST", f"/api/sync-items/{problem['id']}/settle", {"choice": choice})
        self.call(self.dev, "POST", f"/api/sync-items/{problem['id']}/settle", {"choice": {"title": "here"}})
        self.sync()
        self.assertEqual((self.store.items["1"]["title"], self.problems()), ("Here", []))
        self.store.set("1", title="A")
        self.edit("Here", title="B")
        self.sync()
        self.call(self.dev, "POST", f"/api/sync-items/{self.problems()[0]['id']}/settle", {"choice": {"title": "there"}})
        self.sync()
        self.assertEqual((list(self.tasks()), self.store.items["1"]["title"]), (["A"], "A"))

    def test_the_owner_of_a_field_wins(self):
        self.save(owners={"title": "there", "priority": "here", "due": "off"})
        self.store.add("One", due="2027-01-01")
        self.sync()
        self.store.set("1", title="There", priority=1, due="2027-02-02")
        self.edit("One", title="Here", priority=4)
        self.sync()
        task = self.tasks()["There"]
        self.assertEqual((self.store.items["1"]["priority"], task["priority"], task["due"], self.problems()), (4, 4, "2027-01-01", []))

    def test_comments_once_each(self):
        self.store.add("One")
        self.store.notes["1"] = [{"id": "c1", "author": "Zoe", "text": "Hello", "time": 7.0}]
        self.sync()
        task = self.tasks()["One"]["id"]
        self.call(self.dev, "POST", f"/api/tasks/{task}/comments", {"text": "Hi"})
        self.store.lose = 1
        self.sync()
        for _ in range(3):
            self.sync(2)
        shown = [(c["author"], c["text"], c["created"]) for c in self.call(self.dev, "GET", f"/api/tasks/{task}")["comments"]]
        self.assertEqual((shown[0], len(shown), len(self.store.notes["1"])), (("Zoe", "Hello", 7.0), 2, 2))
        self.assertTrue(self.store.notes["1"][1]["text"].startswith("Ben Cole: Hi"))

    def words(self, number):
        """A sprint goes out by its name."""
        found = self.store.items[number]["sprint"]
        return found["name"] if isinstance(found, dict) else found

    def test_parents_come_along_in_any_order(self):
        for title, kind, parent in (("Child", "Task", "X-2"), ("Story", "Story", "X-3"), ("Epic", "Epic", ""), ("Loose", "Task", "X-99"), ("Twin", "Task", "X-1")):
            self.store.add(title, type=kind, parent=parent)
        self.save(types={**TYPES, "Epic": "epic"})
        self.assertEqual(self.sync()["errors"], 0)
        t = self.tasks()
        self.assertEqual((t["Child"]["parent_id"], t["Story"]["parent_id"], t["Epic"]["parent_id"], t["Loose"]["parent_id"], t["Twin"]["parent_id"]), (t["Story"]["id"], t["Epic"]["id"], None, None, None))
        self.assertEqual(sum(self.sync().values()), 0)
        self.assertEqual([self.store.items[n]["parent"] for n in "45"], ["X-99", "X-1"])  # what cannot be said here is left alone there
        self.store.set("1", parent="X-3")
        self.sync()
        self.assertEqual(self.tasks()["Child"]["parent_id"], t["Epic"]["id"])
        child = self.tasks()["Child"]
        self.call(self.dev, "PUT", f"/api/tasks/{child['id']}", {**child, "fields": {}, "parent_id": None})
        self.sync()
        self.assertEqual((self.store.items["1"]["parent"], self.tasks()["Child"]["parent_id"]), ("", None))
        self.assertEqual(sum(self.sync().values()), 0)

    def test_new_parents_are_sent_before_their_children(self):
        self.save(types={**TYPES, "Epic": "epic"})
        add = lambda title, **more: self.call(self.dev, "POST", f"/api/projects/{self.project}/tasks", {"title": title, **more})["id"]  # noqa: E731
        child, epic = add("Child"), add("Epic", type="epic")
        task = self.tasks()["Child"]
        self.call(self.dev, "PUT", f"/api/tasks/{child}", {**task, "fields": {}, "parent_id": epic})
        self.sync()
        by = {i["title"]: i for i in self.store.items.values()}
        self.assertEqual(by["Child"]["parent"], by["Epic"]["key"])

    def test_sprints_go_both_ways(self):
        self.store.add("One", sprint=sprint("Sprint 7"))
        self.store.add("Old", sprint=sprint("Sprint 1", over=True))
        self.store.add("None")
        self.sync()
        page = self.call(self.dev, "GET", f"/api/projects/{self.project}")
        self.assertEqual([(s["name"], s["state"], s["starts"], s["ends"], s["goal"]) for s in page["sprints"]], [("Sprint 7", "planned", "2026-12-21", "2027-01-04", "Ship")])
        seven = page["sprints"][0]["id"]
        self.assertEqual({t["title"]: t["sprint_id"] for t in page["tasks"]}, {"One": seven, "Old": None, "None": None})
        self.assertEqual(sum(self.sync().values()), 0)
        nine = self.call(self.lead, "POST", f"/api/projects/{self.project}/sprints", {"name": "Sprint 9"})["id"]
        mine = self.call(self.lead, "POST", f"/api/projects/{self.project}/sprints", {"name": "Only here"})["id"]
        with access.acting_as(self.lead):
            self.app.planning.place(self.tasks()["None"]["id"], nine, None)
            self.app.planning.place(self.tasks()["Old"]["id"], mine, None)
        self.sync()
        self.assertEqual((self.words("3"), self.words("2")), ("Sprint 9", "Sprint 1"))  # a sprint that does not exist there is not made there
        self.assertEqual(self.tasks()["Old"]["sprint_id"], mine)
        self.store.set("3", sprint=sprint("Sprint 9"))
        self.store.set("1", sprint=None)
        self.sync()
        self.assertEqual((self.tasks()["One"]["sprint_id"], self.tasks()["None"]["sprint_id"], self.problems()), (None, nine, []))
        self.store.set("3", sprint=sprint("Sprint 9", over=True))  # closing it there does not empty the sprint here
        self.sync()
        self.assertEqual(self.tasks()["None"]["sprint_id"], nine)

    def test_own_fields(self):
        design = self.call(self.lead, "GET", f"/api/projects/{self.project}")["design"]
        self.call(self.lead, "PUT", f"/api/projects/{self.project}/design", {**design, "fields": [{"name": "Customer", "kind": "text"}, {"name": "Cost", "kind": "number"}, {"name": "Risk", "kind": "choice", "choices": ["Low", "High"]}]})
        ids = {f["name"]: f["id"] for f in self.call(self.lead, "GET", f"/api/projects/{self.project}")["design"]["fields"]}
        fields = {"cf_1": {"here": ids["Customer"], "kind": "text"}, "cf_2": {"here": ids["Cost"], "kind": "number"}, "cf_3": {"here": ids["Risk"], "kind": "choice"}}
        for bad in ({"cf_1": {"here": "x", "kind": "text"}}, {"cf_1": {"here": ids["Cost"], "kind": "date"}}, {"a b": fields["cf_1"]}, {"cf_1": fields["cf_1"], "cf_9": fields["cf_1"]}, {"cf_1": "x"}):
            with self.subTest(bad), self.assertRaises(AppError):
                self.save(fields=bad)
        self.save(fields=fields)
        self.store.add("One", custom={"cf_1": "Acme", "cf_2": 5, "cf_3": "High"})
        self.store.add("Two", custom={"cf_3": "Unknown here"})
        self.sync()
        mine = lambda title: {n: self.tasks()[title]["fields"].get(i) for n, i in ids.items()}  # noqa: E731
        self.assertEqual(mine("One"), {"Customer": "Acme", "Cost": 5, "Risk": "High"})
        self.assertIn("Risk is not valid", self.problems()[0]["detail"])
        one = self.tasks()["One"]
        self.call(self.dev, "PUT", f"/api/tasks/{one['id']}", {**one, "fields": {ids["Cost"]: 7, ids["Customer"]: ""}})
        self.sync()
        self.assertEqual(self.store.items["1"]["custom"], {"cf_1": "", "cf_2": 7})
        self.store.items["1"]["custom"] = {"cf_1": "Beta", "cf_2": 7, "cf_3": "High"}
        self.store.set("1")
        self.sync()
        self.assertEqual(mine("One"), {"Customer": "Beta", "Cost": 7, "Risk": "High"})

    def test_a_sync_from_before_these_fields(self):
        self.store.add("Epic", type="Epic")
        self.store.add("One", parent="X-1", sprint=sprint("Sprint 7"))
        self.save(types={**TYPES, "Epic": "epic"}, owners={"parent": "off", "sprint": "off"})
        self.sync()
        self.assertIsNone(self.tasks()["One"]["parent_id"])
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:  # as the version before wrote it
            for r in db.execute("SELECT id,base FROM sync_items").fetchall():
                db.execute("UPDATE sync_items SET base=? WHERE id=?", (json.dumps({k: v for k, v in json.loads(r["base"]).items() if k not in ("parent", "sprint")}), r["id"]))
        self.save(types={**TYPES, "Epic": "epic"})
        self.sync()
        self.assertEqual((self.tasks()["One"]["parent_id"] == self.tasks()["Epic"]["id"], bool(self.tasks()["One"]["sprint_id"]), self.problems()), (True, True, []))

    def test_deleted_items_do_not_come_back(self):
        self.store.add("Mine")
        self.store.add("Theirs")
        self.sync()
        self.call(self.dev, "DELETE", f"/api/tasks/{self.tasks()['Mine']['id']}")
        del self.store.items["2"]
        self.edit("Theirs", points=2)
        self.sync(3)
        self.assertEqual((list(self.tasks()), list(self.store.items)), (["Theirs"], ["1"]))
        self.assertEqual({p["detail"] for p in self.problems()}, {"The ticket was deleted here.", "This item does not exist there any more."})

    def test_one_bad_item_does_not_stop_the_others(self):
        self.store.add("Odd", state="Unknown")
        self.store.add("Good")
        self.store.add("Other type", type="Epic")
        self.assertEqual({k: v for k, v in self.sync().items() if v}, {"new_here": 1, "errors": 1})
        self.assertIn("not matched", self.problems()[0]["detail"])
        self.store.set("1", state="Doing")
        self.sync()
        self.assertEqual((set(self.tasks()), self.problems()), ({"Odd", "Good"}, []))

    def test_it_never_does_more_than_its_owner(self):
        self.store.add("One")
        self.people.take(self.lead.id, "tech_lead", self.red)
        with self.assertRaises(Forbidden):
            self.save(self.dev)
        self.sync()
        self.assertEqual(self.tasks(), {})
        self.assertIn("may not use", self.call(self.dev, "GET", f"/api/projects/{self.project}/sync")["sync"]["error"])
        eve = self.person("Eve", ("tech_lead", self.blue))
        for method, path in (("GET", f"/api/projects/{self.project}/sync"), ("POST", f"/api/syncs/{self.id}/run"), ("DELETE", f"/api/syncs/{self.id}")):
            with self.assertRaises(NotFound):
                self.call(eve, method, path)

    def test_two_runs_at_the_same_time(self):
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("UPDATE syncs SET held=9999999999")
        self.assertEqual(self.sync(), {"skipped": True})

    def test_a_ticket_that_was_known_before_its_parent_follows_it(self):
        self.call(self.dev, "POST", f"/api/projects/{self.project}/tasks", {"title": "old"})
        self.sync(2)
        old = next(t for t in self.tasks().values() if t["title"] == "old")
        story = self.call(self.dev, "POST", f"/api/projects/{self.project}/tasks", {"title": "new story", "type": "story"})
        self.call(self.dev, "PUT", f"/api/tasks/{old['id']}", {**old, "fields": {}, "parent_id": story["id"]})
        self.sync(2)
        items = {i["title"]: i for i in self.store.items.values()}
        self.assertEqual(items["old"]["parent"], items["new story"]["key"])
        self.assertEqual(self.app.db.one("SELECT count(*) AS n FROM sync_items WHERE detail<>''")["n"], 0)

    def test_a_new_type_there_and_a_new_parent_here(self):
        for title, kind in (("story", "story"), ("one", "task")):
            self.call(self.dev, "POST", f"/api/projects/{self.project}/tasks", {"title": title, "type": kind})
        self.sync(2)
        tasks, items = {t["title"]: t for t in self.tasks().values()}, {i["title"]: n for n, i in self.store.items.items()}
        self.store.set(items["one"], type="Story")
        self.call(self.dev, "PUT", f"/api/tasks/{tasks['one']['id']}", {**tasks["one"], "fields": {}, "parent_id": tasks["story"]["id"]})
        self.sync(2)
        one = next(t for t in self.tasks().values() if t["title"] == "one")
        self.assertEqual((one["type"], one["parent_id"], self.store.items[items["one"]]["parent"], self.problems()), ("story", None, "", []))

    def test_random_edits_with_failures_end_the_same_on_both_sides(self):
        """Outages before, during and after each write. In the end nothing is missing, doubled or different."""
        for seed in range(6):
            rng = random.Random(seed)
            random.seed(seed)
            with self.subTest(seed=seed):
                self.setUp()
                made = 0
                for _ in range(25):
                    what = rng.randrange(9)
                    made += 1
                    if what == 0:
                        self.store.add(f"there {made}")
                    elif what == 1:
                        self.call(self.dev, "POST", f"/api/projects/{self.project}/tasks", {"title": f"here {made}"})
                    elif what == 2 and self.store.items:
                        self.store.set(rng.choice(list(self.store.items)), state=rng.choice(list(STATES)), description=f"text {made}")
                    elif what == 3 and self.tasks():
                        self.edit(rng.choice(list(self.tasks())), priority=rng.randint(1, 4), points=made)
                    elif what == 4:
                        self.store.broken = rng.randint(1, 3)
                    elif what == 5:
                        self.store.lose = 1
                    elif what == 7 and self.store.items:  # stories hold tasks, on both sides
                        number = rng.choice(list(self.store.items))
                        kind = self.store.items[number]["type"]
                        stories = [i["key"] for i in self.store.items.values() if i["type"] == "Story"]
                        if kind == "Task" and not any(i["parent"] == self.store.items[number]["key"] for i in self.store.items.values()):
                            self.store.set(number, **({"parent": rng.choice(stories)} if stories and rng.random() < .7 else {"type": "Story", "parent": ""}))
                    elif what == 8 and self.tasks():
                        tasks = self.tasks()
                        one, stories = rng.choice(list(tasks.values())), [t["id"] for t in tasks.values() if t["type"] == "story"]
                        if one["type"] == "task" and stories:
                            self.call(self.dev, "PUT", f"/api/tasks/{one['id']}", {**one, "fields": {}, "parent_id": rng.choice([*stories, None])})
                    else:
                        self.sync()
                for _ in range(12):
                    self.sync(3)
                self.assertEqual((self.store.broken, self.store.lose), (0, self.store.lose))
                for _ in range(5):  # a person settles what both sides changed, and what waited for that follows. A story that holds tasks has to stay a story
                    for row in self.app.db.rows("SELECT id,conflict FROM sync_items WHERE state='conflict'"):
                        with access.acting_as(self.dev):
                            self.app.syncs.settle(row["id"], {f: "there" if f in ("type", "parent") else rng.choice(("here", "there")) for f in json.loads(row["conflict"])})
                    self.sync(3)
                self.assertEqual(self.problems(), [])
                titles, keys = {t["id"]: t["title"] for t in self.tasks().values()}, {i["key"]: i["title"] for i in self.store.items.values()}
                here = {t["title"]: (t["state"], t["description"], t["priority"], t["points"], titles.get(t["parent_id"], "")) for t in self.tasks().values()}
                there = {i["title"]: (STATES[i["state"]], i["description"], i["priority"], i["points"], keys.get(i["parent"], "")) for i in self.store.items.values()}
                self.assertEqual((len(self.tasks()), len(there)), (len(self.store.items), len(self.store.items)))
                self.assertEqual(here, there)

    def test_webhooks_need_the_right_signature(self):
        self.assertFalse(self.app.syncs.rung(self.id, b"{}", {}))
        secret = self.call(self.lead, "POST", f"/api/syncs/{self.id}/hook")["secret"]
        good = "sha256=" + hmac.new(secret.encode(), b"{}", hashlib.sha256).hexdigest()
        self.assertEqual([self.app.syncs.rung(self.id, b, {"x-hub-signature": h}) for b, h in ((b"{}", good), (b"{ }", good), (b"{}", ""), (b"{}", "sha256=x"))], [True, False, False, False])
        self.assertFalse(self.app.syncs.rung("0" * 32, b"{}", {"x-hub-signature": good}))
        with access.acting_as(access.SYSTEM):
            self.assertEqual(self.app.db.one("SELECT count(*) AS n FROM jobs WHERE kind='sync'")["n"], 1)

    def test_settings_are_checked(self):
        for more in ({"states": {}}, {"types": {"Task": "x"}}, {"owners": {"title": "x"}}, {"project": 'A" OR 1=1'}, {"project": ""}):
            with self.subTest(more), self.assertRaises(AppError):
                self.save(**more)
        self.store.add("One")
        self.sync()
        with self.assertRaisesRegex(Conflict, "Remove this sync first"):
            self.save(project="OTHER")
        self.call(self.lead, "DELETE", f"/api/syncs/{self.id}")
        self.assertEqual(list(self.tasks()), ["One"])


class FakeJira:
    """Jira Cloud, API version 2, as far as the sync uses it."""
    WAYS = {"To Do": ["Doing"], "Doing": ["To Do", "Checking"], "Checking": ["Finished"], "Finished": []}

    def __init__(self):
        self.issues, self.clock, self.agile = {}, 0, True

    def add(self, summary, **fields):
        self.clock += 1
        number = str(10000 + len(self.issues))
        self.issues[number] = {"id": number, "key": f"PAY-{len(self.issues) + 1}", "comments": [], "fields": {"summary": summary, "description": None, "status": {"name": "To Do"}, "issuetype": {"name": "Task"}, "priority": {"name": "Medium"}, "assignee": None, "duedate": None, "labels": [], "updated": self.now(), **fields}}
        return number

    def now(self):
        self.clock += 1
        return f"2026-12-28T10:00:{self.clock % 60:02d}.{self.clock:03d}+0530"

    def __call__(self, r):
        url = urlsplit(r["path"])
        path, q = unquote(url.path).removeprefix("/rest/api/2"), {k: v[0] for k, v in parse_qs(url.query).items()}
        parts = path.strip("/").split("/")
        if path == "/field":
            return 200, [{"id": "summary", "name": "Summary", "schema": {"type": "string"}}, {"id": "customfield_20", "name": "Sprint", "custom": True, "schema": {"type": "array", "custom": "com.pyxis.greenhopper.jira:gh-sprint"}},
                         {"id": "customfield_30", "name": "Customer", "custom": True, "schema": {"type": "string"}}, {"id": "customfield_31", "name": "Risk", "custom": True, "schema": {"type": "option"}}]
        if path == "/rest/agile/1.0/board":
            assert q["projectKeyOrId"] == "PAY"
            return (200, {"values": [{"id": 1, "type": "kanban"}, {"id": 2, "type": "scrum"}]}) if self.agile else (403, {})
        if path == "/rest/agile/1.0/board/2/sprint":
            assert q["state"] == "active,future"
            return 200, {"values": [{"id": 41, "name": "Sprint 41"}, {"id": 42, "name": "Sprint 42"}], "isLast": True}
        if path == "/search/jql":
            assert q["jql"].startswith('project = "PAY"'), q["jql"]
            label = re.search(r'labels = "([^"]+)"', q["jql"])
            rows = [i for i in self.issues.values() if not label or label[1] in i["fields"]["labels"]]
            at = int(q.get("nextPageToken") or 0)
            more = at + 2 < len(rows)
            return 200, {"issues": rows[at:at + 2], "isLast": not more, **({"nextPageToken": str(at + 2)} if more else {})}
        if path == "/issue":
            f = r["json"]["fields"]
            assert f["project"] == {"key": "PAY"}
            number = self.add(f["summary"])
            self.set(number, f)
            return 201, {"id": number, "key": self.issues[number]["key"]}
        issue = self.issues.get(parts[1]) if parts[0] == "issue" else None
        if parts[0] == "attachment":
            return 200, b"file text"
        if parts[0] == "project":
            return 200, [{"name": "Task", "subtask": False, "statuses": [{"name": s} for s in STATES]}, {"name": "Sub-task", "subtask": True, "statuses": []}]
        if not issue:
            return 404, {}
        if len(parts) == 2 and r["method"] == "GET":
            return 200, {**issue, "fields": {"attachment": [{"id": "5", "filename": "log.txt", "size": 9}]}} if q.get("fields") == "attachment" else issue
        if len(parts) == 2:
            self.set(parts[1], r["json"]["fields"])
            if r["json"].get("update"):
                assert r["json"]["update"] == {"parent": [{"set": {"none": True}}]}
                issue["fields"]["parent"] = None
            return 204, b""
        if parts[2] == "transitions":
            if r["method"] == "GET":
                return 200, {"transitions": [{"id": str(i), "to": {"name": n}} for i, n in enumerate(self.WAYS[issue["fields"]["status"]["name"]])]}
            issue["fields"]["status"] = {"name": self.WAYS[issue["fields"]["status"]["name"]][int(r["json"]["transition"]["id"])]}
            issue["fields"]["updated"] = self.now()
            return 204, b""
        if parts[2] == "changelog":
            return 200, {"values": [{"created": "2026-12-01T10:00:00.000+0000", "items": [{"field": "status", "fromString": "To Do", "toString": "Doing"}, {"field": "summary", "fromString": "a", "toString": "b"}]}], "isLast": True}
        if r["method"] == "GET":
            return 200, {"comments": issue["comments"], "total": len(issue["comments"])}
        issue["comments"].append({"id": str(len(issue["comments"]) + 1), "body": r["json"]["body"], "created": self.now(), "author": {"displayName": "Bot"}})
        return 201, issue["comments"][-1]

    def set(self, number, fields):
        target = self.issues[number]["fields"]
        for k, v in fields.items():
            if k in ("project",):
                continue
            if k == "customfield_20" and v:
                assert isinstance(v, int)
                v = [{"id": v, "name": f"Sprint {v}", "state": "active"}]
            target[k] = {"displayName": "Someone", "accountId": v["accountId"]} if k == "assignee" and v else v
        target["updated"] = self.now()


class JiraTests(SyncCase):
    def setUp(self):
        super().setUp()
        self.jira = FakeJira()
        self.net = self.online(self.jira)
        self.save(points_field="customfield_1")

    def test_both_ways(self):
        for n in range(5):
            self.jira.add(f"Issue {n}", description="Line one\r\nLine two", priority={"name": "Highest"}, customfield_1=5.0)
        self.assertEqual(self.sync()["new_here"], 5)
        task = self.tasks()["Issue 0"]
        self.assertEqual((task["description"], task["priority"], task["points"], task["source_url"]), ("Line one\nLine two", 4, 5, "https://acme.atlassian.net/browse/PAY-1"))
        page = self.call(self.dev, "GET", f"/api/tasks/{task['id']}")
        self.assertEqual([f["name"] for f in page["files"]], ["log.txt"])
        self.edit("Issue 0", owner="Ben Cole", description="New", due="2027-01-09", points=8, type="bug")
        self.move("Issue 0", "s1")
        self.sync()
        f = self.jira.issues["10000"]["fields"]
        self.assertEqual((f["assignee"]["accountId"], f["description"], f["duedate"], f["customfield_1"], f["issuetype"]["name"], f["status"]["name"]), ("u-ben", "New", "2027-01-09", 8, "Bug", "Doing"))
        writes = sum(r["method"] != "GET" for r in self.net.requests)
        self.assertEqual(sum(self.sync().values()), 0)
        self.assertEqual(sum(r["method"] != "GET" for r in self.net.requests), writes)

    def test_new_tickets_and_comments(self):
        task = self.call(self.dev, "POST", f"/api/projects/{self.project}/tasks", {"title": "Made here"})["id"]
        self.call(self.dev, "POST", f"/api/tasks/{task}/comments", {"text": "Look"})
        self.sync()
        made = self.jira.issues["10000"]
        self.assertEqual((made["fields"]["summary"], made["fields"]["labels"], len(made["comments"])), ("Made here", ["astraforge-" + task], 1))
        self.sync()
        self.assertEqual((len(self.tasks()), len(self.jira.issues), len(made["comments"]), len(self.call(self.dev, "GET", f"/api/tasks/{task}")["comments"])), (1, 1, 1, 1))

    def test_a_move_that_jira_does_not_allow(self):
        self.jira.add("One")
        self.sync()
        self.move("One", "s3")
        self.sync()
        self.assertIn("Jira does not allow a move to Finished", self.problems()[0]["detail"])
        self.assertEqual(self.tasks()["One"]["state"], "s3")

    def test_look(self):
        self.assertEqual(self.call(self.lead, "POST", "/api/syncs/look", {"connection": self.connection, "project": "PAY"}), {"types": ["Task", "Sub-task"], "states": list(STATES), "fields": [{"id": "customfield_30", "name": "Customer", "kind": "text"}, {"id": "customfield_31", "name": "Risk", "kind": "choice"}]})

    def test_parents_sprints_and_own_fields(self):
        design = self.call(self.lead, "GET", f"/api/projects/{self.project}")["design"]
        self.call(self.lead, "PUT", f"/api/projects/{self.project}/design", {**design, "fields": [{"name": "Risk", "kind": "choice", "choices": ["Low", "High"]}]})
        risk = self.call(self.lead, "GET", f"/api/projects/{self.project}")["design"]["fields"][0]["id"]
        self.save(types={**TYPES, "Epic": "epic"}, fields={"customfield_31": {"here": risk, "kind": "choice"}})
        old, now = {"id": 40, "name": "Sprint 40", "state": "closed"}, {"id": 41, "name": "Sprint 41", "state": "active", "startDate": "2026-12-21T00:00:00.000Z", "endDate": "2027-01-04T00:00:00.000Z"}
        self.jira.add("Child", parent={"id": "10001", "key": "PAY-2"}, customfield_20=[old, now], customfield_31={"value": "High", "id": "5"})
        self.jira.add("Epic", issuetype={"name": "Epic"}, customfield_20=[old])
        self.sync()
        t, page = self.tasks(), self.call(self.dev, "GET", f"/api/projects/{self.project}")
        self.assertEqual((t["Child"]["parent_id"], t["Child"]["fields"][risk], [(s["id"], s["name"], s["ends"]) for s in page["sprints"]], t["Epic"]["sprint_id"]), (t["Epic"]["id"], "High", [(t["Child"]["sprint_id"], "Sprint 41", "2027-01-04")], None))
        second = self.call(self.lead, "POST", f"/api/projects/{self.project}/sprints", {"name": "Sprint 42"})["id"]
        self.call(self.dev, "PUT", f"/api/tasks/{t['Child']['id']}", {**t["Child"], "fields": {risk: "Low"}, "parent_id": None})
        with access.acting_as(self.lead):
            self.app.planning.place(t["Child"]["id"], second, None)
        self.sync()
        f = self.jira.issues["10000"]["fields"]
        self.assertEqual((f["parent"], f["customfield_20"][0]["id"], f["customfield_31"]), (None, 42, {"value": "Low"}))
        self.assertEqual(sum(self.sync().values()), 0)

    def test_a_key_without_the_right_to_read_sprints(self):
        self.jira.agile = False
        self.call(self.lead, "POST", f"/api/projects/{self.project}/sprints", {"name": "Mine"})
        task = self.call(self.dev, "POST", f"/api/projects/{self.project}/tasks", {"title": "One"})["id"]
        with access.acting_as(self.lead):
            self.app.planning.place(task, self.call(self.lead, "GET", f"/api/projects/{self.project}")["sprints"][0]["id"], None)
        self.assertEqual((self.sync()["new_there"], self.problems()), (1, []))


class FakeBoards:
    """Azure Boards, API version 7.1, as far as the sync uses it."""

    def __init__(self):
        self.items, self.clock, self.file = {}, 0, "0a1b2c3d-0000-1111-2222-333344445555"

    def add(self, title, **fields):
        number = len(self.items) + 1
        self.clock += 1
        self.items[number] = {"id": number, "rev": 1, "comments": [], "fields": {"System.Title": title, "System.State": "To Do", "System.WorkItemType": "Task", "System.ChangedDate": f"2026-12-28T10:00:00.{self.clock:07d}Z", **fields}}
        return number

    def __call__(self, r):
        url = urlsplit(r["path"])
        path, q = unquote(url.path), {k: v[0] for k, v in parse_qs(url.query).items()}
        assert path.startswith("/acme/PAY/_apis/wit/") and "api-version" in q, r["path"]
        path = path.removeprefix("/acme/PAY/_apis/wit/")
        if path == "wiql":
            tag = re.search(r"CONTAINS '([^']+)'", r["json"]["query"])
            assert q["timePrecision"] == "true"
            return 200, {"workItems": [{"id": n} for n, i in self.items.items() if not tag or tag[1] in i["fields"].get("System.Tags", "")]}
        if path == "workitems" and r["method"] == "GET":
            return 200, {"value": [self.items.get(int(i)) for i in q["ids"].split(",")]}
        if path == "workitemtypes":
            return 200, {"value": [{"name": "Task", "states": [{"name": "To Do"}]}, {"name": "Old", "isDisabled": True}]}
        if path == "classificationnodes/iterations":
            return 200, {"name": "PAY", "children": [{"name": "Sprint 1", "attributes": {"startDate": "2020-01-01T00:00:00Z", "finishDate": "2020-01-14T00:00:00Z"}}, {"name": "Release 2", "children": [{"name": "Sprint 2", "attributes": {"startDate": "2026-12-21T00:00:00Z", "finishDate": "2099-01-04T00:00:00Z"}}]}]}
        if path == "fields":
            return 200, {"value": [{"referenceName": "Custom.Customer", "name": "Customer", "type": "string"}, {"referenceName": "System.Title", "name": "Title", "type": "string"}, {"referenceName": "Custom.Html", "name": "Html", "type": "html"}]}
        if path == "attachments/" + self.file:
            return 200, b"picture text"
        parts = path.split("/")
        if parts[1].startswith("$"):
            assert r["headers"]["Content-Type"] == "application/json-patch+json"
            number = self.add("", **{"System.WorkItemType": parts[1][1:]})
            self.patch(number, [p for p in r["json"] if p["path"] != "/fields/System.State"])
            return 200, self.items[number]
        item = self.items.get(int(parts[1]))
        if not item:
            return 404, {}
        if len(parts) == 2:
            if r["method"] == "PATCH":
                test, *rest = r["json"]
                if test != {"op": "test", "path": "/rev", "value": item["rev"]}:
                    return 412, {}
                self.patch(item["id"], rest)
            return 200, item
        if parts[2] == "updates":
            return 200, {"value": [{"fields": {"System.State": {"oldValue": "To Do", "newValue": "Doing"}, "System.ChangedDate": {"newValue": "2026-12-01T00:00:00Z"}}}]}
        if r["method"] == "POST":
            item["comments"].append({"id": len(item["comments"]) + 1, "text": r["json"]["text"], "createdDate": "2026-12-28T10:00:00Z", "createdBy": {"displayName": "Bot"}})
            return 200, item["comments"][-1]
        return 200, {"comments": item["comments"]}

    def patch(self, number, changes):
        item = self.items[number]
        for p in changes:
            if p["path"].startswith("/relations/"):
                links = item.setdefault("relations", [])
                if p["op"] == "remove":
                    links.pop(int(p["path"].rsplit("/", 1)[1]))
                else:
                    assert not [r for r in links if r["rel"] == p["value"]["rel"]], "Azure allows one parent"
                    links.append(p["value"])
                above = [r["url"].rsplit("/", 1)[1] for r in links if r["rel"].endswith("Hierarchy-Reverse")]
                item["fields"].pop("System.Parent", None)
                item["fields"].update({"System.Parent": int(above[0])} if above else {})
                continue
            name = p["path"].removeprefix("/fields/")
            if p["op"] == "remove":
                del item["fields"][name]
                continue
            item["fields"][name] = {"displayName": "Someone", "uniqueName": p["value"]} if name == "System.AssignedTo" and p["value"] else p["value"]
        self.clock += 1
        item["rev"] += 1
        item["fields"]["System.ChangedDate"] = f"2026-12-28T10:00:00.{self.clock:07d}Z"


class AzureTests(SyncCase):
    connector, fields = "azure-devops", {"organization": "acme", "token": "t"}

    def setUp(self):
        super().setUp()
        self.boards = FakeBoards()
        self.net = self.online(self.boards)
        self.save(people={"Ben Cole": "ben@example.com"})

    def test_both_ways(self):
        self.boards.add("From Azure", **{"System.Description": "<div>One &lt;b&gt;</div><div><br></div><ul><li>two</li></ul>", "Microsoft.VSTS.Common.Priority": 1, "Microsoft.VSTS.Scheduling.StoryPoints": 3.0})
        self.call(self.dev, "POST", f"/api/projects/{self.project}/tasks", {"title": "Made here", "description": "a <b>\n\n  c & d", "stage": 1})
        self.assertEqual((self.sync()["new_here"], len(self.boards.items)), (1, 2))
        first = self.tasks()["From Azure"]
        self.assertEqual((first["description"], first["priority"], first["points"]), ("One <b>\n\n- two", 4, 3))
        self.assertEqual((self.boards.items[2]["fields"]["System.State"], self.tasks()["Made here"]["description"]), ("Doing", "a <b>\n\n  c & d"))
        self.assertEqual(sum(self.sync().values()), 0)
        self.edit("From Azure", owner="Ben Cole", priority=2)
        self.move("From Azure", "s1")
        self.sync()
        f = self.boards.items[1]["fields"]
        self.assertEqual((f["System.AssignedTo"]["uniqueName"], f["Microsoft.VSTS.Common.Priority"], f["System.State"]), ("ben@example.com", 3, "Doing"))
        self.assertEqual(sum(self.sync().values()), 0)

    def test_parents_sprints_files_and_own_fields(self):
        design = self.call(self.lead, "GET", f"/api/projects/{self.project}")["design"]
        self.call(self.lead, "PUT", f"/api/projects/{self.project}/design", {**design, "fields": [{"name": "Customer", "kind": "text"}]})
        own = self.call(self.lead, "GET", f"/api/projects/{self.project}")["design"]["fields"][0]["id"]
        self.save(people={}, types={**TYPES, "Epic": "epic"}, fields={"Custom.Customer": {"here": own, "kind": "text"}})
        up = lambda n: {"rel": "System.LinkTypes.Hierarchy-Reverse", "url": f"https://dev.azure.com/acme/_apis/wit/workItems/{n}"}  # noqa: E731
        child = self.boards.add("Child", **{"System.Parent": 2, "System.IterationPath": "PAY\\Release 2\\Sprint 2", "Custom.Customer": "Acme"})
        self.boards.items[child]["relations"] = [{"rel": "AttachedFile", "url": f"https://dev.azure.com/acme/x/_apis/wit/attachments/{self.boards.file}", "attributes": {"name": "notes.txt", "resourceSize": 12}}, up(2)]
        self.boards.add("Epic", **{"System.WorkItemType": "Epic", "System.IterationPath": "PAY\\Sprint 1"})
        self.boards.add("Second epic", **{"System.WorkItemType": "Epic", "System.IterationPath": "PAY"})
        self.sync()
        t = self.tasks()
        self.assertEqual((t["Child"]["parent_id"], t["Child"]["fields"][own], t["Epic"]["sprint_id"]), (t["Epic"]["id"], "Acme", None))
        self.assertEqual([(s["id"], s["name"], s["ends"]) for s in self.call(self.dev, "GET", f"/api/projects/{self.project}")["sprints"]], [(t["Child"]["sprint_id"], "Release 2\\Sprint 2", "2099-01-04")])
        self.assertEqual([f["name"] for f in self.call(self.dev, "GET", f"/api/tasks/{t['Child']['id']}")["files"]], ["notes.txt"])
        self.call(self.dev, "PUT", f"/api/tasks/{t['Child']['id']}", {**t["Child"], "fields": {own: "Beta"}, "parent_id": t["Second epic"]["id"]})
        with access.acting_as(self.lead):
            self.app.planning.place(t["Child"]["id"], None, None)
        self.sync()
        f = self.boards.items[child]["fields"]
        self.assertEqual((f["System.Parent"], f["System.IterationPath"], f["Custom.Customer"], len(self.boards.items[child]["relations"])), (3, "PAY", "Beta", 2))
        self.assertEqual(sum(self.sync().values()), 0)
        self.assertEqual(self.call(self.lead, "POST", "/api/syncs/look", {"connection": self.connection, "project": "PAY"})["fields"], [{"id": "Custom.Customer", "name": "Customer", "kind": "text"}])

    def test_someone_was_faster(self):
        self.boards.add("One")
        self.sync()
        self.edit("One", priority=4)
        real = trackers.AzureBoards.update

        def late(tracker, item, values, version):
            self.boards.patch(1, [{"op": "add", "path": "/fields/System.Title", "value": "Quick"}])
            real(tracker, item, values, version)
        with patch.object(trackers.AzureBoards, "update", late):
            self.sync()
        self.assertEqual(self.problems()[0]["state"], "error")
        self.sync()
        self.assertEqual((self.boards.items[1]["fields"]["Microsoft.VSTS.Common.Priority"], list(self.tasks()), self.problems()), (1, ["Quick"], []))

    def test_text_survives_the_way_there_and_back(self):
        for text in ("", "a", "a\nb", "a\n\n\nb", "  x <y> & 'z' \"q\"", "- one\n- two"):
            self.assertEqual(trackers.from_html(trackers.to_html(text)), text)
        self.assertEqual(trackers.from_html("<script>bad()</script><p>ok</p>"), "ok")

    def test_webhooks_with_a_header(self):
        secret = self.call(self.lead, "POST", f"/api/syncs/{self.id}/hook")["secret"]
        self.assertEqual([self.app.syncs.rung(self.id, b"", {"x-astraforge-secret": s}) for s in (secret, "x", "")], [True, False, False])


@unittest.skipUnless(find_spec("jwt"), "needs the server packages")
class SignInTests(PeopleCase):
    def setUp(self):
        super().setUp()
        self.lead, self.dev = self.person("Asha", ("tech_lead", self.red)), self.person("Ben", ("developer", self.red))
        self.clock, self.asked = 3600, []
        self.net = self.online(self.reply)

    def reply(self, r):
        if r["path"] in ("/oauth/token", "/api/oauth.v2.access"):
            form = r["json"] or {k: v[0] for k, v in parse_qs(r["raw"].decode()).items()}
            self.asked.append(form)
            return 200, {"ok": True, "access_token": f"access-{len(self.asked)}", "refresh_token": f"refresh-{len(self.asked)}", "expires_in": self.clock}
        if r["path"] == "/oauth/token/accessible-resources":
            return 200, [{"id": "cloud-1", "url": "https://acme.atlassian.net", "name": "acme"}]
        return 200, {"issues": [], "accountId": "1", "ok": True, "channels": []}

    def sign_in(self, service="jira", who=None, **more):
        address = self.call(who or self.lead, "POST", "/api/connections/sign-in", {"service": service, "client_id": "c1", "client_secret": "s3cret", **more})["url"]
        query = {k: v[0] for k, v in parse_qs(urlsplit(address).query).items()}
        return query, lambda person=None, **q: self.call(person or who or self.lead, "POST", "/api/connections/sign-in/finish", {"state": query["state"], "code": "abc", **q})["id"]

    def test_the_whole_way(self):
        query, finish = self.sign_in()
        self.assertEqual((query["code_challenge_method"], query["response_type"], "offline_access" in query["scope"]), ("S256", "code", True))
        self.assertNotIn("s3cret", json.dumps(query))
        with self.assertRaises(AppError):
            finish(self.person("Other", ("tech_lead", self.red)))
        with self.assertRaises(AppError):
            self.sign_in()[1](state="wrong")
        connection = finish()
        import base64
        self.assertEqual(base64.urlsafe_b64encode(hashlib.sha256(self.asked[0]["code_verifier"].encode()).digest()).rstrip(b"=").decode(), query["code_challenge"])
        with self.assertRaises(AppError):
            finish()
        self.call(self.dev, "POST", f"/api/connections/{connection}/read", {"operation": "issues", "params": {"jql": "x"}})
        self.assertEqual((self.net.requests[-1]["path"].split("?")[0], self.net.requests[-1]["headers"]["Authorization"]), ("/ex/jira/cloud-1/rest/api/3/search/jql", "Bearer access-1"))

    def test_tokens_refresh_once_under_load(self):
        from concurrent.futures import ThreadPoolExecutor
        self.clock = 30  # it runs out at once
        connection = self.sign_in()[1]()
        self.clock = 3600

        def use(_):
            with access.acting_as(self.dev):
                return self.app.connectors.token(self.app.connectors.get(connection))
        with ThreadPoolExecutor(3 if self.app.db.shared else 8) as pool:
            self.assertEqual(set(pool.map(use, range(24))), {"access-2"})
        self.assertEqual([f["grant_type"] for f in self.asked], ["authorization_code", "refresh_token"])
        self.assertEqual(self.asked[1]["refresh_token"], "refresh-1")

    def test_a_removed_persons_connection_stops(self):
        connection = self.sign_in("slack")[1]()
        read = lambda: self.call(self.dev, "POST", f"/api/connections/{connection}/read", {"operation": "channels"})  # noqa: E731
        read()
        with access.acting_as(access.LOCAL_PERSON):
            self.people.set_status(self.lead.id, "disabled")
        with self.assertRaisesRegex(AppError, "Asha signed in"):
            read()
        second = self.person("Cara", ("tech_lead", self.red))
        self.assertEqual(self.sign_in("slack", second, connection=connection)[1](), connection)
        read()

    def test_a_github_app_belongs_to_the_team(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()).decode()
        if not self.app.db.shared:
            with self.assertRaisesRegex(AppError, "server edition"):
                self.call(self.lead, "POST", "/api/connections/github-app", {"app_id": "5", "key": key})
            return
        made = []

        def reply(r):
            if r["path"] == "/app/installations":
                return 200, [{"id": 76, "account": {"login": "other"}}, {"id": 77, "account": {"login": "acme"}}]
            if r["path"] == "/app/installations/77/access_tokens":
                made.append(r)
                return 201, {"token": "ghs_1"}
            return 200, {"default_branch": "main"} if r["path"] == "/repos/acme/shop" else [{"name": "main"}]
        self.reply = reply
        self.net = self.online(lambda r: reply(r))
        with self.assertRaisesRegex(AppError, "other, acme"):  # it does not guess
            self.call(self.lead, "POST", "/api/connections/github-app", {"app_id": "5", "key": key})
        connection = self.call(self.lead, "POST", "/api/connections/github-app", {"app_id": "5", "key": key, "account": "Acme"})["id"]
        with access.acting_as(access.LOCAL_PERSON):
            self.people.set_status(self.lead.id, "disabled")
        for _ in range(3):
            self.call(self.dev, "POST", "/api/code/branches", {"connection": connection, "repo": "acme/shop"})
        self.assertEqual((len(made), self.net.requests[-1]["headers"]["Authorization"]), (1, "Bearer ghs_1"))
        with self.assertRaises(AppError):
            self.call(self.person("Dan", ("tech_lead", self.red)), "POST", "/api/connections/github-app", {"app_id": "5", "key": "no key"})


class ServiceNowTests(PeopleCase):
    def test_a_release_waits_for_the_approval_there(self):
        lead, dev = self.person("Asha", ("tech_lead", self.red)), self.person("Ben", ("developer", self.red))
        change = {"sys_id": "s1", "number": "CHG0030001", "state": "-4", "approval": "requested", "short_description": "Release"}

        def reply(r):
            if r["method"] == "POST":
                self.assertEqual(r["json"]["short_description"], "Release 1.0 to Live")
                return 201, {"result": change}
            return 200, {"result": [change] if "CHG0030001" in r["path"] else []}
        net = self.online(reply)
        connection = self.call(lead, "POST", "/api/connections", {"connector": "servicenow", "fields": {"instance": "dev1", "user": "u", "password": "p"}})["id"]
        place = self.call(lead, "POST", "/api/environments", {"name": "Live", "repo": "o/r", "needs_change": True})["id"]
        made = self.call(dev, "POST", "/api/releases", {"environment": place, "version": "1.0", "commit": "a" * 40})
        self.assertEqual(made["problems"], ["This environment needs a change request in ServiceNow."])
        ticket = self.call(lead, "POST", f"/api/releases/{made['id']}/outside/prepare", {"connection": connection})
        self.assertFalse([r for r in net.requests if r["method"] == "POST"])
        self.call(lead, "POST", f"/api/approvals/{ticket['id']}/confirm")
        with self.assertRaisesRegex(Conflict, "CHG0030001 is not approved"):
            self.call(lead, "POST", f"/api/releases/{made['id']}/start")
        change["approval"] = "approved"
        self.assertEqual(self.call(lead, "POST", f"/api/releases/{made['id']}/start"), {"state": "running"})
        self.assertEqual(self.call(dev, "GET", "/api/releases")["releases"][0]["outside"][0]["number"], "CHG0030001")
        second = self.call(dev, "POST", "/api/releases", {"environment": place, "version": "1.1", "commit": "b" * 40, "emergency": True, "reason": "It is down now"})["id"]
        for number in ("CHG1", "X", "INC0010001"):
            with self.assertRaises(AppError):
                self.call(dev, "POST", f"/api/releases/{second}/outside", {"connection": connection, "number": number})

    def test_an_emergency_and_a_failed_release_open_an_incident(self):
        lead, dev = self.person("Asha", ("tech_lead", self.red)), self.person("Ben", ("developer", self.red))
        there, sent = {}, []

        def reply(r):
            if r["method"] == "POST":
                sent.append((r["path"].split("?")[0], r["json"]))
                there[f"INC001000{len(sent)}"] = made = {"sys_id": f"s{len(sent)}", "number": f"INC001000{len(sent)}", "state": "1", "approval": "not requested", "short_description": r["json"]["short_description"]}
                return 201, {"result": made}
            return 200, {"result": [i for n, i in there.items() if n in r["path"]]}
        self.online(reply)
        connection = self.call(lead, "POST", "/api/connections", {"connector": "servicenow", "fields": {"instance": "dev1", "user": "u", "password": "p"}})["id"]
        place = self.call(lead, "POST", "/api/environments", {"name": "Test", "repo": "o/r"})["id"]
        ask = lambda **more: self.call(dev, "POST", "/api/releases", {"environment": place, "version": "1.0", "commit": "a" * 40, **more})["id"]  # noqa: E731

        def incident(release):
            ticket = self.call(lead, "POST", f"/api/releases/{release}/outside/prepare", {"connection": connection, "kind": "incident"})
            self.call(lead, "POST", f"/api/approvals/{ticket['id']}/confirm")
        normal, fast = ask(), ask(emergency=True, reason="Nobody can pay")
        with self.assertRaisesRegex(AppError, "emergency or to a failed"):
            incident(normal)
        incident(fast)
        self.assertEqual(sent[0], ("/api/now/table/incident", {"short_description": "Emergency release 1.0 to Test", "description": "Repository o/r\nCommit " + "a" * 40 + "\nNobody can pay", "urgency": "1", "correlation_id": fast}))
        with self.assertRaisesRegex(Conflict, "already"):
            incident(fast)
        for step, body in (("start", {}), ("finish", {"result": "failed"})):
            self.call(lead, "POST", f"/api/releases/{normal}/{step}", body)
        incident(normal)  # also after the end
        self.assertEqual((sent[1][1]["short_description"], sent[1][1]["urgency"]), ("Release 1.0 to Test failed", "2"))
        there["INC0010002"]["state"] = "6"
        self.assertEqual(self.call(dev, "POST", f"/api/releases/{normal}/outside", {"connection": connection, "number": "INC0010002"})["approval"], "resolved")
        with self.assertRaisesRegex(Conflict, "only an incident"):
            self.call(dev, "POST", f"/api/releases/{normal}/outside", {"connection": connection, "number": "CHG0010002"})
        shown = {r["id"]: r["outside"] for r in self.call(dev, "GET", "/api/releases")["releases"]}
        self.assertEqual([(o["number"], o["approval"]) for o in shown[normal] + shown[fast]], [("INC0010002", "resolved"), ("INC0010001", "new")])


del PeopleCase
