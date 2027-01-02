# SPDX-License-Identifier: AGPL-3.0-only
"""The list of a larger request: what the model said it will do, and what the records say was done.

The model understands the person, so only the model says which parts a request has, and it can correct that at any time. Whether a part
is done is never the word of the model: it is counted from the steps of plans, and each step that changed something was checked in the
database. A list is no permission. What may run without a yes is decided in `abilities/plans.py`.
"""

from __future__ import annotations

import json
import re
import time

from . import access
from .db import new_id

AREAS = (
    "Project",
    "Board tickets",
    "Sprints",
    "Personal to-dos",
    "Calendar reminders",
    "Goals",
    "Applications",
    "Environments",
    "Connections",
    "Documents",
    "Other requested work",
)
OTHER = "Other requested work"
ACTIONS = ("create", "change", "move", "delete")
MAX_ITEMS = 500
NAMES = {  # what a person calls it, one and many
    "Project": ("project", "projects"),
    "Board tickets": ("ticket", "tickets"),
    "Sprints": ("sprint", "sprints"),
    "Personal to-dos": ("to-do", "to-dos"),
    "Calendar reminders": ("calendar entry", "calendar entries"),
    "Goals": ("goal", "goals"),
    "Applications": ("application", "applications"),
    "Environments": ("environment", "environments"),
    "Connections": ("connection", "connections"),
    "Documents": ("document", "documents"),
    OTHER: ("other change", "other changes"),
}
DOES = {"create": "", "change": " to change", "move": " to move", "delete": " to delete"}
PLACES = (  # the area of a request, by its address
    (r"/api/projects/[^/]+/design", "Project"),
    (r"/api/projects(?:/[^/]+)?", "Project"),
    (r"/api/(?:projects/[^/]+/)?tasks(?:/.*)?", "Board tickets"),
    (r"/api/(?:projects/[^/]+/)?sprints(?:/.*)?", "Sprints"),
    (r"/api/todos(?:/.*)?", "Personal to-dos"),
    (r"/api/events(?:/.*)?", "Calendar reminders"),
    (r"/api/goals(?:/.*)?", "Goals"),
    (r"/api/applications(?:/.*)?", "Applications"),
    (r"/api/environments(?:/.*)?", "Environments"),
    (r"/api/connections(?:/.*)?", "Connections"),
    (r"/api/made(?:/.*)?", "Documents"),
)
CREATES = re.compile(
    r"/api/(?:projects|todos|events|goals|applications|environments|connections|made|projects/[^/]+/(?:tasks|sprints))"
)


def _name(value: str) -> str:
    return " ".join(str(value).casefold().split())


def read_items(items) -> list[dict]:
    """The parts as the model wrote them, without what is no part. Lists from an older version are read too."""
    out = []
    for item in items[:MAX_ITEMS] if isinstance(items, list) else ():
        if isinstance(item, str):
            item = {"area": item}
        if not isinstance(item, dict):
            continue
        area = item.get("area") if item.get("area") in AREAS else OTHER
        action = item.get("action") if item.get("action") in ACTIONS else "create"
        names = item.get("names", [])
        names = (
            [" ".join(n.split())[:240] for n in names if isinstance(n, str) and n.strip()]
            if isinstance(names, list)
            else []
        )
        count = item.get("count", 1)
        count = count if type(count) is int and 0 < count <= 999_999 else 1
        out.append({"area": area, "action": action, "count": max(count, len(names)), "names": names[:MAX_ITEMS]})
    return out


# -- what a step of a plan is ---------------------------------------------------------------
def _request(step: dict) -> tuple[str, str]:
    method, path, *_ = step["request"]
    return method, path.get("path", "") if isinstance(path, dict) else path


def creates(step: dict) -> bool:
    method, path = _request(step)
    return method == "POST" and bool(CREATES.fullmatch(path))


def category(step: dict) -> str:
    path = _request(step)[1]
    return next((area for pattern, area in PLACES if re.fullmatch(pattern, path)), OTHER)


def step_action(step: dict) -> str:
    method, path = _request(step)
    if creates(step):
        return "create"
    return (
        "delete" if method == "DELETE" else "move" if re.fullmatch(r"/api/tasks/[^/]+/(move|plan)", path) else "change"
    )


def is_detail(step: dict) -> bool:
    """A part of another step, such as turning on epics for the project that the same plan creates."""
    return bool(step.get("quiet")) or isinstance(step["request"][1], dict) and not creates(step)


def says_more(step: dict, action: str) -> bool:
    """Whether a new item came with what else would be a change of its own: a column or a sprint, an owner or a date."""
    given = {f[0] for f in step.get("fields", ())}
    places = {"State", "Sprint"}
    return bool(given & places if action == "move" else given - places - {"Type", "Below", "Description"})


def may_count(step: dict) -> bool:
    """Whether a step of an earlier plan has done something, may still do it, or may have done it before the app stopped."""
    return step["state"] not in ("failed", "conflict") or bool(step.get("unsure"))


def once(step: dict) -> set[str]:
    """What may happen only once in a request: this exact step, and a new item with this name in this place."""
    method, path, body = step["request"]
    name = next((body[k] for k in ("title", "text", "name") if isinstance(body.get(k), str)), "")
    found = {json.dumps(step["request"], sort_keys=True)}
    if creates(step) and name:
        found.add(
            json.dumps([path, _name(name), body.get("starts"), body.get("due"), body.get("parent_id")], sort_keys=True)
        )
    return found


def called(step: dict) -> set[str]:
    """Every name that a model may have used for the item of this step: its key, its title and its new name."""
    body, item = step["request"][2], step.get("item") or {}
    names = [step.get("text", ""), item.get("label", ""), item.get("title", "")]
    names += [body[k] for k in ("title", "text", "name") if isinstance(body.get(k), str)]
    return {_name(n) for n in names if n}


# -- how far it is ----------------------------------------------------------------------------
def still_open(progress: dict) -> str:
    """What is left of a list, in the words of a person: "2 tickets (Login, Logo) and 1 to-do"."""
    parts = []
    for i in progress["items"]:
        if i["state"] == "open" and i["remaining"]:
            n = i["remaining"]
            named = f" ({', '.join(i['missing'][:8])})" if i["missing"] else ""
            parts.append(f"{n} {NAMES[i['title']][n != 1]}{DOES[i['action']]}{named}")
    return " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


def _missing(declared: dict, done: list[dict]) -> list[str]:
    """The names of a part that no finished step carries. Each step counts for one name."""
    left, missing = [called(s) for s in done], []
    for name in declared["names"]:
        found = next((c for c in left if _name(name) in c), None)
        if found is None:
            missing.append(name)
        else:
            left.remove(found)
    return missing


class Objectives:
    def __init__(self, db):
        self.db = db

    def start(self, conversation: str, request: str, items: list) -> str:
        record, now = new_id(), time.time()
        with self.db.write() as db:
            db.execute(
                "INSERT INTO objectives(id,conversation_id,person_id,request,items,created,updated) VALUES(?,?,?,?,?,?,?)",
                (record, conversation, access.current().id, request[:6000], json.dumps(read_items(items)), now, now),
            )
        return record

    def declare(self, record: str, items: list) -> None:
        """The model names the parts, or corrects them. What was done stays counted in any case."""
        with self.db.write() as db:
            db.execute(
                "UPDATE objectives SET items=?,updated=? WHERE id=? AND person_id=?",
                (json.dumps(read_items(items)), time.time(), record, access.current().id),
            )

    def adopt(self, record: str, plans: list[str]) -> None:
        """Changes that were made before the list was there belong to it too."""
        with self.db.write() as db:
            for plan in plans:
                db.execute(
                    "UPDATE plans SET objective_id=? WHERE id=? AND person_id=? AND objective_id IS NULL",
                    (record, plan, access.current().id),
                )

    def latest(self, conversation: str) -> dict | None:
        row = self.db.one(
            "SELECT * FROM objectives WHERE person_id=? AND conversation_id=? ORDER BY created DESC LIMIT 1",
            access.current().id,
            conversation,
        )
        return self.shape(row) if row else None

    def mark(self, record: str, note: str = "", state: str = "open", retry_at=None):
        with self.db.write() as db:
            db.execute(
                "UPDATE objectives SET note=?,state=?,retry_at=?,updated=? WHERE id=? AND person_id=?",
                (note[:500], state, retry_at, time.time(), record, access.current().id),
            )

    def get(self, record: str) -> dict | None:
        row = self.db.one("SELECT * FROM objectives WHERE id=? AND person_id=?", record, access.current().id)
        return self.shape(row) if row else None

    def _steps(self, objective: str) -> tuple[list[dict], list[tuple[dict, str]]]:
        """The plans of a list, and each of their steps with the state of its plan."""
        plans = self.db.rows(
            "SELECT id,status,expires,steps FROM plans WHERE objective_id=? AND person_id=? ORDER BY created",
            objective,
            access.current().id,
        )
        steps = []
        for plan in plans:
            over = plan["status"] == "waiting" and plan["expires"] < time.time()
            for step in json.loads(plan["steps"]):
                if not is_detail(step) or step["state"] in ("failed", "conflict"):
                    steps.append((step, "expired" if over else plan["status"]))
        return plans, steps

    def shape(self, row: dict) -> dict:
        plans, steps = self._steps(row["id"])
        groups: dict[tuple[str, str], list[tuple[dict, str]]] = {}
        for step, state in steps:
            groups.setdefault((category(step), step_action(step)), []).append((step, state))
        declared = read_items(json.loads(row["items"]))
        items = [self._recorded(*key, found) for key, found in groups.items()]
        for part in self._left(declared, steps):
            same = next((i for i in items if (i["title"], i["action"]) == (part["title"], part["action"])), None)
            if same:
                same |= {
                    "total": same["total"] + part["remaining"],
                    "remaining": part["remaining"],
                    "missing": part["missing"],
                    "state": "open" if same["state"] == "done" else same["state"],
                }
            else:
                items.append(part)
        return {
            "left": still_open({"items": items}),
            "id": row["id"],
            "items": items,
            # without a list nobody knows whether an answer that was cut off had more to do
            "complete": all(i["state"] == "done" for i in items) and (bool(declared) or row["state"] != "cut"),
            "note": row["note"],
            "retry_at": row["retry_at"],
            "halted": row["state"] in ("blocked", "accepted", "stopped"),
            "resolution": row["state"],
            "request": row["request"],
            "plans": [p["id"] for p in plans],
            "running": any(p["status"] in ("running", "undoing") for p in plans),
        }

    @staticmethod
    def _recorded(area: str, action: str, found: list[tuple[dict, str]]) -> dict:
        done = sum(s["state"] == "done" for s, _ in found)
        bad = [
            s
            for s, p in found
            if s["state"] in ("failed", "conflict") or p in ("expired", "refused", "stopped", "undone")
        ]
        # what failed once and was done in another form counts as done
        bad = [s for s in bad if not any(called(s) & called(t) for t, _ in found if t["state"] == "done")]
        states = {p for _, p in found}
        state = (
            "waiting for yes"
            if "waiting" in states
            else "open"
            if states & {"running", "undoing"}
            else "failed"
            if bad
            else "done"
        )
        total = done if state == "done" else len(found)
        reason = next((s["note"] for s in bad if s["state"] in ("failed", "conflict") and s["note"]), "")
        return {
            "title": area,
            "action": action,
            "state": state,
            "done": done,
            "total": total,
            "missing": [],
            "remaining": 0,
            **({"reason": reason} if reason else {}),
        }

    @staticmethod
    def _left(declared: list[dict], steps: list[tuple[dict, str]]) -> list[dict]:
        """The parts of which too little is recorded. What counts is the area. A model may call a change a move, or the board a project,
        so work that fits to no other part fills the gap, and a name alone never keeps a part open."""
        counted = [s for s, p in steps if may_count(s) and p not in ("expired", "refused", "undone")]
        named = {d["area"] for d in declared}
        spare = sum(category(s) not in named for s in counted)
        pool = {area: [s for s in counted if category(s) == area] for area in named}
        # "create 4 tickets, move 2 to in progress" is done as well when two of them were created in that column
        ready = {
            (area, action): [s for s in counted if category(s) == area and creates(s) and says_more(s, action)]
            for area in named
            for action in ("change", "move")
        }
        out = []
        for d in declared:
            mine = pool[d["area"]]
            first = [s for s in mine if step_action(s) == d["action"]] + [
                s for s in mine if step_action(s) != d["action"]
            ]
            takes = first[: d["count"]]
            pool[d["area"]] = [s for s in mine if s not in takes]
            short = d["count"] - len(takes)
            made = ready.get((d["area"], d["action"]), [])
            short -= min(short, len(made))
            fills = min(short, spare)
            spare, short = spare - fills, short - fills
            if short > 0:
                out.append(
                    {
                        "title": d["area"],
                        "action": d["action"],
                        "state": "open",
                        "done": len(takes),
                        "total": d["count"],
                        "missing": _missing(d, takes)[:short] if d["names"] else [],
                        "remaining": short,
                    }
                )
        return out

    @staticmethod
    def instruction(progress: dict) -> str:
        """What the records say, for the model. It decides what that means for the request."""
        recorded = [
            f"{i['action']} {i['title']}: {i['state']}, {i['done']} of {i['total']} recorded"
            + (f", not recorded: {', '.join(i['missing'])}" if i["missing"] else "")
            + (f", {i['reason']}" if i.get("reason") else "")
            for i in progress["items"]
        ]
        return (
            "Recorded work for this request (from the database): "
            + ("; ".join(recorded) or "nothing yet")
            + (
                ". Everything that you listed is recorded. When the request holds nothing else, give your answer now."
                if progress["complete"] and recorded
                else ". Do now what the person asked for and is not recorded. Never repeat what is done or waits."
                + (
                    ' When your list was wrong and nothing of this was asked for, correct it with one line LOOK {"what":"objective","items":[…]} that holds only what the request needs.'
                    if progress["left"]
                    else ""
                )
            )
        )
