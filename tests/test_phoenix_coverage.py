# SPDX-License-Identifier: AGPL-3.0-only
"""Every mutation route must have an explicit AI coverage classification.

This is an inventory gate, not evidence that a classified action works.
"""

import csv
import unittest
from pathlib import Path

from astraforge import server

ROOT = Path(__file__).resolve().parents[1]


class PhoenixCoverageTests(unittest.TestCase):
    def test_every_mutation_is_classified_with_its_current_permission(self):
        with (ROOT / "docs/plan/phoenix/coverage.csv").open(encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file))
        inventory = {row["Request in the app"]: row for row in rows}
        self.assertEqual(len(rows), len(inventory), "An action is classified twice")
        routes = {f"{r.method} {r.path}": r for r in server.ROUTES if r.method not in ("GET", "HEAD", "OPTIONS")}
        self.assertFalse(routes.keys() - inventory.keys(), "New mutation needs a reviewed AI coverage classification")
        for name, row in inventory.items():
            with self.subTest(name=name):
                source = row["Where in the code"].split("#", 1)[0]
                if name not in routes and source.startswith("astraforge/modules/") and not (ROOT / source).is_file():
                    continue  # optional module physically removed
                self.assertIn(name, routes, "Remove or update the stale inventory entry")
                self.assertEqual(set(row["Right it needs"].split(" + ")), set(routes[name].permissions))
                self.assertIn(
                    row["AI today and target"],
                    {"To build", "Works today", "Person presses", "Part of a screen", "Secure box"},
                )
                self.assertIn(row["Built?"], {"Yes", "No", "Not needed", "Partial"})
                if row["AI today and target"] not in {"Works today", "Part of a screen"}:
                    self.assertTrue(row["Build item"].strip(), "An outstanding action needs a work item")
                self.assertTrue(row["Section"].strip() and row["Name in the code"].strip())

    def test_a_new_unclassified_mutation_fails_the_inventory(self):
        from astraforge.routing import Route

        route = Route("POST", "/api/phoenix-unclassified-test", ("app.use",), lambda app, q: {})
        server.ROUTES.append(route)
        try:
            with self.assertRaisesRegex(AssertionError, "phoenix-unclassified-test"):
                self.test_every_mutation_is_classified_with_its_current_permission()
        finally:
            server.ROUTES.remove(route)
