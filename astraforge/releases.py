# SPDX-License-Identifier: AGPL-3.0-only
"""Release control: environments, approvals, freezes, locks and the emergency path. A release is one exact commit.

An approval is for this commit, in this environment as it was, by someone who may approve, and for some days. When one of these
is not true any more, the release waits for a new approval. Whoever makes a protection weaker needs a second person.
"""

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
from .second import Second

GONE, NO_PLACE = "That release does not exist any more.", "That environment does not exist any more."
LIVE = ("asked", "approved", "running")
STUCK = 6 * 3600  # how long a started release answers a pipeline that asks whether it may go on
TARGET = ("repo", "connection_id", "workflow", "branch")  # where a release goes. An approval counts only for this


def _moment(value) -> float:
    try:
        found = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise AppError("Enter a real date and time.") from None
    return (found if found.tzinfo else found.replace(tzinfo=datetime.UTC)).timestamp()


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
    def __init__(
        self, db: Database, applications, github, approvals, reviews, quality, notices, tickets, second: Second
    ):
        self.second = second
        (
            self.db,
            self.applications,
            self.github,
            self.reviews,
            self.quality,
            self.notices,
            self.tickets,
            self.approvals,
        ) = db, applications, github, reviews, quality, notices, tickets, approvals
        self.checks: dict[str, Check] = {}
        approvals.handlers["release"] = self._dispatch
        rights = ("release.manage", "release.approve")
        second.handle("environment", rights, lambda item, p: self.save_place(p, item or None))
        second.handle("environment.remove", rights, lambda item, p: self.remove_place(item))
        second.handle("environment.unlock", rights, lambda item, p: self.lock(item, ""))
        second.handle("freeze.end", rights, lambda item, p: self.end_freeze(item))

    # -- environments -------------------------------------------------------------------
    def _place(self, db, environment, areas=("release", "pipeline")):
        row = db.execute("SELECT * FROM environments WHERE id=?", (environment or "",)).fetchone()
        access.reach(row and row["team_id"], "pipeline.read", areas, NO_PLACE)
        return row

    def overview(self) -> dict:
        where, teams = access.only("pipeline.read")
        places = self.db.rows(
            f"SELECT * FROM environments WHERE {where} ORDER BY repo,position,lower(name)",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        freezes = self.db.rows(
            f"SELECT id,team_id AS team,environment_id AS environment,name,starts,ends,person FROM freezes WHERE {where} AND ends>? ORDER BY starts",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
            time.time(),
        )
        rows = self.db.rows(
            f"SELECT * FROM releases WHERE {where} ORDER BY created DESC LIMIT 200",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        now = {}
        for r in reversed(rows):
            if r["state"] == "done":
                now[r["environment_id"]] = {
                    "version": r["version"],
                    "commit": r["commit_id"],
                    "finished": r["finished"],
                }
        names, linked = {p["id"]: p["name"] for p in places}, {}
        for check in self.checks.values():
            for release, links in check.links(where, teams).items():
                linked.setdefault(release, []).extend(links)
        ends, risks = {p["id"]: p["days"] * 86400 for p in places}, self._risks([r for r in rows if r["state"] in LIVE])
        return {
            "environments": [
                {
                    **{
                        k: p[k]
                        for k in (
                            "id",
                            "name",
                            "repo",
                            "position",
                            "approvals",
                            "needs_tests",
                            "locked",
                            "locked_by",
                            "connection_id",
                            "workflow",
                            "branch",
                            "days",
                            "alone",
                            "strict",
                        )
                    },
                    "checks": sorted(required(p)),
                    "team": p["team_id"],
                    "current": now.get(p["id"]),
                }
                for p in places
            ],
            "freezes": freezes,
            "releases": [
                {
                    **self._shape(r, names),
                    "links": linked.get(r["id"], []),
                    "risks": risks.get(r["id"]),
                    "valid_until": self._since(r) + ends.get(r["environment_id"], 0)
                    if r["state"] == "approved"
                    else None,
                }
                for r in rows
            ],
            "checks": [{"id": c.id, "title": c.title} for c in self.checks.values()],
        }

    def _risks(self, rows: list[dict]) -> dict[str, dict]:
        """Open critical and high issues of the repository of each release that is on its way. The numbers count every issue, the titles are only those that this person may see."""
        if not rows:
            return {}
        teams, repos = sorted({r["team_id"] for r in rows}), sorted({r["repo"].lower() for r in rows})
        wanted = f"state='open' AND joined_to IS NULL AND severity>=3 AND team_id IN ({','.join('?' * len(teams))}) AND lower(repo) IN ({','.join('?' * len(repos))})"
        with self.db.read() as db, self.db.everything(db):
            counted = db.execute(
                f"SELECT team_id,lower(repo) AS repo,severity,count(*) AS n FROM issues WHERE {wanted} GROUP BY team_id,lower(repo),severity",  # astraforge-ignore: python-sql-text only ? marks are added
                (*teams, *repos),
            ).fetchall()
        where, able = access.only("scan.read")
        seen = self.db.rows(
            f"SELECT id,title,severity,due,team_id,lower(repo) AS repo FROM issues WHERE {wanted} AND {where} ORDER BY severity DESC,due LIMIT 500",  # astraforge-ignore: python-sql-text only ? marks and our own text are added
            *teams,
            *repos,
            *able,
        )
        out = {}
        for r in rows:
            here = lambda x, r=r: (x["team_id"], x["repo"]) == (r["team_id"], r["repo"].lower())
            number = {c["severity"]: c["n"] for c in counted if here(c)}
            if number:
                out[r["id"]] = {
                    "critical": number.get(4, 0),
                    "high": number.get(3, 0),
                    "issues": [{k: i[k] for k in ("id", "title", "severity", "due")} for i in seen if here(i)][:10],
                }
        return out

    @staticmethod
    def _shape(r: dict, names: dict) -> dict:
        kept = (
            "id",
            "repo",
            "version",
            "state",
            "emergency",
            "reason",
            "asked_name",
            "created",
            "finished",
            "url",
            "reviewed_name",
            "review",
        )
        return {
            **{k: r[k] for k in kept},
            "emergency": bool(r["emergency"]),
            "commit": r["commit_id"],
            "environment": r["environment_id"],
            "place": names.get(r["environment_id"], ""),
            "team": r["team_id"],
            "own": r["asked_by"] == access.current().id,
            "approved": [a["name"] for a in json.loads(r["approved"])],
            "mine": any(a["id"] == access.current().id for a in json.loads(r["approved"])),
            "problems": json.loads(r["problems"]),
            "needs_review": bool(r["emergency"]) and r["state"] in ("done", "failed") and not r["reviewed_name"],
        }

    @staticmethod
    def _since(row) -> float:
        """The oldest approval that counts, or the moment of the request when none was needed."""
        return min([a["time"] for a in json.loads(row["approved"])], default=row["created"])

    @staticmethod
    def _weaker(old, new: dict, checks: set) -> list[str]:
        """What a change of an environment makes easier for whoever releases there."""

        def said(field: str, value) -> str:
            return f"{field}: {old[value]} to {new[value]}"

        found = []
        if new["approvals"] < old["approvals"]:
            found.append(said("Approvals needed", "approvals"))
        if new["name"].lower() != old["name"].lower() and old["approvals"]:
            found.append(f"{said('Name', 'name')}. A pipeline asks under this name whether it may go on")
        if new["days"] > old["days"]:
            found.append(said("Days that an approval lasts", "days"))
        if new["alone"] > old["alone"]:
            found.append("In an emergency, one named person may release alone")
        if new["needs_tests"] < old["needs_tests"]:
            found.append("Passing tests are not needed any more")
        if new["strict"] < old["strict"]:
            found.append("A new critical security issue does not stop a release at once any more")
        found += [f"The check {c} is not needed any more" for c in sorted(required(old) - checks)]
        if new["position"] != old["position"]:
            found.append(said("Order", "position"))
        if new["repo"].lower() != old["repo"].lower():
            found.append(said("Repository", "repo"))
        if old["workflow"] and (new["workflow"], new["connection_id"]) != (old["workflow"], old["connection_id"]):
            found.append("Another pipeline releases there. The one before can be started without a release then")
        return found

    def save_place(self, data: dict, environment: str | None = None) -> dict:
        name, repo = str(data.get("name") or "").strip()[:60], str(data.get("repo") or "").strip()[:200]
        needed, position = int(data.get("approvals") or 0), int(data.get("position") or 0)
        if not name or not repo or not 0 <= needed <= 5 or not 0 <= position <= 50:
            raise AppError("An environment needs a name, a repository and 0 to 5 approvals.")
        days = int(data.get("days") or 7)
        if not 1 <= days <= 90:
            raise AppError("An approval lasts 1 to 90 days.")
        connection, workflow = data.get("connection") or None, int(data["workflow"]) if data.get("workflow") else None
        values = {
            "name": name,
            "repo": repo,
            "approvals": needed,
            "position": position,
            "needs_tests": int(bool(data.get("needs_tests"))),
            "connection_id": connection,
            "workflow": workflow,
            "branch": str(data.get("branch") or "main").strip()[:200],
            "days": days,
            "alone": int(bool(data.get("alone"))),
        }
        checks = {str(c) for c in data.get("checks") or []} | ({"servicenow"} if data.get("needs_change") else set())
        values |= {
            "checks": json.dumps(sorted(checks)),
            "needs_change": int("servicenow" in checks),
            "strict": int(bool(data.get("strict"))),
        }  # the old column too, because the version before still reads it during an update
        if environment:
            with self.db.read() as db:
                old = self._place(db, environment)
            if "strict" not in data:  # a client that does not know it changes nothing about it
                values["strict"] = old["strict"]
            team, weaker = old["team_id"], self._weaker(old, values, checks)
        else:
            team = access.team_for_new("release.manage", data.get("team"))
            weaker = [*(["In an emergency, one named person may release alone"] if values["alone"] else [])]
        if (
            not needed
            and workflow
            and self.db.one(
                "SELECT 1 AS ok FROM environments WHERE team_id=? AND lower(repo)=lower(?) AND workflow=? AND approvals>0 AND id<>?",
                team,
                repo,
                workflow,
                environment or "",
            )
        ):
            weaker.append(
                "Nobody has to approve a release there, and the same pipeline releases to a place where someone has to"
            )
        waits = (
            self.second.need(
                "environment",
                team,
                environment or "",
                f"{'Change' if environment else 'Add'} the environment {name}",
                weaker,
                {**data, "team": team},
            )
            if weaker
            else None
        )
        if waits:
            return waits
        with self.db.write() as db:
            if environment:
                old = self._place(db, environment)
            if checks - set(self.checks) - (required(old) if environment else set()):
                raise NotFound("That check is not part of this copy.")
            if connection:
                row = db.execute(
                    "SELECT team_id,connector,personal FROM connections WHERE id=?", (connection,)
                ).fetchone()
                if (
                    not row
                    or row["team_id"] != team
                    or row["connector"] not in ("github", "gitlab", "azure-devops")
                    or not workflow
                ):
                    raise NotFound("Choose a code connection of this team, and a pipeline.")
                if row["personal"]:
                    raise AppError(
                        "Releases go on when someone is away, so an environment needs a connection of the team."
                    )
            if environment:
                db.execute(
                    "UPDATE environments SET name=?,repo=?,approvals=?,position=?,needs_tests=?,connection_id=?,workflow=?,branch=?,days=?,alone=?,checks=?,needs_change=?,strict=? WHERE id=?",
                    (*values.values(), environment),
                )
                log(db, "environment.changed", name, team=team, item=environment, **changes(old, values))
            else:
                self.db.lock(db, "teams", team)
                if db.execute(
                    "SELECT 1 FROM environments WHERE team_id=? AND lower(repo)=lower(?) AND lower(name)=lower(?)",
                    (team, repo, name),
                ).fetchone():
                    raise Conflict("An environment with that name already exists for this repository.")
                environment = new_id()
                db.execute(
                    "INSERT INTO environments(name,repo,approvals,position,needs_tests,connection_id,workflow,branch,days,alone,checks,needs_change,strict,id,team_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (*values.values(), environment, team),
                )
                log(db, "environment.added", name, team=team, item=environment, after=values)
        return {"id": environment}

    def remove_place(self, environment: str) -> dict | None:
        """Without it nothing asks for an approval any more, so this needs a second person too."""
        with self.db.read() as db:
            row = self._place(db, environment)
        waits = self.second.need(
            "environment.remove",
            row["team_id"],
            environment,
            f"Remove the environment {row['name']}",
            ["Its approvals and checks go with it"],
            {},
        )
        if waits:
            return waits
        with self.db.write() as db:
            row = self._place(db, environment)
            db.execute("DELETE FROM environments WHERE id=?", (environment,))
            log(db, "environment.removed", row["name"], team=row["team_id"], item=environment)

    def lock(self, environment: str, reason) -> dict | None:
        """With a reason nobody can release there. Without one it is open again. Only whoever locked it opens it alone."""
        reason, person = str(reason or "").strip()[:300], access.current()
        if not reason:
            with self.db.read() as db:
                row = self._place(db, environment)
            waits = (
                self.second.need(
                    "environment.unlock",
                    row["team_id"],
                    environment,
                    f"Open {row['name']} again",
                    [f"Locked by {row['locked_by']}: {row['locked']}"],
                    {},
                )
                if row["locked"] and row["locked_person"] != person.id
                else None
            )
            if waits:
                return waits
        with self.db.write() as db:
            row = self._place(db, environment)
            db.execute(
                "UPDATE environments SET locked=?,locked_by=?,locked_person=? WHERE id=?",
                (reason, person.name if reason else "", person.id if reason else "", environment),
            )
            log(db, "environment.locked", row["name"], "locked" if reason else "open", row["team_id"], environment)

    def freeze(self, data: dict) -> dict:
        name, starts, ends, freeze = (
            str(data.get("name") or "").strip()[:100],
            _moment(data.get("starts")),
            _moment(data.get("ends")),
            new_id(),
        )
        if not name or not starts < ends <= starts + 366 * 86400:
            raise AppError("A freeze needs a name, and an end after its start.")
        team = access.team_for_new("release.manage", data.get("team"))
        with self.db.write() as db:
            place = data.get("environment") or None
            if place and self._place(db, place)["team_id"] != team:
                raise NotFound(NO_PLACE)
            db.execute(
                "INSERT INTO freezes(id,team_id,environment_id,name,starts,ends,person,person_id) VALUES(?,?,?,?,?,?,?,?)",
                (freeze, team, place, name, starts, ends, access.current().name, access.current().id),
            )
            log(db, "freeze.added", name, team=team, item=freeze)
        return {"id": freeze}

    def end_freeze(self, freeze: str) -> dict | None:
        with self.db.read() as db:
            row = db.execute("SELECT team_id,name,person_id FROM freezes WHERE id=?", (freeze,)).fetchone()
            access.reach(row and row["team_id"], "pipeline.read", ("release",), "That freeze does not exist any more.")
        waits = (
            self.second.need(
                "freeze.end",
                row["team_id"],
                freeze,
                f"End the freeze {row['name']}",
                ["Releases are possible again"],
                {},
            )
            if row["person_id"] != access.current().id
            else None
        )
        if waits:
            return waits
        with self.db.write() as db:
            row = db.execute("SELECT team_id,name FROM freezes WHERE id=?", (freeze,)).fetchone()
            access.reach(row and row["team_id"], "pipeline.read", ("release",), "That freeze does not exist any more.")
            db.execute("DELETE FROM freezes WHERE id=?", (freeze,))
            log(db, "freeze.ended", row["name"], team=row["team_id"], item=freeze)

    # -- releases ------------------------------------------------------------------------
    def _problems(self, db, place, row: dict) -> list[str]:
        """Everything that stands in the way now. Checked again when the release starts.

        It counts everything, also what this person may not see. What comes back are sentences without titles.
        """
        with self.db.everything(db):
            return self._all_problems(db, place, row)

    def _all_problems(self, db, place, row: dict) -> list[str]:
        found, now = [], time.time()
        if place["locked"]:
            found.append(f"{place['name']} is locked by {place['locked_by']}: {place['locked']}")
        for f in db.execute(
            "SELECT name,ends FROM freezes WHERE team_id=? AND (environment_id IS NULL OR environment_id=?) AND starts<=? AND ends>?",
            (row["team_id"], place["id"], now, now),
        ).fetchall():
            found.append(f"Freeze: {f['name']}.")
        needed = required(place)
        for check in self.checks.values():
            found += check.problems(db, row.get("id"), check.id in needed)
        found += [
            f"{place['name']} requires the check {name}, but that part of AstraForge is not here. Add it again, or change the environment."
            for name in sorted(needed - set(self.checks))
        ]
        found += self.reviews.open_for(db, row["team_id"], row["repo"], row["commit_id"])
        if place["needs_tests"]:
            found += self.quality.missing(db, row["team_id"], row["repo"], row["commit_id"])
        before = db.execute(
            "SELECT id,name FROM environments WHERE team_id=? AND lower(repo)=lower(?) AND position<? ORDER BY position DESC LIMIT 1",
            (row["team_id"], row["repo"], place["position"]),
        ).fetchone()
        if (
            before
            and not db.execute(
                "SELECT 1 AS ok FROM releases WHERE environment_id=? AND commit_id=? AND state='done'",
                (before["id"], row["commit_id"]),
            ).fetchone()
        ):
            found.append(f"This commit was not released to {before['name']} yet.")
        critical = db.execute(
            "SELECT due FROM issues WHERE team_id=? AND lower(repo)=lower(?) AND state='open' AND joined_to IS NULL AND severity=4",
            (row["team_id"], row["repo"]),
        ).fetchall()
        late = sum(i["due"] < datetime.date.today().isoformat() for i in critical)
        if critical and place["strict"]:
            found.append(f"{len(critical)} critical {'issue is' if len(critical) == 1 else 'issues are'} open.")
        elif late:
            found.append(f"{late} critical {'issue is' if late == 1 else 'issues are'} past the deadline.")
        return found

    def blockers(self, environment: str, commit: str) -> list[str]:
        """What stands in the way of a release of this commit now. Nothing is asked for."""
        with self.db.read() as db:
            place = self._place(db, environment)
            return self._problems(db, place, {"team_id": place["team_id"], "repo": place["repo"], "commit_id": commit})

    def ask(self, data: dict) -> dict:
        commit, version, emergency = (
            str(data.get("commit") or "").strip().lower(),
            str(data.get("version") or "").strip()[:80],
            bool(data.get("emergency")),
        )
        reason, person, release = str(data.get("reason") or "").strip()[:2000], access.current(), new_id()
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit) or not version:
            raise AppError("A release needs a version and the full commit.")
        if emergency and len(reason) < 10:
            raise AppError("Say what the emergency is.")
        with self.db.write() as db:
            place = self._place(db, data.get("environment"))
            self.db.lock(db, "environments", place["id"])
            if (
                db.execute(
                    "SELECT 1 AS ok FROM releases WHERE environment_id=? AND state IN ('asked','approved','running')",
                    (place["id"],),
                ).fetchone()
                and not emergency
            ):
                raise Conflict("Another release to this environment is on its way. Finish or stop it first.")
            row = {"team_id": place["team_id"], "repo": place["repo"], "commit_id": commit}
            problems = self._problems(db, place, row)
            alone = emergency and place["alone"] and person.can("release.emergency", place["team_id"])
            needs = (
                0 if alone else min(1, place["approvals"]) if emergency else place["approvals"]
            )  # an emergency skips the queue, not the second person
            state = "approved" if not needs else "asked"
            db.execute(
                """INSERT INTO releases(id,team_id,environment_id,repo,commit_id,version,state,emergency,reason,problems,approved,asked_by,asked_name,created,needs,target) VALUES(?,?,?,?,?,?,?,?,?,?,'[]',?,?,?,?,?)""",
                (
                    release,
                    place["team_id"],
                    place["id"],
                    place["repo"],
                    commit,
                    version,
                    state,
                    int(emergency),
                    reason,
                    json.dumps(problems),
                    person.id,
                    person.name,
                    time.time(),
                    needs,
                    self._target(place),
                ),
            )
            log(
                db,
                "release.asked",
                f"{version} to {place['name']}",
                "emergency" if emergency else state,
                place["team_id"],
                release,
                after={"commit": commit},
            )
            self.notices.wait(
                db,
                place["team_id"],
                "release.approve",
                f"{'EMERGENCY release' if emergency else 'Release'} {version} to {place['name']}",
                "deploy/releases",
            )
        return {"id": release, "problems": problems, "state": state}

    def _release(self, db, release: str, areas=("release", "pipeline"), hold: bool = True):
        row = db.execute("SELECT team_id,environment_id FROM releases WHERE id=?", (release,)).fetchone()
        access.reach(row and row["team_id"], "pipeline.read", areas, GONE)
        if hold:
            self.db.lock(db, "releases", release)
        return db.execute("SELECT * FROM releases WHERE id=?", (release,)).fetchone(), db.execute(
            "SELECT * FROM environments WHERE id=?", (row["environment_id"],)
        ).fetchone()

    @staticmethod
    def _target(place) -> str:
        return json.dumps({k: place[k] for k in TARGET})

    def _needs(self, row, place) -> int:
        """The stricter of the two rules: the one when it was asked for, and the one now."""
        return row["needs"] if row["emergency"] else max(row["needs"], place["approvals"])

    def _counted(self, db, row, place) -> list[dict]:
        """The approvals that still count: for this commit, not too old, and by someone who may approve today."""
        may, oldest = (
            {p["id"] for p in self.notices.people.who_can("release.approve", row["team_id"], db)},
            time.time() - place["days"] * 86400,
        )
        return [
            a
            for a in json.loads(row["approved"])
            if a["commit"] == row["commit_id"] and a["time"] > oldest and a["id"] in may
        ]

    def _old(self, db, row, place) -> str:
        """Why an approval does not count any more, or nothing."""
        given = json.loads(row["approved"])
        if row["target"] and row["target"] != self._target(place):
            return f"{place['name']} was changed after the approval."
        if self._since(row) <= time.time() - place["days"] * 86400:
            return f"The approval is older than {place['days']} days."
        if len(self._counted(db, row, place)) < min(len(given), self._needs(row, place)):
            return "Someone who approved it may not approve releases any more."
        if not row["emergency"] and given:
            new = db.execute(
                "SELECT title FROM issues WHERE team_id=? AND lower(repo)=lower(?) AND state='open' AND joined_to IS NULL AND severity=4 AND first_seen>? ORDER BY first_seen LIMIT 1",
                (row["team_id"], row["repo"], max(a["time"] for a in given)),
            ).fetchone()
            if new:
                return "A critical security issue was found after the approval."
        return ""

    def _renew(self, release: str) -> None:
        """Before a start: takes back an approval that does not count any more, keeps that, and then says so."""
        with self.db.write() as db:
            found = db.execute("SELECT * FROM releases WHERE id=?", (release,)).fetchone()
            place = found and db.execute("SELECT * FROM environments WHERE id=?", (found["environment_id"],)).fetchone()
            why = self._old(db, found, place) if place and found["state"] == "approved" else ""
            if why:
                self._again(db, found, place, why)
        if why:
            raise Conflict(
                why + (" Someone has to approve it again." if self._needs(found, place) else " Ask for a new release.")
            )

    def _again(self, db, row, place, why: str) -> None:
        state = "asked" if self._needs(row, place) else "stopped"
        db.execute(
            "UPDATE releases SET state=?,approved='[]',target=? WHERE id=?", (state, self._target(place), row["id"])
        )
        log(
            db,
            "release.expired",
            f"{row['version']} to {place['name']}",
            why,
            row["team_id"],
            row["id"],
            after={"commit": row["commit_id"]},
        )
        if state == "asked":
            self.notices.wait(
                db,
                row["team_id"],
                "release.approve",
                f"Release {row['version']} to {place['name']} needs a new approval",
                "deploy/releases",
            )

    def expire(self) -> dict:
        """Every hour, so that the list tells the truth also when nobody presses Start."""
        ended = 0
        for r in self.db.rows("SELECT id FROM releases WHERE state='approved'"):
            with self.db.write() as db:
                row = db.execute("SELECT * FROM releases WHERE id=?", (r["id"],)).fetchone()
                place = db.execute("SELECT * FROM environments WHERE id=?", (row["environment_id"],)).fetchone()
                why = self._old(db, row, place) if place and row["state"] == "approved" else ""
                if why:
                    self._again(db, row, place, why)
                    ended += 1
        return {"ended": ended}

    def decide(self, release: str, yes: bool) -> None:
        person = access.current()
        with self.db.write() as db:
            row, place = self._release(db, release)
            if row["state"] != "asked":
                raise Conflict("This release does not wait for a decision.")
            not_own(row["asked_by"], db)
            said = (
                self._counted(db, row, place) if row["target"] in ("", self._target(place)) else []
            )  # approvals for a place that was changed since do not count
            if any(a["id"] == person.id for a in said):
                raise Conflict("You approved this already.")
            if yes:
                said.append({"id": person.id, "name": person.name, "time": time.time(), "commit": row["commit_id"]})
            state = "refused" if not yes else "approved" if len(said) >= self._needs(row, place) else "asked"
            db.execute(
                "UPDATE releases SET approved=?,state=?,target=? WHERE id=?",
                (json.dumps(said), state, self._target(place), release),
            )
            log(
                db,
                "release.decided",
                f"{row['version']} to {place['name']}",
                "approved" if yes else "refused",
                row["team_id"],
                release,
                after={"commit": row["commit_id"]},
            )
            self.notices.say(
                db,
                row["team_id"],
                {row["asked_by"]},
                "decided",
                f"Release {row['version']}: {'approved' if yes else 'refused'}",
                "deploy/releases",
            )

    def _ready(self, db, release: str):
        row, place = self._release(db, release)
        if row["state"] != "approved":
            raise Conflict(
                "Only an approved release can start."
                if row["state"] in ("asked", "refused")
                else "This release has started already."
            )
        if len({a["id"] for a in self._counted(db, row, place)}) < self._needs(row, place):
            raise Conflict("This release needs more approvals.")
        problems = self._problems(db, place, dict(row))
        if problems and not row["emergency"]:
            raise Conflict(" ".join(problems))
        return row, place, problems

    def start(self, release: str) -> dict:
        """With a pipeline: asks for the last confirmation. Without one: marks the start, and the pipeline reports the end."""
        with self.db.read() as db:
            self._release(db, release, hold=False)
        self._renew(release)
        for check in self.checks.values():
            check.refresh(release)
        with self.db.write() as db:
            row, place, problems = self._ready(db, release)
            if not place["connection_id"]:
                self._running(db, row, place, problems)
                return {"state": "running"}
        ticket = self.approvals.ask(
            "release", f"Release {row['version']} to {place['name']}", {"release": release}, row["team_id"]
        )
        return {
            **ticket,
            "details": [
                {"label": "Version", "value": row["version"]},
                {"label": "Commit", "value": row["commit_id"]},
                {"label": "Environment", "value": place["name"]},
                {"label": "Repository", "value": row["repo"]},
                *({"label": "Emergency", "value": p} for p in problems),
            ],
        }

    def _running(self, db, row, place, problems) -> None:
        db.execute(
            "UPDATE releases SET state='running',started=?,problems=? WHERE id=?",
            (time.time(), json.dumps(problems), row["id"]),
        )
        log(
            db,
            "release.started",
            f"{row['version']} to {place['name']}",
            "emergency" if row["emergency"] else "started",
            row["team_id"],
            row["id"],
            after={"commit": row["commit_id"]},
        )

    def _dispatch(self, payload: dict) -> dict:
        with self.db.read() as db:
            row, place = db.execute("SELECT * FROM releases WHERE id=?", (payload["release"],)).fetchone(), None
            place = row and db.execute("SELECT * FROM environments WHERE id=?", (row["environment_id"],)).fetchone()
        if not place:
            raise NotFound(GONE)
        self._renew(row["id"])
        head = self.github.commit(place["connection_id"], row["repo"], place["branch"])[
            "sha"
        ]  # a pipeline runs the newest commit of a branch
        if head != row["commit_id"]:
            raise Conflict(f"{place['branch']} has a newer commit than the approved one. Ask for a new release.")
        with self.db.write() as db:
            row, place, problems = self._ready(db, payload["release"])
            self._running(db, row, place, problems)
        try:
            return self.github._dispatch(
                {
                    "connection": place["connection_id"],
                    "repo": row["repo"],
                    "workflow": place["workflow"],
                    "branch": place["branch"],
                }
            )
        except AppError:
            with self.db.write() as db:
                db.execute("UPDATE releases SET state='failed',finished=? WHERE id=?", (time.time(), row["id"]))
            raise

    def may_go(self, data: dict) -> dict:
        """The question of a pipeline before it deploys: may this commit go there now? Any other answer than yes is an error, so the pipeline stops.

        So a run that someone started in GitHub, GitLab or Azure DevOps needs the same approved release as one that started here.
        """
        commit, repo, name = (
            str(data.get("commit") or "").strip().lower(),
            str(data.get("repo") or "").strip(),
            str(data.get("environment") or "").strip(),
        )
        where, teams = access.only("pipeline.read")
        places = self.db.rows(
            f"SELECT * FROM environments WHERE {where} AND lower(repo)=lower(?) AND (lower(name)=lower(?) OR id=?)",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
            repo,
            name,
            name,
        )
        if len(places) != 1:
            raise NotFound(NO_PLACE if not places else "Several teams have an environment with this name. Use its id.")
        place = places[0]
        row = self.db.one(
            "SELECT * FROM releases WHERE environment_id=? AND commit_id=? AND state IN ('approved','running') ORDER BY created DESC LIMIT 1",
            place["id"],
            commit,
        )
        if not row:
            with self.db.write() as db:
                log(
                    db,
                    "release.stopped",
                    f"{commit[:12] or 'no commit'} to {place['name']}",
                    "a pipeline asked, and there is no approved release",
                    place["team_id"],
                    place["id"],
                )
            raise Conflict(
                f"There is no approved release of this commit to {place['name']}. Ask for one in AstraForge."
            )
        if row["state"] == "running":
            if time.time() - row["started"] > STUCK:
                raise Conflict("This release started too long ago. Finish it, and ask for a new one.")
            if place["locked"]:
                raise Conflict(f"{place['name']} is locked by {place['locked_by']}: {place['locked']}")
        else:
            self._renew(row["id"])
            for check in self.checks.values():
                check.refresh(row["id"])
            with self.db.write() as db:
                found, place, problems = self._ready(db, row["id"])
                self._running(db, found, place, problems)
        with self.db.write() as db:
            log(
                db,
                "release.went",
                f"{row['version']} to {place['name']}",
                "a pipeline asked and may go on",
                row["team_id"],
                row["id"],
                after={"commit": commit},
            )
        return {"go": True, "release": row["id"], "version": row["version"]}

    def guards(self, repo: str, workflow: int) -> str:
        """The environment that this pipeline belongs to, if one does. Then it starts only through a release."""
        with access.acting_as(access.SYSTEM):  # also when it belongs to another team that works on the same repository
            found = self.db.one(
                "SELECT name FROM environments WHERE lower(repo)=lower(?) AND workflow=? ORDER BY position DESC LIMIT 1",
                repo,
                workflow,
            )
        return found["name"] if found else ""

    def finish(self, release: str, data: dict) -> None:
        good, url = data.get("result") == "done", str(data.get("url") or "")
        if data.get("result") not in ("done", "failed", "stopped"):
            raise AppError("The result is done, failed or stopped.")
        with self.db.write() as db:
            row, place = self._release(db, release)
            if row["state"] not in LIVE or data["result"] != "stopped" and row["state"] != "running":
                raise Conflict("This release has finished already, or it has not started.")
            db.execute(
                "UPDATE releases SET state=?,finished=?,url=? WHERE id=?",
                (data["result"], time.time(), url[:2000] if url.startswith(("https://", "http://")) else "", release),
            )
            log(db, "release.finished", f"{row['version']} to {place['name']}", data["result"], row["team_id"], release)
            if row["emergency"] and data["result"] != "stopped":
                self.notices.wait(
                    db,
                    row["team_id"],
                    "release.approve",
                    f"Emergency release {row['version']} needs a review",
                    "deploy/releases",
                )
        self.tickets.record(
            row["team_id"],
            f"{row['version']} {row['reason']} {data.get('tickets') or ''}",
            "deployment",
            f"deploy/releases/{release}",
            f"{row['version']} to {place['name']}",
            "done" if good else data["result"],
        )

    def review(self, release: str, text) -> None:
        text, person = str(text or "").strip()[:5000], access.current()
        if len(text) < 10:
            raise AppError("Write what happened and what will change.")
        with self.db.write() as db:
            row, place = self._release(db, release)
            if not row["emergency"] or row["state"] not in ("done", "failed") or row["reviewed_name"]:
                raise Conflict("This release does not need a review.")
            not_own(row["asked_by"], db)
            db.execute(
                "UPDATE releases SET reviewed_by=?,reviewed_name=?,review=? WHERE id=?",
                (person.id, person.name, text, release),
            )
            log(db, "release.reviewed", f"{row['version']} to {place['name']}", "reviewed", row["team_id"], release)
