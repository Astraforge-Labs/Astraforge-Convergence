# SPDX-License-Identifier: AGPL-3.0-only
"""What the AI may do, what needs a yes first, and how it is taken back.

The model names an ability and what it should do. This file turns that into a plan: exact requests to AstraForge, with the
items, the old and the new values, and the version of each item. Fixed rules in `Plans._why` decide, and never the model, whether
the plan starts at once or waits for the yes of the person. Small things that can be taken back start at once. What reaches other
people or other services, what cannot be taken back, and many changes together wait. So does everything that was not asked for in
the chat itself, and what others can see after the model has read long text that other people wrote.

Every item is read again before it is changed or taken back. One that changed in the meantime is left alone. Each request runs
through the same door as a click, with the rights that the person has at that moment, so the AI can never do more than the person.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import time
from collections.abc import Callable
from typing import NamedTuple

from . import access, board, coding, outside, sheets
from .ai import STOPPED
from .db import new_id
from .errors import AppError, Conflict, Forbidden, Missing, NotFound
from .history import log

LIFE, MOST, AT_ONCE = (
    900,
    500,
    20,
)  # how long a yes is possible, changes in one plan, and how many run while the person waits or without a yes
# The first compound-plan slice deliberately accepts only existing creation
# abilities. It cannot dispatch arbitrary routes or approve another action.
BATCH_CREATIONS = frozenset(("project.create", "ticket.create", "sprint.create", "list.add", "calendar.add"))
BATCH_ACTIONS = 20
BATCH_DIRECT_MAX = 100
BATCH_SAFE = BATCH_CREATIONS | {"ticket.move", "ticket.plan", "ticket.change"}

SHORT = 600  # how long the page offers to take a change back. The chat can do it later too
GONE = "That plan does not exist any more."
CAN, SOME, NEVER = (
    "You can undo this. Items that someone has changed since are left alone.",
    "You can undo this. People who were told have already read the message.",
    "This cannot be undone.",
)
FIELDS = {
    "title": "Title",
    "description": "Description",
    "owner": "Owner",
    "priority": "Priority",
    "points": "Points",
    "due": "Due",
    "type": "Type",
    "parent_id": "Parent",
}
PRIORITY = {"low": 1, "normal": 2, "high": 3, "urgent": 4}


class Ability(NamedTuple):
    title: str
    right: str
    form: str  # what the model is told
    prepare: Callable  # (Draft, data) fills the draft
    undo: str = CAN
    asks: str = ""  # why it always waits for a yes
    own: bool = False  # only the person sees the result
    says: str = ""  # words of someone who wants this. After the AI has read something, at least one has to stand in what the person wrote


SMALL_WORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "about",
    "that",
    "this",
    "you",
    "your",
    "all",
    "are",
    "was",
    "has",
    "new",
    "add",
}


class Said:
    """What one question in the chat allows. The desk fills it while it answers."""

    def __init__(self, words: str = "", own: str = "", strange: bool = False):
        self.words, self.own, self.strange = (
            words.lower(),
            own.lower(),
            strange,
        )  # all words of the chat, those of the person, and whether the model has read long text of others
        self.looked = strange
        self.attached = strange
        self.request = ""  # the current or resumed human request, never model text
        self.typed = None  # same-length typed-only request, with pasted parts blanked
        self.conversation = None
        self.offset = 0
        self.undo_previous = False
        self.resuming = False
        self.opened = ""  # the item that is open beside the chat
        self.count, self.done = 0, set()  # changes without a yes in this answer, and what they were

    def names(self, item: dict | None) -> bool:
        """The person has named this item themselves, or it is open beside the chat."""
        return bool(item) and (
            item["id"] == self.opened
            or any(
                re.search(r"(?<![\w-])" + re.escape(value.casefold()) + r"(?![\w-])", self.own)
                for value in (item.get("title", ""), item.get("label", "") if item["kind"] == "ticket" else "")
                if value
            )
        )

    def wants(self, says: str) -> bool:
        """The last messages of the person speak of such a change. A text that the model has read cannot fake that. Before it has read anything, a yes to its own question counts too."""
        there = re.findall(
            r"\w+", (self.typed.lower() if self.typed is not None else self.own if self.looked else self.words)[-1500:]
        )
        return any(t == w or len(w) > 3 and t.startswith(w.removesuffix("e")) for w in says.split() for t in there)

    def knows(self, text: str) -> bool:
        """Whether one word of it stands in the chat. A model sometimes adds something that nobody has spoken of."""
        words = {w for w in re.findall(r"\w+", text.lower()) if len(w) > 2 or not w.isascii()} - SMALL_WORDS
        there = set(re.findall(r"\w+", self.words))
        return not words or any(
            w in there
            or not w.isascii()
            and w in self.words
            or len(w) > 3
            and any(len(t) > 3 and (t.startswith(w) or w.startswith(t)) for t in there)
            for w in words
        )


class Draft:
    """A plan while it is being made. `ask` resolves what the model names, and only to items that this person may see."""

    def __init__(self, app, known: dict[int, list]):
        self.app, self.known, self.steps, self.title, self.label, self.slow, self.undo = (
            app,
            known,
            [],
            "",
            "",
            False,
            "",
        )
        self.conversation: str | None = None
        self.import_file: str | None = None
        self.objective: str | None = None
        self.why, self.new = "", []  # why this one waits for a yes, and texts that the person should have said

    def add(
        self,
        text: str,
        method: str,
        path: str,
        body: dict,
        item: list | None = None,
        fields: list | None = None,
        check: dict | None = None,
        back: list | None = None,
        team: str = "",
        quiet: bool = False,
    ) -> int:
        """`check` names the item whose version must not have changed. `back` is the request that takes the change back."""
        if len(self.steps) >= MOST:
            raise AppError(f"This is more than {MOST} changes. Ask for a smaller part.")
        shown = None
        if item:
            found = self.app.places.open(*item)
            shown, team = (
                {"kind": found["kind"], "id": found["id"], "label": found["label"], "title": found["title"]},
                team or found["team"],
            )
        self.steps.append(
            {
                "text": text[:300],
                "item": shown,
                "fields": fields or [],
                "request": [method, path, body],
                "check": check,
                "back": back,
                "team": team,
                "state": "",
                "note": "",
                "result": {},
                "quiet": quiet,
            }
        )
        return len(self.steps) - 1

    # -- what the model means -----------------------------------------------------------
    def one(self, value, kind: str) -> str:
        """The id behind a number that was given out, or behind a key such as PAY-12."""
        if str(value).strip("[] ").isdigit() and int(str(value).strip("[] ")) in self.known:
            found = self.known[int(str(value).strip("[] "))]
            if found[0] != kind:
                raise AppError(f"[{value}] is not a {kind}.")
            return self.app.places.open(kind, found[1])["id"]
        if kind == "ticket" and re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,9}-\d{1,8}", str(value).strip()):
            from .tickets import open_ticket

            return open_ticket(self.app.tickets, str(value))["id"]
        if re.fullmatch(
            kind + r":[0-9a-f]{32}", str(value).strip()
        ):  # from another assistant, which gets ids and no numbers
            return self.app.places.open(kind, str(value).strip()[-32:])["id"]
        raise AppError(f"Look up the {kind} first and use its number, such as [7].")

    def many(self, data: dict, kind: str) -> list[str]:
        """From `items`, a list of numbers or keys, or from `where`, the same filters as in a look."""
        if "where" in data:
            if not isinstance(data["where"], dict) or not any(data["where"].values()):
                raise AppError('where holds at least one filter, such as {"under": "PAY-3"}.')
            items, total = self.app.looks[kind + "s"].find(self.app, {**data["where"], "most": MOST})
            if total > MOST:
                raise AppError(f"{total} items fit. At most {MOST} can be changed at once.")
            found = [i.id for i in items]
        else:
            given = data.get("items", data.get("item"))
            found = [self.one(v, kind) for v in (given if isinstance(given, list) else [given])]
        if not found:
            raise AppError("Nothing fits to that.")
        return list(dict.fromkeys(found))

    def mine(self, kind: str, data: dict, *names: str) -> list[dict]:
        """Rows of the own list or calendar, by number, or by words that fit to exactly one of them."""
        given, me = data.get("items", data.get("item")), access.current().id
        table, column = ("todos", "text") if kind == "todo" else ("events", "title")
        if kind == "todo" and data.get("all"):
            done = data["all"] == "done"
            return [
                r
                for r in self.app.db.rows("SELECT * FROM todos WHERE person_id=? ORDER BY created", me)
                if (r["done"] is not None) == done
            ]
        values = [v for v in (given if isinstance(given, list) else [given]) if v not in (None, "")] or [
            _text(data, *names)
        ]
        rows, found = [], []
        for v in values:
            v = v.get("text") or v.get("title") or "" if isinstance(v, dict) else v
            if str(v).strip("[] ").isdigit() or re.fullmatch(kind + ":[0-9a-f]{32}", str(v).strip()):
                found += self.app.db.rows(
                    f"SELECT * FROM {table} WHERE id=? AND person_id=?",  # astraforge-ignore: python-sql-text a name from this file
                    self.one(v, kind),
                    me,
                )
                continue
            words = str(v).lower().split()
            if not words:
                raise Missing("Say which one.", "Which one do you mean?")
            rows = rows or (
                self.app.db.rows("SELECT * FROM todos WHERE person_id=? AND done IS NULL ORDER BY created", me)
                if kind == "todo"
                else self.app.db.rows(
                    "SELECT * FROM events WHERE person_id=? AND ends>? ORDER BY starts", me, time.time() - 86400
                )
            )
            fits = [r for r in rows if r[column].lower() == " ".join(words)] or [
                r for r in rows if all(w in r[column].lower() for w in words)
            ]
            if not fits:
                raise AppError(
                    f"Nothing there fits to “{str(v)[:80]}”. Look at {'my_list' if kind == 'todo' else 'my_calendar'} and use the number."
                )
            if len(fits) > 1:
                name = lambda r: (
                    f"“{r[column][:60]}”"
                    + (
                        f" on {self.at(r['starts']):%A, %Y-%m-%d at %H:%M}"
                        if kind == "event"
                        else f" until {r['due']}"
                        if r["due"]
                        else ""
                    )
                )
                raise Missing(
                    f"{len(fits)} fit to that.", "Which one do you mean: " + ", ".join(name(r) for r in fits[:5]) + "?"
                )
            found += fits
        if not found:
            raise AppError("Nothing fits to that.")
        return list({r["id"]: r for r in found}.values())

    def at(self, moment: float) -> datetime.datetime:
        """A moment in the time of the person."""
        return datetime.datetime.fromtimestamp(moment, datetime.UTC) + datetime.timedelta(minutes=self.offset)

    def project(self, value) -> dict:
        return self.app.projects.get(self.app.focus.project({"project": value}, self.known))

    def ticket(self, record: str, right: str = "work.edit") -> dict:
        row = self.app.db.one(
            "SELECT t.*,p.team_id,p.code,p.design FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?",
            record,
        )
        if not row or not access.current().can("work.read", row["team_id"]):
            raise NotFound("That ticket does not exist any more.")
        if not access.current().can(right, row["team_id"]):
            raise AppError(f"This person may not change {row['code']}-{row['number']}.")
        return row

    def owner(self, name, team: str) -> str:
        """A person who can see the ticket. In the personal edition any name is fine."""
        name = " ".join(str(name or "").split())[:80]
        if not name:
            return name
        people = [p["name"] for p in self.app.people.who_can("work.read", team)]
        found = [p for p in people if p.lower() == name.lower()] or [
            p for p in people if name.lower() in p.lower().split() or p.lower().startswith(name.lower())
        ]
        if not found and not self.app.db.shared:
            return name
        if len(set(found)) != 1:
            raise AppError(
                f"{'Several people are' if found else 'Nobody who can see this is'} called {name}. There are: {', '.join(people[:40])}."
            )
        return found[0]


def day(value) -> str | None:
    if not value:
        return None
    try:
        return datetime.date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise AppError("Write a date like 2027-01-15.") from None


def _priority(value) -> int:
    found = PRIORITY.get(str(value).lower(), value)
    if not str(found).isdigit() or not 1 <= int(found) <= 4:
        raise AppError("Priority is low, normal, high or urgent.")
    return int(found)


def plural(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


# -- planning -----------------------------------------------------------------------------
def _new_project(d: Draft, q: dict) -> None:
    name = " ".join(str(q.get("name") or "").split())[:80]
    if not name:
        raise AppError("A project needs a name.")
    team = (
        access.team_for_new("work.manage", None)
        if access.current().teams("work.manage") - {access.EVERYWHERE} or not d.app.db.shared
        else ""
    )
    if not team:
        raise AppError("Choose a team at the top of the window first.")
    d.title = d.label = f"Create the project {name}"
    made = d.add(
        name,
        "POST",
        "/api/projects",
        {
            "name": name,
            "code": str(q.get("code") or "").upper()[:10],
            "team": team if d.app.db.shared else None,
            **({"import_file": d.import_file} if d.import_file else {}),
        },
        fields=[["Name", None, name]],
        back=["DELETE", "/api/projects/$id", {}],
        team=team,
    )
    sprints = q.get("sprints") or []
    if not isinstance(sprints, list) or len(sprints) > 50:
        raise AppError("sprints must be a list of at most 50 planned sprints.")
    planned = {}
    if sprints and not access.current().can("work.plan", team):
        raise Forbidden("This person may not create sprints in that team.")
    for sprint in sprints:
        if not isinstance(sprint, dict):
            raise AppError("Each sprint needs a name and optional start and end dates.")
        body = {
            "name": str(sprint.get("name") or "").strip()[:80],
            "goal": str(sprint.get("goal") or "")[:1000],
            "starts": day(sprint.get("starts")),
            "ends": day(sprint.get("ends")),
        }
        key = body["name"].casefold()
        if not key or key in planned:
            raise AppError("Each planned sprint needs a unique name.")
        if body["starts"] and body["ends"] and body["ends"] < body["starts"]:
            raise AppError("The sprint must end after it starts.")
        planned[key] = d.add(
            body["name"],
            "POST",
            {"$step": made, "path": "/api/projects/$id/sprints"},
            body,
            fields=[
                [n, None, v]
                for n, v in (("Starts", body["starts"]), ("Ends", body["ends"]), ("Goal", body["goal"]))
                if v
            ],
            back=["DELETE", "/api/sprints/$id", {}],
            team=team,
        )
    if q.get("tickets"):
        if not access.current().can("work.edit", team):
            raise Forbidden("This person may not create tickets in that team.")
        design = board.read(None)
        _tree(
            d,
            q["tickets"],
            {"id": None, "design": design, "team_id": team, "made": made, "planned_sprints": planned},
            None,
            0,
        )
    if sprints or q.get("tickets"):
        count = sum(
            s["request"][0] == "POST"
            and isinstance(s["request"][1], dict)
            and s["request"][1].get("path") == "/api/projects/$id/tasks"
            for s in d.steps[made + 1 :]
        )
        d.title = (
            f"Create the project {name} with "
            + (f"{plural(len(sprints), 'sprint')} and " if sprints else "")
            + plural(count, "ticket")
        )


def _tree(d: Draft, tickets, project: dict, parent, depth: int) -> None:
    """Tickets with tickets below them. `parent` is an id, or the place in the plan of one that does not exist yet."""
    if not isinstance(tickets, list) or not tickets or depth > 3:
        raise AppError("tickets is a list of at most four levels.")
    for t in tickets:
        if not isinstance(t, dict) or not str(t.get("title") or "").strip():
            raise AppError("Each ticket needs a title.")
        design, below = project["design"], t.get("tickets")
        kind = str(t.get("type") or "").lower() or (
            ("epic" if depth == 0 and parent is None else "feature" if "feature" in design["types"] else "story")
            if below
            else "task"
            if "task" in design["types"]
            else design["types"][-1]
        )
        if kind not in board.TYPES:
            raise AppError(f"A type is one of: {', '.join(board.TYPES)}.")
        if kind not in design["types"]:
            _allow(d, project, kind)
        due, owner = day(t.get("due")), d.owner(t.get("owner"), project["team_id"])
        body = {
            "title": str(t["title"]).strip()[:240],
            "description": str(t.get("description") or "")[:20000],
            "owner": owner,
            "priority": _priority(t.get("priority") or 2),
            "points": t.get("points") or 0,
            "due": due,
            "type": kind,
            "sprint_id": t.get("sprint_id"),
        }
        if "planned_sprints" in project:
            if t.get("sprint_id") is not None:
                raise AppError("Use the name of a planned sprint for a new project, not an id.")
            if t.get("sprint"):
                key = str(t["sprint"]).strip().casefold()
                if key not in project["planned_sprints"]:
                    raise AppError("The named sprint is not part of this new project.")
                body["sprint_id"] = {"$step": project["planned_sprints"][key]}
        if parent is not None:
            body["parent_id"] = parent if isinstance(parent, str) else {"$step": parent}
        shown = [
            [n, None, v]
            for n, v in (
                ("Type", kind.capitalize()),
                ("Owner", owner),
                ("Due", due),
                ("Priority", t.get("priority")),
                ("Points", body["points"]),
                ("Below", d.steps[parent]["text"] if isinstance(parent, int) else ""),
                ("Sprint", t.get("sprint") if "planned_sprints" in project else None),
                ("Description", body["description"]),
            )
            if v
        ]
        path = (
            f"/api/projects/{project['id']}/tasks"
            if project["id"]
            else {"$step": project["made"], "path": "/api/projects/$id/tasks"}
        )
        made = d.add(
            body["title"],
            "POST",
            path,
            body,
            fields=shown,
            back=["DELETE", "/api/tasks/$id", {}],
            team=project["team_id"],
        )
        if below:
            _tree(d, below, project, made, depth + 1)


def _allow(d: Draft, project: dict, kind: str) -> None:
    """Turns on a type of item that the board does not use yet, as an own line of the plan."""
    if not access.current().can("work.manage", project["team_id"]):
        raise AppError(f"This board does not use {kind}. It uses: {', '.join(project['design']['types'])}.")
    old = project["design"]
    project["design"] = {
        **old,
        "types": [t for t in board.TYPES if t in {*old["types"], kind}],
        "version": old["version"] + 1,
    }
    path = (
        f"/api/projects/{project['id']}/design"
        if project["id"]
        else {"$step": project["made"], "path": "/api/projects/$id/design"}
    )
    d.add(
        f"Turn on the type {kind.capitalize()} for this board",
        "PUT",
        path,
        {"version": old["version"], "types": project["design"]["types"]},
        team=project["team_id"],
    )


def _new_tickets(d: Draft, q: dict) -> None:
    project, tickets = (
        d.project(q.get("project")),
        q.get("tickets")
        or [
            {
                k: v
                for k, v in q.items()
                if k in ("title", "description", "owner", "priority", "points", "due", "type", "tickets")
            }
        ],
    )
    if not access.current().can("work.edit", project["team_id"]):
        raise AppError("This person may not add tickets there.")
    if q.get("sprint"):
        sprint = _sprint(project, q["sprint"])
        tickets = [{**t, "sprint_id": sprint["id"]} for t in tickets if isinstance(t, dict)]
    _tree(
        d,
        tickets,
        {**project, "made": None},
        d.one(q["under"], "ticket") if q.get("under") else None,
        0 if not q.get("under") else 1,
    )
    made = sum(s["request"][0] == "POST" for s in d.steps)
    d.title = d.label = f"Create {plural(made, 'ticket')} in {project['name']}"
    d.label = f"Create {plural(made, 'ticket')}"


def _sprint(project: dict, name) -> dict:
    words = str(name or "").strip().lower()
    open_ = [s for s in project["sprints"] if s["state"] != "closed"]
    found = [s for s in open_ if s["name"].lower() == words] or (
        [s for s in open_ if s["state"] == "active"]
        if words in ("running", "current", "active")
        else [s for s in open_ if s["state"] == "planned"][:1]
        if words == "next"
        else []
    )
    if len(found) != 1:
        raise AppError(
            "Name an open sprint of this project. There are: " + (", ".join(s["name"] for s in open_) or "none") + "."
        )
    return found[0]


def _body(t: dict) -> dict:
    return {k: t[k] for k in ("title", "description", "owner", "priority", "points", "due", "type", "parent_id")}


def _change(d: Draft, q: dict) -> None:
    wanted, tickets = q.get("set"), [d.ticket(i) for i in d.many(q, "ticket")]
    if not isinstance(wanted, dict) or not wanted or not set(wanted) <= {*FIELDS, "parent"} - {"parent_id"}:
        raise AppError(f"set holds one or more of: {', '.join(sorted({*FIELDS, 'parent'} - {'parent_id'}))}.")
    for t in tickets:
        new = dict(_body(t))
        for name, value in wanted.items():
            if name == "parent":
                new["parent_id"] = d.one(value, "ticket") if value else None
            else:
                new[name] = (
                    d.owner(value, t["team_id"])
                    if name == "owner"
                    else day(value)
                    if name == "due"
                    else _priority(value)
                    if name == "priority"
                    else value
                )
        old = _body(t)
        shown = [[FIELDS[k], _show(d, k, old[k]), _show(d, k, new[k])] for k in new if new[k] != old[k]]
        if shown:
            d.add(
                t["title"],
                "PUT",
                f"/api/tasks/{t['id']}",
                {**new, "version": t["version"]},
                ["ticket", t["id"]],
                shown,
                {"kind": "ticket", "id": t["id"], "version": t["version"]},
                ["PUT", f"/api/tasks/{t['id']}", old],
            )
        elif d.objective:
            at = d.add(
                t["title"],
                "PUT",
                f"/api/tasks/{t['id']}",
                {**new, "version": t["version"]},
                ["ticket", t["id"]],
                [],
                {"kind": "ticket", "id": t["id"], "version": t["version"]},
            )
            d.steps[at]["already"] = True
            d.steps[at]["note"] = "Already has the requested values; no change needed."
    if not d.steps:
        raise AppError("These tickets have these values already.")
    d.title = d.label = f"Change {plural(len(d.steps), 'ticket')}"


def _show(d: Draft, name: str, value):
    if name == "priority":
        return ("", "Low", "Normal", "High", "Urgent")[value] if isinstance(value, int) and 0 <= value <= 4 else value
    if name == "parent_id" and value:
        return d.app.places.open("ticket", value)["label"]
    return value if name != "description" else (str(value or "")[:200])


def _move(d: Draft, q: dict, to=None) -> None:
    wanted, skipped, names = str(to or q.get("to") or "").strip().lower(), 0, set()
    for t in [d.ticket(i) for i in d.many(q, "ticket")]:
        design = board.read(t["design"])
        now = board.state_of(design, t["state"], t["stage"])
        target = next((s for s in design["states"] if s["name"].lower() == wanted), None) or next(
            (
                s
                for s in design["states"]
                if s["category"]
                == {"to do": 0, "in progress": 1, "review": 2, "resolved": 2, "done": 3, "closed": 3}.get(wanted)
            ),
            None,
        )
        if not target:
            raise AppError("Name a state of this board: " + ", ".join(s["name"] for s in design["states"]) + ".")
        if target["id"] == now["id"]:
            skipped += 1
            if d.objective:
                at = d.add(
                    t["title"],
                    "POST",
                    f"/api/tasks/{t['id']}/move",
                    {"state": target["id"], "version": t["version"]},
                    ["ticket", t["id"]],
                    [["State", now["name"], target["name"]]],
                    {"kind": "ticket", "id": t["id"], "version": t["version"]},
                )
                d.steps[at]["already"] = True
                d.steps[at]["note"] = f"Already in {target['name']}; no change needed."
            continue
        names.add(target["name"])
        blocked = (
            [n for n in d.app.planning.around(t["id"])["needs"] if n["stage"] is not None and n["stage"] < 3]
            if target["category"] == 3
            else []
        )
        at = d.add(
            t["title"],
            "POST",
            f"/api/tasks/{t['id']}/move",
            {"state": target["id"], "version": t["version"]},
            ["ticket", t["id"]],
            [["State", now["name"], target["name"]]],
            {"kind": "ticket", "id": t["id"], "version": t["version"]},
            ["POST", f"/api/tasks/{t['id']}/move", {"state": now["id"]}],
        )
        if blocked:
            d.steps[at]["note"] = f"It still waits for {plural(len(blocked), 'other ticket')}."
    if not d.steps:
        raise AppError("These tickets are there already.")
    where = names.pop() if len(names) == 1 else wanted if not names else "their new state"
    d.title = f"Move {plural(len(d.steps), 'ticket')} to {where}" + (
        f" ({skipped} {'is' if skipped == 1 else 'are'} there already)" if skipped else ""
    )
    d.label = f"Move {plural(len(d.steps), 'ticket')}"


def _comment(d: Draft, q: dict) -> None:
    text = str(q.get("text") or "").strip()[:20000]
    if not text:
        raise AppError("A comment needs a text.")
    if re.search(r"(?<!\w)@\w", text):
        d.why = "This tells the people that the comment names."
    for t in [d.ticket(i, "work.comment") for i in d.many(q, "ticket")]:
        d.add(
            t["title"],
            "POST",
            f"/api/tasks/{t['id']}/comments",
            {"text": text},
            ["ticket", t["id"]],
            [["Comment", None, text]],
            back=["DELETE", "/api/comments/$id", {}],
        )
    d.title = d.label = f"Write {plural(len(d.steps), 'comment')}"


def _wait(d: Draft, q: dict) -> None:
    other = d.app.places.open("ticket", d.one(q.get("for"), "ticket"))
    for t in [d.ticket(i) for i in d.many(q, "ticket")]:
        d.add(
            t["title"],
            "POST",
            f"/api/tasks/{t['id']}/needs",
            {"other": other["id"]},
            ["ticket", t["id"]],
            [["Waits for", None, f"{other['label']} {other['title']}"]],
            back=["DELETE", "/api/needs/$id", {}],
        )
    d.title = d.label = f"Let {plural(len(d.steps), 'ticket')} wait for {other['label']}"


def _free(d: Draft, q: dict) -> None:
    """Takes the links away again."""
    other = d.app.places.open("ticket", d.one(q["for"], "ticket")) if q.get("for") else None
    for t in [d.ticket(i) for i in d.many(q, "ticket")]:
        for n in d.app.planning.around(t["id"])["needs"]:
            if not other or n["id"] == other["id"]:
                d.add(
                    t["title"],
                    "DELETE",
                    f"/api/needs/{n['link']}",
                    {},
                    ["ticket", t["id"]],
                    [["Waits for", n["title"], "nothing"]],
                    back=["POST", f"/api/tasks/{t['id']}/needs", {"other": n["id"]}] if n["id"] else None,
                )
    if not d.steps:
        raise AppError("These tickets do not wait for that.")
    d.title = d.label = f"Let {plural(len({s['item']['id'] for s in d.steps}), 'ticket')} wait no longer"


BACK = ["POST", "/api/bin/$id/restore", {}]


def _delete(d: Draft, q: dict) -> None:
    for t in [d.ticket(i) for i in d.many(q, "ticket")]:
        below = d.app.db.one("SELECT count(*) AS n FROM tasks WHERE parent_id=?", t["id"])["n"]
        at = d.add(
            t["title"],
            "DELETE",
            f"/api/tasks/{t['id']}",
            {"version": t["version"]},
            ["ticket", t["id"]],
            check={"kind": "ticket", "id": t["id"], "version": t["version"]},
            back=BACK,
        )
        if below:
            d.steps[at]["note"] = (
                f"{plural(below, 'ticket')} below it {'stays' if below == 1 else 'stay'} and {'moves' if below == 1 else 'move'} up."
            )
    d.title, d.label = f"Move {plural(len(d.steps), 'ticket')} to the bin", "Move to the bin"


def _delete_project(d: Draft, q: dict) -> None:
    p = d.project(q.get("project") or q.get("item") or q.get("name"))
    if not access.current().can("work.remove", p["team_id"]):
        raise AppError("This person may not delete that project.")
    tickets, sprints = len(p["tasks"]), len(p["sprints"])
    d.add(
        p["name"],
        "DELETE",
        f"/api/projects/{p['id']}",
        {},
        ["project", p["id"]],
        check={"kind": "project", "id": p["id"], "tickets": tickets},
    )
    d.title, d.label = f"Delete the project {p['name']} for good", "Delete it for good"
    d.undo = f"This deletes the project {p['name']} with {plural(tickets, 'ticket')} and {plural(sprints, 'sprint')}, with all comments and files. Nobody can bring it back."


def _plan(d: Draft, q: dict) -> None:
    for t in [d.ticket(i) for i in d.many(q, "ticket")]:
        project = d.app.projects.get(t["project_id"])
        names = {s["id"]: s["name"] for s in project["sprints"]}
        target = (
            None if str(q.get("sprint") or "").lower() in ("", "backlog", "none") else _sprint(project, q["sprint"])
        )
        if (target and target["id"]) == t["sprint_id"]:
            continue
        d.add(
            t["title"],
            "POST",
            f"/api/tasks/{t['id']}/plan",
            {"sprint": target and target["id"], "version": t["version"]},
            ["ticket", t["id"]],
            [["Sprint", names.get(t["sprint_id"], "Backlog"), target["name"] if target else "Backlog"]],
            {"kind": "ticket", "id": t["id"], "version": t["version"]},
            ["POST", f"/api/tasks/{t['id']}/plan", {"sprint": t["sprint_id"]}],
        )
    if not d.steps:
        raise AppError("These tickets are there already.")
    d.title = d.label = f"Plan {plural(len(d.steps), 'ticket')}"


def _new_sprint(d: Draft, q: dict) -> None:
    project = d.project(q.get("project"))
    if not access.current().can("work.plan", project["team_id"]):
        raise AppError("This person may not plan sprints there.")
    body = {
        "name": str(q.get("name") or "").strip()[:80],
        "goal": str(q.get("goal") or "")[:1000],
        "starts": day(q.get("starts")),
        "ends": day(q.get("ends")),
    }
    if not body["name"]:
        raise AppError("A sprint needs a name.")
    d.add(
        body["name"],
        "POST",
        f"/api/projects/{project['id']}/sprints",
        body,
        ["project", project["id"]],
        [[n, None, v] for n, v in (("Starts", body["starts"]), ("Ends", body["ends"]), ("Goal", body["goal"])) if v],
        back=["DELETE", "/api/sprints/$id", {}],
    )
    d.title = d.label = f"Create the sprint {body['name']}"


SPRINT = ("name", "goal", "starts", "ends")


def _change_sprint(d: Draft, q: dict) -> None:
    project = d.project(q.get("project"))
    if not access.current().can("work.plan", project["team_id"]):
        raise AppError("This person may not plan sprints there.")
    sprint, wanted = (
        _sprint(project, q.get("sprint") or "running"),
        q.get("set") if isinstance(q.get("set"), dict) else {k: q[k] for k in SPRINT if k in q},
    )
    row = d.app.db.one("SELECT * FROM sprints WHERE id=?", sprint["id"])
    old = {**{k: row[k] for k in SPRINT}, "people": json.loads(row["people"])}
    new = {
        **old,
        **{
            k: day(v) if k in ("starts", "ends") else str(v or "").strip()[:1000]
            for k, v in wanted.items()
            if k in SPRINT
        },
    }
    shown = [[k.capitalize(), old[k], new[k]] for k in SPRINT if new[k] != old[k]]
    if not shown:
        raise AppError("Say what changes: name, goal, starts or ends.")
    d.add(
        sprint["name"],
        "PUT",
        f"/api/sprints/{sprint['id']}",
        new,
        ["project", project["id"]],
        shown,
        d.app.plans.now("sprint", sprint["id"]),
        ["PUT", f"/api/sprints/{sprint['id']}", old],
    )
    d.title = d.label = f"Change the sprint {sprint['name']}"


def _remove_sprint(d: Draft, q: dict) -> None:
    project = d.project(q.get("project"))
    if not access.current().can("work.plan", project["team_id"]):
        raise AppError("This person may not plan sprints there.")
    sprint = _sprint(project, q.get("sprint"))
    if sprint["state"] != "planned":
        raise AppError("Only a sprint that has not started can be removed.")
    left = sum(t["sprint_id"] == sprint["id"] for t in project["tasks"])
    d.add(
        sprint["name"],
        "DELETE",
        f"/api/sprints/{sprint['id']}",
        {},
        ["project", project["id"]],
        [["Its tickets", None, f"{left}, they go back to the backlog"]] if left else [],
        d.app.plans.now("sprint", sprint["id"]),
    )
    d.title = d.label = f"Remove the sprint {sprint['name']}"


def _run_sprint(d: Draft, q: dict) -> None:
    project, start = d.project(q.get("project")), q.get("action") != "close"
    if not access.current().can("work.plan", project["team_id"]):
        raise AppError("This person may not run sprints there.")
    sprint = _sprint(project, q.get("sprint") or ("next" if start else "running"))
    if (sprint["state"] == "planned") != start:
        raise AppError("This sprint is running already." if start else "This sprint is not running.")
    left = sum(t["sprint_id"] == sprint["id"] and t["stage"] < 3 for t in project["tasks"])
    d.title = d.label = f"{'Start' if start else 'Close'} the sprint {sprint['name']}"
    d.add(
        sprint["name"],
        "POST",
        f"/api/sprints/{sprint['id']}/{'start' if start else 'close'}",
        {},
        ["project", project["id"]],
        [["Open tickets", None, f"{left}{'' if start else ', they go back to the backlog'}"]],
    )


# -- security and release ---------------------------------------------------------------------
def _give(d: Draft, q: dict) -> None:
    """Issues become tickets of their owners."""
    today, due = datetime.date.today().isoformat(), day(q.get("due"))
    for i in d.many(
        {**q, **({"where": {**q["where"], "state": "open"}} if isinstance(q.get("where"), dict) else {})}, "issue"
    ):
        issue = d.app.issues.get(i)
        if issue["state"] != "open":
            raise AppError(f"“{issue['title']}” is not open.")
        if issue["task"]:
            continue
        team, app_id = issue["team"], d.app.db.one("SELECT application_id FROM issues WHERE id=?", i)["application_id"]
        if not access.current().can("work.edit", team):
            raise AppError("This person may not add tickets for that team.")
        projects = [p for p in d.app.projects.list() if p["team"] == team]
        if q.get("project"):
            project = d.project(q["project"])
        else:
            fits = [
                p["id"]
                for p in projects
                if app_id
                and d.app.db.one("SELECT application_id FROM projects WHERE id=?", p["id"])["application_id"] == app_id
            ] or [p["id"] for p in projects if len(projects) == 1]
            if len(fits) != 1:
                raise AppError(
                    "Name the project for the tickets. There are: "
                    + (", ".join(p["name"] for p in projects) or "none")
                    + "."
                )
            project = d.app.projects.get(fits[0])
        owner = d.owner(q.get("owner") or issue["owner"], team) if q.get("owner") or issue["owner"] else ""
        until = due or max(issue["due"], today)
        d.add(
            f"Fix: {issue['title']}",
            "POST",
            f"/api/issues/{i}/task",
            {"project": project["id"], "owner": owner, "due": until},
            ["issue", i],
            [["Owner", None, owner or "Nobody yet"], ["Due", None, until], ["Project", None, project["name"]]],
            {"kind": "issue", "id": i, "task": None},
            ["DELETE", "/api/tasks/$id", {}],
        )
    if not d.steps:
        raise AppError("These issues have tickets already.")
    d.title = d.label = f"Create {plural(len(d.steps), 'ticket')}"


def _exception(d: Draft, q: dict) -> None:
    until, reason = day(q.get("until")), str(q.get("reason") or "").strip()[:4000]
    if not until or not reason:
        raise AppError("An exception needs a reason and the day on which it ends.")
    for i in d.many(q, "issue"):
        found = d.app.issues.get(i)
        d.add(
            found["title"],
            "POST",
            f"/api/issues/{i}/exceptions",
            {"reason": reason, "until": until},
            ["issue", i],
            [["Until", None, until], ["Reason", None, reason]],
            {"kind": "issue", "id": i, "state": "open"},
        )
    d.title = d.label = f"Ask for {plural(len(d.steps), 'exception')}"


def _scan(d: Draft, q: dict) -> None:
    code = [
        c
        for c in d.app.connectors.list()
        if c["connector"] in ("github", "gitlab", "azure-devops") and access.current().can("scan.run", c["team"])
    ]
    named = str(q.get("connection") or "").lower()
    code = [c for c in code if not named or named in c["name"].lower()]
    if len(code) != 1:
        raise AppError("Name the code connection: " + (", ".join(c["name"] for c in code) or "none is connected") + ".")
    repo, branch = str(q.get("repository") or "").strip()[:200], str(q.get("branch") or "main").strip()[:200]
    if not re.fullmatch(r"[\w.-]+(/[\w.-]+)+", repo):
        raise AppError("Name the repository like owner/name.")
    d.add(
        f"Scan {repo}, {branch}",
        "POST",
        "/api/scans",
        {"connection": code[0]["id"], "repo": repo, "branch": branch},
        fields=[["Connection", None, code[0]["name"]]],
        team=code[0]["team"],
    )
    d.title, d.label, d.slow = f"Scan {repo}, branch {branch}", "Scan", True


def _release(d: Draft, q: dict) -> None:
    where, repo = str(q.get("environment") or "").strip().lower(), str(q.get("repository") or "").strip().lower()
    places = [
        p for p in d.app.releases.overview()["environments"] if p["name"].lower() == where and repo in p["repo"].lower()
    ]
    if len(places) != 1:
        raise AppError(
            "Name the environment, and the repository when several have one with that name. There are: "
            + ", ".join(f"{p['name']} of {p['repo']}" for p in d.app.releases.overview()["environments"][:30])
            + "."
        )
    place, version, wanted = (
        places[0],
        str(q.get("version") or "").strip()[:80],
        str(q.get("commit") or "").strip().lower(),
    )
    if not version:
        raise AppError("A release needs a version.")
    known = [
        r["commit_id"]
        for r in d.app.db.rows(
            "SELECT commit_id,created FROM scans WHERE team_id=? AND lower(repo)=lower(?) AND commit_id<>'' UNION SELECT commit_id,created FROM test_runs WHERE team_id=? AND lower(repo)=lower(?) UNION SELECT commit_id,created FROM releases WHERE team_id=? AND lower(repo)=lower(?) ORDER BY created DESC LIMIT 500",
            *(place["team"], place["repo"]) * 3,
        )
    ]
    fits = list(dict.fromkeys(c for c in known if c.startswith(wanted))) if wanted else []
    if wanted and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", wanted):
        fits = [wanted]
    if len(fits) != 1:
        raise AppError(
            "Name the commit. AstraForge knows: "
            + (", ".join(c[:10] for c in dict.fromkeys(known[:5])) or "none of this repository yet")
            + "."
        )
    if not access.current().can("work.edit", place["team"]):
        raise AppError("This person may not ask for a release there.")
    d.add(
        f"{version} to {place['name']}",
        "POST",
        "/api/releases",
        {"environment": place["id"], "version": version, "commit": fits[0]},
        fields=[
            ["Repository", None, place["repo"]],
            ["Commit", None, fits[0]],
            ["Approvals needed", None, place["approvals"]],
        ],
        team=place["team"],
    )
    d.title, d.label = f"Ask for the release {version} to {place['name']}", "Ask for the release"


def _new_application(d: Draft, q: dict) -> None:
    allowed = {
        "name",
        "description",
        "owner",
        "repositories",
        "importance",
        "sensitivity",
        "stage",
        "reviewers",
        "environments",
    }
    if set(q) - allowed - {"do"}:
        raise AppError("Application creation accepts catalogue fields only.")
    team = access.team_for_new("application.manage", None)
    service = d.app.applications
    values, repos = service._fields(q), service._repos(q)
    if any(
        a["team"] == team and a["name"].casefold() == values["name"].casefold() for a in service.list()["applications"]
    ):
        raise Conflict("Your team already has an application with this name.")
    body = {**values, "repositories": repos, "team": team}
    d.add(
        values["name"],
        "POST",
        "/api/applications",
        body,
        fields=[
            [k.replace("_", " ").title(), None, ", ".join(map(str, v)) if isinstance(v, list) else v]
            for k, v in body.items()
            if k != "team" and v
        ],
        team=team,
    )
    d.title, d.label = "Register " + values["name"], "Register application"


def _new_environments(d: Draft, q: dict) -> None:
    """Only new protected environment records, never pipeline bindings or weaker policy."""
    from .catalog import _repo

    if set(q) - {"do", "repository", "names", "approvals"}:
        raise AppError(
            "This creates protected environments only. Connect or configure a pipeline separately in Astra Deploy."
        )
    team = access.team_for_new("release.manage", None)
    names = q.get("names")
    if (
        not isinstance(names, list)
        or not 1 <= len(names) <= 10
        or any(not isinstance(n, str) or not n.strip() or len(n.strip()) > 60 for n in names)
    ):
        raise AppError("Give 1 to 10 environment names.")
    names = [n.strip() for n in names]
    if len({n.casefold() for n in names}) != len(names):
        raise AppError("Each environment needs a different name.")
    repo = _repo(str(q.get("repository") or ""))
    approvals = q.get("approvals", 1)
    if type(approvals) is not int or not 1 <= approvals <= 5:
        raise AppError("Choose 1 to 5 human approvals.")
    old = d.app.db.rows("SELECT name,position FROM environments WHERE team_id=? AND lower(repo)=lower(?)", team, repo)
    if {n.casefold() for n in names} & {r["name"].casefold() for r in old}:
        raise Conflict("An environment already exists for this repository. Open Astra Deploy to review it.")
    start = max((r["position"] for r in old), default=-1) + 1
    if start + len(names) > 51:
        raise AppError("There is no room for more environments.")
    for index, name in enumerate(names, start):
        body = {
            "name": name,
            "repo": repo,
            "team": team,
            "approvals": approvals,
            "position": index,
            "needs_tests": True,
            "strict": True,
            "alone": False,
        }
        d.add(
            name,
            "POST",
            "/api/environments",
            body,
            fields=[
                ["Repository", None, repo],
                ["Human approvals", None, approvals],
                ["Passing tests required", None, "Yes"],
                ["Stop on critical issues", None, "Yes"],
                ["Pipeline bound", None, "None"],
            ],
            team=team,
        )
    d.title, d.label = f"Create {plural(len(names), 'protected environment')}", "Create environments"


# -- own things -------------------------------------------------------------------------------
def _text(q: dict, *names: str) -> str:
    """The first of these that holds words. A gap that a model left open, such as [title], counts as nothing."""
    for name in names:
        text = " ".join(str(q.get(name) or "").split()) if isinstance(q.get(name), (str, int, float)) else ""
        if text and not re.fullmatch(r"[\[<{(].*[\]>})]|\.\.\.|…", text):
            return text
    return ""


def _todo(d: Draft, q: dict) -> None:
    given = q.get("tasks") or q.get("items") or [q]
    for t in given if isinstance(given, list) else [given]:
        t = t if isinstance(t, dict) else {"text": t}
        text, due = _text(t, "text", "title", "task", "name")[:500], day(t.get("due") or t.get("date"))
        if not text:
            raise Missing(
                "Each task needs a text.",
                "What should I put on your list? You can add a day, such as “Send the report by Friday”.",
            )
        d.new.append(text)
        d.add(
            text,
            "POST",
            "/api/todos",
            {"text": text, "due": due},
            fields=[["Until", None, due]] if due else [],
            back=["DELETE", "/api/todos/$id", {}],
        )
    d.title = f"Add {plural(len(d.steps), 'task')} to your own list"
    d.label = "Add to my list"


def _change_todo(d: Draft, q: dict) -> None:
    """Text, day, or ticked off."""
    wanted = {
        **(q["set"] if isinstance(q.get("set"), dict) else {}),
        **{k: q[k] for k in ("due", "done", "new_text") if k in q},
    }
    if q.get("items", q.get("item")) and q.get("text"):
        wanted.setdefault("text", q["text"])
    if "new_text" in wanted:
        wanted["text"] = wanted.pop("new_text")
    for t in d.mine("todo", q, "text", "title", "task", "name"):
        old = {"text": t["text"], "due": t["due"], "done": t["done"] is not None}
        new = {
            **old,
            **({"text": " ".join(str(wanted["text"]).split())[:500] or t["text"]} if "text" in wanted else {}),
            **({"due": day(wanted["due"])} if "due" in wanted else {}),
            **({"done": wanted["done"] not in (False, "false", "no", 0, None)} if "done" in wanted else {}),
        }
        shown = [
            [
                n,
                old[k] if k != "done" else ("done" if old[k] else "open"),
                new[k] if k != "done" else ("done" if new[k] else "open"),
            ]
            for n, k in (("Text", "text"), ("Until", "due"), ("State", "done"))
            if new[k] != old[k]
        ]
        if shown:
            at = d.add(
                t["text"],
                "PUT",
                f"/api/todos/{t['id']}",
                {k: new[k] for k in new if new[k] != old[k]},
                ["todo", t["id"]],
                shown,
                d.app.plans.now("todo", t["id"]),
                ["PUT", f"/api/todos/{t['id']}", {k: old[k] for k in old if new[k] != old[k]}],
            )
            if (
                new["done"]
                and not old["done"]
                and t["kind"] == "ticket"
                and d.app.db.one("SELECT 1 AS ok FROM tasks WHERE id=? AND stage<3", t["record"])
            ):
                d.steps[at]["note"] = "Its ticket stays open."
    if not d.steps:
        raise AppError("It is like that already." if wanted else "Say what changes: text, due or done.")
    off = all(s["request"][2] == {"done": True} for s in d.steps)
    d.title = d.label = (
        f"Tick off {plural(len(d.steps), 'task')}" if off else f"Change {plural(len(d.steps), 'task')} on your list"
    )


def _remove_todo(d: Draft, q: dict) -> None:
    for t in d.mine("todo", q, "text", "title", "task", "name"):
        d.add(
            t["text"],
            "DELETE",
            f"/api/todos/{t['id']}",
            {},
            ["todo", t["id"]],
            check=d.app.plans.now("todo", t["id"]),
            back=BACK,
        )
    if not d.steps:
        raise AppError("The list is empty.")
    d.title, d.label = f"Move {plural(len(d.steps), 'task')} of your list to the bin", "Move to the bin"


def _memory(d: Draft, q: dict, *names: str) -> dict:
    words, rows = (
        _text(q, *names).lower().split(),
        d.app.db.rows("SELECT * FROM memories WHERE person_id=? ORDER BY created", access.current().id),
    )
    fits = [r for r in rows if r["text"].lower() == " ".join(words)] or [
        r for r in rows if words and all(w in r["text"].lower() for w in words)
    ]
    if len(fits) != 1:
        raise AppError(
            "Name one line of what is remembered, in its own words. "
            + (
                "These lines are there: " + " / ".join(r["text"] for r in rows[:20])
                if rows
                else "Nothing is remembered yet."
            )
        )
    return fits[0]


def _forget(d: Draft, q: dict) -> None:
    found = _memory(d, q, "text", "item", "line")
    d.add(
        found["text"],
        "DELETE",
        f"/api/memories/{found['id']}",
        {},
        check=d.app.plans.now("memory", found["id"]),
        back=["POST", "/api/memories", {"text": found["text"]}],
    )
    d.title, d.label = "Forget this about you", "Forget it"


def _change_memory(d: Draft, q: dict) -> None:
    found, text = _memory(d, q, "text", "item", "line"), " ".join(str(q.get("to") or "").split())[:300]
    if not text:
        raise Missing("Say what it should be, in to.", f"What should I remember instead of “{found['text']}”?")
    d.add(
        found["text"],
        "PUT",
        f"/api/memories/{found['id']}",
        {"text": text},
        fields=[["Text", found["text"], text]],
        check=d.app.plans.now("memory", found["id"]),
        back=["PUT", f"/api/memories/{found['id']}", {"text": found["text"]}],
    )
    d.title = d.label = "Change what is remembered"


def _remove_made(d: Draft, q: dict) -> None:
    given = q.get("items", q.get("item"))
    for i in dict.fromkeys(d.one(v, "made") for v in (given if isinstance(given, list) else [given])):
        row = d.app.db.one("SELECT title,kind,person_id,shared FROM made WHERE id=?", i)
        if row["person_id"] != access.current().id:
            raise AppError(f"“{row['title']}” belongs to someone else.")
        at = d.add(
            row["title"], "DELETE", f"/api/made/{i}", {}, ["made", i], check=d.app.plans.now("made", i), back=BACK
        )
        if row["shared"]:
            d.steps[at]["note"] = "The team sees it no longer."
    d.title, d.label = (
        f"Move {plural(len(d.steps), 'document or view') if len(d.steps) == 1 else str(len(d.steps)) + ' documents and views'} to the bin",
        "Move to the bin",
    )


def _own_made(d: Draft, q: dict, *kinds: str) -> dict:
    """A document or a table of this person, by its number or by words of its title that fit to exactly one."""
    given = q.get("item", q.get("items"))
    given = given[0] if isinstance(given, list) and len(given) == 1 else given
    if str(given or "").strip("[] ").isdigit() or re.fullmatch("made:[0-9a-f]{32}", str(given or "").strip()):
        found = d.app.day.open(d.one(given, "made"))
    else:
        words = str(given or _text(q, "title", "name")).lower().split()
        fits = [
            m for m in d.app.day.made() if m["kind"] in kinds and words and all(w in m["title"].lower() for w in words)
        ]
        if len(fits) != 1:
            raise Missing(
                "Name one of them by its number. Look at documents first."
                if not fits
                else "Several fit: " + ", ".join(m["title"] for m in fits[:6]),
                "Which document do you mean?",
            )
        found = d.app.day.open(fits[0]["id"])
    if not found["own"]:
        raise AppError(f"“{found['title']}” belongs to someone else.")
    if found["kind"] not in kinds:
        raise AppError(
            f"“{found['title']}” is a {'table. Use sheet.change' if found['kind'] == 'sheet' else 'document. Use document.change' if found['kind'] == 'document' else 'view. Change it with SHOW'}."
        )
    if found["shared"]:
        d.why = "Your team reads this, so look at the change first."
    return found


def _new_made(d: Draft, title: str, kind: str, content: dict, about: str) -> None:
    d.app.day._content(kind, content)  # says now what is wrong, and not only after a yes
    d.add(
        title,
        "POST",
        "/api/made",
        {"kind": kind, "title": title, "content": content, "conversation": d.conversation},
        fields=[["Length", None, about]],
        back=["DELETE", "/api/made/$id", {}],
    )
    d.steps[-1]["shows"] = kind
    d.title, d.label = f"Make the {'table' if kind == 'sheet' else 'document'} “{title}”", "Make it"


def _whole(q: dict) -> str:
    """A text with its lines."""
    return next(
        (q[k].strip() for k in ("text", "content", "markdown", "body") if isinstance(q.get(k), str) and q[k].strip()),
        "",
    )


def _new_document(d: Draft, q: dict) -> None:
    text, title = _whole(q), _text(q, "title", "name")[:160]
    if not text:
        raise Missing(
            "Write the whole text of the document in text, as Markdown.", "What should stand in the document?"
        )
    title = title or re.sub(r"[#*`]", "", text.split("\n")[0]).strip()[:80] or "Document"
    _new_made(d, title, "document", {"text": text}, f"{len(text.split()):,} words")


def _change_document(d: Draft, q: dict) -> None:
    found, text, edits = _own_made(d, q, "document"), _whole(q), q.get("edits")
    new = found["content"]["text"]
    if isinstance(edits, list) and edits:
        for e in edits[:50]:
            old, then = str((e or {}).get("find") or ""), str((e or {}).get("replace") or "")
            if not old:
                new = new.rstrip() + "\n\n" + then
            elif new.count(old) != 1:
                raise AppError(
                    f"“{old[:80]}” stands in the document {new.count(old)} times. Each find must stand there exactly once. Look at the document first."
                )
            else:
                new = new.replace(old, then)
    elif text:
        new = text
    else:
        raise Missing(
            "Say what changes: edits, a list of {find, replace}, or the whole new text.",
            "What should I change in the document?",
        )
    title = _text(q, "new_title")[:160] or found["title"]
    d.app.day._content("document", {"text": new})
    _changed_made(d, found, title, {"text": new}, _lines(found["content"]["text"], new))


def _changed_made(d: Draft, found: dict, title: str, content: dict, lines: list) -> None:
    d.add(
        found["title"],
        "PUT",
        f"/api/made/{found['id']}",
        {"title": title, "content": content, "version": found["version"]},
        ["made", found["id"]],
        [["Title", found["title"], title]] if title != found["title"] else [],
        check=d.app.plans.now("made", found["id"]),
        back=["POST", f"/api/made/{found['id']}/versions/{found['version']}", {}],
    )
    d.steps[-1]["diff"] = lines
    d.steps[-1]["shows"] = found["kind"]
    d.title, d.label = f"Change “{found['title']}”", "Change it"


def _lines(before: str, after: str) -> list[dict]:
    from .github import diff

    return diff(before, after)[:400]


def _new_sheet(d: Draft, q: dict) -> None:
    given = {k: q[k] for k in ("sheets", "rows") if k in q}
    if not given:
        raise Missing(
            'Give the table in rows, a list of rows, or in sheets, a list of {"name", "rows"}.',
            "What should stand in the table?",
        )
    content = sheets.check(given)
    title = _text(q, "title", "name")[:160] or content["sheets"][0]["name"]
    rows = sum(len(s["rows"]) for s in content["sheets"])
    _new_made(
        d,
        title,
        "sheet",
        content,
        f"{plural(rows, 'row')}{' in ' + plural(len(content['sheets']), 'sheet') if len(content['sheets']) > 1 else ''}",
    )


def _change_sheet(d: Draft, q: dict) -> None:
    found, cells = _own_made(d, q, "sheet"), q.get("cells")
    new = found["content"]
    if isinstance(cells, dict) and cells:
        new = sheets.change(new, cells)
    if isinstance(q.get("add_rows"), list):
        name = str(q.get("sheet") or new["sheets"][0]["name"]).lower()
        if name not in {s["name"].lower() for s in new["sheets"]}:
            raise AppError(
                "There is no sheet with that name. There are: " + ", ".join(s["name"] for s in new["sheets"]) + "."
            )
        new = sheets.check(
            {
                "sheets": [
                    {**s, "rows": [*s["rows"], *q["add_rows"]]} if s["name"].lower() == name else s
                    for s in new["sheets"]
                ]
            }
        )
    if q.get("sheets") or q.get("rows"):
        new = sheets.check({k: q[k] for k in ("sheets", "rows") if k in q})
    if new == found["content"]:
        raise Missing(
            'Say what changes: cells, such as {"B2": 5}, or add_rows, a list of rows, or the whole new sheets.',
            "What should I change in the table?",
        )
    _changed_made(
        d,
        found,
        _text(q, "new_title")[:160] or found["title"],
        new,
        _lines(sheets.text(found["content"]), sheets.text(new)),
    )


def _binned(d: Draft, q: dict) -> list[dict]:
    """Things in the bin, by number, or by words that fit to exactly one."""
    given, there = q.get("items", q.get("item")), d.app.bin.list()
    found = []
    for v in given if isinstance(given, list) else [given or _text(q, "text", "title", "name")]:
        if str(v).strip("[] ").isdigit():
            record = d.one(v, "binned")
            found += [b for b in there if b["id"] == record]
            continue
        words = str(v or "").lower().split()
        fits = [b for b in there if words and all(w in b["title"].lower() for w in words)]
        if len(fits) != 1:
            raise AppError(
                f"{len(fits) or 'Nothing'} in the bin {'fit' if len(fits) > 1 else 'fits'} to “{str(v)[:80]}”. Look at bin and use the number."
            )
        found += fits
    return list({b["id"]: b for b in found}.values())


def _restore(d: Draft, q: dict) -> None:
    for b in _binned(d, q):
        d.add(
            b["title"],
            "POST",
            f"/api/bin/{b['id']}/restore",
            {},
            fields=[["Kind", None, b["kind_name"]]],
            check={"kind": "bin", "id": b["id"], "there": 1},
            team="" if b["own"] else d.app.places.open("binned", b["id"])["team"],
        )
    d.title, d.label = f"Bring {plural(len(d.steps), 'item')} back from the bin", "Bring back"


def _empty(d: Draft, q: dict) -> None:
    for b in [b for b in d.app.bin.list() if b["own"]] if q.get("all") else _binned(d, q):
        d.add(b["title"], "DELETE", f"/api/bin/{b['id']}", {}, fields=[["Kind", None, b["kind_name"]]])
    if not d.steps:
        raise AppError("The bin holds nothing of this person.")
    d.title, d.label = f"Delete {plural(len(d.steps), 'item')} for good", "Delete for good"


def _remember(d: Draft, q: dict) -> None:
    text = " ".join(str(q.get("text") or "").split())[:300]
    if not text:
        raise Missing("Say what to remember.", "What should I remember about you?")
    d.new.append(text)
    d.add(text, "POST", "/api/memories", {"text": text}, back=["DELETE", "/api/memories/$id", {}])
    d.title, d.label = "Remember this about you", "Remember it"


def _moment(value: str) -> datetime.datetime:
    try:
        return datetime.datetime.fromisoformat(value).replace(tzinfo=datetime.UTC)
    except ValueError:
        raise AppError(f"starts and ends are written like 2027-01-19T14:00, not like {value[:40]}.") from None


def _span(first: datetime.datetime, last: datetime.datetime) -> str:
    return f"{first:%A, %Y-%m-%d, %H:%M} to {last:{'%H:%M' if last.date() == first.date() else '%Y-%m-%d, %H:%M'}}"


def _change_event(d: Draft, q: dict) -> None:
    """A new time keeps the length, and a new day keeps the time, when nothing else is said."""
    wanted = {
        **{k: v for k, v in q.items() if k not in ("do", "set", "item", "items", "kind_of_line")},
        **(q["set"] if isinstance(q.get("set"), dict) else {}),
    }
    if not q.get("items", q.get("item")):  # a title without a number says which event is meant
        for k in ("title", "name", "text", "summary"):
            wanted.pop(k, None)
        wanted |= {"title": q["new_title"]} if q.get("new_title") else {}
    for e in d.mine("event", q, "title", "name", "text", "summary"):
        if e["source"]:
            raise AppError(
                f"“{e['title']}” comes from another calendar, such as Outlook or Google, which AstraForge only reads. The person changes it there, and it changes here too."
            )
        first, last, begin, end = (
            d.at(e["starts"]),
            d.at(e["ends"]),
            _text(wanted, "starts", "start", "when", "to"),
            _text(wanted, "ends", "end"),
        )
        new_first = _moment(begin) if begin else first
        if begin and len(begin) <= 10:
            new_first = new_first.replace(hour=first.hour, minute=first.minute)
        new_last = _moment(end) if end else new_first + (last - first)
        if end and len(end) <= 10:
            new_last = new_last.replace(hour=last.hour, minute=last.minute)
        if str(wanted.get("minutes") or "").isdigit() and not end:
            new_last = new_first + datetime.timedelta(minutes=int(wanted["minutes"]))
        if new_last < new_first:
            raise AppError("It has to end after it starts.")
        old = {
            "title": e["title"],
            "starts": e["starts"],
            "ends": e["ends"],
            "place": e["place"],
            "people": json.loads(e["people"]),
        }
        new = {
            **old,
            "title": _text(wanted, "title", "name")[:200] or e["title"],
            "starts": new_first.timestamp() - d.offset * 60,
            "ends": new_last.timestamp() - d.offset * 60,
        }
        if "place" in wanted:
            new["place"] = str(wanted["place"] or "")[:300]
        if isinstance(wanted.get("people"), list):
            new["people"] = [str(p)[:100] for p in wanted["people"]][:50]
        shown = [["Title", old["title"], new["title"]]] if new["title"] != old["title"] else []
        shown += (
            [["When", _span(first, last), _span(new_first, new_last)]]
            if (new["starts"], new["ends"]) != (old["starts"], old["ends"])
            else []
        )
        shown += [
            [n, a, b]
            for n, a, b in (
                ("Where", old["place"], new["place"]),
                ("With", ", ".join(old["people"]), ", ".join(new["people"])),
            )
            if a != b
        ]
        if not shown:
            continue
        at = d.add(
            e["title"],
            "PUT",
            f"/api/events/{e['id']}",
            {k: new[k] for k in new if new[k] != old[k]},
            ["event", e["id"]],
            shown,
            d.app.plans.now("event", e["id"]),
            ["PUT", f"/api/events/{e['id']}", {k: old[k] for k in old if new[k] != old[k]}],
        )
        if e["sent"]:
            d.add(
                "Send the change to the people who were invited",
                "POST",
                f"/api/calendar/events/{e['id']}/tell",
                {"what": "changed"},
                fields=[["To", None, ", ".join(new["people"])[:600]]],
            )
            d.why, d.undo = "This sends the change to the people who were invited.", SOME
        elif new["people"]:
            d.steps[at]["note"] = "The people in it are not told."
    if not d.steps:
        raise AppError(
            "It is like that already."
            if set(wanted)
            & {"starts", "start", "when", "to", "ends", "end", "minutes", "title", "name", "place", "people"}
            else "Say what changes: starts, ends, title, place or people."
        )
    events = [s for s in d.steps if s["item"]]
    moved = [s for s in events if any(f[0] == "When" for f in s["fields"])]
    d.title = (
        f"{'Move' if moved else 'Change'} “{events[0]['text']}”"
        + (f" to {next(f[2] for f in moved[0]['fields'] if f[0] == 'When')}" if moved else "")
        if len(events) == 1
        else f"Change {plural(len(events), 'event')}"
    )
    d.label = "Change and tell them" if d.why else "Change it"


def _remove_event(d: Draft, q: dict) -> None:
    for e in d.mine("event", q, "title", "name", "text", "summary"):
        if e["source"]:
            raise AppError(
                f"“{e['title']}” comes from another calendar, such as Outlook or Google, which AstraForge only reads. The person removes it there, and it goes here too."
            )
        if e["sent"]:
            d.add(
                "Tell the people who were invited that it does not take place",
                "POST",
                f"/api/calendar/events/{e['id']}/tell",
                {"what": "cancelled"},
                fields=[["To", None, ", ".join(json.loads(e["people"]))[:600]]],
            )
            d.why, d.undo = "This tells the people who were invited.", SOME
        at = d.add(
            e["title"],
            "DELETE",
            f"/api/events/{e['id']}",
            {},
            ["event", e["id"]],
            [["When", None, _span(d.at(e["starts"]), d.at(e["ends"]))]],
            d.app.plans.now("event", e["id"]),
            BACK,
        )
        if not e["sent"] and json.loads(e["people"]):
            d.steps[at]["note"] = "The people in it are not told."
    events = [s for s in d.steps if s["item"]]
    d.title = (
        f"Move “{events[0]['text']}” to the bin"
        if len(events) == 1
        else f"Move {plural(len(events), 'event')} to the bin"
    )
    d.label = "Take it back and tell them" if d.why else "Move to the bin"


def _event(d: Draft, q: dict) -> None:
    title, begin, end = (
        _text(q, "title", "name", "text", "summary")[:200],
        _text(q, "starts", "start", "when"),
        _text(q, "ends", "end"),
    )
    if not title or not begin:
        lacks = " and ".join(
            w for w, there in (("a title", title), ("starts, like 2027-01-19T14:00", begin)) if not there
        )
        raise Missing(
            f"An event needs {lacks}.",
            "What should I put into your calendar, and when does it start? For example: “Dentist, tomorrow at 10:00”."
            if not title
            else f"When does “{title}” start? For example: “tomorrow at 10:00”.",
        )
    first = _moment(begin)
    last = _moment(end) if end else first + datetime.timedelta(minutes=30)
    if len(begin) <= 10:
        raise Missing("The time of day is missing.", f"At what time does “{title}” start?")
    starts, ends = (t.timestamp() - d.offset * 60 for t in (first, last))
    d.new.append(title)
    people = [str(p)[:100] for p in q.get("people") or []][:50] if isinstance(q.get("people") or [], list) else []
    d.add(
        title,
        "POST",
        "/api/events",
        {"title": title, "starts": starts, "ends": ends, "people": people, "place": str(q.get("place") or "")[:300]},
        fields=[["When", None, _span(first, last)], *([["With", None, ", ".join(people)]] if people else [])],
        back=["DELETE", "/api/events/$id", {}],
    )
    d.title, d.label = f"Put “{title}” into your calendar", "Add it"


ABILITIES = {
    "application.create": Ability(
        "Register an application",
        "application.manage",
        "name, description, owner, repositories (owner/name list), importance, sensitivity, stage, reviewers, environments",
        _new_application,
        NEVER,
        "This registers a shared application and may link existing records.",
    ),
    "environment.create": Ability(
        "Create protected environments",
        "release.manage",
        "repository (owner/name), names (list), approvals (1–5, default 1). No pipeline binding or deployment",
        _new_environments,
        NEVER,
        "This creates shared release-policy records. Approvals and passing tests remain required.",
    ),
    "service.change": Ability(
        "Change something in a connected tool",
        "connection.change",
        "connection (its name), change (as listed by the look services), params. Only when the person wants it in that tool",
        outside.change,
        "AstraForge cannot take this back in the other tool. It can send a correction.",
        "This changes something in another tool.",
    ),
    "project.create": Ability(
        "Create a project",
        "work.manage",
        "name, code (short name such as PAY), sprints: [{name, starts, ends, goal}], tickets (as in ticket.create, with optional sprint name of a planned sprint)",
        _new_project,
    ),
    "project.delete": Ability(
        "Delete a project",
        "work.remove",
        "project. Everything in it is lost for good",
        _delete_project,
        NEVER,
        "This cannot be brought back.",
    ),
    "ticket.create": Ability(
        "Create tickets",
        "work.edit",
        'project, under (number or key of the parent), sprint (its name, "running" or "next"), tickets: a list of {"title", "description", "owner", "due", "priority", "points", "type" (epic, feature, story, task, bug), "tickets": the ones below it}',
        _new_tickets,
    ),
    "ticket.change": Ability(
        "Change tickets",
        "work.edit",
        'items or where, set: {"owner", "due", "priority", "points", "title", "description", "type", "parent"}',
        _change,
    ),
    "ticket.move": Ability(
        "Move tickets", "work.edit", 'items or where, to (the name of a state, such as "In progress" or "Done")', _move
    ),
    "ticket.close": Ability(
        "Close tickets",
        "work.edit",
        'items or where. For all tickets of an epic: "where": {"under": "PAY-3"}',
        lambda d, q: _move(d, q, "done"),
    ),
    "ticket.comment": Ability(
        "Comment on tickets", "work.comment", "items or where, text. @Name tells a person", _comment, SOME
    ),
    "ticket.wait": Ability(
        "Link tickets that wait", "work.edit", "items or where, for (the ticket that has to be finished first)", _wait
    ),
    "ticket.free": Ability(
        "Take away links of tickets that wait",
        "work.edit",
        "items or where, for (the ticket that they waited for, or nothing for all)",
        _free,
    ),
    "ticket.delete": Ability(
        "Delete tickets", "work.delete", "items or where. They stay in the bin for 30 days", _delete
    ),
    "ticket.plan": Ability(
        "Plan tickets into a sprint",
        "work.edit",
        'items or where, sprint (its name, "running", "next" or "backlog")',
        _plan,
    ),
    "sprint.create": Ability("Create a sprint", "work.plan", "project, name, starts, ends, goal", _new_sprint),
    "sprint.change": Ability(
        "Change a sprint", "work.plan", "project, sprint, set: {name, goal, starts, ends}", _change_sprint
    ),
    "sprint.remove": Ability(
        "Remove a sprint that has not started",
        "work.plan",
        "project, sprint",
        _remove_sprint,
        NEVER,
        "This cannot be brought back.",
    ),
    "sprint.run": Ability(
        "Start or close a sprint",
        "work.plan",
        'project, sprint, action ("start" or "close")',
        _run_sprint,
        NEVER,
        "The report of the sprint is fixed at this moment.",
    ),
    "issue.give": Ability(
        "Give security issues to their owners as tickets",
        "work.edit",
        "items or where (filters of issues), due, owner and project only when someone names them",
        _give,
    ),
    "issue.exception": Ability(
        "Ask for an exception for an issue",
        "work.edit",
        "items, reason, until. Someone else decides",
        _exception,
        NEVER,
        "Someone else is asked to decide.",
    ),
    "code.change": Ability(
        "Change code",
        "code.edit",
        'repository, branch, files: a list of {"path", "edits": a list of {"find": text that is in the file exactly once, "replace"}}. Look at each file first. For a new file, find is empty. It becomes a draft of the person',
        coding.change,
        "You can undo this. A file that you have changed since is left alone.",
        own=True,
    ),
    "code.publish": Ability(
        "Open a pull request",
        "code.publish",
        "repository, branch, title (starts with the key of the ticket, such as PAY-12), text. It holds all drafts of the person for this branch",
        coding.publish,
        "Close the pull request in your code tool to take it back.",
        "This changes something in another tool.",
    ),
    "scan.run": Ability("Scan a branch", "scan.run", "repository, branch, connection", _scan, NEVER),
    "release.ask": Ability(
        "Ask for a release",
        "release.ask",
        "environment, version, commit (at least 7 characters), repository. A person approves and starts it",
        _release,
        "You can stop the request in Releases.",
        "Other people are asked to approve it.",
    ),
    "list.add": Ability(
        "Add to the own list",
        "app.use",
        'tasks: a list of {"text", "due"}. Only for the person who asks',
        _todo,
        own=True,
    ),
    "list.change": Ability(
        "Change the own list",
        "app.use",
        'items (numbers of my_list), and what changes: "text", "due", "done" (true or false)',
        _change_todo,
        own=True,
    ),
    "list.done": Ability(
        "Tick off tasks of the own list",
        "app.use",
        'items (numbers of my_list), or "all": true for every open one',
        lambda d, q: _change_todo(
            d, {**{k: v for k, v in q.items() if k not in ("due", "set", "new_text")}, "done": True}
        ),
        own=True,
    ),
    "list.remove": Ability(
        "Delete from the own list",
        "app.use",
        'items (numbers of my_list), or "all": true for every open one, or "all": "done" for those that are done',
        _remove_todo,
        own=True,
    ),
    "calendar.add": Ability(
        "Add to the own calendar",
        "app.use",
        "title, starts and ends (2027-01-19T14:00 in the time of the person), people, place. Nobody is invited",
        _event,
        own=True,
    ),
    "calendar.change": Ability(
        "Move or change an event of the own calendar",
        "app.use",
        "item (its number in my_calendar), and what changes: starts, ends, title, place, people. With only starts it keeps its length",
        _change_event,
        own=True,
    ),
    "calendar.remove": Ability(
        "Delete an event of the own calendar", "app.use", "items (numbers of my_calendar)", _remove_event, own=True
    ),
    "document.make": Ability(
        "Write a document",
        "app.use",
        "title, text (all of it, in Markdown). The person can save it as Word or PDF",
        _new_document,
        own=True,
    ),
    "document.change": Ability(
        "Change an own document",
        "app.use",
        'item (its number), edits: a list of {"find": text that is in it exactly once, "replace"}, or text (the whole new text)',
        _change_document,
        own=True,
    ),
    "sheet.make": Ability(
        "Make a table",
        "app.use",
        'title, sheets: a list of {"name", "rows": a list of rows, each a list of cells}. A cell can hold a formula such as "=SUM(B2:B9)". The person can save it as Excel',
        _new_sheet,
        own=True,
    ),
    "sheet.change": Ability(
        "Change an own table",
        "app.use",
        'item (its number), cells: {"B2": 5, "Costs!C3": "=B2*2"}, add_rows: a list of rows, sheet',
        _change_sheet,
        own=True,
    ),
    "made.remove": Ability(
        "Delete own documents, tables and views", "app.use", "items (numbers of documents)", _remove_made, own=True
    ),
    "memory.add": Ability(
        "Remember something about the person", "app.use", "text. Only when the person asks for it", _remember, own=True
    ),
    "memory.change": Ability(
        "Change what is remembered",
        "app.use",
        "text (some words of the line), to (the new line)",
        _change_memory,
        own=True,
    ),
    "memory.remove": Ability(
        "Forget something about the person", "app.use", "text (some words of the line)", _forget, own=True
    ),
    "bin.restore": Ability(
        "Bring something back from the bin", "app.use", "items (numbers of bin)", _restore, "You can delete it again."
    ),
    "bin.empty": Ability(
        "Delete for good what is in the bin",
        "app.use",
        'items (numbers of bin), or "all": true for everything of the person',
        _empty,
        NEVER,
        "This cannot be brought back.",
    ),
}


SAYS = {
    "application.create": "register application create catalog",
    "environment.create": "create environment deploy configure",
    "project.create": "create add make new start set project plan",
    "ticket.create": "create add make new write open split break plan log raise ticket task bug story epic",
    "ticket.change": "change set update assign reassign give rename edit make priority owner due mark put move raise lower",
    "ticket.move": "move put close finish done complete start reopen mark resolve set progress review",
    "ticket.close": "close finish done complete mark resolve move set",
    "ticket.comment": "comment write note reply answer say tell add ask",
    "ticket.wait": "wait link block depend first before",
    "ticket.free": "wait link block depend unlink remove free",
    "ticket.delete": "delete remove clear bin trash clean drop erase",
    "ticket.plan": "plan sprint put move add backlog schedule",
    "sprint.create": "create add make new plan sprint start",
    "sprint.change": "change rename move extend shorten set update edit goal",
    "issue.give": "give assign ticket owner create make hand send distribute",
    "code.change": "change fix write add update edit refactor remove make implement create rename replace delete correct",
    "scan.run": "scan check test run look",
    "list.add": "add create make put remind remember list todo note need want",
    "list.change": "change move put set rename edit update due tomorrow later",
    "list.done": "done finish complete tick check did mark close",
    "list.remove": "delete remove clear bin trash clean drop erase",
    "calendar.add": "add put book schedule plan create make calendar meeting event remind block set",
    "calendar.change": "move change reschedule shift postpone push bring rename later earlier instead set update edit extend shorten delay",
    "calendar.remove": "delete remove cancel clear bin drop erase",
    "document.make": "write make create draft put turn save keep prepare generate give want need export document doc word pdf report file page letter summary summarize",
    "document.change": "change edit rewrite update add remove shorten extend fix correct replace write make translate improve put insert rename",
    "sheet.make": "make create put turn save keep prepare generate give want need export table sheet excel spreadsheet list csv xlsx",
    "sheet.change": "change edit update add remove fix correct replace put set insert calculate sum make rename",
    "made.remove": "delete remove clear bin trash clean drop",
    "memory.add": "remember note know keep save",
    "memory.change": "remember change update correct",
    "memory.remove": "forget delete remove",
    "bin.restore": "restore bring back undelete recover return undo",
}
ABILITIES = {name: a._replace(says=SAYS.get(name, "")) for name, a in ABILITIES.items()}


# what models call these when they do not remember the name
def _names(ability: str, *others: str) -> dict:
    return dict.fromkeys(others, ability)


THINGS = {
    "list": ("todo", "todos", "my_list", "to_do", "task_list"),
    "calendar": ("event", "events", "meeting", "my_calendar", "reminder", "appointment"),
    "ticket": ("tickets", "issue_ticket", "story"),
    "project": ("projects",),
    "sprint": ("sprints",),
    "memory": ("memories",),
    "made": ("document", "documents", "view"),
    "bin": ("trash",),
}
VERBS = {
    "add": ("create", "new"),
    "create": ("add", "new"),
    "change": ("update", "edit", "move", "reschedule", "modify", "set"),
    "remove": ("delete", "cancel", "clear"),
    "delete": ("remove", "cancel"),
    "done": ("complete", "close", "finish", "check", "tick"),
    "restore": ("bring_back", "undelete"),
    "empty": ("clear", "delete", "remove"),
    "close": ("complete", "finish", "done"),
}
ALSO = {
    **{
        f"{thing}.{verb}": name
        for name in ABILITIES
        for own, does in [name.split(".")]
        if own in THINGS
        for thing in (own, *THINGS[own])
        for verb in (does, *VERBS.get(does, ()))
        if f"{thing}.{verb}" not in ABILITIES
    },
    **_names("list.add", "task.add", "tasks.add"),
    **_names("calendar.add", "calendar.event", "calendar.reminder"),
    **_names("ticket.move", "tickets.move", "ticket.state"),
    **_names(
        "document.make",
        "document.create",
        "document.add",
        "document.new",
        "document.write",
        "document.save",
        "doc.make",
        "doc.create",
        "file.make",
        "file.create",
        "word.make",
        "pdf.make",
        "report.make",
    ),
    **_names("document.change", "document.update", "document.edit"),
    **_names(
        "sheet.make",
        "sheet.create",
        "sheet.add",
        "sheet.new",
        "table.make",
        "table.create",
        "excel.make",
        "excel.create",
        "spreadsheet.make",
        "spreadsheet.create",
        "csv.make",
    ),
    **_names("sheet.change", "sheet.update", "sheet.edit", "table.change", "table.update", "table.edit"),
    "memory.save": "memory.add",
    "ticket.archive": "ticket.delete",
}


# what an item looks like, by kind. A change is taken back only while this is what the change has left
MARKS = {
    "ticket": "SELECT version FROM tasks WHERE id=?",
    "todo": "SELECT text,due,CASE WHEN done IS NULL THEN 0 ELSE 1 END AS done FROM todos WHERE id=?",
    "event": "SELECT title,starts,ends,place,people FROM events WHERE id=?",
    "memory": "SELECT text FROM memories WHERE id=?",
    "sprint": "SELECT name,goal,starts,ends,people,state FROM sprints WHERE id=?",
    "comment": "SELECT text FROM comments WHERE id=?",
    "need": "SELECT other_task FROM task_needs WHERE id=?",
    "project": "SELECT (SELECT count(*) FROM tasks t WHERE t.project_id=p.id) AS tickets FROM projects p WHERE p.id=?",
    "made": "SELECT version FROM made WHERE id=?",
}


class Plans:
    def __init__(self, app):
        self.app, self.db, self.abilities = app, app.db, dict(ABILITIES)  # a module may add its own ability in `start`
        app.jobs.handlers["plan"] = lambda payload, job: self._run(
            payload["plan"], bool(payload.get("back")), bool(payload.get("all"))
        )
        app.jobs.every("plans.clean", 86400, lambda payload, job: self._clean())

    def able(self) -> list[str]:
        """What this person may do through the AI. Their own rights always count too."""
        me = access.current()
        return (
            [n for n, a in self.abilities.items() if me.can(a.right)]
            if me.can("ai.change") and not self.app.models.control.stopped()
            else []
        )

    # -- making ---------------------------------------------------------------------------
    def prepare(
        self,
        data: dict,
        known: dict | None = None,
        offset: int = 0,
        conversation: str | None = None,
        life: int = LIFE,
        source: str = "",
        said: Said | None = None,
        *,
        import_file: str | None = None,
        objective: str | None = None,
    ) -> dict:
        """With `said`, what the person asked for in the chat, small changes start at once. Everything else waits for the yes."""
        name = str(data.get("do")).strip()
        if name == "plan.batch":
            return self._batch(data, known, offset, conversation, life, source, objective=objective, said=said)
        if name == "plan.import_checklist":
            return self._import_checklist(data, known, offset, conversation, life, source, objective=objective)

        name = name if name in self.abilities else ALSO.get(name.lower().replace(" ", "_"), "")
        ability = self.abilities.get(name)
        if self.app.models.control.stopped():
            raise AppError(STOPPED)
        if not access.current().can("ai.change"):
            raise Forbidden(
                "Your role lets you ask the AI, but not change anything through it. You can make this change yourself in the tab."
            )
        if not ability or not access.current().can(ability.right):
            raise NotFound(
                "That is not possible here, or this person may not do it. AstraForge has these: "
                + ", ".join(self.able())
                + "."
            )
        draft = Draft(self.app, known or {})
        draft.offset, draft.undo, draft.conversation = offset, ability.undo, conversation
        draft.import_file, draft.objective = import_file, objective
        if objective:
            from .objectives import _name, named_todo

            original = self.db.one(
                "SELECT request FROM objectives WHERE id=? AND person_id=?", objective, access.current().id
            )
            named = named_todo(original["request"]) if original else ""
            if named:
                matches = [
                    r
                    for r in self.db.rows("SELECT id,text FROM todos WHERE person_id=?", access.current().id)
                    if _name(r["text"]) == _name(named)
                ]
                if len(matches) != 1:
                    raise Missing(
                        "The named to-do is missing or ambiguous.",
                        f"Which exact to-do named “{named}” do you mean? {len(matches)} matches.",
                    )
        ability.prepare(draft, data)
        if name == "list.remove" and data.get("all"):
            draft.why = f"Review the {len(draft.steps)} items to be deleted."
        same = {json.dumps(s["request"], sort_keys=True) for s in draft.steps}
        if said and said.done >= same:  # a model that repeats itself does not do it twice
            raise AppError("This was done already in this answer. Do not write it again, and say that it is done.")
        why = self._why(name, ability, draft, said)
        plan, now = new_id(), time.time()
        with self.db.write() as db:
            self._once(db, objective, draft.steps)
            db.execute(
                "INSERT INTO plans(id,person_id,conversation_id,title,label,undo,steps,status,slow,source,created,expires,why,direct,objective_id) VALUES(?,?,?,?,?,?,?,'waiting',?,?,?,?,?,?,?)",
                (
                    plan,
                    access.current().id,
                    conversation,
                    draft.title[:300],
                    draft.label[:80],
                    draft.undo,
                    json.dumps(draft.steps),
                    int(draft.slow),
                    source[:100],
                    now,
                    now + life,
                    why or "",
                    int(why is None),
                    objective,
                ),
            )
        if why is None:
            said.count, said.done = said.count + len(draft.steps), said.done | same
            self._start(plan, "plan.asked")
        return self.get(plan)

    def _import_checklist(
        self,
        data: dict,
        known: dict | None,
        offset: int,
        conversation: str | None,
        life: int,
        source: str,
        objective: str | None = None,
    ) -> dict:
        """Turn an owned, visible spreadsheet into a reviewable project plan."""
        from . import work_import

        if self.app.models.control.stopped():
            raise AppError(STOPPED)
        actor = access.current()
        if not all(actor.can(right) for right in ("ai.change", "work.manage", "work.edit")):
            raise Forbidden("You need permission to create a project and its tickets.")
        draft = Draft(self.app, known or {})
        record = draft.one(data.get("file"), "upload")
        meta = self.app.files.get(record)
        if meta["note"]:
            raise AppError("This file could not be read completely. Fix it before importing to avoid missing rows.")
        text = self.app.files.text(record)
        if meta["look"] == "xlsx":
            rows = work_import.read_xlsx(text)
        elif meta["look"] == "text" and meta["name"].lower().endswith(".csv"):
            rows = work_import.read_csv(text)
        else:
            raise AppError("The checklist must be an Excel or CSV file.")
        team = access.team_for_new("work.manage", None)
        if not actor.can("work.edit", team):
            raise Forbidden("You may not create tickets in that team.")
        self.app.projects.check_import(text, team)
        tickets = []
        people = self.app.people.who_can("work.read", team)
        for row in rows:
            safe = {}
            for field in ("title", "description"):
                value, hidden = self.app.careful.clean(row[field], team, None)
                safe[field] = value + (" [Sensitive data removed]" if hidden else "")
                if self.app.db.shared:
                    self.app.careful.share(safe[field], team, False)
            requested_owner = row["owner"]
            matches = (
                [p for p in people if p["name"].casefold() == requested_owner.casefold()] if requested_owner else []
            )
            owner = matches[0]["name"] if len(matches) == 1 else ""
            if requested_owner and not owner:
                safe["description"] += "\nAssignee not resolved; left unassigned."
            tickets.append({**safe, "priority": row["priority"], "due": day(row["due"]), "owner": owner})
        # Compiles the existing project creation and existing durable approval.
        # Do not take the model's claimed row count or execution instructions.
        name = str(data.get("name") or "").strip()[:80]
        plan_data = {"do": "project.create", "name": name, "code": data.get("code"), "tickets": tickets}
        actions = [plan_data]
        if data.get("start") or data.get("end"):
            try:
                duration = int(data.get("sprint_days", 7))
                reminders = int(data.get("reminders", 0))
            except (TypeError, ValueError):
                raise AppError("Sprint length and reminder count must be whole numbers.") from None
            sprints, weekdays = work_import.schedule(tickets, day(data.get("start")), day(data.get("end")), duration)
            plan_data["sprints"] = sprints
            if not 0 <= reminders <= min(10, len(weekdays)):
                raise AppError("Choose at most 10 reminders, one per business day.")
            for i in range(reminders):
                date = weekdays[min(len(weekdays) - 1, (i + 1) * len(weekdays) // reminders - 1)]
                actions.append({"do": "calendar.add", "title": f"Review {name} checklist", "starts": f"{date}T09:00"})
        elif data.get("reminders"):
            raise AppError("Give a start and end date before scheduling reminders.")
        if data.get("personal_todo") is True:
            actions.append(
                {"do": "list.add", "tasks": [{"text": f"Review {name} checklist", "due": day(data.get("end"))}]}
            )
        track = None
        if data.get("track_goal") is True:
            if "goals" not in self.app.parts or not actor.can("goal.run", team):
                raise Forbidden(
                    "Project goals are unavailable to this person. Remove track_goal or ask an administrator."
                )
            track = {"title": f"Complete {name} checklist", "ends": day(data.get("end"))}
        return (
            self._batch(
                {"actions": actions},
                known,
                offset,
                conversation,
                life,
                source,
                depend_on_first=True,
                import_file=record,
                track_goal=track,
                objective=objective,
            )
            if len(actions) > 1 or track
            else self.prepare(
                plan_data, known, offset, conversation, life, source, said=None, import_file=record, objective=objective
            )
        )

    def _batch(
        self,
        data: dict,
        known: dict | None,
        offset: int,
        conversation: str | None,
        life: int,
        source: str,
        depend_on_first: bool = False,
        *,
        import_file: str | None = None,
        track_goal: dict | None = None,
        objective: str | None = None,
        said: Said | None = None,
    ) -> dict:
        """Compile compatible reversible actions to one persistent plan.

        Children go through the same authorized ability preparers as single
        changes. No child is saved or executed until the entire preview is ready.
        Cross-action references are not accepted yet; nested project tickets
        use the existing server-generated step references.
        """
        if self.app.models.control.stopped():
            raise AppError(STOPPED)
        if not access.current().can("ai.change"):
            raise Forbidden("Your role cannot change work through the AI.")
        actions = data.get("actions")
        if not isinstance(actions, list) or not (1 if track_goal else 2) <= len(actions) <= BATCH_ACTIONS:
            raise AppError(f"A batch needs 2 to {BATCH_ACTIONS} actions.")
        draft = Draft(self.app, known or {})
        draft.offset, draft.conversation, draft.undo = offset, conversation, CAN
        draft.import_file, draft.objective = import_file, objective
        seen, groups = set(), []
        for action in actions:
            if not isinstance(action, dict):
                raise AppError("Each action in a batch must be an object.")
            name = str(action.get("do"))
            ability = self.abilities.get(name)
            if name not in BATCH_SAFE or not ability or not access.current().can(ability.right):
                raise AppError("That action is not available in this batch. No changes were made.")
            if name == "ticket.change" and set(action.get("set") or {}) != {"owner"}:
                raise AppError("Only assignment is supported as a ticket change in a batch.")
            canonical = json.dumps(action, sort_keys=True)
            if canonical in seen or '"$step"' in canonical:
                raise AppError("A batch cannot repeat an action or supply internal step references.")
            seen.add(canonical)
            first = len(draft.steps)
            ability.prepare(draft, action)
            groups.append((name, ability, draft.steps[first:]))
            if depend_on_first and first:
                for step in draft.steps[first:]:
                    step["needs"] = [0]  # server-generated: project creation must succeed
            if len(draft.steps) == first:
                raise AppError("An action had nothing to do. No changes were made.")
            if name == "project.create" and action.get("tickets"):
                team = draft.steps[first]["team"]
                if not access.current().can("work.edit", team):
                    raise Forbidden("This person may not create tickets in that team.")
        # For a delegated two-column split, put the new tickets in their requested
        # final states in the same preview/transactional plan, including file plans.
        from .objectives import category, creates, mixed_states

        request = said.request if said else ""
        if objective:
            original = self.db.one(
                "SELECT request FROM objectives WHERE id=? AND person_id=?", objective, access.current().id
            )
            request = original["request"] if original else request
        if mixed_states(request):
            tickets = [
                s
                for s in draft.steps
                if creates(s) and category(s) == "Board tickets" and isinstance(s["request"][1], dict)
            ]
            if len(tickets) >= 2:
                for i, step in enumerate(tickets):
                    state = "s1" if i < len(tickets) // 2 else "s0"
                    step["request"][2]["state"] = state
                    step["fields"].append(["State", None, "In progress" if state == "s1" else "Backlog"])
        requests = [json.dumps(s["request"], sort_keys=True) for s in draft.steps]
        if len(requests) != len(set(requests)):
            raise AppError("A batch cannot contain identical changes.")
        if len({s["team"] for s in draft.steps if s["team"]}) > 1:
            raise AppError("Choose one team for a creation batch. Personal work may be included.")
        draft.title = draft.label = "Create work"
        if track_goal:
            if not import_file or draft.steps[0]["request"][:2] != ["POST", "/api/projects"]:
                raise AppError("A tracked import goal needs a newly created project.")
            needs = [n for n, step in enumerate(draft.steps) if step["team"]]
            at = draft.add(
                track_goal["title"],
                "POST",
                "/api/goals",
                {**track_goal, "track_project": {"$step": 0}},
                fields=[
                    ["Completion", None, "All actual project tickets completed"],
                    ["Target date", None, track_goal["ends"] or "Not set"],
                ],
                team="",
            )
            draft.steps[at]["needs"] = needs
            draft.undo = "You can undo eligible project, ticket and calendar changes. The goal is a separate monitor; stop it in Goals if no longer needed."
            draft.title = draft.label = "Create work and track goal"
        why = self._why("plan.batch", None, draft, said, groups=groups, batch=True)
        direct = why is None
        why = why or ""
        plan, now = new_id(), time.time()
        with self.db.write() as db:
            self._once(db, objective, draft.steps)
            db.execute(
                "INSERT INTO plans(id,person_id,conversation_id,title,label,undo,steps,status,slow,source,created,expires,why,direct,objective_id) VALUES(?,?,?,?,?,?,?,'waiting',?,?,?,?,?,?,?)",
                (
                    plan,
                    access.current().id,
                    conversation,
                    draft.title,
                    draft.label,
                    draft.undo,
                    json.dumps(draft.steps),
                    int(draft.slow),
                    source[:100],
                    now,
                    now + life,
                    why,
                    int(direct),
                    objective,
                ),
            )
        if direct:
            said.count += len(draft.steps)
            said.done |= set(requests)
            self._start(plan, "plan.asked")
        return self.get(plan)

    def _once(self, db, objective: str | None, steps: list[dict]) -> None:
        if not objective:
            return
        self.db.lock(db, "objectives", objective)
        record = db.execute(
            "SELECT id,items,request,created FROM objectives WHERE id=? AND person_id=?",
            (objective, access.current().id),
        ).fetchone()
        if not record:
            raise NotFound("That objective is not available.")
        requested = {json.dumps(s["request"], sort_keys=True) for s in steps}
        past = [
            s
            for row in db.execute(
                "SELECT steps FROM plans WHERE objective_id=? AND person_id=?", (objective, access.current().id)
            )
            for s in json.loads(row["steps"])
        ]
        prior = {json.dumps(s["request"], sort_keys=True) for s in past}
        if requested & prior:
            raise Conflict(
                "Some of this work was already prepared for this objective. Review the existing plan; do not repeat it."
            )
        from .objectives import reserve

        reserve(db, dict(record), past, steps)

    def _objective_guard(self, db, row: dict) -> None:
        """Recheck persisted reservations before an approval or a restarted worker."""
        objective = row["objective_id"]
        self.db.lock(db, "objectives", objective)
        from .objectives import reserve

        record = db.execute(
            "SELECT id,items,request,created FROM objectives WHERE id=? AND person_id=?",
            (objective, access.current().id),
        ).fetchone()
        if not record:
            raise Conflict("The objective is no longer available. Ask again before running this plan.")
        prior = [
            s
            for r in db.execute(
                "SELECT steps FROM plans WHERE objective_id=? AND person_id=?", (objective, access.current().id)
            )
            for s in json.loads(r["steps"])
        ]
        reserve(db, dict(record), prior, [], reviewing=json.loads(row["steps"]))

    def _target_names(self, step: dict) -> tuple[dict | None, list[str]]:
        """Read the real target, not the model's description or the preview's truncated label."""
        item = step.get("item")
        check = step.get("check") or {}
        if check.get("kind") in ("memory", "sprint"):
            kind, identity = check["kind"], check["id"]
            row = (
                self.db.one(
                    "SELECT text AS title FROM memories WHERE id=? AND person_id=?", identity, access.current().id
                )
                if kind == "memory"
                else self.db.one("SELECT name AS title FROM sprints WHERE id=?", identity)
            )
            return ({"kind": kind, "id": identity}, [row["title"]]) if row else (None, [])
        if not item:
            return None, []
        found = self.app.places.open(item["kind"], item["id"])
        # Fixed queries; full names, not the abbreviated preview.
        queries = {
            "todo": "SELECT text AS title FROM todos WHERE id=?",
            "event": "SELECT title FROM events WHERE id=?",
            "made": "SELECT title FROM made WHERE id=?",
            "ticket": "SELECT title FROM tasks WHERE id=?",
            "project": "SELECT name AS title FROM projects WHERE id=?",
        }
        q = queries.get(item["kind"])
        row = self.db.one(q, item["id"]) if q else None
        names = [row["title"]] if row else []
        if item["kind"] == "ticket":
            names.append(found["label"])
        if item["kind"] == "project":
            code = self.db.one("SELECT code FROM projects WHERE id=?", item["id"])
            if code:
                names.append(code["code"])
        return found, names

    def _unique_name(self, item: dict, name: str) -> bool:
        """Duplicate visible names do not implicitly designate one record."""
        kind = item["kind"]
        queries = {
            "todo": "SELECT id FROM todos WHERE person_id=? AND lower(text)=lower(?)",
            "event": "SELECT id FROM events WHERE person_id=? AND lower(title)=lower(?)",
            "made": "SELECT id FROM made WHERE person_id=? AND lower(title)=lower(?)",
            "memory": "SELECT id FROM memories WHERE person_id=? AND lower(text)=lower(?)",
        }
        if kind in queries:
            return len(self.db.rows(queries[kind], access.current().id, name)) == 1
        if kind == "ticket":
            candidates = self.db.rows(
                "SELECT t.id,p.team_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE lower(t.title)=lower(?) OR lower(p.code || '-' || CAST(t.number AS TEXT))=lower(?)",
                name,
                name,
            )
        elif kind == "project":
            candidates = self.db.rows(
                "SELECT id,team_id FROM projects WHERE lower(name)=lower(?) OR lower(code)=lower(?)", name, name
            )
        elif kind == "sprint":
            candidates = self.db.rows(
                "SELECT s.id,p.team_id FROM sprints s JOIN projects p ON p.id=s.project_id WHERE lower(s.name)=lower(?)",
                name,
            )
        else:
            return False
        return [r["id"] for r in candidates if access.current().can("work.read", r["team_id"])] == [item["id"]]

    @staticmethod
    def _mentions(text: str, name: str) -> bool:
        return bool(
            name.strip()
            and re.search(r"(?<![\w-])" + re.escape(name.strip().casefold()) + r"(?![\w-])", text.casefold())
        )

    def _protected(self, step, said):
        item, names = self._target_names(step)
        exclusion = re.search(
            r"\b(?:but\s+keep|except|excluding|without changing|(?:do not|don't|never)\s+(?:delete|remove|close|change|move|erase|trash))\b",
            said.request.casefold(),
        )
        if exclusion and item and any(self._mentions(said.request[exclusion.start() :], n) for n in names):
            raise Conflict(
                "This action contradicts an explicitly protected item: " + step["text"] + ". No changes were prepared."
            )
        return exclusion

    @staticmethod
    def _plain_order(text: str) -> bool:
        return bool(
            re.fullmatch(
                r"\s*(?:(?:please|ok(?:ay)?|hey|thanks|thank you|now)[\s,.!]+)*(?:please|ok(?:ay)?|hey|thanks|thank you|now)?\s*[.!]?\s*",
                text,
                re.I,
            )
        )

    @staticmethod
    def _clauses(said: Said) -> list[Said]:
        """Split only at clause boundaries. Keep the original typed offsets.
        The whole request is tried first, so values and precise compound
        forms are not accidentally split. Every remaining clause must match.
        """
        from copy import copy

        request = said.request
        typed = said.typed if said.typed is not None else request
        result, end = [], 0
        boundaries = re.finditer(
            r"[,;\n]|[.!?](?=\s|$)|\s+(?:and|then)\s+(?=(?:delete|remove|close|move|assign|change|set|rename|add|make|cancel|edit|give|tick|mark)\b)",
            request,
            re.I,
        )
        for m in [*boundaries, None]:
            last = m.start() if m else len(request)
            if request[end:last].strip():
                part = copy(said)
                part.request, part.typed = request[end:last], typed[end:last]
                result.append(part)
            if m:
                end = m.end()
        return result

    def _scope(self, name: str, step: dict, said: Said, created: set) -> str | None:
        """Accept a complete positive order, not a matching substring.
        The real target and every changed field are checked against it.
        Unknown grammar or unconsumed words require review.
        """
        item, names = self._target_names(step)
        request = said.request.casefold()
        typed = said.typed.casefold() if said.typed is not None else request
        refusal = "Review the exact operation and items: the whole request is not a clear order."
        if not item or len(typed) != len(request):
            return refusal

        def clean(value):
            value = value.strip().rstrip(".!?").strip()
            return " ".join(value.strip("\"'“”‘’").split())

        def subject(value):
            value = clean(value)
            value = re.sub(r"\s+(?:please|now|todo|to-do|task)$", "", value)
            return clean(
                re.sub(
                    r"^(?:(?:the|my|a|an|ticket|task|to-do|todo|calendar|event|meeting|document|project|memory|named|called)\s+)+",
                    "",
                    value,
                )
            )

        def named(value, *, partial=False):
            value = clean(value)
            choices = {value, subject(value)}
            if item["id"] == said.opened and choices & {
                "this",
                "it",
                "this one",
                "this ticket",
                "this task",
                "this event",
                "this document",
                "this project",
                "this to-do",
            }:
                return True
            if any(clean(n.casefold()) in choices and self._unique_name(item, n) for n in names):
                return True
            if item["kind"] == "todo" and partial:
                rows = self.db.rows("SELECT id,text FROM todos WHERE person_id=?", access.current().id)
                # A whole explicit target list is accepted only if each
                # component independently resolves to one real to-do.
                ids = []
                for v in re.split(r"\s+and\s+", value):
                    v = subject(v)
                    exact = [r for r in rows if clean(r["text"].casefold()) == v]
                    fits = exact or [r for r in rows if self._mentions(r["text"], v)]
                    if len(fits) != 1:
                        return False
                    ids.append(fits[0]["id"])
                return item["id"] in ids
            if item["kind"] == "ticket" and value in {"my late ticket", "the late ticket"}:
                matches, total = self.app.looks["tickets"].find(
                    self.app, {"late": True, "mine": value.startswith("my "), "most": 2}
                )
                return total == 1 and len(matches) == 1 and matches[0].id == item["id"]
            return False

        # Strip only literal politeness, never arbitrary introductions.
        lead = re.match(
            r"\s*(?:(?:please|ok(?:ay)?|hey|thanks|thank you|can you|could you|would you|i want you to|and|then)\b[\s,]*)*",
            request,
        )
        start = lead.end()
        finish = len(request)
        trailing = re.search(r"(?:[\s,]+(?:please|now|thanks))+\s*[.!?]?\s*$", request[start:])
        if not trailing and name not in ("document.change", "ticket.comment", "sheet.change"):
            trailing = re.search(r"[\s,]+thank you\s*[.!?]?\s*$", request[start:])
        if trailing:
            finish = start + trailing.start()
        order = request[start:finish].strip().rstrip(".!?").rstrip()
        auth = typed[start:finish]

        def form(pattern):
            match = re.fullmatch(pattern, order)
            if not match:
                return None
            # Every syntactic operation marker is typed. Values may be pasted.
            for k in ("op", "verb", "marker"):
                if k in match.groupdict() and match[k] is not None and auth[match.start(k) : match.end(k)] != match[k]:
                    return None
            return match

        def correct_value(value, actual):
            return clean(value) == clean(str(actual).casefold())

        def owner(value, actual):
            wanted = clean(value)
            people = [p["name"] for p in self.app.people.who_can("work.read", item["team"])]
            fits = [p for p in people if p.casefold() == wanted] or [
                p for p in people if wanted in p.casefold().split() or p.casefold().startswith(wanted)
            ]
            return len(set(fits)) == 1 and fits[0] == actual

        def due(value, actual):
            value = clean(value)
            today = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=said.offset)).date()
            weekdays = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
            m = re.fullmatch(r"(next )?(" + "|".join(weekdays) + ")", value)
            if m:
                delta = (weekdays.index(m[2]) - today.weekday()) % 7
                return str(actual) == (today + datetime.timedelta(days=delta or (7 if m[1] else 0))).isoformat()
            if value in ("today", "tomorrow"):
                return str(actual) == (today + datetime.timedelta(days=int(value == "tomorrow"))).isoformat()
            for pattern in ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%d %B", "%d %b"):
                try:
                    if "%Y" in pattern:
                        date = datetime.datetime.strptime(value, pattern).date()
                    else:
                        date = datetime.datetime.strptime(value + " " + str(today.year), pattern + " %Y").date()
                        if date < today:
                            date = date.replace(year=today.year + 1)
                    return str(actual) == date.isoformat()
                except ValueError:
                    pass
            return False

        fields = {f[0]: f[2] for f in step["fields"]}
        removals = {
            "list.remove": "delete|remove|erase|trash|drop|bin|cancel|get rid of",
            "ticket.delete": "delete|remove|erase|trash|drop|bin|get rid of",
            "project.delete": "delete|remove|erase|get rid of",
            "calendar.remove": "delete|remove|cancel|trash|get rid of",
            "made.remove": "delete|remove|trash|get rid of",
            "memory.remove": "forget|delete|remove",
            "sprint.remove": "delete|remove|cancel",
        }
        if name in removals:
            m = form(r"(?P<op>" + removals[name] + r")\s+(?P<target>.+)")
            if m:
                target = m["target"]
                # Source is a literal type-specific qualifier, not free prose.
                suffix = {
                    "list.remove": r"\s+from (?:my|the) (?:list|to-dos|todos|to-do list)$",
                    "calendar.remove": r"\s+from (?:my|the) calendar$",
                }.get(name)
                if suffix:
                    target = re.sub(suffix, "", target)
                keep = re.fullmatch(r"(.+?)\s+but keep\s+(.+)", target)
                if keep:
                    # A protected item constraint is a positive, resolvable
                    # part of this request. No arbitrary tail is discarded.
                    if name != "list.remove":
                        return refusal
                    candidates = self.db.rows("SELECT text FROM todos WHERE person_id=?", access.current().id)
                    if sum(clean(r["text"].casefold()) == subject(keep[2]) for r in candidates) != 1:
                        return refusal
                    target = keep[1]
                if named(target):
                    return None
            if name == "list.remove":
                m = form(r"i (?:don't|do not) need (?P<target>.+?) any ?more,?\s+(?P<op>delete it)")
                if m and named(m["target"]):
                    return None
            return refusal

        if name == "list.done":
            m = form(r"(?P<op>tick(?: off)?|mark|complete|finish|close)\s+(?P<target>.+?)(?:\s+(?:as )?done)?")
            if m and named(m["target"], partial=True):
                return None
            m = form(r"(?:the\s+)?(?P<target>.+?)\s+(?P<op>is (?:done|finished|complete))")
            if m and named(m["target"], partial=True):
                return None
            return refusal

        if name in ("ticket.move", "ticket.close"):
            synonyms = {
                "Backlog": ("to do", "backlog", "reopen"),
                "Done": ("done", "closed", "close", "finish", "complete"),
                "In progress": ("in progress", "inprogress"),
                "Review": ("review", "resolved"),
            }
            state = fields.get("State", "")
            allowed = {str(state).casefold(), *synonyms.get(state, ())}
            m = form(r"(?P<op>close|finish|complete|resolve|reopen)\s+(?P<target>.+)")
            if m and named(m["target"]) and (m["op"] in allowed or (m["op"] == "resolve" and state == "Done")):
                return None
            m = form(r"(?P<op>move|put|set|mark)\s+(?P<target>.+?)\s+(?:to|into|as)\s+(?P<value>.+)")
            if (
                m
                and clean(m["value"]) in allowed
                and (named(m["target"]) or step.get("already") and re.fullmatch(r"\d+ tickets?", m["target"]))
            ):
                return None
            # These records did not exist before the original objective.
            # Its explicit split may delegate selecting among newly made tickets.
            if (
                item["id"] in created
                and re.search(r"\b(?:move|put) some tasks? to\s*(?:in progress|inprogress|to do|backlog)\b", order)
                and state in ("In progress", "Backlog")
            ):
                return None
            return refusal

        if name == "ticket.change":
            m = form(r"(?P<op>assign|reassign|give)\s+(?P<target>.+?)\s+to\s+(?P<value>.+)")
            if m and named(m["target"]) and set(fields) == {"Owner"} and owner(m["value"], fields["Owner"]):
                return None
            m = form(r"(?P<op>set the due date of)\s+(?P<target>.+?)\s+to\s+(?P<value>.+)")
            if not m:
                m = form(r"(?P<op>make|set|change)\s+(?P<target>.+?)\s+(?P<marker>due)(?:\s+to)?\s+(?P<value>.+)")
            if m and named(m["target"]) and set(fields) == {"Due"} and due(m["value"], fields["Due"]):
                return None
            m = form(r"(?P<op>add a due date to)\s+(?P<target>.+?)(?:\s+and\s+(?P<marker>give it to)\s+(?P<value>.+))?")
            if (
                m
                and named(m["target"])
                and set(fields) <= {"Due", "Owner"}
                and "Due" in fields
                and (
                    ("Owner" not in fields and not m["marker"])
                    or ("Owner" in fields and m["marker"] and owner(m["value"], fields["Owner"]))
                )
            ):
                return None
            m = form(r"(?P<op>rename)\s+(?P<target>.+?)\s+to\s+(?P<value>.+)")
            if m and named(m["target"]) and set(fields) == {"Title"} and correct_value(m["value"], fields["Title"]):
                return None
            m = form(
                r"(?P<op>set|make|mark)\s+(?P<target>.+?)\s+(?:to\s+)?(?P<value>low|normal|high|urgent)(?: priority)?"
            )
            if (
                m
                and named(m["target"])
                and set(fields) == {"Priority"}
                and correct_value(m["value"], fields["Priority"])
            ):
                return None
            m = form(
                r"(?P<op>change|set|update)\s+(?P<target>.+?)\s+(?P<marker>owner|title|priority|points|type|description)\s+(?:to|as)\s+(?P<value>.+)"
            )
            if m and named(m["target"]) and set(fields) == {m["marker"].capitalize()}:
                value = (
                    step["request"][2]["description"]
                    if m["marker"] == "description"
                    else fields[m["marker"].capitalize()]
                )
                if owner(m["value"], value) if m["marker"] == "owner" else correct_value(m["value"], value):
                    return None
            return refusal

        if name == "ticket.comment":
            m = form(
                r"(?P<op>add a comment to|write a comment on|comment on)\s+(?P<target>.+?)(?::\s*|\s+that\s+)(?P<value>.+)"
            )
            if m and named(m["target"]) and correct_value(m["value"], step["request"][2]["text"]):
                return None
            return refusal
        if name == "ticket.wait":
            m = form(r"(?P<op>make|let)\s+(?P<target>.+?)\s+(?P<marker>waits? for)\s+(?P<value>.+)")
            if m and named(m["target"]):
                other = self.app.places.open("ticket", step["request"][2]["other"])
                if any(
                    correct_value(m["value"], n) and self._unique_name(other, n)
                    for n in (other["label"], other["title"])
                ):
                    return None
            return refusal
        if name == "ticket.plan":
            m = form(r"(?P<op>plan|schedule|put|move|add)\s+(?P<target>.+?)\s+(?:into|to|in)\s+(?P<value>.+)")
            if m and named(m["target"]) and fields.get("Sprint") and correct_value(m["value"], fields["Sprint"]):
                return None
            return refusal
        if name == "calendar.change":
            m = form(r"(?P<op>move|change|reschedule|shift|postpone)\s+(?P<target>.+?)\s+to\s+(?P<value>.+)")
            if m and named(m["target"]) and set(fields) == {"When"}:
                clock = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", m["value"])
                if clock:
                    hour, minute = int(clock[1]), int(clock[2] or 0)
                    if clock[3] and 1 <= hour <= 12:
                        hour = hour % 12 + 12 * int(clock[3] == "pm")
                    actual = datetime.datetime.fromtimestamp(
                        step["request"][2]["starts"], datetime.UTC
                    ) + datetime.timedelta(minutes=said.offset)
                    old = step["back"][2]
                    body = step["request"][2]
                    old_start = datetime.datetime.fromtimestamp(old["starts"], datetime.UTC) + datetime.timedelta(
                        minutes=said.offset
                    )
                    # Moving to a time alone preserves the day and duration.
                    old_end = old.get("ends", old["starts"])
                    if (
                        (hour, minute) == (actual.hour, actual.minute)
                        and actual.date() == old_start.date()
                        and body.get("ends", old_end) - body["starts"] == old_end - old["starts"]
                    ):
                        return None
            m = form(r"(?P<op>rename|change)\s+(?P<target>.+?)\s+to\s+(?P<value>.+)")
            if m and named(m["target"]) and set(fields) == {"Title"} and correct_value(m["value"], fields["Title"]):
                return None
            return refusal
        if name in ("list.change", "memory.change", "sprint.change"):
            m = form(r"(?P<op>rename|change|edit|update|set)\s+(?P<target>.+?)\s+to\s+(?P<value>.+)")
            if m:
                target = m["target"]
                if name == "sprint.change" and " in " in target:
                    target, project = target.rsplit(" in ", 1)
                    row = self.db.one(
                        "SELECT p.code,p.name FROM sprints s JOIN projects p ON p.id=s.project_id WHERE s.id=?",
                        item["id"],
                    )
                    if not row or project not in (row["code"].casefold(), row["name"].casefold()):
                        return refusal
                allowed = {"list.change": "Text", "memory.change": "Text", "sprint.change": "Name"}[name]
                if named(target) and set(fields) == {allowed} and correct_value(m["value"], fields[allowed]):
                    return None
            return refusal
        if name == "document.change":
            old = self.app.day.open(item["id"])["content"]["text"]
            new = step["request"][2]["content"]["text"]
            if fields:  # No unrequested title change alongside contents.
                return refusal
            m = form(r"(?P<op>change|replace)\s+(?P<before>.+?)\s+to\s+(?P<after>.+?)\s+in\s+(?P<target>.+)")
            if m and named(m["target"]):
                matches = list(re.finditer(re.escape(m["before"]), old, re.I))
                if len(matches) == 1:
                    p = matches[0]
                    if (
                        new.startswith(old[: p.start()])
                        and new.endswith(old[p.end() :])
                        and new[p.start() : len(new) - len(old[p.end() :]) if old[p.end() :] else len(new)].casefold()
                        == m["after"]
                    ):
                        return None
            m = form(r"(?P<op>change|edit)\s+(?P<target>.+?)\s+so that it ends with\s+(?P<value>.+)")
            if m and named(m["target"]) and new.startswith(old):
                if clean(new[len(old) :].lstrip(" ,\n").casefold()) == clean(m["value"]):
                    return None
            return refusal
        if name == "sheet.change" and said.conversation and not fields:
            # A uniquely identified row in this conversation's sheet, and
            # one explicit added row. Formula updates may accompany row insertion.
            m = form(
                r"(?P<op>change)\s+(?P<target>.+?)\s+to\s+(?P<value>\d+(?:\.\d+)?)\s+and\s+(?P<marker>add a row for)\s+(?P<label>.+?),\s*(?P<amount>\d+(?:\.\d+)?)"
            )
            here = self.db.rows(
                "SELECT id,content FROM made WHERE person_id=? AND conversation_id=? AND kind='sheet' AND shared=0",
                access.current().id,
                said.conversation,
            )
            if m and len(here) == 1 and here[0]["id"] == item["id"]:
                previous = json.loads(here[0]["content"])["sheets"]
                changed = step["request"][2]["content"]["sheets"]
                if len(previous) == len(changed) == 1:
                    old_rows, new_rows = previous[0]["rows"], changed[0]["rows"]
                    rows = [
                        i
                        for i, r in enumerate(old_rows)
                        if r and isinstance(r[0], str) and clean(r[0].casefold()) == subject(m["target"])
                    ]
                    if (
                        len(rows) == 1
                        and len(new_rows) == len(old_rows) + 1
                        and len(new_rows[-1]) == 2
                        and correct_value(subject(m["label"]), new_rows[-1][0])
                        and float(m["amount"]) == new_rows[-1][1]
                    ):
                        i = rows[0]
                        if (
                            len(new_rows[i]) == len(old_rows[i]) == 2
                            and new_rows[i][0] == old_rows[i][0]
                            and float(m["value"]) == new_rows[i][1]
                            and all(
                                a == b
                                or j == i
                                or (
                                    len(a) == len(b)
                                    and all(
                                        x == y
                                        or isinstance(x, str)
                                        and re.fullmatch(r"=SUM\([A-Z]+\d+:[A-Z]+\d+\)", x, re.I)
                                        and isinstance(y, str)
                                        and y.casefold() == (x[:-1] + ",B" + str(len(new_rows)) + ")").casefold()
                                        for x, y in zip(a, b)
                                    )
                                )
                                for j, (a, b) in enumerate(zip(old_rows, new_rows))
                            )
                        ):
                            return None
            return refusal
        return refusal

    def _why(
        self, name: str, ability: Ability | None, draft: Draft, said: Said | None, *, groups=None, batch=False
    ) -> str | None:
        """One decision for single and compound plans. None is direct permission."""
        from .ask import work_requested
        from .objectives import category, created_tickets, creates, kinds, mixed_states, step_action

        shown = [s for s in draft.steps if not s["quiet"]]
        if said is None or access.through_token():
            return ""
        if draft.conversation or batch:
            for step in shown:
                if not creates(step):
                    self._protected(step, said)
        if self.app.models.control.policy()["ask_all"]:
            return "Your organization wants a yes before each change."
        if self.app.day.settings()["ask"]:
            return "You want to be asked before each change."
        if draft.why:
            return draft.why
        groups = groups or [(name, ability, draft.steps)]
        if any(a.asks for _, a, _ in groups):
            return next(a.asks for _, a, _ in groups if a.asks)
        if name.endswith((".delete", ".remove")) and (
            len(shown) > 1 or re.search(r"\b(?:delete|remove|clear|trash|erase)\s+all\b", said.request, re.I)
        ):
            return f"Review the {len(shown)} items to be deleted."
        if said.attached and (draft.conversation or draft.objective or batch):
            return "This request has attached or pasted material. Review the proposed changes first."

        def creation(step):
            return creates(step) or step["request"][:2] in (["POST", "/api/made"], ["POST", "/api/memories"])

        existing = [s for s in shown if not creation(s)]
        if said.count + len(shown) > (BATCH_DIRECT_MAX if batch and not existing else AT_ONCE):
            return "These are many changes, so look at them first."
        authority = said.typed if said.typed is not None else said.request
        if batch and (
            not work_requested(authority) or said.strange or said.looked or draft.import_file or draft.undo != CAN
        ):
            return "Review all of these changes together. Nothing starts without your yes."
        # Only persisted, successful creations in this same objective can authorize a delegated split.
        created = set()
        if draft.objective and mixed_states(said.request):
            prior = [
                s
                for r in self.db.rows(
                    "SELECT steps FROM plans WHERE objective_id=? AND person_id=?", draft.objective, access.current().id
                )
                for s in json.loads(r["steps"])
            ]
            created = created_tickets(prior)
        if draft.conversation or batch:
            permitted = {(i["area"], i["action"]) for i in kinds(authority)}
            existing_steps = [
                (action, s) for action, _, steps in groups for s in steps if not creation(s) and not s["quiet"]
            ]
            if existing_steps:
                full = all(self._scope(action, s, said, created) is None for action, s in existing_steps)
                if not full:
                    parts = [p for p in self._clauses(said) if not self._plain_order(p.request)]
                    matches = [
                        [self._scope(action, s, p, created) is None for action, s in existing_steps] for p in parts
                    ]
                    if (
                        not matches
                        or not all(any(row) for row in matches)
                        or not all(any(row[i] for row in matches) for i in range(len(existing_steps)))
                    ):
                        return "Review the exact items: not every clause is a clear order for the proposed changes."
            for action, a, steps in groups:
                for step in steps:
                    # A newly created parent and its children have no existing target.
                    if creation(step):
                        affirmative = work_requested(authority) or bool(
                            re.match(
                                r"\s*(?:(?:please|can you|could you)\s+)*(?:put|remind|remember|write|book|draft|generate|save)\b",
                                authority,
                                re.I,
                            )
                        )
                        if not affirmative or not said.wants(a.says):
                            return "Review the proposed creation: it was not clearly requested."
                        area = category(step)
                        # A generic creation verb cannot authorize creating a
                        # different kind of record. The model only proposes it.
                        extra = {
                            "list.add": r"\b(?:list|to[ -]?do|remind)\b",
                            "calendar.add": r"\b(?:calendar|events?|meetings?|appointments?|calls?|reminders?|schedule|book)\b",
                            "document.make": r"\b(?:document|letter|report|file|word|pdf)\b",
                            "sheet.make": r"\b(?:table|sheet|spreadsheet|excel|csv)\b",
                            "memory.add": r"\bremember\b",
                            "ticket.create": r"\b(?:ticket|task|bug|story|epic)s?\b",
                        }
                        if (area, "create") not in permitted and not (
                            action in extra and re.search(extra[action], authority, re.I)
                        ):
                            return "Review the proposed creation: this kind of record was not clearly requested."
                        path = step["request"][1]
                        parent = (
                            re.fullmatch(r"/api/projects/([0-9a-f]{32})/(?:tasks|sprints)", path)
                            if isinstance(path, str)
                            else None
                        )
                        if parent:
                            project = self.app.places.open("project", parent[1])
                            record = self.db.one("SELECT name,code FROM projects WHERE id=?", parent[1])
                            if (
                                not any(
                                    self._mentions(said.request, record[k]) and self._unique_name(project, record[k])
                                    for k in ("name", "code")
                                )
                                and project["id"] != said.opened
                            ):
                                return "Which project should receive the new work? Review the proposed project first."
                        if batch and ((category(step), step_action(step)) not in permitted or not step["back"]):
                            return "Review all proposed creations first."
                        continue
                    # Existing-record scope was checked across the whole message above.
            if not said.request.strip():
                return "No direct instruction from the person. Review the proposed changes first."
        if said.resuming:
            permitted = {(i["area"], i["action"]) for i in kinds(said.request)}
            if not all(
                (category(s), step_action(s)) in permitted and (s["back"] or s.get("already")) for s in draft.steps
            ):
                return "This is outside the reversible work specified by the original request."
        if said.looked and any(
            not said.wants(a.says)
            or said.strange
            and not a.own
            and not all(
                said.names(s["item"]) or (s.get("item") or {}).get("id") in created for s in steps if not s["quiet"]
            )
            for _, a, steps in groups
        ):
            # Scope above already validates named existing records in live chat.
            if not (draft.conversation and existing and not any(creates(s) for s in shown)):
                return "The AI has read text that other people wrote, so look at this first."
        if (
            not (draft.conversation and existing)
            and any(n.endswith((".delete", ".remove")) and not said.wants(a.says) for n, a, _ in groups)
        ) or not all(said.knows(t) for t in draft.new):
            return "This did not come up in the chat, so look at it first."
        return None

    def now(self, kind: str, record) -> dict:
        """A check for a step: this item has to look then as it looks now."""
        return {"kind": kind, "id": record, **(self._version({"kind": kind, "id": record}) or {})}

    def _row(self, db, plan: str):
        row = db.execute("SELECT * FROM plans WHERE id=? AND person_id=?", (plan, access.current().id)).fetchone()
        if not row:
            raise NotFound(GONE)
        return row

    def _shape(self, row) -> dict:
        steps = [s for s in json.loads(row["steps"]) if not s.get("quiet") or s["state"] in ("failed", "conflict")]
        states = [s["state"] for s in steps]
        status = "expired" if row["status"] == "waiting" and row["expires"] < time.time() else row["status"]
        return {
            **{k: row[k] for k in ("id", "title", "label", "undo", "expires", "source", "conversation_id", "why")},
            "direct": bool(row["direct"]),
            "status": status,
            "total": len(steps),
            "done": states.count("done"),
            "failed": sum(s in ("failed", "conflict") for s in states),
            "finished": sum(bool(s) and s != "started" for s in states)
            if status == "running"
            else sum(s in ("undone", "kept") for s in states),
            "can_undo": status in ("done", "stopped") and any(s["state"] == "done" and s["back"] for s in steps),
            "undo_until": self._undo_until(row, status),
            "can_force": status == "undone" and any(s["state"] == "kept" and s.get("again") for s in steps),
            "changes": [
                {
                    **{k: s[k] for k in ("text", "item", "fields", "state", "note")},
                    "url": s["result"].get("url", ""),
                    "diff": s.get("diff", []),
                    **self._made(s),
                }
                for s in steps
            ],
        }

    @staticmethod
    def _made(step: dict) -> dict:
        """A document or a table that a step has made or changed, so that the card can lead to it and offer it as a file."""
        item = step["item"]["id"] if step["item"] else step["result"].get("id")
        return (
            {"made": {"id": item, "kind": step["shows"]}}
            if step.get("shows") and item and step["state"] == "done"
            else {}
        )

    def _undo_until(self, row, status: str) -> float:
        """The page offers to take a change back for a few minutes, and only while everything is still as the change left it."""
        until = (row["finished"] or 0) + SHORT
        if status not in ("done", "stopped") or until < time.time():
            return 0
        steps = json.loads(row["steps"])
        done = {
            json.dumps(self._watched(s) or n): s for n, s in enumerate(steps) if s["state"] == "done" and s["back"]
        }.values()  # the last step for each item
        return until if done and all(self._trouble(s, steps) is None for s in done) else 0

    def get(self, plan: str) -> dict:
        with self.db.read() as db:
            row = self._row(db, plan)
        return self._shape(row)

    def recent(self, words: str = "") -> list[dict]:
        """What the AI has changed for this person in the last month, newest first."""
        rows = self.db.rows(
            "SELECT * FROM plans WHERE person_id=? AND status IN ('done','stopped','undone','running','undoing') AND finished IS NOT NULL ORDER BY finished DESC LIMIT 200",
            access.current().id,
        )
        return [
            self._shape(r) | {"finished_at": r["finished"]}
            for r in rows
            if all(w in r["title"].lower() for w in words.lower().split()[:6])
        ]

    def waiting(self) -> list[dict]:
        """For the first page: what was prepared outside of a chat and waits for this person."""
        rows = self.db.rows(
            "SELECT * FROM plans WHERE person_id=? AND status='waiting' AND conversation_id IS NULL AND expires>? ORDER BY created LIMIT 10",
            access.current().id,
            time.time(),
        )
        return [self._shape(r) for r in rows]

    # -- the yes ----------------------------------------------------------------------------
    def _take(self, plan: str, now: tuple[str, ...], next_: str, event: str = "plan.agreed") -> dict:
        """Changes the state once, also when two servers or two clicks ask at the same moment."""
        with self.db.write() as db:
            self._row(db, plan)
            self.db.lock(db, "plans", plan)
            row = dict(self._row(db, plan))
            if row["status"] not in now:
                raise Conflict("This was answered already." if row["status"] != "waiting" else "This has not started.")
            if row["status"] == "waiting" and row["expires"] < time.time():
                raise Conflict("This waited too long. Ask again, so that you see what is true now.")
            if next_ == "running" and row.get("objective_id"):
                self._objective_guard(db, row)
            db.execute("UPDATE plans SET status=? WHERE id=?", (next_, plan))
            if next_ == "running":
                steps = json.loads(row["steps"])
                team = next((s["team"] for s in steps if s["team"]), "")
                visible = [s for s in steps if s["team"] == team] if team else steps
                log(
                    db, event, self._name(row, steps), f"{sum(not s.get('quiet') for s in visible)} changes", team, plan
                )
        return row

    def yes(self, plan: str) -> dict:
        if access.through_token():
            raise AppError("A yes is given in AstraForge itself, after someone has looked at the changes.")
        if self.app.models.control.stopped():
            raise AppError(STOPPED)
        self._start(plan, "plan.agreed")
        return self.get(plan)

    def _start(self, plan: str, event: str) -> None:
        row = self._take(plan, ("waiting",), "running", event)
        if row["slow"] or len(json.loads(row["steps"])) > AT_ONCE:
            self.app.jobs.add("plan", {"plan": plan}, once=f"plan:{plan}")
        else:
            self._run(plan)

    def no(self, plan: str) -> dict:
        self._take(plan, ("waiting",), "refused")
        return self.get(plan)

    def stop(self, plan: str) -> dict:
        """What is done stays done and can be undone."""
        with self.db.write() as db:
            self._row(db, plan)
            db.execute("UPDATE plans SET stop=1 WHERE id=? AND status='running'", (plan,))
        return self.get(plan)

    def undo(self, plan: str, all_: bool = False) -> dict:
        """Takes back what nobody has changed since. With `all_` also the rest, which only the person starts, after they have seen it."""
        if access.through_token():
            raise AppError("This is done in AstraForge itself.")
        row = self._take(plan, ("undone",) if all_ else ("done", "stopped"), "undoing")
        if len(json.loads(row["steps"])) > AT_ONCE:
            self.app.jobs.add("plan", {"plan": plan, "back": True, "all": all_}, once=f"undo:{plan}:{int(all_)}")
        else:
            self._run(plan, back=True, all_=all_)
        return self.get(plan)

    @staticmethod
    def _name(row, steps: list[dict]) -> str:
        """For the history, which says nothing about the list, the calendar and the documents of a person."""
        return row["title"] if any(s["team"] for s in steps) else "Their own things"

    # -- running ------------------------------------------------------------------------------
    def _version(self, check: dict) -> dict | None:
        """What an item looks like now, in the words of a check."""
        kind, record = check["kind"], check["id"]
        if kind == "draft":
            return coding.draft_mark(self.app, record)
        if kind == "issue":
            row = self.db.one(
                "SELECT i.state,(SELECT t.id FROM tasks t WHERE t.id=i.task_id) AS task FROM issues i WHERE i.id=?",
                record,
            )
            return row and {k: row[k] for k in ("state", "task") if k in check}
        if kind == "bin":
            return {"there": 1} if self.app.bin.has(record) else None
        return self.db.one(MARKS[kind], record)

    def _mark(self, watch: dict) -> dict | None:
        """What a change has left behind. A ticket counts its versions, and taking back a later change is one more, so here its content counts."""
        if watch["kind"] != "ticket":
            return self._version(watch)
        row = self.db.one(
            "SELECT title,description,owner,priority,points,due,type,parent_id,state,stage,fields,sprint_id FROM tasks WHERE id=?",
            watch["id"],
        )
        return row and {"content": hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()}

    def _watched(self, step: dict) -> dict | None:
        """The item that has to be untouched before a step is taken back."""
        if step["check"] and step["check"]["kind"] == "draft":
            return {"kind": "draft", "id": step["check"]["id"]}
        found = re.match(
            r"/api/(tasks|todos|events|memories|sprints|bin|comments|needs|projects|made)/([^/]+)",
            step["back"][1].replace("$id", step["result"].get("id") or "-"),
        )
        if not found:
            return None
        if found[1] == "tasks" and step["back"][1].endswith("/needs"):
            return None
        return {
            "kind": {
                "tasks": "ticket",
                "todos": "todo",
                "events": "event",
                "memories": "memory",
                "sprints": "sprint",
                "comments": "comment",
                "needs": "need",
                "projects": "project",
            }.get(found[1], found[1]),
            "id": found[2],
        }

    def _trouble(self, step: dict, steps: list[dict]) -> str | None:
        """Why a step is not simply taken back. None says that everything is as this plan left it."""
        mine = {
            s["result"].get("id") for s in steps if s is not step and s["state"] == "done"
        }  # what the plan itself has put below
        watch, made = self._watched(step), step["back"][1] == "/api/tasks/$id"
        if not watch:
            return None
        after = step["result"].get("after")
        now = self._mark(watch) if after or watch["kind"] != "ticket" else self._version(watch)
        if not after and watch["kind"] == "ticket" and "version" in step["result"]:  # from a version before this one
            after = {"version": step["result"]["version"]}
        if now is None:
            return "This is not in the bin any more." if watch["kind"] == "bin" else "This was removed already."
        if watch["kind"] == "project":
            others = (
                {r["id"] for r in self.db.rows("SELECT id FROM tasks WHERE project_id=?", watch["id"])}
                | {r["id"] for r in self.db.rows("SELECT id FROM sprints WHERE project_id=?", watch["id"])}
            ) - mine
            return "This project holds other tickets or sprints now, so it was left alone." if others else None
        if after is not None and now != after:
            return "This was changed since, so it was left alone."
        if made and (
            {r["id"] for r in self.db.rows("SELECT id FROM tasks WHERE parent_id=?", watch["id"])} - mine
            or self.db.one(
                "SELECT 1 AS ok FROM comments WHERE task_id=? UNION SELECT 1 FROM attachments WHERE task_id=?",
                watch["id"],
                watch["id"],
            )
        ):
            return "People have worked on this ticket since, so it was left alone."
        return None

    def _save(self, plan: str, steps: list[dict]) -> bool:
        """Keeps how far it is. The answer is whether someone wants to stop."""
        with self.db.write() as db:
            return bool(
                db.execute("UPDATE plans SET steps=? WHERE id=? RETURNING stop", (json.dumps(steps), plan)).fetchone()[
                    "stop"
                ]
            )

    @staticmethod
    def _fill(value, steps: list[dict]):
        """Puts in the ids of what earlier steps of this plan have made."""
        if isinstance(value, dict) and "$step" in value:
            made = steps[value["$step"]]["result"].get("id")
            if not made:
                raise Conflict("Something that this needs was not made.")
            return value["path"].replace("$id", made) if "path" in value else made
        return {k: Plans._fill(v, steps) for k, v in value.items()} if isinstance(value, dict) else value

    def _run(self, plan: str, back: bool = False, all_: bool = False) -> dict:
        """One change after the other. After a crash it goes on, and a change that may or may not have happened is not done twice."""
        with self.db.read() as db:
            row = dict(self._row(db, plan))
        if row["status"] != ("undoing" if back else "running"):
            return {}
        steps, own, stopped, mark = json.loads(row["steps"]), {}, False, {"via": f"Prepared by the AI, plan {plan[:8]}"}
        if not back and row.get("objective_id"):
            try:
                with self.db.write() as db:
                    self._objective_guard(db, row)
            except Conflict as exc:
                stopped = True
                for step in steps:
                    if step["state"] in ("", "started"):
                        step["state"], step["note"] = "failed", str(exc)[:300]
                self._save(plan, steps)
        with access.through(mark["via"]):
            for step in reversed(steps) if back else steps:
                if back:
                    if step["back"] and (
                        step["state"] == "done" or all_ and step["state"] == "kept" and step.get("again")
                    ):
                        self._back(step, plan, steps, all_)
                    continue
                if stopped or step["state"] not in ("", "started"):
                    continue
                if step["state"] == "started":
                    step["state"], step["note"] = (
                        "failed",
                        "AstraForge stopped at this moment. Check whether this was done.",
                    )
                    self._save(plan, steps)
                    continue
                stopped = self._save(plan, [({**s, "state": "started"} if s is step else s) for s in steps])
                if not stopped:
                    self._step(step, steps, own)
                    self._save(plan, steps)
        status = "undone" if back else "stopped" if stopped else "done"
        with self.db.write() as db:
            db.execute(
                "UPDATE plans SET status=?,steps=?,finished=? WHERE id=?",
                (status, json.dumps(steps), time.time(), plan),
            )
            seen = [s for s in steps if not s.get("quiet")]
            done, team = (
                sum(s["state"] in (("undone",) if back else ("done",)) for s in seen),
                next((s["team"] for s in steps if s["team"]), ""),
            )
            visible = [s for s in seen if s["team"] == team] if team else seen
            visible_done = sum(s["state"] in (("undone",) if back else ("done",)) for s in visible)
            log(
                db,
                "plan.undone" if back else "plan.finished",
                self._name(row, steps),
                f"{visible_done} of {len(visible)} {'taken back' if back else 'done'}",
                team,
                plan,
            )
            if (row["slow"] or len(steps) > AT_ONCE) and team:
                self.app.notices.say(
                    db,
                    team,
                    {row["person_id"]},
                    "ready",
                    f"{row['title']}: {done} of {len(seen)} {'taken back' if back else 'done'}",
                    f"chat/{row['conversation_id']}" if row["conversation_id"] else "home",
                )
        self.app.tell("plan.finished", plan=plan, status=status)
        return {"done": done}

    def _step(self, step: dict, steps: list[dict], own: dict) -> None:
        check, (method, path, body) = step["check"], step["request"]
        try:
            if any(steps[n]["state"] != "done" for n in step.get("needs", [])):
                raise Conflict("A prerequisite did not finish; this change was not attempted.")
            if check:
                key, now = (check["kind"], str(check["id"])), self._version(check)
                expected = own.get(key) or {k: v for k, v in check.items() if k not in ("kind", "id")}
                if now != expected:
                    step["state"], step["note"] = (
                        "conflict",
                        "Someone removed this in the meantime."
                        if now is None
                        else "This changed after you saw it, so it was left alone.",
                    )
                    return
                if "version" in body and "version" in expected:
                    body = {**body, "version": expected["version"]}
            if step.get("already"):
                item = self.app.places.open(step["item"]["kind"], step["item"]["id"])
                if not access.current().can("work.edit", item["team"]):
                    raise Forbidden("You no longer have permission to edit this ticket.")
                step["state"] = "done"
                return
            result = self.app.request(method, self._fill(path, steps), self._fill(body, steps))
            if isinstance(result, dict) and result.get("job"):
                result = self._job(result["job"])
            step["state"], step["result"] = (
                "done",
                {k: v for k, v in result.items() if k in ("id", "version", "url")} if isinstance(result, dict) else {},
            )
            if check and check["kind"] == "draft":
                step["result"] = {}
            elif check and (after := self._version(check)):  # the next step with the same item has to find this
                own[key] = after
            if step["back"] and (watch := self._watched(step)):
                step["result"]["after"] = self._mark(watch)
        except AppError as exc:
            step["state"], step["note"] = "failed", str(exc)[:300]

    def _job(self, job: str) -> dict:
        """Waits for work that another worker does, such as a scan."""
        for _ in range(3600):
            found = self.app.jobs.status(job)
            if found["status"] == "done":
                return found["result"] or {}
            if found["status"] == "dead":
                raise AppError(found["error"] or "It did not work.")
            time.sleep(0.5)
        raise AppError("This takes longer than half an hour. Look at it later.")

    def _back(self, step: dict, plan: str, steps: list[dict], all_: bool = False) -> None:
        method, path, body = step["back"]
        watch, step["again"] = self._watched(step), False
        try:
            trouble = self._trouble(step, steps)
            if trouble:
                now = self._version(watch)
                if now is None or watch["kind"] == "project" or not all_:
                    step["again"] = now is not None and watch["kind"] != "project"
                    raise Conflict(trouble)
            if watch and watch["kind"] == "ticket" and method != "POST":
                body = {**body, "version": self._version(watch)["version"]}
            self.app.request(method, path.replace("$id", step["result"].get("id") or ""), body)
            step["state"], step["note"] = "undone", ""
        except AppError as exc:
            step["state"], step["note"] = "kept", str(exc)[:300]
        self._save(plan, steps)

    def _clean(self) -> dict:
        """Plans keep old and new values, so they go after a month. The history keeps what was changed."""
        with self.db.write() as db:
            return {
                "removed": db.execute(
                    "DELETE FROM plans WHERE created<? AND status NOT IN ('running','undoing')",
                    (time.time() - 30 * 86400,),
                ).rowcount
            }
