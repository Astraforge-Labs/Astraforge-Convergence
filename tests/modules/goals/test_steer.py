# SPDX-License-Identifier: AGPL-3.0-only
"""Goals that the chat pauses, lets go on and stops."""

from astraforge import access
from tests.test_does import DoCase


class SteerTests(DoCase):
    def test_goals(self):
        with access.acting_as(self.lea):
            goal = self.app.part("goals").add({"severity": "critical", "title": "Fix the critical ones"})["id"]
        known = {8: ["goal", goal, "Goal", ""]}
        state = lambda: self.rows("goals")[0]["state"]
        plan = self.go(self.lea, {"do": "goal.change", "item": 8, "action": "pause"}, known=known)
        self.assertEqual((plan["status"], state()), ("done", "paused"))
        self.undo(self.lea, plan)
        self.assertEqual(state(), "running")
        stop = self.go(self.lea, {"do": "goal.change", "item": 8, "action": "stop"}, known=known)
        self.assertEqual((stop["status"], state()), ("waiting", "running"))
        self.yes(self.lea, stop)
        self.assertEqual(state(), "stopped")

    def test_a_goal_gets_another_name_and_day(self):
        with access.acting_as(self.lea):
            goal = self.app.part("goals").add({"severity": "critical", "title": "Fix the critical ones"})["id"]
        known = {8: ["goal", goal, "Goal", ""]}
        plan = self.go(
            self.lea, {"do": "goal.change", "item": 8, "title": "Fix all", "ends": "2027-03-31"}, known=known
        )
        row = self.rows("goals")[0]
        self.assertEqual((plan["status"], row["title"], row["ends"]), ("done", "Fix all", "2027-03-31"))
        self.undo(self.lea, plan)
        self.assertEqual(self.rows("goals")[0]["title"], "Fix the critical ones")


del DoCase
