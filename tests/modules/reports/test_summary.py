# SPDX-License-Identifier: AGPL-3.0-only
"""The summary for those who lead: totals only, with the time before, once a week."""

from tests.modules import need

need("reports")

import datetime
import json
from unittest.mock import patch

from astraforge import access
from astraforge.access import EVERYWHERE
from astraforge.errors import AppError
from astraforge.modules.reports import summary as module
from tests.test_people import PeopleCase


class SummaryTests(PeopleCase):
    def setUp(self):
        super().setUp()
        self.boss, self.dev = (
            self.person("Boss", ("executive", EVERYWHERE)),
            self.person("Dev", ("tech_lead", self.red)),
        )
        for n in range(3):
            self.person(f"R{n}", ("developer", self.red))
        self.few = self.person("Solo", ("tech_lead", self.blue))
        for who, words in ((self.dev, "Payments word"), (self.few, "Quiet word")):
            project = self.call(who, "POST", "/api/projects", {"name": words, "code": words[:3].upper()})["id"]
            for n in range(3):
                self.call(who, "POST", f"/api/projects/{project}/tasks", {"title": f"{words} {n}"})
        with access.acting_as(access.SYSTEM):
            self.app.part("reports").count()

    def test_totals_only_and_small_teams_stay_hidden(self):
        found = self.call(self.boss, "GET", "/api/summary")
        lines = {x["id"]: x for x in found["lines"]}
        self.assertEqual(
            (lines["added"]["value"], lines["added"]["note"], found["hidden"]),
            (3, "3 more than in the 7 days before", 1),
        )
        self.assertNotIn("word", json.dumps(found))
        home = self.call(self.boss, "GET", "/api/home")["cards"]
        self.assertEqual(
            {i["text"]: "Fewer than" in i["note"] for c in home if c["id"] == "totals" for i in c["items"]},
            {"Red": False, "Blue": self.app.db.shared} if self.app.db.shared else {"Red": False, "Blue": False},
        )
        self.assertEqual([c["id"] for c in home if c["id"] == "summary"], ["summary"])
        self.assertNotIn("summary", [c["id"] for c in self.call(self.dev, "GET", "/api/home")["cards"]])

    def test_a_wrong_time_and_someone_without_a_right(self):
        with self.assertRaises(AppError):
            self.call(self.boss, "GET", "/api/summary", {"days": "8"})
        partner = self.person("Max", ("partner", self.red))
        self.assertNotIn("issues_open", [x["id"] for x in self.call(partner, "GET", "/api/summary")["lines"]])

    def test_one_message_on_monday(self):
        class Monday(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(*(datetime.date.today() + datetime.timedelta(days=0)).timetuple()[:3], 9, tzinfo=tz)

            def weekday(self):
                return 0

        with patch.object(
            module,
            "datetime",
            type("d", (), {"datetime": Monday, "timedelta": datetime.timedelta, "UTC": datetime.UTC}),
        ):
            told = [self.app.part("reports").summary.look() for _ in range(2)]
        self.assertEqual(told, [1, 0])
        notice = next(n for n in self.call(self.boss, "GET", "/api/notifications")["items"] if n["kind"] == "summary")
        self.assertIn("3 tickets added", notice["note"])

    def test_the_chat_tells_someone_who_leads_only_totals(self):
        with access.acting_as(self.boss):
            may = {name for name, look in self.app.looks.items() if self.boss.can(look.right)}
            items, _ = self.app.looks["totals"].find(self.app, {"days": 30})
        self.assertIn("totals", may)
        self.assertFalse({"tickets", "issues", "changes", "releases", "history"} & may)
        self.assertIn("3 tickets added", " ".join(i.text for i in items))
