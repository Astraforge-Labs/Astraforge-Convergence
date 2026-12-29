# SPDX-License-Identifier: AGPL-3.0-only
"""Release control: environments, approvals, freezes, locks and the emergency path. A release is one exact commit."""
from __future__ import annotations

import datetime
import json
import re
import time

from . import access
from .db import Database, new_id
from .errors import AppError, Conflict, NotFound
from .history import changes, log
from .issues import not_own

GONE, NO_PLACE = "That release does not exist any more.", "That environment does not exist any more."
LIVE = ("asked", "approved", "running")
STUCK = 6 * 3600


def _moment(value) -> float:
    try:
        found = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise AppError("Enter a real date and time.") from None
    return (found if found.tzinfo else found.replace(tzinfo=datetime.timezone.utc)).timestamp()


class Check:
    """Something that can hold back a release, and that a module brings. An environment can require it by its id.

    When an environment requires a check that is not here, nothing is released there. A part that was left out never opens a gate.
    """
    id = title = ""  # `title` stands beside the box in the form of an environment

    def problems(self, db, release: str | None, required: bool) -> list[str]:
        """What stands in the way now. Asked when a release is made and right before it starts. `release` is None for a new one."""
        return []

    def refresh(self, release: str) -> None:
        """Called right before a start, outside of any write, so it may ask another service."""

    def links(self, where: str, teams: list) -> dict[str, list[dict]]:
        """For the list: by release, each with label, url and note. `where` limits the team_id to what this person may see."""
        return {}


def required(place) -> set[str]:
    """The checks that an environment needs. Versions before there were modules had one box, for ServiceNow."""
    return set(json.loads(place["checks"])) | ({"servicenow"} if place["needs_change"] else set())


class Releases:
    def __init__(self, db: Database, applications, github, approvals, reviews, quality, notices, tickets):
        self.db, self.applications, self.github, self.reviews, self.quality, self.notices, self.tickets, self.approvals = db, applications, github, reviews, quality, notices, tickets, approvals
        self.checks: dict[str, Check] = {}
        approvals.handlers["release"] = self._dispatch

    # -- environments -------------------------------------------------------------------
    def _place(self, db, environment, areas=("release", "pipeline")):
        row = db.execute("SELECT * FROM environments WHERE id=?", (environment or "",)).fetchone()
        access.reach(row and row["team_id"], "pipeline.read", areas, NO_PLACE)
        return row

    def overview(self) -> dict:
        where, teams = access.only("pipeline.read")
        places = self.db.rows(f"SELECT * FROM environments WHERE {where} ORDER BY repo,position,lower(name)", *teams)  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
        freezes = self.db.rows(f"SELECT id,team_id AS team,environment_id AS environment,name,starts,ends,person FROM freezes WHERE {where} AND ends>? ORDER BY starts", *teams, time.time())  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
        rows = self.db.rows(f"SELECT * FROM releases WHERE {where} ORDER BY created DESC LIMIT 200", *teams)  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
        now = {}
        for r in reversed(rows):
            if r["state"] == "done":
                now[r["environment_id"]] = {"version": r["version"], "commit": r["commit_id"], "finished": r["finished"]}
        names, linked = {p["id"]: p["name"] for p in places}, {}
        for check in self.checks.values():
            for release, links in check.links(where, teams).items():
                linked.setdefault(release, []).extend(links)
        return {"environments": [{**{k: p[k] for k in ("id", "name", "repo", "position", "approvals", "needs_tests", "locked", "locked_by", "connection_id", "workflow", "branch")}, "checks": sorted(required(p)), "team": p["team_id"], "current": now.get(p["id"])} for p in places],
                "freezes": freezes, "releases": [{**self._shape(r, names), "links": linked.get(r["id"], [])} for r in rows],
                "checks": [{"id": c.id, "title": c.title} for c in self.checks.values()]}

    @staticmethod
    def _shape(r: dict, names: dict) -> dict:
        kept = ("id", "repo", "version", "state", "emergency", "reason", "asked_name", "created", "finished", "url", "reviewed_name", "review")
        return {**{k: r[k] for k in kept}, "emergency": bool(r["emergency"]), "commit": r["commit_id"], "environment": r["environment_id"], "place": names.get(r["environment_id"], ""), "team": r["team_id"], "own": r["asked_by"] == access.current().id,
                "approved": [a["name"] for a in json.loads(r["approved"])], "mine": any(a["id"] == access.current().id for a in json.loads(r["approved"])), "problems": json.loads(r["problems"]), "needs_review": bool(r["emergency"]) and r["state"] in ("done", "failed") and not r["reviewed_name"]}

    def save_place(self, data: dict, environment: str | None = None) -> dict:
        name, repo = str(data.get("name") or "").strip()[:60], str(data.get("repo") or "").strip()[:200]
        needed, position = int(data.get("approvals") or 0), int(data.get("position") or 0)
        if not name or not repo or not 0 <= needed <= 5 or not 0 <= position <= 50:
            raise AppError("An environment needs a name, a repository and 0 to 5 approvals.")
        connection, workflow = data.get("connection") or None, int(data["workflow"]) if data.get("workflow") else None
        values = {"name": name, "repo": repo, "approvals": needed, "position": position, "needs_tests": int(bool(data.get("needs_tests"))), "connection_id": connection, "workflow": workflow, "branch": str(data.get("branch") or "main").strip()[:200]}
        checks = {str(c) for c in data.get("checks") or []} | ({"servicenow"} if data.get("needs_change") else set())
        values |= {"checks": json.dumps(sorted(checks)), "needs_change": int("servicenow" in checks)}  # the old column too, because the version before still reads it during an update
        team = None if environment else access.team_for_new("release.manage", data.get("team"))
        with self.db.write() as db:
            if environment:
                old = self._place(db, environment)
                team = old["team_id"]
            if checks - set(self.checks) - (required(old) if environment else set()):
                raise NotFound("That check is not part of this copy.")
            if connection:
                row = db.execute("SELECT team_id,connector FROM connections WHERE id=?", (connection,)).fetchone()
                if not row or row["team_id"] != team or row["connector"] not in ("github", "gitlab", "azure-devops") or not workflow:
                    raise NotFound("Choose a code connection of this team, and a pipeline.")
            if environment:
                db.execute("UPDATE environments SET name=?,repo=?,approvals=?,position=?,needs_tests=?,connection_id=?,workflow=?,branch=?,checks=?,needs_change=? WHERE id=?", (*values.values(), environment))
                log(db, "environment.changed", name, team=team, item=environment, **changes(old, values))
            else:
                environment = new_id()
                db.execute("INSERT INTO environments(name,repo,approvals,position,needs_tests,connection_id,workflow,branch,checks,needs_change,id,team_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (*values.values(), environment, team))
                log(db, "environment.added", name, team=team, item=environment, after=values)
        return {"id": environment}

    def remove_place(self, environment: str) -> None:
        with self.db.write() as db:
            row = self._place(db, environment)
            db.execute("DELETE FROM environments WHERE id=?", (environment,))
            log(db, "environment.removed", row["name"], team=row["team_id"], item=environment)

    def lock(self, environment: str, reason) -> None:
        """With a reason nobody can release there. Without one it is open again."""
        reason, person = str(reason or "").strip()[:300], access.current()
        with self.db.write() as db:
            row = self._place(db, environment)
            db.execute("UPDATE environments SET locked=?,locked_by=? WHERE id=?", (reason, person.name if reason else "", environment))
            log(db, "environment.locked", row["name"], "locked" if reason else "open", row["team_id"], environment)

    def freeze(self, data: dict) -> dict:
        name, starts, ends, freeze = str(data.get("name") or "").strip()[:100], _moment(data.get("starts")), _moment(data.get("ends")), new_id()
        if not name or not starts < ends <= starts + 366 * 86400:
            raise AppError("A freeze needs a name, and an end after its start.")
        team = access.team_for_new("release.manage", data.get("team"))
        with self.db.write() as db:
            place = data.get("environment") or None
            if place and self._place(db, place)["team_id"] != team:
                raise NotFound(NO_PLACE)
            db.execute("INSERT INTO freezes VALUES(?,?,?,?,?,?,?)", (freeze, team, place, name, starts, ends, access.current().name))
            log(db, "freeze.added", name, team=team, item=freeze)
        return {"id": freeze}

    def end_freeze(self, freeze: str) -> None:
        with self.db.write() as db:
            row = db.execute("SELECT team_id,name FROM freezes WHERE id=?", (freeze,)).fetchone()
            access.reach(row and row["team_id"], "pipeline.read", ("release",), "That freeze does not exist any more.")
            db.execute("DELETE FROM freezes WHERE id=?", (freeze,))
            log(db, "freeze.ended", row["name"], team=row["team_id"], item=freeze)

    # -- releases ------------------------------------------------------------------------
    def _problems(self, db, place, row: dict) -> list[str]:
        """Everything that stands in the way now. Checked again when the release starts."""
        found, now = [], time.time()
        if place["locked"]:
            found.append(f"{place['name']} is locked by {place['locked_by']}: {place['locked']}")
        for f in db.execute("SELECT name,ends FROM freezes WHERE team_id=? AND (environment_id IS NULL OR environment_id=?) AND starts<=? AND ends>?", (row["team_id"], place["id"], now, now)).fetchall():
            found.append(f"Freeze: {f['name']}.")
        needed = required(place)
        for check in self.checks.values():
            found += check.problems(db, row.get("id"), check.id in needed)
        found += [f"{place['name']} requires the check {name}, but that part of AstraForge is not here. Add it again, or change the environment." for name in sorted(needed - set(self.checks))]
        found += self.reviews.open_for(db, row["team_id"], row["repo"], row["commit_id"])
        if place["needs_tests"]:
            found += self.quality.missing(db, row["team_id"], row["repo"], row["commit_id"])
        before = db.execute("SELECT id,name FROM environments WHERE team_id=? AND lower(repo)=lower(?) AND position<? ORDER BY position DESC LIMIT 1", (row["team_id"], row["repo"], place["position"])).fetchone()
        if before and not db.execute("SELECT 1 AS ok FROM releases WHERE environment_id=? AND commit_id=? AND state='done'", (before["id"], row["commit_id"])).fetchone():
            found.append(f"This commit was not released to {before['name']} yet.")
        late = db.execute("""SELECT count(*) AS n FROM issues WHERE team_id=? AND lower(repo)=lower(?) AND state='open' AND joined_to IS NULL AND severity=4 AND due<?""", (row["team_id"], row["repo"], datetime.date.today().isoformat())).fetchone()["n"]
        if late:
            found.append(f"{late} critical {'issue is' if late == 1 else 'issues are'} past the deadline.")
        return found

    def blockers(self, environment: str, commit: str) -> list[str]:
        """What stands in the way of a release of this commit now. Nothing is asked for."""
        with self.db.read() as db:
            place = self._place(db, environment)
            return self._problems(db, place, {"team_id": place["team_id"], "repo": place["repo"], "commit_id": commit})

    def ask(self, data: dict) -> dict:
        commit, version, emergency = str(data.get("commit") or "").strip().lower(), str(data.get("version") or "").strip()[:80], bool(data.get("emergency"))
        reason, person, release = str(data.get("reason") or "").strip()[:2000], access.current(), new_id()
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit) or not version:
            raise AppError("A release needs a version and the full commit.")
        if emergency and len(reason) < 10:
            raise AppError("Say what the emergency is.")
        with self.db.write() as db:
            place = self._place(db, data.get("environment"))
            self.db.lock(db, "environments", place["id"])
            if db.execute("SELECT 1 AS ok FROM releases WHERE environment_id=? AND state IN ('asked','approved','running')", (place["id"],)).fetchone() and not emergency:
                raise Conflict("Another release to this environment is on its way. Finish or stop it first.")
            row = {"team_id": place["team_id"], "repo": place["repo"], "commit_id": commit}
            problems = self._problems(db, place, row)
            state = "approved" if emergency or not place["approvals"] else "asked"
            db.execute("""INSERT INTO releases(id,team_id,environment_id,repo,commit_id,version,state,emergency,reason,problems,approved,asked_by,asked_name,created) VALUES(?,?,?,?,?,?,?,?,?,?,'[]',?,?,?)""",
                       (release, place["team_id"], place["id"], place["repo"], commit, version, state, int(emergency), reason, json.dumps(problems), person.id, person.name, time.time()))
            log(db, "release.asked", f"{version} to {place['name']}", "emergency" if emergency else state, place["team_id"], release, after={"commit": commit})
            self.notices.wait(db, place["team_id"], "release.approve", f"{'EMERGENCY release' if emergency else 'Release'} {version} to {place['name']}", "deploy/releases")
        return {"id": release, "problems": problems}

    def _release(self, db, release: str, areas=("release", "pipeline"), hold: bool = True):
        row = db.execute("SELECT team_id,environment_id FROM releases WHERE id=?", (release,)).fetchone()
        access.reach(row and row["team_id"], "pipeline.read", areas, GONE)
        if hold:
            self.db.lock(db, "releases", release)
        return db.execute("SELECT * FROM releases WHERE id=?", (release,)).fetchone(), db.execute("SELECT * FROM environments WHERE id=?", (row["environment_id"],)).fetchone()

    def decide(self, release: str, yes: bool) -> None:
        person = access.current()
        with self.db.write() as db:
            row, place = self._release(db, release)
            if row["state"] != "asked":
                raise Conflict("This release does not wait for a decision.")
            not_own(row["asked_by"])
            said = json.loads(row["approved"])
            if any(a["id"] == person.id for a in said):
                raise Conflict("You approved this already.")
            if yes:
                said.append({"id": person.id, "name": person.name, "time": time.time(), "commit": row["commit_id"]})
            state = "refused" if not yes else "approved" if len(said) >= place["approvals"] else "asked"
            db.execute("UPDATE releases SET approved=?,state=? WHERE id=?", (json.dumps(said), state, release))
            log(db, "release.decided", f"{row['version']} to {place['name']}", "approved" if yes else "refused", row["team_id"], release, after={"commit": row["commit_id"]})
            self.notices.say(db, row["team_id"], {row["asked_by"]}, "decided", f"Release {row['version']}: {'approved' if yes else 'refused'}", "deploy/releases")

    def _ready(self, db, release: str):
        row, place = self._release(db, release)
        if row["state"] != "approved":
            raise Conflict("Only an approved release can start." if row["state"] in ("asked", "refused") else "This release has started already.")
        if len({a["id"] for a in json.loads(row["approved"]) if a["commit"] == row["commit_id"]}) < place["approvals"] and not row["emergency"]:
            raise Conflict("This release needs more approvals.")
        problems = self._problems(db, place, dict(row))
        if problems and not row["emergency"]:
            raise Conflict(" ".join(problems))
        return row, place, problems

    def start(self, release: str) -> dict:
        """With a pipeline: asks for the last confirmation. Without one: marks the start, and the pipeline reports the end."""
        with self.db.read() as db:
            self._release(db, release, hold=False)
        for check in self.checks.values():
            check.refresh(release)
        with self.db.write() as db:
            row, place, problems = self._ready(db, release)
            if not place["connection_id"]:
                self._running(db, row, place, problems)
                return {"state": "running"}
        ticket = self.approvals.ask("release", f"Release {row['version']} to {place['name']}", {"release": release}, row["team_id"])
        return {**ticket, "details": [{"label": "Version", "value": row["version"]}, {"label": "Commit", "value": row["commit_id"]}, {"label": "Environment", "value": place["name"]}, {"label": "Repository", "value": row["repo"]}, *({"label": "Emergency", "value": p} for p in problems)]}

    def _running(self, db, row, place, problems) -> None:
        db.execute("UPDATE releases SET state='running',started=?,problems=? WHERE id=?", (time.time(), json.dumps(problems), row["id"]))
        log(db, "release.started", f"{row['version']} to {place['name']}", "emergency" if row["emergency"] else "started", row["team_id"], row["id"], after={"commit": row["commit_id"]})

    def _dispatch(self, payload: dict) -> dict:
        with self.db.read() as db:
            row, place = db.execute("SELECT * FROM releases WHERE id=?", (payload["release"],)).fetchone(), None
            place = row and db.execute("SELECT * FROM environments WHERE id=?", (row["environment_id"],)).fetchone()
        if not place:
            raise NotFound(GONE)
        head = self.github.commit(place["connection_id"], row["repo"], place["branch"])["sha"]  # a pipeline runs the newest commit of a branch
        if head != row["commit_id"]:
            raise Conflict(f"{place['branch']} has a newer commit than the approved one. Ask for a new release.")
        with self.db.write() as db:
            row, place, problems = self._ready(db, payload["release"])
            self._running(db, row, place, problems)
        try:
            return self.github._dispatch({"connection": place["connection_id"], "repo": row["repo"], "workflow": place["workflow"], "branch": place["branch"]})
        except AppError:
            with self.db.write() as db:
                db.execute("UPDATE releases SET state='failed',finished=? WHERE id=?", (time.time(), row["id"]))
            raise

    def finish(self, release: str, data: dict) -> None:
        good, url = data.get("result") == "done", str(data.get("url") or "")
        if data.get("result") not in ("done", "failed", "stopped"):
            raise AppError("The result is done, failed or stopped.")
        with self.db.write() as db:
            row, place = self._release(db, release)
            if row["state"] not in LIVE or data["result"] != "stopped" and row["state"] != "running":
                raise Conflict("This release has finished already, or it has not started.")
            db.execute("UPDATE releases SET state=?,finished=?,url=? WHERE id=?", (data["result"], time.time(), url[:2000] if url.startswith(("https://", "http://")) else "", release))
            log(db, "release.finished", f"{row['version']} to {place['name']}", data["result"], row["team_id"], release)
            if row["emergency"] and data["result"] != "stopped":
                self.notices.wait(db, row["team_id"], "release.approve", f"Emergency release {row['version']} needs a review", "deploy/releases")
        self.tickets.record(row["team_id"], f"{row['version']} {row['reason']} {data.get('tickets') or ''}", "deployment", f"deploy/releases/{release}", f"{row['version']} to {place['name']}", "done" if good else data["result"])

    def review(self, release: str, text) -> None:
        text, person = str(text or "").strip()[:5000], access.current()
        if len(text) < 10:
            raise AppError("Write what happened and what will change.")
        with self.db.write() as db:
            row, place = self._release(db, release)
            if not row["emergency"] or row["state"] not in ("done", "failed") or row["reviewed_name"]:
                raise Conflict("This release does not need a review.")
            not_own(row["asked_by"])
            db.execute("UPDATE releases SET reviewed_by=?,reviewed_name=?,review=? WHERE id=?", (person.id, person.name, text, release))
            log(db, "release.reviewed", f"{row['version']} to {place['name']}", "reviewed", row["team_id"], release)
