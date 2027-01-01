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
from .errors import Conflict, Missing

KINDS = {
    "Project": r"\bprojects?\b",
    "Board tickets": r"\b(tickets?|boards?|tasks?|stories|epics?|checklists?)\b",
    "Sprints": r"\bsprints?\b",
    "Personal to-dos": r"\bto[ -]?dos?\b",
    "Calendar reminders": r"\b(reminders?|calendar|events?|meetings?|appointments?|calls?)\b",
    "Goals": r"\bgoals?\b",
    "Deployment plan": r"\bdeployment plans?\b",
    "Applications": r"\bapplications?\b",
    "Environments": r"\benvironments?\b",
    "Connections": r"\b(connections?|connect)\b",
}


MAX_ITEMS = 500


def _name(value: str) -> str:
    return " ".join(value.casefold().split())


ACTIONS = ("create", "change", "move", "delete")
VERBS = re.compile(
    r"\b(create|add|make|build|register|schedule|connect|delete|remove|erase|trash|clear|move|reschedule|close|finish|complete|resolve|assign|unassign|change|update|edit|rename|set|tick|mark)\b",
    re.I,
)
NUMBER_WORDS = dict(
    zip(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
        range(20),
    )
)
TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
NUMBER = (
    r"(?:\d{1,6}|(?:"
    + "|".join(TENS)
    + r")(?:[- ](?:"
    + "|".join(list(NUMBER_WORDS)[1:10])
    + r"))?|(?:"
    + "|".join(NUMBER_WORDS)
    + r"))"
)


def _action(verb: str, area: str) -> str:
    verb = verb.lower()
    if verb in ("delete", "remove", "erase", "trash", "clear"):
        return "delete"
    if verb in ("move", "close", "finish", "complete", "resolve", "mark") and area == "Board tickets":
        return "move"
    if verb in (
        "move",
        "reschedule",
        "close",
        "finish",
        "complete",
        "resolve",
        "assign",
        "unassign",
        "change",
        "update",
        "edit",
        "rename",
        "tick",
        "mark",
    ):
        return "change"
    return "create"


def _quantity(text: str):
    # Only a number immediately before the noun or its bounded modifiers, not
    # a number belonging to an earlier requirement or a ticket key/date.
    part = re.search(
        r"(?<![\w-])("
        + NUMBER
        + r")\s+(?:out\s+)?of\s+(?:(?:the|my|these|those|your)\s+(?:(?:"
        + NUMBER
        + r")\s+)?|(?:"
        + NUMBER
        + r")\s+)(?:[a-z][a-z-]*\s+){0,4}$",
        text,
        re.I,
    )
    match = part or re.search(r"(?<![\w-])(" + NUMBER + r")\s+(?:[a-z][a-z-]*\s+){0,4}$", text, re.I)
    if not match or not part and re.search(r"\b(and|or|with|to|from|of|for)\b", text[match.end(1) :], re.I):
        return None
    value = match[1].lower()
    if value.isdigit():
        return int(value)
    words = value.replace("-", " ").split()
    return TENS.get(words[0], NUMBER_WORDS.get(words[0], 0)) + (NUMBER_WORDS.get(words[1], 0) if len(words) > 1 else 0)


def mixed_states(request: str) -> bool:
    """A delegated split, not an explicit quantity or a general permission to move tickets."""
    return not re.search(r"\b(?:do not|don[’' ]t|never)\s+move\b", request, re.I) and bool(
        re.search(
            r"\bmove\s+some\s+(?:tasks?|tickets?)\s+to\s+in\s*progress\s+and\s+(?:(?:put|add|att|set|leave)\s+)?some\s+(?:(?:in|to)\s+)?to\s*do\b",
            request,
            re.I,
        )
    )


def named_todo(request: str) -> str:
    match = re.fullmatch(
        r"\s*(?:please\s+)?(?:delete|remove|trash|erase)\s+(?:the\s+)?to[ -]?do\s+(?:named\s+|called\s+)?(.+?)(?:\s+(?:please|now|thanks))*\s*[.!]?\s*",
        request,
        re.I,
    )
    if not match:
        return ""
    name = match[1].strip("\"'")
    return name if name.casefold() not in ("all", "everything", "this", "that", "it") else ""


def kinds(request: str, spreadsheet=False) -> list[dict]:
    """Extract human action, quantities and simple colon-delimited target names."""
    named = named_todo(request)
    if named:
        return [
            {
                "area": "Personal to-dos",
                "action": "delete",
                "count": 1,
                "names": [named],
                "exact": True,
                "limited": True,
                "reserved": 0,
            }
        ]
    items, last, verb = [], 0, "create"
    matches = sorted(
        (m.start(), m.end(), area) for area, pattern in KINDS.items() for m in re.finditer(pattern, request, re.I)
    )
    for start, end, area in matches:
        segment = request[last:start]
        found = list(VERBS.finditer(segment))
        if found:
            verb = found[-1][1]
            segment = segment[found[-1].end() :]
        action = _action(verb, area)
        quantity = _quantity(segment)
        if (
            items
            and not found
            and quantity is None
            and re.search(r"\b(?:in|from|of|under|within|for|on)\b", segment, re.I)
        ):
            last = end
            continue
        if (
            quantity is None
            and action != "create"
            and re.search(r"\b(?:a|an)\s+(?:[a-z][a-z-]*\s+){0,3}$", segment, re.I)
        ):
            quantity = 1
        count = max(0, quantity if quantity is not None else 1)
        names = []
        if quantity is not None:
            tail = request[end:]
            if re.match(r"\s*:", tail):
                tail = tail.split(":", 1)[1].split("\n", 1)[0].split(";", 1)[0]
                candidates = [v.strip(" .\"'") for v in re.split(r",|\s+and\s+", tail) if v.strip()]
                if len(candidates) == count and all(0 < len(n) <= 240 for n in candidates):
                    names = candidates[:MAX_ITEMS]
        destination = ""
        if action == "move" and area == "Board tickets":
            state = re.match(
                r"\s+to\s+(done|closed|in progress|in review|review|resolved|to do)(?=\b)", request[end:], re.I
            )
            destination = (
                "done" if verb.lower() in ("close", "finish", "complete") else state[1].lower() if state else ""
            )
        # A repeated mention is not permission to increase the count.
        if not any(i["area"] == area and i["action"] == action for i in items):
            items.append(
                {
                    "area": area,
                    "action": action,
                    "count": count,
                    "names": names,
                    "exact": quantity is not None,
                    "limited": quantity is not None,
                    "reserved": 0,
                    "destination": destination,
                }
            )
        last = end
    if (
        spreadsheet
        and (
            not items
            or any(i["area"] == "Board tickets" and i["action"] == "create" for i in items)
            or re.search(r"\bproject plan\b", request, re.I)
        )
        and not any(i["area"] == "Project" for i in items)
    ):
        items.insert(0, {"area": "Project", "action": "create", "count": 1, "names": [], "exact": False})
    return items


def _spec(items: list) -> list[dict]:
    """Normalize legacy strings and validate model-proposed requirements."""
    out = []
    for item in items[:MAX_ITEMS]:
        if isinstance(item, str):
            item = {"area": item, "count": 1, "names": [], "exact": False}
        if not isinstance(item, dict) or item.get("area") not in (*KINDS, "Other requested work"):
            continue
        count, names, action = item.get("count", 1), item.get("names", []), item.get("action", "create")
        if (
            action not in ACTIONS
            or type(count) is not int
            or not 0 <= count <= 999999
            or not isinstance(names, list)
            or len(names) > MAX_ITEMS
            or any(not isinstance(n, str) or not n.strip() or len(n) > 240 for n in names)
        ):
            continue
        out.append(
            {
                "area": item["area"],
                "action": action,
                "count": max(count, len(names)),
                "names": names,
                "exact": bool(item.get("exact", True)),
                "limited": item.get("limited") is True,
                "reserved": item.get("reserved", 0)
                if type(item.get("reserved")) is int and item["reserved"] >= 0
                else 0,
                "destination": item.get("destination", "")
                if item.get("destination")
                in ("done", "closed", "in progress", "in review", "review", "resolved", "to do")
                else "",
            }
        )
    return out


def requirements(raw: list, request: str) -> list[dict]:
    """Older saved objectives lacked actions; infer them from the human request."""
    human = {i["area"]: i for i in kinds(request)}
    fixed = []
    for item in raw:
        area = item if isinstance(item, str) else item.get("area") if isinstance(item, dict) else None
        if area in human and (isinstance(item, str) or "action" not in item or named_todo(request)):
            original = {"area": item} if isinstance(item, str) else item
            item = (
                {**original, **human[area], "reserved": original.get("reserved", 0)}
                if human[area].get("limited")
                else {**original, "action": human[area]["action"]}
            )
        fixed.append(item)
    return _spec(fixed)


def key(item: dict) -> tuple:
    return item["area"], item["action"]


def _merge(base: list, proposed: list) -> list[dict]:
    combined = {key(i): i for i in _spec(base)}
    for item in _spec(proposed):
        area = item["area"]
        # A model cannot change the action, count or reservation supplied by the person.
        old = combined.get(key(item))
        if not old and any(i["limited"] and i["action"] != "create" for i in combined.values()):
            continue
        if any(a == area for a, _ in combined) and not old:
            continue
        if old and old["exact"]:
            if not old["names"] and len(item["names"]) <= old["count"]:
                old["names"] = item["names"]
            continue
        names = (old or {}).get("names", [])
        names = names + [n for n in item["names"] if _name(n) not in {_name(v) for v in names}]
        combined[key(item)] = {
            **item,
            "count": max((old or {}).get("count", 1), item["count"], len(names)),
            "names": names[:MAX_ITEMS],
            "limited": False,
            "reserved": 0,
            "destination": (old or {}).get("destination", ""),
        }
    if len(combined) > 1:
        combined.pop(("Other requested work", "create"), None)
    return list(combined.values())


def step_name(step: dict) -> str:
    body = step["request"][2]
    return next((body[k] for k in ("title", "text", "name") if isinstance(body.get(k), str)), step.get("text", ""))


def creates(step: dict) -> bool:
    method, path, *_ = step["request"]
    path = path.get("path", "") if isinstance(path, dict) else path
    return method == "POST" and bool(
        re.fullmatch(
            r"/api/(?:projects|todos|events|goals|applications|environments|connections|projects/[^/]+/(?:tasks|sprints))",
            path,
        )
    )


def step_action(step: dict) -> str:
    method, path, *_ = step["request"]
    path = path.get("path", "") if isinstance(path, dict) else path
    if creates(step):
        return "create"
    if method == "DELETE":
        return "delete"
    if re.fullmatch(r"/api/tasks/[^/]+/(move|plan)", path):
        return "move"
    return "change"


def category(step: dict) -> str:
    method, path, *_ = step["request"]
    path = path.get("path", "") if isinstance(path, dict) else path
    if re.fullmatch(r"/api/projects(?:/[^/]+)?", path):
        return "Project"
    if re.search(r"/api/(?:projects/[^/]+/)?tasks(?:/|$)", path):
        return "Board tickets"
    if re.search(r"/api/(?:projects/[^/]+/)?sprints(?:/|$)", path):
        return "Sprints"
    for part, name in (
        ("todos", "Personal to-dos"),
        ("events", "Calendar reminders"),
        ("goals", "Goals"),
        ("applications", "Applications"),
        ("environments", "Environments"),
        ("connections", "Connections"),
    ):
        if path == "/api/" + part or path.startswith("/api/" + part + "/"):
            return name
    return "Other requested work"


# Fixed queries only; never build a query from model-provided names.
CURRENT = {
    "Project": "SELECT * FROM projects WHERE id=?",
    "Board tickets": "SELECT * FROM tasks WHERE id=?",
    "Sprints": "SELECT * FROM sprints WHERE id=?",
    "Personal to-dos": "SELECT * FROM todos WHERE id=? AND person_id=?",
    "Calendar reminders": "SELECT * FROM events WHERE id=? AND person_id=?",
    "Goals": "SELECT * FROM goals WHERE id=? AND person_id=?",
    "Applications": "SELECT * FROM applications WHERE id=?",
    "Environments": "SELECT * FROM environments WHERE id=?",
    "Connections": "SELECT * FROM connections WHERE id=?",
}
OWN = {"Personal to-dos", "Calendar reminders", "Goals"}
BIN_KINDS = {"Personal to-dos": "todo", "Calendar reminders": "event", "Board tickets": "ticket"}


def _target(step: dict) -> str | None:
    path = step["request"][1]
    if not isinstance(path, str):
        return None
    match = re.fullmatch(
        r"/api/(?:tasks|todos|events|projects|sprints|goals|applications|environments|connections)/([0-9a-f]{32})(?:/(?:move|plan|start|close))?",
        path,
    )
    return match[1] if match else None


def _confirmed(db, step: dict, title: str, action: str) -> tuple | None:
    """Check the precise postcondition of a successful step, never the model's claim."""
    if step["state"] != "done":
        return None
    record = step.get("result", {}).get("id") if action == "create" else _target(step)
    if title not in CURRENT or not record:
        return None
    params = (record, access.current().id) if title in OWN else (record,)
    row = db.execute(CURRENT[title], params).fetchone()
    if action == "create":
        if row:
            return record, _name(
                row["text"]
                if title == "Personal to-dos"
                else row["title"]
                if title in ("Board tickets", "Calendar reminders", "Goals")
                else row["name"]
            )
        return None
    if action == "delete":
        if row:
            return None
        if title in BIN_KINDS:
            # A missing or newly inaccessible row alone is not evidence of deletion.
            binned = db.execute(
                "SELECT record,kind,title FROM bin WHERE id=? AND by_id=?",
                (step.get("result", {}).get("id"), access.current().id),
            ).fetchone()
            if not binned or binned["record"] != record or binned["kind"] != BIN_KINDS[title]:
                return None
        return record, _name(step.get("text", ""))
    if not row:
        return None
    row = dict(row)
    body, path = step["request"][2], step["request"][1]
    expected = {k: v for k, v in body.items() if k != "version"}
    if path.endswith("/plan"):
        expected = {"sprint_id": body.get("sprint")}
    if path.endswith(("/start", "/close")) and title == "Sprints":
        expected = {"state": "active" if path.endswith("/start") else "closed"}
    if not expected or not set(expected) <= set(row):
        return None
    for k, wanted in expected.items():
        actual = row[k]
        if k == "done" and title == "Personal to-dos":
            actual = actual is not None
        elif isinstance(wanted, (list, dict)) and isinstance(actual, str):
            try:
                actual = json.loads(actual)
            except ValueError:
                return None
        if actual != wanted:
            return None
    return record, _name(step.get("text", ""))


def created_tickets(steps):
    return {
        s.get("result", {}).get("id")
        for s in steps
        if category(s) == "Board tickets" and creates(s) and s["state"] == "done" and s.get("result", {}).get("id")
    }


def reserve(db, row: dict, prior: list[dict], steps: list[dict], reviewing: list[dict] | None = None) -> None:
    """Reserve the human's explicit quantity before the plan is written, under its row lock.

    All prepared steps consume the limit, even if refused, interrupted or later undone.
    No uncertain effect is automatically replaced by another mutation.
    """
    specs = requirements(json.loads(row["items"]), row["request"])
    limits = {key(i): i for i in specs if i["limited"]}
    named = named_todo(row["request"])
    if named and (reviewing is None or any(s["state"] != "done" for s in reviewing)):
        matches = [
            r["id"]
            for r in db.execute("SELECT id,text FROM todos WHERE person_id=?", (access.current().id,))
            if _name(r["text"]) == _name(named)
        ]
        if len(matches) != 1:
            if reviewing is not None:
                raise Conflict("The named to-do is missing or ambiguous; ask for a fresh instruction.")
            raise Missing(
                "The named to-do is missing or ambiguous.",
                f"Which exact to-do named “{named}” do you mean? {len(matches)} matches.",
            )
        if any(
            category(s) != "Personal to-dos" or step_action(s) != "delete" or _target(s) != matches[0]
            for s in (steps if reviewing is None else [s for s in reviewing if s["state"] != "done"])
        ):
            raise Conflict("Only the exact named to-do may be deleted. No changes were prepared.")
    if mixed_states(row["request"]):
        ids = created_tickets(prior)
        from . import board

        for s in steps if reviewing is None else reviewing:
            if category(s) == "Board tickets" and step_action(s) == "move":
                ticket = db.execute(
                    "SELECT p.design FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?", (_target(s),)
                ).fetchone()
                if (
                    _target(s) not in ids
                    or not ticket
                    or not any(
                        x["id"] == s["request"][2].get("state") and x["category"] in (0, 1)
                        for x in board.read(ticket["design"])["states"]
                    )
                ):
                    raise Conflict("Only tickets created for this objective may be moved to Backlog or In progress.")
        if reviewing is None and any(
            category(s) == "Board tickets" and step_action(s) == "move" and not s.get("already") for s in steps
        ):
            states = []
            for identity in ids:
                ticket = db.execute(
                    "SELECT t.state,t.stage,p.design FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?",
                    (identity,),
                ).fetchone()
                states.append(
                    board.state_of(board.read(ticket["design"]), ticket["state"], ticket["stage"])["category"]
                    if ticket
                    else -1
                )
            if set(states) == {0, 1}:
                raise Conflict(
                    "The requested split is already verified. Ask for a new explicit request before moving more tickets."
                )
    if not limits:
        return
    if row.get("created", time.time()) < time.time() - 30 * 86400 and any(
        action != "create" and not spec["reserved"] for (_, action), spec in limits.items()
    ):
        raise Conflict(
            "The earlier mutation evidence may have expired. Ask the person for a fresh explicit instruction."
        )
    allowed = {key(i) for i in specs}
    capped_mutation = any(action != "create" for _, action in limits)
    for s in steps if reviewing is None else reviewing:
        area, action = category(s), step_action(s)
        if s.get("quiet") and area == "Other requested work":
            continue
        if (area, action) not in allowed and (any(a == area for a, _ in limits) or capped_mutation):
            raise Conflict(
                "This action differs from the requested objective. Ask the person for a new explicit instruction before changing anything else."
            )
        spec = limits.get((area, action))
        if spec and action != "create" and not _target(s):
            raise Conflict("This is not a supported, verifiable mutation of a requested record.")
        if spec and action != "create" and spec["names"]:
            labels = {_name(s.get("text", "")), _name((s.get("item") or {}).get("label", ""))}
            if not labels.intersection(map(_name, spec["names"])):
                raise Conflict("This record is not one of the named targets. No additional changes were prepared.")
        if spec and spec["destination"]:
            from . import board

            ticket = db.execute(
                "SELECT p.design FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?", (_target(s),)
            ).fetchone()
            target = s["request"][2].get("state")
            desired = {
                "to do": 0,
                "in progress": 1,
                "in review": 2,
                "review": 2,
                "resolved": 2,
                "done": 3,
                "closed": 3,
            }[spec["destination"]]
            if not ticket or not any(
                x["id"] == target and x["category"] == desired for x in board.read(ticket["design"])["states"]
            ):
                raise Conflict("This move does not lead to the requested board state. No changes were prepared.")
    for k, spec in limits.items():
        count = lambda ss: sum((category(s), step_action(s)) == k for s in ss)
        taken = max(spec["reserved"], count(prior))
        new = count(steps)
        if taken + new > spec["count"]:
            raise Conflict(
                f"This would exceed the requested {spec['count']} {spec['action']} operations for {spec['area']}. {taken} already reserved. No extra changes were prepared. Ask the person for a new explicit request."
            )
        spec["reserved"] = taken + new
    db.execute(
        "UPDATE objectives SET items=? WHERE id=? AND person_id=?", (json.dumps(specs), row["id"], access.current().id)
    )


class Objectives:
    def __init__(self, db):
        self.db = db

    def start(self, conversation: str, request: str, items: list) -> str:
        record, now = new_id(), time.time()
        with self.db.write() as db:
            db.execute(
                "INSERT INTO objectives(id,conversation_id,person_id,request,items,created,updated) VALUES(?,?,?,?,?,?,?)",
                (record, conversation, access.current().id, request[:6000], json.dumps(_spec(items)), now, now),
            )
        return record

    def propose(self, record: str, proposed: list) -> bool:
        """Freeze requirements before any plan exists. Never change a completed checklist."""
        if not isinstance(proposed, list) or not _spec(proposed):
            return False
        with self.db.write() as db:
            self.db.lock(db, "objectives", record)
            row = db.execute(
                "SELECT items,request FROM objectives WHERE id=? AND person_id=?", (record, access.current().id)
            ).fetchone()
            if (
                not row
                or db.execute(
                    "SELECT 1 FROM plans WHERE objective_id=? AND person_id=?", (record, access.current().id)
                ).fetchone()
            ):
                return False
            merged = _merge(requirements(json.loads(row["items"]), row["request"]), proposed)
            db.execute(
                "UPDATE objectives SET items=? WHERE id=? AND person_id=?",
                (json.dumps(merged), record, access.current().id),
            )
        return True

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

    def shape(self, row: dict) -> dict:
        evidence = self.db.rows(
            "SELECT id,status,expires,steps FROM plans WHERE objective_id=? AND person_id=? ORDER BY created",
            row["id"],
            access.current().id,
        )
        requested = {key(i): i for i in requirements(json.loads(row["items"]), row["request"])}
        grouped = {k: [] for k in requested}
        for plan in evidence:
            state = "expired" if plan["status"] == "waiting" and plan["expires"] < time.time() else plan["status"]
            for step in json.loads(plan["steps"]):
                if step.get("quiet") and step["state"] not in ("failed", "conflict"):
                    continue
                grouped.setdefault((category(step), step_action(step)), []).append((step, state))
        items = []
        split = mixed_states(row["request"])
        created = created_tickets([s for records in grouped.values() for s, _ in records]) if split else set()
        for (title, action), records in grouped.items():
            spec = requested.get(
                (title, action), {"count": 1, "names": [], "exact": False, "limited": False, "reserved": 0}
            )
            available = []
            with self.db.read() as db:
                verified = set()
                for step, _ in records:
                    if step["state"] != "done":
                        continue
                    found = _confirmed(db, step, title, action)
                    if found:
                        identity, name = found
                        if identity not in verified:
                            verified.add(identity)
                            available.append(name)
                    elif title == "Other requested work" and not spec["exact"]:
                        available.append(_name(step_name(step)))
            done_count = len(available)
            missing = []
            for name in spec["names"]:
                normalized = _name(name)
                if normalized in available:
                    available.remove(normalized)
                else:
                    missing.append(name)
            matched = len(spec["names"]) - len(missing)
            if spec["names"]:
                done_count = matched + min(max(0, spec["count"] - len(spec["names"])), len(available))
            enough = done_count >= spec["count"] and not missing
            waiting = any(p == "waiting" for s, p in records)
            running = any(p in ("running", "undoing") for s, p in records)
            failed = any(
                s["state"] in ("failed", "conflict") or p in ("expired", "refused", "stopped", "undone")
                for s, p in records
            )
            state = (
                "waiting for yes"
                if waiting
                else "open"
                if running
                else "done"
                if enough and all(s["state"] == "done" for s, p in records)
                else "failed"
                if failed
                else row["state"]
                if not records
                else "open"
            )
            reason = ""
            reserved = max(spec["reserved"], len(records)) if spec["limited"] else 0
            # Exhausted reservations need a person, not replacement mutations.
            if action != "create" and spec["limited"] and reserved >= spec["count"] and state == "open":
                state, reason = (
                    "needs answer",
                    "The requested quantity was already prepared; verify uncertain or changed results before requesting more.",
                )
            if title == "Deployment plan" and not records:
                state, reason = "not possible", "A structured deployment-plan record is not implemented yet."
            total = max(spec["count"], len(records))
            if split and (title, action) == ("Board tickets", "move") and not spec["limited"] and created:
                # Only the freshly created objective tickets, never a scan of unrelated work.
                from . import board

                counts = {}
                categories = set()
                with self.db.read() as db:
                    for identity in created:
                        ticket = db.execute(
                            "SELECT t.state,t.stage,p.design,p.team_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?",
                            (identity,),
                        ).fetchone()
                        if ticket and access.current().can("work.read", ticket["team_id"]):
                            actual = board.state_of(board.read(ticket["design"]), ticket["state"], ticket["stage"])
                            if actual["category"] in (0, 1):
                                categories.add(actual["category"])
                                counts[actual["name"]] = counts.get(actual["name"], 0) + 1
                done_count = sum(counts.values()) if categories == {0, 1} else max(0, sum(counts.values()) - 1)
                total = len(created)
                spec = {**spec, "count": total}
                missing = []
                reason = (
                    ", ".join(f"{n} in {name}" for name, n in sorted(counts.items()))
                    or "No tickets verified in either requested state"
                ) + ". Both Backlog/To do and In progress must contain tickets."
                if not waiting and not running and not failed and done_count == total:
                    state = "done"
            items.append(
                {
                    "title": title,
                    "action": action,
                    "state": state,
                    "done": done_count,
                    "total": total,
                    "expected": spec["count"],
                    "missing": missing,
                    "remaining": max(0, spec["count"] - done_count, len(missing)),
                    **({"reason": reason} if reason else {}),
                }
            )
        complete = all(i["state"] == "done" for i in items)
        return {
            "id": row["id"],
            "items": items,
            "complete": complete,
            "note": row["note"],
            "retry_at": row["retry_at"],
            "halted": row["state"] in ("blocked", "accepted", "stopped"),
            "resolution": row["state"],
            "request": row["request"],
            "plans": [p["id"] for p in evidence],
            "running": any(p["status"] in ("running", "undoing") for p in evidence),
        }

    @staticmethod
    def instruction(progress: dict) -> str:
        return (
            "Verified operation checklist (not a claim of total request completion): "
            + "; ".join(
                f"{i['action']} {i['title']}: {i['state']} ({i['done']}/{i['total']} recorded changes, {i['remaining']} remaining)"
                + (", missing names: " + ", ".join(i["missing"]) if i["missing"] else "")
                for i in progress["items"]
            )
            + (
                ". All recorded requirements are complete. Report the results and do not issue further changes."
                if progress["complete"]
                else ". Continue only outstanding, unreserved work. Never repeat a completed or waiting operation. State what cannot be verified."
            )
        )
