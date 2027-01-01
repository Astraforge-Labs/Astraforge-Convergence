# SPDX-License-Identifier: AGPL-3.0-only
"""Server edition: notices who tries what they may not do, and slows down whoever asks too much.

Both are counted in memory, so that a flood of requests never becomes a flood of writes. Once a minute the refusals go into the history.
"""

from __future__ import annotations

import os
import threading
import time

from . import access
from .errors import AppError
from .history import log

HOUR, MANY, SEARCHING = (
    3600,
    30,
    100,
)  # refusals, and records that do not exist, within an hour before administrators hear of it


def per_minute(env=os.environ) -> int:
    try:
        return max(60, int(env.get("ASTRAFORGE_REQUESTS_PER_MINUTE") or 600))
    except ValueError:
        raise SystemExit("ASTRAFORGE_REQUESTS_PER_MINUTE needs a number.") from None


class TooFast(AppError):
    status = 429

    def __init__(self, wait: int):
        super().__init__(f"Too many requests in a short time. Try again in {wait} seconds.")
        self.wait = wait


class Guard:
    def __init__(self, db, people, notices):
        self.db, self.people, self.notices, self.limit, self.lock = db, people, notices, per_minute(), threading.Lock()
        self.hits: dict[str, tuple[int, int]] = {}  # who, the minute, and how many
        self.noted: dict[
            tuple[str, str], list
        ] = {}  # person and request: name, how many new ones, and when they were written last
        self.tries: dict[str, list] = {}  # person: name, hour, refused, not found, told

    def pass_(self, who: str) -> None:
        """Counts one request. Raises when this person, token or address has used up the minute."""
        now = time.time()
        minute = int(now // 60)
        with self.lock:
            if len(self.hits) > 20000:
                self.hits = {k: v for k, v in self.hits.items() if v[0] == minute}
            last, count = self.hits.get(who, (minute, 0))
            count = count + 1 if last == minute else 1
            self.hits[who] = minute, count
        if count > self.limit:
            raise TooFast(int(60 - now % 60) + 1)

    def refused(self, person: access.Actor, route: str, missing: bool = False) -> None:
        """`missing`: the record does not exist, or not for this person. Both look the same, and only the number matters."""
        hour = int(time.time() // HOUR)
        with self.lock:
            tries = self.tries.setdefault(person.id, [person.name, hour, 0, 0, False])
            if tries[1] != hour:
                tries[1:] = [hour, 0, 0, False]
            tries[3 if missing else 2] += 1
            if not missing and (len(self.noted) < 5000 or (person.id, route) in self.noted):
                self.noted.setdefault((person.id, route), [person.name, 0, 0.0])[1] += 1

    def write(self) -> dict:
        """One event for each person and request in an hour, and one message to the administrators."""
        now, events, told = time.time(), [], []
        with self.lock:
            for key, note in list(self.noted.items()):
                if note[1] and note[2] < now - HOUR:
                    events.append((*key, note[0], note[1]))
                    note[1:] = [0, now]
                elif not note[1] and note[2] < now - HOUR:
                    del self.noted[key]
            for person, t in list(self.tries.items()):
                if t[1] < int(now // HOUR) - 1:
                    del self.tries[person]
                elif not t[4] and (t[2] >= MANY or t[3] >= SEARCHING):
                    t[4] = True
                    told.append((person, t[0], t[2], t[3]))
        for person, route, name, count in events:
            with access.acting_as(access.Actor(person, name, {})), self.db.write() as db:
                log(db, "access.refused", route, f"{count} {'time' if count == 1 else 'times'}")
        for person, name, refused, missing in told:
            with access.acting_as(access.SYSTEM), self.db.write() as db:
                people = {p["id"] for p in self.people.who_can("org.manage", access.EVERYWHERE, db)}
                self.notices.say(
                    db,
                    access.EVERYWHERE,
                    people,
                    "refused",
                    f"{name} was refused {refused} times and asked for {missing} things that are not there, within an hour",
                    "admin/history",
                    once=f"refused:{person}:{int(now // HOUR)}",
                    right="org.manage",
                )
        return {"events": len(events), "warnings": len(told)}
