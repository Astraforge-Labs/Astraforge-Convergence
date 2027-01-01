# SPDX-License-Identifier: AGPL-3.0-only
"""Duties, steps and audits through the chat: each change waits for a yes and keeps to the rights of the person."""

from tests.modules import need

need("duties")

from astraforge import access
from astraforge.ask import Look
from astraforge.errors import AppError, Missing
from astraforge.modules.duties import look
from astraforge.modules.duties.abilities import ABILITIES
from tests.modules.duties.test_duties import DutyCase


class ChatTests(DutyCase):
    def setUp(self):
        super().setUp()
        self.app.plans.abilities.update(ABILITIES)  # a server has them, and this test also runs without one
        self.app.looks["duties"] = Look("Duties", "app.use", "no filters", look)

    def do(self, who, data):
        with access.acting_as(self.app.people.actor(who.id)):
            plan = self.app.plans.prepare(data, {})
            self.assertEqual(plan["status"], "waiting")
            plan = self.app.plans.yes(plan["id"])
            self.assertEqual(plan["done"], len(plan["changes"]), plan)
            return plan

    def refused(self, who, data, error=AppError):
        with access.acting_as(self.app.people.actor(who.id)), self.assertRaises(error):
            self.app.plans.prepare(data, {})

    def test_an_audit_from_the_question_to_the_answer(self):
        auditor = self.person("Ada", ("compliance", self.red))
        dev = self.person("Dev", ("developer", self.red))
        other = self.person("Otto", ("developer", self.red))
        self.refused(dev, {"do": "audit.start", "title": "X", "starts": "2026-01-01", "ends": "2026-12-31"})
        self.refused(auditor, {"do": "audit.start", "title": "Year 2026"}, Missing)
        self.do(auditor, {"do": "audit.start", "title": "Year 2026", "starts": "2026-01-01", "ends": "2026-12-31"})
        self.do(auditor, {"do": "audit.ask", "audit": "Year 2026", "to": "Dev", "text": "Who approves a release?"})
        with access.acting_as(self.app.people.actor(dev.id)):
            items, _ = self.app.looks["duties"].find(self.app, {"offset": 0})
        self.assertTrue(any("Who approves a release?" in i.text for i in items))
        self.refused(other, {"do": "audit.answer", "question": "approves", "text": "Nobody"})
        self.do(dev, {"do": "audit.answer", "question": "approves", "text": "Our release manager"})
        self.assertEqual(self.whole("SELECT answer FROM audit_items")[0]["answer"], "Our release manager")

    def test_a_duty_and_the_steps_for_somebody_new(self):
        boss = self.person("Bo", ("team_owner", self.red))
        dev = self.person("Dev", ("developer", self.red))
        plan = self.do(boss, {"do": "duty.add", "title": "Restore test", "every": 90, "owner": "Dev"})
        self.assertEqual(
            self.whole("SELECT every,owner FROM duties WHERE title='Restore test'"), [{"every": 90, "owner": "Dev"}]
        )
        with access.acting_as(self.app.people.actor(boss.id)):
            self.assertEqual(self.app.plans.undo(plan["id"])["status"], "undone")
        self.assertEqual(self.whole("SELECT id FROM duties WHERE title='Restore test'"), [])
        steps = [{"title": "Order a laptop", "days": -5, "who": f"person:{dev.id}"}]
        self.call(
            boss, "POST", "/api/step-plans", {"team": self.red, "kind": "joiner", "name": "Developer", "steps": steps}
        )
        self.refused(dev, {"do": "steps.start", "plan": "Developer", "person": "Nora"})
        self.do(boss, {"do": "steps.start", "plan": "Developer", "person": "Nora", "day": "2027-02-01"})
        self.do(dev, {"do": "step.done", "step": "laptop"})
        self.assertIsNotNone(self.whole("SELECT done FROM steps")[0]["done"])
