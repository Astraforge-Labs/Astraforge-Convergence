# SPDX-License-Identifier: AGPL-3.0-only
from concurrent.futures import ThreadPoolExecutor

from astraforge import access
from astraforge.board import START
from astraforge.errors import AppError, Conflict, NotFound
from tests.support import AppCase


class BoardTests(AppCase):
    def setUp(self):
        super().setUp()
        self.work = self.app.projects
        self.project = self.work.create({"name": "P"})["id"]

    def add(self, title="T", **more):
        return self.work.add_task(self.project, {"title": title, **more})["id"]

    def task(self, task):
        return next(t for t in self.work.get(self.project)["tasks"] if t["id"] == task)

    def design(self, **more):
        now = self.work.get(self.project)["design"]
        return self.work.set_design(self.project, {**now, **more})

    def states(self, *rows):
        return [{"id": i, "name": n, "category": c, "limit": limit} for i, n, c, limit in rows]

    def move(self, task, **more):
        return self.work.move_task(task, more.get("stage"), more.get("before"), more.get("state"))

    def test_old_projects_keep_every_ticket_in_its_place(self):
        tasks = [self.add(str(i), stage=i % 4) for i in range(12)]
        with self.app.db.write() as db:  # as version 0.1 stored them
            db.execute("UPDATE tasks SET state='',type='task',fields='{}'")
        before = [(t["id"], t["stage"], t["title"]) for t in self.work.get(self.project)["tasks"]]
        self.assertEqual(
            [START["states"][t["stage"]]["id"] for t in self.work.get(self.project)["tasks"]],
            [t["state"] for t in self.work.get(self.project)["tasks"]],
        )
        self.design(
            states=self.states(
                ("s0", "New", 0, None),
                ("ready", "Ready", 0, None),
                ("s1", "Doing", 1, None),
                ("s2", "Checking", 2, None),
                ("s3", "Closed", 3, None),
            )
        )
        after = self.work.get(self.project)
        self.assertEqual([(t["id"], t["stage"], t["title"]) for t in after["tasks"]], before)
        self.assertEqual({t["state"] for t in after["tasks"]}, {"s0", "s1", "s2", "s3"})
        self.assertEqual(len(tasks), len(after["tasks"]))

    def test_a_removed_state_leaves_no_ticket_behind(self):
        task = self.add(stage=2)
        self.design(states=self.states(("s0", "New", 0, None), ("s1", "Doing", 1, None), ("s3", "Done", 3, None)))
        self.assertEqual((self.task(task)["state"], self.task(task)["stage"]), ("s1", 1))

    def test_reports_do_not_change_when_a_state_is_edited(self):
        task = self.add()
        for stage in (1, 2, 3):
            self.move(task, stage=stage)
        read = lambda: self.app.db.rows(
            "SELECT from_category,to_category,from_state,to_state FROM task_moves ORDER BY time"
        )
        before = read()
        self.assertEqual([(r["from_category"], r["to_category"]) for r in before], [(None, 0), (0, 1), (1, 2), (2, 3)])
        self.design(
            states=self.states(("s0", "A", 0, None), ("s1", "B", 1, None), ("s2", "C", 3, None), ("s3", "D", 3, None))
        )
        self.assertEqual(read(), before)
        self.assertEqual(self.task(task)["stage"], 3)

    def test_an_older_version_may_move_tickets_too(self):
        task = self.add(stage=1)
        with self.app.db.write() as db:
            db.execute("UPDATE tasks SET stage=3 WHERE id=?", (task,))  # it does not know the column with the state
        self.assertEqual(self.task(task)["state"], "s3")

    def test_parents_stand_on_a_higher_level(self):
        self.design(types=["epic", "feature", "story", "task", "bug"])
        epic = self.add("E", type="epic")
        feature = self.add("F", type="feature", parent_id=epic)
        story = self.add("S", type="story", parent_id=feature)
        self.add("Direct", type="bug", parent_id=epic)
        for kind, parent in (("epic", feature), ("feature", feature), ("feature", story), ("story", "missing")):
            with self.subTest(kind), self.assertRaises(AppError):
                self.add(type=kind, parent_id=parent)
        now = self.task(feature)
        with self.assertRaisesRegex(AppError, "below"):
            self.work.update_task(feature, {**now, "type": "story"})
        other = self.work.create({"name": "Q"})["id"]
        with self.assertRaises(AppError):
            self.work.add_task(other, {"title": "x", "parent_id": epic})
        self.work.delete_task(feature)
        self.assertEqual(self.task(story)["parent_id"], epic)
        self.design(types=["task"])
        self.work.update_task(epic, self.task(epic))  # what exists may stay as it is
        with self.assertRaises(AppError):
            self.add(type="epic")

    def test_allowed_moves(self):
        self.design(moves={"s0": ["s1"], "s1": ["s0", "s2"], "s2": ["s3"]})
        task = self.add()
        for state in ("s2", "s3"):
            with self.assertRaisesRegex(Conflict, "does not allow a move from Backlog"):
                self.move(task, state=state)
        self.move(task, state="s1")
        self.move(task, state="s1", before=None)  # sorting inside a column is always possible
        with self.assertRaises(AppError):
            self.move(task, state="gone")

    def test_required_fields(self):
        design = self.design(
            fields=[{"name": "Risk", "kind": "choice", "choices": ["Low", "High"]}], required={"s1": ["owner", "f1"]}
        )
        self.assertEqual(design["fields"][0]["id"], "f1")
        task = self.add()
        with self.assertRaisesRegex(AppError, "In progress needs: Owner, Risk"):
            self.move(task, state="s1")
        self.work.update_task(task, {**self.task(task), "owner": "Asha", "fields": {"f1": "High"}})
        self.move(task, state="s1")
        with self.assertRaisesRegex(AppError, "needs: Risk"):
            self.work.update_task(task, {**self.task(task), "fields": {"f1": ""}})
        with self.assertRaises(AppError):
            self.add(stage=1)

    def test_own_fields_check_their_values(self):
        self.design(
            fields=[
                {"id": "n", "name": "N", "kind": "number"},
                {"id": "d", "name": "D", "kind": "date"},
                {"id": "c", "name": "C", "kind": "choice", "choices": ["a"]},
                {"id": "b", "name": "B", "kind": "checkbox"},
                {"id": "t", "name": "T", "kind": "text"},
            ]
        )
        task = self.add(fields={"n": "3", "d": "2026-12-28", "c": "a", "b": "true", "t": "x", "unknown": 1})
        self.assertEqual(self.task(task)["fields"], {"n": 3, "d": "2026-12-28", "c": "a", "b": True, "t": "x"})
        for wrong in ({"n": "x"}, {"n": "nan"}, {"n": "inf"}, {"d": "tomorrow"}, {"c": "z"}):
            with self.subTest(wrong), self.assertRaises(AppError):
                self.add(fields=wrong)

    def test_a_limit_holds_also_at_the_same_moment(self):
        self.design(
            states=self.states(
                ("s0", "New", 0, None), ("s1", "Doing", 1, 3), ("s2", "Other", 1, None), ("s3", "Done", 3, None)
            )
        )
        tasks = [self.add(str(n)) for n in range(10)]

        def go(task):
            with access.acting_as(access.LOCAL_PERSON):
                try:
                    return bool(self.move(task, state="s1"))
                except Conflict:
                    return False

        with ThreadPoolExecutor(5) as pool:
            self.assertEqual(sum(pool.map(go, tasks)), 3)
        inside = [t["id"] for t in self.work.get(self.project)["tasks"] if t["state"] == "s1"]
        self.move(inside[0], state="s1", before=inside[2])  # sorting inside a full column is fine
        self.move(next(t for t in tasks if t not in inside), state="s2")

    def test_wrong_designs(self):
        good = START["states"]
        for more in (
            {"states": []},
            {"states": good[:3]},
            {"states": good[1:]},
            {"states": good[::-1]},
            {"states": [*good[:1], {**good[1], "name": "backlog"}, *good[2:]]},
            {"states": [{**good[0], "limit": "x"}, *good[1:]]},
            {"states": [{**good[0], "category": 7}, *good[1:]]},
            {"fields": [{"name": "A", "kind": "x"}]},
            {"fields": [{"name": "A", "kind": "choice"}]},
            {"fields": [{"name": "A", "kind": "text"}, {"name": "a", "kind": "date"}]},
            {"types": ["x"]},
        ):
            with self.subTest(more):
                if more == {"states": []}:
                    self.design(**more)  # nothing given keeps what is there
                    continue
                with self.assertRaises(AppError):
                    self.design(**more)
        with self.assertRaisesRegex(Conflict, "in the meantime"):
            self.design(version=99)

    def test_views(self):
        mine = self.work.save_view(self.project, {"name": "Mine", "settings": {"filter": "x"}})["id"]
        shared = self.work.save_view(self.project, {"name": "Team", "shared": True, "settings": {"lanes": "owner"}})[
            "id"
        ]
        with access.acting_as(access.Actor("p2", "Other", {access.PERSONAL_TEAM: frozenset({"work.read"})})):
            self.assertEqual([v["name"] for v in self.work.get(self.project)["views"]], ["Team"])
            with self.assertRaises(NotFound):
                self.work.remove_view(mine)
            with self.assertRaises(AppError):
                self.work.remove_view(shared)
            with self.assertRaises(AppError):
                self.work.save_view(self.project, {"name": "x", "shared": True, "settings": {}})
        self.work.remove_view(shared)
        self.work.remove_view(mine)
