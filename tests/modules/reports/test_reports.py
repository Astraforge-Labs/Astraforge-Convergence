# SPDX-License-Identifier: AGPL-3.0-only
"""Totals are compared with a second, simple calculation in Python over the same invented data."""

from tests.modules import need

need("reports")

import datetime
import random
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from astraforge import access, db, modules
from astraforge.access import EVERYWHERE
from astraforge.db import new_id
from astraforge.errors import AppError, NotFound
from astraforge.modules.reports.measures import DAY, MEASURES
from tests.test_people import PeopleCase

NOW = 1798000000.0  # a fixed day, so that nothing depends on the clock
TODAY = datetime.datetime.fromtimestamp(NOW, datetime.UTC).date()


class MeasureCase(PeopleCase):
    def setUp(self):
        super().setUp()
        self.dice = random.Random(7)
        self.measures = self.app.part("reports")

    def fill(self, team, tasks=30, days=60):
        """A team with tickets, issues, releases and test results, straight into the tables."""
        dice, start = self.dice, NOW - days * DAY
        project, moves, issues, releases, runs = new_id(), [], [], [], []
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute(
                "INSERT INTO projects(id,team_id,name,created) VALUES(?,?,?,?)",
                (project, team, "P" + project[:6], start),
            )
            for n in range(tasks):
                task, at, state = new_id(), start + dice.random() * days * DAY * 0.8, None
                db.execute(
                    "INSERT INTO tasks(id,project_id,number,title,stage,position,created,updated) VALUES(?,?,?,?,0,?,?,?)",
                    (task, project, n + 1, f"T{n}", n, at, at),
                )
                for _ in range(dice.randint(1, 6)):
                    to = 0 if state is None else dice.choice([c for c in range(4) if c != state])
                    moves.append((task, at, state, to, dice.randint(0, 8)))
                    db.execute(
                        "INSERT INTO task_moves(id,project_id,task_id,time,person_id,from_state,to_state,from_category,to_category,points) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (new_id(), project, task, at, "p", "x", "y", state, to, moves[-1][4]),
                    )
                    state, at = to, at + dice.random() * 9 * DAY
            for _ in range(20):
                seen = start + dice.random() * days * DAY
                fixed = seen + dice.random() * 20 * DAY if dice.random() < 0.5 else None
                fixed = fixed if fixed and fixed < NOW else None
                due, joined = (
                    (
                        datetime.datetime.fromtimestamp(seen, datetime.UTC).date()
                        + datetime.timedelta(days=dice.choice([3, 30]))
                    ).isoformat(),
                    "x" if dice.random() < 0.2 else None,
                )
                issues.append((seen, fixed, due, joined))
                db.execute(
                    """INSERT INTO issues(id,team_id,repo,mark,fingerprint,tool,rule,type,severity,title,advice,path,line,numbers,package,state,first_seen,last_seen,due,fixed_at,joined_to)
                              VALUES(?,?,'o/r',?,'f','t','r','code',2,'T','','p',1,'','',?,?,?,?,?,?)""",
                    (new_id(), team, new_id(), "fixed" if fixed else "open", seen, seen, due, fixed, joined),
                )
            for _ in range(15):
                end, state, fast = (
                    start + dice.random() * days * DAY,
                    dice.choice(["done", "done", "failed", "waiting"]),
                    int(dice.random() < 0.2),
                )
                end = min(end, NOW - 1)
                releases.append((end, state, fast))
                db.execute(
                    "INSERT INTO releases(id,team_id,environment_id,repo,commit_id,version,state,emergency,reason,problems,approved,asked_by,asked_name,created,finished) VALUES(?,?,'e','o/r','c','1',?,?,'','[]','[]','a','A',?,?)",
                    (new_id(), team, state, fast, end, end if state != "waiting" else None),
                )
            for _ in range(10):
                at, good, bad = start + dice.random() * days * DAY, dice.randint(0, 9), dice.randint(0, 9)
                runs.append((at, good, bad))
                db.execute(
                    "INSERT INTO test_runs(id,team_id,repo,commit_id,branch,name,passed,failed,skipped,created) VALUES(?,?,'o/r','c','main','n',?,?,0,?)",
                    (new_id(), team, good, bad, at),
                )
        return {"project": project, "moves": moves, "issues": issues, "releases": releases, "runs": runs}

    @staticmethod
    def by_hand(data, first, last):
        """The same measures for one period, calculated in the plainest way."""
        a, b = (
            datetime.datetime.combine(d, datetime.time(), datetime.UTC).timestamp()
            for d in (first, last + datetime.timedelta(days=1))
        )
        moves, inside = data["moves"], lambda t: t is not None and a <= t < b
        done = [m for m in moves if inside(m[1]) and m[3] == 3 and m[2] != 3]
        started = [
            (m[1] - min(s[1] for s in moves if s[0] == m[0] and s[3] == 1 and s[1] <= m[1])) / DAY
            for m in done
            if any(s[0] == m[0] and s[3] == 1 and s[1] <= m[1] for s in moves)
        ]
        state = {}
        for m in sorted((m for m in moves if m[1] < b), key=lambda m: m[1]):
            state[m[0]] = m[3]
        issues = [i for i in data["issues"] if not i[3]]
        fixed, still = (
            [i for i in issues if inside(i[1])],
            [i for i in issues if i[0] < b and (i[1] is None or i[1] >= b)],
        )
        ended = [r for r in data["releases"] if r[1] != "waiting" and inside(r[0])]
        runs = [r for r in data["runs"] if inside(r[0])]
        rate = lambda part, whole, by=1: part / whole * by if whole else None
        return {
            "added": sum(inside(m[1]) and m[2] is None for m in moves),
            "done": len(done),
            "points": sum(m[4] for m in done),
            "days_to_done": rate(sum(started), len(started)),
            "open": sum(s < 3 for s in state.values()),
            "running": sum(s in (1, 2) for s in state.values()),
            "issues_new": sum(inside(i[0]) for i in issues),
            "issues_fixed": len(fixed),
            "days_to_fix": rate(sum((i[1] - i[0]) / DAY for i in fixed), len(fixed)),
            "issues_open": len(still),
            "issues_late": sum(i[2] < last.isoformat() for i in still),
            "releases": sum(r[1] == "done" for r in ended),
            "failed_releases": rate(sum(r[1] == "failed" for r in ended), len(ended), 100),
            "emergencies": sum(r[2] for r in ended),
            "failed_tests": rate(sum(r[2] for r in runs), sum(r[1] + r[2] for r in runs), 100),
        }

    def count(self):
        with access.acting_as(access.SYSTEM):
            self.measures.count(NOW, again=True)

    def read(self, who, **q):
        with access.acting_as(who):
            return self.measures.read(
                {
                    "until": TODAY.isoformat(),
                    "since": (TODAY - datetime.timedelta(days=60)).isoformat(),
                    "measures": ",".join(MEASURES),
                    **q,
                }
            )


class MeasureTests(MeasureCase):
    def compare(self, found, data):
        first, last = datetime.date.fromisoformat(found["since"]), datetime.date.fromisoformat(found["until"])
        for s in found["series"]:
            ends = [datetime.date.fromisoformat(p["at"]) for p in s["points"]] + [last + datetime.timedelta(days=1)]
            for (a, b), value in [
                *zip(zip(ends, (e - datetime.timedelta(days=1) for e in ends[1:])), (p["value"] for p in s["points"])),
                ((first, last), s["total"]),
            ]:
                right = self.by_hand(data, a, b)[s["measure"]]
                with self.subTest(s["measure"], a=a, b=b):
                    self.assertEqual(value is None, right is None)
                    if right is not None:
                        self.assertAlmostEqual(value, right, delta=0.0051)

    def test_every_measure_equals_the_source(self):
        red, blue = self.fill(self.red), self.fill(self.blue)
        self.count()
        lead = self.person("Lead", ("app_lead", self.red), ("app_lead", self.blue))
        both = {k: red[k] + blue[k] for k in ("moves", "issues", "releases", "runs")}
        for by in ("day", "week", "month"):
            self.compare(self.read(lead, by=by), both)
            self.compare(self.read(lead, by=by, scope=f"team:{self.red}"), red)
        only = self.read(lead, scope=f"project:{red['project']}")
        self.assertEqual(
            {s["measure"] for s in only["series"]}, {"added", "done", "points", "open", "running", "days_to_done"}
        )
        self.compare(only, red)
        with access.acting_as(lead):
            rows = self.measures.split(
                {
                    "measure": "done",
                    "until": TODAY.isoformat(),
                    "since": (TODAY - datetime.timedelta(days=60)).isoformat(),
                }
            )["rows"]
        self.assertEqual(
            sum(r["value"] for r in rows), next(s["total"] for s in self.read(lead)["series"] if s["measure"] == "done")
        )

    def test_counting_again_changes_nothing(self):
        self.fill(self.red)
        self.count()
        read = lambda: self.app.db.rows("SELECT * FROM daily_totals ORDER BY 1,2,3,4")
        with access.acting_as(access.SYSTEM):
            before = read()
            self.measures.count(NOW)
            self.assertEqual(read(), before)
            self.count()
            self.assertEqual(read(), before)

    def test_nobody_sees_a_number_beyond_their_rights(self):
        red, blue = self.fill(self.red), self.fill(self.blue)
        self.count()
        for n in range(4):
            self.person(f"R{n}", ("developer", self.red))
        manager = self.person("Mia", ("executive", self.red))
        self.compare(self.read(manager), red)
        with access.acting_as(manager):
            self.assertEqual([t["id"] for t in self.measures.scopes()["teams"]], [self.red])
            self.assertEqual(
                self.measures.scopes()["projects"], []
            )  # the name of a project is already more than a total
            for scope in (
                f"team:{self.blue}",
                f"project:{red['project']}",
                f"project:{blue['project']}",
                "team:none",
                "division:none",
            ):
                with self.subTest(scope), self.assertRaises(NotFound):
                    self.measures.read({"scope": scope})
            for bad in ({"scope": "x"}, {"since": "soon"}, {"measures": "salary"}, {"since": "2020-01-01"}):
                with self.subTest(bad), self.assertRaises(AppError):
                    self.measures.read(bad)
        admin = self.person("Ada", ("platform_admin", EVERYWHERE))
        self.assertEqual(
            {s["total"] for s in self.read(admin)["series"]} - {None}, {0}
        )  # looking after the app gives no view of the work

    def test_small_teams_are_hidden_and_cannot_be_worked_out(self):
        division = self.people.add_division("Bank")["id"]
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("UPDATE teams SET division_id=? WHERE id=?", (division, self.red))
        red, _ = self.fill(self.red), self.fill(self.blue)
        self.count()
        for n in range(4):
            self.person(f"R{n}", ("developer", self.red))
        self.person("Only", ("developer", self.blue))
        boss = self.person("Boss", ("executive", EVERYWHERE))
        found = self.read(boss)
        self.assertEqual(found["hidden"], 1)
        self.compare(found, red)
        self.compare(self.read(boss, scope=f"division:{division}"), red)
        with access.acting_as(boss):
            with self.assertRaisesRegex(AppError, "fewer than 4"):
                self.measures.read({"scope": f"team:{self.blue}"})
            rows = {r["team"] for r in self.measures.split({"measure": "done"})["rows"]}
            self.assertTrue("Red" in rows and "Blue" not in rows)
        member = self.person("Bea", ("developer", self.blue))  # sees every ticket of the team anyway
        self.assertEqual(self.read(member)["hidden"], 0)

    def test_a_shared_dashboard_shows_everyone_their_own_numbers(self):
        self.fill(self.red)
        self.count()
        one, two, other = (
            self.person("One", ("app_lead", self.red)),
            self.person("Two", ("developer", self.red)),
            self.person("Other", ("developer", self.blue)),
        )
        with access.acting_as(one):
            board = self.measures.save_dashboard({"name": "Weekly", "items": ["done", "made-up"], "share": self.red})[
                "id"
            ]
            for bad in (
                {"name": "", "items": ["done"]},
                {"name": "x", "items": []},
                {"name": "x", "items": ["done"], "share": self.blue},
                {"name": "x", "items": ["done"], "share": EVERYWHERE},
            ):
                with self.subTest(bad), self.assertRaises(AppError):
                    self.measures.save_dashboard(bad)
        with access.acting_as(two):
            self.assertEqual(
                [(d["name"], d["own"], d["items"]) for d in self.measures.dashboards()], [("Weekly", False, ["done"])]
            )
            for change in (
                lambda: self.measures.save_dashboard({"name": "Mine", "items": ["done"]}, board),
                lambda: self.measures.remove_dashboard(board),
            ):
                with self.assertRaises(NotFound):
                    change()
        with access.acting_as(other):
            self.assertEqual(self.measures.dashboards(), [])

    def test_the_switch_and_the_example(self):
        self.app.updates.set_feature("dashboards", "off")
        with access.acting_as(self.person("Ina", ("developer", self.red))):
            self.assertEqual(self.measures.scopes()["teams"], [])

    def test_a_hundred_teams_load_in_under_two_seconds(self):
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            day = int(NOW // DAY)
            for n in range(100):
                team = new_id()
                db.execute("INSERT INTO teams(id,name,created) VALUES(?,?,?)", (team, f"Team {n}", NOW))
                db.executemany(
                    "INSERT INTO daily_totals VALUES(?,?,?,?,?,?)",
                    [(day - d, team, "", m, 3.0, 5) for d in range(120) for m in MEASURES],
                )
        dev = self.person("Dev", ("app_lead", EVERYWHERE))
        started = time.perf_counter()
        with access.acting_as(dev):
            self.measures.scopes()
        found = self.read(dev, measures="done,points,added,open")
        with access.acting_as(dev):
            self.measures.split({"measure": "done"})
        self.assertLess(time.perf_counter() - started, 2)
        self.assertGreaterEqual(found["teams"], 102)


class EarlyCopyTests(unittest.TestCase):
    def test_tables_from_an_early_copy_keep_their_rows(self):
        """Before there were modules, the core made these tables."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            with patch.object(modules, "active", lambda: ()):
                db.Database(Path(folder))
            with closing(sqlite3.connect(Path(folder) / "astraforge.sqlite3")) as old:
                old.executescript(
                    "CREATE TABLE daily_totals(day INTEGER NOT NULL, team_id TEXT NOT NULL, project_id TEXT NOT NULL, measure TEXT NOT NULL, value REAL NOT NULL, n INTEGER NOT NULL, PRIMARY KEY(team_id, measure, day, project_id)); CREATE INDEX daily_totals_by_day ON daily_totals(day);"
                    "CREATE TABLE dashboards(id TEXT PRIMARY KEY, person_id TEXT NOT NULL, team_id TEXT NOT NULL, name TEXT NOT NULL, items TEXT NOT NULL, created REAL NOT NULL); INSERT INTO dashboards VALUES('d','local','','Old board','[]',1);"
                )
            self.assertEqual(db.Database(Path(folder)).one("SELECT name FROM dashboards")["name"], "Old board")
