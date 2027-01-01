# SPDX-License-Identifier: AGPL-3.0-only
"""Nothing changes outside this PC until the person confirms the exact change.

An approval is stored with its full content, works once and expires after ten minutes.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable

from . import access
from .db import Database, new_id
from .errors import AppError, Conflict
from .history import log

LIFETIME = 600


class Approvals:
    def __init__(self, db: Database):
        self.db = db
        self.handlers: dict[str, Callable[[dict], dict]] = {}

    def accept(self, kind: str, right: str, function: Callable[[dict], dict]) -> None:
        """For modules: a new kind of change, the permission it needs, and what happens after the person has confirmed it."""
        access.APPROVAL_RIGHTS[kind], self.handlers[kind] = right, function

    def ask(self, kind: str, summary: str, payload: dict, team: str) -> dict:
        if kind not in self.handlers:
            raise AppError("Unknown action.")
        ticket = {"id": new_id(), "summary": summary, "expires": time.time() + LIFETIME}
        with self.db.write() as db:
            db.execute(
                "INSERT INTO approvals(id,kind,payload,summary,expires,created,person_id,team_id) VALUES(?,?,?,?,?,?,?,?)",
                (
                    ticket["id"],
                    kind,
                    json.dumps(payload),
                    summary,
                    ticket["expires"],
                    time.time(),
                    access.current().id,
                    team,
                ),
            )
            log(db, "approval.asked", summary, "waiting", team, ticket["id"])
        return ticket

    def confirm(self, ticket_id: str) -> dict:
        with self.db.write() as db:
            self.db.lock(db, "approvals", ticket_id)  # so that it runs once, also with several servers
            row = db.execute(
                "SELECT * FROM approvals WHERE id=? AND person_id=?", (ticket_id, access.current().id)
            ).fetchone()
            if not row or row["status"] != "waiting":
                raise Conflict("This request was already used. Review the change again.")
            if row["kind"] not in self.handlers:
                raise Conflict("The part of AstraForge that does this is not in this copy.")
            right = access.APPROVAL_RIGHTS[row["kind"]]
            access.require(right, row["team_id"])
            if row["expires"] < time.time():
                db.execute("UPDATE approvals SET status='expired' WHERE id=?", (ticket_id,))
                expired = True
            else:
                expired = False
                db.execute("UPDATE approvals SET status='running' WHERE id=?", (ticket_id,))
        if expired:
            raise Conflict("This request expired. Review the change again.")
        try:
            with access.acting_as(access.current(), (right,)):
                result = self.handlers[row["kind"]](json.loads(row["payload"]))
        except Exception as exc:
            self._close(row, "failed", str(exc) if isinstance(exc, AppError) else "failed")
            raise
        self._close(row, "done", "done")
        return result

    def _close(self, row, status: str, result: str) -> None:
        with self.db.write() as db:
            db.execute("UPDATE approvals SET status=? WHERE id=?", (status, row["id"]))
            log(db, "approval.confirmed", row["summary"], result, row["team_id"], row["id"])
