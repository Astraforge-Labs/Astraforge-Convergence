# SPDX-License-Identifier: AGPL-3.0-only
import base64
import json
import time

from astraforge import access, server
from astraforge.errors import AppError, Forbidden, NotFound
from astraforge.notices import START
from tests.test_people import PeopleCase

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


class TicketCase(PeopleCase):
    def setUp(self):
        super().setUp()
        self.asha = self.person("Asha Rao", ("tech_lead", self.red))
        self.ben = self.person("Ben Cole", ("developer", self.red))
        self.eve = self.person("Eve", ("developer", self.blue))
        self.project = self.call(self.asha, "POST", "/api/projects", {"name": "Payments", "code": "PAY"})["id"]
        self.task = self.call(self.asha, "POST", f"/api/projects/{self.project}/tasks", {"title": "Fix the login"})[
            "id"
        ]

    def notices(self, who):
        return [n["kind"] for n in self.call(who, "GET", "/api/notifications")["items"]]

    def page(self, who=None, task=None):
        return self.call(who or self.asha, "GET", f"/api/tasks/{task or self.task}")


class TicketTests(TicketCase):
    def test_comments(self):
        one = self.call(self.ben, "POST", f"/api/tasks/{self.task}/comments", {"text": "I will look"})["id"]
        self.call(self.asha, "POST", f"/api/tasks/{self.task}/comments", {"text": "<script>alert(1)</script>"})
        self.assertEqual(self.notices(self.ben), ["commented"])  # he wrote there, so he watches it
        self.assertEqual(
            [(c["author"], c["own"]) for c in self.page()["comments"]], [("Ben Cole", False), ("Asha Rao", True)]
        )
        with self.assertRaises(AppError):
            self.call(self.asha, "PUT", f"/api/comments/{one}", {"text": "not mine"})
        self.call(self.ben, "PUT", f"/api/comments/{one}", {"text": "Done"})
        self.assertTrue(self.page()["comments"][0]["edited"])
        with self.assertRaises(NotFound):
            self.call(self.eve, "DELETE", f"/api/comments/{one}")
        other = self.call(self.asha, "GET", f"/api/tasks/{self.task}")["comments"][1]["id"]
        with self.assertRaises(Forbidden):
            self.call(self.ben, "DELETE", f"/api/comments/{other}")  # he does not manage the work, and it is not his
        self.call(self.asha, "DELETE", f"/api/comments/{one}")  # she manages the work
        self.assertNotIn("I will look", json.dumps(self.app.db.rows("SELECT * FROM activity")))
        self.assertIn("Added a comment", [e["action"] for e in self.page()["history"]])

    def test_a_mention_gives_nobody_access(self):
        self.call(
            self.asha,
            "POST",
            f"/api/tasks/{self.task}/comments",
            {"text": "@Ben Cole and @Eve, please look. @Ben Coleman too."},
        )
        self.assertEqual(self.notices(self.ben), ["mentioned"])
        self.assertEqual(self.notices(self.eve), [])
        with access.acting_as(access.SYSTEM):
            self.assertEqual(self.app.db.one("SELECT count(*) AS n FROM notifications")["n"], 1)
        for method, path, body in (
            ("GET", f"/api/tasks/{self.task}", {}),
            ("POST", f"/api/tasks/{self.task}/comments", {"text": "hi"}),
            ("GET", f"/api/projects/{self.project}/people", {}),
        ):
            with self.assertRaises(NotFound):
                self.call(self.eve, method, path, body)

    def test_a_longer_name_wins(self):
        other = self.person("Ben Cole Junior", ("developer", self.red))
        self.call(self.asha, "POST", f"/api/tasks/{self.task}/comments", {"text": "@ben cole junior"})
        self.assertEqual((self.notices(self.ben), self.notices(other)), ([], ["mentioned"]))

    def test_owner_watchers_and_moves(self):
        now = self.page()
        self.call(
            self.asha,
            "PUT",
            f"/api/tasks/{self.task}",
            {**{k: now[k] for k in ("title", "version")}, "owner": "ben cole"},
        )
        self.assertEqual(self.notices(self.ben), ["assigned"])
        third = self.person("Chi", ("auditor", self.red))
        self.call(third, "POST", f"/api/tasks/{self.task}/watch", {"on": True})
        self.call(self.ben, "POST", f"/api/tasks/{self.task}/move", {"stage": 1})
        self.assertEqual(
            (self.notices(self.ben), self.notices(third), self.notices(self.asha)), (["assigned"], ["moved"], [])
        )
        self.call(third, "POST", f"/api/tasks/{self.task}/watch", {"on": False})
        self.call(self.ben, "POST", f"/api/tasks/{self.task}/move", {"stage": 2})
        self.assertEqual(self.notices(third), ["moved"])
        with self.assertRaises(Forbidden):
            self.call(third, "POST", f"/api/tasks/{self.task}/comments", {"text": "x"})
        self.people.take(self.ben.id, "developer", self.red)
        self.people.give(self.ben.id, "developer", self.blue)
        self.assertEqual(self.notices(self.people.actor(self.ben.id)), [])

    def attach(self, name, data, who=None):
        return self.call(
            who or self.asha,
            "POST",
            f"/api/tasks/{self.task}/files",
            {"name": name, "data": base64.b64encode(data).decode()},
        )["id"]

    def test_files_cannot_run(self):
        picture, page = self.attach("a.png", PNG), self.attach('notes "1".md', b"<script>alert(1)</script>")
        for file, how, kind in ((picture, "inline", "image/png"), (page, "attachment", "application/octet-stream")):
            answer = self.call(self.ben, "GET", f"/api/files/{file}").all_headers()
            self.assertTrue(answer["Content-Disposition"].startswith(how))
            self.assertEqual(
                (answer["Content-Type"], answer["X-Content-Type-Options"], answer["Content-Security-Policy"]),
                (kind, "nosniff", "default-src 'none'; sandbox"),
            )
            self.assertNotIn('"', answer["Content-Disposition"])
        for name, data in (
            ("a.html", b"<b>"),
            ("a.svg", b"<svg/>"),
            ("a.png", b"<html>"),
            ("a.pdf", b"MZ"),
            ("a", b"x"),
            ("a.exe", b"MZ"),
            ("a.txt", b"\xff\xfe\0"),
            ("a.webp", b"RIFFxxxxHTML"),
        ):
            with self.subTest(name), self.assertRaisesRegex(AppError, "cannot be added"):
                self.attach(name, data)
        with self.assertRaisesRegex(AppError, "10 MB"):
            self.attach("a.txt", b"x" * (10 * 1024 * 1024 + 1))
        with self.assertRaises(NotFound):
            self.call(self.eve, "GET", f"/api/files/{picture}")
        self.assertEqual(self.attach("../../x\r\n.md", b"x") and self.page()["files"][-1]["name"], "....x.md")
        self.call(self.asha, "DELETE", f"/api/files/{picture}")
        self.assertEqual(len(self.page()["files"]), 2)
        mine = self.attach("b.md", b"x")
        with self.assertRaises(Forbidden):
            self.call(self.ben, "DELETE", f"/api/files/{mine}")


class LinkTests(TicketCase):
    def record(self, text="fix/PAY-1-login", target="https://ci/1", status="success", at=100.0, team=None, kind="run"):
        with access.acting_as(self.asha):
            return self.app.tickets.record(team or self.red, text, kind, target, "Build", status, at)

    def test_repeated_and_late_messages_make_one_link(self):
        for _ in range(3):
            self.assertEqual(self.record(status="running"), 1)
        self.record(status="failure", at=300.0)
        self.record(status="success", at=200.0)  # it was slow on its way
        links = self.page()["links"]
        self.assertEqual([(x["kind"], x["status"]) for x in links], [("run", "failure")])
        self.assertEqual(sum(e["action"] == "Linked work" for e in self.page()["history"]), 2)

    def test_what_counts_as_a_ticket_number(self):
        for text, found in (
            ("feature/pay-1", 1),
            ("PAY-1 and PAY-1", 1),
            ("PAY-12", 0),
            ("XPAY-1", 0),
            ("PAY-1x", 1),
            ("utf-8", 0),
            ("", 0),
            ("REPAY-1", 0),
        ):
            with self.subTest(text):
                self.assertEqual(self.record(text, target="https://ci/" + (text or "none")), found)

    def test_other_teams_see_and_change_nothing(self):
        with access.acting_as(self.eve):
            self.assertEqual(self.app.tickets.record(self.blue, "PAY-1", "run", "https://ci/9", "x"), 0)
        self.assertEqual(self.page()["links"], [])
        with self.assertRaises(NotFound):
            self.call(self.eve, "GET", "/api/tickets/PAY-1")
        self.assertEqual(self.call(self.ben, "GET", "/api/tickets/pay-1")["id"], self.task)

    def test_a_pipeline_sends_a_link(self):
        body = {"tickets": "PAY-1", "kind": "deployment", "url": "https://ci/5", "label": "Test", "status": "done"}
        self.assertEqual(self.call(self.ben, "POST", "/api/links", body), {"linked": 1})
        for wrong in ({"url": "javascript:alert(1)"}, {"kind": "x"}):
            with self.assertRaises(AppError):
                self.call(self.ben, "POST", "/api/links", {**body, **wrong})

    def test_scans_link_themselves(self):
        self.call(self.ben, "POST", "/api/scans/import", {"repo": "o/r", "branch": "fix/PAY-1", "text": '{"runs": []}'})
        self.call(self.ben, "POST", "/api/scans/import", {"repo": "o/r", "branch": "fix/PAY-1", "text": '{"runs": []}'})
        self.assertEqual(
            [(x["kind"], x["target"], x["status"]) for x in self.page()["links"]],
            [("scan", "cops/findings/o%2Fr/fix%2FPAY-1", "0 findings")],
        )

    def test_short_names(self):
        make = lambda who, **more: self.call(who, "POST", "/api/projects", {"name": "Payments core", **more})["id"]
        code = lambda project: self.app.db.one("SELECT code FROM projects WHERE id=?", project)["code"]
        self.assertEqual([code(make(self.asha)) for _ in range(2)], ["PC", "PC2"])
        with self.assertRaisesRegex(AppError, "another|Another"):
            make(self.asha, code="PAY")
        with self.app.db.write() as db:
            db.execute("UPDATE projects SET code=''")  # made by an older version
        server.projects.Projects(self.app.db, self.people, self.app.notices)
        self.assertEqual(
            sorted(r["code"] for r in self.app.db.rows("SELECT code FROM projects")), ["PAYM", "PC", "PC2"]
        )


class Mail:
    """Stands in for smtplib."""

    def __init__(self):
        self.sent, self.safe = [], False

    def SMTP(self, host, port, timeout):
        return self

    __enter__ = lambda self: self

    def __exit__(self, *error):
        self.safe = False

    def starttls(self, context):
        self.safe = True

    def login(self, user, password):
        assert self.safe and password == "pw"

    def send_message(self, message):
        assert self.safe
        self.sent.append((message["To"], message["Subject"], message.get_content()))


class MessageTests(TicketCase):
    def setUp(self):
        super().setUp()
        self.mail = self.app.notices.smtp = Mail()
        self.app.notices.url = "https://a.example.com"
        self.app.notices.save_mail(
            {"host": "mail.example.com", "sender": "a@example.com", "user": "u", "password": "pw"}
        )
        self.mention()

    def mention(self):
        self.call(self.asha, "POST", f"/api/tasks/{self.task}/comments", {"text": "@Ben Cole secret words"})

    def send(self, now=None):
        with access.acting_as(access.SYSTEM):
            return self.app.notices.send(now)

    def test_one_email_with_everything_new(self):
        self.assertNotIn("pw", self.app.db.setting("mail"))
        self.assertEqual((self.send(), self.send()), (1, 0))
        _, subject, text = self.mail.sent[0]
        self.assertEqual(subject, "AstraForge: Fix the login")
        self.assertIn(f"https://a.example.com/#orchestrator/{self.project}/ticket/{self.task}", text)
        self.assertNotIn("secret words", text)

    def test_nothing_goes_to_someone_who_lost_access(self):
        self.people.take(self.ben.id, "developer", self.red)
        self.assertEqual((self.send(), self.mail.sent), (0, []))

    def test_personal_choices_and_quiet_hours(self):
        midnight = (time.time() // 86400 + 1) * 86400
        self.call(
            self.ben,
            "PUT",
            "/api/notifications/settings",
            {**START, "zone": "Asia/Kolkata", "offset": 330, "quiet": ["18:00", "08:00"]},
        )
        self.assertEqual(self.send(midnight), 0)  # 05:30 there
        self.assertEqual(self.send(midnight + 3 * 3600), 1)
        self.call(self.ben, "PUT", "/api/notifications/settings", {**START, "email": []})
        self.mention()
        self.assertEqual(self.send(), 0)
        self.call(self.ben, "PUT", "/api/notifications/settings", {**START, "app": []})
        self.assertEqual(self.notices(self.ben), [])
        with self.assertRaises(AppError):
            self.call(self.ben, "PUT", "/api/notifications/settings", {**START, "quiet": ["25:00", "x"]})

    def test_time_zones(self):
        local = self.app.notices.local
        self.assertEqual(local({"zone": "No/Where", "offset": 330}, 0).strftime("%H:%M"), "05:30")
        self.assertEqual(local({"zone": "", "offset": 0}, 0).strftime("%H:%M"), "00:00")

    def test_due_dates_remind_once(self):
        now = 1_800_000_000
        with self.app.db.write() as db:
            db.execute("UPDATE tasks SET due='2027-01-16',owner_id=? WHERE id=?", (self.ben.id, self.task))
        with access.acting_as(access.SYSTEM):
            self.assertEqual(
                [self.app.notices.due(now - 5 * 86400), self.app.notices.due(now), self.app.notices.due(now + 3600)],
                [0, 1, 0],
            )

    def test_reading(self):
        page = self.call(self.ben, "GET", "/api/notifications")
        self.assertEqual(page["unread"], 1)
        self.call(self.asha, "POST", "/api/notifications/seen", {"id": page["items"][0]["id"]})
        self.assertEqual(self.call(self.ben, "GET", "/api/notifications")["unread"], 1)
        self.call(self.ben, "POST", "/api/notifications/seen", {})
        self.assertEqual(self.call(self.ben, "GET", "/api/notifications")["unread"], 0)
        self.assertEqual(self.send(), 0)  # read already

    def channel(self, **more):
        self.call(
            self.asha,
            "PUT",
            f"/api/projects/{self.project}/channel",
            {"kind": "slack", "url": "https://hooks.slack.com/services/T/B/x", "events": ["moved"], **more},
        )

    def run_jobs(self):
        while job := self.app.jobs.claim():
            self.app.jobs.run(job)

    def test_a_channel_hears_only_what_the_team_chose(self):
        net = self.online(lambda r: (200, b"ok"))
        with self.app.db.write() as db:
            db.execute("UPDATE tasks SET title='<!channel> plan' WHERE id=?", (self.task,))
        self.channel()
        self.call(self.ben, "POST", f"/api/tasks/{self.task}/move", {"stage": 1})
        self.run_jobs()
        self.assertEqual(
            net.requests[0]["json"]["text"],
            f"PAY-1: Backlog to In progress\nhttps://a.example.com/#orchestrator/{self.project}/ticket/{self.task}",
        )
        self.channel(url="", titles=True)
        self.call(self.ben, "POST", f"/api/tasks/{self.task}/move", {"stage": 2})
        self.run_jobs()
        self.assertIn("channel  plan", net.requests[1]["json"]["text"])
        self.assertNotIn("<", net.requests[1]["json"]["text"])
        self.channel(kind="teams", url="https://x.webhook.office.com/a", titles=False)
        self.call(self.ben, "POST", f"/api/tasks/{self.task}/move", {"stage": 1})
        self.run_jobs()
        self.assertEqual(net.requests[2]["json"]["attachments"][0]["content"]["type"], "AdaptiveCard")
        self.call(self.asha, "PUT", f"/api/projects/{self.project}/channel", {})
        self.call(self.ben, "POST", f"/api/tasks/{self.task}/move", {"stage": 2})
        self.run_jobs()
        self.assertEqual(len(net.requests), 3)

    def test_channel_addresses(self):
        for url in (
            "http://hooks.slack.com/x",
            "https://evil.example/hooks.slack.com",
            "https://hooks.slack.com.evil.example/",
            "https://u@hooks.slack.com/",
            "https://127.0.0.1/",
            "",
        ):
            with self.subTest(url), self.assertRaises(AppError):
                self.channel(url=url)
        with self.assertRaises(Forbidden):
            self.call(self.ben, "PUT", f"/api/projects/{self.project}/channel", {})


class SearchTests(TicketCase):
    def find(self, who, text):
        return [r["title"] for r in self.call(who, "GET", "/api/search", {"q": text})]

    def test_search_respects_access(self):
        self.call(self.ben, "POST", f"/api/tasks/{self.task}/comments", {"text": "The cookie expires early"})
        self.call(self.asha, "POST", "/api/applications", {"name": "Login shop", "repositories": "o/r"})
        for text, titles in (
            ("login", {"PAY-1 Fix the login", "Login shop"}),
            ("cookie early", {"PAY-1 Fix the login"}),
            ("pay-1", {"PAY-1 Fix the login"}),
            ("100%", set()),
            ("_", set()),
        ):
            with self.subTest(text):
                self.assertEqual(set(self.find(self.ben, text)), titles)
                self.assertEqual(self.find(self.eve, text), [])
        executive = self.person("Mia", ("executive", self.red))  # totals only
        self.assertEqual(self.find(executive, "login"), ["Login shop"])


del PeopleCase
