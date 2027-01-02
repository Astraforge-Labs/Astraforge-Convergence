# SPDX-License-Identifier: AGPL-3.0-only
"""Tells open pages that something has changed, within a few seconds.

A page asks every three seconds for everything since a moment. The answer names only the kind of thing, such as "work", and never a
title or a person, and each row is compared with the rights of the person who asks now. One thread for each server reads what is new
from the database, so a page that asks costs no search. Short questions pass every proxy, and nothing has to be kept open.

When a page hears nothing, because this is off or the server is away, it works as before: it is read when someone opens it.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import deque

from . import access

EVERY, SETTLE, KEPT, LONG = (
    1.0,
    1.5,
    600,
    20_000,
)  # seconds between two looks, until a write is surely there, that are remembered, and rows
# the first part of an event of the history: the kind that pages know, and the right to hear of it
KINDS = {
    "task": ("work", "work.read"),
    "project": ("work", "work.read"),
    "sprint": ("work", "work.read"),
    "comment": ("work", "work.read"),
    "board": ("work", "work.read"),
    "file": ("work", "work.read"),
    "work": ("work", "work.read"),
    "release": ("releases", "pipeline.read"),
    "environment": ("releases", "pipeline.read"),
    "freeze": ("releases", "pipeline.read"),
    "change": ("changes", "work.read"),
    "issue": ("issues", "scan.read"),
    "exception": ("issues", "scan.read"),
    "scan": ("issues", "scan.read"),
    "shelf": ("files", "work.read"),
    "connection": ("connections", "connection.read"),
    "model": ("models", "model.read"),
    "application": ("applications", "application.read"),
    "goal": ("goals", "goal.run"),
    "request": ("requests", "app.use"),
}
QUIET = {"model.asked", "connection.read", "history.exported"}  # these change nothing that a page shows


class Live:
    def __init__(self, db, env=os.environ):
        self.db, self.on = db, env.get("ASTRAFORGE_LIVE", "").lower() not in ("no", "0", "false", "off")
        self.rows: deque = deque(
            maxlen=LONG
        )  # time, kind, right, team, item, people or None for everyone in the team, who did it
        self.start_, self.until, self.lock, self.stop_ = time.time(), 0.0, threading.Lock(), threading.Event()
        self.sources: list = []  # a module may add a function that gets two moments and returns such rows
        self.running = False

    # -- one thread that looks ---------------------------------------------------------------
    def start(self) -> None:
        if self.on and not self.running:
            self.running = True
            threading.Thread(target=self._run, name="live", daemon=True).start()

    def stop(self) -> None:
        self.stop_.set()

    def _run(self) -> None:
        while not self.stop_.wait(EVERY):
            try:
                self.look()
            except Exception as exc:  # the database may be away for a moment. The next look starts from the same place
                print(f"Live: {type(exc).__name__}", flush=True)
                self.stop_.wait(5)

    def look(self, now: float | None = None) -> int:
        """Reads what was written since the last look. The last moment waits, because a write may not be there yet."""
        until = (now or time.time()) - SETTLE
        since = self.until or until - 1
        with access.acting_as(access.SYSTEM):
            found = [
                (r["time"], *KINDS[r["event"].split(".")[0]], r["team_id"], r["item"], None, r["person_id"])
                for r in self.db.rows(
                    "SELECT time,event,team_id,item,person_id FROM activity WHERE time>? AND time<=? ORDER BY time LIMIT 5000",
                    since,
                    until,
                )
                if r["event"].split(".")[0] in KINDS and r["event"] not in QUIET
            ]
            found += [
                (r["created"], "notices", "app.use", "", "", frozenset((r["person_id"],)), "")
                for r in self.db.rows(
                    "SELECT created,person_id FROM notifications WHERE created>? AND created<=? LIMIT 5000",
                    since,
                    until,
                )
            ]
            for source in self.sources:
                found += source(since, until)
            items = {r[4] for r in found if r[4]}
            named: dict[str, set] = {}
            for part in _parts(
                sorted(items)
            ):  # confidential items: only the people on the list may know that something happened
                for n in self.db.rows(
                    f"SELECT item_id,person_id FROM named WHERE item_id IN ({','.join('?' * len(part))})",  # astraforge-ignore: python-sql-text only ? marks
                    *part,
                ):
                    named.setdefault(n["item_id"], set()).add(n["person_id"])
        found = [
            (*r[:5], frozenset(named[r[4]]) if r[4] in named else r[5], r[6]) for r in sorted(found, key=lambda r: r[0])
        ]
        with self.lock:
            self.rows.extend(found)
            while self.rows and self.rows[0][0] < until - KEPT:
                self.start_ = self.rows.popleft()[0]
            self.until = until
        return len(found)

    # -- what one page hears -------------------------------------------------------------------
    def since(self, moment) -> dict:
        """The kinds that changed for this person. Without a moment, only the place to begin."""
        try:
            moment = float(moment or 0)
            moment = moment if 0 <= moment < 1e11 else 0.0  # neither "nan" nor a year far away
        except (TypeError, ValueError):
            moment = 0.0
        if not self.on:
            return {"on": False}
        with self.lock:
            until, start = self.until or time.time(), self.start_
            new = []
            for r in reversed(self.rows):
                if r[0] <= moment:
                    break
                new.append(r)
        me, out = access.current(), set()
        mark = _mark(me)
        if not moment or moment > until + 60:
            return {"on": True, "at": until, "changed": [], "rights": mark}
        if moment < start - 5:  # this server does not remember that far
            return {"on": True, "at": until, "changed": ["all"], "rights": mark}
        for _, kind, right, team, _, people, who in new:
            if kind in out or who and who == me.id:  # the own page knows already what its person did
                continue
            if me.id in people if people is not None else me.can(right, team or access.EVERYWHERE):
                out.add(kind)
        return {"on": True, "at": max(until, moment), "changed": sorted(out), "rights": mark}


def _mark(person) -> str:
    """Another text after each change of what this person may do, so that an open page knows that it must read its menu again."""
    kept = [sorted((place, sorted(rights)) for place, rights in part.items()) for part in (person.rights, person.guest)]
    return hashlib.sha256(json.dumps(kept).encode()).hexdigest()[:16]


def _parts(items: list, size: int = 500):
    for at in range(0, len(items), size):
        yield items[at : at + size]
