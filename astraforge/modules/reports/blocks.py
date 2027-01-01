# SPDX-License-Identifier: AGPL-3.0-only
"""The measures as blocks of a view: one number for a period, or its course."""

from __future__ import annotations

import datetime

from ...errors import AppError
from ...views import Block
from .measures import MEASURES, Measures

UNIT = {"share": "%", "average": " days"}


def add(views, measures: Measures) -> None:
    def check(views, given: dict, known: dict) -> dict:
        measure = str(given.get("measure") or "").lower()
        if measure not in MEASURES:
            raise AppError(f"A measure is one of: {', '.join(MEASURES)}.")
        try:
            days = max(7, min(1000, int(given.get("days") or 90)))
        except (TypeError, ValueError):
            raise AppError("Days is a number.") from None
        kept = {
            "measure": measure,
            "days": days,
            "step": given["step"] if given.get("step") in ("day", "week", "month") else "week",
        }
        if given.get("project") or given.get("project_id"):
            kept |= views.project(given, known)
        return kept

    def read(views, block: dict) -> dict:
        name, kind, _, definition = MEASURES[block["measure"]]
        since = datetime.datetime.now(datetime.UTC).date() - datetime.timedelta(days=block["days"] - 1)
        found = measures.read(
            {
                "measures": block["measure"],
                "since": since.isoformat(),
                "by": block["step"],
                "scope": f"project:{block['project_id']}" if block.get("project_id") else "all",
            }
        )
        if not found["series"]:
            raise AppError(f"{name} exists only for teams, not for one project.")
        series, hidden = found["series"][0], found["hidden"]
        return {
            "measure": name,
            "kind": kind,
            "unit": UNIT.get(kind, ""),
            "total": series["total"],
            "points": series["points"],
            "days": block["days"],
            "facts": [
                definition,
                *([f"{hidden} small {'team is' if hidden == 1 else 'teams are'} left out."] if hidden else []),
            ],
        }

    def total(views, block: dict) -> dict:
        shown = read(views, {**block, "step": "month"})
        return {
            "value": "No data" if shown["total"] is None else f"{shown['total']:g}{shown['unit']}",
            "note": f"{shown['measure']}, last {shown['days']} days",
            "facts": shown["facts"][:1],
        }

    names = ", ".join(f"{k} ({m[0].lower()})" for k, m in MEASURES.items())
    views.blocks["trend"] = Block(
        "Course of a measure",
        f'"measure", "days" (how far back), "step" (day, week or month), "project". A measure is one of: {names}',
        "app.use",
        check,
        read,
        ("measure", "project", "back", "step"),
    )
    views.blocks["total"] = Block(
        "One measure as a number",
        '"measure", "days", "project"',
        "app.use",
        check,
        total,
        ("measure", "project", "back"),
    )
    views.offers["measures"] = lambda: [{"id": k, "name": m[0]} for k, m in MEASURES.items()]
    views.ready["speed"] = (
        "How fast we are",
        "Finished work, the time that it takes and releases",
        False,
        [
            {"show": "trend", "measure": "done", "title": "Tickets done"},
            {"show": "trend", "measure": "days_to_done", "title": "Days from start to done"},
            {"show": "trend", "measure": "running", "title": "In progress at the same time"},
            {"show": "trend", "measure": "releases", "title": "Releases"},
        ],
    )
