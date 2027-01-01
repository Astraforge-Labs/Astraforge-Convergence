# SPDX-License-Identifier: AGPL-3.0-only
"""Confidential tickets, projects and security issues: only the people who are named on one can see it, whatever their role says.

The database keeps this rule (see `rowrules.py`), so a list, a search, a report or the chat cannot forget it. It belongs to the server
edition, because the personal edition has one person.
"""

from __future__ import annotations

import json
import time

from . import access
from .db import Database
from .errors import AppError, Conflict, Forbidden, NotFound
from .history import log

# table, the right to see it, the right to close it, and its team
KINDS = {
    "ticket": (
        "tasks",
        "work.read",
        "work.edit",
        "SELECT t.id,t.title,t.closed,t.project_id,p.team_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?",
    ),
    "project": (
        "projects",
        "work.read",
        "work.manage",
        "SELECT id,name AS title,closed,id AS project_id,team_id FROM projects WHERE id=?",
    ),
    "issue": (
        "issues",
        "scan.read",
        "risk.approve",
        "SELECT id,title,closed,'' AS project_id,team_id,repo,fingerprint FROM issues WHERE id=?",
    ),
}
WORD = {"ticket": "A confidential ticket", "project": "A confidential project", "issue": "A confidential issue"}


class Closed:
    def __init__(self, db: Database, people, vault):
        self.db, self.people, self.vault = db, people, vault
        self.second = None  # set by the app
        self.belongs: dict[
            str, tuple[str, str, str]
        ] = {}  # modules add their tables that work with the rights of one person: words, and the columns for the id and the name

    def _row(self, db, kind: str, item: str):
        if kind not in KINDS:
            raise NotFound("That does not exist.")
        row = db.execute(KINDS[kind][3], (item,)).fetchone()
        access.reach(row and row["team_id"], KINDS[kind][1], (), "That does not exist any more.")
        return row

    def show(self, kind: str, item: str) -> dict:
        with self.db.read() as db:
            row = self._row(db, kind, item)
            named = [
                r["person_id"]
                for r in db.execute("SELECT person_id FROM named WHERE kind=? AND item_id=?", (kind, item)).fetchall()
            ]
        could = self.people.who_can(KINDS[kind][1], row["team_id"], project=row["project_id"])
        return {
            "closed": bool(row["closed"]),
            "people": [p for p in could if p["id"] in named],
            "could": could,
            "may": access.current().can(KINDS[kind][2], row["team_id"])
            and row["team_id"] not in access.current().guest,
        }

    def set(self, kind: str, item: str, closed: bool, people=None) -> dict:
        """Whoever closes something stays on the list, so that it is never lost to everyone."""
        if not self.db.shared:
            raise AppError("Only you use this copy, so everything is confidential already.")
        if access.through_token():
            raise Forbidden("Only a signed-in person decides who may see a confidential item.")
        me = access.current()
        with self.db.write() as db:
            row = self._row(db, kind, item)
            self.may(KINDS[kind][2], row["team_id"])
            could = {
                p["id"]: p["name"] for p in self.people.who_can(KINDS[kind][1], row["team_id"], db, row["project_id"])
            }
            wanted = self.wanted(db, kind, row["team_id"], people, row["project_id"]) if closed else set()
            if closed and self._synced(db, kind, item):
                raise Conflict(
                    "This is kept the same with another tool, where everyone could read it. Take it out of the sync first."
                )
            self.write(db, kind, self._all(db, kind, item), wanted)
            # an auditor sees that something was closed and by whom, but neither its title nor a way to it
            log(
                db,
                "item.closed",
                WORD[kind] if closed else row["title"],
                f"open to {len(wanted)} {'person' if len(wanted) == 1 else 'people'}"
                if closed
                else "open to the team again",
                row["team_id"],
                "" if closed else item,
                after={"people": ", ".join(sorted(could.get(p, me.name) for p in wanted))} if closed else None,
            )
        return self.show(kind, item)

    @staticmethod
    def may(right: str, team: str) -> None:
        """A guest of one project never hides something from the team that it belongs to."""
        access.require(right, team)
        if team in access.current().guest:
            raise Forbidden("Only someone of the team decides who can see this.")

    def _all(self, db, kind: str, item: str) -> list[str]:
        """An issue can hold the same problem from other scanners. They are open or closed together."""
        return (
            [item, *(r["id"] for r in db.execute("SELECT id FROM issues WHERE joined_to=?", (item,)).fetchall())]
            if kind == "issue"
            else [item]
        )

    def wanted(self, db, kind: str, team: str, people, project: str = "") -> set[str]:
        """Only people whose role lets them see this kind of thing in the team, and always whoever asks."""
        could = {p["id"] for p in self.people.who_can(KINDS[kind][1], team, db, project)}
        return {access.current().id} | (could & {str(p) for p in people} if isinstance(people, list) else set())

    def write(self, db, kind: str, items: list[str], wanted: set[str]) -> None:
        """The caller has checked everything. Without people the items are open to the team."""
        with self.db.everything(db):
            for item in items:
                db.execute("DELETE FROM named WHERE kind=? AND item_id=?", (kind, item))
                db.executemany(
                    "INSERT INTO named(kind,item_id,person_id,added) VALUES(?,?,?,?)",
                    [(kind, item, p, time.time()) for p in sorted(wanted)],
                )
                db.execute(f"UPDATE {KINDS[kind][0]} SET closed=? WHERE id=?", (int(bool(wanted)), item))
                if kind == "issue":
                    self._findings(db, item, bool(wanted))
                if wanted:
                    self._forget(db, item, wanted)
                if wanted and kind == "ticket":
                    self._reports(db, item)

    @staticmethod
    def _findings(db, issue: str, closed: bool) -> None:
        """The same problem also stands in the results of the scans."""
        row = db.execute("SELECT team_id,repo,fingerprint FROM issues WHERE id=?", (issue,)).fetchone()
        db.execute(
            "UPDATE findings SET closed=? WHERE fingerprint=? AND scan_id IN (SELECT id FROM scans WHERE team_id=? AND repo=?)",
            (issue if closed else "", row["fingerprint"], row["team_id"], row["repo"]),
        )

    def _synced(self, db, kind: str, item: str) -> bool:
        """Whether a sync keeps this the same in another tool. The table belongs to a module that may never have been here."""
        if kind == "issue" or not db.execute("SELECT 1 AS ok FROM module_versions WHERE module='sync'").fetchone():
            return False
        where = "project_id=?" if kind == "project" else "task_id=?"
        return bool(
            db.execute(
                f"SELECT 1 AS ok FROM sync_items WHERE {where} LIMIT 1",  # astraforge-ignore: python-sql-text one of two texts from the line above
                (item,),
            ).fetchone()
            or kind == "project"
            and db.execute("SELECT 1 AS ok FROM syncs WHERE project_id=?", (item,)).fetchone()
        )

    @staticmethod
    def _reports(db, task: str) -> None:
        """The reports of earlier sprints hold the titles of that time."""
        for r in db.execute(
            "SELECT s.id,s.start_report,s.end_report FROM sprints s JOIN tasks t ON t.project_id=s.project_id WHERE t.id=?",
            (task,),
        ).fetchall():
            for column in ("start_report", "end_report"):
                report = json.loads(r[column] or "{}")
                found = [
                    t
                    for part in report.values()
                    if isinstance(part, list)
                    for t in part
                    if isinstance(t, dict) and t.get("id") == task
                ]
                if found:
                    for t in found:
                        t.update(title="A confidential ticket", owner="")
                    db.execute(
                        f"UPDATE sprints SET {column}=? WHERE id=?",  # astraforge-ignore: python-sql-text one of two names from this line
                        (
                            json.dumps(report),
                            r["id"],
                        ),
                    )

    @staticmethod
    def _forget(db, item: str, wanted: set[str]) -> None:
        """Messages that told others about it before."""
        for r in db.execute("SELECT id,person_id FROM notifications WHERE place LIKE ?", (f"%{item}%",)).fetchall():
            if r["person_id"] not in wanted:
                db.execute("DELETE FROM notifications WHERE id=?", (r["id"],))

    def only(self, db, *items: tuple[str, str]) -> set[str] | None:
        """The people who may hear about something, or None when its team may."""
        if not self.db.shared:
            return None
        found = None
        with self.db.everything(db):
            for kind, item in items:
                row = db.execute(
                    f"SELECT closed FROM {KINDS[kind][0]} WHERE id=?",  # astraforge-ignore: python-sql-text a name from this file
                    (item,),
                ).fetchone()
                if row and row["closed"]:
                    named = {
                        r["person_id"]
                        for r in db.execute(
                            "SELECT person_id FROM named WHERE kind=? AND item_id=?", (kind, item)
                        ).fetchall()
                    }
                    found = named if found is None else found & named
        return found

    def cover(self, db, team: str, repo: str, scan: str) -> None:
        """A new scan finds the same problems again, on every branch. What was closed stays closed. The caller reads with `everything`."""
        for r in db.execute(
            "SELECT id,fingerprint FROM issues WHERE team_id=? AND repo=? AND closed=1", (team, repo)
        ).fetchall():
            db.execute(
                "UPDATE findings SET closed=? WHERE scan_id=? AND fingerprint=?", (r["id"], scan, r["fingerprint"])
            )

    # -- when someone leaves ------------------------------------------------------------------
    def owns(self, person: str) -> dict:
        """What would stop or be lost to everyone when this person goes."""
        with self.db.read() as db, self.db.everything(db):
            count = lambda query, *values: db.execute(query, values or (person,)).fetchone()["n"]
            return {
                "connections": count("SELECT count(*) AS n FROM connections WHERE owner_id=? AND personal=0"),
                "personal": count("SELECT count(*) AS n FROM connections WHERE owner_id=? AND personal=1"),
                "service_accounts": count("SELECT count(*) AS n FROM api_clients WHERE owner_id=?"),
                "confidential": count("SELECT count(*) AS n FROM named WHERE person_id=?"),
                "waiting": count("SELECT count(*) AS n FROM seconds WHERE asked_by=? AND state='asked'"),
                "more": [
                    {"name": words, "count": n}
                    for table, (words, who, _) in self.belongs.items()
                    if (
                        n := count(
                            f"SELECT count(*) AS n FROM {table} WHERE {who}=?"  # astraforge-ignore: python-sql-text names from our own modules
                        )
                    )
                ],
            }

    def join(self, second) -> None:
        self.second = second
        second.handle("person.hand_over", ("org.manage",), lambda item, p: self.hand_over(item, p["to"]))

    def hand_over(self, person: str, to: str) -> dict:
        """Gives what belongs to the work to someone else. Connections with the person's own account are removed with their keys."""
        who, new = (self.db.one("SELECT id,name,status FROM people WHERE id=?", p) for p in (person, to))
        if (
            not who
            or not new
            or new["status"] != "active"
            or person == to
            or self.db.one("SELECT 1 AS ok FROM api_clients WHERE person_id=?", to)
        ):
            raise NotFound("Choose someone who still works here.")
        if who["status"] == "active":
            raise Conflict(f"{who['name']} still works here. Disable the account first.")
        actor, moved = self.people.actor(to), self.owns(person)
        going = moved["confidential"] and not actor.can(
            "org.manage"
        )  # what administrators may not see does not come to them this way either
        if going:
            waits = self.second.need(
                "person.hand_over",
                access.EVERYWHERE,
                person,
                f"{new['name']} gets the work of {who['name']}",
                [
                    f"{moved['confidential']} confidential {'item goes' if moved['confidential'] == 1 else 'items go'} along"
                ],
                {"to": to},
            )
            if waits:
                return waits
        with self.db.write() as db, self.db.everything(db):
            keys = [
                r["secret_ref"]
                for r in db.execute(
                    "DELETE FROM connections WHERE owner_id=? AND personal=1 RETURNING secret_ref", (person,)
                ).fetchall()
            ]
            db.execute("UPDATE connections SET owner_id=?,owner=? WHERE owner_id=?", (to, new["name"], person))
            for table, (_, column, name) in self.belongs.items():
                db.execute(
                    f"UPDATE {table} SET {column}=?,{name}=? WHERE {column}=?",  # astraforge-ignore: python-sql-text names from our own modules
                    (to, new["name"], person),
                )
            db.execute("UPDATE api_clients SET owner_id=?,owner=? WHERE owner_id=?", (to, new["name"], person))
            db.execute("UPDATE seconds SET state='replaced' WHERE asked_by=? AND state='asked'", (person,))
            items = 0
            for r in db.execute("SELECT kind,item_id FROM named WHERE person_id=?", (person,)).fetchall():
                row = db.execute(KINDS[r["kind"]][3], (r["item_id"],)).fetchone()
                if going and row and actor.can(KINDS[r["kind"]][1], row["team_id"]):
                    items += db.execute(
                        "INSERT INTO named(kind,item_id,person_id,added) VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
                        (r["kind"], r["item_id"], to, time.time()),
                    ).rowcount
            log(
                db,
                "person.handed_over",
                f"{who['name']} to {new['name']}",
                item=person,
                after={
                    **{k: v for k, v in moved.items() if k != "more"},
                    **{m["name"]: m["count"] for m in moved["more"]},
                    "confidential": items,
                },
            )
        for key in filter(None, keys):
            self.vault.drop(key)
        return {**moved, "confidential": items}
