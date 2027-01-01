# SPDX-License-Identifier: AGPL-3.0-only
"""Normalize checklist rows from the already isolated document reader.

Cells are data only: no formulas, commands, links or instructions are executed.
The existing reader preserves row numbers and replaces literal pipe characters
in Excel cells before separating columns. CSV uses Python's CSV parser.
"""

from __future__ import annotations

import csv
import datetime
import io
import re
from collections.abc import Iterable
from typing import NamedTuple

from .errors import AppError

LIMIT = 450
COLUMNS = {  # the headings of a field. When a table has two of them, the first in this order counts
    "title": (
        "title",
        "task name",
        "task",
        "ticket",
        "summary",
        "what to do",
        "checklist item",
        "check",
        "action",
        "activity",
        "name",
    ),
    "description": (
        "description",
        "what should happen",
        "expected result",
        "acceptance criteria",
        "expected",
        "details",
        "notes",
        "comments",
    ),
    "status": ("status", "state", "result"),
    "percent": ("% complete", "percent complete", "% done", "progress"),
    "priority": ("priority", "level", "severity"),
    "owner": ("owner", "assignee", "assigned to", "responsible", "resource names", "resource", "resources"),
    "due": ("due", "due date", "deadline", "end date", "end", "finish", "finish date"),
    "area": ("area", "category", "component"),
    "phase": ("phase", "epic", "milestone", "section", "stage", "workstream"),
    "number": ("wbs", "outline number"),
    "points": ("points", "story points"),
}
COUNTERS = {"no", "no.", "#", "id", "nr", "nr."}  # they say nothing that a ticket needs
DONE = {"done", "works", "passed", "complete", "completed", "closed", "success", "resolved", "finished"}
STARTED = {"in progress", "started", "doing", "ongoing", "active", "in review", "testing"}
LEVELS = {
    "must": 3,
    "high": 3,
    "urgent": 4,
    "critical": 4,
    "normal": 2,
    "medium": 2,
    "good to have": 2,
    "if you mention it": 1,
    "low": 1,
}


class Checklist(NamedTuple):
    rows: list[dict]
    notes: list[str]  # what the person should know before the yes: rows and columns that are left out


def _header(cells: list[str]) -> dict[str, int] | None:
    """Which column holds which field, or None when this row is no heading."""
    names = [re.sub(r"\s+", " ", c.strip().casefold()) for c in cells]
    found = {
        field: names.index(next(a for a in aliases if a in names))
        for field, aliases in COLUMNS.items()
        if any(a in names for a in aliases)
    }
    if "title" not in found or names[found["title"]] == "name" and len(found) == 1:  # "Name" alone can be anything
        return None
    return found


def _date(value: str, excel: bool = False) -> tuple[str | None, str]:
    if not value:
        return None, ""
    try:
        return datetime.date.fromisoformat(value).isoformat(), ""
    except ValueError:
        pass
    if excel and re.fullmatch(r"\d{1,7}(?:\.0+)?", value):
        try:
            serial = int(float(value))
            if not 61 <= serial <= 2958465:
                raise ValueError()
            return str(datetime.date(1899, 12, 30) + datetime.timedelta(days=serial)), ""
        except (ValueError, OverflowError):
            pass
    if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", value):
        choices = []
        for pattern in ("%d/%m/%Y", "%m/%d/%Y"):
            try:
                date = datetime.datetime.strptime(value, pattern).date().isoformat()
                if date not in choices:
                    choices.append(date)
            except ValueError:
                pass
        if choices:
            return choices[0], (
                f"Ambiguous date {value}: chose {choices[0]} (day/month/year); alternatively {choices[1]}. Review before confirming."
                if len(choices) > 1
                else ""
            )
    return None, f"Unrecognized due date {value!r}; left unset. Review before confirming."


def _state(status: str, percent: str) -> str:
    """ "done", "in progress" or nothing, from a status or from how much of the work is done."""
    status = status.casefold()
    share = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(%?)", percent)
    done = 0.0
    if share:
        done = float(share[1].replace(",", "."))
        done = done / 100 if share[2] or done > 1 else done  # Excel keeps 50 % as 0.5
    if status in DONE or done >= 1:
        return "done"
    return "in progress" if status in STARTED or done > 0 else ""


def _rows(entries: Iterable[tuple[str, list[str]]], excel: bool = False) -> Checklist:
    columns, rows, done, nameless, unused = None, [], 0, [], []
    for source, cells in entries:
        if not any(c.strip() for c in cells):
            continue
        if columns is None:
            columns = _header(cells)
            if columns:
                used = set(columns.values())
                unused = [
                    c.strip()
                    for i, c in enumerate(cells)
                    if c.strip() and i not in used and c.strip().casefold() not in COUNTERS
                ]
            continue
        row = {k: cells[n].strip() if n < len(cells) else "" for k, n in columns.items()}
        get = lambda key, row=row: row.get(key, "")
        title = get("title")
        if not title:
            nameless.append(source)
            continue
        state = _state(get("status"), get("percent"))
        if state == "done":
            done += 1
            continue
        due, note = _date(get("due"), excel)
        about = (
            ("Source", source),
            ("Expected or description", get("description")),
            ("Original status", get("status")),
            ("Original priority", get("priority")),
            ("Area", get("area")),
            ("Full title", title if len(title) > 240 else ""),
        )
        description = "\n".join([*(f"{name}: {value}" for name, value in about if value), *([note] if note else [])])
        points = re.fullmatch(r"(\d{1,3})(?:\.0+)?", get("points"))
        rows.append(
            {
                "source": source,
                "title": title[:240],
                "description": description[:20000],
                "priority": LEVELS.get(get("priority").casefold(), 2),
                "owner": get("owner"),
                "due": due,
                "date_note": note,
                "state": state,
                "phase": get("phase")[:240],
                "number": get("number").rstrip("."),
                "points": int(points[1]) if points else 0,
            }
        )
        if len(rows) > LIMIT:
            raise AppError(f"This file has more than {LIMIT} open rows. Import it in parts.")
    return Checklist(rows, _notes(done, nameless, unused))


def _notes(done: int, nameless: list[str], unused: list[str]) -> list[str]:
    notes = []
    if done:
        notes.append(
            f"{done} {'row is' if done == 1 else 'rows are'} done already and {'was' if done == 1 else 'were'} left out."
        )
    if nameless:
        few = ", ".join(nameless[:5]) + (f" and {len(nameless) - 5} more" if len(nameless) > 5 else "")
        notes.append(f"Without a title, so left out: {few}.")
    if unused:
        notes.append(f"These columns were not taken over: {', '.join(dict.fromkeys(unused))}.")
    return notes


def read_xlsx(text: str) -> Checklist:
    rows, notes, entries, sheet = [], [], [], ""

    def close() -> None:
        found = _rows(entries, excel=True)
        rows.extend(found.rows)
        notes.extend(n for n in found.notes if n not in notes)
        entries.clear()

    for line in text.splitlines():
        if line.startswith("## Sheet: "):
            close()
            sheet = line[len("## Sheet: ") :]
            if sheet.endswith(" (hidden)"):
                sheet = ""
        elif sheet and (match := re.fullmatch(r"(\d+):\s?(.*)", line)):
            entries.append((f"{sheet} row {match[1]}", match[2].split(" | ")))
    close()
    if len(rows) > LIMIT:
        raise AppError(f"This file has more than {LIMIT} open rows. Import it in parts.")
    return _some(Checklist(rows, notes))


def read_csv(text: str) -> Checklist:
    first = next((x for x in text.splitlines() if x.strip()), "")
    mark = max(",;\t", key=first.count)  # a comma wins when nothing else stands there more often
    try:
        reader = csv.reader(io.StringIO(text), strict=True, delimiter=mark)
        return _some(_rows((f"CSV row {reader.line_num}", row) for row in reader))
    except csv.Error:
        raise AppError("This CSV is not a complete, valid table.") from None


def _some(found: Checklist) -> Checklist:
    if found.rows:
        return found
    raise AppError(
        "I found no open rows in this file. "
        + (" ".join(found.notes) or "It needs a heading such as Title, Task or Summary above the rows.")
    )


def tree(rows: list[dict]) -> list[dict]:
    """Puts rows below each other, by their outline numbers such as 1.2.1, or below the phase that they name."""
    by_number = {r["number"]: r for r in rows if re.fullmatch(r"\d+(?:\.\d+)*", r.get("number") or "")}
    top, phases = [], {}
    for r in rows:
        parts = (r.get("number") or "").split(".")
        above = next(
            (by_number[key] for n in range(min(len(parts) - 1, 3), 0, -1) if (key := ".".join(parts[:n])) in by_number),
            None,
        )
        if above is not None and above is not r:
            above.setdefault("tickets", []).append(r)
        elif r.get("phase"):
            if r["phase"] not in phases:
                phases[r["phase"]] = {"title": r["phase"], "tickets": []}
                top.append(phases[r["phase"]])
            phases[r["phase"]]["tickets"].append(r)
        else:
            top.append(r)
    return top


def schedule(tickets: list[dict], start: str, end: str, sprint_days: int = 7) -> tuple[list[dict], list[datetime.date]]:
    """Allocate only undated work across business days; preserve supplied due dates."""
    try:
        first, last = datetime.date.fromisoformat(start), datetime.date.fromisoformat(end)
    except (ValueError, TypeError):
        raise AppError("Use real start and end dates before scheduling a checklist.") from None
    if not 0 <= (last - first).days <= 365 or not 1 <= sprint_days <= 31:
        raise AppError("Schedule at most one year, with sprints of 1 to 31 days.")
    dates = [first + datetime.timedelta(days=n) for n in range((last - first).days + 1)]
    weekdays = [date for date in dates if date.weekday() < 5]
    if not weekdays:
        raise AppError("Choose a schedule with at least one business day.")
    sprints = [
        {
            "name": f"Sprint {i // sprint_days + 1}",
            "starts": str(dates[i]),
            "ends": str(dates[min(i + sprint_days - 1, len(dates) - 1)]),
        }
        for i in range(0, len(dates), sprint_days)
    ]
    if len(sprints) > 50:
        raise AppError("A checklist can create at most 50 sprints.")
    for i, ticket in enumerate(tickets):
        due = ticket.get("due") or str(weekdays[i * len(weekdays) // len(tickets)])
        ticket["due"] = due
        for sprint in sprints:
            if sprint["starts"] <= due <= sprint["ends"]:
                ticket["sprint"] = sprint["name"]
                break
    return sprints, weekdays
