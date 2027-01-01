# SPDX-License-Identifier: AGPL-3.0-only
"""A copy of the server edition with invented teams, people and work. Nothing in it comes from a real system."""

from __future__ import annotations

import http.client
import json
import re
import socket
import threading
from pathlib import Path

from astraforge import access
from astraforge.db import Database
from astraforge.keys import Envelope, FileKeys
from astraforge.server import App

PERSON_PASSWORD = "violet kettle sings 42"  # invented, for this copy only


class Copy:
    def __init__(self, folder: Path):
        import waitress

        from astraforge import teamserver

        FileKeys.create(folder / "master.json")
        self.app = app = App(db=Database(folder), protector=Envelope(FileKeys(folder / "master.json")))
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        self.address = f"http://127.0.0.1:{self.port}"
        app.add_team_services(self.address)
        self.fill()
        settings = teamserver.Settings(self.address, port=self.port)
        self.gate = teamserver.TeamGate(app, settings)
        self.server = waitress.create_server(
            teamserver.Application(app, self.gate, settings), host="127.0.0.1", port=self.port, threads=4
        )
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self) -> None:
        try:
            self.server.run()
        except OSError:
            pass  # it was closed

    def fill(self) -> None:
        app = self.app
        with access.acting_as(access.LOCAL_PERSON):
            self.red, self.blue = (app.people.add_team(n, None)["id"] for n in ("Harbour", "Orchard"))
            people = {}
            for name, role, team in (
                ("Mara Quill", "tech_lead", self.red),
                ("Theo Birch", "developer", self.blue),
                ("Ines Vale", "manager", self.blue),
                ("Noor Reed", "auditor", self.blue),
            ):
                people[role] = app.people.add_person(name, name.split()[0].lower() + "@lab.invalid")
                app.people.give(people[role], role, team)
        self.people = people
        with access.acting_as(app.people.actor(people["tech_lead"])):
            project = app.projects.create({"name": "HARBOUR-SECRET plan"})["id"]
            task = app.projects.add_task(project, {"title": "HARBOUR-SECRET task"})["id"]
            app.tickets.comment(task, "HARBOUR-SECRET comment")
            scan = app.cops.import_sarif(
                "harbour/app",
                "main",
                json.dumps(
                    {
                        "runs": [
                            {
                                "tool": {"driver": {"name": "T"}},
                                "results": [
                                    {
                                        "ruleId": "R",
                                        "message": {"text": "HARBOUR-SECRET"},
                                        "locations": [
                                            {
                                                "physicalLocation": {
                                                    "artifactLocation": {"uri": "a.py"},
                                                    "region": {"startLine": 1},
                                                }
                                            }
                                        ],
                                    }
                                ],
                            }
                        ]
                    }
                ),
            )
            connection = app.connectors.save("github", "HARBOUR-SECRET connection", {"token": "lab-only"})["id"]
            shop = app.applications.save({"name": "HARBOUR-SECRET shop"})["id"]
            self.ids = {
                "projects": project,
                "tasks": task,
                "scans": scan,
                "connections": connection,
                "applications": shop,
                "teams": self.red,
                "people": people["tech_lead"],
                "issues": app.db.one("SELECT id FROM issues")["id"],
            }

    def session(self, role: str) -> str:
        return self.app.accounts.session(self.people[role])

    def ask(
        self, method: str, path: str, body=None, session: str = "", headers: dict | None = None
    ) -> tuple[int, str, dict]:
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            sent = {
                "Host": f"127.0.0.1:{self.port}",
                "Origin": self.address,
                "Content-Type": "application/json",
                **({"Cookie": f"{self.gate.cookie}={session}"} if session else {}),
                **(headers or {}),
            }
            link.request(
                method,
                path,
                None if method == "GET" else body if isinstance(body, (bytes, str)) else json.dumps(body or {}),
                {k: v for k, v in sent.items() if v is not None},
            )
            reply = link.getresponse()
            return reply.status, reply.read().decode("utf-8", "replace"), {k.lower(): v for k, v in reply.getheaders()}
        finally:
            link.close()

    def path(self, route, record: str | None = None) -> str:
        """The address of a route with the ids of the other team, or with the given text."""
        kind = route.path.split("/")[2]
        return re.sub(r"<\w+>", record or self.ids.get(kind, "0" * 32), route.path)

    def close(self) -> None:
        self.server.close()
        self.app.db.close()
