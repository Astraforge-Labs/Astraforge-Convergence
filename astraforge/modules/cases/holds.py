# SPDX-License-Identifier: AGPL-3.0-only
"""Legal hold: what belongs to a person, a team or a project cannot be deleted for good while it counts.

It counts from the first moment, because waiting for the second person would leave time to delete. When nobody agrees, it ends. The
copies are made by the database itself, see rowrules.py. People notice nothing and can go on deleting, unless they are told.
"""

from __future__ import annotations

import time

from ... import access
from ...db import new_id
from ...errors import AppError, Conflict, NotFound
from ...history import log

GONE = "That hold does not exist."
WHOLE = access.EVERYWHERE


def words(value, most: int, missing: str) -> str:
    text = str(value or "").strip()[:most]
    if not text:
        raise AppError(missing)
    return text


class Holds:
    def __init__(self, app):
        self.app, self.db = app, app.db
        app.second.handle("hold.start", ("case.manage",), lambda item, p: self._agree(item))
        app.second.handle("hold.end", ("case.manage",), lambda item, p: self._end(item))
        app.second.refused["hold.start"] = lambda item, p: self._drop(item, "nobody agreed")
        app.jobs.every("holds.look", 3600, lambda payload, job: {"ended": self.look()})

    # -- reading ----------------------------------------------------------------------
    def list(self) -> list[dict]:
        """Whoever is on hold and holds this right does not see it here, unless they were told."""
        me = access.require("case.manage").id
        with access.acting_as(access.SYSTEM):
            rows = self.db.rows("SELECT * FROM holds ORDER BY ended IS NOT NULL, number DESC LIMIT 500")
            kept = {
                r["id"]: r
                for r in self.db.rows("""SELECT h.id,count(*) AS n FROM holds h JOIN held_copies c ON (h.kind='person' AND c.person_id=h.target OR h.kind='project' AND c.project_id=h.target
                OR h.kind='team' AND (c.team_id=h.target OR c.person_id IN (SELECT person_id FROM hold_people p WHERE p.hold_id=h.id))) WHERE h.ended IS NULL GROUP BY h.id""")
            }
        return [
            {
                **{
                    k: r[k]
                    for k in (
                        "id",
                        "number",
                        "kind",
                        "name",
                        "reason",
                        "state",
                        "by_name",
                        "second",
                        "created",
                        "ended",
                        "ended_by",
                    )
                },
                "told": bool(r["tell"]),
                "kept": kept.get(r["id"], {"n": 0})["n"],
            }
            for r in rows
            if r["tell"] or not (r["kind"] == "person" and r["target"] == me)
        ]

    def _row(self, hold: str) -> dict:
        me = access.require("case.manage").id
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT * FROM holds WHERE id=?", hold)
        if not row or row["kind"] == "person" and row["target"] == me and not row["tell"]:
            raise NotFound(GONE)
        return row

    def _target(self, kind: str, target: str) -> str:
        table = {"person": "people", "team": "teams", "project": "projects"}.get(kind)
        if not table:
            raise AppError("Choose a person, a team or a project.")
        with access.acting_as(access.SYSTEM):
            row = self.db.one(
                f"SELECT name FROM {table} WHERE id=?",  # astraforge-ignore: python-sql-text one of three names from above
                target,
            )
        if not row:
            raise NotFound("That person, team or project does not exist.")
        return row["name"]

    # -- changing ------------------------------------------------------------------------
    def start(self, data: dict) -> dict:
        me = access.require("case.manage")
        kind, target, tell = str(data.get("kind") or ""), str(data.get("target") or ""), data.get("tell") is True
        name, reason, hold = (
            self._target(kind, target),
            words(data.get("reason"), 1000, "Write why. The second person reads it."),
            new_id(),
        )
        with access.acting_as(access.SYSTEM):
            if self.db.one("SELECT 1 AS ok FROM holds WHERE kind=? AND target=? AND ended IS NULL", kind, target):
                raise Conflict("There is a hold for this already.")
        waits = self.app.second.need(
            "hold.start",
            WHOLE,
            hold,
            "A legal hold",
            [f"{kind.capitalize()}: {name}", f"Why: {reason}", "They are told" if tell else "They are not told"],
            {"not_for": [target] if kind == "person" and not tell else []},
            strict=True,
        )
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            number = db.execute("SELECT coalesce(max(number),0)+1 AS n FROM holds").fetchone()["n"]
            db.execute(
                "INSERT INTO holds(id,number,kind,target,name,reason,state,tell,by_id,by_name,created) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    hold,
                    number,
                    kind,
                    target,
                    name,
                    reason,
                    "asked" if waits else "counts",
                    int(tell),
                    me.id,
                    me.name,
                    time.time(),
                ),
            )
            if kind == "team":  # who is in it now stays on hold, also after leaving the team
                db.execute(
                    "INSERT INTO hold_people(hold_id,person_id) SELECT DISTINCT ?,person_id FROM memberships WHERE team_id=?",
                    (hold, target),
                )
        with self.db.write() as db:  # no name here: whoever is on hold may be able to read the history
            log(db, "hold.started", f"Hold {number}", f"for a {kind}", item=hold)
        if not waits:
            self._tell(hold)
        return (
            {"id": hold, **(waits or {})}
            if not waits
            else {**waits, "id": hold, "message": "The hold counts from now on. " + waits["message"]}
        )

    def _agree(self, hold: str) -> dict:
        row = self._row(hold)
        if row["ended"]:
            raise Conflict("This hold has ended already.")
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("UPDATE holds SET state='counts' WHERE id=?", (hold,))
        with self.db.write() as db:
            name = access.current().name
            log(db, "hold.agreed", f"Hold {row['number']}", item=hold)
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("UPDATE holds SET second=? WHERE id=?", (name, hold))
        self._tell(hold)
        return {}

    def _tell(self, hold: str) -> None:
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT * FROM holds WHERE id=?", hold)
            if row["tell"]:
                people = (
                    {row["target"]}
                    if row["kind"] == "person"
                    else {
                        r["person_id"] for r in self.db.rows("SELECT person_id FROM hold_people WHERE hold_id=?", hold)
                    }
                )
                with self.db.write() as db:
                    self.app.notices.own(
                        db,
                        people,
                        "privacy",
                        "Your data is on legal hold. What you delete is kept until it ends",
                        "home",
                        once=f"hold:{hold}",
                    )

    def end(self, hold: str, reason) -> dict:
        row, reason = self._row(hold), words(reason, 1000, "Write why. The second person reads it.")
        if row["ended"] or row["state"] != "counts":
            raise Conflict(
                "This hold has ended already." if row["ended"] else "This hold still waits for a second person."
            )
        waits = self.app.second.need(
            "hold.end",
            WHOLE,
            hold,
            f"The end of hold {row['number']}",
            [
                f"{row['kind'].capitalize()}: {row['name']}",
                f"Why it began: {row['reason']}",
                f"Why it ends: {reason}",
                "What was kept only for it is deleted",
            ],
            {"not_for": [row["target"]] if row["kind"] == "person" and not row["tell"] else []},
            strict=True,
        )
        return waits or self._end(hold)

    def _end(self, hold: str) -> dict:
        if self._row(hold)["ended"]:
            raise Conflict("This hold has ended already.")
        self._drop(hold, "")
        return {}

    def _drop(self, hold: str, why: str) -> None:
        """Copies that no other hold needs go with it. Their content goes with the daily job for files."""
        name = access.current().name
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            row = db.execute("SELECT number,ended FROM holds WHERE id=?", (hold,)).fetchone()
            if not row or row["ended"]:
                return
            db.execute("UPDATE holds SET ended=?,ended_by=?,state='ended' WHERE id=?", (time.time(), name, hold))
            gone = (
                db.execute("DELETE FROM held_copies WHERE NOT on_hold(person_id,team_id,project_id)").rowcount
                if self.db.shared
                else 0
            )
        with self.db.write() as db:
            log(
                db,
                "hold.ended",
                f"Hold {row['number']}",
                "; ".join(filter(None, [why, f"{gone} kept copies deleted"])),
                item=hold,
            )

    def look(self) -> int:
        """A hold that nobody agreed to in time ends."""
        with access.acting_as(access.SYSTEM):
            late = self.db.rows(
                "SELECT id FROM holds h WHERE state='asked' AND created<? AND NOT EXISTS(SELECT 1 FROM seconds s WHERE s.kind='hold.start' AND s.item=h.id AND s.state='asked' AND s.expires>?)",
                time.time() - 3600,
                time.time(),
            )
            for row in late:
                self._drop(row["id"], "nobody agreed in time")
        return len(late)
