# SPDX-License-Identifier: AGPL-3.0-only
import base64
import time

from astraforge import access
from astraforge.careful import Sensitive
from astraforge.errors import AppError, Conflict, Forbidden, NotFound
from tests.modules import need
from tests.test_people import PeopleCase


class ShelfTests(PeopleCase):
    def setUp(self):
        need("shelves")
        super().setUp()
        self.lea, self.max, self.eve = (
            self.person("Lea", ("developer", self.red)),
            self.person("Max", ("auditor", self.red)),
            self.person("Eve", ("developer", self.blue)),
        )
        self.shelf = self.call(self.lea, "POST", "/api/shelves", {"team": self.red, "name": "Contracts"})["id"]

    def put(self, name="a.txt", data=b"first", who=None, **more):
        return self.call(
            who or self.lea,
            "POST",
            f"/api/shelves/{self.shelf}/items",
            {"name": name, "data": base64.b64encode(data).decode(), **more},
        )["id"]

    def body(self, who, item, version=""):
        return self.call(who, "GET", f"/api/shelf-items/{item}/content", {"version": version}).body

    def test_reading_and_changing_are_two_rights(self):
        item = self.put()
        self.assertEqual(self.body(self.max, item), b"first")
        for method, path, body in (
            ("PUT", f"/api/shelf-items/{item}", {"name": "b.txt"}),
            ("DELETE", f"/api/shelf-items/{item}", {}),
            ("POST", f"/api/shelves/{self.shelf}/items", {"text": "x"}),
            ("PUT", f"/api/shelves/{self.shelf}", {"name": "x"}),
        ):
            with self.assertRaises(Forbidden):
                self.call(self.max, method, path, body)
        for path in (f"/api/shelves/{self.shelf}", f"/api/shelf-items/{item}", f"/api/shelf-items/{item}/content"):
            with self.assertRaises(NotFound):
                self.call(self.eve, "GET", path)
        self.assertEqual(self.call(self.eve, "GET", "/api/shelves")["shelves"], [])
        self.assertEqual([s["may"] for s in self.call(self.max, "GET", "/api/shelves")["shelves"]], [False])

    def test_who_leaves_the_team_loses_it_at_the_next_request(self):
        item = self.put()
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("DELETE FROM memberships WHERE person_id=?", (self.max.id,))
        with self.assertRaises((NotFound, Forbidden)):
            self.body(self.people.actor(self.max.id), item)

    def test_each_change_keeps_the_version_before_it(self):
        item = self.put()
        put = lambda text, version: self.call(
            self.lea, "PUT", f"/api/shelf-items/{item}", {"text": text, "name": "a.txt", "version": version}
        )
        put("second", 1)
        with self.assertRaises(Conflict):
            put("lost", 1)
        for n in range(2, 25):
            put(f"text {n + 1}", n)
        self.assertEqual((self.body(self.max, item), self.body(self.max, item, "20")), (b"text 25", b"text 20"))
        found = self.call(self.max, "GET", f"/api/shelf-items/{item}")
        self.assertEqual((found["version"], len(found["versions"]), found["text"]), (25, 20, "text 25"))
        for gone in ("1", "x", "9" * 30):
            with self.assertRaises(NotFound):
                self.body(self.max, item, gone)
        with access.acting_as(access.SYSTEM):
            self.app.store.clean(time.time() + 9 * 86400)
            self.assertEqual(self.app.db.one("SELECT count(*) AS n FROM stored")["n"], 21)

    def test_deleted_can_come_back_and_then_goes_for_good(self):
        item = self.put()
        self.call(self.lea, "DELETE", f"/api/shelf-items/{item}")
        with self.assertRaises(NotFound):
            self.body(self.max, item)
        with self.assertRaisesRegex(Conflict, "not empty"):
            self.call(self.lea, "DELETE", f"/api/shelves/{self.shelf}")
        self.assertEqual(
            [i["name"] for i in self.call(self.max, "GET", f"/api/shelves/{self.shelf}")["removed"]], ["a.txt"]
        )
        self.call(self.lea, "POST", f"/api/shelf-items/{item}/restore")
        self.assertEqual(self.body(self.max, item), b"first")
        self.call(self.lea, "DELETE", f"/api/shelf-items/{item}")
        self.assertEqual(
            (self.app.part("shelves").clean(), self.app.part("shelves").clean(time.time() + 31 * 86400)),
            ({"removed": 0}, {"removed": 1}),
        )
        self.call(self.lea, "DELETE", f"/api/shelves/{self.shelf}")
        with access.acting_as(access.SYSTEM):
            self.assertEqual(self.app.db.one("SELECT count(*) AS n FROM stored")["n"], 0)

    def test_a_copy_of_something_own_and_the_way_back(self):
        with access.acting_as(self.lea):
            file = self.app.files.add("mine.txt", b"my words")["id"]
            document = self.app.day.keep({"kind": "document", "title": "Notes", "content": {"text": "# Notes"}})["id"]
        with access.acting_as(self.eve):
            foreign = self.app.files.add("eve.txt", b"hers")["id"]
        for given, name in (({"file": file}, "mine.txt"), ({"document": document}, "Notes.md")):
            self.assertEqual(self.call(self.lea, "POST", f"/api/shelves/{self.shelf}/items", given)["name"], name)
        with self.assertRaises(NotFound):
            self.call(self.lea, "POST", f"/api/shelves/{self.shelf}/items", {"file": foreign})
        item = self.put("report.txt", b"numbers")
        self.call(self.max, "POST", f"/api/shelf-items/{item}/own")
        with access.acting_as(self.max):
            self.assertEqual([f["name"] for f in self.app.files.list()], ["report.txt"])

    def test_what_goes_in_is_checked(self):
        with self.assertRaisesRegex(AppError, "Take it out"):
            self.put(data=b"password: Sommer2026!")
        with self.assertRaises(Sensitive):
            self.put(data=b"4111 1111 1111 1111")
        item = self.put(data=b"4111 1111 1111 1111", sure=True)
        with self.assertRaisesRegex(AppError, "same kind"):
            self.call(
                self.lea,
                "PUT",
                f"/api/shelf-items/{item}",
                {"data": base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 40).decode(), "name": "a.png", "version": 1},
            )
        name = self.call(self.lea, "GET", f"/api/shelf-items/{self.put('../../etc/passwd.txt')}")["name"]
        self.assertEqual(name, "passwd.txt")
        with access.acting_as(access.LOCAL_PERSON):
            other = self.app.part("shelves").add(self.blue, "Theirs")["id"]
        with self.assertRaises(NotFound):
            self.call(self.lea, "PUT", f"/api/shelf-items/{item}", {"shelf": other})
        with self.assertRaises(NotFound):
            self.call(self.lea, "POST", "/api/shelves", {"team": self.blue, "name": "x"})

    def test_the_ai_finds_and_reads_them(self):
        if not self.app.db.shared:
            self.skipTest("one person has no team")
        self.put("travel.txt", b"Trains are booked by Ann. " * 50 + b"Flights need a yes of the manager.")
        with access.acting_as(self.max):
            find = self.app.looks["team_files"].find
            self.assertIn("travel.txt", find(self.app, {"text": "flights"})[0][0].text)
            self.assertIn("need a yes of the manager", find(self.app, {"name": "travel", "text": "flights"})[0][0].text)
        with access.acting_as(self.eve):
            self.assertEqual(find(self.app, {"text": "flights"})[1], 0)

    def test_a_hold_keeps_what_the_team_deletes(self):
        if not self.app.db.shared:
            self.skipTest("the database of the server keeps the copies")
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute(
                "INSERT INTO holds(id,number,kind,target,name,reason,state,by_id,by_name,created) VALUES('h',1,'team',?,'Red','r','counts','x','x',1)",
                (self.red,),
            )
        item = self.put(data=b"evidence")
        self.call(self.lea, "PUT", f"/api/shelf-items/{item}", {"text": "clean", "name": "a.txt", "version": 1})
        self.call(self.lea, "DELETE", f"/api/shelf-items/{item}")
        self.app.part("shelves").clean(time.time() + 31 * 86400)
        self.app.store.clean(time.time() + 40 * 86400)
        with access.acting_as(access.SYSTEM):
            kept = {r["stored_id"] for r in self.app.db.rows("SELECT stored_id FROM held_copies")}
        self.assertEqual({self.app.store.get(k) for k in kept}, {b"evidence", b"clean"})
