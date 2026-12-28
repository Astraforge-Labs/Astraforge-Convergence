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
        self.items[number] = {"id": number, "key": f"X-{number}", "url": f"https://t.example.com/X-{number}", "title": title, "description": "", "state": "To Do", "type": "Task", "priority": 2, "owner": "", "owner_id": "", "due": None, "points": 0, "mark": mark, "updated": self.tick(), **more}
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
        number = self.store.add(mark=mark, **values)
        self._lost()
        return number

    def update(self, item, values, version):
        self.store.fail()
        if self.store.items[item]["version"] != version:
            raise ServiceError("Someone was faster", 409)
        self.store.set(item, **values)
        self._lost()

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

    def look(self):
        return {"types": list(TYPES), "states": list(STATES)}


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

    def test_random_edits_with_failures_end_the_same_on_both_sides(self):
        """Outages before, during and after each write. In the end nothing is missing, doubled or different."""
        for seed in range(6):
            rng = random.Random(seed)
            random.seed(seed)
            with self.subTest(seed=seed):
                self.setUp()
                made = 0
                for _ in range(25):
                    what = rng.randrange(7)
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
                    else:
                        self.sync()
                for _ in range(12):
                    self.sync(3)
                self.assertEqual((self.store.broken, self.store.lose), (0, self.store.lose))
                here = {t["title"]: (t["state"], t["description"], t["priority"], t["points"]) for t in self.tasks().values()}
                there = {i["title"]: (STATES[i["state"]], i["description"], i["priority"], i["points"]) for i in self.store.items.values()}
                self.assertEqual((len(self.tasks()), len(there)), (len(self.store.items), len(self.store.items)))
                self.assertEqual({k: v for k, v in here.items() if k not in {p["title"] for p in self.problems()}}, {k: v for k, v in there.items() if k not in {p["title"] for p in self.problems()}})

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
        self.issues, self.clock = {}, 0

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
        self.assertEqual(self.call(self.lead, "POST", "/api/syncs/look", {"connection": self.connection, "project": "PAY"}), {"types": ["Task"], "states": list(STATES)})


class FakeBoards:
    """Azure Boards, API version 7.1, as far as the sync uses it."""

    def __init__(self):
        self.items, self.clock = {}, 0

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
                return 200, [{"id": 77, "account": {"login": "acme"}}]
            if r["path"] == "/app/installations/77/access_tokens":
                made.append(r)
                return 201, {"token": "ghs_1"}
            return 200, {"default_branch": "main"} if r["path"] == "/repos/acme/shop" else [{"name": "main"}]
        self.reply = reply
        self.net = self.online(lambda r: reply(r))
        connection = self.call(self.lead, "POST", "/api/connections/github-app", {"app_id": "5", "key": key})["id"]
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


del PeopleCase
