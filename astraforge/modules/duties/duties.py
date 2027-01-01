# SPDX-License-Identifier: AGPL-3.0-only
"""A duty has an owner, a rhythm and a next day. It reminds before, says when it is late, and keeps the proof of each time."""

from __future__ import annotations

import datetime
import re
import time

from ... import access
from ...db import new_id
from ...errors import AppError, NotFound
from ...history import log

SOON, GONE = 14, "That duty does not exist any more."
# what a company does again and again: kind, title, days between two times, what to do
COMPANY = (
    (
        "restore",
        "Try a restore of the backup",
        180,
        "Restore the newest backup on another machine and write down how long it took.",
    ),
    ("keys", "Replace the master key", 365, "docs/SERVER.md, Replace the master key."),
    ("accounts", "Look at service accounts and tokens", 90, "Remove those that nobody needs."),
    ("rescue", "Try the way in when no administrator can sign in", 180, "docs/ADMIN.md, When something happens."),
    ("policy", "Look at the rules for AI, data and retention", 365, "Are they still what the company wants?"),
)
TEAM = (
    (
        "access",
        "Review who has access",
        90,
        "It is done by itself when a review of this team is finished under Evidence.",
    ),
)
KINDS = {k for k, *_ in (*COMPANY, *TEAM)} | {"other"}


def day(value, empty: bool = False) -> str:
    value = str(value or "").strip()
    if empty and not value:
        return ""
    try:
        return (
            datetime.date.fromisoformat(value).isoformat()
            if re.fullmatch(r"\d{4}-\d\d-\d\d", value)
            else datetime.date.fromisoformat("no")
        )
    except ValueError:
        raise AppError("Enter a real date.") from None


class Duties:
    def __init__(self, app):
        self.app, self.db, self.people, self.notices = app, app.db, app.people, app.notices

    @staticmethod
    def today(more: int = 0) -> str:
        return (datetime.date.today() + datetime.timedelta(days=more)).isoformat()

    @staticmethod
    def mine(person) -> dict:
        """For the card on Home. The id is one that this server made."""
        return {"me": re.sub(r"[^\w-]", "", person.id), "soon": Duties.today(SOON)}

    # -- who ----------------------------------------------------------------------------------
    def person(self, team: str, wanted) -> tuple[str, str]:
        """Someone who works in this place. An empty value means the person who asks."""
        me = access.current()
        if not wanted or wanted == me.id:
            return me.id, me.name
        found = next((p for p in self.people.who_can("app.use", team) if p["id"] == wanted), None)
        if not found:
            raise NotFound("That person does not work there.")
        return found["id"], found["name"]

    def place(self, wanted) -> str:
        if wanted == access.EVERYWHERE:
            access.require("access.review", access.EVERYWHERE)
            return access.EVERYWHERE
        return access.team_for_new("access.review", wanted)

    def _row(self, db, duty: str, manage: bool = False) -> dict:
        row, me = db.execute("SELECT * FROM duties WHERE id=?", (duty,)).fetchone(), access.current()
        may = row and (
            me.can("access.review", row["team_id"])
            or not manage
            and (row["owner_id"] == me.id or me.can("history.read", row["team_id"]))
        )
        if not may:
            raise NotFound(GONE)
        return dict(row)

    # -- lists -----------------------------------------------------------------------------------
    def page(self) -> dict:
        me, today = access.current(), self.today()
        teams = sorted(me.teams("access.review") | me.teams("history.read"))
        where = (
            "1=1"
            if access.EVERYWHERE in teams
            else f"(team_id IN ({','.join('?' * len(teams))}) OR owner_id=?)"
            if teams
            else "owner_id=?"
        )
        rows = self.db.rows(
            f"SELECT * FROM duties WHERE {where} ORDER BY CASE WHEN next='' THEN 1 ELSE 0 END,next,title LIMIT 500",  # astraforge-ignore: python-sql-text only ? marks are added
            *([] if access.EVERYWHERE in teams else [*teams, me.id]),
        )
        last = {}
        if rows:
            for d in self.db.rows(
                f"SELECT duty_id,person,note,time FROM duty_done WHERE duty_id IN ({','.join('?' * len(rows))}) ORDER BY time",  # astraforge-ignore: python-sql-text only ? marks are added
                *(r["id"] for r in rows),
            ):
                last[d["duty_id"]] = d
        names = {t["id"]: t["name"] for t in self.db.rows("SELECT id,name FROM teams")}
        out = [
            {
                **{k: r[k] for k in ("id", "kind", "title", "note", "every", "next", "owner", "owner_id")},
                "team": r["team_id"],
                "place": "The whole company" if r["team_id"] == access.EVERYWHERE else names.get(r["team_id"], ""),
                "own": r["owner_id"] == me.id,
                "late": bool(r["next"]) and r["next"] < today,
                "may": me.can("access.review", r["team_id"]),
                "last": f"{datetime.date.fromtimestamp(last[r['id']]['time'])} by {last[r['id']]['person']}"
                if r["id"] in last
                else "",
                "proof": last[r["id"]]["note"] if r["id"] in last else "",
            }
            for r in rows
        ]
        steps = self.db.rows(
            "SELECT s.id,s.title,s.about,s.due,l.name,l.kind FROM steps s LEFT JOIN step_lists l ON l.id=s.list_id WHERE s.owner_id=? AND s.done IS NULL ORDER BY s.due",
            me.id,
        )
        asked = self.db.rows(
            "SELECT id,title,audit,asked_by,created FROM audit_items WHERE owner_id=? AND kind='question' AND answered IS NULL ORDER BY created",
            me.id,
        )
        return {"duties": out, "steps": [{**s, "late": s["due"] < today} for s in steps], "questions": asked}

    # -- changing ------------------------------------------------------------------------------------
    def save(self, data: dict, duty: str | None = None) -> dict:
        title, note = " ".join(str(data.get("title") or "").split())[:160], str(data.get("note") or "").strip()[:1000]
        try:
            every = int(data.get("every") or 0)
        except (TypeError, ValueError):
            every = -1
        if not title or not 0 <= every <= 1100:
            raise AppError("Enter a title, and how many days lie between two times.")
        next_ = day(data.get("next") or self.today(every or 30))
        with self.db.write() as db:
            if duty:
                row = self._row(db, duty, manage=True)
                owner = self.person(row["team_id"], data.get("owner") or row["owner_id"])
                db.execute(
                    "UPDATE duties SET title=?,note=?,every=?,next=?,owner_id=?,owner=?,told=CASE WHEN next=? THEN told ELSE '' END WHERE id=?",
                    (title, note, every, next_, *owner, next_, duty),
                )
                team = row["team_id"]
            else:
                team, duty = self.place(data.get("team")), new_id()
                owner = self.person(team, data.get("owner"))
                self._insert(db, duty, team, "other", title, note, every, next_, owner)
            log(
                db,
                "duty.saved",
                title,
                f"every {every} days, {owner[1]}",
                "" if team == access.EVERYWHERE else team,
                duty,
            )
            if owner[0] != access.current().id:
                self.notices.own(db, {owner[0]}, "duty", title, "duties", f"Until {next_}")
        return {"id": duty}

    @staticmethod
    def _insert(db, duty, team, kind, title, note, every, next_, owner) -> None:
        db.execute(
            "INSERT INTO duties(id,team_id,kind,title,note,every,next,owner_id,owner,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (duty, team, kind, title, note, every, next_, *owner, time.time()),
        )

    def usual(self, team) -> dict:
        """The duties that every company or team has, once. Dates and owners can be changed after that."""
        team, me = self.place(team), access.current()
        with self.db.write() as db:
            there = {r["kind"] for r in db.execute("SELECT kind FROM duties WHERE team_id=?", (team,)).fetchall()}
            for kind, title, every, note in COMPANY if team == access.EVERYWHERE else TEAM:
                if kind not in there:
                    self._insert(
                        db, new_id(), team, kind, title, note, every, self.today(min(every, 30)), (me.id, me.name)
                    )
            log(db, "duty.saved", "The usual duties", "", "" if team == access.EVERYWHERE else team)
        return {"usual": len(there | {k for k, *_ in (COMPANY if team == access.EVERYWHERE else TEAM)})}

    def remove(self, duty: str) -> None:
        with self.db.write() as db:
            row = self._row(db, duty, manage=True)
            db.execute("DELETE FROM duties WHERE id=?", (duty,))
            log(
                db,
                "duty.removed",
                row["title"],
                team="" if row["team_id"] == access.EVERYWHERE else row["team_id"],
                item=duty,
            )

    def done(self, duty: str, note) -> dict:
        note = str(note or "").strip()[:2000]
        with self.db.write() as db:
            row = self._row(db, duty)
            me = access.current()
            if row["owner_id"] != me.id and not me.can("access.review", row["team_id"]):
                raise NotFound(GONE)
            if not note:
                raise AppError("Write in a few words what you did and what came out. An auditor reads it.")
            return {"next": self._done(db, row, note)}

    def _done(self, db, row: dict, note: str) -> str:
        now, next_ = time.time(), self.today(row["every"]) if row["every"] else ""
        db.execute(
            "INSERT INTO duty_done VALUES(?,?,?,?,?,?)",
            (new_id(), row["id"], row["next"], access.current().name, note, now),
        )
        db.execute("UPDATE duties SET next=?,told='' WHERE id=?", (next_, row["id"]))
        log(
            db,
            "duty.done",
            row["title"],
            note[:200],
            "" if row["team_id"] == access.EVERYWHERE else row["team_id"],
            row["id"],
        )
        return next_

    def reviewed(self, team: str) -> None:
        """A finished access review is the proof of this duty."""
        with self.db.write() as db:
            for row in db.execute("SELECT * FROM duties WHERE team_id=? AND kind='access'", (team,)).fetchall():
                self._done(db, dict(row), "An access review was finished. It stands under Evidence.")

    # -- time ------------------------------------------------------------------------------------------
    def look(self) -> int:
        """Every hour as the system. Each message goes out once: two weeks before, on the day, and when it is late."""
        told, today, now = 0, self.today(), time.time()
        with access.acting_as(access.SYSTEM):
            for r in self.db.rows("SELECT * FROM duties WHERE next<>'' AND next<=?", self.today(SOON)):
                stage = "late" if r["next"] < today else "today" if r["next"] == today else "soon"
                if stage in r["told"].split(","):
                    continue
                with self.db.write() as db:
                    others = (
                        {p["id"] for p in self.people.who_can("access.review", r["team_id"], db)}
                        if stage == "late"
                        else set()
                    )
                    told += self.notices.own(
                        db,
                        {r["owner_id"]} | others,
                        "duty",
                        r["title"],
                        "duties",
                        f"Late since {r['next']}, {r['owner']}" if stage == "late" else f"Until {r['next']}",
                    )
                    db.execute("UPDATE duties SET told=? WHERE id=?", (f"{r['told']},{stage}".strip(","), r["id"]))
            names = {t["id"]: t["name"] for t in self.db.rows("SELECT id,name FROM teams")}
            for m in self.db.rows(
                """SELECT m.*,p.name,r.name AS role FROM memberships m JOIN people p ON p.id=m.person_id JOIN roles r ON r.id=m.role_id
                                     WHERE p.status='active' AND m.ends>? AND m.ends<?""",
                now,
                now + SOON * 86400,
            ):
                where, until = names.get(m["team_id"], "every team"), datetime.date.fromtimestamp(m["ends"]).isoformat()
                once = f"ends:{m['person_id']}:{m['team_id']}:{m['role_id']}:{int(m['ends'])}"
                with self.db.write() as db:
                    told += self.notices.own(
                        db,
                        {m["person_id"]},
                        "duty",
                        f"Your role {m['role']} in {where} ends on {until}",
                        "teams",
                        "Ask whoever manages the team if you still need it",
                        once,
                    )
                    who = {p["id"] for p in self.people.who_can("team.manage", m["team_id"], db)} - {m["person_id"]}
                    told += self.notices.own(
                        db,
                        who,
                        "duty",
                        f"The role {m['role']} of {m['name']} in {where} ends on {until}",
                        "teams",
                        "Give it again if it is still needed",
                        once + ":manager",
                    )
            for t in (
                self.db.rows(
                    "SELECT id,person_id,name,expires FROM api_tokens WHERE expires>? AND expires<?",
                    now,
                    now + 7 * 86400,
                )
                if self.db.shared
                else []
            ):
                with self.db.write() as db:
                    told += self.notices.own(
                        db,
                        {t["person_id"]},
                        "duty",
                        f"Your token {t['name']} ends on {datetime.date.fromtimestamp(t['expires'])}",
                        "settings/tokens",
                        "",
                        f"token:{t['id']}",
                    )
        return told

    # -- for an audit ---------------------------------------------------------------------------------------
    def record(self, team: str, starts: str, ends: str) -> list[dict]:
        """Each duty of this place, and each time that it was done between two days. A missed one is visible."""
        from_, until = (datetime.datetime.fromisoformat(d).timestamp() for d in (starts, ends))
        where, values = ("1=1", ()) if team == access.EVERYWHERE else ("team_id IN (?,'*')", (team,))
        rows = self.db.rows(
            f"SELECT * FROM duties WHERE {where} ORDER BY title",  # astraforge-ignore: python-sql-text our own text with ? marks
            *values,
        )
        return [
            {
                "duty": r["title"],
                "owner": r["owner"],
                "every_days": r["every"],
                "next": r["next"],
                "late_today": bool(r["next"]) and r["next"] < self.today(),
                "done": [
                    {
                        "day": datetime.date.fromtimestamp(d["time"]).isoformat(),
                        "due": d["due"],
                        "by": d["person"],
                        "note": d["note"],
                    }
                    for d in self.db.rows(
                        "SELECT * FROM duty_done WHERE duty_id=? AND time>=? AND time<? ORDER BY time",
                        r["id"],
                        from_,
                        until + 86400,
                    )
                ],
            }
            for r in rows
        ]
