# SPDX-License-Identifier: AGPL-3.0-only
"""Views: pages put together from blocks. The numbers are counted by hand here, and the model is a stand-in that writes fixed lines."""

import datetime
import json
import time

from astraforge import access, views
from astraforge.errors import AppError, NotFound
from astraforge.views import READY, SOURCES, forecast
from tests.test_ask import AskCase
from tests.test_plans import TalkCase

DAY = 86400


class ViewCase(AskCase):
    def view(self, who, *blocks, **more) -> str:
        return self.call(
            who, "POST", "/api/made", {"kind": "view", "title": "V", "content": {"blocks": list(blocks)}, **more}
        )["id"]

    def show(self, who, *blocks) -> list[dict]:
        return self.call(who, "GET", f"/api/made/{self.view(who, *blocks)}/read")["blocks"]

    def one(self, who, block: dict) -> dict:
        return self.show(who, block)[0]


class BlockTests(ViewCase):
    def test_numbers_are_those_that_someone_counts_by_hand(self):
        lea = self.lea
        for block, value in (
            ({"of": "tickets"}, 4),
            ({"of": "tickets", "filter": {"state": "all"}}, 5),
            ({"of": "tickets", "filter": {"state": "done"}}, 1),
            ({"of": "tickets", "filter": {"late": True}}, 1),
            ({"of": "tickets", "filter": {"no_owner": True}}, 3),
            ({"of": "tickets", "filter": {"under": "PAY-1"}}, 2),
            ({"of": "issues"}, 2),
            ({"of": "issues", "filter": {"severity": "critical"}}, 1),
            ({"of": "issues", "filter": {"late": True}}, 0),
            ({"of": "releases", "filter": {"state": "asked"}}, 1),
            ({"of": "changes"}, 1),
            ({"of": "tests", "filter": {"failed": True}}, 1),
            ({"of": "applications"}, 1),
        ):
            with self.subTest(**block):
                self.assertEqual(self.one(lea, {"show": "number", **block})["value"], value)

    def test_groups_lists_and_boards(self):
        lea = self.lea
        self.assertEqual(
            self.one(lea, {"show": "chart", "of": "issues", "by": "severity"})["bars"], [["Critical", 1], ["Medium", 1]]
        )
        self.assertEqual(
            self.one(lea, {"show": "chart", "of": "tickets", "by": "type"})["bars"],
            [["task", 2], ["epic", 1], ["feature", 1]],
        )
        self.assertEqual(
            self.one(lea, {"show": "table", "of": "tickets", "by": "owner"})["bars"], [["Nobody", 3], ["Ben Cole", 1]]
        )
        self.assertEqual(self.one(lea, {"show": "chart", "of": "issues", "by": "application"})["bars"], [["Shop", 2]])
        late = self.one(lea, {"show": "list", "of": "tickets", "filter": {"late": True}})
        self.assertEqual(
            (late["total"], late["rows"][0]["ref"], late["rows"][0]["cells"][1]),
            (1, ["ticket", self.task, "PAY-3", "Fix totals"], "Ben Cole"),
        )
        few = self.one(lea, {"show": "table", "of": "tickets", "most": 1, "columns": ["due", "nonsense"]})
        self.assertEqual((few["columns"], len(few["rows"]), few["total"]), (["Due"], 1, 4))
        self.assertEqual(
            [(lane["name"], lane["total"]) for lane in self.one(lea, {"show": "board"})["lanes"]],
            [("To do", 4), ("In progress", 0), ("Resolved", 0), ("Done", 1)],
        )

    def test_every_source_and_group_works(self):
        for name, source in SOURCES.items():
            for by in source.groups:
                with self.subTest(f"{name} by {by}"):
                    self.assertTrue(self.one(self.lea, {"show": "chart", "of": name, "by": by})["bars"])
            shown = self.one(self.lea, {"show": "table", "of": name, "columns": list(source.columns)})
            self.assertTrue(shown["rows"], name)
            for key, form in source.filters.items():
                with self.subTest(f"{name} with {key}"):
                    self.assertIn(
                        "value",
                        self.one(
                            self.lea,
                            {
                                "show": "number",
                                "of": name,
                                "filter": {
                                    key: True
                                    if form == "true"
                                    else 30
                                    if form == "days"
                                    else ("PAY-1" if key == "under" else "x")
                                    if form == "words"
                                    else form[0]
                                },
                            },
                        ),
                    )

    def test_a_block_opens_the_page_with_the_same_records(self):
        self.assertEqual(
            self.one(self.lea, {"show": "number", "of": "issues", "filter": {"severity": "critical"}})["place"],
            "cops/issues?severity=4&by=ai",
        )
        self.assertNotIn("place", self.one(self.lea, {"show": "number", "of": "issues", "filter": {"days": 7}}))

    def test_nobody_counts_what_a_single_person_finished(self):
        for state in ("done", "all"):
            with self.assertRaisesRegex(AppError, "single person"):
                self.one(self.lea, {"show": "chart", "of": "tickets", "by": "owner", "filter": {"state": state}})

    def test_the_risk_of_an_application(self):
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("UPDATE applications SET importance=3 WHERE id=?", (self.shop,))
            db.execute("UPDATE issues SET due='2020-01-01' WHERE id=?", (self.issue,))
        risk = self.one(self.lea, {"show": "risk"})
        self.assertEqual(risk["rows"][0]["cells"], [(10 * 2 + 1) * 3, 1, 0, 1, "Lea"])
        self.assertIn("multiplied by the importance", risk["facts"][0])


class RecipeTests(ViewCase):
    def test_only_what_the_table_knows_is_kept(self):
        given = {
            "show": "list",
            "of": "tickets",
            "title": "  A   title ",
            "filter": {"late": True, "sql": "1=1", "owner": "x'; DROP TABLE tasks;--"},
            "query": "SELECT 1",
            "place": "../../settings",
            "wide": 1,
        }
        found = self.call(self.lea, "GET", "/api/made/" + self.view(self.lea, given))["content"]["blocks"][0]
        self.assertEqual(
            found,
            {
                "show": "list",
                "title": "A title",
                "wide": True,
                "of": "tickets",
                "filter": {"late": True, "owner": "x'; DROP TABLE tasks;--"},
                "most": 10,
            },
        )
        self.assertEqual(self.one(self.lea, given)["total"], 0)
        self.assertEqual(self.one(self.lea, {"show": "number"})["value"], 4)

    def test_a_wrong_recipe_is_refused(self):
        for blocks in (
            [],
            "x",
            [{}],
            [5],
            [{"show": "sql"}],
            [{"show": "number", "of": "secrets"}],
            [{"show": "chart", "of": "tickets", "by": "title"}],
            [{"show": "number", "of": "tickets", "filter": {"state": "x"}}],
            [{"show": "number", "of": "tickets", "filter": {"days": "many"}}],
            [{"show": "text", "text": " "}],
            [{"show": "burndown", "project": "Payments", "until": "soon"}],
            [{"show": "burndown", "under": "PAY-99"}],
            [{"show": "velocity", "project": "Nothing"}],
            [{"show": "number"}] * 21,
            [{"show": "number", "filter": {"project": "7" * 40}, "of": ["tickets"]}],
        ):
            with self.subTest(str(blocks)[:60]), self.assertRaises(AppError):
                self.call(self.lea, "POST", "/api/made", {"kind": "view", "title": "V", "content": {"blocks": blocks}})

    def test_one_step_back(self):
        item = self.view(self.lea, {"show": "number", "title": "First"})
        for title in ("Second", "Third"):
            now = self.call(self.lea, "GET", "/api/made/" + item)
            self.call(
                self.lea,
                "PUT",
                "/api/made/" + item,
                {"content": {"blocks": [{"show": "number", "title": title}]}, "version": now["version"]},
            )
        now = self.call(self.lea, "GET", "/api/made/" + item)["content"]
        self.assertEqual(
            (now["blocks"][0]["title"], now["before"]["blocks"][0]["title"], "before" in now["before"]),
            ("Third", "Second", False),
        )

    def test_each_person_sees_their_own_numbers_in_a_shared_view(self):
        item = self.view(
            self.lea,
            {"show": "number", "of": "tickets"},
            {"show": "burndown", "project": "Payments"},
            {"show": "number", "of": "issues"},
            {"show": "risk"},
        )
        with self.assertRaises(NotFound):
            self.call(self.ben, "GET", f"/api/made/{item}/read")
        self.call(self.lea, "POST", f"/api/made/{item}/share", {"team": self.red})
        reader = self.person("Rea", ("auditor", self.red))
        self.assertEqual(self.call(reader, "GET", f"/api/made/{item}/read")["blocks"][0]["value"], 4)
        with self.assertRaises(NotFound):
            self.call(self.eve, "GET", f"/api/made/{item}/read")
        both = self.person("Both", ("auditor", self.red), ("auditor", self.blue))
        self.assertEqual(self.call(both, "GET", f"/api/made/{item}/read")["blocks"][0]["value"], 5)
        copied = self.call(self.lea, "GET", "/api/made/" + item)["content"]["blocks"]
        mine = self.show(self.eve, copied[0], {"show": "number", "of": "issues"})
        self.assertEqual([b["value"] for b in mine], [1, 0])
        with self.assertRaises(NotFound):  # the id of a project of another team
            self.show(self.eve, copied[1])

    def test_a_lost_right_leaves_a_sentence_and_no_number(self):
        item = self.view(self.lea, {"show": "burndown", "project": "Payments"}, {"show": "number", "of": "issues"})
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("UPDATE made SET person_id=? WHERE id=?", (self.eve.id, item))
        first, second = self.call(self.eve, "GET", f"/api/made/{item}/read")["blocks"]
        self.assertEqual((set(first), second["value"]), ({"show", "title", "wide", "none"}, 0))
        self.assertNotIn("Payments", str(first))

    def test_a_view_that_nobody_opens_is_offered_for_removal(self):
        old, pinned = self.view(self.lea, {"show": "number"}), self.view(self.lea, {"show": "number"}, pinned=True)
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("UPDATE made SET opened=?", (time.time() - 91 * DAY,))
        self.assertEqual(
            {m["id"]: m["stale"] for m in self.call(self.lea, "GET", "/api/made")["own"] if m["kind"] == "view"},
            {old: True, pinned: False},
        )
        self.call(self.lea, "GET", "/api/made/" + old)
        self.assertFalse(any(m["stale"] for m in self.call(self.lea, "GET", "/api/made")["own"]))

    def test_ready_made_views(self):
        offered = {r["id"]: r for r in self.call(self.lea, "GET", "/api/views")["ready"]}
        self.assertLessEqual(set(READY), set(offered))
        for name, ready in offered.items():
            with self.subTest(name):
                made = self.call(
                    self.lea, "POST", "/api/views/" + name, {"project": self.project} if ready["project"] else {}
                )
                self.assertTrue(self.call(self.lea, "GET", f"/api/made/{made['id']}/read")["blocks"])
        with self.assertRaises(NotFound):
            self.call(self.eve, "POST", "/api/views/deadline", {"project": self.project})
        with self.assertRaises(NotFound):
            self.call(self.lea, "POST", "/api/views/nothing", {})

    def test_a_report_is_a_document_that_does_not_change(self):
        item = self.view(
            self.lea,
            {"show": "number", "of": "tickets", "title": "Open"},
            {"show": "list", "of": "tickets", "filter": {"late": True}, "title": "Late"},
            {"show": "text", "text": "Hello", "title": "Words"},
        )
        made = self.call(self.lea, "POST", f"/api/made/{item}/report")
        text = self.call(self.lea, "GET", "/api/made/" + made["id"])["content"]["text"]
        for part in ("## Open", "**4**", "| PAY-3 Fix totals | ", " | Ben Cole |", "Hello"):
            self.assertIn(part, text)
        self.assertRegex(text, r"as Lea may see them")

    def test_twenty_blocks_are_quick(self):
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.executemany(
                "INSERT INTO tasks(id,project_id,number,title,position,created,updated,type,stage) VALUES(?,?,?,?,?,?,?,?,?)",
                [
                    (f"{i:032x}", self.project, i + 100, f"T{i}", i, time.time() - i * 60, time.time(), "task", i % 4)
                    for i in range(5000)
                ],
            )
        kinds = [
            {"show": "number"},
            {"show": "chart", "by": "stage"},
            {"show": "burndown", "project": "Payments"},
            {"show": "table", "most": 50},
        ]
        item = self.view(self.lea, *(kinds * 5))
        start = time.monotonic()
        self.assertEqual(len(self.call(self.lea, "GET", f"/api/made/{item}/read")["blocks"]), 20)
        self.assertLess(time.monotonic() - start, 5)


class BurndownTests(ViewCase):
    TODAY = datetime.datetime.now(datetime.UTC).date()

    def history(self, finished: dict[int, int], open_: int) -> str:
        """A project whose tickets are all 30 days old. `finished` says how many were done so many days ago."""
        with access.acting_as(self.lea):
            project = self.app.projects.create({"name": "Old", "code": "OLD"})["id"]
        now, tasks, moves = time.time(), [], []
        for ago in [a for a, n in finished.items() for _ in range(n)] + [None] * open_:
            item = f"{len(tasks) + 1:032x}"
            tasks.append(
                (item, project, len(tasks) + 1, "T", len(tasks), now - 30 * DAY, now, "task", 0 if ago is None else 3)
            )
            moves.append((f"a{item[1:]}", project, item, now - 30 * DAY, "x", None, "To do", None, 0, 0))
            if ago is not None:
                moves.append((f"b{item[1:]}", project, item, now - ago * DAY, "x", "To do", "Done", 0, 3, 0))
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.executemany(
                "INSERT INTO tasks(id,project_id,number,title,position,created,updated,type,stage) VALUES(?,?,?,?,?,?,?,?,?)",
                tasks,
            )
            db.executemany("INSERT INTO task_moves VALUES(?,?,?,?,?,?,?,?,?,?)", moves)
        return project

    def test_what_is_left_on_each_day(self):
        project = self.history({20: 2, 10: 1}, 3)
        shown = self.one(
            self.lea,
            {"show": "burndown", "project_id": project, "until": str(self.TODAY + datetime.timedelta(days=10))},
        )
        self.assertEqual((len(shown["days"]), shown["left"][0], shown["left"][-1], shown["all"][-1]), (31, 6, 3, 6))
        at = {d: v for d, v in zip(shown["days"], shown["left"])}
        ago = lambda n: str(self.TODAY - datetime.timedelta(days=n))
        self.assertEqual([at[ago(n)] for n in (21, 20, 11, 10, 0)], [6, 4, 4, 3, 3])
        self.assertFalse(shown["forecast"]["enough"])
        self.assertTrue(any("too little finished work" in f for f in shown["facts"]), shown["facts"])

    def test_a_steady_team_gets_a_date_and_the_days_to_the_deadline(self):
        project = self.history(dict.fromkeys(range(0, 29), 1), 10)
        shown = self.one(
            self.lea,
            {"show": "burndown", "project_id": project, "until": str(self.TODAY + datetime.timedelta(days=60))},
        )
        likely = datetime.date.fromisoformat(shown["forecast"]["likely"])
        self.assertTrue(4 <= (likely - self.TODAY).days <= 21, likely)
        self.assertEqual(shown["late"], (likely - self.TODAY).days - 60)
        self.assertTrue(any("before the deadline" in f for f in shown["facts"]))

    def test_the_forecast_alone(self):
        monday = datetime.date(2027, 1, 4)
        same = forecast(10, [1.0] * 20, [0.0] * 20, monday)
        self.assertEqual((same["likely"], same["late"]), ("2027-01-18", "2027-01-18"))  # ten working days
        self.assertEqual(forecast(0, [], [], monday), {"enough": True, "ready": True})
        self.assertFalse(forecast(5, [1.0] * 4, [0.0] * 4, monday)["enough"])
        self.assertIsNone(forecast(5, [1.0] * 20, [1.0] * 20, monday)["likely"])  # as much comes in as goes out

    def test_the_running_sprint_and_the_speed(self):
        lea, plan = self.lea, self.app.planning
        with access.acting_as(lea):
            with self.app.db.write() as db:
                db.execute("UPDATE tasks SET points=3 WHERE id IN (?,?)", (self.task, self.free))
            first = plan.add(
                self.project,
                {
                    "name": "S1",
                    "starts": str(self.TODAY - datetime.timedelta(days=10)),
                    "ends": str(self.TODAY + datetime.timedelta(days=4)),
                },
            )["id"]
            for ticket in (self.task, self.free):
                plan.place(ticket, first, None)
            plan.start(first)
        shown = self.one(lea, {"show": "burndown", "project": "Payments", "sprint": True, "count": "points"})
        self.assertEqual(
            (shown["left"][-1], shown["unit"], shown["deadline"]),
            (6, "points", str(self.TODAY + datetime.timedelta(days=4))),
        )
        self.assertIn(
            "No sprint of Payments has ended yet.", self.one(lea, {"show": "velocity", "project": "Payments"})["none"]
        )
        with access.acting_as(lea):
            plan.close(first, None)
        self.assertEqual(
            self.one(lea, {"show": "velocity", "project": "Payments"})["pairs"],
            [{"name": "S1", "planned": 6, "done": 0}],
        )
        self.assertIn(
            "No sprint is running", self.one(lea, {"show": "burndown", "project": "Payments", "sprint": True})["none"]
        )


class AskTests(TalkCase):
    RECIPE = {
        "title": "Late work",
        "blocks": [{"show": "list", "of": "tickets", "filter": {"late": True}, "title": "Late"}],
    }

    def test_the_ai_builds_a_view_and_changes_it(self):
        events = self.ask(self.ben, "SHOW " + json.dumps({"view": self.RECIPE, "open": True}), "Your late tickets.")
        shown = next(e for e in events if e["type"] == "show")
        item = shown["place"].removeprefix("made/")
        self.assertEqual((shown["open"], shown["title"]), (True, "Late work"))
        self.assertEqual(
            self.call(self.ben, "GET", f"/api/made/{item}/read")["blocks"][0]["rows"][0]["title"], "Fix totals"
        )
        events = self.ask(
            self.ben,
            "SHOW "
            + json.dumps(
                {
                    "view": {"blocks": [{**self.RECIPE["blocks"][0], "show": "table", "title": "As a table"}]},
                    "change": 1,
                }
            ),
            "Now a table.",
            again=True,
        )
        self.assertIn(
            '[1] has this recipe now: {"title": "Late work"', self.fake.requests[0]["json"]["messages"][0]["content"]
        )
        self.assertEqual(next(e for e in events if e["type"] == "show")["place"], "made/" + item)
        now = self.call(self.ben, "GET", "/api/made/" + item)
        self.assertEqual(
            (now["title"], now["content"]["blocks"][0]["show"], now["content"]["before"]["blocks"][0]["show"]),
            ("Late work", "table", "list"),
        )

    def test_opening_it_again_asks_no_model(self):
        self.ask(self.ben, "SHOW " + json.dumps({"view": self.RECIPE}), "Here.")
        before = len(self.fake.requests)
        for made in self.call(self.ben, "GET", "/api/made")["own"]:
            self.call(self.ben, "GET", f"/api/made/{made['id']}/read")
        self.assertEqual(len(self.fake.requests), before)

    def test_a_wrong_view_goes_back_to_the_model_and_leaves_nothing(self):
        self.ask(self.ben, 'SHOW {"view": {"title": "X", "blocks": [{"show": "sql"}]}}', "Sorry.")
        self.assertIn("A block shows one of", self.fake.requests[-1]["json"]["messages"][-1]["content"])
        self.assertEqual(self.call(self.ben, "GET", "/api/made")["own"], [])

    def test_a_view_of_someone_else_is_never_changed(self):
        with access.acting_as(self.lea):
            item = self.app.day.keep({"kind": "view", "title": "Lea's", "content": {"blocks": [{"show": "number"}]}})[
                "id"
            ]
            self.app.day.share(item, self.red)
        events = self.ask(
            self.ben, "SHOW " + json.dumps({"view": self.RECIPE, "change": 1}), "Done.", page="made/" + item
        )
        self.assertNotEqual(next(e for e in events if e["type"] == "show")["place"], "made/" + item)
        with access.acting_as(self.lea):
            self.assertEqual(self.app.day.open(item)["title"], "Lea's")

    def test_the_look_gives_the_numbers_of_a_view(self):
        with access.acting_as(self.lea):
            self.app.day.keep(
                {
                    "kind": "view",
                    "title": "Week",
                    "content": {
                        "blocks": [
                            {"show": "number", "title": "Open"},
                            {"show": "list", "filter": {"late": True}, "title": "Late"},
                        ]
                    },
                }
            )
            items, _ = views.look(self.app, {"text": "week"})
        self.assertEqual(items[1].text, "Open: 4")
        self.assertEqual(items[2][1:3], ("ticket", self.task))
