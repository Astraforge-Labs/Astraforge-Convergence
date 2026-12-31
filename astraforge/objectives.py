# SPDX-License-Identifier: AGPL-3.0-only
"""Private work-request progress. Persisted plan steps and database records are evidence.

The checklist is a routing aid, not permission or a semantic proof that the
person's entire free-text request has been satisfied.
"""
from __future__ import annotations

import json
import re
import time

from . import access
from .db import new_id

KINDS = {
    "Project": r"\bprojects?\b",
    "Board tickets": r"\b(tickets?|boards?|tasks?|stories|epics?|checklists?)\b",
    "Sprints": r"\bsprints?\b",
    "Personal to-dos": r"\bto[ -]?dos?\b",
    "Calendar reminders": r"\b(reminders?|calendar|events?|meetings?|appointments?)\b",
    "Goals": r"\bgoals?\b",
    "Deployment plan": r"\bdeployment plans?\b",
    "Applications": r"\bapplications?\b",
    "Environments": r"\benvironments?\b",
    "Connections": r"\b(connections?|connect)\b",
}


MAX_ITEMS = 500


def _name(value: str) -> str:
    return " ".join(value.casefold().split())


def kinds(request: str, spreadsheet=False) -> list[dict]:
    """Extract explicit quantities and simple colon-delimited names from human intent."""
    items = []
    for area, pattern in KINDS.items():
        match = re.search(pattern, request, re.I)
        if not match:
            continue
        before = request[:match.start()]
        quantity = re.search(r"(\d{1,6})\s+$", before)
        count = int(quantity[1]) if quantity else 1
        count = max(1, count)
        names = []
        if quantity:
            tail = request[match.end():]
            if re.match(r"\s*:", tail):
                tail = tail.split(":", 1)[1].split("\n", 1)[0].split(";", 1)[0]
                candidates = [v.strip(" .\"'") for v in re.split(r",|\s+and\s+", tail) if v.strip()]
                if len(candidates) == count and all(0 < len(n) <= 240 for n in candidates):
                    names = candidates[:MAX_ITEMS]
        items.append({"area": area, "count": count, "names": names, "exact": bool(quantity)})
    if spreadsheet and (not items or any(i["area"] == "Board tickets" for i in items) or re.search(r"\bproject plan\b", request, re.I)) and not any(i["area"] == "Project" for i in items):
        items.insert(0, {"area": "Project", "count": 1, "names": [], "exact": False})
    return items or [{"area": "Other requested work", "count": 1, "names": [], "exact": False}]


def _spec(items: list) -> list[dict]:
    """Normalize legacy strings and validate model-proposed requirements."""
    out = []
    for item in items[:MAX_ITEMS]:
        if isinstance(item, str):
            item = {"area": item, "count": 1, "names": [], "exact": False}
        if not isinstance(item, dict) or item.get("area") not in (*KINDS, "Other requested work"):
            continue
        count, names = item.get("count", 1), item.get("names", [])
        if type(count) is not int or not 1 <= count <= 999999 or not isinstance(names, list) or len(names) > MAX_ITEMS or any(not isinstance(n, str) or not n.strip() or len(n) > 240 for n in names):
            continue
        out.append({"area": item["area"], "count": max(count, len(names)), "names": names, "exact": bool(item.get("exact", True))})
    return out


def _merge(base: list, proposed: list) -> list[dict]:
    # Explicit user quantities and names are fixed; model proposals fill gaps.
    combined = {i["area"]: i for i in _spec(base)}
    for item in _spec(proposed):
        area = item["area"]
        old = combined.get(area)
        if old and old["exact"]:
            if not old["names"] and len(item["names"]) <= old["count"]:
                old["names"] = item["names"]
            continue
        names = (old or {}).get("names", [])
        names = names + [n for n in item["names"] if _name(n) not in {_name(v) for v in names}]
        combined[area] = {"area": area, "count": max((old or {}).get("count", 1), item["count"], len(names)), "names": names[:MAX_ITEMS], "exact": item["exact"]}
    if len(combined) > 1:
        combined.pop("Other requested work", None)
    return list(combined.values())


def step_name(step: dict) -> str:
    body = step["request"][2]
    return next((body[k] for k in ("title", "text", "name") if isinstance(body.get(k), str)), step.get("text", ""))


def creates(step: dict) -> bool:
    method, path, *_ = step["request"]
    path = path.get("path", "") if isinstance(path, dict) else path
    return method == "POST" and bool(re.fullmatch(r"/api/(?:projects|todos|events|goals|applications|environments|connections|projects/[^/]+/(?:tasks|sprints))", path))


def category(step: dict) -> str:
    method, path, *_ = step["request"]
    path = path.get("path", "") if isinstance(path, dict) else path
    if path == "/api/projects":
        return "Project"
    if re.search(r"/api/(?:projects/[^/]+/)?tasks(?:/|$)", path):
        return "Board tickets"
    if re.search(r"/api/(?:projects/[^/]+/)?sprints(?:/|$)", path):
        return "Sprints"
    for part, name in (("todos", "Personal to-dos"), ("events", "Calendar reminders"),
                       ("goals", "Goals"), ("applications", "Applications"), ("environments", "Environments"),
                       ("connections", "Connections")):
        if path == "/api/" + part or path.startswith("/api/" + part + "/"):
            return name
    return "Other requested work"


# Fixed queries only. A creation is verified by its returned database identity, not
# a prose claim or the mere existence of a similarly named unrelated record.
CREATED = {
    "Project": "SELECT name AS name FROM projects WHERE id=?",
    "Board tickets": "SELECT title AS name FROM tasks WHERE id=?",
    "Sprints": "SELECT name AS name FROM sprints WHERE id=?",
    "Personal to-dos": "SELECT text AS name FROM todos WHERE id=? AND person_id=?",
    "Calendar reminders": "SELECT title AS name FROM events WHERE id=? AND person_id=?",
    "Goals": "SELECT title AS name FROM goals WHERE id=? AND person_id=?",
    "Applications": "SELECT name AS name FROM applications WHERE id=?",
    "Environments": "SELECT name AS name FROM environments WHERE id=?",
    "Connections": "SELECT name AS name FROM connections WHERE id=?",
}


class Objectives:
    def __init__(self, db):
        self.db = db

    def start(self, conversation: str, request: str, items: list) -> str:
        record, now = new_id(), time.time()
        with self.db.write() as db:
            db.execute("INSERT INTO objectives(id,conversation_id,person_id,request,items,created,updated) VALUES(?,?,?,?,?,?,?)",
                       (record, conversation, access.current().id, request[:6000], json.dumps(_spec(items)), now, now))
        return record

    def propose(self, record: str, proposed: list) -> bool:
        """Freeze requirements before any plan exists. Never change a completed checklist."""
        if not isinstance(proposed, list) or not _spec(proposed):
            return False
        with self.db.write() as db:
            self.db.lock(db, "objectives", record)
            row = db.execute("SELECT items FROM objectives WHERE id=? AND person_id=?", (record, access.current().id)).fetchone()
            if not row or db.execute("SELECT 1 FROM plans WHERE objective_id=? AND person_id=?", (record, access.current().id)).fetchone():
                return False
            merged = _merge(json.loads(row["items"]), proposed)
            db.execute("UPDATE objectives SET items=? WHERE id=? AND person_id=?", (json.dumps(merged), record, access.current().id))
        return True

    def latest(self, conversation: str) -> dict | None:
        row = self.db.one("SELECT * FROM objectives WHERE person_id=? AND conversation_id=? ORDER BY created DESC LIMIT 1", access.current().id, conversation)
        return self.shape(row) if row else None

    def mark(self, record: str, note: str = "", state: str = "open", retry_at=None):
        with self.db.write() as db:
            db.execute("UPDATE objectives SET note=?,state=?,retry_at=?,updated=? WHERE id=? AND person_id=?",
                       (note[:500], state, retry_at, time.time(), record, access.current().id))

    def get(self, record: str) -> dict | None:
        row = self.db.one("SELECT * FROM objectives WHERE id=? AND person_id=?", record, access.current().id)
        return self.shape(row) if row else None

    def shape(self, row: dict) -> dict:
        evidence = self.db.rows("SELECT id,status,expires,steps FROM plans WHERE objective_id=? AND person_id=? ORDER BY created",
                                row["id"], access.current().id)
        requirements = {i["area"]: i for i in _spec(json.loads(row["items"]))}
        grouped = {area: [] for area in requirements}
        for plan in evidence:
            state = "expired" if plan["status"] == "waiting" and plan["expires"] < time.time() else plan["status"]
            for step in json.loads(plan["steps"]):
                if step.get("quiet") and step["state"] not in ("failed", "conflict"):
                    continue
                grouped.setdefault(category(step), []).append((step, state))
        items = []
        for title, records in grouped.items():
            spec = requirements.get(title, {"count": 1, "names": [], "exact": False})
            eligible = [(s, p) for s, p in records if not spec["exact"] or creates(s)]
            available = []
            with self.db.read() as db:
                verified = set()
                for step, _ in eligible:
                    if step["state"] != "done":
                        continue
                    if creates(step) and title in CREATED:
                        record = step.get("result", {}).get("id")
                        if not record or record in verified:
                            continue
                        params = (record, access.current().id) if title in ("Personal to-dos", "Calendar reminders", "Goals") else (record,)
                        row_found = db.execute(CREATED[title], params).fetchone()
                        if not row_found:
                            continue
                        verified.add(record)
                        available.append(_name(row_found["name"]))
                    else:
                        available.append(_name(step_name(step)))
            done_count = len(available)
            missing = []
            for name in spec["names"]:
                normalized = _name(name)
                if normalized in available:
                    available.remove(normalized)
                else:
                    missing.append(name)
            # Wrong names do not offset missing names; one record satisfies only one named requirement.
            matched = len(spec["names"]) - len(missing)
            if spec["names"]:
                done_count = matched + min(max(0, spec["count"] - len(spec["names"])), len(available))
            enough = done_count >= spec["count"] and not missing
            waiting = any(p == "waiting" for s, p in records)
            running = any(p in ("running", "undoing") for s, p in records)
            failed = any(s["state"] in ("failed", "conflict") or p in ("expired", "refused", "stopped", "undone") for s, p in records)
            state = ("waiting for yes" if waiting else "open" if running else "done" if enough and all(s["state"] == "done" for s, p in records)
                     else "failed" if failed else row["state"] if not records else "open")
            reason = ""
            if title == "Deployment plan" and not records:
                state, reason = "not possible", "A structured deployment-plan record is not implemented yet."
            total = max(spec["count"], len(records))
            items.append({"title": title, "state": state, "done": done_count, "total": total, "expected": spec["count"],
                          "missing": missing, "remaining": max(0, spec["count"] - done_count, len(missing)), **({"reason": reason} if reason else {})})
        complete = all(i["state"] == "done" for i in items)
        return {"id": row["id"], "items": items, "complete": complete, "note": row["note"], "retry_at": row["retry_at"],
                "request": row["request"], "plans": [p["id"] for p in evidence], "running": any(p["status"] in ("running", "undoing") for p in evidence)}

    @staticmethod
    def instruction(progress: dict) -> str:
        return "Verified operation checklist (not a claim of total request completion): " + "; ".join(
            f"{i['title']}: {i['state']} ({i['done']}/{i['total']} recorded changes, {i['remaining']} remaining)" + (", missing names: " + ", ".join(i["missing"]) if i["missing"] else "") for i in progress["items"]) + ". Continue only outstanding work. Never repeat a completed or waiting operation. State what cannot be verified."
