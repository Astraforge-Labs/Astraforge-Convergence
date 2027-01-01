# SPDX-License-Identifier: AGPL-3.0-only
"""Issues: one record for a problem, however often and by however many scanners it is found.

Issues follow the main branch of each repository. A problem on another branch is part of that branch's scan only.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import time

from . import access, readers
from .cops import tools_of
from .db import Database, new_id
from .errors import AppError, Conflict, NotFound
from .history import log

DAYS = {"4": 7, "3": 30, "2": 90, "1": 180}  # by severity, for an application of normal importance
PACE = {1: 1.5, 2: 1, 3: 0.75, 4: 0.5}  # by importance of the application
MAIN = ("main", "master", "trunk")
LEVELS = {4: "Critical", 3: "High", 2: "Medium", 1: "Low"}
STATES = ("open", "accepted", "fixed", "wrong")
LONGEST = 366
REMIND = 7
GONE = "That issue does not exist any more."
WAITS = "That request does not exist any more."


def _tool(rule: str, checks: str) -> str:
    """Which scanner a finding belongs to. Our own rules have no prefix."""
    return rule.split(":", 1)[0] if checks.startswith("sarif:") else "AstraForge"


class Issues:
    def __init__(self, db: Database, people, notices, jobs, projects, second):
        self.second = second
        second.handle("issue.wrong", ("risk.approve",), lambda item, p: self.mark(item, True))
        self.db, self.people, self.notices, self.projects = db, people, notices, projects
        jobs.every("exceptions.check", 3600, lambda payload, job: self.check())

    # -- from scans ---------------------------------------------------------------------
    def follow(self, db, team: str, repo: str, branch: str) -> bool:
        """Is this the branch that issues follow? The first branch counts until a branch called main arrives."""
        row = db.execute("SELECT branch,chosen FROM repo_branches WHERE team_id=? AND repo=?", (team, repo)).fetchone()
        if row and (row["branch"] == branch or row["chosen"] or row["branch"] in MAIN or branch not in MAIN):
            return row["branch"] == branch
        db.execute(
            "INSERT INTO repo_branches VALUES(?,?,?,0) ON CONFLICT(team_id,repo) DO UPDATE SET branch=excluded.branch",
            (team, repo, branch),
        )
        return True

    def update(
        self,
        db,
        team: str,
        repo: str,
        branch: str,
        scan: str,
        result: dict,
        application: dict | None,
        before: dict[str, str],
    ) -> dict:
        """Called inside the write that stores a scan. `before` holds the version that each scanner had last time."""
        if not self.follow(db, team, repo, branch):
            return {}
        with self.db.everything(db):  # a confidential issue is found again too, whoever scans
            return self._update(db, team, repo, scan, result, application, before)

    def _update(
        self, db, team: str, repo: str, scan: str, result: dict, application: dict | None, before: dict[str, str]
    ) -> dict:
        now, days = time.time(), self._days(db, team)
        old = {
            r["mark"]: dict(r)
            for r in db.execute("SELECT * FROM issues WHERE team_id=? AND repo=?", (team, repo)).fetchall()
        }
        seen, added, back = set(), 0, 0
        gone = {f["path"] for f in result["findings"]} | set(result["paths"])
        for f in result["findings"]:
            mark = hashlib.sha256(f"{f['path']}\0{f['fingerprint']}".encode()).hexdigest()[:32]
            row = old.get(mark) or self._renamed(old, f, gone)
            if row:
                mark = row["mark"]
            seen.add(mark)
            if f["suppressed"]:
                continue
            tool = _tool(f["rule"], result["checks"])
            if row is None:
                issue, limit = new_id(), self._due(days, f["severity"], application, now)
                numbers, package = readers.known(f)
                into, why = self._same(old.values(), tool, f, numbers, package)
                row = {
                    "id": issue,
                    "mark": mark,
                    "tool": tool,
                    "rule": f["rule"],
                    "fingerprint": f["fingerprint"],
                    "path": f["path"],
                    "line": f["line"],
                    "numbers": json.dumps(sorted(numbers)),
                    "package": package,
                    "state": "open",
                    "joined_to": into,
                    "apart": 0,
                }
                db.execute(
                    """INSERT INTO issues(id,team_id,repo,mark,tool,rule,type,severity,title,advice,path,line,numbers,package,state,first_seen,last_seen,due,application_id,joined_to,why,fingerprint)
                              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'open',?,?,?,?,?,?,?)""",
                    (
                        issue,
                        team,
                        repo,
                        mark,
                        tool,
                        f["rule"],
                        f["type"],
                        f["severity"],
                        f["title"],
                        f["advice"],
                        f["path"],
                        f["line"],
                        row["numbers"],
                        package,
                        now,
                        now,
                        limit,
                        application and application["id"],
                        into,
                        why,
                        f["fingerprint"],
                    ),
                )
                old[mark], added = row, added + 1
                if into and (first := next(r for r in old.values() if r["id"] == into)).get(
                    "closed"
                ):  # another scanner found what is confidential
                    row["closed"] = 1
                    db.execute("UPDATE issues SET closed=1 WHERE id=?", (issue,))
                    db.execute(
                        "INSERT INTO named(kind,item_id,person_id,added) SELECT kind,?,person_id,added FROM named WHERE kind='issue' AND item_id=?",
                        (issue, first["id"]),
                    )
            else:
                again = row["state"] == "fixed"
                back += again
                db.execute(
                    "UPDATE issues SET path=?,line=?,last_seen=?,severity=?,title=?,advice=?,note='' WHERE id=?",
                    (f["path"], f["line"], now, f["severity"], f["title"], f["advice"], row["id"]),
                )
                if again:
                    db.execute(
                        "UPDATE issues SET state='open',fixed_at=NULL,fixed_by=NULL,first_seen=?,due=? WHERE id=?",
                        (now, self._due(days, f["severity"], application, now), row["id"]),
                    )
        done = 0
        tools, looked = tools_of(result["checks"]), set(result["paths"])
        for row in old.values():
            if row["mark"] in seen or row["state"] == "fixed" or row["tool"] not in tools:
                continue
            if result.get("some_paths") and row["path"] not in looked:
                continue  # this file was about something else
            doubt = (
                "This scan did not finish."
                if result["problems"]
                else "The scanner has a new version, so this needs one more scan."
                if before.get(row["tool"], tools[row["tool"]]) != tools[row["tool"]]
                else ""
            )
            if doubt:
                db.execute("UPDATE issues SET note=? WHERE id=?", (f"Not found in the last scan. {doubt}", row["id"]))
                continue
            how = "" if row["path"] in looked or result["checks"].startswith("sarif:") else "The file was removed."
            db.execute(
                "UPDATE issues SET state='fixed',fixed_at=?,fixed_by=?,note=? WHERE id=?", (now, scan, how, row["id"])
            )
            db.execute(
                "UPDATE issues SET joined_to=NULL,why='' WHERE joined_to=?", (row["id"],)
            )  # the others stand for themselves again
            done += 1
        return {"added": added, "fixed": done, "back": back}

    @staticmethod
    def _renamed(old: dict, f: dict, now_paths: set[str]) -> dict | None:
        """The same code in another file, after the first file disappeared."""
        return next(
            (
                r
                for r in old.values()
                if r.get("fingerprint") == f["fingerprint"] and r["path"] not in now_paths and r["state"] != "fixed"
            ),
            None,
        )

    @staticmethod
    def _same(rows, tool: str, f: dict, numbers: set[str], package: str) -> tuple[str | None, str]:
        for row in rows:
            if row["tool"] == tool or row["state"] == "fixed" or row["joined_to"]:
                continue
            both = numbers & set(json.loads(row["numbers"]))
            if both and package and package == row["package"]:
                return row["id"], f"{row['tool']} found {min(both)} in {package} too."
            if (
                f["line"]
                and row["line"] == f["line"]
                and row["path"] == f["path"]
                and f["type"] == "Secret"
                and row.get("type") == "Secret"
            ):
                return row["id"], f"{row['tool']} found a secret in the same line."
        return None, ""

    # -- deadlines ----------------------------------------------------------------------
    @staticmethod
    def _days(db, team: str) -> dict:
        row = db.execute("SELECT days FROM issue_deadlines WHERE team_id=?", (team,)).fetchone()
        return json.loads(row["days"]) if row else DAYS

    @staticmethod
    def _due(days: dict, severity: int, application: dict | None, start: float) -> str:
        wait = max(1, round(days[str(severity)] * PACE[(application or {}).get("importance") or 2]))
        return (datetime.datetime.fromtimestamp(start, datetime.UTC).date() + datetime.timedelta(days=wait)).isoformat()

    def deadlines(self, team: str | None, data: dict | None = None) -> dict:
        if data is None:
            with self.db.read() as db:
                return {"days": self._days(db, team or access.PERSONAL_TEAM)}
        team = access.team_for_new("application.manage", team)
        try:
            days = {k: int(data[k]) for k in DAYS}
        except (KeyError, TypeError, ValueError):
            raise AppError("Enter the days for each severity.") from None
        if any(not 1 <= d <= 3650 for d in days.values()):
            raise AppError("Use between 1 and 3650 days.")
        with self.db.write() as db:
            old = self._days(db, team)
            db.execute(
                "INSERT INTO issue_deadlines VALUES(?,?) ON CONFLICT(team_id) DO UPDATE SET days=excluded.days",
                (team, json.dumps(days)),
            )
            for r in db.execute(
                "SELECT i.id,i.severity,i.first_seen,a.importance FROM issues i LEFT JOIN applications a ON a.id=i.application_id WHERE i.team_id=? AND i.state<>'fixed'",
                (team,),
            ).fetchall():
                db.execute(
                    "UPDATE issues SET due=? WHERE id=?",
                    (self._due(days, r["severity"], dict(r), r["first_seen"]), r["id"]),
                )
            log(db, "deadlines.saved", "Deadlines for issues", team=team, before=old, after=days)
        return {"days": days}

    # -- reading ------------------------------------------------------------------------
    def list(self, q: dict) -> dict:
        where, values = access.only("scan.read", "i.team_id")
        values = list(values)
        for name in ("repo", "application_id"):
            if q.get(name):
                where += f" AND i.{name}=?"
                values.append(q[name])
        state = q.get("state") or "open"
        where += " AND i.joined_to IS NULL"  # these stand inside the issue that they belong to
        if state != "all":
            where += " AND i.state=?"
            values.append(state if state in STATES else "open")
        fields = {
            "text": (
                "lower(i.title) LIKE ? ESCAPE '\\'",
                "lower(i.repo) LIKE ? ESCAPE '\\'",
                "lower(i.path) LIKE ? ESCAPE '\\'",
            ),
            "repository": ("lower(i.repo) LIKE ? ESCAPE '\\'",),
            "owner": ("i.application_id IN (SELECT o.id FROM applications o WHERE lower(o.owner) LIKE ? ESCAPE '\\')",),
        }
        for name, places in fields.items():
            for word in str(q.get(name) or "").lower().split()[:5]:
                where += f" AND ({' OR '.join(places)})"
                values += ["%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"] * len(places)
        if q.get("late"):
            where += " AND i.state='open' AND i.due<?"
            values.append(datetime.date.today().isoformat())
        levels = {
            str(r["severity"]): r["n"]
            for r in self.db.rows(
                f"SELECT i.severity,count(*) AS n FROM issues i WHERE {where} GROUP BY i.severity",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *values,
            )
        }
        total = levels
        for name, sign in (("severity", ">="), ("level", "=")):
            if str(q.get(name) or "") in ("1", "2", "3", "4"):
                where += f" AND i.severity{sign}?"
                values.append(int(q[name]))
                total = {
                    k: n for k, n in total.items() if (int(k) >= int(q[name]) if name == "severity" else k == q[name])
                }
        limit, start = (
            max(low, min(high, int(q[name]))) if str(q.get(name) or "").isdigit() else usual
            for name, low, high, usual in (("limit", 1, 3000, 3000), ("start", 0, 10**7, 0))
        )
        rows = self.db.rows(
            f"""SELECT i.*,a.name AS application,a.owner FROM issues i LEFT JOIN applications a ON a.id=i.application_id
                                WHERE {where} ORDER BY i.severity DESC,i.due,i.id LIMIT ? OFFSET ?""",
            *values,
            limit,
            start,
        )
        inside: dict[str, list[dict]] = {}
        own, teams = access.only("scan.read")
        ids = [r["id"] for r in rows]
        for r in (
            r
            for n in range(0, len(ids), 500)
            for r in self.db.rows(
                f"SELECT id,tool,rule,title,why,joined_to FROM issues WHERE {own} AND joined_to IN ({','.join('?' * len(ids[n : n + 500]))})",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *teams,
                *ids[n : n + 500],
            )
        ):
            inside.setdefault(r.pop("joined_to"), []).append(r)
        today = datetime.date.today().isoformat()
        return {
            "issues": [{**self._shape(r, today), "also": inside.get(r["id"], [])} for r in rows],
            "total": sum(total.values()),
            "levels": levels,
        }

    @staticmethod
    def _shape(r: dict, today: str) -> dict:
        kept = (
            "id",
            "repo",
            "tool",
            "rule",
            "type",
            "severity",
            "title",
            "advice",
            "path",
            "line",
            "state",
            "first_seen",
            "last_seen",
            "due",
            "fixed_at",
            "note",
            "why",
            "joined_to",
            "task_id",
            "application",
            "owner",
        )
        return {
            **{k: r.get(k) for k in kept},
            "team": r["team_id"],
            "late": r["state"] == "open" and r["due"] < today,
            "closed": bool(r["closed"]),
        }

    def _row(self, db, issue: str, missing: str = GONE):
        row = db.execute("SELECT * FROM issues WHERE id=?", (issue or "",)).fetchone()
        access.reach(row and row["team_id"], "scan.read", ("scan", "risk", "work"), missing)
        return row

    def get(self, issue: str) -> dict:
        with self.db.read() as db:
            row = dict(self._row(db, issue))
            app = db.execute(
                "SELECT name,owner FROM applications WHERE id=?", (row["application_id"] or "",)
            ).fetchone()
            row |= {"application": app["name"], "owner": app["owner"]} if app else {"application": None, "owner": None}
            also = [
                dict(r)
                for r in db.execute("SELECT id,tool,rule,title,why FROM issues WHERE joined_to=?", (issue,)).fetchall()
            ]
            asked = [
                dict(r)
                for r in db.execute(
                    "SELECT id,reason,until,state,asked_name,decided_name,note,created,decided FROM exceptions WHERE issue_id=? ORDER BY created DESC",
                    (issue,),
                ).fetchall()
            ]
            task = db.execute(
                "SELECT t.id,t.project_id,t.number,t.title,t.stage,p.code FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?",
                (row["task_id"] or "",),
            ).fetchone()
        return {
            **self._shape(row, datetime.date.today().isoformat()),
            "also": also,
            "exceptions": asked,
            "task": dict(task) if task and access.current().can("work.read", row["team_id"]) else None,
        }

    # -- changing -----------------------------------------------------------------------
    def split(self, issue: str) -> None:
        with self.db.write() as db:
            row = self._row(db, issue)
            if not row["joined_to"]:
                raise Conflict("This issue stands alone already.")
            db.execute("UPDATE issues SET joined_to=NULL,why='',apart=1 WHERE id=?", (issue,))
            log(db, "issue.split", row["title"], team=row["team_id"], item=issue)

    def mark(self, issue: str, wrong: bool, note="") -> dict | None:
        """A finding that is not a problem. It stays on record and opens again when someone takes this back. From high on, two people say so."""
        note = " ".join(str(note or "").split())[:300]
        with self.db.read() as db:
            row = self._row(db, issue)
        if wrong and row["state"] == "open" and row["severity"] >= 3:
            with self.db.read() as db:
                only = self.notices.closed.only(db, ("issue", issue))
            waits = self.second.need(
                "issue.wrong",
                row["team_id"],
                issue,
                "Not a problem: a confidential issue" if row["closed"] else f"Not a problem: {row['title']}",
                [
                    f"{LEVELS[row['severity']]} issue in {row['repo']}",
                    *([f"Reason: {note}"] if note and not row["closed"] else []),
                ],
                {},
                only,
            )
            if waits:
                return waits
        with self.db.write() as db:
            row = self._row(db, issue)
            if row["state"] not in ("open", "wrong"):
                raise Conflict("Only an open issue can be marked as wrong.")
            db.execute("UPDATE issues SET state=? WHERE id=?", ("wrong" if wrong else "open", issue))
            log(db, "issue.marked", row["title"], "not a problem" if wrong else "open", row["team_id"], issue)

    def to_task(self, issue: str, project: str, owner: str = "", due: str | None = None) -> dict:
        with self.db.read() as db:
            row, only = dict(self._row(db, issue)), self.notices.closed.only(db, ("issue", issue))
        target = self.db.one("SELECT team_id FROM projects WHERE id=?", project)
        if not target or target["team_id"] != row["team_id"]:
            raise NotFound("That project no longer exists.")
        design = self.projects.get(project)["design"]
        place = f"{row['path']}{':' + str(row['line']) if row['line'] else ''}"
        made = self.projects.add_task(
            project,
            {
                "title": f"Fix: {row['title']}",
                "description": f"{row['repo']} {place}\n\n{row['advice']}\n\nRule: {row['rule']}",
                "priority": row["severity"],
                "owner": owner,
                "due": due or row["due"],
                "type": "finding" if "finding" in design["types"] else None,
                "confidential": sorted(only or []),
            },
        )
        with self.db.write() as db:
            db.execute("UPDATE issues SET task_id=? WHERE id=?", (made["id"], issue))
        return {**made, "project": project}

    def branches(self) -> list[dict]:
        """The branch that issues follow in each repository, and the others that were scanned."""
        where, teams = access.only("scan.read", "r.team_id")
        rows = self.db.rows(
            f"SELECT r.team_id AS team,t.name AS team_name,r.repo,r.branch,r.chosen FROM repo_branches r LEFT JOIN teams t ON t.id=r.team_id WHERE {where} ORDER BY lower(r.repo) LIMIT 1000",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        where, teams = access.only("scan.read")
        others: dict[tuple, list] = {}
        for s in self.db.rows(
            f"SELECT DISTINCT team_id,repo,branch FROM scans WHERE {where} ORDER BY branch",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        ):
            others.setdefault((s["team_id"], s["repo"]), []).append(s["branch"])
        return [{**r, "chosen": bool(r["chosen"]), "branches": others.get((r["team"], r["repo"]), [])} for r in rows]

    def main_branch(self, data: dict) -> None:
        team, repo, branch = (
            access.team_for_new("scan.run", data.get("team")),
            str(data.get("repo") or ""),
            str(data.get("branch") or ""),
        )
        with self.db.write() as db:
            if not db.execute(
                "SELECT 1 AS ok FROM scans WHERE team_id=? AND repo=? AND branch=?", (team, repo, branch)
            ).fetchone():
                raise NotFound("Scan that branch first.")
            db.execute(
                "INSERT INTO repo_branches VALUES(?,?,?,1) ON CONFLICT(team_id,repo) DO UPDATE SET branch=excluded.branch,chosen=1",
                (team, repo, branch),
            )
            log(db, "issues.branch", f"{repo} {branch}", team=team)

    # -- exceptions --------------------------------------------------------------------
    def ask(self, issue: str, reason, until) -> dict:
        reason = str(reason or "").strip()[:4000]
        try:
            end = datetime.date.fromisoformat(str(until))
        except ValueError:
            raise AppError("Enter the date on which the exception ends.") from None
        today = datetime.date.today()
        if not reason or not today < end <= today + datetime.timedelta(days=LONGEST):
            raise AppError("An exception needs a reason and an end within one year.")
        person, wish = access.current(), new_id()
        with self.db.write() as db:
            row = self._row(db, issue)
            self.db.lock(db, "issues", issue)
            if (
                row["state"] != "open"
                or db.execute("SELECT 1 AS ok FROM exceptions WHERE issue_id=? AND state='asked'", (issue,)).fetchone()
            ):
                raise Conflict("This issue is not open, or someone has asked already.")
            db.execute(
                "INSERT INTO exceptions(id,team_id,issue_id,reason,until,state,asked_by,asked_name,created) VALUES(?,?,?,?,?,'asked',?,?,?)",
                (wish, row["team_id"], issue, reason, end.isoformat(), person.id, person.name, time.time()),
            )
            log(db, "exception.asked", row["title"], f"until {end}", row["team_id"], issue)
            self.notices.wait(
                db,
                row["team_id"],
                "risk.approve",
                f"Exception: {row['title']}",
                "cops/exceptions",
                about=(("issue", issue),),
            )
        return {"id": wish}

    def exceptions(self) -> list[dict]:
        where, teams = access.only("scan.read", "e.team_id")
        me = access.current()
        return [
            {**r, "own": r.pop("asked_by") == me.id}
            for r in self.db.rows(
                f"""SELECT e.id,e.issue_id,e.reason,e.until,e.state,e.asked_by,e.asked_name,e.decided_name,e.note,e.created,e.decided,i.title,i.severity,i.repo,i.path,i.line,e.team_id AS team
            FROM exceptions e JOIN issues i ON i.id=e.issue_id WHERE {where} ORDER BY CASE e.state WHEN 'asked' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END,e.created DESC LIMIT 500""",
                *teams,
            )
        ]

    def decide(self, wish: str, yes: bool, note) -> None:
        person = access.current()
        with self.db.write() as db:
            row = db.execute(
                "SELECT e.*,i.title,i.state AS now FROM exceptions e JOIN issues i ON i.id=e.issue_id WHERE e.id=?",
                (wish,),
            ).fetchone()
            access.reach(row and row["team_id"], "scan.read", ("scan", "risk"), WAITS)
            self.db.lock(db, "exceptions", wish)
            row = db.execute(
                "SELECT e.*,i.title,i.state AS now FROM exceptions e JOIN issues i ON i.id=e.issue_id WHERE e.id=?",
                (wish,),
            ).fetchone()
            if row["state"] != "asked":
                raise Conflict("Someone has decided this already.")
            not_own(row["asked_by"], db)
            if yes and row["until"] <= datetime.date.today().isoformat():
                raise Conflict("The end date has passed. Ask again.")
            db.execute(
                "UPDATE exceptions SET state=?,decided_by=?,decided_name=?,note=?,decided=? WHERE id=?",
                ("approved" if yes else "refused", person.id, person.name, str(note or "")[:2000], time.time(), wish),
            )
            if yes and row["now"] == "open":
                db.execute("UPDATE issues SET state='accepted' WHERE id=?", (row["issue_id"],))
            log(
                db, "exception.decided", row["title"], "approved" if yes else "refused", row["team_id"], row["issue_id"]
            )
            self.notices.say(
                db,
                row["team_id"],
                {row["asked_by"]},
                "decided",
                f"Exception {'approved' if yes else 'refused'}: {row['title']}",
                "cops/exceptions",
                about=(("issue", row["issue_id"]),),
            )

    def end(self, wish: str) -> None:
        """Whoever asked, or whoever may decide, can end it early."""
        with self.db.write() as db:
            row = db.execute(
                "SELECT e.*,i.title FROM exceptions e JOIN issues i ON i.id=e.issue_id WHERE e.id=?", (wish,)
            ).fetchone()
            access.reach(row and row["team_id"], "scan.read", ("scan", "work"), WAITS)
            if row["asked_by"] != access.current().id:
                access.require("risk.approve", row["team_id"])
            if row["state"] not in ("asked", "approved"):
                raise Conflict("This exception has ended already.")
            self._ended(db, row)

    def _ended(self, db, row) -> None:
        db.execute("UPDATE exceptions SET state='ended' WHERE id=?", (row["id"],))
        db.execute("UPDATE issues SET state='open' WHERE id=? AND state='accepted'", (row["issue_id"],))
        log(
            db,
            "exception.ended",
            row["title"],
            "the issue is open again" if row["state"] == "approved" else "taken back",
            row["team_id"],
            row["issue_id"],
        )

    def check(self, today: datetime.date | None = None) -> dict:
        """Ends exceptions on time and reminds a week before."""
        today, ended, told = today or datetime.date.today(), 0, 0
        for row in self.db.rows(
            "SELECT e.*,i.title FROM exceptions e JOIN issues i ON i.id=e.issue_id WHERE e.state IN ('asked','approved') AND (e.until<=? OR e.reminded=0 AND e.until<=?)",
            today.isoformat(),
            (today + datetime.timedelta(days=REMIND)).isoformat(),
        ):
            over = row["until"] <= today.isoformat()
            with self.db.write() as db:
                if over:
                    self._ended(db, row)
                else:
                    db.execute("UPDATE exceptions SET reminded=1 WHERE id=?", (row["id"],))
                self.notices.say(
                    db,
                    row["team_id"],
                    {row["asked_by"], row["decided_by"] or row["asked_by"]},
                    "decided",
                    f"Exception {'ended' if over else 'ends on ' + row['until']}: {row['title']}",
                    "cops/exceptions",
                    about=(("issue", row["issue_id"]),),
                )
            ended, told = ended + over, told + (not over)
        return {"ended": ended, "reminded": told}


def not_own(asked_by: str, db) -> None:
    """Four eyes. The personal edition has only one person, so there the record says that it was the same one.

    What a service account asked for, its owner asked for.
    """
    me = access.current().id
    if me == access.LOCAL_PERSON.id:
        return
    owner = db.execute("SELECT owner_id FROM api_clients WHERE person_id=?", (asked_by,)).fetchone()
    if asked_by == me or owner and owner["owner_id"] == me:
        raise AppError("Someone else has to decide this, because you asked for it.")
