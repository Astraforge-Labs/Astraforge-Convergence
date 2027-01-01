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

from .errors import AppError

LIMIT = 450
TITLE = {"title", "task", "ticket", "what to do", "check", "checklist item", "task name", "action"}
DESCRIPTION = {"description", "what should happen", "expected result", "acceptance criteria", "expected", "notes"}
STATUS = {"status", "result", "state"}
PRIORITY = {"priority", "level", "severity"}
OWNER = {"owner", "assignee", "assigned to"}
DUE = {"due", "due date", "deadline", "end date"}
AREA = {"area", "category", "component"}
DONE = {"done", "works", "passed", "complete", "completed", "closed", "success"}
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


def _header(cells: list[str]) -> dict[str, int] | None:
    names = [re.sub(r"\s+", " ", c.strip().casefold()) for c in cells]
    found = {}
    for key, aliases in (
        ("title", TITLE),
        ("description", DESCRIPTION),
        ("status", STATUS),
        ("priority", PRIORITY),
        ("owner", OWNER),
        ("due", DUE),
        ("area", AREA),
    ):
        places = [i for i, name in enumerate(names) if name in aliases]
        if len(places) > 1:
            raise AppError("The checklist has ambiguous columns. Choose one header per field.")
        if places:
            found[key] = places[0]
    return found if "title" in found else None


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


def _rows(entries: Iterable[tuple[str, list[str]]], excel: bool = False) -> list[dict]:
    columns, result = None, []
    for source, cells in entries:
        if not any(c.strip() for c in cells):
            continue
        if columns is None:
            columns = _header(cells)
            continue

        def cell(key):
            n = columns.get(key, -1)
            return cells[n].strip() if 0 <= n < len(cells) else ""

        title, status = cell("title"), cell("status")
        if not title:
            raise AppError(f"The checklist has a populated row without a task title ({source}).")
        if status.casefold() in DONE:
            continue
        description = "\n".join(
            [
                f"Source: {source}",
                *([f"Expected or description: {cell('description')}"] if cell("description") else []),
                *([f"Original status: {status}"] if status else []),
                *([f"Original priority: {cell('priority')}"] if cell("priority") else []),
                *([f"Area: {cell('area')}"] if cell("area") else []),
                *([f"Full title: {title}"] if len(title) > 240 else []),
            ]
        )
        due, note = _date(cell("due"), excel)
        if note:
            description += "\n" + note
        result.append(
            {
                "source": source,
                "title": title[:240],
                "description": description[:20000],
                "priority": LEVELS.get(cell("priority").casefold(), 2),
                "owner": cell("owner"),
                "due": due,
                "date_note": note,
            }
        )
        if len(result) > LIMIT:
            raise AppError(f"Import at most {LIMIT} open checklist rows at a time.")
    if columns is None:
        return []
    return result


def read_xlsx(text: str) -> list[dict]:
    tables, entries, sheet = [], [], ""
    for line in text.splitlines():
        if line.startswith("## Sheet: "):
            if entries:
                tables.extend(_rows(entries, excel=True))
            sheet = line[len("## Sheet: ") :]
            entries = []
            if sheet.endswith(" (hidden)"):
                sheet = ""
        elif sheet and (match := re.fullmatch(r"(\d+):\s?(.*)", line)):
            entries.append((f"{sheet} row {match[1]}", match[2].split(" | ")))
    if entries:
        tables.extend(_rows(entries, excel=True))
    if not tables or len(tables) > LIMIT:
        raise AppError("No open checklist rows were found, or the checklist is too large. Check the column headings.")
    return tables


def read_csv(text: str) -> list[dict]:
    try:
        reader = csv.reader(io.StringIO(text), strict=True)
        result = _rows((f"CSV row {reader.line_num}", row) for row in reader)
    except csv.Error:
        raise AppError("This CSV is not a complete, valid table.") from None
    if not result:
        raise AppError("No open checklist rows were found. Use a Title, Task or What to do column.")
    return result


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
