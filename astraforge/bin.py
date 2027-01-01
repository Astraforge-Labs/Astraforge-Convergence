# SPDX-License-Identifier: AGPL-3.0-only
"""What was deleted stays here for 30 days, and comes back with everything that hung on it.

Tickets belong to their team: whoever may change the work of the team may bring them back. To-dos, events and documents belong to
one person, and nobody else sees them here either. A deleted item leaves its table completely, so no list, count or report has to
know about the bin.
"""

from __future__ import annotations

import base64
import json
import time

from . import access, board
from .db import new_id
from .errors import Conflict, NotFound
from .history import log

KEEP = 30  # days
GONE = "That is not in the bin any more."
# what is kept, by table. The tables below a ticket name it in the first column of the pair, and are cleared by the database with it
COLUMNS = {
    "todos": ("id", "person_id", "text", "note", "due", "kind", "record", "mark", "done", "created"),
    "events": (
        "id",
        "person_id",
        "source",
        "outside_id",
        "title",
        "starts",
        "ends",
        "all_day",
        "place",
        "people",
        "answered",
        "ask_after",
        "told",
        "sent",
    ),
    "made": (
        "id",
        "person_id",
        "author",
        "team_id",
        "shared",
        "kind",
        "title",
        "content",
        "conversation_id",
        "pinned",
        "version",
        "opened",
        "created",
        "updated",
    ),
    "made_versions": ("made_id", "version", "title", "content", "created"),
    "tasks": (
        "id",
        "project_id",
        "number",
        "title",
        "description",
        "owner",
        "priority",
        "points",
        "due",
        "stage",
        "position",
        "source_url",
        "version",
        "created",
        "updated",
        "type",
        "parent_id",
        "state",
        "fields",
        "owner_id",
        "sprint_id",
        "rank",
        "closed",
    ),
    "task_links": ("id", "task_id", "kind", "label", "target"),
    "comments": ("id", "task_id", "project_id", "person_id", "author", "text", "created", "edited"),
    "watchers": ("task_id", "project_id", "person_id"),
    "attachments": (
        "id",
        "task_id",
        "project_id",
        "name",
        "type",
        "size",
        "data",
        "person_id",
        "author",
        "created",
        "stored_id",
    ),
    "linked_work": ("id", "task_id", "project_id", "kind", "label", "target", "status", "time"),
    "task_tests": ("task_id", "case_id", "team_id"),
    "task_needs": ("id", "project_id", "task_id", "other_project", "other_task", "created"),
}
BELOW = ("task_links", "comments", "watchers", "attachments", "linked_work", "task_tests")
OWN = {"todo": "todos", "event": "events", "made": "made"}
KINDS = {"ticket": "Ticket", "todo": "To-do", "event": "Event", "made": "Document or view"}


def _plain(value):
    """Files are bytes, and the bin keeps text."""
    return (
        {"b64": base64.b64encode(bytes(value)).decode()} if isinstance(value, (bytes, memoryview, bytearray)) else value
    )


def _read(db, table: str, where: str, *values) -> list[list]:
    rows = db.execute(
        f"SELECT {','.join(COLUMNS[table])} FROM {table} WHERE {where}",  # astraforge-ignore: python-sql-text names from this file
        values,
    ).fetchall()
    return [[_plain(r[c]) for c in COLUMNS[table]] for r in rows]


def _write(db, table: str, row: list) -> bool:
    values = [base64.b64decode(v["b64"]) if isinstance(v, dict) else v for v in row]
    return bool(
        db.execute(
            f"INSERT INTO {table}({','.join(COLUMNS[table][: len(row)])}) VALUES({','.join('?' * len(row))}) ON CONFLICT DO NOTHING",  # astraforge-ignore: python-sql-text names from this file
            values,
        ).rowcount
    )


class Bin:
    def __init__(self, app):
        self.app, self.db = app, app.db
        app.jobs.every("bin.clean", 86400, lambda payload, job: self.clean())

    # -- in -------------------------------------------------------------------------------
    @staticmethod
    def _put(
        db,
        kind: str,
        record: str,
        title: str,
        data: dict,
        person: str = "",
        team: str = "",
        project: str | None = None,
        closed: int = 0,
    ) -> str:
        me, item = access.current(), new_id()
        db.execute(
            "INSERT INTO bin(id,person_id,team_id,project_id,by_id,by_name,kind,record,title,data,created,closed) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                item,
                person,
                team,
                project,
                me.id,
                me.name,
                kind,
                record,
                title[:300],
                json.dumps(data),
                time.time(),
                closed,
            ),
        )
        return item

    def own(self, db, kind: str, record: str, title: str) -> str:
        """Moves something of this person into the bin. The caller has checked that it is theirs."""
        table = OWN[kind]
        row = _read(db, table, "id=? AND person_id=?", record, access.current().id)[0]
        versions = _read(db, "made_versions", "made_id=?", record) if kind == "made" else []
        db.execute(
            f"DELETE FROM {table} WHERE id=? AND person_id=?",  # astraforge-ignore: python-sql-text a name from this file
            (record, access.current().id),
        )
        return self._put(
            db,
            kind,
            record,
            title,
            {"row": row, **({"versions": versions} if versions else {})},
            person=access.current().id,
        )

    def ticket(self, db, task: dict) -> str:
        """Moves a ticket with its comments, files and links into the bin. What was below it moves up. The caller has checked access."""
        record = task["id"]
        data = {
            "row": _read(db, "tasks", "id=?", record)[0],
            "below": {t: _read(db, t, "task_id=?", record) for t in BELOW},
            "needs": _read(db, "task_needs", "task_id=? OR other_task=?", record, record),
            "children": [r["id"] for r in db.execute("SELECT id FROM tasks WHERE parent_id=?", (record,)).fetchall()],
        }
        db.execute("UPDATE tasks SET parent_id=? WHERE parent_id=?", (task["parent_id"], record))
        db.execute("DELETE FROM tasks WHERE id=?", (record,))
        return self._put(
            db,
            "ticket",
            record,
            f"{task['code']}-{task['number']} {task['title']}",
            data,
            team=task["team_id"],
            project=task["project_id"],
            closed=task["closed"],
        )

    # -- the page ---------------------------------------------------------------------------
    @staticmethod
    def _may(row) -> bool:
        me = access.current()
        return row["person_id"] == me.id if row["person_id"] else me.can("work.edit", row["team_id"])

    def list(self) -> list[dict]:
        where, teams = access.only("work.edit")
        rows = self.db.rows(
            f"SELECT id,person_id,team_id,kind,title,by_name,created FROM bin WHERE person_id=? OR (person_id='' AND {where}) ORDER BY created DESC LIMIT 300",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            access.current().id,
            *teams,
        )
        return [
            {
                "id": r["id"],
                "kind": r["kind"],
                "kind_name": KINDS[r["kind"]],
                "title": r["title"],
                "by": r["by_name"],
                "own": bool(r["person_id"]),
                "deleted": r["created"],
                "until": r["created"] + KEEP * 86400,
            }
            for r in rows
        ]

    def _row(self, db, item: str) -> dict:
        row = db.execute("SELECT * FROM bin WHERE id=?", (item,)).fetchone()
        if not row or not self._may(row):
            raise NotFound(GONE)
        return dict(row)

    def has(self, item: str) -> bool:
        row = self.db.one("SELECT person_id,team_id FROM bin WHERE id=?", item)
        return bool(row and self._may(row))

    # -- out --------------------------------------------------------------------------------
    def restore(self, item: str) -> dict:
        with self.db.write() as db:
            row = self._row(db, item)
            self.db.lock(db, "bin", item)
            row = self._row(db, item)  # someone else may have brought it back in this moment
            data = json.loads(row["data"])
            if row["kind"] == "ticket":
                self._ticket_back(db, row, data)
            else:
                self._own_back(db, row["kind"], data["row"])
                for values in data.get("versions") or ():
                    _write(db, "made_versions", values)
            db.execute("DELETE FROM bin WHERE id=?", (item,))
        return {"id": row["record"], "kind": row["kind"], "title": row["title"]}

    def _own_back(self, db, kind: str, values: list) -> None:
        table = OWN[kind]
        row = dict(zip(COLUMNS[table], values))
        if kind == "made":
            if row["shared"] and not access.current().can("work.edit", row["team_id"]):
                row |= {"shared": 0, "team_id": ""}
            if (
                row["conversation_id"]
                and not db.execute("SELECT 1 AS ok FROM conversations WHERE id=?", (row["conversation_id"],)).fetchone()
            ):
                row["conversation_id"] = None
        self.app.day._room(db, table)
        if row["person_id"] != access.current().id or not _write(db, table, list(row.values())):
            raise Conflict("This is there again already.")

    def _ticket_back(self, db, row: dict, data: dict) -> None:
        task = dict(zip(COLUMNS["tasks"], data["row"]))
        self.db.lock(db, "projects", task["project_id"])
        design = board.read(
            db.execute("SELECT design FROM projects WHERE id=?", (task["project_id"],)).fetchone()["design"]
        )
        state = board.state_of(design, task["state"], task["stage"])  # the board may have other states now
        there = lambda table, record: bool(
            record
            and db.execute(
                f"SELECT 1 AS ok FROM {table} WHERE id=?",  # astraforge-ignore: python-sql-text names from this file
                (record,),
            ).fetchone()
        )
        old_parent = task["parent_id"]
        task |= {
            "state": state["id"],
            "stage": state["category"],
            "version": task["version"] + 1,
            "updated": time.time(),
            "parent_id": old_parent if there("tasks", old_parent) else None,
        }
        if (
            task["sprint_id"]
            and not db.execute(
                "SELECT 1 AS ok FROM sprints WHERE id=? AND state<>'closed'", (task["sprint_id"],)
            ).fetchone()
        ):
            task["sprint_id"] = None
        if not _write(db, "tasks", list(task.values())):
            raise Conflict("This is there again already.")
        for table in BELOW:
            for values in data["below"][table]:
                if table != "task_tests" or there("test_cases", values[1]):
                    _write(db, table, values)
        for values in data["needs"]:
            need = dict(zip(COLUMNS["task_needs"], values))
            if there("tasks", need["task_id"]) and there("tasks", need["other_task"]):
                _write(db, "task_needs", values)
        for child in data["children"]:  # only those that nobody has put elsewhere since
            db.execute(
                "UPDATE tasks SET parent_id=? WHERE id=? AND project_id=? AND coalesce(parent_id,'')=?",
                (task["id"], child, task["project_id"], old_parent or ""),
            )
        log(db, "task.restored", task["title"], team=row["team_id"], item=task["id"])

    def discard(self, item: str) -> None:
        """Deletes for good: one item, or with "all" everything that this person has deleted."""
        with self.db.write() as db:
            if item == "all":
                found = [
                    dict(r)
                    for r in db.execute("SELECT * FROM bin WHERE by_id=?", (access.current().id,)).fetchall()
                    if self._may(r)
                ]
            else:
                found = [self._row(db, item)]
            for row in found:
                db.execute("DELETE FROM bin WHERE id=?", (row["id"],))
                if row["kind"] == "ticket":
                    db.execute("DELETE FROM named WHERE kind='ticket' AND item_id=?", (row["record"],))
                    log(db, "task.gone", row["title"], team=row["team_id"], item=row["record"])

    def clean(self, now: float | None = None) -> dict:
        with self.db.write() as db:
            gone = db.execute(
                "DELETE FROM bin WHERE created<? RETURNING kind,record", ((now or time.time()) - KEEP * 86400,)
            ).fetchall()
            db.executemany(
                "DELETE FROM named WHERE kind='ticket' AND item_id=?",
                [(r["record"],) for r in gone if r["kind"] == "ticket"],
            )
            return {"removed": len(gone)}
