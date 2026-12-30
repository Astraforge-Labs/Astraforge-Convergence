# SPDX-License-Identifier: AGPL-3.0-only
"""How long personal data stays. An organization sets it once, and a daily job deletes what is older.

The history of changes is not here. It cannot be shortened, because then nobody could show that nothing was removed from it.
"""
from __future__ import annotations

import json
import time

from . import access
from .db import Database
from .errors import AppError
from .history import log

LONGEST = 3650
# what it is, the shortest time that makes sense in days, and what is deleted
RULES = {
    "chats": ("Chats with the AI that nobody used since", 7, ("DELETE FROM files WHERE conversation_id IN (SELECT id FROM conversations WHERE updated<?)", "DELETE FROM conversations WHERE updated<?")),
    "files": ("Files that people gave to a chat", 7, ("DELETE FROM files WHERE created<?",)),
    "events": ("Events in personal calendars that are over", 30, ("DELETE FROM events WHERE ends<?",)),
    "todos": ("To-dos that are done", 7, ("DELETE FROM todos WHERE done IS NOT NULL AND done<?",)),
    "usage": ("Who used which AI model, and how much", 32, ("DELETE FROM ai_usage WHERE time<?",)),
    "answers": ("Decided requests for a second person", 90, ("DELETE FROM seconds WHERE state<>'asked' AND created<?",)),
}
ALWAYS = {"Messages in the app": "90 days", "What was deleted, in the bin": "30 days", "Scans": "the last 10 of each branch", "Finished background work": "7 days",
          "Sign-ins": "until they end", "History of changes": "forever, because it is sealed", "Tickets, issues, releases and their evidence": "until someone deletes them"}


class Keep:
    def __init__(self, db: Database, jobs, files):
        self.db, self.files = db, files
        jobs.every("keep.clean", 86400, lambda payload, job: self.clean())

    def days(self) -> dict[str, int]:
        """Zero means forever, which is how it starts."""
        saved = json.loads(self.db.setting("keep_days", "{}"))
        return {k: int(saved.get(k, 0)) for k in RULES}

    def show(self) -> dict:
        days = self.days()
        return {"rules": [{"id": k, "name": name, "least": least, "days": days[k]} for k, (name, least, _) in RULES.items()], "always": ALWAYS, "space": self.files.limit() // 1024 // 1024}

    def save(self, data: dict) -> dict:
        old = self.days()
        try:
            new = {k: int(data.get(k, old[k]) or 0) for k in RULES}
        except (TypeError, ValueError):
            raise AppError("Enter a number of days.") from None
        for k, (name, least, _) in RULES.items():
            if new[k] and not least <= new[k] <= LONGEST:
                raise AppError(f"{name}: use {least} to {LONGEST} days, or 0 for no end.")
        space = self.files.limit() // 1024 // 1024
        if data.get("space") not in (None, ""):
            self.files.set_space(data["space"])
        self.db.set_setting("keep_days", json.dumps(new))
        with self.db.write() as db:
            log(db, "keep.changed", "How long data stays", before={k: old[k] for k in RULES if old[k] != new[k]}, after={k: new[k] for k in RULES if old[k] != new[k]} | ({"space for files in MB": now} if (now := self.files.limit() // 1024 // 1024) != space else {}))
        return self.show()

    def clean(self, now: float | None = None) -> dict:
        """A job of the system. Only numbers go into the history."""
        now, gone = now or time.time(), {}
        with access.acting_as(access.SYSTEM):
            for name, days in self.days().items():
                if days:
                    with self.db.write() as db:
                        gone[name] = sum(db.execute(query, (now - days * 86400,)).rowcount for query in RULES[name][2])
            if any(gone.values()):
                with self.db.write() as db:
                    log(db, "keep.cleaned", "Data past its time", ", ".join(f"{n} {k}" for k, n in gone.items() if n))
            self.files.store.clean(now)
        return gone
