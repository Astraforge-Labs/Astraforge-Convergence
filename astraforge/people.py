# SPDX-License-Identifier: AGPL-3.0-only
"""Divisions, teams, people, roles and invitations. A role is a named set of permissions, given to a person in one team."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time

from . import access
from .access import CONFLICTS, EVERYWHERE, OWN, PERMISSIONS, PERSONAL_TEAM, STRONG, Actor
from .db import Database, new_id
from .errors import AppError, Conflict, Forbidden, NotFound
from .history import log

INVITATION_LIFE = 7 * 86400
_BASE = "app.use application.read team.read model.read work.read"
_AI = "model.use ai.change goal.run"
_WORK = "work.comment work.edit work.delete"
_LINKS = "connection.read connection.use"
_CODE = f"{_BASE} {_AI} {_WORK} {_LINKS} scan.read code.read code.edit code.publish scan.run pipeline.read release.ask connection.own"
_TOTALS = "report.read report.security report.release"
_READ = (
    "app.use team.read application.read work.read scan.read pipeline.read history.read history.export evidence.read evidence.export model.read model.use "
    + _TOTALS
)
_ORGANIZATION = "app.use model.read model.use ai.change team.read team.manage org.manage org.roles org.signin access.review history.read history.export"
BUILT_IN = {
    role: (name, frozenset(text.split()))
    for role, name, text in (
        ("member", "Member", "app.use model.read model.use"),
        ("executive", "Executive", f"app.use application.read team.read model.read model.use ai.change {_TOTALS}"),
        ("manager", "Manager", f"{_BASE} {_AI} work.comment {_TOTALS}"),
        ("product_owner", "Product owner", f"{_BASE} {_AI} {_WORK} work.plan work.manage report.read report.release"),
        ("scrum_master", "Scrum master", f"{_BASE} {_AI} {_WORK} work.plan work.manage report.read"),
        ("developer", "Developer", _CODE),
        ("qa", "QA engineer", f"{_BASE} {_AI} {_WORK} {_LINKS} code.read pipeline.read"),
        (
            "devops",
            "DevOps engineer",
            f"{_CODE} connection.change pipeline.run change.review release.manage release.emergency",
        ),
        (
            "tech_lead",
            "Tech lead",
            f"{_CODE} application.manage connection.change connection.manage model.manage pipeline.run work.plan work.manage work.remove team.manage access.review report.read history.read evidence.read change.review release.approve release.manage release.emergency",
        ),
        (
            "app_lead",
            "App development lead",
            f"{_BASE} {_AI} {_WORK} {_LINKS} {_TOTALS} scan.read application.manage work.plan work.manage work.remove code.read pipeline.read release.ask team.manage access.review history.read evidence.read release.approve",
        ),
        ("champion", "Security champion", f"{_BASE} {_AI} {_WORK} {_LINKS} scan.read code.read scan.run"),
        (
            "appsec_lead",
            "AppSec lead",
            f"{_BASE} {_AI} {_WORK} {_LINKS} {_TOTALS} scan.read application.manage code.read scan.run pipeline.read history.read evidence.read risk.approve change.review",
        ),
        (
            "cloud_reviewer",
            "Cloud security reviewer",
            f"{_BASE} {_AI} {_LINKS} scan.read code.read pipeline.read change.review",
        ),
        ("auditor", "Auditor", _READ),
        ("investigator", "Legal and investigations", "app.use team.read application.read case.manage"),
        ("compliance", "Compliance", f"{_READ} ai.change work.comment access.review"),
        ("intern", "Intern", f"{_BASE} model.use ai.change work.comment work.edit code.read code.edit"),
        ("support", "Support agent", f"{_BASE} {_AI} {_WORK}"),
        (
            "team_owner",
            "Team owner without code",
            f"{_BASE} {_AI} {_WORK} work.plan work.manage team.manage access.review report.read",
        ),
        ("partner", "Partner from outside", "app.use team.read work.read work.comment work.edit"),
        ("access_admin", "Access administrator", _ORGANIZATION),
        (
            "iam_admin",
            "IAM administrator",
            f"{_BASE} {_AI} work.comment {_LINKS} connection.change connection.manage connection.own connection.identity history.read",
        ),
        (
            "integration_owner",
            "Integration owner",
            "app.use team.read application.read connection.read connection.manage model.read model.manage app.ai",
        ),
        (
            "platform_admin",
            "Platform administrator",
            f"{_ORGANIZATION} app.manage app.system app.ai application.read application.manage model.read model.manage connection.read connection.manage",
        ),
    )
}
ADMIN, MEMBER = "platform_admin", "member"
STARTED = "signin"  # the source of what a new person starts with


def _name(value, limit: int = 80) -> str:
    name = " ".join(str(value or "").split())[:limit]
    if not name:
        raise AppError("Enter a name.")
    return name


def _email(value) -> str:
    email = str(value or "").strip()
    if len(email) > 254 or not re.fullmatch(r"[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[^@\s<>\"',;]+", email):
        raise AppError("Enter a valid email address.")
    return email


class People:
    def __init__(self, db: Database):
        self.db, self.ways = db, None  # `ways` is set where people have accounts
        with access.acting_as(access.SYSTEM), db.write() as open_db:
            before = {r["id"]: r for r in open_db.execute("SELECT id,name,permissions FROM roles").fetchall()}
            for role, (name, rights) in BUILT_IN.items():
                old = before.get(role)
                if old and any(r["name"] == name and r["id"] != role for r in before.values()):
                    name = old["name"]  # an own role has the new name already
                open_db.execute(
                    "INSERT INTO roles VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET permissions=excluded.permissions,name=excluded.name",
                    (
                        role,
                        name if old or all(r["name"] != name for r in before.values()) else f"{name} (built in)",
                        json.dumps(sorted(rights)),
                        time.time(),
                    ),
                )
                now = set(json.loads(old["permissions"])) if old else rights
                if now != rights:  # a new version changed it, so whoever looks finds out what
                    log(
                        open_db,
                        "role.updated",
                        name,
                        "changed by a new version of AstraForge",
                        item=role,
                        before={"lost": sorted(now - rights)},
                        after={"new": sorted(rights - now)},
                    )

        self.second = None  # set by the app

    def join(self, second) -> None:
        """Strong rights, and anything that an administrator does for themselves, need a second administrator."""
        self.second, rights = second, ("org.manage",)
        second.handle("role.give", rights, lambda item, p: self.give(item, p["role"], p["team"], p["ends"]))
        second.handle("role.change", ("org.roles",), lambda item, p: self.save_role(p["name"], p["permissions"], item))
        second.handle(
            "person.invite",
            rights,
            lambda item, p: self.invite(
                p["name"], p["email"], p["role"], p["team"], p.get("project", ""), p.get("level", ""), p.get("by", "")
            ),
            "team.manage",
        )

    def _wait(self, kind: str, item: str, title: str, lines: list[str], payload: dict) -> dict | None:
        return self.second.need(kind, EVERYWHERE, item, title, lines, payload) if self.second else None

    def _place(self, team: str) -> str:
        return (
            "everywhere"
            if team == EVERYWHERE
            else "with only their own things"
            if team == OWN
            else f"in every team of {self._division(team)}"
            if self._division(team)
            else f"in {(self.db.one('SELECT name FROM teams WHERE id=?', team) or {'name': 'a team'})['name']}"
        )

    def strong(self, permissions) -> list[str]:
        return [PERMISSIONS[p] for p in PERMISSIONS if p in permissions and p in STRONG]

    # -- who may do what ------------------------------------------------------
    def actor(self, person_id: str) -> Actor | None:
        """Today's rights. Called for each request, so a removed right ends with the next one."""
        # a role in a division counts in each of its teams, also in one that is made later
        rows = self.db.rows(
            """SELECT p.name,coalesce(t.id,m.team_id) AS team_id,m.role_id,r.permissions,(SELECT max(x.totals_only) FROM teams x WHERE x.id=coalesce(t.id,m.team_id)) AS totals_only FROM people p LEFT JOIN memberships m ON m.person_id=p.id AND (m.ends IS NULL OR m.ends>?)
                               LEFT JOIN teams t ON t.division_id=m.team_id LEFT JOIN roles r ON r.id=m.role_id WHERE p.id=? AND p.status='active'""",
            time.time(),
            person_id,
        )
        if not rows:
            return None
        rights: dict[str, frozenset[str]] = {}
        for row in rows:
            if row["permissions"]:
                rights[row["team_id"]] = rights.get(row["team_id"], frozenset()) | _counts(row)
        guest: dict[str, frozenset[str]] = {}
        for row in (
            self.db.rows(
                "SELECT team_id,level FROM guests WHERE person_id=? AND (ends IS NULL OR ends>?)",
                person_id,
                time.time(),
            )
            if self.db.shared and EVERYWHERE not in rights
            else ()
        ):
            if row["team_id"] not in rights:  # a role in the team counts for each of its projects
                guest[row["team_id"]] = guest.get(row["team_id"], frozenset()) | access.LEVELS[row["level"]][1]
        return Actor(person_id, rows[0]["name"], rights, guest)

    def why(self, person_id: str, permission: str, team: str) -> list[dict]:
        """Every membership that gives this permission in this team."""
        if permission not in PERMISSIONS:
            raise AppError("That permission does not exist.")
        self._team(team, "team.read")
        rows = self.db.rows(
            """SELECT m.team_id,m.source,m.ends,m.role_id,r.name AS role,r.permissions,(SELECT totals_only FROM teams WHERE id=?) AS totals_only,(SELECT d.name FROM divisions d WHERE d.id=m.team_id) AS division FROM memberships m JOIN roles r ON r.id=m.role_id JOIN people p ON p.id=m.person_id
                               WHERE m.person_id=? AND m.team_id IN (?,?,(SELECT division_id FROM teams WHERE id=?)) AND p.status='active' AND (m.ends IS NULL OR m.ends>?)""",
            team,
            person_id,
            team,
            EVERYWHERE,
            team,
            time.time(),
        )
        return [
            {
                "role": r["role"],
                "everywhere": r["team_id"] == EVERYWHERE,
                "division": r["division"],
                "source": r["source"],
                "ends": r["ends"],
            }
            for r in rows
            if permission in _counts(r)
        ]

    def me(self) -> dict:
        person = access.current()
        names = {t["id"]: t["name"] for t in self.db.rows("SELECT id,name FROM teams")}
        return {
            "id": person.id,
            "name": person.name,
            "guest": bool(person.guest) and not person.rights,
            "permissions": PERMISSIONS,
            "tokens": sorted(PERMISSIONS.keys() - access.ORGANIZATION - access.DECIDES),
            "everywhere": sorted(person.rights.get(EVERYWHERE, ())),
            "teams": [
                {"id": t, "name": names[t], "permissions": sorted(p)}
                for t, p in sorted({**person.rights, **person.guest}.items())
                if t in names
            ],
        }

    # -- structure --------------------------------------------------------------
    def newcomers(self) -> dict:
        """What everyone starts with who comes through the company sign-in: a role in a team, or only their own things."""
        kept = json.loads(self.db.setting("newcomers", "{}"))
        team, role = kept.get("team", OWN), kept.get("role", MEMBER)
        found = self.db.one("SELECT permissions FROM roles WHERE id=?", role)
        there = team != OWN and self.db.one("SELECT 1 AS n FROM teams WHERE id=?", team)
        if not there or not found or self.strong(json.loads(found["permissions"])):  # one of them has changed since
            return {"team": OWN, "role": MEMBER}
        return {"team": team, "role": role}

    def set_newcomers(self, team: str, role: str) -> dict:
        found = self.db.one("SELECT name,permissions FROM roles WHERE id=?", role)
        place = self.db.one("SELECT name FROM teams WHERE id=?", team)
        if not found or team != OWN and not place:
            raise AppError("Choose a role and a team from the lists.")
        if team == OWN and role != MEMBER:
            raise AppError("Without a team, somebody can only be a member. Choose a team for this role.")
        if strong := self.strong(json.loads(found["permissions"])):
            raise AppError(
                f"{found['name']} is too strong for everyone: {', '.join(strong)}. Give it to single people."
            )
        old = self.newcomers()
        self.db.set_setting("newcomers", json.dumps({"team": team, "role": role}))
        with self.db.write() as db:
            log(
                db,
                "newcomers.changed",
                f"{found['name']} in {place['name']}" if place else "Only their own things",
                before=old,
                after={"team": team, "role": role},
            )
        return self.newcomers()

    def structure(self) -> dict:
        where, teams = access.only("team.read", "t.id")
        rows = self.db.rows(
            f"""SELECT t.id,t.name,t.division_id AS division,t.totals_only,(SELECT count(DISTINCT person_id) FROM memberships m WHERE m.team_id=t.id) AS people
                                FROM teams t WHERE {where} ORDER BY lower(t.name)""",
            *teams,
        )
        divisions = self.db.rows("SELECT id,name FROM divisions ORDER BY lower(name)")
        if not access.current().can("org.manage"):
            seen = {t["division"] for t in rows}
            divisions = [d for d in divisions if d["id"] in seen]
        return {"divisions": divisions, "teams": rows}

    def add_division(self, name) -> dict:
        return self._add("divisions", "division.created", _name(name), {})

    def add_team(self, name, division: str | None) -> dict:
        if division and not self.db.one("SELECT 1 AS ok FROM divisions WHERE id=?", division):
            raise NotFound("That division does not exist.")
        return self._add("teams", "team.created", _name(name), {"division_id": division or None})

    def _add(self, table: str, action: str, name: str, more: dict) -> dict:
        row = {"id": new_id(), "name": name, "created": time.time(), **more}
        with self.db.write() as db:
            added = db.execute(
                f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))}) ON CONFLICT(name) DO NOTHING",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                tuple(row.values()),
            ).rowcount
            if not added:
                raise Conflict("That name is already used.")
            log(db, action, name, item=row["id"])
        return {"id": row["id"]}

    def known(self, person: Actor, team: str) -> None:
        """Refuses a team that does not exist or that this person does not belong to, with the same answer."""
        if not isinstance(team, str):  # a number from outside, which only PostgreSQL would complain about
            raise NotFound("That team does not exist.")
        if team == PERSONAL_TEAM and person is access.LOCAL_PERSON:
            return
        with access.acting_as(person):
            if not (team in person.rights or team in person.guest or EVERYWHERE in person.rights) or not self.db.one(
                "SELECT 1 AS ok FROM teams WHERE id=?", team
            ):
                raise NotFound("That team does not exist.")

    def _division(self, place: str) -> str:
        """The name, when this is a division."""
        return (self.db.one("SELECT name FROM divisions WHERE id=?", place) or {"name": ""})["name"]

    def _wide(self, place: str) -> bool:
        """Everywhere, in a whole division, or in no team at all."""
        return place in (EVERYWHERE, OWN) or bool(self._division(place))

    def _team(self, team: str, permission: str) -> None:
        """Checks that the team exists for this person, and that they hold the permission there."""
        if team == OWN:  # nobody's team, so only an administrator adds people to it
            access.require("org.manage", EVERYWHERE)
            return
        exists = team == EVERYWHERE or self.db.one("SELECT 1 AS ok FROM teams WHERE id=?", team)
        person = access.current()
        if (
            not exists and person.can("org.manage") and self._division(team)
        ):  # reaches several teams, so only an administrator gives or sees it
            return
        if not exists or not (person.can("team.read", team) or person.can("org.manage", EVERYWHERE)):
            raise NotFound("That team does not exist.")
        if not person.can(permission, team):
            raise Forbidden(access.REFUSED)

    # -- people and memberships ---------------------------------------------------
    def everyone(self) -> list[dict]:
        rows = self.db.rows("SELECT id,name,email,status FROM people ORDER BY lower(name) LIMIT 5000")
        with access.acting_as(
            access.SYSTEM
        ):  # how someone signs in, so that a move to the company sign-in can be followed
            password = {r["person_id"] for r in self.db.rows("SELECT person_id FROM credentials")}
            company = {r["person_id"] for r in self.db.rows("SELECT person_id FROM identities")}
        roles = self.db.rows(
            "SELECT m.person_id,m.team_id AS team,m.role_id AS role,m.source,m.ends FROM memberships m"
        )
        holds = {
            r["id"]: frozenset(json.loads(r["permissions"])) for r in self.db.rows("SELECT id,permissions FROM roles")
        }
        places = self._places()
        for row in rows:
            row["signs_in"] = [n for n, who in (("password", password), ("company", company)) if row["id"] in who]
            own = [r for r in roles if r["person_id"] == row["id"]]
            row["roles"] = [{k: v for k, v in r.items() if k != "person_id"} for r in own]
            rights: dict[str, frozenset[str]] = {}
            for r in own:
                if r["ends"] is None or r["ends"] > time.time():
                    rights[r["team"]] = rights.get(r["team"], frozenset()) | holds.get(r["role"], frozenset())
            row["new"] = row["status"] == "active" and bool(own) and all(r["source"] == STARTED for r in own)
            row["conflicts"] = _conflicts(rights, places) if row["status"] == "active" else []
        return rows

    def members(self, team: str) -> list[dict]:
        self._team(team, "team.read")
        return self.db.rows(
            """SELECT p.id,p.name,p.email,p.status,r.id AS role,r.name AS role_name,m.source,m.ends FROM memberships m JOIN people p ON p.id=m.person_id
                               JOIN roles r ON r.id=m.role_id WHERE m.team_id=? ORDER BY lower(p.name), r.name""",
            team,
        )

    def who_can(self, permission: str, team: str, db=None, project: str = "") -> list[dict]:
        """People who hold this permission in this team today, with a project also those who have a role for it. The caller has checked access."""
        query = """SELECT DISTINCT p.id,p.name,m.role_id,r.permissions,(SELECT totals_only FROM teams WHERE id=?) AS totals_only FROM people p JOIN memberships m ON m.person_id=p.id JOIN roles r ON r.id=m.role_id
                               WHERE m.team_id IN (?,'*',(SELECT division_id FROM teams WHERE id=?)) AND p.status='active' AND (m.ends IS NULL OR m.ends>?)"""
        ask = (lambda q, *values: db.execute(q, values).fetchall()) if db else self.db.rows
        found = {r["id"]: r["name"] for r in ask(query, team, team, team, time.time()) if permission in _counts(r)}
        if project:
            found |= {
                r["id"]: r["name"]
                for r in ask(
                    "SELECT p.id,p.name,g.level FROM guests g JOIN people p ON p.id=g.person_id WHERE g.project_id=? AND p.status='active' AND (g.ends IS NULL OR g.ends>?)",
                    project,
                    time.time(),
                )
                if permission in access.LEVELS[r["level"]][1]
            }
        if team == PERSONAL_TEAM:
            found[access.LOCAL_PERSON.id] = access.LOCAL_PERSON.name
        return [{"id": i, "name": n} for i, n in sorted(found.items(), key=lambda p: p[1].lower())]

    def add_person(self, name, email, external_id: str | None = None) -> str:
        """Used by setup, invitations and provisioning. The email is contact data and never identifies a person."""
        person = new_id()
        with self.db.write() as db:
            if not db.execute(
                "INSERT INTO people(id,external_id,name,email,created) VALUES(?,?,?,?,?) ON CONFLICT(external_id) DO NOTHING",
                (person, external_id, _name(name), _email(email), time.time()),
            ).rowcount:
                raise Conflict("That person already exists.")
            log(db, "person.added", _name(name), item=person)
        return person

    def _grantable(self, role: str, team: str) -> dict:
        """Nobody can give a right that they do not hold themselves, except organization administrators."""
        found = self.db.one("SELECT id,name,permissions FROM roles WHERE id=?", role)
        if not found:
            raise NotFound("That role does not exist.")
        person = access.current()
        if not person.can("org.manage", EVERYWHERE) and not all(
            person.can(p, team) for p in json.loads(found["permissions"]) if p in PERMISSIONS
        ):
            raise Forbidden("This role has rights that you do not have. Ask a platform administrator.")
        if team == OWN and role != MEMBER:
            raise AppError("Without a team, somebody can only be a member. Choose a team for this role.")
        return found

    def conflicts(self, person: str) -> list[str]:
        """Where one person holds two rights that should be apart, in words."""
        who = self.actor(person)
        return _conflicts(who.rights, self._places()) if who else []

    def _places(self) -> dict[str, str]:
        return {
            r["id"]: r["name"] for r in self.db.rows("SELECT id,name FROM teams UNION SELECT id,name FROM divisions")
        }

    def give(self, person: str, role: str, team: str, ends: float | None = None, source: str = "manual") -> dict | None:
        self._team(team, "org.manage" if team == EVERYWHERE else "team.manage")
        found = self._grantable(role, team)
        who = self.db.one("SELECT name FROM people WHERE id=? AND status='active'", person)
        if not who:
            raise NotFound("That person does not exist.")
        if ends is not None and ends <= time.time():
            raise AppError("Choose an end date in the future.")
        strong, me = self.strong(json.loads(found["permissions"])), access.current()
        if source == "manual" and me.can("org.manage", EVERYWHERE) and (strong or person == me.id):
            waits = self._wait(
                "role.give",
                person,
                f"{who['name']} becomes {found['name']} {self._place(team)}",
                [*(["They ask for themselves"] if person == me.id else []), *strong],
                {"role": role, "team": team, "ends": ends},
            )
            if waits:
                return waits
        before = set(self.conflicts(person))
        with self.db.write() as db:
            db.execute(
                "INSERT INTO memberships VALUES(?,?,?,?,?,?) ON CONFLICT(person_id,team_id,role_id) DO UPDATE SET ends=excluded.ends",
                (person, team, role, source, ends, time.time()),
            )
            log(
                db,
                "membership.given",
                f"{found['name']} to {who['name']}",
                team="" if self._wide(team) else team,
                item=person,
                after={"role": found["name"], "source": source, "ends": ends, "everywhere": team == EVERYWHERE},
            )
        new = sorted(set(self.conflicts(person)) - before)
        return {"conflicts": [f"{who['name']} now {c}" for c in new]} if new else None

    def take(self, person: str, role: str, team: str) -> None:
        self._team(team, "org.manage" if team == EVERYWHERE else "team.manage")
        found = self._grantable(role, team)
        with self.db.write() as db:
            self.keep_an_admin(db, person, role, team)
            if not db.execute(
                "DELETE FROM memberships WHERE person_id=? AND role_id=? AND team_id=?", (person, role, team)
            ).rowcount:
                raise NotFound("That person does not have this role here.")
            log(
                db,
                "membership.removed",
                f"{found['name']} from {self._person_name(db, person)}",
                team="" if self._wide(team) else team,
                item=person,
            )

    def set_status(self, person: str, status: str) -> None:
        if status not in ("active", "disabled"):
            raise AppError("Unknown status.")
        with self.db.write() as db:
            if status == "disabled":
                self.keep_an_admin(db, person)
            if not db.execute("UPDATE people SET status=? WHERE id=?", (status, person)).rowcount:
                raise NotFound("That person does not exist.")
            log(
                db,
                "person.disabled" if status == "disabled" else "person.enabled",
                self._person_name(db, person),
                item=person,
            )
        if status == "disabled":
            with access.acting_as(access.SYSTEM), self.db.write() as db:
                db.execute("DELETE FROM sessions WHERE person_id=?", (person,))

    @staticmethod
    def _person_name(db, person: str) -> str:
        row = db.execute("SELECT name FROM people WHERE id=?", (person,)).fetchone()
        return row["name"] if row else "someone"

    def keep_an_admin(self, db, person: str, role: str = "", team: str = EVERYWHERE) -> None:
        """Someone who may give roles has to stay. Without `role`, the person loses all of them."""
        if team != EVERYWHERE:
            return
        self.db.lock(db, "roles", ADMIN)  # so that two administrators cannot remove each other at the same moment
        rows = db.execute(
            """SELECT m.person_id,m.role_id,r.permissions FROM memberships m JOIN people p ON p.id=m.person_id JOIN roles r ON r.id=m.role_id
                             WHERE m.team_id=? AND p.status='active' AND m.ends IS NULL""",
            (EVERYWHERE,),
        ).fetchall()
        able = [r for r in rows if "org.manage" in json.loads(r["permissions"])]
        gone = [r for r in able if r["person_id"] == person and role in ("", r["role_id"])]
        if gone and len(gone) == len(able):
            raise Conflict("This is the last platform administrator. Give the role to someone else first.")
        if self.ways:
            self.ways.keep(person, role)

    # -- a role for one project -------------------------------------------------------
    def _project(self, project: str):
        """Whoever manages the team decides, and has to see the project themselves."""
        if not self.db.shared:
            raise AppError("Only you use this copy. Roles for one project belong to the server edition.")
        row = self.db.one("SELECT id,name,team_id,closed FROM projects WHERE id=?", project)
        access.reach(row and row["team_id"], "work.read", (), "That project no longer exists.")
        access.require("team.manage", row["team_id"])
        return row

    def guests(self, project: str) -> dict:
        row = self._project(project)
        return {
            "levels": [[k, name] for k, (name, _) in access.LEVELS.items()],
            "guests": self.db.rows(
                "SELECT p.id,p.name,p.email,p.status,g.level,g.ends FROM guests g JOIN people p ON p.id=g.person_id WHERE g.project_id=? ORDER BY lower(p.name)",
                project,
            ),
            "waiting": self.db.rows(
                "SELECT id,name,email,level,expires FROM invitations WHERE project_id=? AND used IS NULL AND expires>? ORDER BY created DESC",
                project,
                time.time(),
            ),
            "people": self.db.rows(
                "SELECT id,name,email FROM people WHERE status='active' AND id NOT IN (SELECT person_id FROM api_clients) ORDER BY lower(name) LIMIT 5000"
            )
            if access.current().can("org.manage", EVERYWHERE)
            else [],
            "closed": bool(row["closed"]),
        }

    def add_guest(self, project: str, person: str, level, ends: float | None = None) -> None:
        row = self._project(project)
        if level not in access.LEVELS:
            raise AppError("Choose what they may do.")
        if not all(
            access.current().can(p, row["team_id"]) or access.current().can("org.manage", EVERYWHERE)
            for p in access.LEVELS[level][1]
        ):
            raise Forbidden("This gives rights that you do not have. Ask a platform administrator.")
        if ends is not None and ends <= time.time():
            raise AppError("Choose an end date in the future.")
        who = self.db.one("SELECT name FROM people WHERE id=? AND status='active'", person)
        if not who:
            raise NotFound("That person does not exist.")
        has = self.actor(person).rights
        if row["team_id"] in has or EVERYWHERE in has:
            raise Conflict(f"{who['name']} has a role in the whole team already. Change it on the Teams page.")
        with self.db.write() as db:
            db.execute(
                "INSERT INTO guests VALUES(?,?,?,?,?,?,?) ON CONFLICT(project_id,person_id) DO UPDATE SET level=excluded.level,ends=excluded.ends,added_by=excluded.added_by",
                (project, row["team_id"], person, level, ends, access.current().id, time.time()),
            )
            log(
                db,
                "guest.added",
                f"{who['name']} to {'a confidential project' if row['closed'] else row['name']}",
                team=row["team_id"],
                item=person,
                after={"may": access.LEVELS[level][0], "ends": ends},
            )

    def remove_guest(self, project: str, person: str) -> None:
        row = self._project(project)
        with self.db.write() as db:
            if not db.execute("DELETE FROM guests WHERE project_id=? AND person_id=?", (project, person)).rowcount:
                raise NotFound("That person has no role for this project.")
            db.execute("DELETE FROM watchers WHERE project_id=? AND person_id=?", (project, person))
            log(
                db,
                "guest.removed",
                f"{self._person_name(db, person)} from {'a confidential project' if row['closed'] else row['name']}",
                team=row["team_id"],
                item=person,
            )

    def invite_guest(self, project: str, name, email, level) -> dict:
        row = self._project(project)
        if level not in access.LEVELS:
            raise AppError("Choose what they may do.")
        return self.invite(name, email, "partner", row["team_id"], project, level)

    def totals_only(self, team: str, on: bool) -> None:
        """Whether someone whose only role here is Manager sees the totals of the team without its single tickets."""
        self._team(team, "team.manage")
        with self.db.write() as db:
            row = db.execute("SELECT name FROM teams WHERE id=?", (team,)).fetchone()
            if not row:
                raise NotFound("That team does not exist.")
            db.execute("UPDATE teams SET totals_only=? WHERE id=?", (int(on), team))
            log(
                db,
                "team.changed",
                row["name"],
                "managers see totals only" if on else "managers see tickets",
                team,
                team,
            )

    # -- roles ----------------------------------------------------------------------
    def roles(self) -> list[dict]:
        rows = self.db.rows("SELECT id,name,permissions FROM roles ORDER BY lower(name)")
        return [{**r, "permissions": json.loads(r["permissions"]), "built_in": r["id"] in BUILT_IN} for r in rows]

    def save_role(self, name, permissions, role: str | None = None) -> dict:
        if role in BUILT_IN:
            raise AppError("Built-in roles cannot be changed. Copy it and change the copy.")
        if not isinstance(permissions, list) or not permissions or not set(permissions) <= PERMISSIONS.keys():
            raise AppError("Choose at least one permission from the list.")
        permissions = sorted(access.complete(permissions))
        name, rights = _name(name), json.dumps(permissions)
        before = role and self.db.one("SELECT permissions FROM roles WHERE id=?", role)
        if before:  # a role that people hold gives its new rights to all of them at once
            more, holders = (
                set(permissions) - set(json.loads(before["permissions"])),
                {r["person_id"] for r in self.db.rows("SELECT person_id FROM memberships WHERE role_id=?", role)},
            )
            if more and holders and (access.current().id in holders or self.strong(more)):
                waits = self._wait(
                    "role.change",
                    role,
                    f"The role {name} gets more rights",
                    [
                        f"{len(holders)} {'person has' if len(holders) == 1 else 'people have'} it",
                        *(PERMISSIONS[p] for p in sorted(more)),
                    ],
                    {"name": name, "permissions": sorted(set(permissions))},
                )
                if waits:
                    return waits
        with self.db.write() as db:
            old = db.execute("SELECT permissions FROM roles WHERE id=?", (role or "",)).fetchone()
            if db.execute("SELECT 1 FROM roles WHERE name=? AND id<>?", (name, role or "")).fetchone():
                raise Conflict("That name is already used.")
            if role is None:
                role = new_id()
                db.execute("INSERT INTO roles VALUES(?,?,?,?)", (role, name, rights, time.time()))
            elif not db.execute("UPDATE roles SET name=?,permissions=? WHERE id=?", (name, rights, role)).rowcount:
                raise NotFound("That role does not exist.")
            log(
                db,
                "role.saved",
                name,
                item=role,
                before=old and {"permissions": json.loads(old["permissions"])},
                after={"permissions": json.loads(rights)},
            )
        return {"id": role}

    def remove_role(self, role: str) -> None:
        if role in BUILT_IN:
            raise AppError("Built-in roles cannot be removed.")
        with self.db.write() as db:
            if db.execute("SELECT 1 FROM memberships WHERE role_id=?", (role,)).fetchone():
                raise Conflict("People still have this role. Give them another one first.")
            row = db.execute("SELECT name FROM roles WHERE id=?", (role,)).fetchone()
            if not row:
                raise NotFound("That role does not exist.")
            db.execute("DELETE FROM invitations WHERE role_id=?", (role,))
            db.execute("DELETE FROM roles WHERE id=?", (role,))
            log(db, "role.removed", row["name"], item=role)

    # -- invitations ------------------------------------------------------------------
    def invite(self, name, email, role: str, team: str, project: str = "", level: str = "", by: str = "") -> dict:
        """The secret is shown once. Only its hash is stored."""
        self._team(team, "org.manage" if team == EVERYWHERE else "team.manage")
        found = self._grantable(role, team)
        name, email, secret = _name(name), _email(email), secrets.token_urlsafe(32)
        strong = self.strong(json.loads(found["permissions"]))
        role_name = found["name"]
        if strong or not access.current().can("org.manage", EVERYWHERE):  # nobody makes a second account for themselves
            waits = self._wait(
                "person.invite",
                project,
                f"Invite {name} {'for one project of' if project else f'as {role_name}'} {self._place(team).removeprefix('in ') if project else self._place(team)}",
                [email, *([access.LEVELS[level][0]] if project else strong)],
                {
                    "name": name,
                    "email": email,
                    "role": role,
                    "team": team,
                    **({"project": project, "level": level, "by": access.current().id} if project else {}),
                },
            )
            if waits:
                return waits
        with self.db.write() as db:
            db.execute(
                "INSERT INTO invitations(id,secret_hash,name,email,team_id,role_id,invited_by,expires,created,project_id,level) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    new_id(),
                    _hash(secret),
                    name,
                    email,
                    team,
                    role,
                    by or access.current().id,
                    time.time() + INVITATION_LIFE,
                    time.time(),
                    project,
                    level,
                ),
            )
            log(
                db,
                "person.invited",
                name,
                team="" if self._wide(team) else team,
                after={"role": "one project" if project else role, "everywhere": team == EVERYWHERE},
            )
        return {"secret": secret}

    def invitations(self, team: str) -> list[dict]:
        self._team(team, "team.manage")
        return self.db.rows(
            "SELECT i.id,i.name,i.email,r.name AS role,i.expires FROM invitations i JOIN roles r ON r.id=i.role_id WHERE i.team_id=? AND i.project_id='' AND i.used IS NULL AND i.expires>? ORDER BY i.created DESC",
            team,
            time.time(),
        )

    def withdraw(self, invitation: str) -> None:
        row = self.db.one("SELECT name,team_id FROM invitations WHERE id=? AND used IS NULL", invitation)
        person = access.current()
        if not row or not person.can("team.manage", row["team_id"]):
            raise NotFound("That invitation does not exist any more.")
        with self.db.write() as db:
            db.execute("DELETE FROM invitations WHERE id=?", (invitation,))
            log(db, "person.uninvited", row["name"], team="" if self._wide(row["team_id"]) else row["team_id"])

    def accept(self, secret: str) -> str:
        """Makes the person and their membership. The inviter must still be allowed to give this role."""
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            row = db.execute(
                "UPDATE invitations SET used=? WHERE secret_hash=? AND used IS NULL AND expires>? RETURNING name,email,team_id,role_id,invited_by,project_id,level",
                (time.time(), _hash(secret), time.time()),
            ).fetchone()
        inviter = row and self.actor(row["invited_by"])
        if not inviter:
            raise NotFound("This invitation is not valid any more. Ask for a new one.")
        with access.acting_as(inviter):
            self._team(row["team_id"], "org.manage" if row["team_id"] == EVERYWHERE else "team.manage")
            self._grantable(row["role_id"], row["team_id"])
            if row["project_id"]:
                self._project(row["project_id"])
                person = self.add_person(row["name"], row["email"])
                self.add_guest(row["project_id"], person, row["level"])
                return person
            person = self.add_person(row["name"], row["email"])
            self.give(person, row["role_id"], row["team_id"], source="invitation")
        return person


def _conflicts(rights: dict[str, frozenset[str]], names: dict[str, str]) -> list[str]:
    everywhere = rights.get(EVERYWHERE, frozenset())
    return [
        f"{text}, {'everywhere' if team == EVERYWHERE else 'in ' + names.get(team, 'a team')}"
        for team, held in rights.items()
        for one, other, text in CONFLICTS
        if {one, other} <= held | everywhere and (team == EVERYWHERE or not {one, other} <= everywhere)
    ]


def _counts(row) -> frozenset[str]:
    """The rights of one membership. A team can keep its single tickets from someone who is there only as a manager."""
    rights = frozenset(json.loads(row["permissions"])) & PERMISSIONS.keys()
    return (
        frozenset(p for p in rights if not p.startswith(("work.", "goal.")))
        if row["totals_only"] and row["role_id"] == "manager"
        else rights
    )


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()
