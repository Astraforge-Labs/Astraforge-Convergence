# SPDX-License-Identifier: AGPL-3.0-only
"""Test results and which work items they cover. A test names its ticket: PAY-12 or PAY_12 in its name or properties."""

from __future__ import annotations

import re
import time
import xml.parsers.expat

from . import access
from .db import Database, new_id
from .errors import AppError, NotFound
from .history import log
from .tickets import TICKET

LIMIT = 50_000
ORDER = {"failed": 0, "passed": 1, "skipped": 2}


def _codes(text: str) -> list[tuple[str, str]]:
    return TICKET.findall(re.sub(r"([A-Z][A-Z0-9]{1,9})_(\d{1,9})(?!\d)", r"\1-\2", text.upper()).replace("_", " "))


def read_junit(text: str) -> list[dict]:
    """A small reader. Entities and document types are refused, so a file cannot grow or read other files."""
    cases, stack, now, words = [], [], None, []
    parser = xml.parsers.expat.ParserCreate()

    def refuse(*_):
        raise AppError("This file has a document type, which is not allowed.")

    def start(name, given):
        nonlocal now, words
        name = name.rsplit(":", 1)[-1]
        stack.append(name)
        if name == "testcase":
            now = {
                "name": str(given.get("name") or "test")[:300],
                "suite": str(given.get("classname") or "")[:300],
                "result": "passed",
                "message": "",
                "codes": set(_codes(f"{given.get('classname', '')} {given.get('name', '')}")),
            }
        elif now is not None and name in ("failure", "error"):
            now["result"], now["message"] = "failed", str(given.get("message") or "")[:500]
        elif now is not None and name == "skipped" and now["result"] != "failed":
            now["result"] = "skipped"
        elif name == "property" and now is not None:
            now["codes"] |= set(_codes(f"{given.get('value') or ''}"))
        words = []

    def end(name):
        nonlocal now
        stack.pop()
        if name.rsplit(":", 1)[-1] == "testcase" and now:
            if len(cases) >= LIMIT:
                raise AppError("This file has too many tests.")
            cases.append(now)
            now = None

    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = refuse
    try:
        parser.Parse(text.encode(), True)
    except xml.parsers.expat.ExpatError:
        raise AppError("This is not a JUnit XML file.") from None
    if not cases:
        raise AppError("There are no tests in this file.")
    return cases


class Quality:
    def __init__(self, db: Database, tickets):
        self.db, self.tickets = db, tickets

    def add(self, data: dict) -> dict:
        repo, commit, name = (
            str(data.get("repo") or "").strip()[:200],
            str(data.get("commit") or "").strip().lower()[:64],
            str(data.get("name") or "Tests").strip()[:80],
        )
        if not repo or commit and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
            raise AppError("Enter the repository, and the full commit if you know it.")
        return self._store(
            access.team_for_new("work.edit", data.get("team")),
            repo,
            commit,
            str(data.get("branch") or "")[:200],
            name,
            read_junit(str(data.get("text") or "")),
            str(data.get("url") or ""),
        )

    def _store(
        self, team: str, repo: str, commit: str, branch: str, name: str, cases: list[dict], url: str = ""
    ) -> dict:
        run, now = new_id(), time.time()
        count = {r: sum(c["result"] == r for c in cases) for r in ORDER}
        with self.db.write() as db:
            db.execute(
                "INSERT INTO test_runs(id,team_id,repo,commit_id,branch,name,passed,failed,skipped,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (run, team, repo, commit, branch, name, count["passed"], count["failed"], count["skipped"], now),
            )
            ids: dict[tuple, str | None] = {}
            for c in cases:
                case = new_id()
                db.execute(
                    "INSERT INTO test_cases(id,run_id,team_id,name,suite,result,message) VALUES(?,?,?,?,?,?,?)",
                    (case, run, team, c["name"], c["suite"], c["result"], c["message"]),
                )
                for code in c["codes"]:
                    if code not in ids:
                        row = db.execute(
                            "SELECT t.id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE p.team_id=? AND p.code=? AND t.number=?",
                            (team, code[0], int(code[1])),
                        ).fetchone()
                        ids[code] = row and row["id"]
                    if ids[code]:
                        db.execute(
                            "INSERT INTO task_tests VALUES(?,?,?) ON CONFLICT DO NOTHING", (ids[code], case, team)
                        )
            old = db.execute(
                "SELECT id FROM test_runs WHERE team_id=? AND repo=? AND branch=? AND name=? ORDER BY created DESC LIMIT 1000000 OFFSET 30",
                (team, repo, branch, name),
            ).fetchall()
            db.executemany("DELETE FROM test_runs WHERE id=?", [(r["id"],) for r in old])
            log(
                db,
                "tests.added",
                f"{repo} {name}",
                f"{count['passed']} passed, {count['failed']} failed, {count['skipped']} skipped",
                team,
                run,
            )
        codes = " ".join(f"{a}-{b}" for a, b in sorted({k for k, v in ids.items() if v})[:20])
        self.tickets.record(
            team,
            f"{branch} {codes}",
            "test",
            url if url.startswith(("https://", "http://")) else f"orchestrator//tests/{run}",
            f"{name} on {branch or commit[:7] or repo}",
            f"{count['failed']} failed" if count["failed"] else "passed",
        )
        return {"id": run, **count, "tickets": sum(v is not None for v in ids.values())}

    def run(self, run: str) -> dict:
        row = self.db.one("SELECT * FROM test_runs WHERE id=?", run)
        access.reach(row and row["team_id"], "work.read", ("work",), "Those test results do not exist any more.")
        return {
            **row,
            "commit": row["commit_id"],
            "cases": self.db.rows(
                "SELECT name,suite,result,message FROM test_cases WHERE run_id=? ORDER BY CASE result WHEN 'failed' THEN 0 WHEN 'skipped' THEN 1 ELSE 2 END,suite,name LIMIT 5000",
                run,
            ),
        }

    @staticmethod
    def _covered(rows: list[dict]) -> dict:
        """{ticket: what its tests say}. The newest result of each test counts."""
        last: dict[tuple, dict] = {}
        for r in rows:
            last[(r["task_id"], r["suite"], r["name"])] = r  # rows come oldest first
        found: dict[str, dict] = {}
        for (task, *_), r in last.items():
            into = found.setdefault(task, {"passed": 0, "failed": 0, "skipped": 0})
            into[r["result"]] += 1
        return found

    def coverage(self, project: str) -> dict:
        row = self.db.one("SELECT team_id FROM projects WHERE id=?", project)
        access.reach(row and row["team_id"], "work.read", ("work",), "That project no longer exists.")
        rows = self.db.rows(
            "SELECT k.task_id,c.suite,c.name,c.result FROM task_tests k JOIN test_cases c ON c.id=k.case_id JOIN test_runs r ON r.id=c.run_id JOIN tasks t ON t.id=k.task_id WHERE t.project_id=? ORDER BY r.created",
            project,
        )
        covered = self._covered(rows)
        items = self.db.rows(
            "SELECT id,number,title,type,stage,sprint_id FROM tasks WHERE project_id=? AND type<>'epic' ORDER BY number",
            project,
        )
        for t in items:
            c = covered.get(t["id"])
            t["tests"] = c or {"passed": 0, "failed": 0, "skipped": 0}
            t["state"] = (
                "untested" if not c or not c["passed"] and not c["failed"] else "failed" if c["failed"] else "passed"
            )
        runs = self.db.rows(
            'SELECT id,repo,branch,commit_id AS "commit",name,passed,failed,skipped,created FROM test_runs WHERE team_id=? ORDER BY created DESC LIMIT 30',
            row["team_id"],
        )
        return {"items": items, "runs": runs}

    def missing(self, db, team: str, repo: str, commit: str) -> list[str]:
        """What the tests of this exact commit say before a release."""
        rows = db.execute(
            "SELECT name,failed,passed FROM test_runs WHERE team_id=? AND lower(repo)=lower(?) AND commit_id=? ORDER BY created",
            (team, repo, commit),
        ).fetchall()
        if not rows:
            return ["There are no test results for this commit."]
        latest = {r["name"]: r for r in rows}
        return [
            f"{r['name']}: {r['failed']} tests failed." if r["failed"] else f"{r['name']}: no test passed."
            for r in latest.values()
            if r["failed"] or not r["passed"]
        ]

    def from_service(self, connectors, data: dict) -> dict:
        """Reads results from TestRail or Azure Test Plans through a connection. Nothing is written there."""
        connection = connectors.get(data.get("connection"))
        if connection["connector"] == "testrail":
            rows = connectors.read(connection["id"], "tests", {"run": data.get("run")})
        elif connection["connector"] == "azure-devops":
            rows = connectors.read(
                connection["id"], "test_results", {"project": data.get("project"), "run": data.get("run")}
            )
        else:
            raise NotFound("Choose a TestRail or Azure DevOps connection.")
        words = {"1": "passed", "passed": "passed", "5": "failed", "failed": "failed"}
        cases = [
            {
                "name": r["title"][:300],
                "suite": r.get("detail", "")[:300],
                "result": words.get(str(r["status"]).lower(), "skipped"),
                "message": "",
                "codes": set(_codes(r["title"] + " " + r.get("detail", ""))),
            }
            for r in rows
        ]
        if not cases:
            raise AppError("There are no tests in that run.")
        return self._store(
            connection["team_id"],
            str(data.get("repo") or connection["name"])[:200],
            str(data.get("commit") or "")[:64].lower(),
            str(data.get("branch") or "")[:200],
            f"{connection['name']} run {data.get('run')}"[:80],
            cases,
            rows[0].get("url", ""),
        )
