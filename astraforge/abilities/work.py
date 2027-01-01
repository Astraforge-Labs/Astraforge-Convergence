# SPDX-License-Identifier: AGPL-3.0-only
"""How changes to projects, tickets and sprints are prepared."""

from __future__ import annotations

import json
import re

from .. import access, board
from ..errors import AppError, Forbidden
from .base import BACK, FIELDS, Draft, day, plural, priority_of


def new_project(d: Draft, q: dict) -> None:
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
            "priority": priority_of(t.get("priority") or 2),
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
        state = _find_state(design, str(t["state"]).strip().lower()) if t.get("state") else None
        if state:
            body["state"] = state["id"]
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
                ("State", state and state["name"]),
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


def new_tickets(d: Draft, q: dict) -> None:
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


def change(d: Draft, q: dict) -> None:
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
                    else priority_of(value)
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
        elif d.conversation:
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


def _find_state(design: dict, wanted: str) -> dict | None:
    """The state of a board with this name, or the first one of the kind that the word means."""
    kind = {"to do": 0, "in progress": 1, "review": 2, "resolved": 2, "done": 3, "closed": 3}.get(wanted)
    return next((s for s in design["states"] if s["name"].lower() == wanted), None) or next(
        (s for s in design["states"] if s["category"] == kind), None
    )


def move(d: Draft, q: dict, to=None) -> None:
    wanted, skipped, names = str(to or q.get("to") or "").strip().lower(), 0, set()
    for t in [d.ticket(i) for i in d.many(q, "ticket")]:
        design = board.read(t["design"])
        now = board.state_of(design, t["state"], t["stage"])
        target = _find_state(design, wanted)
        if not target:
            raise AppError("Name a state of this board: " + ", ".join(s["name"] for s in design["states"]) + ".")
        if target["id"] == now["id"]:
            skipped += 1
            if d.conversation:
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


def comment(d: Draft, q: dict) -> None:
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


def wait(d: Draft, q: dict) -> None:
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


def free(d: Draft, q: dict) -> None:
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


def delete(d: Draft, q: dict) -> None:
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


def delete_project(d: Draft, q: dict) -> None:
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


def plan(d: Draft, q: dict) -> None:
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


def new_sprint(d: Draft, q: dict) -> None:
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


def change_sprint(d: Draft, q: dict) -> None:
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


def remove_sprint(d: Draft, q: dict) -> None:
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


def run_sprint(d: Draft, q: dict) -> None:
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


def change_project(d: Draft, q: dict) -> None:
    """Its name and its short name. The board has an own ability."""
    p = d.project(q.get("project") or q.get("item"))
    row = d.app.db.one("SELECT name,code,application_id AS application FROM projects WHERE id=?", p["id"])
    new = {**row}
    if q.get("name"):
        new["name"] = " ".join(str(q["name"]).split())[:80]
    if q.get("code"):
        new["code"] = str(q["code"]).upper()[:10]
    shown = [[label, row[k], new[k]] for k, label in (("name", "Name"), ("code", "Short name")) if new[k] != row[k]]
    if not shown:
        raise AppError("Say what changes: name or code.")
    path = f"/api/projects/{p['id']}"
    d.add(row["name"], "PUT", path, new, ["project", p["id"]], shown, back=["PUT", path, row])
    d.title = d.label = f"Change the project {row['name']}"


def change_board(d: Draft, q: dict) -> None:
    """New, renamed or empty columns. A column with tickets is never removed here, because an undo could not fill it again."""
    p = d.project(q.get("project"))
    old = board.read(d.app.db.one("SELECT design FROM projects WHERE id=?", p["id"])["design"])
    states, shown = [dict(s) for s in old["states"]], []
    place = lambda name: next(
        (i for i, s in enumerate(states) if s["name"].casefold() == str(name or "").strip().casefold()), None
    )
    names = ", ".join(s["name"] for s in states)
    for one in q.get("add") or []:
        one = one if isinstance(one, dict) else {"name": one}
        name, after = " ".join(str(one.get("name") or "").split())[:60], place(one.get("after"))
        if not name or place(name) is not None:
            raise AppError(f"A new column needs a name that is not there yet. There are: {names}.")
        at = len(states) - 1 if after is None else after + 1  # before the last one, which usually means done
        kind = states[max(0, at - 1)]["category"]
        states.insert(at, {"id": "", "name": name, "category": min(kind, 2) or 1})
        shown.append(["New column", None, name])
    for before, after in (q.get("rename") or {}).items() if isinstance(q.get("rename"), dict) else []:
        at = place(before)
        if at is None:
            raise AppError(f"There is no column {before}. There are: {names}.")
        states[at]["name"] = " ".join(str(after).split())[:60]
        shown.append(["Column", before, states[at]["name"]])
    for name in q.get("remove") or []:
        at = place(name)
        if at is None:
            raise AppError(f"There is no column {name}. There are: {names}.")
        held = d.app.db.one(
            "SELECT count(*) AS n FROM tasks WHERE project_id=? AND state=?", p["id"], states[at]["id"]
        )["n"]
        if held:
            raise AppError(f"{states[at]['name']} holds {plural(held, 'ticket')}. Move them first.")
        shown.append(["Column", states.pop(at)["name"], "removed"])
    if not shown:
        raise AppError('Say what changes: add: [{"name", "after"}], rename: {"old": "new"} or remove: ["name"].')
    path = f"/api/projects/{p['id']}/design"
    d.add(
        p["name"],
        "PUT",
        path,
        {**old, "states": states},
        ["project", p["id"]],
        shown,
        back=["PUT", path, {**old, "version": old["version"] + 1}],
    )
    d.title = d.label = f"Change the board of {p['name']}"


def watch(d: Draft, q: dict) -> None:
    """Whoever watches a ticket hears about its changes. Only the person who asks is affected."""
    on = q.get("on") not in (False, "false", "no", 0)
    for t in [d.ticket(i, "work.read") for i in d.many(q, "ticket")]:
        path = f"/api/tasks/{t['id']}/watch"
        d.add(
            t["title"],
            "POST",
            path,
            {"on": on},
            ["ticket", t["id"]],
            [["Watching", "no" if on else "yes", "yes" if on else "no"]],
            back=["POST", path, {"on": not on}],
        )
    d.title = d.label = f"{'Watch' if on else 'Stop watching'} {plural(len(d.steps), 'ticket')}"
