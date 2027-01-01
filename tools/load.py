# SPDX-License-Identifier: AGPL-3.0-only
"""Fills a new PostgreSQL database with invented data and measures the server edition under load.

    python tools/load.py --admin "host=127.0.0.1 user=postgres password=…" [--teams 100 --people 2000 --tickets 500000 --active 200 --seconds 60]

It makes its own database and accounts, starts a real server on this machine, and removes everything at the end.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import platform
import random
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import psycopg
from psycopg import sql

from astraforge import access
from astraforge.accounts import digest
from astraforge.install import init, load
from astraforge.keys import Envelope, FileKeys
from astraforge.postgres import PostgresDatabase
from astraforge.server import App

WORDS = "login page error access review token upgrade report cloud policy build test deploy user team export filter alert role sync".split()


def fill(owner: str, app: App, options) -> tuple[list[tuple[str, str, str]], float]:
    """Writes rows directly, because the point is the size and not the way they came in."""
    started, now, pick = time.monotonic(), time.time(), random.Random(7)
    roles = [
        "developer",
        "developer",
        "developer",
        "qa",
        "devops",
        "tech_lead",
        "scrum_master",
        "champion",
        "manager",
        "auditor",
    ]
    teams = [uuid.uuid4().hex for _ in range(options.teams)]
    people = [uuid.uuid4().hex for _ in range(options.people)]
    projects = [(uuid.uuid4().hex, t) for t in teams for _ in range(5)]
    sessions = []
    with psycopg.connect(owner) as db, db.cursor() as cur:

        def copy(table, columns, rows):
            with cur.copy(
                sql.SQL("COPY {} ({}) FROM STDIN").format(
                    sql.Identifier(table), sql.SQL(",").join(map(sql.Identifier, columns))
                )
            ) as out:
                for row in rows:
                    out.write_row(row)

        copy("teams", ("id", "name", "created"), ((t, f"Team {i:03}", now) for i, t in enumerate(teams)))
        copy(
            "people",
            ("id", "name", "email", "created"),
            ((p, f"Person {i:04}", f"p{i}@example.com", now) for i, p in enumerate(people)),
        )
        copy(
            "memberships",
            ("person_id", "team_id", "role_id", "source", "created"),
            (
                (p, teams[i % len(teams)], roles[(i // len(teams)) % len(roles)], "manual", now)
                for i, p in enumerate(people)
            ),
        )
        copy(
            "projects",
            ("id", "team_id", "name", "sprint", "capacity", "created", "next_number"),
            ((p, t, f"Project {i}", "Sprint 1", 40, now, 100000) for i, (p, t) in enumerate(projects)),
        )
        each = options.tickets // len(projects)

        def tickets():
            for project, _ in projects:
                for n in range(each):
                    stage = 3 if n > 150 else n % 4  # most tickets of a real project are done
                    yield (
                        uuid.uuid4().hex,
                        project,
                        n + 1,
                        " ".join(pick.choices(WORDS, k=6)),
                        "Text " * 20,
                        f"Person {pick.randrange(options.people):04}",
                        pick.randint(1, 4),
                        pick.randint(0, 8),
                        stage,
                        (n + 1) * 1024.0,
                        now,
                        now,
                    )

        copy(
            "tasks",
            (
                "id",
                "project_id",
                "number",
                "title",
                "description",
                "owner",
                "priority",
                "points",
                "stage",
                "position",
                "created",
                "updated",
            ),
            tickets(),
        )
        copy(
            "activity",
            ("time", "event", "action", "target", "result", "team_id", "person_id", "person", "item"),
            (
                (
                    now - n,
                    "task.moved",
                    "Moved task",
                    "A ticket",
                    "done",
                    teams[n % len(teams)],
                    people[n % len(people)],
                    "Person",
                    "",
                )
                for n in range(options.tickets // 2)
            ),
        )
        for i in range(options.active):
            token, person = uuid.uuid4().hex, people[i % len(people)]
            cur.execute(
                "INSERT INTO sessions(token_hash,person_id,created,seen,expires) VALUES(%s,%s,%s,%s,%s)",
                (digest(token), person, now, now, now + 28000),
            )
            team = teams[(i % len(people)) % len(teams)]
            cur.execute(
                "INSERT INTO memberships(person_id,team_id,role_id,source,created) VALUES(%s,%s,'tech_lead','manual',%s) ON CONFLICT DO NOTHING",
                (person, team, now),
            )
            sessions.append((token, pick.choice([p for p, t in projects if t == team]), team))
        db.commit()
        db.autocommit = True
        cur.execute("ANALYZE")
    return sessions, time.monotonic() - started


def visit(port: int, session, stop: float, times: dict, lock: threading.Lock, pause: float) -> None:
    """One person: opens lists and boards, moves cards, searches the history, with a pause between clicks."""
    token, project, team = session
    link = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    head = {
        "Cookie": f"astraforge_team={token}",
        "Host": f"127.0.0.1:{port}",
        "Origin": f"http://127.0.0.1:{port}",
        "Content-Type": "application/json",
    }

    def ask(name, method, path, body=None):
        began = time.monotonic()
        link.request(method, path, json.dumps(body) if body is not None else None, head)
        reply = link.getresponse()
        raw = reply.read()
        with lock:
            times.setdefault(name, []).append((time.monotonic() - began, reply.status))
        return json.loads(raw) if reply.status == 200 else None

    pick = random.Random(token)
    time.sleep(pick.random() * pause)
    while time.monotonic() < stop:
        what = pick.random()
        if what < 0.35:
            ask("Open a list of projects", "GET", "/api/projects")
        elif what < 0.6:
            board = ask("Open a board", "GET", f"/api/projects/{project}")
            cards = [t for t in (board or {}).get("tasks", []) if t["stage"] < 3]
            if cards:
                time.sleep(pause * pick.random())
                ask("Move a card", "POST", f"/api/tasks/{pick.choice(cards)['id']}/move", {"stage": pick.randrange(3)})
        elif what < 0.7:
            ask("Search the history", "GET", "/api/history?search=ticket")
        elif what < 0.85:
            ask("Open applications", "GET", "/api/applications")
        else:
            ask("Load the shell", "GET", "/api/status")
        time.sleep(pause * (0.5 + pick.random()))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--admin", required=True)
    for name, value in (("teams", 100), ("people", 2000), ("tickets", 500_000), ("active", 200), ("seconds", 60)):
        parser.add_argument("--" + name, type=int, default=value)
    parser.add_argument("--pause", type=float, default=5, help="seconds between the clicks of one person")
    options = parser.parse_args()
    name = "af_load_" + uuid.uuid4().hex[:8]
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    with tempfile.TemporaryDirectory() as folder:
        config = Path(folder) / "config"
        os.environ["ASTRAFORGE_DATA"] = folder
        process = None
        try:
            init(config, f"http://127.0.0.1:{port}", options.admin, f"127.0.0.1:{port}", "", name)
            load(config, owner=True)
            app = App(
                Path(folder),
                PostgresDatabase(os.environ["ASTRAFORGE_DATABASE"], None, Path(folder), 2),
                Envelope(FileKeys(config / "keys.json")),
            )
            with access.acting_as(access.SYSTEM):
                sessions, took = fill(os.environ["ASTRAFORGE_DATABASE_OWNER"], app, options)
                size = app.db.one("SELECT pg_database_size(current_database()) AS n")["n"]
                version = app.db.one("SHOW server_version")["server_version"]
            app.db.close()
            env = {k: v for k, v in os.environ.items() if k != "ASTRAFORGE_DATABASE_OWNER"}
            process = subprocess.Popen(
                [sys.executable, "-m", "astraforge"],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
                cwd=Path(__file__).parents[1],
            )
            for _ in range(200):
                try:
                    link = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    link.request("GET", "/health/ready")
                    if link.getresponse().status == 200:
                        break
                except OSError:
                    time.sleep(0.2)
            times, lock, stop = {}, threading.Lock(), time.monotonic() + options.seconds
            visitors = [
                threading.Thread(target=visit, args=(port, s, stop, times, lock, options.pause)) for s in sessions
            ]
            [v.start() for v in visitors]
            [v.join() for v in visitors]
        finally:
            if process:
                process.terminate()
                process.wait(40)
            with psycopg.connect(options.admin, autocommit=True) as db:
                db.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
                for role in ("owner", "app"):
                    db.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(f"{name}_{role}")))
    everything = [t for rows in times.values() for t in rows]
    print(
        f"\nMachine: {platform.system()} {platform.machine()}, {os.cpu_count()} processors, Python {platform.python_version()}, PostgreSQL {version}, all on one machine"
    )
    print(
        f"Data: {options.teams} teams, {options.people} people, {options.tickets} tickets, {size / 1e6:.0f} MB, written in {took:.0f} s"
    )
    print(
        f"Load: {options.active} people at the same time, one click about every {options.pause:g} s, for {options.seconds} s: {len(everything)} requests, {len(everything) / options.seconds:.0f} a second\n"
    )
    print(
        f"| {'Action':26} | Requests | Half under | 95% under | Slowest | Failed |\n|{'-' * 28}|---:|---:|---:|---:|---:|"
    )
    for action, rows in sorted(times.items()):
        found = sorted(t for t, _ in rows)
        print(
            f"| {action:26} | {len(rows)} | {found[len(found) // 2] * 1000:.0f} ms | {found[int(len(found) * 0.95)] * 1000:.0f} ms | {found[-1] * 1000:.0f} ms | {sum(s != 200 for _, s in rows)} |"
        )


if __name__ == "__main__":
    main()
