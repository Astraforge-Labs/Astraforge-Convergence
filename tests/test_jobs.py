# SPDX-License-Identifier: AGPL-3.0-only
import threading
import time
from unittest.mock import patch

from astraforge import access, jobs
from astraforge.access import Actor
from astraforge.errors import AppError, NotFound, ServiceError
from tests.support import AppCase


class JobTests(AppCase):
    def setUp(self):
        super().setUp()
        self.jobs, self.ran = self.app.jobs, []
        self.jobs.handlers["work"] = lambda payload, job: self.ran.append(payload) or {"ok": payload}

    def row(self, job):
        with access.acting_as(access.SYSTEM):
            return self.app.db.one("SELECT * FROM jobs WHERE id=?", job)

    def next(self):
        job = self.jobs.claim()
        if job:
            self.jobs.run(job)
        return job

    def due(self, job):
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("UPDATE jobs SET run_after=0,held_until=0 WHERE id=?", (job,))

    def test_a_job_runs_and_returns_its_result(self):
        job = self.jobs.add("work", {"n": 1})
        self.assertEqual(self.jobs.status(job)["status"], "waiting")
        self.next()
        self.assertEqual(self.jobs.status(job), {"status": "done", "result": {"ok": {"n": 1}}, "error": None})
        self.assertIsNone(self.next())

    def test_many_workers_run_each_job_once(self):
        for n in range(30):
            self.jobs.add("work", {"n": n})
        worker = jobs.Worker(self.jobs, 6)
        worker.start()
        for _ in range(6000):  # up to a minute, for a slow computer
            if len(self.ran) >= 30:
                break
            time.sleep(0.01)
        worker.stop(5)
        self.assertEqual(sorted(p["n"] for p in self.ran), list(range(30)))

    def test_a_dead_workers_job_is_taken_over_and_its_late_result_is_ignored(self):
        job = self.jobs.add("work", {"n": 1})
        lost = self.jobs.claim()  # this worker stops here
        self.assertIsNone(self.jobs.claim())
        self.due(job)
        second = self.jobs.claim()
        self.assertEqual(second["attempts"], 2)
        self.jobs._finish(lost, "dead", error="late")
        self.assertEqual(self.row(job)["status"], "running")
        self.jobs.run(second)
        self.assertEqual(self.row(job)["status"], "done")

    def test_a_long_job_keeps_its_hold(self):
        self.jobs.handlers["slow"] = lambda payload, job: time.sleep(0.5)
        self.jobs.add("slow", {})
        with patch.object(jobs, "HOLD", 0.2):
            job = self.jobs.claim()
            thread = threading.Thread(target=self.jobs.run, args=(job,))
            thread.start()
            for _ in range(8):
                time.sleep(0.05)
                self.assertIsNone(self.jobs.claim())
            thread.join()

    def test_a_service_failure_is_tried_again_with_growing_waits_then_listed(self):
        def fail(payload, job):
            raise ServiceError("The service is down.")

        self.jobs.handlers["work"] = fail
        job, waits = self.jobs.add("work", {}), []
        for _ in range(jobs.ATTEMPTS):
            before = time.time()
            self.next()
            waits.append(self.row(job)["run_after"] - before)
            self.due(job)
        self.assertEqual(self.row(job)["status"], "dead")
        self.assertTrue(all(a < b for a, b in zip(waits[:4], waits[1:5])), waits)
        self.assertEqual([d["error"] for d in self.jobs.dead()], ["The service is down."])
        self.jobs.handlers["work"] = lambda payload, job: None
        self.jobs.retry(job)
        self.next()
        self.assertEqual((self.row(job)["status"], self.jobs.dead()), ("done", []))
        with self.assertRaises(NotFound):
            self.jobs.retry(job)

    def test_a_clear_refusal_is_not_repeated_and_crashes_hide_their_text(self):
        def refuse(payload, job):
            raise AppError("That repository does not exist.")

        def missing(payload, job):
            raise ServiceError("Not found there.", 404)

        def crash(payload, job):
            raise RuntimeError("key=abc")

        self.jobs.handlers |= {"refuse": refuse, "crash": crash, "missing": missing}
        third = self.jobs.add("missing", {})
        self.next()
        self.assertEqual(self.row(third)["status"], "dead")
        first, second = self.jobs.add("refuse", {}), self.jobs.add("crash", {})
        self.next(), self.next()
        self.assertEqual(self.jobs.status(first)["error"], "That repository does not exist.")
        self.assertNotIn("abc", self.row(second)["error"])
        self.assertIn("RuntimeError at test_jobs.py", self.row(second)["error"])

    def test_a_job_that_kills_its_worker_does_not_go_on_for_ever(self):
        job = self.jobs.add("work", {})
        for _ in range(jobs.ATTEMPTS):
            self.assertIsNotNone(self.jobs.claim())
            self.due(job)
        self.assertIsNone(self.jobs.claim())
        self.assertEqual(self.row(job)["status"], "dead")

    def test_a_schedule_adds_one_job_for_each_time_slot(self):
        self.jobs.every("hourly", 3600, lambda payload, job: self.ran.append(access.current().id))
        with patch.object(jobs.time, "time", return_value=1_800_000_000.0):
            self.jobs.plan(), self.jobs.plan()
        with patch.object(jobs.time, "time", return_value=1_800_003_600.0):
            self.jobs.plan()
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM jobs WHERE kind='hourly'").fetchone()[0], 2)
            db.execute("UPDATE jobs SET run_after=0")
        while self.next():
            pass
        self.assertEqual(self.ran, ["system", "system"])

    def test_a_person_sees_only_their_own_jobs_and_acts_with_their_own_rights(self):
        asha = Actor("asha", "Asha", {"t": frozenset({"scan.run"})})
        self.jobs.person = {"asha": asha}.get
        self.jobs.handlers["who"] = lambda payload, job: {
            "id": access.current().id,
            "may": access.current().can("work.edit"),
        }
        with access.acting_as(asha):
            job = self.jobs.add("who", {})
        with self.assertRaises(NotFound):
            self.jobs.status(job)
        self.next()
        with access.acting_as(asha):
            self.assertEqual(self.jobs.status(job)["result"], {"id": "asha", "may": False})
            gone = self.jobs.add("who", {})
        self.jobs.person = lambda person: None
        self.next()
        self.assertIn("no longer has access", self.row(gone)["error"])

    def test_a_repeated_scan_job_stores_one_scan(self):
        self.app.github.commit = lambda *args: {"sha": "a" * 40}
        connection = self.app.connectors.save("github", "", {"token": "t"})["id"]
        with (
            patch("astraforge.cops.zip_files", return_value=[("a.py", b"x = eval(y)\n")]),
            patch("astraforge.cops.check_dependencies", return_value=[]),
        ):
            self.app.github.archive = lambda *args: b""
            for _ in range(2):
                self.app.jobs.handlers["scan"]({"connection": connection, "repo": "o/r", "branch": "main"}, "job-1")
        self.assertEqual([s["id"] for s in self.app.cops.scans()], ["job-1"])
