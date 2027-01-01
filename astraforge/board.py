# SPDX-License-Identifier: AGPL-3.0-only
"""The design of a project's board: item types, states, allowed moves, own fields, limits and what a card shows.

Every state belongs to one of four fixed categories. Reports count categories, so renaming a state changes no report.
"""

from __future__ import annotations

import datetime
import json
import re

from .errors import AppError, Conflict

CATEGORIES = ("Proposed", "In progress", "Resolved", "Completed")
TYPES = {
    "epic": 0,
    "feature": 1,
    "story": 2,
    "task": 3,
    "bug": 3,
    "finding": 3,
}  # a parent must stand on a higher level
KINDS = ("text", "number", "date", "choice", "checkbox")
OWN = ("description", "owner", "points", "due")  # built-in fields that a state can require
CARD = ("type", "priority", "owner", "points", "due", "links", "parent")
START = {
    "version": 0,
    "states": [
        {"id": f"s{i}", "name": name, "category": i, "limit": None}
        for i, name in enumerate(("Backlog", "In progress", "Review", "Done"))
    ],
    "moves": None,
    "types": ["story", "task", "bug"],
    "fields": [],
    "required": {},
    "card": ["type", "priority", "owner", "points", "due", "links"],
}


def read(text: str | None) -> dict:
    return {**START, **json.loads(text)} if text else START


def _name(value, what: str) -> str:
    name = " ".join(str(value or "").split())[:60]
    if not name:
        raise AppError(f"Enter a name for each {what}.")
    return name


def _id(value, prefix: str, used: set[str]) -> str:
    found = str(value or "")
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", found) or found in used:
        n = 1
        while f"{prefix}{n}" in used:
            n += 1
        found = f"{prefix}{n}"
    used.add(found)
    return found


def check(data: dict, old: dict) -> dict:
    """A design from the outside, made safe. States and fields keep their ids, because tickets refer to them."""
    if data.get("version") != old["version"]:
        raise Conflict("Someone else changed this board in the meantime. Open the design again.")
    states, used = [], {s["id"] for s in old["states"]} if not data.get("states") else set()
    given = data.get("states") or old["states"]
    if not isinstance(given, list) or len(given) > 20:
        raise AppError("A board can have up to 20 states.")
    known = {s["id"] for s in given if isinstance(s, dict) and s.get("id")}
    for state in given:
        category = state.get("category")
        limit = state.get("limit")
        if (
            category not in (0, 1, 2, 3)
            or limit not in (None, "", 0)
            and not (str(limit).isdigit() and int(limit) <= 999)
        ):
            raise AppError("Each state needs a category, and a limit is a number up to 999.")
        used_now = {s["id"] for s in states}
        states.append(
            {
                "id": _id(state.get("id"), "s", used_now | (known - {state.get("id")})),
                "name": _name(state.get("name"), "state"),
                "category": category,
                "limit": int(limit) if limit else None,
            }
        )
    names = [s["name"].lower() for s in states]
    if len(set(names)) != len(names):
        raise AppError("Two states have the same name.")
    if [s["category"] for s in states] != sorted(s["category"] for s in states):
        raise AppError("Order the states from Proposed to Completed.")
    if not {0, 3} <= {s["category"] for s in states}:
        raise AppError("A board needs at least one state for Proposed and one for Completed.")
    ids = {s["id"] for s in states}

    fields, used = [], set()
    for field in (data.get("fields") or [])[:40]:
        kind = field.get("kind")
        choices = (
            [c for c in dict.fromkeys(" ".join(str(c).split())[:60] for c in field.get("choices") or []) if c][:50]
            if kind == "choice"
            else []
        )
        if kind not in KINDS or kind == "choice" and not choices:
            raise AppError("Each field needs a kind, and a choice needs its values.")
        fields.append(
            {
                "id": _id(field.get("id"), "f", used),
                "name": _name(field.get("name"), "field"),
                "kind": kind,
                "choices": choices,
            }
        )
    if len({f["name"].lower() for f in fields}) != len(fields):
        raise AppError("Two fields have the same name.")

    moves = data.get("moves")
    if moves is not None:
        moves = {s: [t for t in (moves.get(s) or []) if t in ids and t != s] for s in ids}
    names_ok = {*OWN, *(f["id"] for f in fields)}
    types = [t for t in TYPES if t in (data.get("types") or old["types"])]
    if not types:
        raise AppError("Choose at least one type of item.")
    return {
        "version": old["version"] + 1,
        "states": states,
        "moves": moves,
        "types": types,
        "fields": fields,
        "required": {
            s: [f for f in wanted if f in names_ok]
            for s, wanted in (data.get("required") or {}).items()
            if s in ids and wanted
        },
        "card": [
            c
            for c in (data.get("card") if data.get("card") is not None else old["card"])
            if c in CARD or c in {f["id"] for f in fields}
        ],
    }


def state_of(design: dict, state: str, stage: int) -> dict:
    """The state of a ticket. One whose state is gone, or that an older version moved, stands in the first state of its category."""
    for found in design["states"]:
        if found["id"] == state and found["category"] == stage:
            return found
    same = [s for s in design["states"] if s["category"] == stage] or [
        s for s in design["states"] if s["category"] <= stage
    ][-1:]
    return same[0]


def values(design: dict, given: dict, old: dict | None = None) -> dict:
    """The own fields of one ticket."""
    found = dict(old or {})
    for field in design["fields"]:
        if field["id"] not in (given or {}):
            continue
        value, kind = given[field["id"]], field["kind"]
        try:
            if value in (None, ""):
                found.pop(field["id"], None)
                continue
            if kind == "number":
                value = float(value)
                value = int(value) if value == int(value) else value
            elif kind == "date":
                value = datetime.date.fromisoformat(str(value)).isoformat()
            elif kind == "checkbox":
                value = value is True or str(value).lower() == "true"
            elif kind == "choice" and value not in field["choices"]:
                raise ValueError
            else:
                value = str(value)[:2000]
        except (TypeError, ValueError, OverflowError):
            raise AppError(f"{field['name']} is not valid.") from None
        found[field["id"]] = value
    return found


def missing(design: dict, state: dict, ticket: dict, fields: dict) -> list[str]:
    """Names of the fields that this state needs and that are empty."""
    names = {f["id"]: f["name"] for f in design["fields"]} | {o: o.capitalize() for o in OWN}
    return [
        names[f] for f in design["required"].get(state["id"], []) if not (fields.get(f) if f not in OWN else ticket[f])
    ]


def allowed(design: dict, start: dict, target: dict) -> None:
    if (
        start["id"] != target["id"]
        and design["moves"] is not None
        and target["id"] not in design["moves"].get(start["id"], [])
    ):
        raise Conflict(f"This board does not allow a move from {start['name']} to {target['name']}.")
