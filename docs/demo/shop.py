# SPDX-License-Identifier: AGPL-3.0-only
"""A demonstration of AstraForge with a small online shop. It is not part of the app.

    python docs/demo/shop.py

This starts AstraForge with an own, empty workspace in a temporary folder and fills it with tickets, two scans, tests and
six weeks of history. Everything is invented. Your own workspace is not opened. The folder is removed when you stop.
Use --folder NAME to keep it. For your own demonstration, change the lists below.
"""

from __future__ import annotations

import argparse
import datetime
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the AstraForge of this repository

from astraforge import access
from astraforge.cops import scan_files

NAME, REPO, DAY = "Online shop", "example/online-shop", 86400
MAIN, FIX = "1a2b3c4d" * 5, "5e6f7a8b" * 5
# (title, kind, owner, points, priority, days ago it was made, days ago it started, days ago it was done)
TICKETS = (
    ("Show the delivery date before payment", "story", "You", 5, 3, 41, 38, 33),
    ("Remember the basket for 30 days", "story", "Lena Ortiz", 3, 2, 41, 37, 34),
    ("Receipt shows the wrong tax for books", "bug", "Sam Whitlock", 2, 4, 36, 36, 35),
    ("Search finds words with a typing mistake", "story", "Lena Ortiz", 8, 2, 34, 31, 24),
    ("Move pictures to a separate storage", "task", "Sam Whitlock", 5, 1, 32, 28, 22),
    ("Checkout is slow with more than 20 items", "bug", "You", 3, 3, 27, 26, 21),
    ("Let customers cancel an order", "story", "Priya Nair", 5, 3, 25, 20, 13),
    ("Write down how to restore the database", "task", "Sam Whitlock", 2, 2, 22, 18, 15),
    ("Send an email when an order is late", "story", "Priya Nair", 3, 2, 20, 14, 9),
    ("Order page fails without a phone number", "bug", "You", 1, 4, 12, 11, 10),
    ("Pay with a voucher", "story", "You", 8, 3, 18, 6, None),
    ("Database text is built from the search field", "bug", "You", 2, 4, 6, 2, None),
    ("Load test for the holiday sale", "task", "Sam Whitlock", 3, 3, 9, 4, None),
    ("Wish list that can be shared", "story", "", 5, 2, 8, None, None),
    ("Replace the old payment library", "task", "Lena Ortiz", 5, 3, 7, None, None),
    ("Dark theme for the shop", "story", "", 3, 1, 5, None, None),
    ("Total is wrong after removing an item", "bug", "Priya Nair", 2, 3, 3, None, None),
)
FILES = {  # invented code with typical mistakes, for the scanner that is built in
    "shop/search.py": "def find(db, words):\n    return db.execute(f\"SELECT * FROM products WHERE name LIKE '%{words}%'\").fetchall()\n",  # astraforge-ignore: python-sql-text this is the example of a mistake
    "shop/payment.py": "import requests\n\n\ndef pay(order):\n    return requests.post(order.bank, json=order.data, verify=False)\n",  # astraforge-ignore: python-tls this is the example of a mistake
    "shop/export.py": "import subprocess\n\n\ndef export(name):\n    subprocess.run('zip out.zip ' + name, shell=True)\n",  # astraforge-ignore: python-shell this is the example of a mistake
    "shop/tokens.py": "import hashlib\n\n\ndef mark(text):\n    return hashlib.md5(text.encode()).hexdigest()\n",  # astraforge-ignore: python-weak-hash this is the example of a mistake
    ".github/workflows/release.yml": "name: Release\non: push\npermissions: write-all\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n",
}
FIXED = {
    **FILES,
    "shop/search.py": 'def find(db, words):\n    return db.execute("SELECT * FROM products WHERE name LIKE ?", (f"%{words}%",)).fetchall()\n',
    "shop/payment.py": "import requests\n\n\ndef pay(order):\n    return requests.post(order.bank, json=order.data, timeout=20)\n",
    "shop/tokens.py": FILES["shop/tokens.py"].replace(
        "hexdigest()", "hexdigest()  # astraforge-ignore: python-weak-hash only a short name for a file"
    ),
}
del FIXED["shop/export.py"]
TESTS = '<testsuite name="shop"><testcase name="{0}-1 shows the delivery date"/><testcase name="{0}-3 tax for books"/><testcase name="{0}-10 order without a phone number"/><testcase name="{0}-11 pay with a voucher"><failure message="Expected 40.00, got 50.00"/></testcase></testsuite>'


def fill(app, team: str = access.PERSONAL_TEAM) -> dict:
    """Uses the same services as real work, so that it shows what the app really does."""
    now, today, me = time.time(), datetime.date.today(), access.current().name
    owner = lambda name: me if name == "You" else name
    shop = app.applications.save(
        {
            "name": "Online shop",
            "team": team,
            "repositories": [REPO],
            "importance": 3,
            "description": "Invented, to look around in.",
        }
    )["id"]
    project = app.projects.create({"name": NAME, "team": team, "application": shop})["id"]
    made = [
        app.projects.add_task(
            project,
            {
                "title": t[0],
                "type": t[1],
                "owner": owner(t[2]),
                "points": t[3],
                "priority": t[4],
                "stage": 0 if t[6] is None else 3 if t[7] is not None else 1,
                "due": (today + datetime.timedelta(days=4)).isoformat() if t[0].startswith("Pay with") else "",
            },
        )["id"]
        for t in TICKETS
    ]
    code = app.db.one("SELECT code FROM projects WHERE id=?", project)["code"]
    sprint = app.planning.add(
        project,
        {
            "name": "Holiday sale",
            "goal": "Vouchers work, and nothing breaks under load",
            "starts": (today - datetime.timedelta(days=6)).isoformat(),
            "ends": (today + datetime.timedelta(days=8)).isoformat(),
            "capacity": 20,
        },
    )["id"]
    for n in (8, 9, 10, 11, 12, 16):
        app.planning.place(made[n], sprint, None)
    app.planning.start(sprint)
    app.tickets.comment(made[10], "The total is wrong when a voucher is larger than the order. See the failed test.")
    app.tickets.comment(
        made[11], f"Astra Cops found this one. The branch fix/search has the change. Compare it with main in {REPO}."
    )
    scans = [
        app.cops._store(REPO, branch, commit, scan_files([(p, t.encode()) for p, t in files.items()], False), team)
        for branch, commit, files in (("main", MAIN, FILES), ("fix/search", FIX, FIXED))
    ]
    app.quality.add(
        {"repo": REPO, "commit": MAIN, "branch": "main", "name": "Shop tests", "team": team, "text": TESTS.format(code)}
    )
    with app.db.write() as db:  # gives the invented work a past, so that the reports have something to show
        for (*_, born, began, done), task in zip(TICKETS, made):
            db.execute("UPDATE tasks SET created=? WHERE id=?", (now - born * DAY, task))
            first = db.execute("SELECT * FROM task_moves WHERE task_id=? ORDER BY time LIMIT 1", (task,)).fetchone()
            db.execute("DELETE FROM task_moves WHERE task_id=?", (task,))
            steps = (
                [(born, None, 0)]
                + ([(began, 0, 1)] if began is not None else [])
                + ([(done, 1, 3)] if done is not None else [])
            )
            for n, (ago, before, after) in enumerate(steps):
                db.execute(
                    "INSERT INTO task_moves(id,project_id,task_id,time,person_id,from_state,to_state,from_category,to_category,points) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        f"{task[:30]}{n:02d}",
                        project,
                        task,
                        now - ago * DAY,
                        first["person_id"],
                        None if before is None else f"s{before}",
                        f"s{after}",
                        before,
                        after,
                        first["points"],
                    ),
                )
        db.execute("UPDATE issues SET first_seen=? WHERE team_id=? AND repo=?", (now - 6 * DAY, team, REPO))
    if "reports" in app.parts:
        app.part("reports").count(again=True)  # its days are in the past
    return {"project": project, "before": scans[0], "after": scans[1]}


def main() -> int:
    given = argparse.ArgumentParser(description="AstraForge with an invented online shop")
    given.add_argument("--folder", type=Path, help="keep the demonstration in this new folder")
    given.add_argument("--port", type=int, default=7321)
    given.add_argument("--no-browser", action="store_true")
    args = given.parse_args()
    if args.folder and args.folder.exists() and any(args.folder.iterdir()):
        print(f"{args.folder} is not empty. Choose a new folder.", file=sys.stderr)
        return 1
    from astraforge import server

    with tempfile.TemporaryDirectory(prefix="astraforge-demo-", ignore_cleanup_errors=True) as temporary:
        os.environ.pop("ASTRAFORGE_DATABASE", None)  # never the database of a server
        folder = (args.folder or Path(temporary)).resolve()
        os.environ["ASTRAFORGE_DATA"] = str(folder)  # `serve` opens the same one
        app = server.App(folder)
        with access.acting_as(access.LOCAL_PERSON):
            fill(app)
        app.db.close()
        print("This is a demonstration. Everything in it is invented.")
        return server.serve(args.port, not args.no_browser)


if __name__ == "__main__":
    sys.exit(main())
