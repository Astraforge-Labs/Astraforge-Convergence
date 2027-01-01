# SPDX-License-Identifier: AGPL-3.0-only
"""How long data stays. An organization sets it once for everyone, adds rules for a team or for sensitive data, and a daily job deletes what is older.

When several rules fit, the longest time counts. A legal hold is stronger than every rule. The preview asks the same question as the
job, so it names what the job would delete. The history of changes is not here. It cannot be shortened, because then nobody could
show that nothing was removed from it.
"""

from __future__ import annotations

import json
import time

from . import access
from .ai import SENSITIVITY
from .db import Database, new_id
from .errors import AppError
from .history import log

LONGEST, MOST = 3650, 200
# what it is, the shortest time that makes sense in days, and how the items are found: id, person, team, project and the time that counts
RULES = {
    "chats": (
        "Chats with the AI that nobody used since",
        7,
        "SELECT id,person_id,'' AS team,'' AS project,updated AS moment FROM conversations WHERE updated<?",
    ),
    "files": (
        "Files that people gave to a chat",
        7,
        "SELECT id,person_id,'' AS team,'' AS project,created AS moment FROM files WHERE created<?",
    ),
    "events": (
        "Events in personal calendars that are over",
        30,
        "SELECT id,person_id,'' AS team,'' AS project,ends AS moment FROM events WHERE ends<?",
    ),
    "todos": (
        "To-dos that are done",
        7,
        "SELECT id,person_id,'' AS team,'' AS project,done AS moment FROM todos WHERE done IS NOT NULL AND done<?",
    ),
    "tickets": (
        "Tickets that are done and that nobody changed since",
        90,
        "SELECT t.id,'' AS person_id,p.team_id AS team,t.project_id AS project,t.updated AS moment FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.stage=3 AND t.updated<?",
    ),
    "shared": (
        "Shared documents that nobody changed since",
        30,
        "SELECT id,person_id,team_id AS team,'' AS project,updated AS moment FROM made WHERE shared=1 AND updated<?",
    ),
    "messages": (
        "Messages in Astra Talk",
        7,
        "SELECT id,person_id,'' AS team,talk_id AS project,created AS moment FROM talk_messages WHERE created<?",
    ),
    "usage": ("Who used which AI model, and how much", 32, ""),
    "answers": ("Decided requests for a second person", 90, ""),
}
TABLE = {
    "chats": "conversations",
    "files": "files",
    "events": "events",
    "todos": "todos",
    "tickets": "tasks",
    "shared": "made",
    "messages": "talk_messages",
}
WHOLE = {
    "usage": ("ai_usage", "time<?"),
    "answers": ("seconds", "state<>'asked' AND created<?"),
}  # these hold nothing of a team
LEVELS = ("chats", "tickets")  # only of these the app knows how sensitive they are
ALWAYS = {
    "Messages in the app": "90 days",
    "What was deleted, in the bin": "30 days",
    "Scans": "the last 10 of each branch",
    "Finished background work": "7 days",
    "Sign-ins": "until they end",
    "History of changes": "forever, because it is sealed",
    "Issues, releases and their evidence": "until someone deletes them",
}


class Keep:
    def __init__(self, db: Database, jobs, files, unknown=lambda: "confidential"):
        self.db, self.files, self.unknown = (
            db,
            files,
            unknown,
        )  # `unknown` says what data without a set sensitivity counts as
        jobs.every("keep.clean", 86400, lambda payload, job: self.clean())

    def days(self) -> dict[str, int]:
        """Zero means that there is no rule, which is how it starts."""
        saved = json.loads(self.db.setting("keep_days", "{}"))
        return {k: int(saved.get(k, 0)) for k in RULES}

    def special(self) -> list[dict]:
        """Rules for one team or one level. Here zero means forever."""
        return json.loads(self.db.setting("keep_rules", "[]"))

    def show(self) -> dict:
        days = self.days()
        return {
            "rules": [
                {"id": k, "name": name, "least": least, "days": days[k], "team": k in TABLE, "level": k in LEVELS}
                for k, (name, least, _) in RULES.items()
            ],
            "always": ALWAYS,
            "space": self.files.limit() // 1024 // 1024,
            "special": self.special(),
            "levels": list(SENSITIVITY[1:]),
        }

    def _checked(self, data: dict) -> tuple[dict, list[dict]]:
        old, special = self.days(), data.get("special", self.special())
        try:
            new = {k: int(data.get(k, old[k]) or 0) for k in RULES}
        except (TypeError, ValueError):
            raise AppError("Enter a number of days.") from None
        for k, (name, least, _) in RULES.items():
            if new[k] and not least <= new[k] <= LONGEST:
                raise AppError(f"{name}: use {least} to {LONGEST} days, or 0 for no end.")
        if not isinstance(special, list) or len(special) > MOST or not all(isinstance(r, dict) for r in special):
            raise AppError(f"Use up to {MOST} rules.")
        teams, rules = {t["id"] for t in self.db.rows("SELECT id FROM teams")}, []
        for r in special:
            what, team, level = str(r.get("what") or ""), str(r.get("team") or ""), str(r.get("level") or "")
            if (
                what not in TABLE
                or team
                and team not in teams
                or level
                and (level not in SENSITIVITY[1:] or what not in LEVELS)
                or not (team or level)
            ):
                raise AppError("Each rule needs what it is for, and a team or a sensitivity that this can have.")
            try:
                days = int(r.get("days") or 0)
            except (TypeError, ValueError):
                raise AppError("Enter a number of days.") from None
            if days and not RULES[what][1] <= days <= LONGEST:
                raise AppError(f"{RULES[what][0]}: use {RULES[what][1]} to {LONGEST} days, or 0 to keep it forever.")
            rules.append(
                {
                    "id": str(r.get("id") or "")[:32] or new_id(),
                    "what": what,
                    "team": team,
                    "level": level,
                    "days": days,
                }
            )
        return new, rules

    def save(self, data: dict) -> dict:
        old, before, (new, rules) = self.days(), self.special(), self._checked(data)
        space = self.files.limit() // 1024 // 1024
        if data.get("space") not in (None, ""):
            self.files.set_space(data["space"])
        self.db.set_setting("keep_days", json.dumps(new))
        self.db.set_setting("keep_rules", json.dumps(rules))
        with self.db.write() as db:
            log(
                db,
                "keep.changed",
                "How long data stays",
                before={k: old[k] for k in RULES if old[k] != new[k]}
                | ({"rules for a team or a level": len(before)} if before != rules else {}),
                after={k: new[k] for k in RULES if old[k] != new[k]}
                | ({"rules for a team or a level": len(rules)} if before != rules else {})
                | ({"space for files in MB": now} if (now := self.files.limit() // 1024 // 1024) != space else {}),
            )
        return self.show()

    # -- what is past its time ---------------------------------------------------------------
    def _held(self) -> tuple[set, set, set]:
        rows = self.db.rows("SELECT id,kind,target FROM holds WHERE ended IS NULL")
        named = {k: {r["target"] for r in rows if r["kind"] == k} for k in ("person", "team", "project")}
        for team in named["team"]:
            named["person"] |= {
                r["person_id"]
                for r in self.db.rows(
                    "SELECT person_id FROM memberships WHERE team_id=? UNION SELECT p.person_id FROM hold_people p JOIN holds h ON h.id=p.hold_id WHERE h.target=? AND h.ended IS NULL",
                    team,
                    team,
                )
            }
        return named["person"], named["team"], named["project"]

    def _level(self, what: str, item: dict) -> str:
        """The most sensitive thing that a chat holds, or the sensitivity of the application of a ticket."""
        if what == "tickets":
            row = self.db.one(
                "SELECT a.sensitivity FROM projects p JOIN applications a ON a.id=p.application_id WHERE p.id=?",
                item["project"],
            )
            found = [row["sensitivity"] if row else "unknown"]
        else:
            found = [
                level
                for r in self.db.rows("SELECT work FROM messages WHERE conversation_id=? AND work<>''", item["id"])
                for level in json.loads(r["work"]).get("levels", [])
            ] or ["public"]
        return max((self.unknown() if level == "unknown" else level for level in found), key=SENSITIVITY.index)

    def due(self, what: str, days: dict, rules: list[dict], now: float) -> list[str]:
        """The ids that go. The job and the preview both ask here."""
        own = [r for r in rules if r["what"] == what]
        times = [d for d in (days[what], *(r["days"] for r in own)) if d]
        if not times:
            return []
        people, teams, projects = self._held()
        members: dict[str, set] = {}
        if any(r["team"] for r in own):
            for m in self.db.rows("SELECT person_id,team_id FROM memberships"):
                members.setdefault(m["person_id"], set()).add(m["team_id"])
        gone = []
        if what == "messages" and people:  # a message to someone on hold stays too
            projects = projects | {
                r["talk_id"]
                for r in self.db.rows("SELECT talk_id,person_id FROM talk_members")
                if r["person_id"] in people
            }
        for item in self.db.rows(RULES[what][2], now - min(times) * 86400):
            if item["person_id"] in people or item["team"] in teams or item["project"] in projects:
                continue
            where, level = {item["team"]} if item["team"] else members.get(item["person_id"], set()), None
            fits = [days[what]] if days[what] else []
            for r in own:
                if r["team"] and r["team"] not in where:
                    continue
                if r["level"]:
                    level = level or self._level(what, item)
                    if r["level"] != level:
                        continue
                fits.append(r["days"])
            if fits and 0 not in fits and item["moment"] < now - max(fits) * 86400:
                gone.append(item["id"])
        return gone

    def preview(self, data: dict) -> dict:
        """What the job would delete now with these rules. Nothing is saved, and nobody sees whose it is."""
        (days, rules), now = self._checked(data), time.time()
        with access.acting_as(access.SYSTEM):
            found = {k: len(self.due(k, days, rules, now)) for k in TABLE}
            found |= {
                k: self.db.one(
                    f"SELECT count(*) AS n FROM {table} WHERE {where}",  # astraforge-ignore: python-sql-text our own table names
                    now - days[k] * 86400,
                )["n"]
                if days[k]
                else 0
                for k, (table, where) in WHOLE.items()
            }
            held = self.db.one("SELECT count(*) AS n FROM holds WHERE ended IS NULL")["n"]
        return {"gone": [{"id": k, "name": RULES[k][0], "count": n} for k, n in found.items() if n], "holds": held}

    def clean(self, now: float | None = None) -> dict:
        """A job of the system. Only numbers go into the history."""
        now, gone = now or time.time(), {}
        with access.acting_as(access.SYSTEM):
            days, rules = self.days(), self.special()
            for what, table in TABLE.items():
                for item in (due := self.due(what, days, rules, now)):
                    with self.db.write() as db:  # each on its own, so that a long list holds up nobody
                        if what == "chats":
                            db.execute("DELETE FROM files WHERE conversation_id=?", (item,))
                        db.execute(
                            f"DELETE FROM {table} WHERE id=?",  # astraforge-ignore: python-sql-text our own table names
                            (item,),
                        )
                if days[what] or any(r["what"] == what for r in rules):
                    gone[what] = len(due)
            for what, (table, where) in WHOLE.items():
                if days[what]:
                    with self.db.write() as db:
                        gone[what] = db.execute(
                            f"DELETE FROM {table} WHERE {where}",  # astraforge-ignore: python-sql-text our own table names
                            (now - days[what] * 86400,),
                        ).rowcount
            if any(gone.values()):
                with self.db.write() as db:
                    log(db, "keep.cleaned", "Data past its time", ", ".join(f"{n} {k}" for k, n in gone.items() if n))
            self.files.store.clean(now)
        return gone
