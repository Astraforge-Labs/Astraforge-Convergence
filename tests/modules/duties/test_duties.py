# SPDX-License-Identifier: AGPL-3.0-only
"""Duties remind, steps reach the right people, and an audit keeps its questions and answers."""

from tests.modules import need

need("duties")

import datetime
import hashlib
import io
import json
import time
import zipfile

from astraforge import access
from astraforge.access import EVERYWHERE
from astraforge.errors import AppError, Conflict, Forbidden, NotFound
from tests.test_people import PeopleCase
from tests.test_security import ReleaseCase


def ahead(days):
    return (datetime.date.today() + datetime.timedelta(days=days)).isoformat()


class DutyCase(PeopleCase):
    def told(self, who, kind="duty"):
        return [
            (n["title"], n["note"]) for n in self.call(who, "GET", "/api/notifications")["items"] if n["kind"] == kind
        ]

    def look(self):
        s = self.app.part("duties")
        return s.duties.look() + s.lists.look()

    def whole(self, query, *values):
        with access.acting_as(access.SYSTEM):
            return self.app.db.rows(query, *values)

    def change(self, query, *values):
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute(query, values)


class DutyTests(DutyCase):
    def test_a_duty_reminds_once_before_on_the_day_and_when_it_is_late(self):
        lead, dev = self.person("Lea", ("tech_lead", self.red)), self.person("Ben", ("developer", self.red))
        duty = self.call(
            lead, "POST", "/api/duties", {"title": "Clean the tokens", "every": 90, "next": ahead(10), "owner": dev.id}
        )["id"]
        self.assertEqual(self.told(dev), [("Clean the tokens", f"Until {ahead(10)}")])
        self.assertEqual((self.look(), self.look()), (1, 0))
        self.change("UPDATE duties SET next=?", ahead(0))
        self.assertEqual((self.look(), self.look()), (1, 0))
        self.change("UPDATE duties SET next=?", ahead(-1))
        self.assertEqual(self.look(), 2, "the owner and whoever answers for the team")
        self.assertEqual(self.look(), 0)
        self.assertTrue(self.call(dev, "GET", "/api/duties")["duties"][0]["late"])
        self.assertEqual([c["count"] for c in self.call(dev, "GET", "/api/home")["cards"] if c["id"] == "duties"], [1])
        with self.assertRaises(AppError):
            self.call(dev, "POST", f"/api/duties/{duty}/done", {"note": " "})
        self.assertEqual(self.call(dev, "POST", f"/api/duties/{duty}/done", {"note": "Removed two"})["next"], ahead(90))
        shown = self.call(lead, "GET", "/api/duties")["duties"][0]
        self.assertEqual((shown["late"], shown["proof"], "by Ben" in shown["last"]), (False, "Removed two", True))

    def test_only_the_place_and_the_owner_see_it(self):
        lead, other = self.person("Lea", ("tech_lead", self.red)), self.person("Bo", ("tech_lead", self.blue))
        duty = self.call(lead, "POST", "/api/duties", {"title": "Hidden duty", "every": 0})["id"]
        self.assertEqual(self.call(other, "GET", "/api/duties")["duties"], [])
        for item in (duty, "0" * 32):
            with self.assertRaises(NotFound):
                self.call(other, "POST", f"/api/duties/{item}/done", {"note": "x"})
        with self.assertRaises((Forbidden, NotFound)):
            self.call(lead, "POST", "/api/duties", {"title": "For all", "team": EVERYWHERE})
        with self.assertRaises(NotFound):
            self.call(lead, "POST", "/api/duties", {"title": "For Bo", "owner": other.id})

    def test_the_usual_ones_come_once_and_an_access_review_is_its_own_proof(self):
        admin, lead = self.person("Ada", ("platform_admin", EVERYWHERE)), self.person("Lea", ("tech_lead", self.red))
        for _ in range(2):
            self.call(admin, "POST", "/api/duty-start", {"team": EVERYWHERE})
            self.assertEqual(len(self.call(admin, "GET", "/api/duties")["duties"]), 5)
        self.call(lead, "POST", "/api/duty-start", {})
        if "evidence" not in self.app.parts:
            return
        review = self.call(lead, "POST", f"/api/teams/{self.red}/access-reviews")["id"]
        people = self.call(lead, "GET", f"/api/teams/{self.red}/members")
        self.call(
            lead,
            "POST",
            f"/api/access-reviews/{review}/finish",
            {"decisions": [{"person": p["id"], "role": p["role"], "keep": True} for p in people]},
        )
        own = next(d for d in self.call(lead, "GET", "/api/duties")["duties"] if d["kind"] == "access")
        self.assertEqual((own["next"], "by Lea" in own["last"]), (ahead(90), True))

    def test_a_role_that_ends_is_announced_to_both_sides(self):
        lead, dev = self.person("Lea", ("tech_lead", self.red)), self.person("Max")
        self.people.give(dev.id, "partner", self.red, time.time() + 13 * 86400)
        self.people.give(dev.id, "qa", self.red, time.time() + 30 * 86400)
        self.assertEqual((self.look(), self.look()), (2, 0))
        dev = self.people.actor(dev.id)
        self.assertIn("Your role Partner from outside in Red ends on", self.told(dev)[0][0])
        self.assertIn("The role Partner from outside of Max in Red ends on", self.told(lead)[0][0])


class ListTests(DutyCase):
    def setUp(self):
        super().setUp()
        self.hana, self.hugo = (
            self.person("Hana", ("team_owner", self.red)),
            self.person("Hugo", ("team_owner", self.blue)),
        )
        project = self.call(self.hugo, "POST", "/api/projects", {"name": "Help", "code": "HLP"})["id"]
        self.desk = self.call(self.hugo, "POST", "/api/request-desks", {"project": project, "name": "IT support"})["id"]
        self.plan = {
            "kind": "joiner",
            "name": "New colleague",
            "auto": True,
            "steps": [
                {"title": "Laptop", "days": -5, "who": "desk:" + self.desk},
                {"title": "Show the team", "days": 0, "who": "person:"},
            ],
        }

    def test_steps_reach_people_and_other_teams_and_give_no_right(self):
        plan = self.call(self.hana, "POST", "/api/step-plans", self.plan)["id"]
        before = self.whole("SELECT count(*) AS n FROM memberships")
        self.call(self.hana, "POST", "/api/step-lists", {"plan": plan, "name": "Dev New", "day": ahead(3)})
        self.assertEqual(self.whole("SELECT count(*) AS n FROM memberships"), before)
        asked = self.call(self.hugo, "GET", "/api/requests")["asked"][0]
        self.assertEqual((asked["title"], asked["author"]), ("Laptop: Dev New", "Hana"))
        task = self.whole("SELECT task_id FROM requests")[0]["task_id"]
        self.call(self.hugo, "POST", f"/api/tasks/{task}/move", {"stage": 3})
        steps = self.call(self.hana, "GET", "/api/step-lists")["lists"][0]["steps"]
        self.assertEqual(
            [(s["title"], s["done"], s["request"]) for s in steps],
            [("Laptop", True, True), ("Show the team", False, False)],
        )
        self.call(self.hana, "POST", f"/api/steps/{steps[1]['id']}/done")
        self.assertEqual(self.call(self.hana, "GET", "/api/duties")["steps"], [])
        with self.assertRaises(NotFound):
            self.call(self.hugo, "POST", f"/api/steps/{steps[1]['id']}/done")
        self.assertEqual(self.call(self.hugo, "GET", "/api/step-lists")["lists"], [])

    def test_a_late_step_is_told_once(self):
        plan = self.call(self.hana, "POST", "/api/step-plans", self.plan)["id"]
        self.call(self.hana, "POST", "/api/step-lists", {"plan": plan, "name": "Dev New", "day": ahead(-1)})
        self.assertEqual((self.look(), self.look()), (2, 0))

    def test_the_directory_starts_it_in_the_name_of_whoever_made_the_plan(self):
        self.call(self.hana, "POST", "/api/step-plans", self.plan)
        self.app.tell("person.joined", who="Nina New")
        with access.acting_as(access.SYSTEM):
            while job := self.app.jobs.claim():
                self.app.jobs.run(job)
        made = self.call(self.hana, "GET", "/api/step-lists")["lists"]
        self.assertEqual([(x["name"], x["author"]) for x in made], [("Nina New", "Hana")])
        self.people.set_status(self.hana.id, "disabled")
        self.app.part("duties").lists.arrived("joiner", "Later")
        self.assertEqual(
            self.whole("SELECT count(*) AS n FROM step_lists")[0]["n"],
            1,
            "nothing starts in the name of someone who left",
        )

    def test_wrong_steps(self):
        for steps in (
            [],
            [{"title": ""}],
            [{"title": "x", "who": "person:", "days": 400}],
            [{"title": "x", "who": "nobody"}],
            [{"title": "x", "who": "desk:" + "0" * 32}],
            [{"title": "x", "who": "person:" + self.hugo.id}],
            "x",
            [1],
        ):
            with self.assertRaises(AppError):
                self.call(self.hana, "POST", "/api/step-plans", {**self.plan, "steps": steps})


class AuditTests(ReleaseCase, DutyCase):
    def setUp(self):
        super().setUp()
        self.alba = self.person("Alba", ("auditor", self.red))
        self.audit = self.call(
            self.alba,
            "POST",
            "/api/audits",
            {"title": "First half", "starts": ahead(-100), "ends": ahead(1), "scope": "Releases"},
        )["id"]

    def test_a_whole_audit(self):
        self.good()
        self.ship(self.test)
        self.ship(self.live)
        self.assertEqual(
            self.call(self.alba, "POST", f"/api/audits/{self.audit}/sample", {"from": "releases", "most": 1}),
            {"taken": 1, "of": 2},
        )
        item = self.call(
            self.alba, "POST", f"/api/audits/{self.audit}/questions", {"person": self.dev.id, "text": "Who tested it?"}
        )["id"]
        mine = self.call(self.dev, "GET", "/api/duties")["questions"]
        self.assertEqual([(q["title"], q["audit"]) for q in mine], [("Who tested it?", "First half")])
        for who in (self.dev, self.ops):
            with self.assertRaises((NotFound, Forbidden)):
                self.call(who, "GET", f"/api/audits/{self.audit}")
        with self.assertRaises(NotFound):
            self.call(self.ops, "POST", f"/api/audit-items/{item}/answer", {"text": "Me"})
        self.call(self.dev, "POST", f"/api/audit-items/{item}/answer", {"text": "The pipeline <b>did</b>"})
        self.assertEqual(len(self.told(self.alba, "request")), 1)
        self.call(self.alba, "PUT", f"/api/audit-items/{item}", {"result": "finding", "note": "No name"})
        self.call(self.alba, "POST", f"/api/audits/{self.audit}/finish")
        for method, path, body in (
            ("POST", f"audits/{self.audit}/questions", {"person": self.dev.id, "text": "x"}),
            ("PUT", f"audit-items/{item}", {"result": "fine"}),
            ("POST", f"audits/{self.audit}/sample", {"from": "releases"}),
        ):
            with self.assertRaises(Conflict):
                self.call(self.alba, method, "/api/" + path, body)
        with self.assertRaises(Conflict):
            self.call(self.dev, "POST", f"/api/audit-items/{item}/answer", {"text": "Later"})
        packed = zipfile.ZipFile(io.BytesIO(self.call(self.alba, "POST", f"/api/audits/{self.audit}/export").body))
        for line in packed.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ")
            self.assertEqual(hashlib.sha256(packed.read(name)).hexdigest(), digest)
        record = json.loads(packed.read("audit.json"))
        self.assertEqual(
            (record["questions"][0]["answer"], record["questions"][0]["result"], len(record["sample"])),
            ("The pipeline <b>did</b>", "finding", 1),
        )
        self.assertNotIn(b"<b>did", packed.read("report.html"))

    def test_who_may_only_read_cannot_run_one(self):
        with self.assertRaises(Forbidden):
            self.call(self.lead, "POST", "/api/audits", {"title": "Own", "starts": ahead(-1), "ends": ahead(0)})
        self.assertFalse(self.call(self.lead, "GET", f"/api/audits/{self.audit}")["may"])
        with self.assertRaises(NotFound):
            self.call(self.person("Far", ("auditor", self.blue)), "GET", f"/api/audits/{self.audit}")
        for body in (
            {"title": "x", "starts": "2026-02-01", "ends": "2026-01-01"},
            {"title": "", "starts": "2026-01-01", "ends": "2026-01-02"},
            {"title": "x", "starts": "soon", "ends": "2026-01-02"},
        ):
            with self.assertRaises(AppError):
                self.call(self.alba, "POST", "/api/audits", body)

    def test_a_missed_duty_stands_in_the_record(self):
        self.call(self.lead, "POST", "/api/duties", {"title": "Restore", "every": 90, "next": ahead(-20)})
        duty = self.call(self.alba, "GET", f"/api/audits/{self.audit}")["duties"][0]
        self.assertEqual((duty["duty"], duty["late_today"], duty["done"]), ("Restore", True, []))
