# SPDX-License-Identifier: AGPL-3.0-only
"""How security work, scans, releases, applications and environments are prepared."""

from __future__ import annotations

import datetime
import re

from .. import access
from ..errors import AppError, Conflict, Missing
from .base import Draft, day, plural, words_of


def give(d: Draft, q: dict) -> None:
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


def exception(d: Draft, q: dict) -> None:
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


def scan(d: Draft, q: dict) -> None:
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


def release(d: Draft, q: dict) -> None:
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


def new_application(d: Draft, q: dict) -> None:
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


def new_environments(d: Draft, q: dict) -> None:
    """Only new protected environment records, never pipeline bindings or weaker policy."""
    from ..catalog import _repo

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


def import_scan(d: Draft, q: dict) -> None:
    """The result of another scanner, from a file that the person has attached."""
    file = d.app.files.get(d.one(q.get("file"), "upload"))
    repo, branch = str(q.get("repository") or "").strip(), str(q.get("branch") or "main").strip()
    if "/" not in repo:
        raise Missing("The repository is missing.", "For which repository is this scan, such as owner/name?")
    d.add(
        file["name"],
        "POST",
        "/api/scans/import",
        {"repo": repo, "branch": branch, "file": file["id"]},
        fields=[["Repository", None, repo], ["Branch", None, branch]],
    )
    d.title, d.label = f"Import the scan for {repo}", "Import it"


def _places(d: Draft) -> dict:
    return d.app.releases.overview()


def add_freeze(d: Draft, q: dict) -> None:
    """A time in which nobody releases, for one environment or for all of the team."""
    name, starts, ends = (
        words_of(q, "name", "title")[:100] or "Freeze",
        str(q.get("starts") or ""),
        str(q.get("ends") or ""),
    )
    if not starts or not ends:
        raise Missing("It needs a start and an end.", "From when until when should nobody release?")
    place = d.among(_places(d)["environments"], q["environment"], "environment") if q.get("environment") else None
    moment = lambda value, last: _clock(value if len(value) > 10 else f"{value}T{'23:59' if last else '00:00'}", d)
    first, last = moment(starts, False), moment(ends, True)
    d.add(
        name,
        "POST",
        "/api/freezes",
        {"name": name, "starts": first, "ends": last, "environment": place and place["id"]},
        fields=[
            ["From", None, starts],
            ["Until", None, ends],
            ["For", None, place["name"] if place else "all environments"],
        ],
        back=["DELETE", "/api/freezes/$id", {}],
    )
    d.title = d.label = f"Add the freeze {name}"


def _clock(value: str, d: Draft) -> str:
    """A moment that the person names in their own time, in UTC."""
    try:
        found = datetime.datetime.fromisoformat(value)
    except ValueError:
        raise AppError("Write a moment like 2027-01-19T14:00.") from None
    return (found.replace(tzinfo=datetime.UTC) - datetime.timedelta(minutes=d.offset)).isoformat()


def end_freeze(d: Draft, q: dict) -> None:
    freeze = d.among(_places(d)["freezes"], words_of(q, "name", "freeze", "item"), "freeze")
    d.add(freeze["name"], "DELETE", f"/api/freezes/{freeze['id']}", {}, team=freeze["team"])
    d.title = d.label = f"End the freeze {freeze['name']}"


def lock_environment(d: Draft, q: dict) -> None:
    place = d.among(_places(d)["environments"], words_of(q, "environment", "name", "item"), "environment")
    reason = words_of(q, "reason")[:300]
    if not reason:
        raise Missing("It needs a reason.", f"Why should nobody release to {place['name']}?")
    path = f"/api/environments/{place['id']}/lock"
    d.add(place["name"], "POST", path, {"reason": reason}, fields=[["Locked", None, reason]], back=["POST", path, {}])
    d.title = d.label = f"Lock {place['name']}"


APPLICATION = {
    "name": "Name",
    "description": "Description",
    "owner": "Owner",
    "importance": "Importance",
    "sensitivity": "Sensitivity",
    "stage": "Stage",
}


def change_application(d: Draft, q: dict) -> None:
    wanted = q.get("set") if isinstance(q.get("set"), dict) else {k: q[k] for k in APPLICATION if k in q}
    found = d.among(d.app.applications.list()["applications"], words_of(q, "application", "item"), "application")
    old = d.app.applications.get(found["id"])
    new = {**old, **{k: v for k, v in wanted.items() if k in APPLICATION}}
    shown = [[label, old[k], new[k]] for k, label in APPLICATION.items() if str(new[k]) != str(old[k])]
    if not shown:
        raise AppError(f"set holds one or more of: {', '.join(APPLICATION)}.")
    path = f"/api/applications/{old['id']}"
    d.add(old["name"], "PUT", path, new, ["application", old["id"]], shown, back=["PUT", path, old])
    d.title = d.label = f"Change the application {old['name']}"
