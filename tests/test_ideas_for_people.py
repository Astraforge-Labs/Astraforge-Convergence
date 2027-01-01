# SPDX-License-Identifier: AGPL-3.0-only
"""Each role gets ideas that it may really carry out, and each idea reaches the right kind of plan."""

from unittest import TestCase

from astraforge import access, ideas, people


class IdeaTests(TestCase):
    def of(self, role, turn=0):
        rights = frozenset(
            people.BUILT_IN[role]
            if isinstance(people.BUILT_IN[role], set | frozenset | list)
            else people.BUILT_IN[role][1]
        )
        with access.acting_as(access.Actor("x", "X", {access.EVERYWHERE: rights})):
            return [i["label"] for i in ideas.ideas(turn)]

    def test_each_role_gets_something_for_its_work(self):
        for role, first in (
            ("product_owner", "Plan a project"),
            ("developer", "What should I do first?"),
            ("appsec_lead", "What is overdue?"),
            ("app_lead", "Is the next release ready?"),
            ("auditor", "What was released?"),
            ("executive", "How was the week?"),
            ("qa", "What failed?"),
            ("support", "What is late?"),
            ("access_admin", "Who can do what?"),
        ):
            with self.subTest(role):
                self.assertEqual(self.of(role)[0], first)

    def test_nobody_is_offered_what_they_may_not_do(self):
        for role in people.BUILT_IN:
            for turn in range(3):
                found = self.of(role, turn)
                self.assertTrue(1 <= len(found) <= ideas.SHOWN and len(set(found)) == len(found), (role, found))
        self.assertNotIn("Hand out the worst ones", self.of("auditor", 1))

    def test_another_day_brings_others(self):
        self.assertNotEqual(self.of("product_owner", 0), self.of("product_owner", 1))
