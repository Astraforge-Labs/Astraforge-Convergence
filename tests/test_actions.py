# SPDX-License-Identifier: AGPL-3.0-only
"""docs/actions.csv says for every change in the app whether the chat can make it. A new one has to be put on the list.

The list is an inventory. Whether an action works is tested where it is built.
"""

import csv
import unittest
from pathlib import Path

from astraforge import server

LIST = Path(__file__).resolve().parents[1] / "docs/actions.csv"
ANSWERS = {
    "yes": "the chat can do it",
    "person": "a decision that only people make, on purpose",
    "form": "the chat opens a secure form, and the person fills it in",
    "page": "a part of a page that nobody would ask for",
    "not yet": "by hand only",
}


class ActionTests(unittest.TestCase):
    def test_every_change_is_on_the_list_with_its_right(self):
        with LIST.open(encoding="utf-8", newline="") as file:
            rows = {row["Request"]: row for row in csv.DictReader(file)}
        routes = {f"{r.method} {r.path}": r for r in server.ROUTES if r.method not in ("GET", "HEAD", "OPTIONS")}
        self.assertEqual(routes.keys() - rows.keys(), set(), "Say in docs/actions.csv whether the chat can do this")
        for name in routes.keys() & rows.keys():  # a module that someone has removed stays on the list
            with self.subTest(name):
                self.assertEqual(set(rows[name]["Right"].split(" + ")), set(routes[name].permissions))
                self.assertIn(rows[name]["Through the chat"], ANSWERS)

    def test_decisions_stay_with_people(self):
        with LIST.open(encoding="utf-8", newline="") as file:
            rows = {row["Request"]: row["Through the chat"] for row in csv.DictReader(file)}
        for name, answer in rows.items():
            if name.endswith(("/approve", "/refuse", "/decide")) or name.startswith("POST /api/second/"):
                with self.subTest(name):
                    self.assertEqual(answer, "person")
