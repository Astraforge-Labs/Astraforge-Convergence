# SPDX-License-Identifier: AGPL-3.0-only
"""What the AI may prepare, and the yes that starts it.

The model names an ability and what it should do. This file turns that into a plan: exact requests to AstraForge, with the
items, the old and the new values, and the version of each item. Nothing happens before the person says yes. Then every
item is read again. One that changed in the meantime is left alone. Each request runs through the same door as a click, with
the rights that the person has at that moment, so the AI can never do more than the person.
"""
from __future__ import annotations

import datetime
import json
import re
import time
from typing import Callable, NamedTuple

from . import access, board, coding, outside
from .db import new_id
from .errors import AppError, Conflict, Missing, NotFound
from .history import log

LIFE, MOST, AT_ONCE = 900, 500, 20  # how long a yes is possible, changes in one plan, and how many run while the person waits
GONE = "That plan does not exist any more."
CAN, SOME, NEVER = "You can undo this. Items that someone has changed since are left alone.", "You can undo this. People who were told have already read the message.", "This cannot be undone."
FIELDS = {"title": "Title", "description": "Description", "owner": "Owner", "priority": "Priority", "points": "Points", "due": "Due", "type": "Type", "parent_id": "Parent"}
PRIORITY = {"low": 1, "normal": 2, "high": 3, "urgent": 4}


class Ability(NamedTuple):
    title: str
    right: str
    form: str  # what the model is told
    prepare: Callable  # (Draft, data) fills the draft
    undo: str = CAN


class Draft:
    """A plan while it is being made. `ask` resolves what the model names, and only to items that this person may see."""

    def __init__(self, app, known: dict[int, list]):
        self.app, self.known, self.steps, self.title, self.label, self.slow, self.undo = app, known, [], "", "", False, ""

    def add(self, text: str, method: str, path: str, body: dict, item: list | None = None, fields: list | None = None, check: dict | None = None, back: list | None = None, team: str = "", quiet: bool = False) -> int:
        """`check` names the item whose version must not have changed. `back` is the request that takes the change back."""
        if len(self.steps) >= MOST:
            raise AppError(f"This is more than {MOST} changes. Ask for a smaller part.")
        shown = None
        if item:
            found = self.app.places.open(*item)
            shown, team = {"kind": found["kind"], "id": found["id"], "label": found["label"], "title": found["title"]}, team or found["team"]
        self.steps.append({"text": text[:300], "item": shown, "fields": fields or [], "request": [method, path, body], "check": check, "back": back, "team": team, "state": "", "note": "", "result": {}, "quiet": quiet})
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
        if re.fullmatch(kind + r":[0-9a-f]{32}", str(value).strip()):  # from another assistant, which gets ids and no numbers
            return self.app.places.open(kind, str(value).strip()[-32:])["id"]
        raise AppError(f"Look up the {kind} first and use its number, such as [7].")

    def many(self, data: dict, kind: str) -> list[str]:
        """From `items`, a list of numbers or keys, or from `where`, the same filters as in a look."""
        if "where" in data:
            if not isinstance(data["where"], dict) or not any(data["where"].values()):
                raise AppError("where holds at least one filter, such as {\"under\": \"PAY-3\"}.")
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

    def project(self, value) -> dict:
        return self.app.projects.get(self.app.focus.project({"project": value}, self.known))

    def ticket(self, record: str) -> dict:
        row = self.app.db.one("SELECT t.*,p.team_id,p.code,p.design FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?", record)
        if not row or not access.current().can("work.read", row["team_id"]):
            raise NotFound("That ticket does not exist any more.")
        if not access.current().can("work.edit", row["team_id"]):
            raise AppError(f"This person may not change {row['code']}-{row['number']}.")
        return row

    def owner(self, name, team: str) -> str:
        """A person who can see the ticket. In the personal edition any name is fine."""
        name = " ".join(str(name or "").split())[:80]
        if not name:
            return name
        people = [p["name"] for p in self.app.people.who_can("work.read", team)]
        found = [p for p in people if p.lower() == name.lower()] or [p for p in people if name.lower() in p.lower().split() or p.lower().startswith(name.lower())]
        if not found and not self.app.db.shared:
            return name
        if len(set(found)) != 1:
            raise AppError(f"{'Several people are' if found else 'Nobody who can see this is'} called {name}. There are: {', '.join(people[:40])}.")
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
    team = access.team_for_new("work.manage", None) if access.current().teams("work.manage") - {access.EVERYWHERE} or not d.app.db.shared else ""
    if not team:
        raise AppError("Choose a team at the top of the window first.")
    d.title = d.label = f"Create the project {name}"
    made = d.add(name, "POST", "/api/projects", {"name": name, "code": str(q.get("code") or "").upper()[:10], "team": team if d.app.db.shared else None}, fields=[["Name", None, name]], back=["DELETE", "/api/projects/$id", {}], team=team)
    if q.get("tickets"):
        design = board.read(None)
        _tree(d, q["tickets"], {"id": None, "design": design, "team_id": team, "made": made}, None, 0)
        d.title = f"Create the project {name} with {plural(len(d.steps) - 1, 'ticket')}"


def _tree(d: Draft, tickets, project: dict, parent, depth: int) -> None:
    """Tickets with tickets below them. `parent` is an id, or the place in the plan of one that does not exist yet."""
    if not isinstance(tickets, list) or not tickets or depth > 3:
        raise AppError("tickets is a list of at most four levels.")
    for t in tickets:
        if not isinstance(t, dict) or not str(t.get("title") or "").strip():
            raise AppError("Each ticket needs a title.")
        design, below = project["design"], t.get("tickets")
        kind = str(t.get("type") or "").lower() or (("epic" if depth == 0 and parent is None else "feature" if "feature" in design["types"] else "story") if below else "task" if "task" in design["types"] else design["types"][-1])
        if kind not in board.TYPES:
            raise AppError(f"A type is one of: {', '.join(board.TYPES)}.")
        if kind not in design["types"]:
            _allow(d, project, kind)
        due, owner = day(t.get("due")), d.owner(t.get("owner"), project["team_id"])
        body = {"title": str(t["title"]).strip()[:240], "description": str(t.get("description") or "")[:20000], "owner": owner, "priority": _priority(t.get("priority") or 2), "points": t.get("points") or 0, "due": due, "type": kind, "sprint_id": t.get("sprint_id")}
        if parent is not None:
            body["parent_id"] = parent if isinstance(parent, str) else {"$step": parent}
        shown = [[n, None, v] for n, v in (("Type", kind.capitalize()), ("Owner", owner), ("Due", due), ("Priority", t.get("priority")), ("Points", body["points"]), ("Below", d.steps[parent]["text"] if isinstance(parent, int) else "")) if v]
        path = f"/api/projects/{project['id']}/tasks" if project["id"] else {"$step": project["made"], "path": "/api/projects/$id/tasks"}
        made = d.add(body["title"], "POST", path, body, fields=shown, back=["DELETE", "/api/tasks/$id", {}], team=project["team_id"])
        if below:
            _tree(d, below, project, made, depth + 1)


def _allow(d: Draft, project: dict, kind: str) -> None:
    """Turns on a type of item that the board does not use yet, as an own line of the plan."""
    if not access.current().can("work.manage", project["team_id"]):
        raise AppError(f"This board does not use {kind}. It uses: {', '.join(project['design']['types'])}.")
    old = project["design"]
    project["design"] = {**old, "types": [t for t in board.TYPES if t in {*old["types"], kind}], "version": old["version"] + 1}
    path = f"/api/projects/{project['id']}/design" if project["id"] else {"$step": project["made"], "path": "/api/projects/$id/design"}
    d.add(f"Turn on the type {kind.capitalize()} for this board", "PUT", path, {"version": old["version"], "types": project["design"]["types"]}, team=project["team_id"])


def _new_tickets(d: Draft, q: dict) -> None:
    project, tickets = d.project(q.get("project")), q.get("tickets") or [{k: v for k, v in q.items() if k in ("title", "description", "owner", "priority", "points", "due", "type", "tickets")}]
    if not access.current().can("work.edit", project["team_id"]):
        raise AppError("This person may not add tickets there.")
    if q.get("sprint"):
        sprint = _sprint(project, q["sprint"])
        tickets = [{**t, "sprint_id": sprint["id"]} for t in tickets if isinstance(t, dict)]
    _tree(d, tickets, {**project, "made": None}, d.one(q["under"], "ticket") if q.get("under") else None, 0 if not q.get("under") else 1)
    made = sum(s["request"][0] == "POST" for s in d.steps)
    d.title = d.label = f"Create {plural(made, 'ticket')} in {project['name']}"
    d.label = f"Create {plural(made, 'ticket')}"


def _sprint(project: dict, name) -> dict:
    words = str(name or "").strip().lower()
    open_ = [s for s in project["sprints"] if s["state"] != "closed"]
    found = [s for s in open_ if s["name"].lower() == words] or ([s for s in open_ if s["state"] == "active"] if words in ("running", "current", "active") else [s for s in open_ if s["state"] == "planned"][:1] if words == "next" else [])
    if len(found) != 1:
        raise AppError("Name an open sprint of this project. There are: " + (", ".join(s["name"] for s in open_) or "none") + ".")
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
                new[name] = d.owner(value, t["team_id"]) if name == "owner" else day(value) if name == "due" else _priority(value) if name == "priority" else value
        old = _body(t)
        shown = [[FIELDS[k], _show(d, k, old[k]), _show(d, k, new[k])] for k in new if new[k] != old[k]]
        if shown:
            d.add(t["title"], "PUT", f"/api/tasks/{t['id']}", {**new, "version": t["version"]}, ["ticket", t["id"]], shown, {"kind": "ticket", "id": t["id"], "version": t["version"]}, ["PUT", f"/api/tasks/{t['id']}", old])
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
        target = next((s for s in design["states"] if s["name"].lower() == wanted), None) or next((s for s in design["states"] if s["category"] == {"to do": 0, "in progress": 1, "review": 2, "resolved": 2, "done": 3, "closed": 3}.get(wanted)), None)
        if not target:
            raise AppError("Name a state of this board: " + ", ".join(s["name"] for s in design["states"]) + ".")
        if target["id"] == now["id"]:
            skipped += 1
            continue
        names.add(target["name"])
        blocked = [n for n in d.app.planning.around(t["id"])["needs"] if n["stage"] is not None and n["stage"] < 3] if target["category"] == 3 else []
        at = d.add(t["title"], "POST", f"/api/tasks/{t['id']}/move", {"state": target["id"], "version": t["version"]}, ["ticket", t["id"]], [["State", now["name"], target["name"]]], {"kind": "ticket", "id": t["id"], "version": t["version"]}, ["POST", f"/api/tasks/{t['id']}/move", {"state": now["id"]}])
        if blocked:
            d.steps[at]["note"] = f"It still waits for {plural(len(blocked), 'other ticket')}."
    if not d.steps:
        raise AppError("These tickets are there already.")
    where = names.pop() if len(names) == 1 else "their new state"
    d.title = f"Move {plural(len(d.steps), 'ticket')} to {where}" + (f" ({skipped} {'is' if skipped == 1 else 'are'} there already)" if skipped else "")
    d.label = f"Move {plural(len(d.steps), 'ticket')}"


def _comment(d: Draft, q: dict) -> None:
    text = str(q.get("text") or "").strip()[:20000]
    if not text:
        raise AppError("A comment needs a text.")
    for t in [d.ticket(i) for i in d.many(q, "ticket")]:
        d.add(t["title"], "POST", f"/api/tasks/{t['id']}/comments", {"text": text}, ["ticket", t["id"]], [["Comment", None, text]], back=["DELETE", "/api/comments/$id", {}])
    d.title = d.label = f"Write {plural(len(d.steps), 'comment')}"


def _wait(d: Draft, q: dict) -> None:
    other = d.app.places.open("ticket", d.one(q.get("for"), "ticket"))
    for t in [d.ticket(i) for i in d.many(q, "ticket")]:
        d.add(t["title"], "POST", f"/api/tasks/{t['id']}/needs", {"other": other["id"]}, ["ticket", t["id"]], [["Waits for", None, f"{other['label']} {other['title']}"]], back=["DELETE", "/api/needs/$id", {}])
    d.title = d.label = f"Let {plural(len(d.steps), 'ticket')} wait for {other['label']}"


def _plan(d: Draft, q: dict) -> None:
    for t in [d.ticket(i) for i in d.many(q, "ticket")]:
        project = d.app.projects.get(t["project_id"])
        names = {s["id"]: s["name"] for s in project["sprints"]}
        target = None if str(q.get("sprint") or "").lower() in ("", "backlog", "none") else _sprint(project, q["sprint"])
        if (target and target["id"]) == t["sprint_id"]:
            continue
        d.add(t["title"], "POST", f"/api/tasks/{t['id']}/plan", {"sprint": target and target["id"], "version": t["version"]}, ["ticket", t["id"]], [["Sprint", names.get(t["sprint_id"], "Backlog"), target["name"] if target else "Backlog"]], {"kind": "ticket", "id": t["id"], "version": t["version"]}, ["POST", f"/api/tasks/{t['id']}/plan", {"sprint": t["sprint_id"]}])
    if not d.steps:
        raise AppError("These tickets are there already.")
    d.title = d.label = f"Plan {plural(len(d.steps), 'ticket')}"


def _new_sprint(d: Draft, q: dict) -> None:
    project = d.project(q.get("project"))
    if not access.current().can("work.manage", project["team_id"]):
        raise AppError("This person may not plan sprints there.")
    body = {"name": str(q.get("name") or "").strip()[:80], "goal": str(q.get("goal") or "")[:1000], "starts": day(q.get("starts")), "ends": day(q.get("ends"))}
    if not body["name"]:
        raise AppError("A sprint needs a name.")
    d.add(body["name"], "POST", f"/api/projects/{project['id']}/sprints", body, ["project", project["id"]], [[n, None, v] for n, v in (("Starts", body["starts"]), ("Ends", body["ends"]), ("Goal", body["goal"])) if v], back=["DELETE", "/api/sprints/$id", {}])
    d.title = d.label = f"Create the sprint {body['name']}"


def _run_sprint(d: Draft, q: dict) -> None:
    project, start = d.project(q.get("project")), q.get("action") != "close"
    if not access.current().can("work.manage", project["team_id"]):
        raise AppError("This person may not run sprints there.")
    sprint = _sprint(project, q.get("sprint") or ("next" if start else "running"))
    if (sprint["state"] == "planned") != start:
        raise AppError("This sprint is running already." if start else "This sprint is not running.")
    left = sum(t["sprint_id"] == sprint["id"] and t["stage"] < 3 for t in project["tasks"])
    d.title = d.label = f"{'Start' if start else 'Close'} the sprint {sprint['name']}"
    d.add(sprint["name"], "POST", f"/api/sprints/{sprint['id']}/{'start' if start else 'close'}", {}, ["project", project["id"]], [["Open tickets", None, f"{left}{'' if start else ', they go back to the backlog'}"]])


# -- security and release ---------------------------------------------------------------------
def _give(d: Draft, q: dict) -> None:
    """Issues become tickets of their owners."""
    today, due = datetime.date.today().isoformat(), day(q.get("due"))
    for i in d.many({**q, **({"where": {**q["where"], "state": "open"}} if isinstance(q.get("where"), dict) else {})}, "issue"):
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
            fits = [p["id"] for p in projects if app_id and d.app.db.one("SELECT application_id FROM projects WHERE id=?", p["id"])["application_id"] == app_id] or [p["id"] for p in projects if len(projects) == 1]
            if len(fits) != 1:
                raise AppError("Name the project for the tickets. There are: " + (", ".join(p["name"] for p in projects) or "none") + ".")
            project = d.app.projects.get(fits[0])
        owner = d.owner(q.get("owner") or issue["owner"], team) if q.get("owner") or issue["owner"] else ""
        until = due or max(issue["due"], today)
        d.add(f"Fix: {issue['title']}", "POST", f"/api/issues/{i}/task", {"project": project["id"], "owner": owner, "due": until}, ["issue", i], [["Owner", None, owner or "Nobody yet"], ["Due", None, until], ["Project", None, project["name"]]], {"kind": "issue", "id": i, "task": None}, ["DELETE", "/api/tasks/$id", {}])
    if not d.steps:
        raise AppError("These issues have tickets already.")
    d.title = d.label = f"Create {plural(len(d.steps), 'ticket')}"


def _exception(d: Draft, q: dict) -> None:
    until, reason = day(q.get("until")), str(q.get("reason") or "").strip()[:4000]
    if not until or not reason:
        raise AppError("An exception needs a reason and the day on which it ends.")
    for i in d.many(q, "issue"):
        found = d.app.issues.get(i)
        d.add(found["title"], "POST", f"/api/issues/{i}/exceptions", {"reason": reason, "until": until}, ["issue", i], [["Until", None, until], ["Reason", None, reason]], {"kind": "issue", "id": i, "state": "open"})
    d.title = d.label = f"Ask for {plural(len(d.steps), 'exception')}"


def _scan(d: Draft, q: dict) -> None:
    code = [c for c in d.app.connectors.list() if c["connector"] in ("github", "gitlab", "azure-devops") and access.current().can("scan.run", c["team"])]
    named = str(q.get("connection") or "").lower()
    code = [c for c in code if not named or named in c["name"].lower()]
    if len(code) != 1:
        raise AppError("Name the code connection: " + (", ".join(c["name"] for c in code) or "none is connected") + ".")
    repo, branch = str(q.get("repository") or "").strip()[:200], str(q.get("branch") or "main").strip()[:200]
    if not re.fullmatch(r"[\w.-]+(/[\w.-]+)+", repo):
        raise AppError("Name the repository like owner/name.")
    d.add(f"Scan {repo}, {branch}", "POST", "/api/scans", {"connection": code[0]["id"], "repo": repo, "branch": branch}, fields=[["Connection", None, code[0]["name"]]], team=code[0]["team"])
    d.title, d.label, d.slow = f"Scan {repo}, branch {branch}", "Scan", True


def _release(d: Draft, q: dict) -> None:
    where, repo = str(q.get("environment") or "").strip().lower(), str(q.get("repository") or "").strip().lower()
    places = [p for p in d.app.releases.overview()["environments"] if p["name"].lower() == where and repo in p["repo"].lower()]
    if len(places) != 1:
        raise AppError("Name the environment, and the repository when several have one with that name. There are: " + ", ".join(f"{p['name']} of {p['repo']}" for p in d.app.releases.overview()["environments"][:30]) + ".")
    place, version, wanted = places[0], str(q.get("version") or "").strip()[:80], str(q.get("commit") or "").strip().lower()
    if not version:
        raise AppError("A release needs a version.")
    known = [r["commit_id"] for r in d.app.db.rows("SELECT commit_id,created FROM scans WHERE team_id=? AND lower(repo)=lower(?) AND commit_id<>'' UNION SELECT commit_id,created FROM test_runs WHERE team_id=? AND lower(repo)=lower(?) UNION SELECT commit_id,created FROM releases WHERE team_id=? AND lower(repo)=lower(?) ORDER BY created DESC LIMIT 500", *(place["team"], place["repo"]) * 3)]
    fits = list(dict.fromkeys(c for c in known if c.startswith(wanted))) if wanted else []
    if wanted and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", wanted):
        fits = [wanted]
    if len(fits) != 1:
        raise AppError("Name the commit. AstraForge knows: " + (", ".join(c[:10] for c in dict.fromkeys(known[:5])) or "none of this repository yet") + ".")
    if not access.current().can("work.edit", place["team"]):
        raise AppError("This person may not ask for a release there.")
    d.add(f"{version} to {place['name']}", "POST", "/api/releases", {"environment": place["id"], "version": version, "commit": fits[0]}, fields=[["Repository", None, place["repo"]], ["Commit", None, fits[0]], ["Approvals needed", None, place["approvals"]]], team=place["team"])
    d.title, d.label = f"Ask for the release {version} to {place['name']}", "Ask for the release"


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
            raise Missing("Each task needs a text.", "What should I put on your list? You can add a day, such as “Send the report by Friday”.")
        d.add(text, "POST", "/api/todos", {"text": text, "due": due}, fields=[["Until", None, due]] if due else [], back=["DELETE", "/api/todos/$id", {}])
    d.title = f"Add {plural(len(d.steps), 'task')} to your own list"
    d.label = "Add to my list"


def _remember(d: Draft, q: dict) -> None:
    text = " ".join(str(q.get("text") or "").split())[:300]
    if not text:
        raise Missing("Say what to remember.", "What should I remember about you?")
    d.add(text, "POST", "/api/memories", {"text": text}, back=["DELETE", "/api/memories/$id", {}])
    d.title, d.label = "Remember this about you", "Remember it"


def _event(d: Draft, q: dict) -> None:
    title, begin, end = _text(q, "title", "name", "text", "summary")[:200], _text(q, "starts", "start", "when"), _text(q, "ends", "end")
    if not title or not begin:
        lacks = " and ".join(w for w, there in (("a title", title), ("starts, like 2027-01-19T14:00", begin)) if not there)
        raise Missing(f"An event needs {lacks}.", "What should I put into your calendar, and when does it start? For example: “Dentist, tomorrow at 10:00”." if not title else f"When does “{title}” start? For example: “tomorrow at 10:00”.")
    try:
        first = datetime.datetime.fromisoformat(begin).replace(tzinfo=datetime.timezone.utc)
        last = datetime.datetime.fromisoformat(end).replace(tzinfo=datetime.timezone.utc) if end else first + datetime.timedelta(minutes=30)
    except ValueError:
        raise AppError(f"starts and ends are written like 2027-01-19T14:00, not like {begin[:40]}.") from None
    if len(begin) <= 10:
        raise Missing("The time of day is missing.", f"At what time does “{title}” start?")
    starts, ends = (t.timestamp() - d.offset * 60 for t in (first, last))
    people = [str(p)[:100] for p in q.get("people") or []][:50] if isinstance(q.get("people") or [], list) else []
    d.add(title, "POST", "/api/events", {"title": title, "starts": starts, "ends": ends, "people": people, "place": str(q.get("place") or "")[:300]}, fields=[["When", None, f"{first:%A, %Y-%m-%d, %H:%M} to {last:{'%H:%M' if last.date() == first.date() else '%Y-%m-%d, %H:%M'}}"], *([["With", None, ", ".join(people)]] if people else [])], back=["DELETE", "/api/events/$id", {}])
    d.title, d.label = f"Put “{title}” into your calendar", "Add it"


ABILITIES = {
    "service.change": Ability("Change something in a connected tool", "connection.change", "connection (its name), change (as listed by the look services), params. Only when the person wants it in that tool", outside.change, "AstraForge cannot take this back in the other tool. It can send a correction."),
    "project.create": Ability("Create a project", "work.manage", 'name, code (short name such as PAY), tickets (as in ticket.create)', _new_project),
    "ticket.create": Ability("Create tickets", "work.edit", 'project, under (number or key of the parent), sprint (its name, "running" or "next"), tickets: a list of {"title", "description", "owner", "due", "priority", "points", "type" (epic, feature, story, task, bug), "tickets": the ones below it}', _new_tickets),
    "ticket.change": Ability("Change tickets", "work.edit", 'items or where, set: {"owner", "due", "priority", "points", "title", "description", "type", "parent"}', _change),
    "ticket.move": Ability("Move tickets", "work.edit", 'items or where, to (the name of a state, such as "In progress" or "Done")', _move),
    "ticket.close": Ability("Close tickets", "work.edit", 'items or where. For all tickets of an epic: "where": {"under": "PAY-3"}', lambda d, q: _move(d, q, "done")),
    "ticket.comment": Ability("Comment on tickets", "work.edit", "items or where, text. @Name tells a person", _comment, SOME),
    "ticket.wait": Ability("Link tickets that wait", "work.edit", "items or where, for (the ticket that has to be finished first)", _wait),
    "ticket.plan": Ability("Plan tickets into a sprint", "work.edit", 'items or where, sprint (its name, "running", "next" or "backlog")', _plan),
    "sprint.create": Ability("Create a sprint", "work.manage", "project, name, starts, ends, goal", _new_sprint),
    "sprint.run": Ability("Start or close a sprint", "work.manage", 'project, sprint, action ("start" or "close")', _run_sprint, NEVER),
    "issue.give": Ability("Give security issues to their owners as tickets", "work.edit", "items or where (filters of issues), due, owner and project only when someone names them", _give),
    "issue.exception": Ability("Ask for an exception for an issue", "work.edit", "items, reason, until. Someone else decides", _exception, NEVER),
    "code.change": Ability("Change code", "code.edit", 'repository, branch, files: a list of {"path", "edits": a list of {"find": text that is in the file exactly once, "replace"}}. Look at each file first. For a new file, find is empty. It becomes a draft of the person', coding.change, "You can undo this. A file that you have changed since is left alone."),
    "code.publish": Ability("Open a pull request", "code.publish", "repository, branch, title (starts with the key of the ticket, such as PAY-12), text. It holds all drafts of the person for this branch", coding.publish, "Close the pull request in your code tool to take it back."),
    "scan.run": Ability("Scan a branch", "scan.run", "repository, branch, connection", _scan, NEVER),
    "release.ask": Ability("Ask for a release", "work.edit", "environment, version, commit (at least 7 characters), repository. A person approves and starts it", _release, "You can stop the request in Releases."),
    "list.add": Ability("Add to the own list", "app.use", 'tasks: a list of {"text", "due"}. Only for the person who asks', _todo),
    "calendar.add": Ability("Add to the own calendar", "app.use", "title, starts and ends (2027-01-19T14:00 in the time of the person), people, place. Nobody is invited", _event),
    "memory.add": Ability("Remember something about the person", "app.use", "text. Only when the person asks for it", _remember),
}


# what models call these when they do not remember the name
ALSO = {**dict.fromkeys(("todo.add", "task.add", "tasks.add", "list.create", "todo.create", "my_list.add"), "list.add"),
        **dict.fromkeys(("event.add", "event.create", "calendar.create", "calendar.event", "calendar.reminder", "reminder.add", "reminder.create", "my_calendar.add"), "calendar.add"),
        **dict.fromkeys(("ticket.add", "ticket.new", "tickets.create"), "ticket.create"), "project.add": "project.create", "memory.save": "memory.add"}


class Plans:
    def __init__(self, app):
        self.app, self.db, self.abilities = app, app.db, dict(ABILITIES)  # a module may add its own ability in `start`
        app.jobs.handlers["plan"] = lambda payload, job: self._run(payload["plan"], bool(payload.get("back")))
        app.jobs.every("plans.clean", 86400, lambda payload, job: self._clean())

    # -- making ---------------------------------------------------------------------------
    def prepare(self, data: dict, known: dict | None = None, offset: int = 0, conversation: str | None = None, life: int = LIFE, source: str = "") -> dict:
        name = str(data.get("do")).strip()
        ability = self.abilities.get(name) or self.abilities.get(ALSO.get(name.lower().replace(" ", "_"), ""))
        if not ability or not access.current().can(ability.right):
            raise NotFound("That is not possible here, or this person may not do it. AstraForge has these: " + ", ".join(n for n, a in self.abilities.items() if access.current().can(a.right)) + ".")
        draft = Draft(self.app, known or {})
        draft.offset, draft.undo = offset, ability.undo
        ability.prepare(draft, data)
        plan, now = new_id(), time.time()
        with self.db.write() as db:
            db.execute("INSERT INTO plans(id,person_id,conversation_id,title,label,undo,steps,status,slow,source,created,expires) VALUES(?,?,?,?,?,?,?,'waiting',?,?,?,?)",
                       (plan, access.current().id, conversation, draft.title[:300], draft.label[:80], draft.undo, json.dumps(draft.steps), int(draft.slow), source[:100], now, now + life))
        return self.get(plan)

    def _row(self, db, plan: str):
        row = db.execute("SELECT * FROM plans WHERE id=? AND person_id=?", (plan, access.current().id)).fetchone()
        if not row:
            raise NotFound(GONE)
        return row

    @staticmethod
    def _shape(row) -> dict:
        steps = [s for s in json.loads(row["steps"]) if not s.get("quiet") or s["state"] in ("failed", "conflict")]
        states = [s["state"] for s in steps]
        status = "expired" if row["status"] == "waiting" and row["expires"] < time.time() else row["status"]
        return {**{k: row[k] for k in ("id", "title", "label", "undo", "expires", "source", "conversation_id")}, "status": status, "total": len(steps), "done": states.count("done"), "failed": sum(s in ("failed", "conflict") for s in states),
                "finished": sum(bool(s) and s != "started" for s in states) if status == "running" else sum(s in ("undone", "kept") for s in states),
                "can_undo": status in ("done", "stopped") and any(s["state"] == "done" and s["back"] for s in steps), "changes": [{**{k: s[k] for k in ("text", "item", "fields", "state", "note")}, "url": s["result"].get("url", ""), "diff": s.get("diff", [])} for s in steps]}

    def get(self, plan: str) -> dict:
        with self.db.read() as db:
            return self._shape(self._row(db, plan))

    def waiting(self) -> list[dict]:
        """For the first page: what was prepared outside of a chat and waits for this person."""
        rows = self.db.rows("SELECT * FROM plans WHERE person_id=? AND status='waiting' AND conversation_id IS NULL AND expires>? ORDER BY created LIMIT 10", access.current().id, time.time())
        return [self._shape(r) for r in rows]

    # -- the yes ----------------------------------------------------------------------------
    def _take(self, plan: str, now: tuple[str, ...], next_: str) -> dict:
        """Changes the state once, also when two servers or two clicks ask at the same moment."""
        with self.db.write() as db:
            self._row(db, plan)
            self.db.lock(db, "plans", plan)
            row = dict(self._row(db, plan))
            if row["status"] not in now:
                raise Conflict("This was answered already." if row["status"] != "waiting" else "This has not started.")
            if row["status"] == "waiting" and row["expires"] < time.time():
                raise Conflict("This waited too long. Ask again, so that you see what is true now.")
            db.execute("UPDATE plans SET status=? WHERE id=?", (next_, plan))
            if next_ == "running":
                log(db, "plan.agreed", row["title"], f"{sum(not s.get('quiet') for s in json.loads(row['steps']))} changes", next((s["team"] for s in json.loads(row["steps"]) if s["team"]), ""), plan)
        return row

    def yes(self, plan: str) -> dict:
        if access.through_token():
            raise AppError("A yes is given in AstraForge itself, after someone has looked at the changes.")
        row = self._take(plan, ("waiting",), "running")
        if row["slow"] or len(json.loads(row["steps"])) > AT_ONCE:
            self.app.jobs.add("plan", {"plan": plan}, once=f"plan:{plan}")
        else:
            self._run(plan)
        return self.get(plan)

    def no(self, plan: str) -> dict:
        self._take(plan, ("waiting",), "refused")
        return self.get(plan)

    def stop(self, plan: str) -> dict:
        """What is done stays done and can be undone."""
        with self.db.write() as db:
            self._row(db, plan)
            db.execute("UPDATE plans SET stop=1 WHERE id=? AND status='running'", (plan,))
        return self.get(plan)

    def undo(self, plan: str) -> dict:
        if access.through_token():
            raise AppError("This is done in AstraForge itself.")
        row = self._take(plan, ("done", "stopped"), "undoing")
        if len(json.loads(row["steps"])) > AT_ONCE:
            self.app.jobs.add("plan", {"plan": plan, "back": True}, once=f"undo:{plan}")
        else:
            self._run(plan, back=True)
        return self.get(plan)

    # -- running ------------------------------------------------------------------------------
    def _version(self, check: dict) -> dict | None:
        """What an item looks like now, in the words of a check."""
        if check["kind"] == "ticket":
            row = self.db.one("SELECT version FROM tasks WHERE id=?", check["id"])
            return row and {"version": row["version"]}
        if check["kind"] == "draft":
            return coding.draft_mark(self.app, check["id"])
        row = self.db.one("SELECT i.state,(SELECT t.id FROM tasks t WHERE t.id=i.task_id) AS task FROM issues i WHERE i.id=?", check["id"])
        return row and {k: row[k] for k in ("state", "task") if k in check}

    def _save(self, plan: str, steps: list[dict]) -> bool:
        """Keeps how far it is. The answer is whether someone wants to stop."""
        with self.db.write() as db:
            return bool(db.execute("UPDATE plans SET steps=? WHERE id=? RETURNING stop", (json.dumps(steps), plan)).fetchone()["stop"])

    @staticmethod
    def _fill(value, steps: list[dict]):
        """Puts in the ids of what earlier steps of this plan have made."""
        if isinstance(value, dict) and "$step" in value:
            made = steps[value["$step"]]["result"].get("id")
            if not made:
                raise Conflict("Something that this needs was not made.")
            return value["path"].replace("$id", made) if "path" in value else made
        return {k: Plans._fill(v, steps) for k, v in value.items()} if isinstance(value, dict) else value

    def _run(self, plan: str, back: bool = False) -> dict:
        """One change after the other. After a crash it goes on, and a change that may or may not have happened is not done twice."""
        with self.db.read() as db:
            row = dict(self._row(db, plan))
        if row["status"] != ("undoing" if back else "running"):
            return {}
        steps, own, stopped, mark = json.loads(row["steps"]), {}, False, {"via": f"Prepared by the AI, plan {plan[:8]}"}
        with access.through(mark["via"]):
            for step in reversed(steps) if back else steps:
                if back:
                    if step["state"] == "done" and step["back"]:
                        self._back(step, plan, steps)
                    continue
                if stopped or step["state"] not in ("", "started"):
                    continue
                if step["state"] == "started":
                    step["state"], step["note"] = "failed", "AstraForge stopped at this moment. Check whether this was done."
                    self._save(plan, steps)
                    continue
                stopped = self._save(plan, [({**s, "state": "started"} if s is step else s) for s in steps])
                if not stopped:
                    self._step(step, steps, own)
                    self._save(plan, steps)
        status = "undone" if back else "stopped" if stopped else "done"
        with self.db.write() as db:
            db.execute("UPDATE plans SET status=?,steps=?,finished=? WHERE id=?", (status, json.dumps(steps), time.time(), plan))
            seen = [s for s in steps if not s.get("quiet")]
            done, team = sum(s["state"] in (("undone",) if back else ("done",)) for s in seen), next((s["team"] for s in steps if s["team"]), "")
            log(db, "plan.undone" if back else "plan.finished", row["title"], f"{done} of {len(seen)} {'taken back' if back else 'done'}", team, plan)
            if (row["slow"] or len(steps) > AT_ONCE) and team:
                self.app.notices.say(db, team, {row["person_id"]}, "ready", f"{row['title']}: {done} of {len(seen)} {'taken back' if back else 'done'}", f"chat/{row['conversation_id']}" if row["conversation_id"] else "home")
        self.app.tell("plan.finished", plan=plan, status=status)
        return {"done": done}

    def _step(self, step: dict, steps: list[dict], own: dict) -> None:
        check, (method, path, body) = step["check"], step["request"]
        try:
            if check:
                key, now = (check["kind"], str(check["id"])), self._version(check)
                expected = own.get(key) or {k: v for k, v in check.items() if k not in ("kind", "id")}
                if now != expected:
                    step["state"], step["note"] = "conflict", "Someone removed this in the meantime." if now is None else "This changed after you saw it, so it was left alone."
                    return
                if "version" in body and "version" in expected:
                    body = {**body, "version": expected["version"]}
            result = self.app.request(method, self._fill(path, steps), self._fill(body, steps))
            if isinstance(result, dict) and result.get("job"):
                result = self._job(result["job"])
            step["state"], step["result"] = "done", {k: v for k, v in result.items() if k in ("id", "version", "url")} if isinstance(result, dict) else {}
            if check and check["kind"] == "ticket":
                own[key] = step["result"] = {**step["result"], **self._version(check)}
            elif check and check["kind"] == "draft":
                step["result"] = self._version(check)
            elif step["back"] and step["back"][1] == "/api/tasks/$id":
                step["result"]["version"] = (self._version({"kind": "ticket", "id": step["result"]["id"]}) or {}).get("version")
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

    def _back(self, step: dict, plan: str, steps: list[dict]) -> None:
        method, path, body = step["back"]
        made = step["result"].get("id")
        try:
            check = step["check"] if step["check"] and step["check"]["kind"] == "ticket" else {"kind": "ticket", "id": made} if path == "/api/tasks/$id" else None
            if check:
                now = self._version(check)
                if now is None or now["version"] != step["result"].get("version"):
                    raise Conflict("Someone changed this since, so it was left alone." if now else "This was removed already.")
                if path == "/api/tasks/$id" and self.db.one("SELECT 1 AS ok FROM comments WHERE task_id=? UNION SELECT 1 FROM tasks WHERE parent_id=? UNION SELECT 1 FROM attachments WHERE task_id=?", made, made, made):
                    raise Conflict("People have worked on this ticket since, so it was left alone.")
                if method == "PUT":
                    body = {**body, "version": now["version"]}
            if step["check"] and step["check"]["kind"] == "draft" and self._version(step["check"]) != {"text": step["result"].get("text")}:
                raise Conflict("You have changed this file since, so it was left alone.")
            if path == "/api/projects/$id" and self.db.one("SELECT 1 AS ok FROM tasks WHERE project_id=?", made):
                raise Conflict("This project holds tickets now, so it was left alone.")
            self.app.request(method, path.replace("$id", made or ""), body)
            step["state"], step["note"] = "undone", ""
        except AppError as exc:
            step["state"], step["note"] = "kept", str(exc)[:300]
        if check and step["state"] == "undone" and step["check"]:  # an earlier step of this plan may have changed the same ticket
            for s in steps:
                if s is not step and s["check"] and s["check"]["id"] == step["check"]["id"] and s["state"] == "done":
                    s["result"]["version"] = (self._version(check) or {}).get("version")
        self._save(plan, steps)

    def _clean(self) -> dict:
        """Plans keep old and new values, so they go after a month. The history keeps what was changed."""
        with self.db.write() as db:
            return {"removed": db.execute("DELETE FROM plans WHERE created<? AND status NOT IN ('running','undoing')", (time.time() - 30 * 86400,)).rowcount}
