# SPDX-License-Identifier: AGPL-3.0-only
"""Work that runs outside a web request.

A worker holds a job for a short time and keeps renewing it. If the worker dies, the time runs out and another
worker takes the job. So a job can start twice, and every handler must be safe to repeat.
"""

from __future__ import annotations

import json
import random
import threading
import time
import traceback
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from pathlib import Path

from . import access, monitor
from .db import Database, new_id
from .errors import AppError, NotFound, ServiceError
from .history import log

HOLD, ATTEMPTS, KEEP = 60, 6, 7 * 86400
DAY = 86400


class Jobs:
    def __init__(self, db: Database, person: Callable[[str], access.Actor | None]):
        """`person` turns a stored id into someone with today's rights, or None when they may no longer act."""
        self.db, self.person = db, person
        self.handlers: dict[str, Callable[[dict, str], dict | None]] = {}
        self.schedules: dict[str, int] = {}
        self.failed = lambda kind, place, side: None  # set by the app: counts unexpected errors
        self.added = threading.Event()
        self.every("jobs.clean", DAY, lambda payload, job: self._clean())

    def every(self, kind: str, seconds: int, handler: Callable[[dict, str], dict | None]) -> None:
        self.handlers[kind], self.schedules[kind] = handler, seconds

    def add(self, kind: str, payload: dict, once: str | None = None, delay: float = 0, db=None) -> str | None:
        """Returns the job id, or None when a job with the same `once` text exists already. With `db` it belongs to that write."""
        if kind not in self.handlers:
            raise ValueError(f"No handler for {kind}")
        job, now = new_id(), time.time()
        with nullcontext(db) if db else self.db.write() as db:
            added = db.execute(
                "INSERT INTO jobs(id,kind,payload,person_id,needed,once,run_after,created,trace) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (
                    job,
                    kind,
                    json.dumps(payload),
                    access.current().id,
                    " ".join(access.needed()),
                    once,
                    now + delay,
                    now,
                    monitor.trace(),
                ),
            ).rowcount
        self.added.set()
        return job if added else None

    def status(self, job: str) -> dict:
        """People see only the jobs that they started."""
        row = self.db.one("SELECT status,result,error FROM jobs WHERE id=? AND person_id=?", job, access.current().id)
        if not row:
            raise NotFound("That job no longer exists.")
        return {
            "status": row["status"],
            "result": json.loads(row["result"]) if row["result"] else None,
            "error": row["error"],
        }

    def dead(self) -> list[dict]:
        with access.acting_as(access.SYSTEM):  # the route needs app.manage; the list shows no content
            return self.db.rows(
                "SELECT id,kind,error,attempts,created,finished FROM jobs WHERE status='dead' ORDER BY finished DESC LIMIT 200"
            )

    def retry(self, job: str) -> None:
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            row = db.execute(
                "UPDATE jobs SET status='waiting',attempts=0,run_after=?,error=NULL WHERE id=? AND status='dead' RETURNING kind",
                (time.time(), job),
            ).fetchone()
            if not row:
                raise NotFound("That job is not on the list any more.")
        with self.db.write() as db:
            log(db, "job.retried", row["kind"], item=job)
        self.added.set()

    def plan(self) -> None:
        """Adds one job for each schedule and time slot, however many servers ask."""
        with access.acting_as(access.SYSTEM):
            for kind, seconds in self.schedules.items():
                self.add(kind, {}, once=f"{kind}:{int(time.time() // seconds)}")

    def claim(self) -> dict | None:
        now, holder = time.time(), new_id()
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            row = db.execute(
                f"""SELECT * FROM jobs WHERE (status='waiting' AND run_after<=?) OR (status='running' AND held_until<?)
                                 ORDER BY run_after, created LIMIT 1{self.db.skip_locked}""",
                (now, now),
            ).fetchone()
            if not row:
                return None
            if row["attempts"] >= ATTEMPTS:  # it took its worker down every time
                db.execute(
                    "UPDATE jobs SET status='dead',error=?,finished=?,holder=NULL WHERE id=?",
                    ("The worker stopped each time it ran this.", now, row["id"]),
                )
                return None
            db.execute(
                "UPDATE jobs SET status='running',attempts=attempts+1,holder=?,held_until=? WHERE id=?",
                (holder, now + HOLD, row["id"]),
            )
            return {**dict(row), "holder": holder, "attempts": row["attempts"] + 1}

    def run(self, job: dict) -> None:
        """The log lines of a job carry the trace of the request that started it."""
        with monitor.within(job["trace"]):
            started = time.monotonic()
            result = self._run(job)
            seconds = time.monotonic() - started
            monitor.measures.took(
                "astraforge_job_seconds", "Time that jobs took", seconds, kind=job["kind"], result=result
            )
            monitor.event(
                "job",
                "info" if result == "done" else "warning",
                kind=job["kind"],
                result=result,
                attempts=job["attempts"],
                seconds=round(seconds, 3),
            )

    def _run(self, job: dict) -> str:
        person = access.SYSTEM if job["person_id"] == access.SYSTEM.id else self.person(job["person_id"])
        try:
            with self._held(job):
                if person is None:
                    raise AppError("The person who started this no longer has access.")
                if (
                    job["kind"] not in self.handlers
                ):  # a module was left out. Its work can be started again when it is back
                    raise AppError("The part of AstraForge that does this is not in this copy.")
                with access.acting_as(person, tuple(job["needed"].split())):
                    for permission in access.needed():
                        access.require(permission)  # rights may have changed since the job was added
                    result = self.handlers[job["kind"]](json.loads(job["payload"]), job["id"])
            self._finish(job, "done", result=json.dumps(result) if result is not None else None)
            return "done"
        except OSError:
            return self._again(job, "A connection failed.")
        except AppError as exc:
            upstream = getattr(exc, "upstream_status", None)
            if isinstance(exc, ServiceError) and (upstream is None or upstream >= 500 or upstream == 429):
                return self._again(job, str(exc))
            self._finish(job, "dead", error=str(exc))  # trying again cannot help
            return "dead"
        except Exception as exc:
            place = traceback.extract_tb(exc.__traceback__)[-1]
            where = f"{Path(place.filename).name}:{place.lineno}"
            self.failed(type(exc).__name__, where, "job")
            return self._again(job, f"{type(exc).__name__} at {where}")

    def _again(self, job: dict, error: str) -> str:
        if job["attempts"] >= ATTEMPTS:
            self._finish(job, "dead", error=error)
            return "dead"
        wait = min(10 * 4 ** (job["attempts"] - 1), 3600) * random.uniform(0.8, 1.2)
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute(
                "UPDATE jobs SET status='waiting',run_after=?,error=?,holder=NULL WHERE id=? AND holder=?",
                (time.time() + wait, error[:500], job["id"], job["holder"]),
            )
        return "again"

    def _finish(self, job: dict, status: str, result: str | None = None, error: str | None = None) -> None:
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute(
                "UPDATE jobs SET status=?,result=?,error=?,finished=?,holder=NULL WHERE id=? AND holder=?",
                (status, result, error and error[:500], time.time(), job["id"], job["holder"]),
            )

    @contextmanager
    def _held(self, job: dict):
        """Renews the hold while the work runs."""
        stop = threading.Event()

        def renew() -> None:
            while not stop.wait(HOLD / 4):
                try:
                    with access.acting_as(access.SYSTEM), self.db.write() as db:
                        if not db.execute(
                            "UPDATE jobs SET held_until=? WHERE id=? AND holder=?",
                            (time.time() + HOLD, job["id"], job["holder"]),
                        ).rowcount:
                            return
                except Exception:
                    continue  # the database may be back before the hold ends

        keeper = threading.Thread(target=renew, daemon=True)
        keeper.start()
        try:
            yield
        finally:
            stop.set()
            keeper.join()

    def _clean(self) -> None:
        with self.db.write() as db:
            db.execute("DELETE FROM jobs WHERE status='done' AND finished<?", (time.time() - KEEP,))


class Worker:
    def __init__(
        self,
        jobs: Jobs,
        count: int = 2,
        allowed: Callable[[], bool] = lambda: True,
        beat: Callable[[], None] = lambda: None,
    ):
        """`allowed` says whether this server may work now. `beat` tells the others that it runs."""
        self.jobs, self.allowed, self.beat, self.stopping = jobs, allowed, beat, threading.Event()
        self.threads = [threading.Thread(target=self._loop, args=(n == 0,), daemon=True) for n in range(count)]

    def start(self) -> None:
        for thread in self.threads:
            thread.start()

    def stop(self, seconds: float) -> None:
        """Takes no new job and waits for the open ones. What does not finish is taken over later."""
        self.stopping.set()
        self.jobs.added.set()
        end = time.monotonic() + seconds
        for thread in self.threads:
            thread.join(max(0, end - time.monotonic()))

    def _loop(self, planner: bool) -> None:
        planned = 0.0
        while not self.stopping.is_set():
            try:
                if planner and (not planned or time.monotonic() - planned > 60):
                    self.beat()
                    if self.allowed():
                        self.jobs.plan()
                    planned = time.monotonic()
                if not self.allowed():
                    self.stopping.wait(2)
                    continue
                self.jobs.added.clear()
                job = self.jobs.claim()
                if job:
                    self.jobs.run(job)
                else:
                    self.jobs.added.wait(2)
            except Exception as exc:
                monitor.event("worker", "error", error=type(exc).__name__)
                self.stopping.wait(5)
