# SPDX-License-Identifier: AGPL-3.0-only
"""An example to look around in: a small online shop with tickets, two scans, tests and six weeks of history.

Everything is invented. It is made with the same services as real work, so that it shows what the app really does,
and it can be removed in one step.
"""
from __future__ import annotations

import datetime
import json
import time

from . import access
from .cops import scan_files
from .errors import AppError, Conflict
from .history import log

NAME, REPO, DAY = "Example: online shop", "example/online-shop", 86400
MAIN, FIX = "1a2b3c4d" * 5, "5e6f7a8b" * 5
# (title, kind, owner, points, priority, days ago it was made, days ago it started, days ago it was done)
TICKETS = (
    ("Show the delivery date before payment", "story", "You", 5, 3, 41, 38, 33), ("Remember the basket for 30 days", "story", "Lena Ortiz", 3, 2, 41, 37, 34),
    ("Receipt shows the wrong tax for books", "bug", "Sam Whitlock", 2, 4, 36, 36, 35), ("Search finds words with a typing mistake", "story", "Lena Ortiz", 8, 2, 34, 31, 24),
    ("Move pictures to a separate storage", "task", "Sam Whitlock", 5, 1, 32, 28, 22), ("Checkout is slow with more than 20 items", "bug", "You", 3, 3, 27, 26, 21),
    ("Let customers cancel an order", "story", "Priya Nair", 5, 3, 25, 20, 13), ("Write down how to restore the database", "task", "Sam Whitlock", 2, 2, 22, 18, 15),
    ("Send an email when an order is late", "story", "Priya Nair", 3, 2, 20, 14, 9), ("Order page fails without a phone number", "bug", "You", 1, 4, 12, 11, 10),
    ("Pay with a voucher", "story", "You", 8, 3, 18, 6, None), ("Database text is built from the search field", "bug", "You", 2, 4, 6, 2, None), ("Load test for the holiday sale", "task", "Sam Whitlock", 3, 3, 9, 4, None),
    ("Wish list that can be shared", "story", "", 5, 2, 8, None, None), ("Replace the old payment library", "task", "Lena Ortiz", 5, 3, 7, None, None), ("Dark theme for the shop", "story", "", 3, 1, 5, None, None), ("Total is wrong after removing an item", "bug", "Priya Nair", 2, 3, 3, None, None),
)
FILES = {  # invented code with typical mistakes, for the scanner that is built in
    "shop/search.py": 'def find(db, words):\n    return db.execute(f"SELECT * FROM products WHERE name LIKE \'%{words}%\'").fetchall()\n',  # astraforge-ignore: python-sql-text this is the example of a mistake
    "shop/payment.py": "import requests\n\n\ndef pay(order):\n    return requests.post(order.bank, json=order.data, verify=False)\n",  # astraforge-ignore: python-tls this is the example of a mistake
    "shop/export.py": "import subprocess\n\n\ndef export(name):\n    subprocess.run('zip out.zip ' + name, shell=True)\n",  # astraforge-ignore: python-shell this is the example of a mistake
    "shop/tokens.py": "import hashlib\n\n\ndef mark(text):\n    return hashlib.md5(text.encode()).hexdigest()\n",  # astraforge-ignore: python-weak-hash this is the example of a mistake
    ".github/workflows/release.yml": "name: Release\non: push\npermissions: write-all\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n",
}
FIXED = {**FILES, "shop/search.py": 'def find(db, words):\n    return db.execute("SELECT * FROM products WHERE name LIKE ?", (f"%{words}%",)).fetchall()\n',
         "shop/payment.py": "import requests\n\n\ndef pay(order):\n    return requests.post(order.bank, json=order.data, timeout=20)\n",
         "shop/tokens.py": FILES["shop/tokens.py"].replace("hexdigest()", "hexdigest()  # astraforge-ignore: python-weak-hash only a short name for a file")}
del FIXED["shop/export.py"]
TESTS = '<testsuite name="shop"><testcase name="{0}-1 shows the delivery date"/><testcase name="{0}-3 tax for books"/><testcase name="{0}-10 order without a phone number"/><testcase name="{0}-11 pay with a voucher"><failure message="Expected 40.00, got 50.00"/></testcase></testsuite>'


def key(team: str) -> str:
    return f"example:{team}"


def there(app, team: str) -> dict | None:
    kept = app.db.setting(key(team))
    return json.loads(kept) if kept else None


def add(app) -> dict:
    """Needs the right to manage projects, scans and applications in one team."""
    team = access.team_for_new("work.manage", None)
    for right in ("scan.run", "application.manage", "work.edit"):
        access.require(right, team)
    if there(app, team):
        raise Conflict("The example is already there.")
    now, today, me = time.time(), datetime.date.today(), access.current().name
    owner = lambda name: me if name == "You" else name  # noqa: E731
    shop = app.applications.save({"name": "Online shop (example)", "team": team, "repositories": [REPO], "importance": 3, "description": "Invented, to look around in."})["id"]
    project = app.projects.create({"name": NAME, "team": team, "application": shop})["id"]
    made = [app.projects.add_task(project, {"title": t[0], "type": t[1], "owner": owner(t[2]), "points": t[3], "priority": t[4], "stage": 0 if t[6] is None else 3 if t[7] is not None else 1,
                                            "due": (today + datetime.timedelta(days=4)).isoformat() if t[0].startswith("Pay with") else ""})["id"] for t in TICKETS]
    code = app.db.one("SELECT code FROM projects WHERE id=?", project)["code"]
    sprint = app.planning.add(project, {"name": "Holiday sale", "goal": "Vouchers work, and nothing breaks under load", "starts": (today - datetime.timedelta(days=6)).isoformat(), "ends": (today + datetime.timedelta(days=8)).isoformat(), "capacity": 20})["id"]
    for n in (8, 9, 10, 11, 12, 16):
        app.planning.place(made[n], sprint, None)
    app.planning.start(sprint)
    app.tickets.comment(made[10], "The total is wrong when a voucher is larger than the order. See the failed test.")
    app.tickets.comment(made[11], f"Astra Cops found this one. The branch fix/search has the change. Compare it with main in {REPO}.")
    scans = [app.cops._store(REPO, branch, commit, scan_files([(p, t.encode()) for p, t in files.items()], False), team) for branch, commit, files in (("main", MAIN, FILES), ("fix/search", FIX, FIXED))]
    tests = app.quality.add({"repo": REPO, "commit": MAIN, "branch": "main", "name": "Shop tests", "team": team, "text": TESTS.format(code)})["id"]
    with app.db.write() as db:  # gives the invented work a past, so that the reports have something to show
        for (*_, born, began, done), task in zip(TICKETS, made):
            db.execute("UPDATE tasks SET created=? WHERE id=?", (now - born * DAY, task))
            first = db.execute("SELECT * FROM task_moves WHERE task_id=? ORDER BY time LIMIT 1", (task,)).fetchone()
            db.execute("DELETE FROM task_moves WHERE task_id=?", (task,))
            steps = [(born, None, 0)] + ([(began, 0, 1)] if began is not None else []) + ([(done, 1, 3)] if done is not None else [])
            for n, (ago, before, after) in enumerate(steps):
                db.execute("INSERT INTO task_moves(id,project_id,task_id,time,person_id,from_state,to_state,from_category,to_category,points) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (f"{task[:30]}{n:02d}", project, task, now - ago * DAY, first["person_id"], None if before is None else f"s{before}", f"s{after}", before, after, first["points"]))
        db.execute("UPDATE issues SET first_seen=? WHERE team_id=? AND repo=?", (now - 6 * DAY, team, REPO))
        db.execute("INSERT INTO settings VALUES(?,?)", (key(team), json.dumps({"project": project, "application": shop, "scans": scans, "test": tests})))
        log(db, "example.added", NAME, team=team, item=project)
    with access.acting_as(access.SYSTEM):
        app.jobs.add("measures.count", {"again": True}, once=f"measures.example:{project}")
    return {"project": project, "before": scans[0], "after": scans[1]}


def remove(app) -> None:
    """Removes only what the example made. Work that someone added to its project goes with it, so the screen says that."""
    team = access.team_for_new("work.manage", None)
    kept = there(app, team)
    if not kept:
        raise AppError("There is no example.")
    for right in ("scan.run", "application.manage"):
        access.require(right, team)
    with app.db.write() as db:
        db.execute("DELETE FROM projects WHERE id=? AND team_id=?", (kept["project"], team))
        db.execute("DELETE FROM test_runs WHERE team_id=? AND repo=?", (team, REPO))
        db.execute("DELETE FROM issues WHERE team_id=? AND repo=?", (team, REPO))
        db.execute("DELETE FROM scans WHERE team_id=? AND repo=?", (team, REPO))
        db.execute("DELETE FROM repo_branches WHERE team_id=? AND repo=?", (team, REPO))
        db.execute("DELETE FROM application_repos WHERE application_id=?", (kept["application"],))
        db.execute("DELETE FROM applications WHERE id=? AND team_id=?", (kept["application"], team))
        db.execute("DELETE FROM settings WHERE key=?", (key(team),))
        db.execute("DELETE FROM daily_totals WHERE team_id=? AND project_id=?", (team, kept["project"]))
        log(db, "example.removed", NAME, team=team)
    with access.acting_as(access.SYSTEM):
        app.jobs.add("measures.count", {"again": True}, once=f"measures.example:{kept['project']}:removed")


def steps(app) -> dict:
    """The first steps, by what this person may do, and which of them are done."""
    person, db, found = access.current(), app.db, []

    def step(right: str, name: str, title: str, text: str, to: str, done: bool) -> None:
        if person.can(right):
            found.append({"id": name, "title": title, "text": text, "to": to, "done": done})

    def has(table: str, right: str, more: str = "1=1") -> bool:
        where, teams = access.only(right)
        return bool(db.one(f"SELECT 1 AS x FROM {table} WHERE {where} AND {more} LIMIT 1", *teams))  # astraforge-ignore: python-sql-text fixed names of tables and our own text with ? marks
    managed = person.teams("work.manage")
    team = access.PERSONAL_TEAM if person.id == access.LOCAL_PERSON.id else next(iter(managed)) if len(managed) == 1 and access.EVERYWHERE not in managed else ""
    example = there(app, team) if team else None
    may = bool(team) and all(person.can(r, team) for r in ("scan.run", "application.manage", "work.edit"))
    if db.shared:
        step("org.manage", "teams", "Make your teams", "Add teams, then invite people or connect your company sign-in.", "teams", bool(db.one("SELECT 1 AS x FROM teams LIMIT 1")))
    step("work.manage", "project", "Make a project", "A project has a board, sprints and tickets.", "orchestrator", has("projects", "work.read", "name NOT LIKE 'Example:%'"))
    step("model.manage", "model", "Add an AI model", "Your own key, your ChatGPT plan, or a model on this computer. You can also work without one.", "models", has("models", "model.read"))
    step("connection.manage", "connection", "Connect your code", "GitHub, GitLab or Azure Repos. Then you can scan a branch.", "connections", has("connections", "connection.read"))
    step("scan.run", "scan", "Scan a branch", "See risky code, stored secrets and vulnerable packages.", "cops", has("scans", "scan.read", "repo<>'example/online-shop'"))
    return {"steps": found, "example": bool(example), "project": example and example["project"], "before": example and example["scans"][0], "after": example and example["scans"][1], "may": may}
