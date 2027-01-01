# SPDX-License-Identifier: AGPL-3.0-only
"""People who were invited from here hear about a new time, or that a meeting does not take place."""

from astraforge.errors import AppError, NotFound
from tests.test_does import AT, DoCase


class ChangeTests(DoCase):
    def test_people_who_were_invited_hear_it_after_a_yes(self):
        sent = []
        self.app.notices.mail_settings = lambda: {
            "host": "mail.example.com",
            "port": 587,
            "sender": "astra@example.com",
            "user": "",
        }
        self.app.notices.email = lambda to, subject, text, calendar="", reply_to="": sent.append(
            (to, subject, calendar.replace("\r\n ", ""))
        )
        self.yes(
            self.lea,
            self.go(
                self.lea,
                {
                    "do": "calendar.invite",
                    "title": "Review",
                    "starts": f"{AT:%Y-%m-%d}T14:00",
                    "ends": f"{AT:%Y-%m-%d}T15:00",
                    "to": ["kim@example.com", "jo@example.com"],
                },
            ),
        )
        event = self.rows("events")[0]["id"]
        plan = self.go(self.lea, {"do": "calendar.change", "item": "Review", "starts": f"{AT:%Y-%m-%d}T16:00"})
        self.assertEqual((plan["status"], len(sent)), ("waiting", 2))
        self.assertIn("sends the change", plan["why"])
        self.yes(self.lea, plan)
        self.assertEqual([s[0] for s in sent[2:]], ["kim@example.com", "jo@example.com"])
        for part in ("METHOD:REQUEST", "SEQUENCE:1", f"UID:{event}@astraforge", f"DTSTART:{AT:%Y%m%d}T103000Z"):
            self.assertIn(part, sent[2][2])
        gone = self.go(self.lea, {"do": "calendar.remove", "item": "Review"})
        self.assertEqual((gone["status"], len(sent)), ("waiting", 4))
        self.yes(self.lea, gone)
        for part in ("METHOD:CANCEL", "STATUS:CANCELLED", "SEQUENCE:2", f"UID:{event}@astraforge"):
            self.assertIn(part, sent[4][2])
        self.assertIsNone(self.when(event))
        plain = self.event(self.lea, "Plain")
        with self.assertRaisesRegex(AppError, "no invitation"):
            self.call(self.lea, "POST", f"/api/calendar/events/{plain}/tell", {"what": "changed"})
        with self.assertRaises(NotFound):
            self.call(self.ben, "POST", f"/api/calendar/events/{plain}/tell", {"what": "changed"})


del DoCase
