# SPDX-License-Identifier: AGPL-3.0-only
import json
import time

from astraforge import access
from astraforge.access import EVERYWHERE
from astraforge.history import log
from astraforge.live import KEPT, KINDS, Live
from tests.test_people import PeopleCase


class LiveTests(PeopleCase):
    def setUp(self):
        super().setUp()
        self.live = Live(self.app.db, {})
        self.lea, self.ben, self.eve, self.boss = (
            self.person("Lea", ("developer", self.red)),
            self.person("Ben", ("developer", self.red)),
            self.person("Eve", ("developer", self.blue)),
            self.person("Boss", ("executive", EVERYWHERE)),
        )
        self.now = (
            time.time() - 0.1
        )  # the clock of Windows goes on in steps of 16 thousandths, so an event could fall on the same moment
        self.live.until = self.now - 1

    def happens(self, event, who=None, team=None, item=""):
        with access.acting_as(who or self.lea), self.app.db.write() as db:
            log(db, event, "SECRET title", team=self.red if team is None else team, item=item)

    def hears(self, who, since=None):
        with access.acting_as(self.people.actor(who.id)):
            return self.live.since(self.now if since is None else since)

    def test_each_person_hears_only_the_kind_and_only_with_the_right(self):
        self.happens("task.moved")
        self.live.look(time.time() + 5)
        self.assertEqual(
            [self.hears(p)["changed"] for p in (self.lea, self.ben, self.eve, self.boss)], [[], ["work"], [], []]
        )  # who did it knows it already
        self.assertNotIn("SECRET", json.dumps(self.hears(self.ben)))

    def test_rights_count_at_the_moment_of_the_question(self):
        self.happens("task.moved")
        self.live.look(time.time() + 5)
        self.people.give(self.eve.id, "developer", self.red)
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("DELETE FROM memberships WHERE person_id=?", (self.ben.id,))
        self.assertEqual((self.hears(self.ben)["changed"], self.hears(self.eve)["changed"]), ([], ["work"]))

    def test_an_open_page_hears_that_its_own_rights_changed(self):
        before, other = self.hears(self.ben)["rights"], self.hears(self.eve)["rights"]
        self.assertEqual(self.hears(self.ben)["rights"], before)
        self.people.give(self.ben.id, "qa", self.blue)
        self.assertNotEqual(self.hears(self.ben)["rights"], before)
        self.assertEqual(self.hears(self.eve)["rights"], other)
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("DELETE FROM memberships WHERE person_id=? AND role_id='qa'", (self.ben.id,))
        self.assertEqual(self.hears(self.ben, 0)["rights"], before)

    def test_a_confidential_item_is_news_only_for_the_people_on_its_list(self):
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("INSERT INTO named VALUES('ticket','t1',?,1)", (self.lea.id,))
        self.happens("task.changed", self.boss, item="t1")
        self.live.look(time.time() + 5)
        self.assertEqual((self.hears(self.lea)["changed"], self.hears(self.ben)["changed"]), (["work"], []))

    def test_a_message_is_news_for_one_person(self):
        with access.acting_as(self.lea), self.app.db.write() as db:
            self.app.notices.own(db, {self.ben.id}, "duty", "SECRET", "home")
        self.live.look(time.time() + 5)
        self.assertEqual((self.hears(self.ben)["changed"], self.hears(self.eve)["changed"]), (["notices"], []))

    def test_each_question_goes_on_from_the_last_answer(self):
        self.assertEqual(self.hears(self.ben, 0)["changed"], [])
        self.happens("task.moved")
        self.live.look(time.time() + 5)
        first = self.hears(self.ben)
        self.assertEqual((first["changed"], self.hears(self.ben, first["at"])["changed"]), (["work"], []))
        for strange in ("x", "-5", None, "9" * 40, "nan"):
            self.assertIn("at", self.hears(self.ben, strange))

    def test_a_write_that_is_not_there_yet_is_not_lost(self):
        self.happens("task.moved")
        self.assertEqual(self.live.look(time.time()), 0)  # too fresh: another one could still come in before it
        self.assertEqual(self.live.look(time.time() + 5), 1)

    def test_a_page_that_slept_reads_everything_again(self):
        self.live.start_ = self.now
        self.assertEqual(self.hears(self.ben, self.now - KEPT)["changed"], ["all"])

    def test_it_can_be_off(self):
        self.live = Live(self.app.db, {"ASTRAFORGE_LIVE": "off"})
        self.assertEqual(self.hears(self.ben), {"on": False})

    def test_every_kind_names_a_right(self):
        self.assertLessEqual({right for _, right in KINDS.values()}, set(access.PERMISSIONS))

    def test_asking_for_news_does_not_keep_someone_signed_in(self):
        if not self.app.db.shared:
            self.skipTest("one person needs no sign-in")
        accounts = self.app.accounts
        token = accounts.session(self.lea.id)
        accounts.who(token, "Firefox/1")
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("UPDATE sessions SET seen=seen-1000")
        seen = lambda: self.app_seen()
        before = seen()
        accounts.who(token, touch=False)
        self.assertEqual(seen(), before)
        accounts.who(token)
        self.assertGreater(seen(), before)

    def app_seen(self):
        with access.acting_as(access.SYSTEM):
            return self.app.db.one("SELECT seen FROM sessions")["seen"]
