# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import need

need("reports")

"""The measures of the reports as blocks of a view."""
import datetime

from astraforge import access
from astraforge.errors import AppError
from tests.test_views import ViewCase


class MeasureTests(ViewCase):
    def setUp(self):
        super().setUp()
        with access.acting_as(access.SYSTEM):
            self.app.part("reports").count()

    def test_a_course_is_the_one_of_the_reports(self):
        shown = self.one(self.lea, {"show": "trend", "measure": "added", "days": 30})
        read = self.call(
            self.lea,
            "GET",
            "/api/measures/read",
            {
                "measures": "added",
                "by": "week",
                "since": str(datetime.datetime.now(datetime.UTC).date() - datetime.timedelta(days=29)),
            },
        )
        self.assertEqual((shown["points"], shown["total"]), (read["series"][0]["points"], 5))
        self.assertEqual(self.one(self.lea, {"show": "total", "measure": "added", "project": "Payments"})["value"], "5")
        with self.assertRaises(AppError):
            self.one(self.lea, {"show": "trend", "measure": "by person"})


del ViewCase
