# SPDX-License-Identifier: AGPL-3.0-only
"""The standard look can change. What someone chose stays."""

import json

from astraforge import access, style
from tests.support import AppCase


class StyleTests(AppCase):
    def keep(self, **look):
        with access.acting_as(access.LOCAL_PERSON):
            self.app.db.set_setting(
                "appearance", json.dumps({"name": "Acme", "density": "compact", "sections": {}, **look})
            )
            return style.saved(self.app.db)

    def test_an_untouched_look_becomes_the_new_one(self):
        found = self.keep(brand=style.OLD_BRAND, mode="system")
        self.assertEqual(
            (found["brand"], found["mode"], found["name"], found["density"]), (style.BRAND, "dark", "Acme", "compact")
        )

    def test_a_choice_stays(self):
        self.assertEqual(self.keep(brand="#7a2e6b", mode="light")["mode"], "light")
        self.assertEqual(self.keep(brand="#7a2e6b", mode="light")["brand"], "#7a2e6b")
        found = self.keep(brand=style.OLD_BRAND, mode="system", style=style.STYLE)  # chosen after the change
        self.assertEqual((found["brand"], found["mode"]), (style.OLD_BRAND, "system"))
        self.assertNotIn("style", found)

    def test_nothing_saved_stays_nothing(self):
        self.assertEqual(style.saved(self.app.db), {})
