# SPDX-License-Identifier: AGPL-3.0-only
"""Links to single items. A link is a kind from this table and the id of a record, never a path or an address.

Nobody can turn one into another place: the kind has to be in the table, the id has to have the form of an id, and the
address inside the app is put together here from the record itself. The record is read again each time someone opens a
link, with the rights that they have at that moment. A link is no secret and gives no right, so it needs no signature.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import NamedTuple

from . import access
from .errors import NotFound

ID = re.compile(r"[0-9a-f]{32}")
GONE = "This item does not exist any more, or you may not see it."


class Kind(NamedTuple):
    right: str  # needed in the team of the record
    query: str  # finds one record by its id, with `team_id`, `level` (how sensitive it is) and what the next three need
    place: tuple[str, ...]  # parts of the address. A name that starts with ":" is a column that holds an id
    label: Callable[[dict], str]  # short, for the link
    title: Callable[[dict], str]
    may: Callable[[dict], bool] | None = (
        None  # for what belongs to a person and not to a team. It replaces the check of the right in the team
    )


APPLICATION = "coalesce((SELECT a.sensitivity FROM applications a WHERE a.id={}),'unknown') AS level"
REPOSITORY = "coalesce((SELECT a.sensitivity FROM applications a JOIN application_repos ar ON ar.application_id=a.id WHERE ar.team_id={0}.team_id AND lower(ar.repo)=lower({0}.repo)),'unknown') AS level"
KINDS = {
    "ticket": Kind(
        "work.read",
        f"SELECT t.id,t.project_id,t.number,t.title,p.code,p.team_id,{APPLICATION.format('p.application_id')} FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?",
        ("orchestrator", ":project_id", "ticket", ":id"),
        lambda r: f"{r['code']}-{r['number']}",
        lambda r: r["title"],
    ),
    "project": Kind(
        "work.read",
        f"SELECT p.id,p.name,p.team_id,{APPLICATION.format('p.application_id')} FROM projects p WHERE p.id=?",
        ("orchestrator", ":id", "board"),
        lambda r: r["name"],
        lambda r: r["name"],
    ),
    "issue": Kind(
        "scan.read",
        f"SELECT i.id,i.title,i.team_id,{APPLICATION.format('i.application_id')} FROM issues i WHERE i.id=?",
        ("cops", "issues", ":id"),
        lambda r: "Issue",
        lambda r: r["title"],
    ),
    "change": Kind(
        "work.read",
        f"SELECT c.id,c.title,c.team_id,{APPLICATION.format('c.application_id')} FROM changes c WHERE c.id=?",
        ("deploy", "changes", ":id"),
        lambda r: "Change",
        lambda r: r["title"],
    ),
    "release": Kind(
        "pipeline.read",
        f"SELECT r.id,r.version,r.team_id,(SELECT e.name FROM environments e WHERE e.id=r.environment_id) AS environment,{REPOSITORY.format('r')} FROM releases r WHERE r.id=?",  # astraforge-ignore: python-sql-text both parts are fixed text in this file
        ("deploy", "releases", ":id"),
        lambda r: r["version"],
        lambda r: f"{r['version']} to {r['environment']}",
    ),
    "application": Kind(
        "application.read",
        "SELECT a.id,a.name,a.team_id,a.sensitivity AS level FROM applications a WHERE a.id=?",
        ("applications", "all", ":id"),
        lambda r: r["name"],
        lambda r: r["name"],
    ),
    "made": Kind(
        "app.use",
        "SELECT m.id,m.title,m.kind,m.person_id,m.shared,m.team_id,'unknown' AS level FROM made m WHERE m.id=?",
        ("made", ":id"),
        lambda r: "View" if r["kind"] == "view" else r["title"],
        lambda r: r["title"],
        lambda r: (
            r["person_id"] == access.current().id
            or bool(r["shared"])
            and access.current().can("work.read", r["team_id"])
        ),
    ),
    # what belongs to one person
    "todo": Kind(
        "app.use",
        "SELECT id,text AS title,person_id,'' AS team_id,'unknown' AS level FROM todos WHERE id=?",
        ("home",),
        lambda r: "To-do",
        lambda r: r["title"],
        lambda r: r["person_id"] == access.current().id,
    ),
    "event": Kind(
        "app.use",
        "SELECT id,title,person_id,'' AS team_id,'unknown' AS level FROM events WHERE id=?",
        ("home",),
        lambda r: "Event",
        lambda r: r["title"],
        lambda r: r["person_id"] == access.current().id,
    ),
    "chat": Kind(
        "model.use",
        "SELECT id,title,person_id,'' AS team_id,'unknown' AS level FROM conversations WHERE id=?",
        ("chat", ":id"),
        lambda r: r["title"],
        lambda r: r["title"],
        lambda r: r["person_id"] == access.current().id,
    ),
    "upload": Kind(
        "app.use",
        "SELECT id,name AS title,person_id,'' AS team_id,'unknown' AS level FROM files WHERE id=?",
        ("files", ":id"),
        lambda r: r["title"],
        lambda r: r["title"],
        lambda r: r["person_id"] == access.current().id,
    ),
    "plan": Kind(
        "app.use",
        "SELECT id,title,person_id,'' AS team_id,'unknown' AS level FROM plans WHERE id=?",
        ("home",),
        lambda r: "Change",
        lambda r: r["title"],
        lambda r: r["person_id"] == access.current().id,
    ),
    "binned": Kind(
        "app.use",
        "SELECT id,title,person_id,team_id,'unknown' AS level FROM bin WHERE id=?",
        ("settings", "bin"),
        lambda r: "Bin",
        lambda r: r["title"],
        lambda r: (
            r["person_id"] == access.current().id if r["person_id"] else access.current().can("work.edit", r["team_id"])
        ),
    ),
}


class Places:
    def __init__(self, db):
        self.db, self.kinds = db, dict(KINDS)  # a module may add its own kind in `start`

    def open(self, kind: str, record: str) -> dict:
        """The same answer for a wrong link, a removed record and one that this person may not see."""
        found = self.kinds.get(kind)
        row = self.db.one(found.query, record) if found and ID.fullmatch(record) else None
        if not row or not (found.may(row) if found.may else access.current().can(found.right, row["team_id"])):
            raise NotFound(GONE)
        parts = [row[p[1:]] if p.startswith(":") else p for p in found.place]
        if not all(ID.fullmatch(str(v)) for v, p in zip(parts, found.place) if p.startswith(":")):
            raise NotFound(GONE)
        return {
            "kind": kind,
            "id": row["id"],
            "label": found.label(row)[:60],
            "title": found.title(row)[:200],
            "place": "/".join(parts),
            "team": row["team_id"],
            "level": row["level"],
        }
