# SPDX-License-Identifier: AGPL-3.0-only
"""Patching: what is old in repositories, on machines and in AstraForge itself, what attackers use now, and when an update fits. It reports and prepares, and never installs."""

from __future__ import annotations

from pathlib import Path

from ... import coding
from ...abilities import Ability
from ...ask import Item, Look
from ...errors import AppError, NotFound
from ...focus import WORDS, YES
from ...focus import Page as Shown
from ...places import Kind
from ...routing import Routes
from ...rowrules import TEAM, rule
from ...views import Block
from .. import Change, Module, Page
from .service import TEXT, Patching

routes = Routes()
KITS = {"linux": ("report-linux.sh", "text/x-shellscript"), "windows": ("Report-Windows.ps1", "text/plain")}
TABLES = Change(
    """
CREATE TABLE patch_places(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, connection_id TEXT NOT NULL REFERENCES connections(id) ON DELETE CASCADE, repo TEXT NOT NULL, branch TEXT NOT NULL,
  person_id TEXT NOT NULL, author TEXT NOT NULL, checked REAL, error TEXT NOT NULL DEFAULT '', created REAL NOT NULL, UNIQUE(team_id, repo, branch));
CREATE TABLE patch_machines(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, name TEXT NOT NULL, key_hash TEXT NOT NULL, system TEXT NOT NULL DEFAULT '', version TEXT NOT NULL DEFAULT '', restart INTEGER NOT NULL DEFAULT 0, reported REAL, created REAL NOT NULL);
CREATE TABLE patch_items(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, place_id TEXT REFERENCES patch_places(id) ON DELETE CASCADE, machine_id TEXT REFERENCES patch_machines(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, ecosystem TEXT NOT NULL, name TEXT NOT NULL, path TEXT NOT NULL, version TEXT NOT NULL, better TEXT NOT NULL, better_date TEXT NOT NULL, newest TEXT NOT NULL, newest_date TEXT NOT NULL,
  ends TEXT NOT NULL, state TEXT NOT NULL, about TEXT NOT NULL, checked REAL NOT NULL);
CREATE INDEX patch_items_by_team ON patch_items(team_id, state);
CREATE INDEX patch_items_by_place ON patch_items(place_id);
CREATE INDEX patch_items_by_machine ON patch_items(machine_id);
CREATE TABLE patch_told(team_id TEXT NOT NULL, item TEXT NOT NULL, cve TEXT NOT NULL, time REAL NOT NULL, PRIMARY KEY(team_id, item, cve));
""",
    "".join(rule(t, TEAM) for t in ("patch_places", "patch_machines", "patch_items", "patch_told")),
)


# -- for the AI -----------------------------------------------------------------------------
def look(app, q: dict):
    found = app.part("patching").items(q)
    return [
        Item(
            f"{i['name']} {i['version']} in {i['where']} | {i['text']} | {'recommended ' + i['better'] + (' of ' + i['better_date'] if i['better_date'] else '') if i['better'] else 'no compatible update'}{' | newest ' + i['newest'] if i['newest'] else ''}"
            f"{' | support ' + ('ended ' if i['state'] == 'ended' else 'until ') + i['ends'] if i['ends'] else ''}{' | ' + '; '.join(a['id'] + (' used in attacks since ' + a['attack'] if a.get('attack') else '') for a in i['about'][:4]) if i['about'] else ''}",
            "patch",
            i["id"],
        )
        for i in found[:40]
    ], len(found)


def update(d, q: dict) -> None:
    """Changes the version in the file, as drafts. Files that only their own tool can write are named, and a ticket fits better."""
    found = [d.app.part("patching").one(i) for i in d.many(q, "patch")]
    cannot = [i["name"] for i in found if not i["editable"]]
    if cannot:
        raise AppError(
            f"This needs the tool of the library or someone at the machine: {', '.join(cannot[:10])}. Prepare tickets with patch.ticket instead."
        )
    if len({(i["connection"], i["where"], i["branch"]) for i in found}) > 1:
        raise AppError("Prepare one repository at a time.")
    files: dict[str, list] = {}
    for i in found:
        text = d.app.github.open_file(i["connection"], i["where"], i["branch"], i["path"])["content"]
        lines = [
            line
            for line in text.split("\n")
            if i["version"] in line
            and i["name"].split(":")[-1].lower().replace("-", "").replace("_", "").replace(".", "")
            in line.lower().replace("-", "").replace("_", "").replace(".", "")
        ]
        if i["path"].endswith("pom.xml"):
            block = [
                b
                for b in text.split("<dependency>")[1:]
                if f"<artifactId>{i['name'].split(':')[-1]}</artifactId>" in b
                and f"<version>{i['version']}</version>" in b
            ]
            lines = [block[0].split("</version>")[0] + "</version>"] if len(block) == 1 else []
        if len(lines) != 1 or text.count(lines[0]) != 1 or "--hash" in text:
            raise AppError(
                f"{i['path']} does not name {i['name']} {i['version']} on one own line, or it holds checksums, so this change is not safe to write here. Prepare a ticket with patch.ticket instead."
            )
        files.setdefault(i["path"], []).append(
            {"find": lines[0], "replace": lines[0].replace(i["version"], i["better"])}
        )
    first = found[0]
    connection = d.app.connectors.get(first["connection"])
    coding.change(
        d,
        {
            "repository": first["where"],
            "branch": first["branch"],
            "connection": connection["name"],
            "files": [{"path": p, "edits": e} for p, e in files.items()],
        },
    )
    d.title, d.label = (
        f"Update {', '.join(i['name'] + ' to ' + i['better'] for i in found[:4])}{' and others' if len(found) > 4 else ''} in {first['where']}",
        "Keep as my draft",
    )


def ticket(d, q: dict) -> None:
    found, project = [d.app.part("patching").one(i) for i in d.many(q, "patch")], d.project(q.get("project"))
    d.app.plans.abilities["ticket.create"].prepare(
        d,
        {
            "project": project["name"],
            "tickets": [
                {
                    "title": f"Update {i['name']}{' to ' + i['better'] if i['better'] and i['better'] != 'available' else ''} in {i['where']}"[
                        :200
                    ],
                    "priority": {"attacked": 4, "ended": 3, "weak": 3}.get(i["state"], 2),
                    "due": q.get("due"),
                    "owner": q.get("owner"),
                    "description": "\n".join(
                        [
                            f"{i['text']}. Now: {i['version']}.",
                            *(
                                f"{a['id']}, {a['date']}: {a['text']}"
                                + (f" Attackers use it since {a['attack']}, says CISA." if a.get("attack") else "")
                                for a in i["about"][:10]
                            ),
                            "",
                            *i["steps"],
                            f"When: {i['when']}",
                            i["unsure"],
                        ]
                    ).strip(),
                }
                for i in found
            ],
        },
    )


def start(app) -> Patching:
    patching = Patching(app)
    app.closed.belongs["patch_places"] = "Repositories in patching", "person_id", "author"
    app.places.kinds["patch"] = Kind(
        "scan.read",
        "SELECT p.id,p.name,p.version,p.team_id,'unknown' AS level FROM patch_items p WHERE p.id=?",
        ("patching", ":id"),
        lambda r: r["name"][:40],
        lambda r: f"{r['name']} {r['version']}",
    )
    app.looks["patches"] = Look(
        "Updates",
        "scan.read",
        f"text (a library, a repository or a machine), urgent (true: used in attacks, known weakness or no support), state ({', '.join(TEXT)}). What is old in repositories and on machines",
        look,
    )
    app.plans.abilities["patch.update"] = Ability(
        "Update libraries in a repository",
        "code.edit",
        "items (from the look patches). The new versions become a draft of the person, and code.publish opens the pull request",
        update,
        "You can undo this. A file that you have changed since is left alone.",
        own=True,
        says="update patch upgrade fix",
    )
    app.plans.abilities["patch.ticket"] = Ability(
        "Create tickets for updates",
        "work.edit",
        "items (from the look patches), project, owner, due",
        ticket,
        says="ticket create make give assign add patch update",
    )
    app.focus.pages["patching"] = Shown(
        "Patching", "scan.read", "patching", {"text": WORDS, "urgent": YES, "state": tuple(TEXT)}, "patches", "patch"
    )
    app.views.blocks["updates"] = Block(
        "Updates that wait",
        '"most"',
        "scan.read",
        lambda v, given, known: {"most": max(1, min(100, int(given.get("most") or 20)))},
        _block,
        ("most",),
    )
    app.views.ready["patching"] = (
        "Updates",
        "What is old, and what attackers use now",
        False,
        [{"show": "updates", "title": "Updates that wait", "wide": True, "most": 40}],
    )
    app.steps.append(
        lambda step, has: step(
            "scan.run",
            "patching",
            "See what is old",
            "Libraries in your repositories and missing updates on your machines.",
            "patching",
            has("patch_places", "scan.read") or has("patch_machines", "scan.read"),
        )
    )
    return patching


def _block(views, kept: dict) -> dict:
    found = views.app.part("patching").items({})
    return {
        "columns": ["Where", "State", "Now", "Recommended"],
        "total": len(found),
        "rows": [
            {
                "ref": ["patch", i["id"], i["name"], i["name"]],
                "title": i["name"],
                "cells": [i["where"], i["text"], i["version"], i["better"]],
            }
            for i in found[: kept["most"]]
        ],
    }


# -- requests -----------------------------------------------------------------------------------
@routes("GET", "/api/patching", "scan.read")
def page(app, q):
    return app.part("patching").page()


@routes("GET", "/api/patching/items", "scan.read")
def items(app, q):
    return app.part("patching").items(q)


@routes("GET", "/api/patching/items/<id>", "scan.read")
def one(app, q, id):
    return app.part("patching").one(id)


@routes("POST", "/api/patching/items/<id>/plan", "scan.read")
def plan(app, q, id):
    """The same as asking the AI for it, without a model: a card with the change that waits for a yes."""
    what = "patch.update" if q.get("what") == "update" else "patch.ticket"
    return app.plans.prepare(
        {"do": what, "items": ["patch:" + app.places.open("patch", id)["id"]], "project": q.get("project")},
        {},
        source="Patching",
    )


@routes("POST", "/api/patching/places", "scan.run", "code.read")
def watch(app, q):
    return app.part("patching").watch(q)


@routes("POST", "/api/patching/places/<id>/look", "scan.run")
def look_again(app, q, id):
    return app.part("patching").ask(id)


@routes("DELETE", "/api/patching/places/<id>", "scan.run")
def unwatch(app, q, id):
    app.part("patching").unwatch(id)
    return {}


@routes("POST", "/api/patching/machines", "scan.run")
def add_machine(app, q):
    return app.part("patching").add_machine(q)


@routes("POST", "/api/patching/machines/<id>/report", "scan.run")
def bring(app, q, id):
    return app.part("patching").bring(id, str(q.get("text") or ""))


@routes("DELETE", "/api/patching/machines/<id>", "scan.run")
def remove_machine(app, q, id):
    app.part("patching").remove_machine(id)
    return {}


@routes("GET", "/api/patching/kits/<name>", "scan.read")
def kit(app, q, name):
    if name not in KITS:
        raise NotFound("That script does not exist.")
    return {"name": KITS[name][0], "text": (Path(__file__).parent / "kits" / KITS[name][0]).read_text(encoding="utf-8")}


@routes("PUT", "/api/patching/own", "app.system")
def own_address(app, q):
    app.part("patching").set_address(str(q.get("address") or ""))
    return {}


@routes("POST", "/api/patching/own/<step>", "app.system")
def own_step(app, q, step):
    if step not in ("find", "fetch"):
        raise NotFound("That step does not exist.")
    return app.part("patching").find_own() if step == "find" else app.part("patching").fetch_own()


module = Module(
    id="patching",
    name="Patching",
    about="What is old in repositories and on machines, what attackers use now, and when an update fits.",
    start=start,
    routes=routes,
    changes=(TABLES,),
    moves=("patch_places", "patch_machines", "patch_items", "patch_told"),
    events={
        "patching.watched": "Changed a repository for patching",
        "patching.machine": "Changed a machine for patching",
        "patching.releases": "Changed where releases of AstraForge come from",
        "patching.fetched": "Loaded a release of AstraForge",
    },
    page=Page("Patching", "history", "scan.read", after="cops", group="cops", style="page.css"),
)
