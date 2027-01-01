# SPDX-License-Identifier: AGPL-3.0-only
"""Views: pages that people put together from blocks, by hand or by asking the AI.

A view is only a recipe, a short list of blocks with their filters. Each block has a fixed source in this table, and nothing
in a recipe can name a query, a table or an address. The numbers are read again each time, with the rights of the person who
looks. So one shared view can show two people two different numbers, and opening it again never asks an AI model.
"""

from __future__ import annotations

import datetime
import json
import random
import time
from collections.abc import Callable
from typing import NamedTuple

from . import access, places
from .ask import LEVELS, STAGES, Rows, limits
from .errors import AppError, NotFound

MOST, GROUPS, DAY = 20, 12, 86400
PRIORITY = {1: "Low", 2: "Normal", 3: "High", 4: "Urgent"}
SEVERITY = {n: w.capitalize() for n, w in LEVELS.items()}
STAGE = {n: w.capitalize() for n, w in enumerate(STAGES)}
FLAGS, WORDS = (
    ("mine", "late", "no_owner", "running_sprint", "failed"),
    ("text", "project", "owner", "repository", "environment", "under"),
)


class Source(NamedTuple):
    title: str
    kind: str  # of the link of each row, see places.py
    label: Callable[[dict], str]
    select: str  # what a list needs, `id` first
    order: str
    filters: dict  # name: "words", "true", "days" or the allowed values
    groups: dict  # name: (title, column, names of its values)
    columns: dict  # name: (title, value of a row)
    page: str = ""  # the page of the app with the same filters


def _day(value) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(value)) if value else ""


SOURCES = {
    "tickets": Source(
        "Tickets",
        "ticket",
        lambda r: f"{r['code']}-{r['number']}",
        "t.id,t.number,t.title,t.type,t.stage,t.owner,t.priority,t.points,t.due,t.updated,p.code,p.name AS project",
        "CASE WHEN t.due IS NULL THEN 1 ELSE 0 END,t.due,t.priority DESC,t.number",
        {
            "state": ("open", "done", "all"),
            "project": "words",
            "type": ("epic", "feature", "story", "task", "bug", "finding"),
            "owner": "words",
            "text": "words",
            "under": "words",
            "mine": "true",
            "late": "true",
            "no_owner": "true",
            "running_sprint": "true",
            "days": "days",
        },
        {
            "project": ("Project", "p.name", None),
            "type": ("Type", "t.type", None),
            "stage": ("Stage", "t.stage", STAGE),
            "priority": ("Priority", "t.priority", PRIORITY),
            "owner": ("Owner", "t.owner", {"": "Nobody"}),
        },
        {
            "stage": ("Stage", lambda r: STAGE[r["stage"]]),
            "owner": ("Owner", lambda r: r["owner"] or "Nobody"),
            "priority": ("Priority", lambda r: PRIORITY[r["priority"]]),
            "due": ("Due", lambda r: r["due"] or ""),
            "points": ("Points", lambda r: r["points"]),
            "type": ("Type", lambda r: r["type"]),
            "project": ("Project", lambda r: r["project"]),
        },
    ),
    "issues": Source(
        "Security issues",
        "issue",
        lambda r: "Issue",
        "i.id,i.title,i.severity,i.state,i.repo,i.path,i.due,i.first_seen,a.name AS application,a.owner",
        "i.severity DESC,i.due,i.id",
        {
            "state": ("open", "fixed", "accepted", "wrong", "all"),
            "severity": ("critical", "high", "medium", "low"),
            "repository": "words",
            "owner": "words",
            "text": "words",
            "late": "true",
            "days": "days",
        },
        {
            "severity": ("Severity", "i.severity", {0: "Info", **SEVERITY}),
            "state": ("State", "i.state", None),
            "repository": ("Repository", "i.repo", None),
            "application": ("Application", "a.name", {None: "No application"}),
            "type": ("Type", "i.type", None),
        },
        {
            "severity": ("Severity", lambda r: SEVERITY.get(r["severity"], "Info")),
            "due": ("Due", lambda r: r["due"]),
            "repository": ("Repository", lambda r: r["repo"]),
            "application": ("Application", lambda r: r["application"] or ""),
            "owner": ("Owner", lambda r: r["owner"] or "Nobody"),
            "found": ("Found", lambda r: _day(r["first_seen"])),
            "state": ("State", lambda r: r["state"]),
        },
        "issues",
    ),
    "releases": Source(
        "Releases",
        "release",
        lambda r: r["version"],
        "r.id,r.version,r.repo,r.state,r.asked_name,r.created,r.finished,e.name AS environment,r.version AS title",
        "r.created DESC",
        {
            "state": ("asked", "approved", "running", "done", "failed", "refused", "stopped"),
            "environment": "words",
            "text": "words",
            "days": "days",
        },
        {
            "state": ("State", "r.state", None),
            "environment": ("Environment", "e.name", None),
            "repository": ("Repository", "r.repo", None),
        },
        {
            "environment": ("Environment", lambda r: r["environment"]),
            "state": ("State", lambda r: r["state"]),
            "asked": ("Asked", lambda r: _day(r["created"])),
            "repository": ("Repository", lambda r: r["repo"]),
            "finished": ("Finished", lambda r: _day(r["finished"])),
        },
        "releases",
    ),
    "changes": Source(
        "Changes to review",
        "change",
        lambda r: "Change",
        "c.id,c.title,c.kind,c.repo,c.state,c.asked_name,c.created",
        "c.created DESC",
        {"state": ("asked", "approved", "refused"), "text": "words", "days": "days"},
        {
            "state": ("State", "c.state", None),
            "repository": ("Repository", "c.repo", None),
            "kind": ("Kind", "c.kind", None),
        },
        {
            "state": ("State", lambda r: r["state"]),
            "repository": ("Repository", lambda r: r["repo"]),
            "asked": ("Asked", lambda r: _day(r["created"])),
        },
        "changes",
    ),
    "tests": Source(
        "Test runs",
        "",
        lambda r: "",
        "r.id,r.name AS title,r.repo,r.branch,r.passed,r.failed,r.skipped,r.created",
        "r.created DESC",
        {"failed": "true", "text": "words", "days": "days"},
        {"repository": ("Repository", "r.repo", None), "name": ("Name", "r.name", None)},
        {
            "repository": ("Repository", lambda r: r["repo"]),
            "passed": ("Passed", lambda r: r["passed"]),
            "failed": ("Failed", lambda r: r["failed"]),
            "arrived": ("Arrived", lambda r: _day(r["created"])),
        },
    ),
    "applications": Source(
        "Applications",
        "application",
        lambda r: r["name"],
        "a.id,a.name,a.name AS title,a.owner,a.importance,a.stage",
        "lower(a.name)",
        {"text": "words"},
        {"stage": ("Stage", "a.stage", None), "importance": ("Importance", "a.importance", PRIORITY)},
        {
            "owner": ("Owner", lambda r: r["owner"] or "Nobody"),
            "importance": ("Importance", lambda r: PRIORITY.get(r["importance"], "")),
            "stage": ("Stage", lambda r: r["stage"]),
        },
        "applications",
    ),
}


class Block(NamedTuple):
    title: str
    form: str  # what a model is told
    right: str
    check: Callable  # (views, given, known) -> what is kept
    read: Callable  # (views, kept) -> what is shown
    parts: tuple = ()  # what the form of a block asks for


def _words(value, most: int = 100) -> str:
    return " ".join(str(value or "").split())[:most]


def _number(value, least: int, most: int, normal: int) -> int:
    try:
        return max(least, min(most, int(value or normal)))
    except (TypeError, ValueError):
        raise AppError("This is not a number.") from None


# -- blocks about records -------------------------------------------------------------------
def _source(views, given: dict, known: dict) -> dict:
    name = str(given.get("of") or "tickets").lower()
    if name not in SOURCES:
        raise AppError(f"A block is about one of: {', '.join(SOURCES)}.")
    kept, asked = {}, given.get("filter") if isinstance(given.get("filter"), dict) else {}
    for key, form in SOURCES[name].filters.items():
        value = asked.get(key)
        if value in (None, "", False, []):
            continue
        if form == "true":
            kept[key] = True
        elif form == "days":
            kept[key] = _number(value, 1, 1100, 30)
        elif form == "words":
            if str(value).isdigit() and int(value) in known and key in ("project", "under"):
                kind, record, label = known[int(value)][:3]
                if (kind, key) not in (("project", "project"), ("ticket", "under")):
                    raise AppError(f"[{value}] does not fit the filter {key}.")
                if key == "project":
                    kept["project_id"] = record
                value = label
            kept[key] = _words(value)
        elif str(value).lower() in form:
            kept[key] = str(value).lower()
        else:
            raise AppError(f"The filter {key} of {name} is one of: {', '.join(form)}.")
    if places.ID.fullmatch(str(asked.get("project_id"))):
        kept["project_id"] = asked["project_id"]
    return {"of": name, "filter": kept}


def _grouped(views, given: dict, known: dict) -> dict:
    kept = _source(views, given, known)
    groups, by = SOURCES[kept["of"]].groups, str(given.get("by") or "").lower()
    if by not in groups:
        raise AppError(f"{SOURCES[kept['of']].title} can be grouped by: {', '.join(groups)}.")
    if kept["of"] == "tickets" and by == "owner" and kept["filter"].get("state", "open") != "open":
        raise AppError(
            "By owner there is only the open work. AstraForge has no numbers about what a single person finishes."
        )
    return {
        **kept,
        "by": by,
        **({"count": "points"} if given.get("count") == "points" and kept["of"] == "tickets" else {}),
    }


def _listed(views, given: dict, known: dict) -> dict:
    if given.get("by"):
        return _grouped(views, given, known)
    kept = _source(views, given, known)
    there = SOURCES[kept["of"]].columns
    asked = [c for c in given.get("columns") or [] if isinstance(c, str) and c in there][:6]
    return {**kept, "most": _number(given.get("most"), 1, 100, 10), **({"columns": asked} if asked else {})}


def _open_page(views, source: Source, asked: dict) -> dict:
    """The page of the app that shows the same records."""
    if not source.page or "days" in asked:
        return {}
    try:
        return {
            "place": views.app.focus.place(
                {**asked, "tab": source.page, **({"state": None} if asked.get("state") == "all" else {})}, count=False
            )["place"]
        }
    except AppError:
        return {}


def _count(views, block: dict) -> dict:
    source = SOURCES[block["of"]]
    rows = views.app.looks[block["of"]].rows(block["filter"])
    where, values = limits(rows)
    n = views.db.one(
        f"SELECT count(*) AS n FROM {rows.source} WHERE {where}",  # astraforge-ignore: python-sql-text every part is our own text with ? marks
        *values,
    )["n"]
    return {"value": n, **_open_page(views, source, block["filter"])}


def _groups(views, block: dict) -> dict:
    source = SOURCES[block["of"]]
    title, column, names = source.groups[block["by"]]
    rows = views.app.looks[block["of"]].rows(block["filter"])
    where, values = limits(rows)
    value = "sum(t.points)" if block.get("count") == "points" else "count(*)"
    found = views.db.rows(
        f"SELECT {column} AS name,{value} AS n FROM {rows.source} WHERE {where} GROUP BY {column} ORDER BY 2 DESC,1",  # astraforge-ignore: python-sql-text every part is our own text with ? marks
        *values,
    )
    if names and len(names) > 2:  # an order that people know, such as the severity
        found.sort(key=lambda r: -(r["name"] or 0) if block["by"] != "stage" else r["name"])
    bars = [[str((names or {}).get(r["name"], r["name"]) or "None"), int(r["n"] or 0)] for r in found]
    if len(bars) > GROUPS + 1:
        bars = [*bars[:GROUPS], [f"{len(bars) - GROUPS} others", sum(n for _, n in bars[GROUPS:])]]
    return {
        "bars": bars,
        "head": title,
        "unit": "Points" if block.get("count") == "points" else source.title,
        "total": sum(n for _, n in bars),
        **_open_page(views, source, block["filter"]),
    }


def _rows(views, block: dict) -> dict:
    if block.get("by"):
        return _groups(views, block)
    source = SOURCES[block["of"]]
    rows = views.app.looks[block["of"]].rows(block["filter"])
    where, values = limits(rows)
    total = views.db.one(
        f"SELECT count(*) AS n FROM {rows.source} WHERE {where}",  # astraforge-ignore: python-sql-text every part is our own text with ? marks
        *values,
    )["n"]
    found = views.db.rows(
        f"SELECT {source.select} FROM {rows.source} WHERE {where} ORDER BY {source.order} LIMIT {int(block['most'])}",  # astraforge-ignore: python-sql-text every part is our own text with ? marks
        *values,
    )
    columns = [
        source.columns[c] for c in block.get("columns") or list(source.columns)[: 2 if block["show"] == "list" else 4]
    ]
    return {
        "columns": [c[0] for c in columns],
        "total": total,
        "rows": [{"ref": _ref(source, r), "title": r["title"], "cells": [c[1](r) for c in columns]} for r in found],
        **_open_page(views, source, block["filter"]),
    }


def _ref(source: Source, row: dict) -> list | None:
    return [source.kind, row["id"], source.label(row), row["title"]] if source.kind else None


def _board(views, block: dict) -> dict:
    source, rows = SOURCES["tickets"], views.app.looks["tickets"].rows({**block["filter"], "state": "all"})
    where, values = limits(rows)
    counts = {
        r["stage"]: r["n"]
        for r in views.db.rows(
            f"SELECT t.stage,count(*) AS n FROM {rows.source} WHERE {where} GROUP BY t.stage",  # astraforge-ignore: python-sql-text every part is our own text with ? marks
            *values,
        )
    }
    lanes = []
    for stage, name in STAGE.items():
        found = (
            views.db.rows(
                f"SELECT {source.select} FROM {rows.source} WHERE {where} AND t.stage=? ORDER BY {'t.updated DESC' if stage == 3 else source.order} LIMIT 8",  # astraforge-ignore: python-sql-text every part is our own text with ? marks
                *values,
                stage,
            )
            if counts.get(stage)
            else []
        )
        lanes.append(
            {
                "name": name,
                "total": counts.get(stage, 0),
                "rows": [
                    {
                        "ref": _ref(source, r),
                        "title": r["title"],
                        "note": ", ".join(
                            filter(None, [r["owner"] or "Nobody", f"due {r['due']}" if r["due"] and stage < 3 else ""])
                        ),
                    }
                    for r in found
                ],
            }
        )
    return {"lanes": lanes}


# -- blocks about time -----------------------------------------------------------------------
def _until(views, given: dict, known: dict) -> dict:
    kept, under = {}, given.get("under")
    if under:
        if str(under).isdigit() and int(under) in known and known[int(under)][0] == "ticket":
            found = views.app.places.open("ticket", known[int(under)][1])
        elif places.ID.fullmatch(str(under)):
            found = views.app.places.open("ticket", under)
        else:
            items = views.app.looks["ticket"].find(views.app, {"key": under})[0]
            if len(items) != 1:
                raise NotFound(f"There is no ticket {_words(under, 20)}.")
            found = views.app.places.open("ticket", items[0].id)
        kept = {"under": found["id"], "under_name": f"{found['label']} {found['title']}"[:160]}
    else:
        kept = views.project(given, known)
        if given.get("sprint"):
            kept["sprint"] = "running"
    if given.get("until"):
        try:
            kept["until"] = datetime.date.fromisoformat(str(given["until"])).isoformat()
        except ValueError:
            raise AppError("Write the deadline like 2027-03-31.") from None
    return {**kept, **({"count": "points"} if given.get("count") == "points" else {})}


def _weekdays(a: datetime.date, b: datetime.date) -> int:
    """Working days after `a`, up to `b`."""
    return sum((a + datetime.timedelta(days=n)).weekday() < 5 for n in range(1, (b - a).days + 1))


def forecast(left: float, done: list[float], added: list[float], today: datetime.date) -> dict:
    """When the work ends, if the next weeks go like the last ones. It plays the coming days 400 times with days of the past, and
    names the middle and the later end, never one exact day. Without enough finished work it says so."""
    if left <= 0:
        return {"enough": True, "ready": True}
    if len(done) < 10 or sum(1 for d in done if d) < 5:
        return {"enough": False}
    dice, days = random.Random(7), []  # the same dice each time, so the same work gives the same answer
    for _ in range(400):
        rest, n = left, 0
        while rest > 0 and n < 520:
            i = dice.randrange(len(done))
            rest, n = rest - done[i] + added[i], n + 1
        days.append(n)
    days.sort()

    def date(working: int) -> str | None:
        if working >= 520:
            return None
        at = today
        while working:
            at += datetime.timedelta(days=1)
            working -= at.weekday() < 5
        return at.isoformat()

    return {"enough": True, "likely": date(days[200]), "late": date(days[340])}


def _burndown(views, block: dict) -> dict:
    db, today, notes = views.db, datetime.datetime.now(datetime.UTC).date(), []
    until, start = block.get("until"), None
    where, right = access.only("work.read", "p.team_id")
    if block.get("under"):
        top = views.app.places.open("ticket", block["under"])
        until = until or db.one("SELECT due FROM tasks WHERE id=?", top["id"])["due"]
        chosen, values = (
            "t.id IN (WITH RECURSIVE below(id) AS (SELECT id FROM tasks WHERE parent_id=? UNION SELECT c.id FROM tasks c JOIN below b ON c.parent_id=b.id) SELECT id FROM below) AND t.type NOT IN ('epic','feature')",
            [top["id"]],
        )
    else:
        project = views.app.places.open("project", block["project_id"])
        chosen, values = "t.project_id=? AND t.type NOT IN ('epic','feature')", [project["id"]]
        if block.get("sprint"):
            sprint = db.one("SELECT * FROM sprints WHERE project_id=? AND state='active'", project["id"])
            if not sprint:
                return {"none": f"No sprint is running in {project['title']}."}
            chosen, values, until = "t.sprint_id=?", [sprint["id"]], until or sprint["ends"]
            began = json.loads(sprint["start_report"] or '{"tickets":[]}')
            start = (
                datetime.date.fromisoformat(sprint["starts"])
                if sprint["starts"]
                else _date(began.get("time") or sprint["created"])
            )
            notes.append(f"{sprint['name']}: {len(began['tickets'])} tickets at the start.")
    rows = db.rows(
        f"SELECT t.id,t.created,t.points,t.stage FROM tasks t JOIN projects p ON p.id=t.project_id WHERE {where} AND {chosen} LIMIT 20000",  # astraforge-ignore: python-sql-text every part is our own text with ? marks
        *right,
        *values,
    )
    if not rows:
        return {"none": "There are no tickets yet."}
    moves: dict[str, list] = {}
    for m in db.rows(
        f"SELECT m.task_id,m.time,m.to_category FROM task_moves m WHERE m.task_id IN (SELECT t.id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE {where} AND {chosen}) ORDER BY m.time",  # astraforge-ignore: python-sql-text every part is our own text with ? marks
        *right,
        *values,
    ):
        moves.setdefault(m["task_id"], []).append(m)
    points = block.get("count") == "points"
    if points and not any(r["points"] for r in rows):
        points = False
        notes.append("No ticket has points, so this counts tickets.")
    first = start or max(_date(min(r["created"] for r in rows)), today - datetime.timedelta(days=365))
    n = max(1, (today - first).days + 1)
    came, closed, opened = [0.0] * n, [0.0] * n, [0.0] * n
    for r in rows:
        size, category = (r["points"] if points else 1), 0
        at = lambda when: min(n - 1, max(0, (_date(when) - first).days))
        came[at(r["created"])] += size
        for m in moves.get(r["id"], []):
            if (m["to_category"] == 3) != (category == 3):
                (closed if m["to_category"] == 3 else opened)[at(m["time"])] += size
            category = m["to_category"]
        if (r["stage"] == 3) != (category == 3):  # imported or changed without a move
            (closed if r["stage"] == 3 else opened)[n - 1] += size
    all_, left, whole, rest = [], [], 0.0, 0.0
    for i in range(n):
        whole += came[i]
        rest += came[i] - closed[i] + opened[i]
        all_.append(whole)
        left.append(rest)
    past: list[
        list[float]
    ] = []  # each working day, of which the last four weeks count, with the work of the weekend before it
    held = [0.0, 0.0]
    for i in range(1 if n > 1 else 0, n):
        held = [held[0] + closed[i], held[1] + came[i] + opened[i]]
        if (first + datetime.timedelta(days=i)).weekday() < 5:
            past.append(held)
            held = [0.0, 0.0]
    found = forecast(rest, [p[0] for p in past[-20:]], [p[1] for p in past[-20:]], today)
    unit, recent = ("points" if points else "tickets"), range(max(1, n - 28), n)
    grew, again, ended = (sum(x[i] for i in recent) for x in (came, opened, closed))
    facts = [*notes, f"{_plain(rest)} of {_plain(whole)} {unit} are left."]
    if n > 7:
        facts.append(
            f"In the last {min(28, n - 1)} days {_plain(ended)} {unit} were finished and {_plain(grew)} came in{f', and {_plain(again)} were opened again' if again else ''}."
        )
    if not found["enough"]:
        facts.append(
            "There is too little finished work for a forecast. It needs ten working days, and five of them with something finished."
        )
    elif found.get("ready"):
        facts.append("Everything is done.")
    elif not found["likely"]:
        facts.append("At this speed the work does not end within two years, because as much comes in as gets finished.")
    else:
        facts.append(
            f"If it goes on like this, it is likely done around {_said(found['likely'])}{', and quite surely by ' + _said(found['late']) if found['late'] else ''}."
        )
    late = None
    if until and not found.get("ready"):
        end = datetime.date.fromisoformat(until)
        if found.get("likely"):
            late = (datetime.date.fromisoformat(found["likely"]) - end).days
            facts.append(
                f"That is {late} days after the deadline."
                if late > 1
                else "That is one day after the deadline."
                if late == 1
                else "That is on the day of the deadline."
                if not late
                else f"That is {-late} {'day' if late == -1 else 'days'} before the deadline."
            )
        elif end < today:
            facts.append(f"The deadline was {_said(until)}.")
        facts += [text for text in (part(block, today, end) for part in views.around) if text]
    keep = max(1, -(-n // 180))  # at most 180 points in the drawing
    at = [i for i in range(n) if (n - 1 - i) % keep == 0]
    return {
        "days": [(first + datetime.timedelta(days=i)).isoformat() for i in at],
        "all": [all_[i] for i in at],
        "left": [left[i] for i in at],
        "deadline": until or None,
        "forecast": found,
        "late": late,
        "unit": unit,
        "facts": facts,
    }


def _plain(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(round(value, 1))


def _said(day: str) -> str:
    found = datetime.date.fromisoformat(day)
    return f"{found.day} {found:%B %Y}"


def _date(when: float) -> datetime.date:
    return datetime.datetime.fromtimestamp(when, datetime.UTC).date()


def _speed(views, block: dict) -> dict:
    project = views.app.places.open("project", block["project_id"])
    rows = views.db.rows(
        "SELECT name,ends,start_report,end_report FROM sprints WHERE project_id=? AND state='closed' ORDER BY created DESC LIMIT 30",
        project["id"],
    )
    reports = sorted(
        ((json.loads(r["end_report"] or "{}"), r["name"]) for r in rows), key=lambda r: r[0].get("time", 0)
    )[-10:]
    if not reports:
        return {"none": f"No sprint of {project['title']} has ended yet."}
    sprints = [{"name": name, "planned": r.get("planned", 0), "done": r.get("done", 0)} for r, name in reports]
    last = [s["done"] for s in sprints[-3:]]
    return {
        "pairs": sprints,
        "names": ["Planned", "Done"],
        "unit": "points",
        "facts": [
            f"In the last {len(last)} sprints {_plain(round(sum(last) / len(last), 1))} points were done on average."
            if len(last) > 1
            else "One sprint says little about the next one."
        ],
    }


def _line_check(views, given: dict, known: dict) -> dict:
    return {
        "days": _number(given.get("days"), 7, 365, 60),
        **(views.project(given, known) if given.get("project") or given.get("project_id") else {}),
    }


def _line_read(views, block: dict) -> dict:
    """Sprints, epics with a date, freezes and releases beside each other."""
    db, today = views.db, datetime.datetime.now(datetime.UTC).date()
    first, last = (
        today - datetime.timedelta(days=max(7, block["days"] // 4)),
        today + datetime.timedelta(days=block["days"]),
    )
    a, b, me, lines = first.isoformat(), last.isoformat(), access.current(), []
    only, one = (
        (" AND p.id=?", [views.app.places.open("project", block["project_id"])["id"]])
        if block.get("project_id")
        else ("", [])
    )
    where, teams = access.only("work.read", "p.team_id")
    for r in db.rows(
        f"SELECT s.name,s.starts,s.ends,s.state,p.id,p.name AS project,p.code FROM sprints s JOIN projects p ON p.id=s.project_id WHERE {where}{only} AND s.starts<=? AND s.ends>=? ORDER BY s.starts LIMIT 40",  # astraforge-ignore: python-sql-text every part is our own text with ? marks
        *teams,
        *one,
        b,
        a,
    ):
        lines.append(
            {
                "kind": "Sprint",
                "name": f"{r['code']}: {r['name']}",
                "from": r["starts"],
                "to": r["ends"],
                "ref": ["project", r["id"], r["code"], r["project"]],
            }
        )
    for r in db.rows(
        f"SELECT t.id,t.number,t.title,t.due,t.created,t.type,p.code FROM tasks t JOIN projects p ON p.id=t.project_id WHERE {where}{only} AND t.type IN ('epic','feature') AND t.stage<3 AND t.due>=? AND t.due<=? ORDER BY t.due LIMIT 40",  # astraforge-ignore: python-sql-text every part is our own text with ? marks
        *teams,
        *one,
        a,
        b,
    ):
        lines.append(
            {
                "kind": r["type"].capitalize(),
                "name": f"{r['code']}-{r['number']} {r['title']}",
                "from": _date(r["created"]).isoformat(),
                "to": r["due"],
                "ref": ["ticket", r["id"], f"{r['code']}-{r['number']}", r["title"]],
            }
        )
    if not one and me.can("pipeline.read"):
        low, high = (datetime.datetime.combine(d, datetime.time(), datetime.UTC).timestamp() for d in (first, last))
        where, teams = access.only("pipeline.read", "f.team_id")
        for r in db.rows(
            f"SELECT f.name,f.starts,f.ends FROM freezes f WHERE {where} AND f.ends>=? AND f.starts<=? ORDER BY f.starts LIMIT 20",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
            low,
            high,
        ):
            lines.append(
                {
                    "kind": "Freeze",
                    "name": r["name"],
                    "from": _date(r["starts"]).isoformat(),
                    "to": _date(r["ends"]).isoformat(),
                    "ref": None,
                }
            )
        where, teams = access.only("pipeline.read", "r.team_id")
        for r in db.rows(
            f"SELECT r.id,r.version,r.created,r.finished,e.name AS environment FROM releases r JOIN environments e ON e.id=r.environment_id WHERE {where} AND r.created>=? ORDER BY r.created DESC LIMIT 20",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
            low,
        ):
            day = _date(r["finished"] or r["created"]).isoformat()
            lines.append(
                {
                    "kind": "Release",
                    "name": f"{r['version']} to {r['environment']}",
                    "from": day,
                    "to": day,
                    "ref": ["release", r["id"], r["version"], f"{r['version']} to {r['environment']}"],
                }
            )
    lines.sort(key=lambda x: (x["from"], x["to"]))
    return (
        {"lines": lines, "from": a, "to": b, "today": today.isoformat()}
        if lines
        else {"none": "Nothing with a date in this time. Give sprints and epics a date to see them here."}
    )


# -- the risk of each application ----------------------------------------------------------------
RISK = "10 points for each open critical issue, 5 for a high, 1 for a medium one, and twice as many when its deadline has passed. The sum is multiplied by the importance of the application, from 1 to 4."


def _risk(views, block: dict) -> dict:
    today, (where, teams) = datetime.date.today().isoformat(), access.only("application.read", "a.team_id")
    issues, seen = access.only("scan.read", "i.team_id")
    rows = views.db.rows(
        f"SELECT a.id,a.name,a.owner,a.importance,(SELECT count(*) FROM application_repos r WHERE r.application_id=a.id) AS repos FROM applications a WHERE {where} ORDER BY lower(a.name) LIMIT 500",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
        *teams,
    )
    if not rows:
        return {"none": "There are no applications yet."}
    found: dict[str, dict] = {}
    for r in views.db.rows(
        f"SELECT i.application_id AS app,i.severity,CASE WHEN i.due<? THEN 1 ELSE 0 END AS late,count(*) AS n FROM issues i WHERE {issues} AND i.state='open' AND i.joined_to IS NULL AND i.application_id IS NOT NULL GROUP BY 1,2,3",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
        today,
        *seen,
    ):
        mine = found.setdefault(r["app"], {"points": 0, 4: 0, 3: 0, "late": 0})
        mine["points"] += {4: 10, 3: 5, 2: 1}.get(r["severity"], 0) * r["n"] * (2 if r["late"] else 1)
        mine["late"] += r["n"] if r["late"] else 0
        if r["severity"] > 2:
            mine[r["severity"]] += r["n"]
    out = []
    for r in rows:
        mine = found.get(r["id"], {"points": 0, 4: 0, 3: 0, "late": 0})
        out.append(
            (
                mine["points"] * max(1, r["importance"]),
                {
                    "ref": ["application", r["id"], r["name"], r["name"]],
                    "title": r["name"],
                    "cells": [
                        mine["points"] * max(1, r["importance"]) if r["repos"] else "Not scanned",
                        mine[4],
                        mine[3],
                        mine["late"],
                        r["owner"] or "Nobody",
                    ],
                },
            )
        )
    out.sort(key=lambda x: (-x[0], x[1]["title"].lower()))
    return {
        "columns": ["Points", "Critical", "High", "Late", "Owner"],
        "total": len(out),
        "rows": [r for _, r in out[: block["most"]]],
        "facts": [RISK],
    }


def _text(views, given: dict, known: dict) -> dict:
    text = str(given.get("text") or "").strip()[:8000]
    if not text:
        raise AppError("Write the text of this block.")
    return {"text": text}


BLOCKS = {
    "number": Block("One number", '"of", "filter"', "app.use", _source, _count, ("of", "filter")),
    "list": Block("List", '"of", "filter", "most"', "app.use", _listed, _rows, ("of", "filter", "most")),
    "table": Block(
        "Table",
        '"of", "filter", and "columns" and "most" for one line for each item, or "by" to count in groups',
        "app.use",
        _listed,
        _rows,
        ("of", "filter", "by", "most"),
    ),
    "chart": Block(
        "Bars",
        '"of", "filter", "by", and "count": "points" for the points of tickets',
        "app.use",
        _grouped,
        _groups,
        ("of", "filter", "by", "count"),
    ),
    "board": Block(
        "Board",
        '"filter" of tickets',
        "work.read",
        lambda v, given, known: {"filter": _source(v, {**given, "of": "tickets"}, known)["filter"], "of": "tickets"},
        _board,
        ("filter",),
    ),
    "burndown": Block(
        "Burndown to a deadline",
        '"project" (its number or name) or "under" (the key of an epic), "sprint": true for the running sprint, "until" (a date such as 2027-03-31, else the end of the sprint or of the epic), "count": "points". With a forecast',
        "work.read",
        _until,
        _burndown,
        ("project", "sprint", "until", "count"),
    ),
    "velocity": Block(
        "Speed of the last sprints",
        '"project"',
        "work.read",
        lambda v, given, known: v.project(given, known),
        _speed,
        ("project",),
    ),
    "timeline": Block(
        "Timeline",
        '"project" (else everything), "days" (how far it looks ahead). Sprints, epics with a date, freezes and releases',
        "work.read",
        _line_check,
        _line_read,
        ("project", "days"),
    ),
    "risk": Block(
        "Risk of each application",
        '"most"',
        "application.read",
        lambda v, given, known: {"most": _number(given.get("most"), 1, 100, 20)},
        _risk,
        ("most",),
    ),
    "text": Block(
        "Text",
        '"text" in Markdown. It is fixed and does not change with the work, so never write numbers in it',
        "app.use",
        _text,
        lambda v, block: {"text": block["text"]},
        ("text",),
    ),
}
READY = {  # name: (title, about, needs a project, blocks). "project_id" is put in where a project is needed
    "deadline": (
        "Will we make it?",
        "The work that is left beside the deadline, with a forecast",
        True,
        [
            {"show": "burndown", "project_id": "", "title": "Work left until the deadline", "wide": True},
            {"show": "number", "of": "tickets", "filter": {"project_id": "", "late": True}, "title": "Late tickets"},
            {
                "show": "number",
                "of": "tickets",
                "filter": {"project_id": "", "no_owner": True},
                "title": "Without an owner",
            },
            {"show": "timeline", "project_id": "", "title": "What comes next", "wide": True},
        ],
    ),
    "sprint": (
        "Our sprint",
        "The running sprint, what is late and where the work stands",
        True,
        [
            {"show": "burndown", "project_id": "", "sprint": True, "title": "Work left in the sprint", "wide": True},
            {
                "show": "board",
                "filter": {"project_id": "", "running_sprint": True},
                "title": "Where the work stands",
                "wide": True,
            },
            {"show": "velocity", "project_id": "", "title": "Speed of the last sprints"},
            {"show": "list", "of": "tickets", "filter": {"project_id": "", "late": True}, "title": "Late"},
        ],
    ),
    "risk": (
        "Security risk",
        "The risk of each application and what is late",
        False,
        [
            {"show": "risk", "title": "Risk of each application", "wide": True},
            {"show": "chart", "of": "issues", "by": "severity", "title": "Open issues by severity"},
            {"show": "chart", "of": "issues", "by": "repository", "title": "Open issues by repository"},
            {"show": "list", "of": "issues", "filter": {"late": True}, "title": "Past the deadline", "wide": True},
        ],
    ),
    "releases": (
        "Releases",
        "What went out, what waits and what failed",
        False,
        [
            {"show": "number", "of": "releases", "filter": {"state": "asked"}, "title": "Waiting for a decision"},
            {"show": "number", "of": "changes", "filter": {"state": "asked"}, "title": "Changes to review"},
            {
                "show": "chart",
                "of": "releases",
                "by": "state",
                "filter": {"days": 30},
                "title": "Releases of the last 30 days",
            },
            {"show": "table", "of": "releases", "most": 10, "title": "The last releases", "wide": True},
        ],
    ),
}


class Views:
    def __init__(self, app):
        self.app, self.db = app, app.db
        self.blocks, self.ready = dict(BLOCKS), dict(READY)  # a module may add its own in `start`
        self.offers: dict[str, Callable] = {}  # more lists for the form, from modules
        self.around: list[
            Callable
        ] = []  # (block, today, deadline) -> a sentence about what else changes a forecast, such as holidays

    def project(self, given: dict, known: dict) -> dict:
        """The project of a block, by its id, the number of an item, or its name."""
        if not places.ID.fullmatch(str(given.get("project_id"))):
            given = {"project_id": self.app.focus.project(given, known)}
        found = self.app.places.open("project", given["project_id"])
        return {"project_id": found["id"], "project": found["title"]}

    def check(self, content: dict, known: dict | None = None) -> dict:
        """Only what is in the tables is kept. So a recipe holds nothing that could reach further than its blocks."""
        given = content.get("blocks")
        if not isinstance(given, list) or not given:
            raise AppError("A view needs at least one block.")
        if len(given) > MOST:
            raise AppError(f"A view has at most {MOST} blocks.")
        blocks = []
        for data in given:
            block = self.blocks.get(str(data.get("show") or "").lower()) if isinstance(data, dict) else None
            if not block or not access.current().can(block.right):
                raise AppError(
                    f"A block shows one of: {', '.join(b for b, x in self.blocks.items() if access.current().can(x.right))}."
                )
            blocks.append(
                {
                    "show": str(data["show"]).lower(),
                    "title": _words(data.get("title"), 120) or block.title,
                    **({"wide": True} if data.get("wide") else {}),
                    **block.check(self, data, known or {}),
                }
            )
        return {"blocks": blocks}

    def read(self, content: dict) -> list[dict]:
        """What the blocks show now, for the person who looks. A block that this person may not see says only that."""
        out = []
        for data in content.get("blocks", []):
            block, shown = (
                self.blocks.get(data["show"]),
                {"show": data["show"], "title": data["title"], "wide": bool(data.get("wide"))},
            )
            if not block:
                out.append({**shown, "none": "The module for this block is not here."})
                continue
            try:
                if (
                    not access.current().can(block.right)
                    or data.get("of")
                    and not access.current().can(self.app.looks[data["of"]].right)
                ):
                    raise NotFound("You may not see this.")
                out.append({**shown, **block.read(self, data)})
            except AppError as exc:
                out.append({**shown, "none": str(exc)})
        return out

    def manual(self, person: access.Actor) -> str:
        """How a model writes a view, with what this person may use."""
        sources = [name for name in SOURCES if person.can(self.app.looks[name].right)]
        groups = "; ".join(f"{name}: {', '.join(SOURCES[name].groups)}" for name in sources)
        blocks = "\n".join(f"- {name}: {b.form}" for name, b in self.blocks.items() if person.can(b.right))
        return f"""SHOW {{"view": {{"title": "Security this week", "blocks": [{{"show": "chart", "of": "issues", "by": "severity", "title": "Open issues"}}, {{"show": "list", "of": "issues", "filter": {{"late": true}}, "title": "Late", "wide": true}}]}}, "open": true}}
Its numbers come from AstraForge, so never write numbers into a view. "of" is one of {", ".join(sources)}, and "filter" takes the filters of the look with the same name. "by" is one of these groups: {groups}. The blocks are:
{blocks}"""

    def catalog(self) -> dict:
        """What the form offers for a block made by hand."""
        me = access.current()
        return {
            "blocks": [
                {"id": k, "title": b.title, "parts": list(b.parts)} for k, b in self.blocks.items() if me.can(b.right)
            ],
            "sources": [
                {
                    "id": k,
                    "title": s.title,
                    "filters": {n: list(f) if isinstance(f, tuple) else f for n, f in s.filters.items()},
                    "groups": {n: g[0] for n, g in s.groups.items()},
                }
                for k, s in SOURCES.items()
                if me.can(self.app.looks[k].right)
            ],
            "ready": [{"id": k, "title": r[0], "about": r[1], "project": r[2]} for k, r in self.ready.items()],
            "projects": [{"id": p["id"], "name": p["name"]} for p in self.app.projects.list()]
            if me.can("work.read")
            else [],
            **{name: value() for name, value in self.offers.items()},
        }

    def make(self, name: str, project: str = "") -> dict:
        """One of the ready-made views, kept as an own view that can be changed."""
        ready = self.ready.get(name)
        if not ready:
            raise NotFound("That view does not exist.")
        title, _, needs, blocks = ready
        if needs:
            found = self.app.places.open("project", project)
            title = f"{title} {found['title']}"

            def put(block: dict) -> dict:
                return {
                    k: found["id"]
                    if k == "project_id"
                    else {**v, **({"project_id": found["id"], "project": found["title"]} if "project_id" in v else {})}
                    if k == "filter"
                    else v
                    for k, v in block.items()
                }

            blocks = [put(b) for b in blocks]
        allowed = [
            b
            for b in blocks
            if access.current().can(self.blocks[b["show"]].right)
            and (not b.get("of") or access.current().can(self.app.looks[b["of"]].right))
        ]
        return self.app.day.keep({"kind": "view", "title": title, "content": {"blocks": allowed}})

    def show(self, given: dict, known: dict, change: str | None) -> dict:
        """A view that the AI has put together. A change replaces the recipe, and the one before stays for one step back."""
        title, content = _words(given.get("title"), 160) or "View", self.check(given, known)
        if change:
            old = self.app.day.open(change)
            if old["own"] and old["kind"] == "view":
                self.app.day.rewrite(
                    change,
                    {
                        "title": title if given.get("title") else old["title"],
                        "content": content,
                        "version": old["version"],
                    },
                )
                return {"id": change, "title": title if given.get("title") else old["title"], "changed": True}
        return {**self.app.day.keep({"kind": "view", "title": title, "content": content}), "changed": False}

    # -- in words ---------------------------------------------------------------------------
    @staticmethod
    def lines(block: dict) -> list[tuple[str, list | None]]:
        """A block as plain lines, each with the item that it is about."""
        if "none" in block:
            return [(block["none"], None)]
        if "value" in block:
            return [(str(block["value"]) + (f" ({block['note']})" if block.get("note") else ""), None)]
        if "bars" in block:
            return [(f"{name}: {n}", None) for name, n in block["bars"]] or [("Nothing found.", None)]
        if "rows" in block:
            out = [
                (
                    f"{r['title']} | {', '.join(f'{c} {v}' for c, v in zip(block['columns'], r['cells']) if v not in ('', None))}",
                    r["ref"],
                )
                for r in block["rows"]
            ]
            return [
                *out,
                *([(f"{block['total']} in all, {len(out)} shown.", None)] if block["total"] > len(out) else []),
                *((f, None) for f in block.get("facts", [])),
            ] or [("Nothing found.", None)]
        if "lanes" in block:
            return [(f"{lane['name']}: {lane['total']}", None) for lane in block["lanes"]]
        if "pairs" in block:
            return [
                *(
                    (f"{p['name']}: planned {p['planned']}, done {p['done']} {block['unit']}", None)
                    for p in block["pairs"]
                ),
                *((f, None) for f in block["facts"]),
            ]
        if "lines" in block:
            return [
                (f"{x['kind']} {x['name']}: {x['from']}{' to ' + x['to'] if x['to'] != x['from'] else ''}", x["ref"])
                for x in block["lines"]
            ]
        if "points" in block:
            return [
                (f"{p['at']}: {'no data' if p['value'] is None else p['value']}", None) for p in block["points"]
            ] + [(f, None) for f in block.get("facts", [])]
        if "facts" in block:
            return [(f, None) for f in block["facts"]]
        return [(block.get("text", ""), None)]

    def report(self, item: str) -> dict:
        """The numbers of now as a document, for people who want to read and not to look. It does not change any more."""
        found = self.app.day.open(item)
        if found["kind"] != "view":
            raise AppError("Only a view can become a report.")
        out, now = (
            [
                f"Numbers of {time.strftime('%Y-%m-%d %H:%M', time.gmtime())} UTC, as {access.current().name} may see them. They do not change in this document."
            ],
            self.read(found["content"]),
        )
        for block in now:
            out += ["", f"## {block['title']}", ""]
            if block.get("text"):
                out.append(block["text"])
            elif block.get("rows"):
                cell = lambda v: str(v if v is not None else "").replace("|", "/").replace("\n", " ")
                out += ["| Item | " + " | ".join(block["columns"]) + " |", "|" + " --- |" * (len(block["columns"]) + 1)]
                out += [
                    f"| {cell(' '.join(filter(None, [r['ref'][2] if r['ref'] and r['ref'][0] == 'ticket' else '', r['title']])))} | "
                    + " | ".join(cell(c) for c in r["cells"])
                    + " |"
                    for r in block["rows"]
                ]
                out += [
                    "",
                    *(
                        [f"{block['total']} in all, {len(block['rows'])} shown."]
                        if block["total"] > len(block["rows"])
                        else []
                    ),
                    *block.get("facts", []),
                ]
            else:
                out += (
                    [f"- {line}" for line, _ in self.lines(block)]
                    if "value" not in block
                    else [f"**{self.lines(block)[0][0]}**"]
                )
        return self.app.day.keep(
            {"kind": "document", "title": f"Report: {found['title']}"[:160], "content": {"text": "\n".join(out)}}
        )


def look(app, q: dict):
    """The own and shared views. When one is found, what it shows comes too."""
    from .ask import Item

    words = _words(q.get("text")).lower().split()
    found = [
        m
        for m in [*app.day.made(), *app.day.shared()]
        if m["kind"] == "view"
        and (m["id"] == q.get("id") or not q.get("id") and all(w in m["title"].lower() for w in words))
    ]
    if len(found) != 1:
        return [
            Item(f"{m['title']} | view, {'own' if m['own'] else 'by ' + m['author']}", "made", m["id"])
            for m in found[:40]
        ], len(found)
    out = [Item(found[0]["title"], "made", found[0]["id"])]
    for block in app.views.read(app.day.open(found[0]["id"])["content"]):
        for text, ref in Views.lines(block)[:15]:
            out.append(Item(f"{block['title']}: {text}", *(ref[:2] if ref else ())))
    return out[:40], len(out)


__all__ = ["Block", "Rows", "Views", "forecast", "look"]
