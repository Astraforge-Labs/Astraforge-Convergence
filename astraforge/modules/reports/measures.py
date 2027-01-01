# SPDX-License-Identifier: AGPL-3.0-only
"""Measures with a written definition, kept as one total for each day, project and team.

There is no measure for a single person, on purpose. Totals of a small team are hidden, because they would say something about each member.
"""

from __future__ import annotations

import datetime
import json
import time

from ... import access
from ...db import Database, new_id
from ...errors import AppError, NotFound
from ...history import log
from ...home import SMALL  # a team needs this many active members before others see its numbers

DAY = 86400
BACK = 365
ZERO = datetime.date(1970, 1, 1).toordinal()
NONE, CHUNK = "''", 14
FRESH = 2  # days that are counted again; older days never change
# id: (name, kind, better, definition). flow = add up; stock = the last value of a period; share = first part by both parts; average = sum by count
MEASURES = {
    "added": ("Tickets added", "flow", "", "Tickets that were created on that day, also imported ones."),
    "done": (
        "Tickets done",
        "flow",
        "up",
        "Moves of a ticket into a state of the category Completed. A ticket that is opened again and finished again counts twice.",
    ),
    "points": ("Points done", "flow", "up", "The points of these tickets at the moment when they were finished."),
    "open": ("Open tickets", "stock", "", "Tickets outside the category Completed at the end of the day."),
    "running": (
        "Tickets in progress",
        "stock",
        "down",
        "Tickets in the categories In progress and Resolved at the end of the day.",
    ),
    "days_to_done": (
        "Days from start to done",
        "average",
        "down",
        "For each finished ticket, the days between its first move into In progress and the move into Completed. Tickets that skipped In progress are left out.",
    ),
    "issues_new": (
        "Security issues found",
        "flow",
        "",
        "Issues that were first seen on that day on the main branch. Joined issues count once.",
    ),
    "issues_fixed": ("Security issues fixed", "flow", "up", "Issues that a complete scan no longer found."),
    "issues_open": (
        "Open security issues",
        "stock",
        "down",
        "Open issues at the end of the day. Accepted ones are not open.",
    ),
    "issues_late": ("Issues past the deadline", "stock", "down", "Open issues whose deadline was before that day."),
    "days_to_fix": (
        "Days to fix an issue",
        "average",
        "down",
        "Days between the first sight of an issue and the scan that no longer found it.",
    ),
    "releases": ("Releases", "flow", "up", "Releases that finished well, in all environments."),
    "failed_releases": ("Failed releases", "share", "down", "Failed releases as a part of all finished releases."),
    "emergencies": ("Emergency releases", "flow", "down", "Releases that used the emergency path."),
    "failed_tests": (
        "Failed tests",
        "share",
        "down",
        "Failed tests as a part of all passed and failed tests in the results that arrived on that day.",
    ),
}
SECURITY = {"issues_new", "issues_fixed", "issues_open", "issues_late", "days_to_fix"}
RELEASES = {"releases", "failed_releases", "emergencies"}
# A total needs the right for totals of its area, or the right to see what it counts
AREAS = {
    "work": ("report.read", "work.read"),
    "security": ("report.security", "scan.read"),
    "release": ("report.release", "pipeline.read"),
}
FOR_PROJECTS = {"added", "done", "points", "open", "running", "days_to_done"}
VIEWS = [  # the five standard dashboards
    {"id": "delivery", "name": "Delivery", "items": ["done", "points", "added", "open"]},
    {"id": "flow", "name": "Flow of work", "items": ["running", "days_to_done", "open", "done"]},
    {
        "id": "security",
        "name": "Security",
        "items": ["issues_open", "issues_late", "issues_new", "issues_fixed", "days_to_fix"],
    },
    {"id": "releases", "name": "Releases", "items": ["releases", "failed_releases", "emergencies"]},
    {"id": "quality", "name": "Quality", "items": ["failed_tests", "issues_open", "days_to_done", "failed_releases"]},
]


def day_of(text) -> datetime.date:
    try:
        return datetime.date.fromisoformat(str(text))
    except ValueError:
        raise AppError("Enter a real date.") from None


def area(measure: str) -> str:
    return "security" if measure in SECURITY else "release" if measure in RELEASES else "work"


class Measures:
    def __init__(self, db: Database, jobs):
        self.db, self.jobs, self.allowed = db, jobs, lambda: lambda team: True
        jobs.every("measures.count", 3600, lambda payload, job: self.count(again=bool(payload.get("again"))))

    # -- counting -----------------------------------------------------------------------
    def count(self, now: float | None = None, again: bool = False) -> dict:
        """Counts today and the days before it. The first time, and when someone asks for it, it goes back a year."""
        now = now or time.time()
        today = int(now // DAY)
        last = self.db.one("SELECT max(day) AS day FROM daily_totals")["day"]
        first = max(today - BACK, min(today - FRESH, last + 1) if last and not again else self._oldest(today))
        rows = self._flows(first, today) + self._stocks(first, today)
        rows.sort(key=lambda r: r[0])
        at = 0
        for start in range(first, today + 1, CHUNK):  # small writes, so that nobody has to wait for the whole year
            end = min(start + CHUNK, today + 1)
            until = next((n for n in range(at, len(rows)) if rows[n][0] >= end), len(rows))
            with self.db.write() as db:
                db.execute("DELETE FROM daily_totals WHERE day>=? AND day<?", (start, end))
                db.executemany("INSERT INTO daily_totals VALUES(?,?,?,?,?,?)", rows[at:until])
            at = until
        return {"days": today - first + 1}

    small = SMALL

    def open_to(self, names) -> list[str]:
        """Those that this person may see for at least one team. The others would only be a wrong zero."""
        able = {a: bool(self._teams(a)[0]) for a in AREAS}
        return [m for m in names if able[area(m)]]

    @staticmethod
    def better(measure: str) -> str:
        """up, down, or nothing when neither is good by itself."""
        return MEASURES[measure][2]

    def _oldest(self, today: int) -> int:
        """The first day with anything to count, at most a year ago. A new server has nothing, and is ready at once."""
        with self.db.read() as db:
            times = [
                db.execute(
                    f"SELECT min({column}) AS at FROM {table}"  # astraforge-ignore: python-sql-text fixed names from this line
                ).fetchone()["at"]
                for table, column in (
                    ("task_moves", "time"),
                    ("issues", "first_seen"),
                    ("releases", "finished"),
                    ("test_runs", "created"),
                )
            ]
        return max(today - BACK, min([today - FRESH, *(int(t // DAY) for t in times if t)]))

    def _day(self, column: str) -> str:
        """The number of the day in SQL. The two databases round in different ways."""
        return f"CAST(floor({column}/86400.0) AS INTEGER)" if self.db.shared else f"CAST({column}/86400.0 AS INTEGER)"

    def _flows(self, first: int, today: int) -> list[tuple]:
        """What happened on each day, all days with one question for each measure."""
        a, b, rows = first * DAY, (today + 1) * DAY, []
        with self.db.read() as open_db:

            def put(
                measure: str, time_: str, value: str, n: str, rest: str, by: str = "team_id", project: str = "''"
            ) -> None:
                day = self._day(time_)
                found = open_db.execute(
                    f"SELECT {day} AS day,{by} AS team,{project} AS project,{value} AS value,{n} AS n {rest} AND {time_}>=? AND {time_}<? GROUP BY {day},{by}{'' if project == NONE else ',' + project}",
                    (a, b),
                ).fetchall()
                rows.extend(
                    (r["day"], r["team"], r["project"], measure, float(r["value"] or 0), int(r["n"] or 0))
                    for r in found
                )

            task = {"by": "p.team_id", "project": "p.id"}
            moved = "FROM task_moves m JOIN projects p ON p.id=m.project_id WHERE"
            done = f"{moved} m.to_category=3 AND (m.from_category IS NULL OR m.from_category<>3)"
            put("added", "m.time", "count(*)", "0", f"{moved} m.from_category IS NULL", **task)
            put("done", "m.time", "count(*)", "0", done, **task)
            put("points", "m.time", "sum(m.points)", "0", done, **task)
            began = "(SELECT min(s.time) FROM task_moves s WHERE s.project_id=m.project_id AND s.task_id=m.task_id AND s.to_category=1 AND s.time<=m.time)"
            put("days_to_done", "m.time", f"sum(m.time-{began})/{DAY}.0", f"count({began})", done, **task)
            alone = "FROM issues WHERE joined_to IS NULL"
            put("issues_new", "first_seen", "count(*)", "0", alone)
            put("issues_fixed", "fixed_at", "count(*)", "0", alone)
            put("days_to_fix", "fixed_at", f"sum(fixed_at-first_seen)/{DAY}.0", "count(*)", alone)
            ended = "FROM releases WHERE state IN ('done','failed')"
            put("releases", "finished", "count(*)", "0", ended + " AND state='done'")
            put("failed_releases", "finished", "sum(CASE WHEN state='failed' THEN 1 ELSE 0 END)", "count(*)", ended)
            put("emergencies", "finished", "count(*)", "0", ended + " AND emergency=1")
            put("failed_tests", "created", "sum(failed)", "sum(failed+passed)", "FROM test_runs WHERE 1=1")
        return [r for r in rows if r[4] or r[5]]

    def _stocks(self, first: int, today: int) -> list[tuple]:
        """How many there were at the end of each day.

        Everything has a span: a ticket is in a state from one move to the next. A span that starts adds one, and one that
        ends takes one away, so all days need a single look at the moves.
        """
        change: dict[tuple, dict[int, int]] = {}

        def span(key: tuple, start: int, end: int | None, n: int) -> None:
            """It counts at the end of each day from `start` to the day before `end`."""
            start = max(start, first)
            if start <= today and (end is None or end > start):
                days = change.setdefault(key, {})
                days[start] = days.get(start, 0) + n
                if end is not None and end <= today:
                    days[end] = days.get(end, 0) - n

        start, end = self._day("CASE WHEN x.created>x.time THEN x.created ELSE x.time END"), self._day("x.next")
        with self.db.read() as db:
            for r in db.execute(
                f"""SELECT p.team_id AS team,x.project_id AS project,x.to_category AS category,CASE WHEN {start}<? THEN ? ELSE {start} END AS since,{end} AS until,count(*) AS n
                    FROM (SELECT m.project_id,m.to_category,m.time,t.created,LEAD(m.time) OVER (PARTITION BY m.project_id,m.task_id ORDER BY m.time,m.id) AS next FROM task_moves m JOIN tasks t ON t.id=m.task_id AND t.project_id=m.project_id) x
                    JOIN projects p ON p.id=x.project_id WHERE x.to_category<3 AND (x.next IS NULL OR x.next>=?) GROUP BY 1,2,3,4,5""",
                (first, first, first * DAY),
            ).fetchall():
                span((r["team"], r["project"], "open"), r["since"], r["until"], int(r["n"]))
                if r["category"] in (1, 2):
                    span((r["team"], r["project"], "running"), r["since"], r["until"], int(r["n"]))
            seen, fixed = self._day("first_seen"), self._day("fixed_at")
            for r in db.execute(
                f"SELECT team_id AS team,{seen} AS since,CASE WHEN state='fixed' THEN {fixed} END AS until,due,count(*) AS n FROM issues WHERE joined_to IS NULL AND (state='open' OR state='fixed' AND fixed_at>=?) GROUP BY 1,2,3,4",
                (first * DAY,),
            ).fetchall():
                span((r["team"], "", "issues_open"), r["since"], r["until"], int(r["n"]))
                if r["due"]:
                    span(
                        (r["team"], "", "issues_late"),
                        max(r["since"], datetime.date.fromisoformat(r["due"]).toordinal() - ZERO + 1),
                        r["until"],
                        int(r["n"]),
                    )
        rows = []
        for (team, project, measure), days in change.items():
            now = 0
            for day in range(min(days), today + 1):
                now += days.get(day, 0)
                if now:
                    rows.append((day, team, project, measure, float(now), 0))
        return rows

    # -- who may see what ------------------------------------------------------------------
    def _teams(self, of: str = "work") -> tuple[dict[str, dict], set[str]]:
        """Teams whose totals of this area this person may see, and those that are too small to be shown alone."""
        person = access.current()
        report, member = (person.teams(right) for right in AREAS[of])
        teams = {r["id"]: r for r in self.db.rows("SELECT id,name,division_id AS division FROM teams")}
        if person.id == access.LOCAL_PERSON.id or access.PERSONAL_TEAM in report | member:
            teams[access.PERSONAL_TEAM] = {"id": access.PERSONAL_TEAM, "name": "Your work", "division": None}
        everywhere = access.EVERYWHERE in report or access.EVERYWHERE in member
        allowed = self.allowed()
        seen = {t: r for t, r in teams.items() if (everywhere or t in report or t in member) and allowed(t)}
        sizes = {
            r["team"]: r["n"]
            for r in self.db.rows(
                "SELECT m.team_id AS team,count(DISTINCT m.person_id) AS n FROM memberships m JOIN people p ON p.id=m.person_id WHERE p.status='active' AND (m.ends IS NULL OR m.ends>?) GROUP BY m.team_id",
                time.time(),
            )
        }
        inside = {
            t for t in seen if t in member or access.EVERYWHERE in member
        }  # whoever sees the tickets gains nothing from hiding the total
        return seen, {t for t in seen if t not in inside and sizes.get(t, 0) < SMALL and t != access.PERSONAL_TEAM}

    def scopes(self) -> dict:
        areas = {a: self._teams(a) for a in AREAS}
        seen = {t: r for a in areas.values() for t, r in a[0].items()}
        small = {t for t in seen if all(t in a[1] for a in areas.values() if t in a[0])}
        shown = {m for m in MEASURES if areas[area(m)][0]}
        divisions = {r["id"]: r["name"] for r in self.db.rows("SELECT id,name FROM divisions")}
        where, teams = access.only("work.read")
        projects = self.db.rows(
            f"SELECT id,name,team_id AS team FROM projects WHERE {where} ORDER BY lower(name)",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        return {
            "measures": [
                {"id": k, "name": m[0], "kind": m[1], "better": m[2], "definition": m[3]}
                for k, m in MEASURES.items()
                if k in shown
            ],
            "views": [v for v in VIEWS if any(m in shown for m in v["items"])],
            "small": SMALL,
            "teams": sorted(
                (
                    {"id": t["id"], "name": t["name"], "division": t["division"]}
                    for i, t in seen.items()
                    if i not in small
                ),
                key=lambda t: t["name"].lower(),
            ),
            "divisions": [
                {"id": d, "name": n}
                for d, n in sorted(divisions.items(), key=lambda x: x[1].lower())
                if any(t["division"] == d for t in seen.values())
            ],
            "projects": projects,
            "dashboards": self.dashboards(),
        }

    def _pick(self, q: dict, of: str = "work") -> tuple[list[str], str, int]:
        """The teams of the question, one project if it is about one, and how many small teams had to be left out."""
        seen, small = self._teams(of)
        kind, _, which = str(q.get("scope") or "all").partition(":")
        if kind == "project":
            row = self.db.one("SELECT team_id FROM projects WHERE id=?", which)
            if not row or not access.current().can("work.read", row["team_id"]):
                raise NotFound("That project no longer exists.")
            return [row["team_id"]], which, 0
        if kind == "team":
            if which not in seen:
                raise NotFound("That team does not exist.")
            if which in small:
                raise AppError(f"This team has fewer than {SMALL} members, so its numbers are not shown.")
            return [which], "", 0
        if kind not in ("division", "all"):
            raise AppError("Choose what to look at.")
        chosen = {t for t, r in seen.items() if kind == "all" or r["division"] == which}
        if kind == "division" and not chosen:
            raise NotFound("That division does not exist.")
        # Small teams are left out of larger totals too. Otherwise their numbers could be found by subtraction.
        return sorted(chosen - small), "", len(chosen & small)

    # -- reading --------------------------------------------------------------------------
    def read(self, q: dict) -> dict:
        wanted = [m for m in dict.fromkeys(str(q.get("measures") or "done").split(",")) if m in MEASURES][:12]
        end = day_of(q["until"]) if q.get("until") else datetime.datetime.now(datetime.UTC).date()
        start = day_of(q["since"]) if q.get("since") else end - datetime.timedelta(days=89)
        step = q.get("by") if q.get("by") in ("day", "week", "month") else "week"
        if not wanted or start > end or (end - start).days > 1100:
            raise AppError("Choose measures and a period of at most three years.")
        picked, closed = {}, None
        for a in dict.fromkeys(area(m) for m in wanted):
            try:
                picked[a] = self._pick(q, a)
            except NotFound as exc:  # this area is closed to them there. The others may be open
                closed = exc
        if not picked:
            raise closed
        kept = [m for m in wanted if area(m) in picked]
        refused, wanted = [m for m in wanted if m not in kept], kept
        project, hidden = next(iter(picked.values()))[1], max(p[2] for p in picked.values())
        if project:  # the other measures are counted for repositories, which belong to a team
            wanted = [m for m in wanted if m in FOR_PROJECTS]
        zero = datetime.date(1970, 1, 1).toordinal()
        found: list[dict] = []
        for a, (teams, _, _) in picked.items():
            ours = [m for m in wanted if area(m) == a]
            if not teams or not ours:
                continue
            where, values = f"team_id IN ({','.join('?' * len(teams))})", list(teams)
            if project:
                where, values = where + " AND project_id=?", [*values, project]
            found += self.db.rows(
                f"SELECT day,measure,sum(value) AS value,sum(n) AS n FROM daily_totals WHERE day>=? AND day<=? AND measure IN ({','.join('?' * len(ours))}) AND {where} GROUP BY day,measure ORDER BY day",  # astraforge-ignore: python-sql-text only our own names and ? marks are added
                start.toordinal() - zero,
                end.toordinal() - zero,
                *ours,
                *values,
            )
        slots = self._slots(start, end, step)
        slot_of = {}
        for name, (first, last) in slots.items():
            for d in range(first.toordinal(), last.toordinal() + 1):
                slot_of[d - zero] = name
        data: dict[str, dict[str, list[tuple]]] = {m: {} for m in wanted}
        for r in found:
            data[r["measure"]].setdefault(slot_of[r["day"]], []).append((r["day"], float(r["value"]), int(r["n"])))
        today = datetime.datetime.now(datetime.UTC).date()
        series = []
        for m in wanted:
            kind, points = MEASURES[m][1], []
            for name, (first, last) in slots.items():
                rows = data[m].get(name, [])
                points.append({"at": name, "value": self._sum(kind, rows, min(last, today).toordinal() - zero)})
            series.append(
                {
                    "measure": m,
                    "points": points,
                    "total": self._sum(
                        kind, [x for rows in data[m].values() for x in rows], min(end, today).toordinal() - zero
                    ),
                }
            )
        return {
            "series": series,
            "since": start.isoformat(),
            "until": end.isoformat(),
            "by": step,
            "teams": max(len(p[0]) for p in picked.values()),
            "hidden": hidden,
            "project": bool(project),
            "refused": refused,
        }

    @staticmethod
    def _sum(kind: str, rows: list[tuple], last: int) -> float | None:
        if kind == "stock":
            return next((v for d, v, n in rows if d == last), 0)
        total, count = sum(v for _, v, _ in rows), sum(n for *_, n in rows)
        if kind == "flow":
            return round(total, 2)
        return round(total / count * (100 if kind == "share" else 1), 2) if count else None

    @staticmethod
    def _slots(start: datetime.date, end: datetime.date, step: str) -> dict[str, tuple[datetime.date, datetime.date]]:
        slots, at = {}, start
        while at <= end:
            if step == "day":
                last = at
            elif step == "week":
                last = at + datetime.timedelta(days=6 - at.weekday())
            else:
                last = (at.replace(day=28) + datetime.timedelta(days=4)).replace(day=1) - datetime.timedelta(days=1)
            slots[at.isoformat()] = (at, min(last, end))
            at = last + datetime.timedelta(days=1)
        return slots

    def split(self, q: dict) -> dict:
        """One measure for each team, for a comparison. Small teams stay out and are only counted."""
        measure = str(q.get("measure") or "")
        if measure not in MEASURES:
            raise AppError("Choose a measure.")
        seen, small = self._teams(area(measure))
        kind, _, which = str(q.get("scope") or "all").partition(":")
        end = day_of(q["until"]) if q.get("until") else datetime.datetime.now(datetime.UTC).date()
        start = day_of(q["since"]) if q.get("since") else end - datetime.timedelta(days=89)
        teams = [
            t
            for t, r in seen.items()
            if t not in small and (kind != "division" or r["division"] == which) and (kind != "team" or t == which)
        ]
        zero, rows = datetime.date(1970, 1, 1).toordinal(), {}
        if teams:
            for r in self.db.rows(
                f"SELECT team_id,day,sum(value) AS value,sum(n) AS n FROM daily_totals WHERE measure=? AND day>=? AND day<=? AND team_id IN ({','.join('?' * len(teams))}) GROUP BY team_id,day",  # astraforge-ignore: python-sql-text only ? marks are added
                measure,
                start.toordinal() - zero,
                end.toordinal() - zero,
                *teams,
            ):
                rows.setdefault(r["team_id"], []).append((r["day"], float(r["value"]), int(r["n"])))
        last = min(end, datetime.datetime.now(datetime.UTC).date()).toordinal() - zero
        return {
            "rows": sorted(
                (
                    {"team": seen[t]["name"], "value": self._sum(MEASURES[measure][1], rows.get(t, []), last)}
                    for t in teams
                ),
                key=lambda r: (-(r["value"] or 0), r["team"].lower()),
            ),
            "hidden": len(small),
        }

    # -- own dashboards ------------------------------------------------------------------------
    def dashboards(self) -> list[dict]:
        me = access.current()
        rows = self.db.rows(
            "SELECT id,name,person_id,team_id,items FROM dashboards WHERE person_id=? OR team_id<>'' ORDER BY lower(name)",
            me.id,
        )
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "own": r["person_id"] == me.id,
                "team": r["team_id"],
                "items": json.loads(r["items"]),
            }
            for r in rows
            if r["person_id"] == me.id or r["team_id"] == access.EVERYWHERE or me.can("app.use", r["team_id"])
        ]

    def save_dashboard(self, data: dict, dashboard: str | None = None) -> dict:
        """Only the choice of measures is shared. Everyone sees it with their own rights."""
        name, items, team, me = (
            " ".join(str(data.get("name") or "").split())[:80],
            [i for i in data.get("items") or [] if isinstance(i, str) and i in MEASURES][:12],
            str(data.get("share") or ""),
            access.current(),
        )
        if not name or not items:
            raise AppError("A dashboard needs a name and at least one measure.")
        if (
            team
            and not me.can("app.use", team)
            and team != access.EVERYWHERE
            or team == access.EVERYWHERE
            and not me.can("app.manage")
        ):
            raise NotFound("That team does not exist.")
        with self.db.write() as db:
            if dashboard:
                if not db.execute(
                    "UPDATE dashboards SET name=?,items=?,team_id=? WHERE id=? AND person_id=?",
                    (name, json.dumps(items), team, dashboard, me.id),
                ).rowcount:
                    raise NotFound("That dashboard does not exist any more.")
            else:
                dashboard = new_id()
                db.execute(
                    "INSERT INTO dashboards VALUES(?,?,?,?,?,?)",
                    (dashboard, me.id, team, name, json.dumps(items), time.time()),
                )
            log(
                db,
                "dashboard.saved",
                name,
                "shared" if team else "private",
                team if team != access.EVERYWHERE else "",
                dashboard,
            )
        return {"id": dashboard}

    def remove_dashboard(self, dashboard: str) -> None:
        with self.db.write() as db:
            row = db.execute(
                "DELETE FROM dashboards WHERE id=? AND person_id=? RETURNING name", (dashboard, access.current().id)
            ).fetchone()
            if not row:
                raise NotFound("That dashboard does not exist any more.")
            log(db, "dashboard.removed", row["name"], item=dashboard)
