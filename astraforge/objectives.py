# SPDX-License-Identifier: AGPL-3.0-only
"""Private work-request progress. Only persisted plan step states are evidence.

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


def kinds(request: str, spreadsheet=False) -> list[str]:
    items = [name for name, pattern in KINDS.items() if re.search(pattern, request, re.I)]
    if spreadsheet and re.search(KINDS["Board tickets"], request, re.I) and "Project" not in items:
        items.insert(0, "Project")
    return items or ["Other requested work"]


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


class Objectives:
    def __init__(self, db):
        self.db = db

    def start(self, conversation: str, request: str, items: list[str]) -> str:
        record, now = new_id(), time.time()
        with self.db.write() as db:
            db.execute("INSERT INTO objectives(id,conversation_id,person_id,request,items,created,updated) VALUES(?,?,?,?,?,?,?)",
                       (record, conversation, access.current().id, request[:6000], json.dumps(items), now, now))
        return record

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
        grouped = {item: [] for item in json.loads(row["items"])}
        for plan in evidence:
            state = "expired" if plan["status"] == "waiting" and plan["expires"] < time.time() else plan["status"]
            for step in json.loads(plan["steps"]):
                if step.get("quiet") and step["state"] not in ("failed", "conflict"):
                    continue
                grouped.setdefault(category(step), []).append((step["state"], state))
        items = []
        for title, records in grouped.items():
            done = sum(s == "done" for s, p in records)
            waiting = any(p == "waiting" for s, p in records)
            running = any(p in ("running", "undoing") for s, p in records)
            failed = any(s in ("failed", "conflict") or p in ("expired", "refused", "stopped", "undone") for s, p in records)
            state = ("waiting for yes" if waiting else "open" if running else "done" if records and done == len(records)
                     else "failed" if failed else row["state"] if not records else "open")
            reason = ""
            if title == "Deployment plan" and not records:
                state, reason = "not possible", "A structured deployment-plan record is not implemented yet."
            items.append({"title": title, "state": state, "done": done, "total": len(records), **({"reason": reason} if reason else {})})
        complete = all(i["state"] == "done" for i in items)
        return {"id": row["id"], "items": items, "complete": complete, "note": row["note"], "retry_at": row["retry_at"],
                "request": row["request"], "plans": [p["id"] for p in evidence], "running": any(p["status"] in ("running", "undoing") for p in evidence)}

    @staticmethod
    def instruction(progress: dict) -> str:
        return "Verified operation checklist (not a claim of total request completion): " + "; ".join(
            f"{i['title']}: {i['state']} ({i['done']}/{i['total']} recorded changes)" for i in progress["items"]) + ". Continue only outstanding work. Never repeat a completed or waiting operation. State what cannot be verified."
