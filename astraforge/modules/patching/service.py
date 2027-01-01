# SPDX-License-Identifier: AGPL-3.0-only
"""What is old, in the repositories and on the machines of a team, and when to update it. It reports and prepares. It never installs anything."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import re
import secrets
import time
from pathlib import Path

from ... import __version__, access, updates
from ...coding import COPIES, HOSTS
from ...db import new_id
from ...errors import AppError, Conflict, ServiceError
from ...github import check_any_repo, check_branch
from ...history import log
from . import sources

WEEK, QUIET = 7 * 86400, 14 * 86400  # how often everything is looked at, and when a machine counts as silent
GONE = "This is not looked at any more."
TEXT = {
    "attacked": "Used in attacks",
    "weak": "Known weakness",
    "ended": "Support has ended",
    "update": "Update",
    "major": "New main version",
    "current": "Up to date",
    "unknown": "Unknown",
}
ORDER = {s: n for n, s in enumerate(TEXT)}
UNSURE = "The same main version is a promise of its authors and not a proof. Run your tests before you use it."


def today() -> datetime.date:
    return datetime.datetime.now(datetime.UTC).date()


class Patching:
    def __init__(self, app):
        self.app, self.db = app, app.db
        app.jobs.every("patching.plan", 86400, lambda payload, job: self.plan())
        app.jobs.handlers["patching.place"] = lambda payload, job: self.run(payload["place"])
        app.jobs.handlers["patching.attacks"] = lambda payload, job: self.read_attacks()
        app.jobs.handlers["patching.support"] = lambda payload, job: self.read_support(payload["machine"])
        app.hooks["patching"] = self.reported

    # -- repositories ------------------------------------------------------------------------
    def _place(self, place: str, right: str = "scan.read") -> dict:
        row = self.db.one("SELECT * FROM patch_places WHERE id=?", place)
        access.reach(row and row["team_id"], right, ("scan",), GONE)
        return row

    def watch(self, q: dict) -> dict:
        """Whoever adds a repository lends it their right to read code. It stops when this person loses that right."""
        connection, repo = (
            self.app.connectors.shared(self.app.connectors.get(str(q.get("connection") or ""))),
            check_any_repo(str(q.get("repo") or "").strip()),
        )
        if connection["connector"] not in HOSTS:
            raise AppError("Choose a connection to GitHub, GitLab or Azure DevOps.")
        team, me, place = connection["team_id"], access.current(), new_id()
        access.require("scan.run", team)
        access.require("code.read", team)
        branch = str(q.get("branch") or "").strip()
        branch = check_branch(branch) if branch else self.app.github.branches(connection["id"], repo)["default"]
        with self.db.write() as db:
            if not db.execute(
                "INSERT INTO patch_places(id,team_id,connection_id,repo,branch,person_id,author,created) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (place, team, connection["id"], repo, branch, me.id, me.name, time.time()),
            ).rowcount:
                raise Conflict("This branch is looked at already.")
            log(db, "patching.watched", f"{repo} {branch}", "on", team, place)
        return {"id": place, "job": self._soon(place, "new")}

    def unwatch(self, place: str) -> None:
        row = self._place(place, "scan.run")
        with self.db.write() as db:
            db.execute("DELETE FROM patch_places WHERE id=?", (place,))
            log(db, "patching.watched", f"{row['repo']} {row['branch']}", "off", row["team_id"], place)

    def ask(self, place: str) -> dict:
        self._place(place, "scan.run")
        return {"job": self._soon(place, f"ask:{int(time.time() // 10)}")}

    def _soon(self, place: str, why: str) -> str:
        """A person can follow the job that they asked for. The daily one belongs to the system."""
        return self.app.jobs.add("patching.place", {"place": place}, once=f"patching:{place}:{why}")

    def plan(self) -> dict:
        """Once a day: the list of attacks, and each repository and machine that was not looked at for a week."""
        old = time.time() - WEEK + 3600
        week = int(time.time() // 86400)
        places, machines = (
            self.db.rows("SELECT id FROM patch_places WHERE checked IS NULL OR checked<?", old),
            self.db.rows("SELECT id FROM patch_machines WHERE reported IS NOT NULL"),
        )
        if (
            places or machines or self.db.one("SELECT 1 AS ok FROM issues WHERE state='open' LIMIT 1")
        ):  # someone who does not use this makes no request to anyone
            self.app.jobs.add("patching.attacks", {}, once=f"patching.attacks:{week}")
        for row in places:
            self._soon(row["id"], str(week))
        for row in machines:
            self.app.jobs.add(
                "patching.support", {"machine": row["id"]}, once=f"patching.support:{row['id']}:{week // 7}"
            )
        return {"repositories": len(places)}

    def _actor(self, row: dict) -> access.Actor:
        owner = (
            access.LOCAL_PERSON
            if row["person_id"] == access.LOCAL_PERSON.id and not self.db.shared
            else self.app.people.actor(row["person_id"])
        )
        if not owner or not owner.can("code.read", row["team_id"]) or not owner.can("scan.run", row["team_id"]):
            raise AppError(f"{row['author']} may not read this code any more. Someone else has to add the repository.")
        rights = owner.within(row["team_id"]).rights[row["team_id"]] & {
            "connection.read",
            "code.read",
            "scan.read",
            "scan.run",
        }
        return access.Actor(
            f"patching:{row['id']}", f"Patching: {row['repo']}"[:80], {row["team_id"]: frozenset(rights)}
        )

    def run(self, place: str) -> dict:
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT * FROM patch_places WHERE id=?", place)
        if not row:
            return {"skipped": True}
        error, items = "", None
        try:
            with access.acting_as(self._actor(row), ("code.read",)):
                files = COPIES.of(self.app, row["connection_id"], row["repo"], row["branch"], everything=True)
            items, error = sources.look(sources.libraries(files), today())
        except AppError as exc:
            error = str(exc)
            if isinstance(exc, ServiceError):
                raise
        finally:
            with access.acting_as(access.SYSTEM), self.db.write() as db:
                if (
                    db.execute(
                        "UPDATE patch_places SET checked=CASE WHEN ?=1 THEN ? ELSE checked END,error=? WHERE id=? RETURNING id",
                        (int(items is not None), time.time(), error[:500], place),
                    ).fetchone()
                    and items is not None
                ):
                    self._keep(db, row["team_id"], items, place=place)
        self._warn(row["team_id"])
        return {"libraries": len(items or [])}

    def _keep(self, db, team: str, items: list[dict], place: str | None = None, machine: str | None = None) -> None:
        """Replaces what was known. An item keeps its id as long as it stays, so a link and a ticket keep their meaning."""
        where, owner = ("place_id", place) if place else ("machine_id", machine)
        old = {
            (r["path"], r["ecosystem"], r["name"], r["version"]): r["id"]
            for r in db.execute(
                f"SELECT id,path,ecosystem,name,version FROM patch_items WHERE {where}=?",  # astraforge-ignore: python-sql-text one of two names from this line
                (owner,),
            ).fetchall()
        }
        db.execute(
            f"DELETE FROM patch_items WHERE {where}=?",  # astraforge-ignore: python-sql-text one of two names from the line above
            (owner,),
        )
        attacked = self.attacked()
        for i in items:
            about = [
                {**a, "attack": attacked[c]["added"]}
                if (c := next((c for c in a["cves"] if c in attacked), None))
                else a
                for a in i.get("about", [])
            ]
            state = (
                "attacked"
                if any("attack" in a for a in about)
                else "ended"
                if i.get("ended")
                else "weak"
                if about or i.get("security")
                else "update"
                if i.get("better")
                else "major"
                if i.get("newest")
                else "current"
                if i.get("known", True)
                else "unknown"
            )
            db.execute(
                "INSERT INTO patch_items(id,team_id,place_id,machine_id,kind,ecosystem,name,path,version,better,better_date,newest,newest_date,ends,state,about,checked) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    old.get((i.get("path", ""), i.get("ecosystem", ""), i["name"], i["version"])) or new_id(),
                    team,
                    place,
                    machine,
                    i.get("kind", "library"),
                    i.get("ecosystem", ""),
                    i["name"],
                    i.get("path", ""),
                    i["version"],
                    i.get("better", ""),
                    i.get("better_date", ""),
                    i.get("newest", "") if i.get("newest") != i.get("better") else "",
                    i.get("newest_date", ""),
                    i.get("ends", ""),
                    state,
                    json.dumps(about),
                    time.time(),
                ),
            )

    # -- attacks ------------------------------------------------------------------------------------
    def attacked(self) -> dict[str, dict]:
        return {a["cve"]: a for a in json.loads(self.db.setting("patching_attacks", "[]"))}

    def read_attacks(self) -> dict:
        found = sources.attacks()
        self.db.set_setting("patching_attacks", json.dumps(found))
        self.db.set_setting("patching_attacks_read", str(int(time.time())))
        known, teams = {a["cve"]: a for a in found}, set()
        with self.db.write() as db:
            for r in db.execute(
                "SELECT id,team_id,about FROM patch_items WHERE about<>'[]' AND state<>'attacked'"
            ).fetchall():
                about = json.loads(r["about"])
                marked = [
                    {**a, "attack": known[c]["added"]} if (c := next((c for c in a["cves"] if c in known), None)) else a
                    for a in about
                ]
                if marked != about:
                    db.execute(
                        "UPDATE patch_items SET state='attacked',about=? WHERE id=?", (json.dumps(marked), r["id"])
                    )
                    teams.add(r["team_id"])
        for team in teams | {
            r["team_id"] for r in self.db.rows("SELECT DISTINCT team_id FROM issues WHERE state='open' AND numbers<>''")
        }:
            self._warn(team)
        return {"attacks": len(found)}

    def _issues(self, team: str) -> list[dict]:
        """Open issues of Astra Cops with a weakness from the list."""
        known = self.attacked()
        rows = self.db.rows(
            "SELECT id,title,numbers,repo,due FROM issues WHERE team_id=? AND state='open' AND joined_to IS NULL AND numbers<>''",
            team,
        )
        return [
            {**r, "cve": cve, "added": known[cve]["added"]}
            for r in rows
            if (cve := next((c for c in sources.CVE.findall(r["numbers"]) if c in known), None))
        ]

    def _warn(self, team: str) -> None:
        """One message for each new thing that attackers use, to everyone who may scan in the team."""
        with access.acting_as(access.SYSTEM):
            rows = [
                (
                    None,
                    f"{r['name']} {r['version']}",
                    r["id"],
                    next((c for a in json.loads(r["about"]) if a.get("attack") for c in a["cves"]), ""),
                )
                for r in self.db.rows(
                    "SELECT id,name,version,about FROM patch_items WHERE team_id=? AND state='attacked'", team
                )
            ]
            rows += [(r["id"], r["title"], r["id"], r["cve"]) for r in self._issues(team)]
            with self.db.write() as db:
                for issue, title, item, cve in rows:
                    if db.execute(
                        "INSERT INTO patch_told(team_id,item,cve,time) VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
                        (team, title[:200], cve, time.time()),
                    ).rowcount:
                        people = {p["id"] for p in self.app.people.who_can("scan.run", team, db)}
                        self.app.notices.say(
                            db,
                            team,
                            people,
                            "attacked",
                            f"{title[:200]} ({cve})",
                            "patching",
                            "CISA has it on the list of weaknesses that attackers use now.",
                            once=f"attack:{team}:{cve}:{hashlib.sha256(title.encode()).hexdigest()[:16]}",
                            right="scan.read",
                            about=(("issue", issue),) if issue else (),
                        )

    # -- machines -------------------------------------------------------------------------------------
    def _machine(self, machine: str, right: str = "scan.read") -> dict:
        row = self.db.one("SELECT * FROM patch_machines WHERE id=?", machine)
        access.reach(row and row["team_id"], right, ("scan",), GONE)
        return row

    def add_machine(self, q: dict) -> dict:
        name, team, machine, key = (
            " ".join(str(q.get("name") or "").split())[:80],
            access.team_for_new("scan.run", q.get("team")),
            new_id(),
            secrets.token_urlsafe(32),
        )
        if not name:
            raise AppError("Enter the name of the machine.")
        with self.db.write() as db:
            if db.execute("SELECT count(*) AS n FROM patch_machines WHERE team_id=?", (team,)).fetchone()["n"] >= 2000:
                raise AppError("A team can have 2,000 machines here.")
            db.execute(
                "INSERT INTO patch_machines(id,team_id,name,key_hash,created) VALUES(?,?,?,?,?)",
                (machine, team, name, hashlib.sha256(key.encode()).hexdigest(), time.time()),
            )
            log(db, "patching.machine", name, "added", team, machine)
        return {"id": machine, "key": key, "path": f"/hooks/patching/{machine}"}

    def remove_machine(self, machine: str) -> None:
        row = self._machine(machine, "scan.run")
        with self.db.write() as db:
            db.execute("DELETE FROM patch_machines WHERE id=?", (machine,))
            log(db, "patching.machine", row["name"], "removed", row["team_id"], machine)

    def reported(self, machine: str, body: bytes, headers: dict) -> bool:
        """A machine tells what it is missing. Its key can do only this, and only for this machine."""
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT * FROM patch_machines WHERE id=?", machine)
            given = hashlib.sha256(
                (headers.get("x-astraforge-key") or headers.get("X-AstraForge-Key") or "").encode()
            ).hexdigest()
            if not hmac.compare_digest(given, row["key_hash"] if row else "0" * 64) or not row:
                return False
            try:
                self._take(row, json.loads(body))
            except (ValueError, RecursionError, AppError):
                return False
            self.app.jobs.add(
                "patching.support", {"machine": machine}, once=f"patching.support:{machine}:{int(time.time() // 3600)}"
            )
        return True

    def bring(self, machine: str, text: str) -> dict:
        """The same report from a file, for a machine that cannot reach this server."""
        row = self._machine(machine, "scan.run")
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            raise AppError("This file is not a report. Make it with the script of AstraForge.") from None
        self._take(row, data)
        with self.db.write() as db:
            log(db, "patching.machine", row["name"], "report from a file", row["team_id"], machine)
        return {
            "job": self.app.jobs.add(
                "patching.support", {"machine": machine}, once=f"patching.support:{machine}:{int(time.time() // 10)}"
            )
        }

    @staticmethod
    def _word(value, most: int = 100) -> str:
        return re.sub(r"[^\w .,:+~/()@-]", "", str(value or ""))[:most].strip()

    def _take(self, row: dict, data) -> None:
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("updates"), list)
            or not self._word(data.get("system"))
        ):
            raise AppError("This file is not a report. Make it with the script of AstraForge.")
        word, items = self._word, []
        for u in data["updates"][:3000]:
            if isinstance(u, dict) and word(u.get("name")):
                items.append(
                    {
                        "kind": "system",
                        "name": word(u.get("name"), 200),
                        "version": word(u.get("now"), 80),
                        "better": word(u.get("to"), 80) or "available",
                        "security": bool(u.get("security")),
                    }
                )
        products = [
            {
                "kind": "software",
                "ecosystem": word(s.get("product")).lower(),
                "name": word(s.get("product")).lower(),
                "version": word(s.get("version"), 80),
                "known": False,
            }
            for s in (data.get("software") or [])[:50]
            if isinstance(s, dict) and word(s.get("version")) and word(s.get("product")).lower() in sources.PRODUCTS
        ]
        system = {
            "kind": "os",
            "ecosystem": word(data["system"]).lower(),
            "name": word(data.get("label")) or word(data["system"]),
            "version": word(data.get("version"), 80),
            "known": False,
        }
        with self.db.write() as db:
            db.execute(
                "UPDATE patch_machines SET system=?,version=?,restart=?,reported=? WHERE id=?",
                (system["name"], system["version"], int(bool(data.get("restart"))), time.time(), row["id"]),
            )
            unique = {(i["kind"], i["name"], i["version"]): i for i in [system, *products, *items]}
            self._keep(db, row["team_id"], [{**i, "path": i["kind"]} for i in unique.values()], machine=row["id"])

    def read_support(self, machine: str) -> dict:
        """Adds until when the system and the databases of a machine are supported."""
        rows, answers = (
            self.db.rows("SELECT * FROM patch_items WHERE machine_id=? AND kind IN ('os','software')", machine),
            {},
        )
        for r in rows:
            key = (r["ecosystem"], r["version"])
            answers[key] = answers.get(key) or sources.support(*key)
        with self.db.write() as db:
            for r in rows:
                found = answers[(r["ecosystem"], r["version"])]
                if found:
                    state = "ended" if found["ended"] else "update" if found["better"] else "current"
                    db.execute(
                        "UPDATE patch_items SET ends=?,better=?,better_date=?,state=?,checked=? WHERE id=?",
                        (
                            found["ends"],
                            found["better"],
                            found["better_date"] if found["better"] else "",
                            state,
                            time.time(),
                            r["id"],
                        ),
                    )
        return {"looked": len(rows)}

    # -- reading -----------------------------------------------------------------------------------
    @staticmethod
    def _shape(r: dict) -> dict:
        about = json.loads(r["about"])
        return {
            **{
                k: r[k]
                for k in (
                    "id",
                    "kind",
                    "ecosystem",
                    "name",
                    "path",
                    "version",
                    "better",
                    "better_date",
                    "newest",
                    "newest_date",
                    "ends",
                    "state",
                    "checked",
                )
            },
            "team": r["team_id"],
            "place": r["place_id"],
            "machine": r["machine_id"],
            "about": about,
            "text": TEXT[r["state"]],
            "fixed": bool(r["better"])
            and all(
                any(sources.parts(r["better"]) >= sources.parts(f) for f in a["fixed"] if sources.parts(f))
                for a in about
                if a["fixed"]
            )
            and all(a["fixed"] for a in about),
        }

    def items(self, q: dict, most: int = 2000) -> list[dict]:
        where, values = access.only("scan.read", "p.team_id")
        for name, column in (("place", "p.place_id"), ("machine", "p.machine_id"), ("state", "p.state")):
            if q.get(name):
                where, values = f"{where} AND {column}=?", [*values, str(q[name])[:32]]
        if q.get("urgent"):
            where += " AND p.state IN ('attacked','weak','ended')"
        elif not q.get("all") and not q.get("state"):
            where += " AND p.state NOT IN ('current','unknown')"
        for word in str(q.get("text") or "").lower().split()[:6]:
            where, values = (
                where + " AND lower(p.name || ' ' || coalesce(l.repo,'') || ' ' || coalesce(m.name,'')) LIKE ?",
                [*values, "%" + re.sub(r"[%_\\]", "", word)[:60] + "%"],
            )
        rows = self.db.rows(
            f"SELECT p.*,l.repo,m.name AS host FROM patch_items p LEFT JOIN patch_places l ON l.id=p.place_id LEFT JOIN patch_machines m ON m.id=p.machine_id WHERE {where}",  # astraforge-ignore: python-sql-text the added parts are our own text with ? marks
            *values,
        )
        return [
            {**self._shape(r), "where": r["repo"] or r["host"]}
            for r in sorted(
                rows, key=lambda r: (ORDER[r["state"]], (r["repo"] or r["host"] or "").lower(), r["name"].lower())
            )
        ][:most]

    def one(self, item: str) -> dict:
        row = self.db.one(
            "SELECT p.*,l.repo,l.branch,l.connection_id,m.name AS host FROM patch_items p LEFT JOIN patch_places l ON l.id=p.place_id LEFT JOIN patch_machines m ON m.id=p.machine_id WHERE p.id=?",
            item,
        )
        access.reach(row and row["team_id"], "scan.read", ("scan",), GONE)
        found = self._shape(row)
        urgent = found["state"] in ("attacked", "weak", "ended")
        return {
            **found,
            "where": row["repo"] or row["host"],
            "branch": row["branch"],
            "connection": row["connection_id"],
            "steps": self.steps(found, row),
            "when": self.when(row["team_id"], urgent),
            "unsure": UNSURE if found["kind"] == "library" and found["better"] else "",
            "editable": self.editable(found),
        }

    def page(self) -> dict:
        where, teams = access.only("scan.read")
        places = self.db.rows(
            f"SELECT id,team_id AS team,repo,branch,checked,error,author,(SELECT count(*) FROM patch_items i WHERE i.place_id=patch_places.id) AS libraries FROM patch_places WHERE {where} ORDER BY lower(repo)",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        machines = self.db.rows(
            f"SELECT id,team_id AS team,name,system,version,restart,reported,(SELECT count(*) FROM patch_items i WHERE i.machine_id=patch_machines.id AND i.kind='system') AS waiting,(SELECT count(*) FROM patch_items i WHERE i.machine_id=patch_machines.id AND i.kind='system' AND i.state='weak') AS security FROM patch_machines WHERE {where} ORDER BY lower(name)",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        me, read = access.current(), self.db.setting("patching_attacks_read")
        issues = [
            i
            for team in sorted({t["id"] for t in self.db.rows("SELECT id FROM teams")} | {access.PERSONAL_TEAM})
            if me.can("scan.read", team)
            for i in self._issues(team)
        ]
        return {
            "items": self.items({}),
            "issues": issues,
            "places": places,
            "machines": [
                {
                    **m,
                    "restart": bool(m["restart"]),
                    "silent": bool(m["reported"]) and time.time() - m["reported"] > QUIET,
                }
                for m in machines
            ],
            "attacks_read": int(read) if read else None,
            "own": self.own() if me.can("app.system") else None,
        }

    # -- where, how and when ----------------------------------------------------------------------
    @staticmethod
    def editable(item: dict) -> bool:
        """Files with one line for each version. The others have a second file that only their own tool can write."""
        name = item["path"].rsplit("/", 1)[-1]
        return (
            item["kind"] == "library"
            and bool(item["better"])
            and bool(
                re.fullmatch(r"requirements[\w.-]*\.txt|[\w.-]+\.csproj|Directory\.Packages\.props|pom\.xml", name)
            )
        )

    @staticmethod
    def steps(item: dict, row: dict) -> list[str]:
        name, to = item["name"], item["better"] or item["newest"]
        if item["kind"] == "library":
            how = (
                {
                    "npm": f"npm install {name}@{to}",
                    "Go": f"go get {name}@{to} && go mod tidy",
                    "PyPI": f"In {item['path']}: {name}=={to}",
                    "NuGet": f"dotnet add package {name} --version {to}",
                    "Maven": f"In {item['path']}: {name}, version {to}",
                }[item["ecosystem"]]
                if to
                else ""
            )
            return [
                s
                for s in (
                    f"Change it in {row['repo']}, branch {row['branch']}, file {item['path']}.",
                    how,
                    "Run the tests and look at the notes of the new version."
                    if to
                    else "There is no newer version. Look for another library, or ask for an exception with an end.",
                )
                if s
            ]
        if item["kind"] == "system":
            return [
                f"Install the updates of {row['host']} with the tool that you use for your machines.",
                "Restart it when the machine asks for it, and look at its next report.",
            ]
        if item["state"] == "ended":
            return [
                "Its support has ended, so nobody repairs new weaknesses.",
                "Plan the move to a supported version, with a backup and a test first.",
            ]
        return [
            f"Update {name} on {row['host']}{' to ' + to if to else ''}.",
            "Make a backup first, and look at the notes of the new version.",
        ]

    def when(self, team: str, urgent: bool) -> str:
        """A day that fits: no freeze, no weekend, and not the last two days of a sprint, unless it is urgent."""
        now, day = time.time(), today()
        freezes = self.db.rows(
            "SELECT name,starts,ends FROM freezes WHERE team_id=? AND ends>? ORDER BY starts", team, now
        )
        frozen = next((f for f in freezes if f["starts"] <= now), None)
        if urgent:
            return (
                f"As soon as the tests pass. {frozen['name']} is a freeze until {self._day(frozen['ends'])}, so this needs an emergency release."
                if frozen
                else "As soon as the tests pass."
            )
        ends = {
            datetime.date.fromisoformat(s["ends"])
            for s in self.db.rows(
                "SELECT s.ends FROM sprints s JOIN projects p ON p.id=s.project_id WHERE p.team_id=? AND s.state='active' AND s.ends IS NOT NULL",
                team,
            )
        }
        for _ in range(120):
            day += datetime.timedelta(days=1)
            at = datetime.datetime.combine(day, datetime.time(12), datetime.UTC).timestamp()
            if (
                day.weekday() < 4
                and not any(f["starts"] <= at <= f["ends"] for f in freezes)
                and not any(0 <= (e - day).days < 2 for e in ends)
            ):
                return f"From {day.strftime('%A')}, {day.day} {day:%B} on{': after the freeze ' + frozen['name'] if frozen else ''}."
        return "After the freezes that are planned now."

    @staticmethod
    def _day(at: float) -> str:
        d = datetime.datetime.fromtimestamp(at, datetime.UTC)
        return f"{d.day} {d:%B}"

    # -- AstraForge itself ---------------------------------------------------------------------------
    def own(self) -> dict:
        known, keys = self.app.updates.known(), True
        try:
            updates.trusted()
        except AppError:
            keys = False
        return {
            "version": __version__,
            "known": known,
            "keys": keys,
            "address": self.db.setting("patching_releases"),
            "ready": self.db.setting("patching_ready"),
            "folder": str(self._folder()) if self._folder() else "",
        }

    def _folder(self) -> Path | None:
        return self.db.folder / "updates" if getattr(self.db, "folder", None) else None

    def set_address(self, address: str) -> None:
        """Where signed releases of AstraForge lie: a folder on the web with release.json and release.json.sig in it."""
        address = address.strip().rstrip("/")
        if address and not re.fullmatch(r"https://[\w.-]+(/[\w.~/-]*)?", address):
            raise AppError("Enter an address that starts with https://, or nothing.")
        self.db.set_setting("patching_releases", address)
        with self.db.write() as db:
            log(db, "patching.releases", address or "none")

    def _file(self, name: str, most: int) -> bytes:
        from ... import net

        with net.open_url(
            f"{self.db.setting('patching_releases')}/{name}",
            headers={"Accept": "*/*"},
            timeout=120,
            redirect_hosts=("objects.githubusercontent.com", "release-assets.githubusercontent.com", "github.com"),
        ) as reply:
            if reply.status != 200:
                raise ServiceError(f"{name} was not found at the address for releases.", reply.status)
            return net.read_limited(reply, most)

    def find_own(self) -> dict:
        """Reads the signed list of the newest release. A list with a wrong signature is refused."""
        if not self.db.setting("patching_releases"):
            raise AppError("Enter the address where your releases of AstraForge lie first.")
        return {
            "known": self.app.updates.tell(
                self._file("release.json", 2_000_000).decode("utf-8", "replace"),
                self._file("release.json.sig", 2000).decode("ascii", "replace"),
            )
        }

    def fetch_own(self) -> dict:
        """Loads the files after a yes and checks each one. A person then runs one command. AstraForge never replaces its own program while it runs."""
        if not self._folder():
            raise AppError("On this server, load the release with the steps in docs/SERVER.md.")
        listed, sign = self._file("release.json", 2_000_000), self._file("release.json.sig", 2000)
        found = updates.check_manifest(listed, sign.decode("ascii", "replace"), updates.trusted())
        if not updates.newer(found["version"], __version__):
            raise AppError(f"Version {__version__} is already the newest one.")
        folder = self._folder() / found["version"]
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.iterdir():
            old.unlink()
        for name in found["files"]:  # names were checked with the list: no folders and no dots at the start
            (folder / name).write_bytes(self._file(name, 300_000_000))
        (folder / "release.json").write_bytes(listed)
        (folder / "release.json.sig").write_bytes(sign)
        updates.check_folder(folder, updates.trusted())
        self.db.set_setting("patching_ready", found["version"])
        with self.db.write() as db:
            log(db, "patching.fetched", found["version"])
        return {"version": found["version"], "folder": str(folder)}
