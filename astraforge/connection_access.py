# SPDX-License-Identifier: AGPL-3.0-only
"""Who may use a connection of a team. A click, the chat, an export and a job in the background all ask the same question here.

The role of a person says what they may do with connections at all. The list of a connection says who of them may use this one. Both
have to agree, so a list never gives more than a role, and a role is not enough for a connection with a list.
"""

from __future__ import annotations

import time

from . import access
from .db import Database, new_id
from .errors import AppError, Forbidden, NotFound
from .history import log

OPEN, LISTED, IDENTITY = (
    0,
    1,
    2,
)  # everyone with a fitting role in the team; only the list; the list and the IAM administrators
LEVELS = {"read": "Read", "change": "Read and change"}
MOST = 200


class ConnectionAccess:
    def __init__(self, db: Database):
        self.db = db
        self.second = None  # set by the app

    def join(self, second) -> None:
        self.second = second
        second.handle(
            "connection.access",
            ("risk.approve", "org.manage"),
            lambda item, p: self._write(item, p["guard"], p["entries"], p["by"]),
            "connection.manage",
        )

    # -- the question ----------------------------------------------------------------
    def mine(self) -> dict[str, str]:
        """What the lists say about this person today, by their name or through a role that they hold in that team."""
        if not self.db.shared:
            return {}
        now, me, found = time.time(), access.current().id, {}
        with access.acting_as(access.SYSTEM):
            rows = self.db.rows(
                """SELECT a.connection_id,a.level FROM connection_access a WHERE (a.ends IS NULL OR a.ends>?) AND (a.kind='person' AND a.who=? OR a.kind='role' AND EXISTS(
                     SELECT 1 FROM memberships m WHERE m.person_id=? AND m.role_id=a.who AND (m.ends IS NULL OR m.ends>?) AND m.team_id IN (a.team_id,'*',(SELECT division_id FROM teams WHERE id=a.team_id))))""",
                now,
                me,
                me,
                now,
            )
        for r in rows:
            if r["level"] == "change" or r["connection_id"] not in found:
                found[r["connection_id"]] = r["level"]
        return found

    def level(self, row: dict, mine: dict[str, str] | None = None) -> str:
        """ "change", "read" or nothing. Whether the role allows it at all is asked where the request comes in."""
        if not self.db.shared or row["personal"] or row["guard"] == OPEN:
            return "change"
        if row["guard"] == IDENTITY and access.current().can("connection.identity", row["team_id"]):
            return "change"
        return (self.mine() if mine is None else mine).get(row["id"], "")

    @staticmethod
    def manages(row: dict) -> bool:
        """Whoever sets up a connection sees its settings, and is not on its list because of that."""
        me, team = access.current(), row["team_id"]
        return (
            not row["personal"]
            and me.can("connection.manage", team)
            and (row["guard"] != IDENTITY or me.can("connection.identity", team))
        )

    # -- the list ----------------------------------------------------------------------
    def _row(self, connection: str) -> dict:
        row = self.db.one("SELECT id,name,team_id,guard,personal FROM connections WHERE id=?", connection)
        access.reach(row and row["team_id"], "connection.read", (), "That connection no longer exists.")
        if not self.db.shared:
            raise AppError("Only you use this copy. A list of people belongs to the server edition.")
        if row["personal"]:
            raise AppError("This connection belongs to one person, and nobody else can use it.")
        if not self.manages(row):
            raise (Forbidden(access.REFUSED) if self.level(row) else NotFound("That connection no longer exists."))
        return row

    def show(self, connection: str) -> dict:
        row = self._row(connection)
        entries = self.db.rows(
            "SELECT kind,who,level,ends FROM connection_access WHERE connection_id=? ORDER BY kind DESC,created",
            connection,
        )
        roles = {r["id"]: r["name"] for r in self.db.rows("SELECT id,name FROM roles ORDER BY lower(name)")}
        people = self._people(row["team_id"])
        return {
            "id": row["id"],
            "name": row["name"],
            "guard": row["guard"],
            "levels": LEVELS,
            "entries": [
                {**e, "name": (roles if e["kind"] == "role" else people).get(e["who"], "Somebody who left")}
                for e in entries
            ],
            "roles": [[i, n] for i, n in roles.items()],
            "people": sorted(([i, n] for i, n in people.items()), key=lambda p: p[1].lower()),
        }

    def _people(self, team: str) -> dict[str, str]:
        """Everyone who works in this team or everywhere. Somebody from outside gets a role there first."""
        return {
            r["id"]: r["name"]
            for r in self.db.rows(
                "SELECT DISTINCT p.id,p.name FROM people p JOIN memberships m ON m.person_id=p.id WHERE p.status='active' AND m.team_id IN (?,'*',(SELECT division_id FROM teams WHERE id=?)) AND (m.ends IS NULL OR m.ends>?)",
                team,
                team,
                time.time(),
            )
        }

    def _checked(self, team: str, entries: list) -> list[dict]:
        roles, people, found = {r["id"] for r in self.db.rows("SELECT id FROM roles")}, self._people(team), {}
        if not isinstance(entries, list) or len(entries) > MOST:
            raise AppError(f"At most {MOST} entries.")
        for e in entries:
            kind, who, level, ends = (
                (e.get(k) for k in ("kind", "who", "level", "ends")) if isinstance(e, dict) else [None] * 4
            )
            if (
                level not in LEVELS
                or kind not in ("role", "person")
                or who not in (roles if kind == "role" else people)
            ):
                raise AppError("Choose a role or a person of this team, and what they may do.")
            if ends is not None and (not isinstance(ends, (int, float)) or ends <= time.time()):
                raise AppError("Choose an end date in the future.")
            found[kind, who] = {"kind": kind, "who": who, "level": level, "ends": ends}
        return list(found.values())

    def save(self, connection: str, guard, entries: list) -> dict:
        """Whoever would get more for themselves with this needs a second person."""
        row = self._row(connection)
        guard = IDENTITY if row["guard"] == IDENTITY else LISTED if guard else OPEN
        entries = self._checked(row["team_id"], entries) if guard else []
        if self.second and self._gains(row, guard, entries):
            waits = self.second.need(
                "connection.access",
                row["team_id"],
                connection,
                f"{access.current().name} gets access to {row['name']}",
                ["They ask for themselves", *self._said(guard, entries)],
                {"guard": guard, "entries": entries, "by": access.current().id},
            )
            if waits:
                return {"id": connection, **waits}
        self._write(connection, guard, entries, access.current().id)
        return {"id": connection}

    def _write(self, connection: str, guard: int, entries: list[dict], by: str) -> None:
        """A second person who agrees may not see the connection, so the rows are written by the app, and the history names the person."""
        now, me = time.time(), access.current()
        with access.acting_as(access.SYSTEM):
            row, said = (
                self.db.one("SELECT name,team_id FROM connections WHERE id=?", connection),
                self._said(guard, entries),
            )
            if not row:
                raise NotFound("That connection no longer exists.")
            with self.db.write() as db:
                db.execute("DELETE FROM connection_access WHERE connection_id=?", (connection,))
                db.executemany(
                    "INSERT INTO connection_access(id,connection_id,team_id,kind,who,level,ends,by_id,created) VALUES(?,?,?,?,?,?,?,?,?)",
                    [
                        (new_id(), connection, row["team_id"], e["kind"], e["who"], e["level"], e["ends"], by, now)
                        for e in entries
                    ],
                )
                db.execute("UPDATE connections SET guard=? WHERE id=?", (guard, connection))
                with access.acting_as(me):
                    log(
                        db,
                        "connection.access",
                        row["name"],
                        team=row["team_id"],
                        item=connection,
                        after={"who": "; ".join(said)[:1000]},
                    )

    def _gains(self, row: dict, guard: int, entries: list[dict]) -> bool:
        before, me = self.level(row), access.current()
        if before == "change" or guard == OPEN:
            return before != "change"
        with access.acting_as(access.SYSTEM):
            roles = {
                r["role_id"]
                for r in self.db.rows(
                    "SELECT role_id FROM memberships WHERE person_id=? AND team_id IN (?,'*',(SELECT division_id FROM teams WHERE id=?)) AND (ends IS NULL OR ends>?)",
                    me.id,
                    row["team_id"],
                    row["team_id"],
                    time.time(),
                )
            }
        gets = {e["level"] for e in entries if (e["kind"] == "person" and e["who"] == me.id) or e["who"] in roles}
        return "change" in gets or bool(gets) and not before

    def _said(self, guard: int, entries: list[dict]) -> list[str]:
        if guard == OPEN:
            return ["Everyone in the team whose role uses connections"]
        names = {r["id"]: r["name"] for r in self.db.rows("SELECT id,name FROM roles UNION SELECT id,name FROM people")}
        who = [f"{names.get(e['who'], 'Somebody')}: {LEVELS[e['level']].lower()}" for e in entries]
        return [*(["IAM administrators"] if guard == IDENTITY else []), *who] or ["Nobody yet"]
