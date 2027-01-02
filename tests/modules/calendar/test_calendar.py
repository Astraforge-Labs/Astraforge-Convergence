# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import need

need("calendar")

"""The calendar. The files follow the form that Outlook and Google use, but no real calendar was read."""
import datetime
import json
import time
import unittest

from astraforge import access
from astraforge.abilities import Said
from astraforge.errors import AppError, Forbidden, NotFound, ServiceError
from astraforge.modules.calendar import ics
from tests.test_plans import TalkCase
from tests.test_views import DAY

UTC = datetime.UTC
at = lambda text: datetime.datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp()
OUTLOOK = """BEGIN:VTIMEZONE
TZID:W. Europe Standard Time
BEGIN:STANDARD
DTSTART:16010101T030000
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=-1SU;BYMONTH=10
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:16010101T020000
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=-1SU;BYMONTH=3
END:DAYLIGHT
END:VTIMEZONE
"""


def cal(*events, zones=""):
    return (
        "BEGIN:VCALENDAR\nVERSION:2.0\n"
        + zones
        + "".join(f"BEGIN:VEVENT\n{e}\nEND:VEVENT\n" for e in events)
        + "END:VCALENDAR\n"
    )


def days(rule, start="20270104T090000Z", first="2027-01-01", last="2027-03-01", more=""):
    found, strange = ics.read(
        cal(f"UID:a\nDTSTART:{start}\nDTEND:{start[:9]}100000Z\nSUMMARY:X\nRRULE:{rule}{more}"), at(first), at(last)
    )
    return [time.strftime("%m-%d", time.gmtime(e.starts)) for e in found] if not strange else "strange"


class FileTests(unittest.TestCase):
    def test_one_event_with_everything(self):
        text = cal(
            'UID:1\r\nDTSTART;TZID=W. Europe Standard Time:20270115T140000\r\nDTEND;TZID=W. Europe Standard Time:20270115T150000\r\nSUMMARY:Planning\\, with\r\n  a long title\\nand lines\r\nLOCATION:Room 1\r\nATTENDEE;CN="Cole; Ben";ROLE=REQ-PARTICIPANT:mailto:ben@example.com\r\nATTENDEE:MAILTO:lea@example.com',
            zones=OUTLOOK,
        )
        (e,), strange = ics.read(text, at("2027-01-01"), at("2027-02-01"))
        self.assertEqual(
            (strange, e.title, e.starts, e.ends, e.place, e.people),
            (
                0,
                "Planning, with a long title and lines",
                at("2027-01-15T13:00"),
                at("2027-01-15T14:00"),
                "Room 1",
                ["Cole; Ben", "lea@example.com"],
            ),
        )

    def test_summer_time_comes_from_the_file(self):
        text = cal(
            "UID:1\nDTSTART;TZID=W. Europe Standard Time:20270325T090000\nDURATION:PT45M\nSUMMARY:Daily\nRRULE:FREQ=DAILY;COUNT=5",
            zones=OUTLOOK,
        )
        found, _ = ics.read(text, at("2027-03-01"), at("2027-05-01"))
        self.assertEqual(
            [time.strftime("%d %H:%M", time.gmtime(e.starts)) for e in found],
            ["25 08:00", "26 08:00", "27 08:00", "28 07:00", "29 07:00"],
        )
        self.assertEqual(found[0].ends - found[0].starts, 45 * 60)

    def test_the_usual_ways_to_repeat(self):
        self.assertEqual(days("FREQ=WEEKLY;BYDAY=MO,WE;COUNT=5"), ["01-04", "01-06", "01-11", "01-13", "01-18"])
        self.assertEqual(days("FREQ=WEEKLY;INTERVAL=2;UNTIL=20270201T090000Z"), ["01-04", "01-18", "02-01"])
        self.assertEqual(days("FREQ=MONTHLY;BYDAY=1MO"), ["01-04", "02-01"])
        self.assertEqual(days("FREQ=MONTHLY;BYDAY=-1FR"), ["01-29", "02-26"])
        self.assertEqual(days("FREQ=MONTHLY;BYMONTHDAY=-1"), ["01-31", "02-28"])
        self.assertEqual(days("FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1"), ["01-29", "02-26"])
        self.assertEqual(
            days("FREQ=DAILY;BYDAY=MO,TU,WE,TH,FR;COUNT=6"), ["01-04", "01-05", "01-06", "01-07", "01-08", "01-11"]
        )
        self.assertEqual(days("FREQ=YEARLY", start="20200110T090000Z"), ["01-10"])
        self.assertEqual(days("FREQ=DAILY;COUNT=3", more="\nEXDATE:20270105T090000Z"), ["01-04", "01-06"])
        for rule in ("FREQ=SECONDLY", "FREQ=DAILY;BYHOUR=3", "FREQ=WEEKLY;BYDAY=XX", "nonsense"):
            self.assertEqual(days(rule), "strange", rule)  # said, and not guessed

    def test_a_moved_and_a_cancelled_one_of_a_series(self):
        text = cal(
            "UID:s\nDTSTART:20270104T090000Z\nDTEND:20270104T100000Z\nSUMMARY:S\nRRULE:FREQ=DAILY;COUNT=4",
            "UID:s\nRECURRENCE-ID:20270105T090000Z\nDTSTART:20270105T150000Z\nDTEND:20270105T160000Z\nSUMMARY:Moved",
            "UID:s\nRECURRENCE-ID:20270106T090000Z\nDTSTART:20270106T090000Z\nSTATUS:CANCELLED\nSUMMARY:S",
        )
        found, _ = ics.read(text, at("2027-01-01"), at("2027-02-01"))
        self.assertEqual(
            [(time.strftime("%d %H", time.gmtime(e.starts)), e.title) for e in found],
            [("04 09", "S"), ("05 15", "Moved"), ("07 09", "S")],
        )

    def test_whole_days_and_times_without_a_zone_follow_the_reader(self):
        found, _ = ics.read(
            cal(
                "UID:1\nDTSTART;VALUE=DATE:20270110\nDTEND;VALUE=DATE:20270112\nSUMMARY:Trip",
                "UID:2\nDTSTART:20270110T090000\nDTEND:20270110T100000\nSUMMARY:Local",
            ),
            at("2027-01-01"),
            at("2027-02-01"),
            330,
        )
        self.assertEqual(
            [(e.title, e.all_day, e.starts) for e in found],
            [("Trip", True, at("2027-01-09T18:30")), ("Local", False, at("2027-01-10T03:30"))],
        )
        self.assertLess(found[0].ends, at("2027-01-11T18:30"))

    def test_strange_files(self):
        for text in ("", "<html>", "BEGIN:VEVENT"):
            with self.assertRaises(AppError):
                ics.read(text, 0, 1e10)
        found, strange = ics.read(
            cal(
                "SUMMARY:no start",
                "DTSTART:garbage",
                "DTSTART;TZID=Mars/Base:20270104T090000\nSUMMARY:M",
                "UID:x\nDTSTART:20270104T090000Z\nRRULE:FREQ=DAILY;COUNT=999999999\nSUMMARY:Many",
            ),
            at("2027-01-01"),
            at("2027-02-01"),
        )
        self.assertEqual((strange, len(found)), (3, 28))
        with self.assertRaisesRegex(AppError, "more than"):
            ics.read(cal(*["DTSTART:20270104T090000Z"] * (ics.MOST + 1)), 0, 1)

    def test_what_it_writes_it_can_read(self):
        text = ics.write(
            "a" * 32,
            "Plan; with, ü " + "long " * 30,
            at("2027-01-15T13:00"),
            at("2027-01-15T14:00"),
            place="Room",
            text="x\r\nATTENDEE:evil",
            sender="lea@example.com",
            to=["ben@example.com"],
        )
        self.assertTrue(all(len(line.encode()) <= 75 for line in text.split("\r\n")))
        (e,), _ = ics.read(text, 0, 4e9)
        self.assertEqual(
            (e.title, e.people, e.starts),
            (("Plan; with, ü " + "long " * 30).strip(), ["ben@example.com"], at("2027-01-15T13:00")),
        )


class CalendarCase(TalkCase):
    def setUp(self):
        super().setUp()
        self.calendar, self.file, self.status = self.app.part("calendar"), "", 200
        self.web = self.online(lambda r: (self.status, self.file.encode()))
        self.today = datetime.datetime.now(UTC).date()

    def on(self, n):
        return str(self.today + datetime.timedelta(days=n))

    def page(self, who, first=-5, last=40):
        return self.call(who, "GET", "/api/calendar", {"from": self.on(first), "until": self.on(last)})["items"]


class LinkTests(CalendarCase):
    def add(self, who=None):
        return self.call(
            who or self.ben,
            "POST",
            "/api/calendar/links",
            {"name": "Outlook", "address": "webcal://outlook.example.com/secret-token/calendar.ics"},
        )

    def event(self, n, title="Standup", uid="1"):
        day = (self.today + datetime.timedelta(days=n)).strftime("%Y%m%d")
        return f"UID:{uid}\nDTSTART:{day}T090000Z\nDTEND:{day}T091500Z\nSUMMARY:{title}"

    def test_another_calendar_stands_beside_the_own_events(self):
        self.file = cal(self.event(1), self.event(2, "Other", "2"))
        link = self.add()
        self.assertEqual(link["events"], 2)
        self.assertEqual([x["title"] for x in self.page(self.ben) if x["kind"] == "event"], ["Standup", "Other"])
        self.assertFalse([x for x in self.page(self.lea) if x["kind"] == "event"])  # private
        self.file = cal(self.event(3, "Standup, moved"))
        with access.acting_as(access.SYSTEM):
            self.calendar.fetch(link["id"])
        self.assertEqual(
            [(x["title"], x["from"]) for x in self.page(self.ben) if x["kind"] == "event"],
            [("Standup, moved", self.on(3))],
        )
        with self.assertRaises(NotFound):
            self.call(self.lea, "DELETE", "/api/calendar/links/" + link["id"])
        self.call(self.ben, "DELETE", "/api/calendar/links/" + link["id"])
        self.assertFalse([x for x in self.page(self.ben) if x["kind"] == "event"])
        with access.acting_as(access.SYSTEM):
            self.assertNotIn(
                "secret-token",
                json.dumps(
                    self.app.db.rows("SELECT * FROM calendar_links") + self.app.db.rows("SELECT * FROM secrets"),
                    default=str,
                ),
            )

    def test_an_address_that_does_not_answer_keeps_what_was_there(self):
        self.file = cal(self.event(1))
        link = self.add()["id"]
        self.status = 500
        with access.acting_as(access.SYSTEM):
            self.calendar.fetch(link)
        self.assertEqual([x["title"] for x in self.page(self.ben) if x["kind"] == "event"], ["Standup"])
        self.assertTrue(
            self.call(self.ben, "GET", "/api/calendar", {"from": self.on(0), "until": self.on(1)})["links"][0]["error"]
        )
        for address in ("http://x.example.com/a.ics", "file:///etc/passwd", "https://", "x"):
            with self.subTest(address), self.assertRaises(AppError):
                self.call(self.ben, "POST", "/api/calendar/links", {"name": "N", "address": address})

    def test_a_reminder_comes_once(self):
        now = time.time()
        with access.acting_as(self.ben):
            self.app.day.add_event({"title": "Review", "starts": now + 300, "ends": now + 900})
            self.app.day.add_event({"title": "Later", "starts": now + 9000, "ends": now + 9900})
        for _ in range(2):
            with access.acting_as(access.SYSTEM):
                self.calendar.soon(now)
        told = [n["title"] for n in self.call(self.ben, "GET", "/api/notifications")["items"] if n["kind"] == "soon"]
        self.assertEqual(told, ["Review, in 5 minutes"])
        self.assertFalse([n for n in self.call(self.lea, "GET", "/api/notifications")["items"] if n["kind"] == "soon"])


class WorkTests(CalendarCase):
    def test_everything_of_the_work_and_only_what_someone_may_see(self):
        with access.acting_as(self.lea):
            self.app.planning.add(self.project, {"name": "S1", "starts": self.on(-2), "ends": self.on(8)})
            with self.app.db.write() as db:
                db.execute(
                    "INSERT INTO freezes(id,team_id,name,starts,ends,person) VALUES(?,?,?,?,?,?)",
                    ("f" * 32, self.red, "Year end", time.time() + DAY, time.time() + 3 * DAY, "Lea"),
                )
        self.call(self.ben, "POST", "/api/calendar/away", {"starts": self.on(4), "ends": self.on(5), "team": self.red})
        warned = self.call(self.lea, "PUT", "/api/calendar/releases/" + self.release, {"at": time.time() + 2 * DAY})
        self.assertIn("Year end is a freeze", warned["warning"])
        seen = {(x["kind"], x["title"]) for x in self.page(self.lea)}
        self.assertLessEqual(
            {
                ("sprint", "PAY: S1"),
                ("freeze", "Freeze: Year end"),
                ("away", "Ben Cole is away"),
                ("release", "2.4 to Live"),
            },
            seen,
        )
        self.assertIn(("deadline", "PAY-3 Fix totals"), {(x["kind"], x["title"]) for x in self.page(self.ben)})
        self.assertNotIn("PAY: S1", str(self.page(self.eve)))
        self.ask(self.ben, 'LOOK {"what": "calendar", "days": 10}', "There is a freeze.")
        self.assertIn("Freeze: Year end", self.fake.requests[-1]["json"]["messages"][-1]["content"])

    def test_who_is_away_stands_beside_the_forecast(self):
        self.call(self.ben, "POST", "/api/calendar/away", {"starts": self.on(1), "ends": self.on(14), "team": self.red})
        made = self.call(
            self.lea,
            "POST",
            "/api/made",
            {
                "kind": "view",
                "title": "V",
                "content": {"blocks": [{"show": "burndown", "project": "Payments", "until": self.on(20)}]},
            },
        )
        facts = self.call(self.lea, "GET", f"/api/made/{made['id']}/read")["blocks"][0]["facts"]
        self.assertTrue(any("Ben Cole for 10 days" in f for f in facts), facts)

    def test_only_the_person_or_a_lead_removes_days(self):
        away = self.call(self.lea, "POST", "/api/calendar/away", {"starts": self.on(1), "team": self.red})["id"]
        with self.assertRaises(NotFound):
            self.call(self.eve, "DELETE", "/api/calendar/away/" + away)
        with self.assertRaises(Forbidden):
            self.call(self.ben, "DELETE", "/api/calendar/away/" + away)
        self.call(self.lea, "DELETE", "/api/calendar/away/" + away)

    def test_a_release_gets_a_time_from_someone_who_may(self):
        with self.assertRaises(AppError):
            self.call(self.ben, "PUT", "/api/calendar/releases/" + self.release, {"at": time.time()})
        with self.assertRaises(NotFound):
            self.call(self.eve, "PUT", "/api/calendar/releases/" + self.release, {"at": time.time()})


class InviteTests(CalendarCase):
    DATA = {
        "do": "calendar.invite",
        "title": "Review",
        "starts": "2027-01-19T14:00",
        "ends": "2027-01-19T15:00",
        "to": ["Kim@Example.com", "kim@example.com", "jo@example.com"],
    }

    def test_an_invitation_goes_out_once_after_a_yes(self):
        sent = []
        self.app.notices.mail_settings = lambda: {
            "host": "mail.example.com",
            "port": 587,
            "sender": "astra@example.com",
            "user": "",
        }
        self.app.notices.email = lambda to, subject, text, calendar="", reply_to="": sent.append(
            (to, calendar, reply_to)
        )
        plan = self.do(self.lea, self.DATA)
        self.assertEqual(sent, [])
        self.assertEqual(self.yes(self.lea, plan)["status"], "done")
        self.assertEqual([to for to, *_ in sent], ["kim@example.com", "jo@example.com"])
        self.assertIn("METHOD:REQUEST", sent[0][1])
        self.assertEqual(sent[0][2], "lea@example.com")
        with self.assertRaises(AppError):
            self.yes(self.lea, plan)
        self.assertEqual(len(sent), 2)

    def test_a_week_of_invitations_asks_once(self):
        sent, said = [], Said("Invite kim@example.com each day of the week at two")
        self.app.notices.mail_settings = lambda: {
            "host": "mail.example.com",
            "port": 587,
            "sender": "a@b.c",
            "user": "",
        }
        self.app.notices.email = lambda to, subject, text, calendar="", reply_to="": sent.append(subject)
        one = lambda n: {
            "do": "calendar.invite",
            "title": f"Review {n}",
            "starts": f"2027-01-{18 + n}T14:00",
            "ends": f"2027-01-{18 + n}T15:00",
            "to": ["kim@example.com"],
        }
        with access.acting_as(self.lea):
            made = [self.app.plans.prepare(one(n), {}, 0, said=said) for n in range(7)]
            self.assertEqual(len({p["id"] for p in made}), 1)
            plan = made[-1]
            self.assertEqual((plan["title"], plan["label"]), ("Send 7 invitations", "Yes to all 7"))
            self.assertEqual([c["text"] for c in plan["changes"]], [f"Invite to: Review {n}" for n in range(7)])
            with self.assertRaisesRegex(AppError, "prepared already"):
                self.app.plans.prepare(one(3), {}, 0, said=said)
            self.assertEqual(sent, [])
            with self.assertRaisesRegex(AppError, "More was added"):  # the yes counts only for what was on the card
                self.app.plans.yes(plan["id"], 6)
            self.assertEqual(sent, [])
            self.app.plans.yes(plan["id"], 7)
            self.assertEqual(len(sent), 7)
            after = self.app.plans.prepare(one(8), {}, 0, said=said)  # the card was answered, so this is a new one
            self.assertEqual((after["id"] != plan["id"], after["total"]), (True, 1))

    def test_without_a_mail_server_there_is_a_file(self):
        made = self.call(
            self.lea,
            "POST",
            "/api/calendar/invite",
            {"title": "R", "starts": time.time() + 99, "ends": time.time() + 999, "to": ["a@example.com"]},
        )
        self.assertEqual((made["sent"], "BEGIN:VEVENT" in made["file"]), (0, True))
        for to in (
            [],
            ["x"],
            ["a@example.com\r\nBcc: b@example.com"],
            ["a@example.com"] * 1 + [f"u{n}@example.com" for n in range(50)],
            "a@example.com",
        ):
            with self.subTest(str(to)[:30]), self.assertRaises(AppError):
                self.call(
                    self.lea,
                    "POST",
                    "/api/calendar/invite",
                    {"title": "R", "starts": time.time() + 99, "ends": time.time() + 999, "to": to},
                )

    def test_a_server_that_refuses_is_said(self):
        self.app.notices.mail_settings = lambda: {
            "host": "mail.example.com",
            "port": 587,
            "sender": "astra@example.com",
            "user": "",
        }

        def refuse(*a, **k):
            raise ServiceError("no")

        self.app.notices.email = refuse
        self.assertIn(
            "did not get an invitation", self.yes(self.lea, self.do(self.lea, self.DATA))["changes"][0]["note"]
        )


del TalkCase
