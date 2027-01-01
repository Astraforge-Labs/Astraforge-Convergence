#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Starts the server edition with two invented teams and six invented people, so that you can try it with others.

    python docs/demo/teams.py                     makes an own database, fills it and starts at http://127.0.0.1:7322
    python docs/demo/teams.py --code dev.patel    the sign-in code of one of them, while it runs
    python docs/demo/teams.py --remove            removes the database and the folder again

It needs PostgreSQL 15 or newer on this computer, and in ASTRAFORGE_POSTGRES_ADMIN how to reach it as an administrator:
    host=127.0.0.1 user=postgres password=...
It makes a database with an own name and refuses one that exists, so it never touches real work. It is not part of the app.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import json
import os
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT, NAME, ADDRESS = Path(__file__).resolve().parents[2], "astraforge_demo", "http://127.0.0.1:7322"
FOLDER = Path(tempfile.gettempdir()) / "astraforge-demo-teams"
sys.path.insert(0, str(ROOT))

TEAMS = {
    "Web shop": (
        "SHOP",
        "acme-demo/shop",
        [
            "Pay with a voucher",
            "Search finds nothing with an umlaut",
            "Show the delivery day",
            "Remember the basket",
            "Faster first page",
            "Return a parcel online",
        ],
    ),
    "Warehouse": (
        "WARE",
        "acme-demo/warehouse",
        [
            "Print the labels in one go",
            "Scanner loses the connection",
            "Count the shelf without paper",
            "Warn when a shelf is empty",
        ],
    ),
}
PEOPLE = {
    "Ada Admin": [("platform_admin", "*")],
    "Lina Lead": [("tech_lead", "Web shop")],
    "Dev Patel": [("developer", "Web shop")],
    "Sam Secure": [("appsec_lead", "Web shop"), ("appsec_lead", "Warehouse")],
    "Mara Manager": [("manager", "Web shop"), ("manager", "Warehouse")],
    "Wei Ware": [("developer", "Warehouse")],
}
FINDINGS = {
    "runs": [
        {
            "tool": {
                "driver": {
                    "name": "Demo scan",
                    "rules": [
                        {
                            "id": "D1",
                            "properties": {"security-severity": "9.8"},
                            "shortDescription": {"text": "Old image library CVE-2020-0001"},
                        },
                        {
                            "id": "D2",
                            "properties": {"security-severity": "6.1"},
                            "shortDescription": {"text": "Password check without a limit"},
                        },
                    ],
                }
            },
            "results": [
                {
                    "ruleId": r,
                    "message": {"text": t},
                    "locations": [{"physicalLocation": {"artifactLocation": {"uri": f}, "region": {"startLine": 4}}}],
                }
                for r, t, f in (
                    ("D1", "Old image library", "lock.json"),
                    ("D2", "No limit for wrong passwords", "sign_in.py"),
                )
            ],
        }
    ]
}


def enrol(app, begun: dict, client: str) -> str:
    """What a person does with the authenticator app on their phone. Returns the key for the codes."""
    from astraforge.accounts import code_at

    app.accounts.finish(
        begun["ticket"], code_at(base64.b32decode(begun["key"].replace(" ", "")), int(time.time() // 30)), client
    )
    return begun["key"]


def fill(app) -> list[dict]:
    """Makes everything through the same services as the screens. Returns how each person signs in."""
    from astraforge import access

    today, out = datetime.date.today(), []
    with access.acting_as(access.SYSTEM):
        if app.db.one("SELECT 1 AS ok FROM teams"):
            raise SystemExit("This database holds teams already. The demonstration needs an empty one.")
    for name, roles in PEOPLE.items():
        address, password = (
            name.lower().replace(" ", ".") + "@demo.example",
            "-".join(secrets.token_hex(3) for _ in range(3)),
        )
        if not out:  # the first one sets the server up
            with access.acting_as(access.SYSTEM):
                begun = app.accounts.begin_setup(app.accounts.setup_code(), name, address, password)
            key = enrol(app, begun, name)
            with access.acting_as(access.SYSTEM):
                admin = app.people.actor(app.db.one("SELECT id FROM people")["id"])
            with access.acting_as(admin):
                division = app.people.add_division("Demo company")["id"]
                teams = {t: app.people.add_team(t, division)["id"] for t in TEAMS}
        else:  # everyone else gets an invitation
            with access.acting_as(admin):
                secret = app.people.invite(name, address, roles[0][0], teams[roles[0][1]])["secret"]
            key = enrol(app, app.accounts.begin_join(secret, password), name)
            with access.acting_as(admin):
                person = next(p["id"] for p in app.people.everyone() if p["name"] == name)
                for role, team in roles[1:]:
                    app.people.give(person, role, teams[team])
        out.append({"name": name, "address": address, "password": password, "key": key})
    lead = {"Web shop": "Lina Lead", "Warehouse": "Sam Secure"}
    everything = access.Actor("demo", "Demonstration", {teams[t]: frozenset(access.PERMISSIONS) for t in teams})
    for name, (code, repo, titles) in TEAMS.items():
        with access.acting_as(everything):
            application = app.applications.save(
                {
                    "name": name,
                    "owner": lead[name],
                    "repositories": repo,
                    "sensitivity": "internal",
                    "team": teams[name],
                }
            )["id"]
            project = app.projects.create(
                {"name": name, "code": code, "application": application, "team": teams[name]}
            )["id"]
            tickets = [
                app.projects.add_task(
                    project,
                    {
                        "title": t,
                        "points": 2 + n % 3,
                        "due": str(today + datetime.timedelta(days=n * 3 - 2)),
                        "priority": 1 + n % 4,
                    },
                )["id"]
                for n, t in enumerate(titles)
            ]
            sprint = app.planning.add(
                project,
                {
                    "name": "Sprint 1",
                    "goal": "A first version that people can try",
                    "starts": str(today - datetime.timedelta(days=4)),
                    "ends": str(today + datetime.timedelta(days=9)),
                    "people": {},
                },
            )["id"]
            for ticket in tickets[:4]:
                app.planning.place(ticket, sprint, None)
            app.planning.start(sprint)
            app.projects.move_task(tickets[0], 3, None)
            app.projects.move_task(tickets[1], 1, None)
            app.cops.import_sarif(repo, "main", json.dumps(FINDINGS), teams[name])
            live = app.releases.save_place({"name": f"Live {name}", "repo": repo, "approvals": 1, "team": teams[name]})[
                "id"
            ]
            app.releases.ask({"environment": live, "version": "1.0", "commit": secrets.token_hex(20)})
    return out


def remove() -> int:
    import psycopg

    with psycopg.connect(os.environ["ASTRAFORGE_POSTGRES_ADMIN"], autocommit=True) as db:
        db.execute(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)")
        for role in ("owner", "app"):
            db.execute(f"DROP ROLE IF EXISTS {NAME}_{role}")
    shutil.rmtree(FOLDER, ignore_errors=True)
    print("The demonstration is gone.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="AstraForge for teams, with invented people and work")
    parser.add_argument("--code", metavar="NAME", help="the sign-in code of one person, such as dev.patel")
    parser.add_argument("--remove", action="store_true", help="remove the database and the folder")
    given = parser.parse_args()
    if given.code:
        from astraforge.accounts import code_at

        found = [
            p
            for p in json.loads((FOLDER / "people.json").read_text(encoding="utf-8"))
            if p["address"].startswith(given.code.lower())
        ]
        if len(found) != 1:
            raise SystemExit("Name one of the people, such as dev.patel.")
        print(code_at(base64.b32decode(found[0]["key"].replace(" ", "")), int(time.time() // 30)))
        return 0
    if not os.environ.get("ASTRAFORGE_POSTGRES_ADMIN"):
        raise SystemExit("Set ASTRAFORGE_POSTGRES_ADMIN first, for example: host=127.0.0.1 user=postgres password=...")
    if given.remove:
        return remove()
    from astraforge import install, teamserver

    if not (FOLDER / "astraforge.env").exists():
        install.init(
            FOLDER, ADDRESS, os.environ["ASTRAFORGE_POSTGRES_ADMIN"], ADDRESS.removeprefix("http://"), "", NAME
        )
    install.load(FOLDER)
    if not (FOLDER / "people.json").exists():
        from astraforge.server import App

        people = fill(App(protector=teamserver.protector()))
        install._private(FOLDER / "people.json", json.dumps(people))
    print(f"\nInvented people. These passwords work only here:\n\n  {'Name':<14} {'Address':<28} Password")
    for p in json.loads((FOLDER / "people.json").read_text(encoding="utf-8")):
        print(f"  {p['name']:<14} {p['address']:<28} {p['password']}")
    print(
        f"\nOpen {ADDRESS}. For the code of a person, run in a second window: python docs/demo/teams.py --code dev.patel\nCtrl+C stops it. --remove removes it.\n",
        flush=True,
    )
    return teamserver.serve()


if __name__ == "__main__":
    raise SystemExit(main())
