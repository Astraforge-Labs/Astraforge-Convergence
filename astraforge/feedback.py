# SPDX-License-Identifier: AGPL-3.0-only
"""Feedback inside the app, and a list of unexpected errors without any content.

Nothing leaves this server. When an administrator wants to tell the project, AstraForge only prepares a text, and the
person sends it from their own browser after reading it.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from urllib.parse import urlencode

from . import __version__, access
from .db import Database, new_id
from .errors import AppError, Conflict, NotFound
from .history import log

KINDS = ("idea", "problem", "praise")
STATES = ("new", "planned", "working", "done", "declined")
SAYS = {
    "new": "Open again",
    "planned": "Planned",
    "working": "Someone works on it",
    "done": "Done",
    "declined": "Not planned",
}
PROJECT = "https://github.com/Astraforge-Labs/Astraforge-Convergence/issues/new"
SCRIPTS = {p.name for p in Path(__file__).parent.rglob("web/**/*.js")}
GONE = "That feedback does not exist any more."
BROWSER_TYPES = {
    "Error",
    "TypeError",
    "RangeError",
    "ReferenceError",
    "SyntaxError",
    "URIError",
    "EvalError",
    "AggregateError",
    "DOMException",
    "ApiError",
}
KEEP, GROUPS, BY_PERSON = 30 * 86400, 500, 20
NAME, PLACE = re.compile(r"[A-Z][A-Za-z]{2,60}"), re.compile(r"[\w-]{1,60}\.(?:py|js):\d{1,6}")


class Feedback:
    def __init__(self, db: Database, notices=None):
        self.db, self.notices = db, notices
        # what can become of an idea: words, a function that lists the places for this person, and one that takes the idea there. Modules add their own
        self.takers: dict[str, tuple] = {}

    def list(self) -> list[dict]:
        me, admin = access.current(), access.current().can("app.manage")
        rows = self.db.rows(
            """SELECT f.*,(SELECT count(*) FROM feedback_votes v WHERE v.feedback_id=f.id) AS votes,(SELECT count(*) FROM feedback_votes v WHERE v.feedback_id=f.id AND v.person_id=?) AS voted
                               FROM feedback f WHERE f.hidden=0 OR ?=1 OR f.person_id=? ORDER BY votes DESC,f.created DESC LIMIT 500""",
            me.id,
            int(admin),
            me.id,
        )
        return [
            {
                **{k: r[k] for k in ("id", "kind", "title", "text", "state", "answer", "created", "votes")},
                "place": r["place"] if admin or r["person_id"] == me.id else "",
                "voted": bool(r["voted"]),
                "own": r["person_id"] == me.id,
                "hidden": bool(r["hidden"]),
                "author": r["author"] if admin else "",
                "version": r["version"] if admin else "",
            }
            for r in rows
        ]

    def add(self, data: dict) -> dict:
        kind, title, text = (
            data.get("kind"),
            " ".join(str(data.get("title") or "").split())[:200],
            str(data.get("text") or "").strip()[:5000],
        )
        if kind not in KINDS or not title:
            raise AppError("Choose a kind and enter a title.")
        me, made = access.current(), new_id()
        with self.db.write() as db:
            if (
                db.execute(
                    "SELECT count(*) AS n FROM feedback WHERE person_id=? AND created>?", (me.id, time.time() - 86400)
                ).fetchone()["n"]
                >= 30
            ):
                raise AppError("That is enough for today. Thank you.")
            db.execute(
                "INSERT INTO feedback(id,person_id,author,kind,title,text,version,created) VALUES(?,?,?,?,?,?,?,?)",
                (made, me.id, me.name, kind, title, text, __version__, time.time()),
            )
            db.execute("INSERT INTO feedback_votes VALUES(?,?)", (made, me.id))
            log(db, "feedback.added", title, item=made)
            if self.notices and self.db.shared:
                self.notices.wait(
                    db,
                    access.EVERYWHERE,
                    "app.manage",
                    f"{'Idea' if kind == 'idea' else 'Feedback'}: {title}",
                    "settings/feedback",
                )
        return {"id": made}

    def _row(self, db, feedback: str):
        row = db.execute("SELECT * FROM feedback WHERE id=?", (feedback,)).fetchone()
        me = access.current()
        if not row or row["hidden"] and row["person_id"] != me.id and not me.can("app.manage"):
            raise NotFound(GONE)
        return row

    def vote(self, feedback: str, on: bool) -> None:
        with self.db.write() as db:
            self._row(db, feedback)
            if on:
                db.execute(
                    "INSERT INTO feedback_votes VALUES(?,?) ON CONFLICT DO NOTHING", (feedback, access.current().id)
                )
            else:
                db.execute(
                    "DELETE FROM feedback_votes WHERE feedback_id=? AND person_id=?", (feedback, access.current().id)
                )

    def review(self, feedback: str, data: dict) -> None:
        if data.get("state") not in STATES:
            raise AppError("Choose a state.")
        with self.db.write() as db:
            row = self._row(db, feedback)
            db.execute(
                "UPDATE feedback SET state=?,answer=?,hidden=? WHERE id=?",
                (data["state"], str(data.get("answer") or "").strip()[:2000], int(bool(data.get("hidden"))), feedback),
            )
            log(db, "feedback.reviewed", row["title"], data["state"], item=feedback)
            if not data.get("hidden") and (data["state"], str(data.get("answer") or "").strip()) != (
                row["state"],
                row["answer"],
            ):
                self._hear(db, row, data["state"], str(data.get("answer") or "").strip())

    def _hear(self, db, row, state: str, text: str = "") -> None:
        """The author and everyone who voted."""
        if self.notices and self.db.shared:
            people = {row["person_id"]} | {
                v["person_id"]
                for v in db.execute("SELECT person_id FROM feedback_votes WHERE feedback_id=?", (row["id"],)).fetchall()
            }
            self.notices.own(
                db, people, "idea", row["title"], "settings/feedback", f"{SAYS[state]}. {text}".strip(". ")[:300]
            )

    # -- from an idea to the work -------------------------------------------------------------
    def ways(self, feedback: str) -> list[dict]:
        with self.db.read() as db:
            self._row(db, feedback)
        return [
            {"id": name, "title": title, "places": places}
            for name, (title, find, _) in self.takers.items()
            if (places := find())
        ]

    def work(self, feedback: str, way: str, to: str) -> dict:
        """The text of an idea becomes the text of a ticket and nothing more. It orders nothing."""
        with self.db.read() as db:
            row = dict(self._row(db, feedback))
            row["votes"] = db.execute(
                "SELECT count(*) AS n FROM feedback_votes WHERE feedback_id=?", (feedback,)
            ).fetchone()["n"]
        if row["place"]:
            raise Conflict("This is work already.")
        if way not in self.takers or to not in {p[0] for p in self.takers[way][1]()}:
            raise NotFound("That place does not exist any more.")
        place, task = self.takers[way][2](row, to)
        with self.db.write() as db:
            db.execute(
                "UPDATE feedback SET place=?,task_id=?,state=CASE WHEN state='new' THEN 'planned' ELSE state END WHERE id=?",
                (place, task, feedback),
            )
            log(db, "feedback.reviewed", row["title"], "became work", item=feedback)
            if row["state"] == "new":
                self._hear(db, row, "planned")
        return {"place": place}

    def moved(self, db, task, event: str, more: dict) -> None:
        """Inside the write that moved a ticket: the idea behind it follows, and everyone who wanted it hears."""
        row = (
            db.execute("SELECT * FROM feedback WHERE task_id=?", (task["id"],)).fetchone() if event == "moved" else None
        )
        now = row and db.execute("SELECT stage FROM tasks WHERE id=?", (task["id"],)).fetchone()
        state = now and {0: "planned", 3: "done"}.get(now["stage"], "working")
        if state and state != row["state"] and row["state"] != "declined":
            db.execute("UPDATE feedback SET state=? WHERE id=?", (state, row["id"]))
            if state in ("working", "done"):
                self._hear(db, row, state)

    def remove(self, feedback: str) -> None:
        with self.db.write() as db:
            row = self._row(db, feedback)
            if row["person_id"] != access.current().id:
                access.require("app.manage")
            db.execute("DELETE FROM feedback WHERE id=?", (feedback,))
            log(db, "feedback.removed", row["title"], item=feedback)

    def prepare(self, feedback: str) -> dict:
        """The text for the public project, without names. Nothing is sent from here."""
        with self.db.read() as db:
            row = self._row(db, feedback)
        body = f"{row['text']}\n\nKind: {row['kind']}\nVersion: {row['version']}"
        return {"title": row["title"], "body": body, "address": PROJECT}

    @staticmethod
    def link(data: dict) -> dict:
        return {
            "url": PROJECT
            + "?"
            + urlencode({"title": str(data.get("title") or "")[:200], "body": str(data.get("body") or "")[:5000]})
        }


class Errors:
    """Groups of unexpected errors: type, place, version, side, roles and how often. Never a message, a value or a name."""

    def __init__(self, db: Database, jobs):
        self.db, self.told = db, {}
        jobs.every("errors.clean", 86400, lambda payload, job: self.clean())

    def add(self, kind: str, place: str, side: str) -> None:
        """Never raises, because it is called while something else fails already."""
        kind = kind if NAME.fullmatch(kind or "") else "Error"
        place = place if PLACE.fullmatch(place or "") else "unknown"
        person = access.nobody_or_current()
        role = "administrator" if person.rights and person.can("app.manage") else "member" if person.rights else "none"
        hour = int(time.time() // 3600)
        try:
            with access.acting_as(access.SYSTEM), self.db.write() as db:
                known = db.execute(
                    "UPDATE app_errors SET count=count+1,last=? WHERE type=? AND place=? AND version=? AND side=? AND role=? AND hour=? RETURNING count",
                    (time.time(), kind, place, __version__, side, role, hour),
                ).fetchone()
                if not known and db.execute("SELECT count(*) AS n FROM app_errors").fetchone()["n"] < GROUPS * 48:
                    db.execute(
                        "INSERT INTO app_errors VALUES(?,?,?,?,?,?,1,?) ON CONFLICT DO NOTHING",
                        (kind, place, __version__, side, role, hour, time.time()),
                    )
        except Exception:
            return

    def from_browser(self, data: dict) -> None:
        """The page sends only a type and a place. Anything else is replaced, whatever it says."""
        person, now = access.current().id, int(time.time() // 60)
        minute, n = self.told.get(person, (now, 0))
        self.told = {k: v for k, v in self.told.items() if v[0] == now} | {person: (now, n + 1 if minute == now else 1)}
        if minute != now or n < BY_PERSON:
            kind, place = str(data.get("type") or ""), str(data.get("place") or "")
            self.add(
                kind if kind in BROWSER_TYPES else "Error",
                place if place.partition(":")[0] in SCRIPTS else "unknown",
                "browser",
            )

    def list(self) -> list[dict]:
        with access.acting_as(access.SYSTEM):
            return self.db.rows(
                "SELECT type,place,version,side,sum(count) AS count,min(hour)*3600 AS first,max(last) AS last,count(DISTINCT role) AS roles,max(CASE WHEN role='administrator' THEN 1 ELSE 0 END) AS admin FROM app_errors GROUP BY type,place,version,side ORDER BY max(last) DESC LIMIT 200"
            )

    def rate(self, since: float, until: float) -> float:
        """Errors in an hour, for the check of a rollout."""
        with access.acting_as(access.SYSTEM):
            n = self.db.one(
                "SELECT coalesce(sum(count),0) AS n FROM app_errors WHERE hour>=? AND hour<?",
                int(since // 3600),
                int(until // 3600) + 1,
            )["n"]
        return int(n) / max(1.0, int(until // 3600) + 1 - int(since // 3600))

    def clean(self) -> dict:
        with self.db.write() as db:
            return {
                "removed": db.execute(
                    "DELETE FROM app_errors WHERE hour<?", (int((time.time() - KEEP) // 3600),)
                ).rowcount
            }
