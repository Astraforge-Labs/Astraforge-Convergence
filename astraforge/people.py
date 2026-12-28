# SPDX-License-Identifier: AGPL-3.0-only
"""Divisions, teams, people, roles and invitations. A role is a named set of permissions, given to a person in one team."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time

from . import access
from .access import EVERYWHERE, PERMISSIONS, PERSONAL_TEAM, Actor
from .db import Database, new_id
from .errors import AppError, Conflict, Forbidden, NotFound
from .history import log

INVITATION_LIFE = 7 * 86400
_BASE = "app.use application.read team.read model.read work.read connection.read scan.read"
_CODE = f"{_BASE} model.use work.edit connection.use code.read code.edit code.publish scan.run pipeline.read"
_READ = "pipeline.read app.use team.read application.read history.read work.read connection.read scan.read"
BUILT_IN = {role: (name, frozenset(text.split())) for role, name, text in (
    ("developer", "Developer", _CODE),
    ("qa", "QA engineer", f"{_BASE} model.use work.edit connection.use code.read pipeline.read"),
    ("devops", "DevOps engineer", f"{_CODE} connection.change pipeline.run change.review release.manage"),
    ("tech_lead", "Tech lead", f"{_CODE} application.manage connection.change connection.manage model.manage pipeline.run work.manage team.manage history.read change.review release.approve release.manage"),
    ("app_lead", "App development lead", f"{_BASE} application.manage model.use work.edit work.manage connection.use code.read pipeline.read team.manage history.read report.read release.approve"),
    ("scrum_master", "Scrum master", f"{_BASE} model.use work.edit work.manage connection.use report.read"),
    ("manager", "Manager", "app.use application.read team.read report.read"),
    ("champion", "Security champion", f"{_BASE} model.use work.edit connection.use code.read scan.run"),
    ("appsec_lead", "AppSec lead", f"{_BASE} application.manage model.use work.edit connection.use code.read scan.run pipeline.read history.read report.read risk.approve change.review"),
    ("cloud_reviewer", "Cloud security reviewer", f"{_BASE} model.use connection.use code.read pipeline.read change.review"),
    ("auditor", "Auditor", _READ),
    ("compliance", "Compliance", f"{_READ} work.edit report.read"),
    ("platform_admin", "Platform administrator", "app.use app.manage team.read team.manage org.manage application.read application.manage history.read model.read model.manage connection.read connection.manage"),
)}
ADMIN = "platform_admin"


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
        self.db = db
        with access.acting_as(access.SYSTEM), db.write() as open_db:
            for role, (name, rights) in BUILT_IN.items():
                open_db.execute("INSERT INTO roles VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET permissions=excluded.permissions",
                                (role, name, json.dumps(sorted(rights)), time.time()))

    # -- who may do what ------------------------------------------------------
    def actor(self, person_id: str) -> Actor | None:
        """Today's rights. Called for each request, so a removed right ends with the next one."""
        rows = self.db.rows("""SELECT p.name,m.team_id,r.permissions FROM people p LEFT JOIN memberships m ON m.person_id=p.id AND (m.ends IS NULL OR m.ends>?)
                               LEFT JOIN roles r ON r.id=m.role_id WHERE p.id=? AND p.status='active'""", time.time(), person_id)
        if not rows:
            return None
        rights: dict[str, frozenset[str]] = {}
        for row in rows:
            if row["permissions"]:
                rights[row["team_id"]] = rights.get(row["team_id"], frozenset()) | (frozenset(json.loads(row["permissions"])) & PERMISSIONS.keys())
        return Actor(person_id, rows[0]["name"], rights)

    def why(self, person_id: str, permission: str, team: str) -> list[dict]:
        """Every membership that gives this permission in this team."""
        if permission not in PERMISSIONS:
            raise AppError("That permission does not exist.")
        self._team(team, "team.read")
        rows = self.db.rows("""SELECT m.team_id,m.source,m.ends,r.name AS role,r.permissions FROM memberships m JOIN roles r ON r.id=m.role_id JOIN people p ON p.id=m.person_id
                               WHERE m.person_id=? AND m.team_id IN (?,?) AND p.status='active' AND (m.ends IS NULL OR m.ends>?)""", person_id, team, EVERYWHERE, time.time())
        return [{"role": r["role"], "everywhere": r["team_id"] == EVERYWHERE, "source": r["source"], "ends": r["ends"]}
                for r in rows if permission in json.loads(r["permissions"])]

    def me(self) -> dict:
        person = access.current()
        names = {t["id"]: t["name"] for t in self.db.rows("SELECT id,name FROM teams")}
        return {"id": person.id, "name": person.name, "permissions": PERMISSIONS, "everywhere": sorted(person.rights.get(EVERYWHERE, ())),
                "teams": [{"id": t, "name": names[t], "permissions": sorted(p)} for t, p in sorted(person.rights.items()) if t in names]}

    # -- structure --------------------------------------------------------------
    def structure(self) -> dict:
        where, teams = access.only("team.read", "t.id")
        rows = self.db.rows(f"""SELECT t.id,t.name,t.division_id AS division,(SELECT count(DISTINCT person_id) FROM memberships m WHERE m.team_id=t.id) AS people
                                FROM teams t WHERE {where} ORDER BY lower(t.name)""", *teams)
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
            added = db.execute(f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))}) ON CONFLICT(name) DO NOTHING", tuple(row.values())).rowcount  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            if not added:
                raise Conflict("That name is already used.")
            log(db, action, name, item=row["id"])
        return {"id": row["id"]}

    def known(self, person: Actor, team: str) -> None:
        """Refuses a team that does not exist or that this person does not belong to, with the same answer."""
        if team == PERSONAL_TEAM and person is access.LOCAL_PERSON:
            return
        with access.acting_as(person):
            if not (team in person.rights or EVERYWHERE in person.rights) or not self.db.one("SELECT 1 AS ok FROM teams WHERE id=?", team):
                raise NotFound("That team does not exist.")

    def _team(self, team: str, permission: str) -> None:
        """Checks that the team exists for this person, and that they hold the permission there."""
        exists = team == EVERYWHERE or self.db.one("SELECT 1 AS ok FROM teams WHERE id=?", team)
        person = access.current()
        if not exists or not (person.can("team.read", team) or person.can("org.manage", EVERYWHERE)):
            raise NotFound("That team does not exist.")
        if not person.can(permission, team):
            raise Forbidden(access.REFUSED)

    # -- people and memberships ---------------------------------------------------
    def everyone(self) -> list[dict]:
        rows = self.db.rows("SELECT id,name,email,status FROM people ORDER BY lower(name) LIMIT 5000")
        roles = self.db.rows("SELECT m.person_id,m.team_id AS team,m.role_id AS role,m.source,m.ends FROM memberships m")
        for row in rows:
            row["roles"] = [{k: v for k, v in r.items() if k != "person_id"} for r in roles if r["person_id"] == row["id"]]
        return rows

    def members(self, team: str) -> list[dict]:
        self._team(team, "team.read")
        return self.db.rows("""SELECT p.id,p.name,p.email,p.status,r.id AS role,r.name AS role_name,m.source,m.ends FROM memberships m JOIN people p ON p.id=m.person_id
                               JOIN roles r ON r.id=m.role_id WHERE m.team_id=? ORDER BY lower(p.name), r.name""", team)

    def who_can(self, permission: str, team: str, db=None) -> list[dict]:
        """People who hold this permission in this team today. The caller has checked access to the team."""
        query = """SELECT DISTINCT p.id,p.name,r.permissions FROM people p JOIN memberships m ON m.person_id=p.id JOIN roles r ON r.id=m.role_id
                               WHERE m.team_id IN (?,'*') AND p.status='active' AND (m.ends IS NULL OR m.ends>?)"""
        rows = db.execute(query, (team, time.time())).fetchall() if db else self.db.rows(query, team, time.time())
        found = {r["id"]: r["name"] for r in rows if permission in json.loads(r["permissions"])}
        if team == PERSONAL_TEAM:
            found[access.LOCAL_PERSON.id] = access.LOCAL_PERSON.name
        return [{"id": i, "name": n} for i, n in sorted(found.items(), key=lambda p: p[1].lower())]

    def add_person(self, name, email, external_id: str | None = None) -> str:
        """Used by setup, invitations and provisioning. The email is contact data and never identifies a person."""
        person = new_id()
        with self.db.write() as db:
            if not db.execute("INSERT INTO people(id,external_id,name,email,created) VALUES(?,?,?,?,?) ON CONFLICT(external_id) DO NOTHING",
                              (person, external_id, _name(name), _email(email), time.time())).rowcount:
                raise Conflict("That person already exists.")
            log(db, "person.added", _name(name), item=person)
        return person

    def _grantable(self, role: str, team: str) -> dict:
        """Nobody can give a right that they do not hold themselves, except organization administrators."""
        found = self.db.one("SELECT id,name,permissions FROM roles WHERE id=?", role)
        if not found:
            raise NotFound("That role does not exist.")
        person = access.current()
        if not person.can("org.manage", EVERYWHERE) and not all(person.can(p, team) for p in json.loads(found["permissions"]) if p in PERMISSIONS):
            raise Forbidden("This role has rights that you do not have. Ask a platform administrator.")
        return found

    def give(self, person: str, role: str, team: str, ends: float | None = None, source: str = "manual") -> None:
        self._team(team, "org.manage" if team == EVERYWHERE else "team.manage")
        found = self._grantable(role, team)
        who = self.db.one("SELECT name FROM people WHERE id=? AND status='active'", person)
        if not who:
            raise NotFound("That person does not exist.")
        if ends is not None and ends <= time.time():
            raise AppError("Choose an end date in the future.")
        with self.db.write() as db:
            db.execute("INSERT INTO memberships VALUES(?,?,?,?,?,?) ON CONFLICT(person_id,team_id,role_id) DO UPDATE SET ends=excluded.ends",
                       (person, team, role, source, ends, time.time()))
            log(db, "membership.given", f"{found['name']} to {who['name']}", team="" if team == EVERYWHERE else team, item=person, after={"role": found["name"], "source": source, "ends": ends, "everywhere": team == EVERYWHERE})

    def take(self, person: str, role: str, team: str) -> None:
        self._team(team, "org.manage" if team == EVERYWHERE else "team.manage")
        found = self._grantable(role, team)
        with self.db.write() as db:
            self.keep_an_admin(db, person, role, team)
            if not db.execute("DELETE FROM memberships WHERE person_id=? AND role_id=? AND team_id=?", (person, role, team)).rowcount:
                raise NotFound("That person does not have this role here.")
            log(db, "membership.removed", f"{found['name']} from {self._person_name(db, person)}", team="" if team == EVERYWHERE else team, item=person)

    def set_status(self, person: str, status: str) -> None:
        if status not in ("active", "disabled"):
            raise AppError("Unknown status.")
        with self.db.write() as db:
            if status == "disabled":
                self.keep_an_admin(db, person)
            if not db.execute("UPDATE people SET status=? WHERE id=?", (status, person)).rowcount:
                raise NotFound("That person does not exist.")
            log(db, "person.disabled" if status == "disabled" else "person.enabled", self._person_name(db, person), item=person)
        if status == "disabled":
            with access.acting_as(access.SYSTEM), self.db.write() as db:
                db.execute("DELETE FROM sessions WHERE person_id=?", (person,))

    @staticmethod
    def _person_name(db, person: str) -> str:
        row = db.execute("SELECT name FROM people WHERE id=?", (person,)).fetchone()
        return row["name"] if row else "someone"

    def keep_an_admin(self, db, person: str, role: str = ADMIN, team: str = EVERYWHERE) -> None:
        if (role, team) != (ADMIN, EVERYWHERE):
            return
        self.db.lock(db, "roles", ADMIN)  # so that two administrators cannot remove each other at the same moment
        others = db.execute("""SELECT count(*) FROM memberships m JOIN people p ON p.id=m.person_id WHERE m.role_id=? AND m.team_id=? AND m.person_id<>?
                               AND p.status='active' AND m.ends IS NULL""", (ADMIN, EVERYWHERE, person)).fetchone()[0]
        mine = db.execute("SELECT 1 FROM memberships WHERE role_id=? AND team_id=? AND person_id=?", (ADMIN, EVERYWHERE, person)).fetchone()
        if mine and not others:
            raise Conflict("This is the last platform administrator. Give the role to someone else first.")

    # -- roles ----------------------------------------------------------------------
    def roles(self) -> list[dict]:
        rows = self.db.rows("SELECT id,name,permissions FROM roles ORDER BY lower(name)")
        return [{**r, "permissions": json.loads(r["permissions"]), "built_in": r["id"] in BUILT_IN} for r in rows]

    def save_role(self, name, permissions, role: str | None = None) -> dict:
        if role in BUILT_IN:
            raise AppError("Built-in roles cannot be changed. Copy it and change the copy.")
        if not isinstance(permissions, list) or not permissions or not set(permissions) <= PERMISSIONS.keys():
            raise AppError("Choose at least one permission from the list.")
        name, rights = _name(name), json.dumps(sorted(set(permissions)))
        with self.db.write() as db:
            old = db.execute("SELECT permissions FROM roles WHERE id=?", (role or "",)).fetchone()
            if db.execute("SELECT 1 FROM roles WHERE name=? AND id<>?", (name, role or "")).fetchone():
                raise Conflict("That name is already used.")
            if role is None:
                role = new_id()
                db.execute("INSERT INTO roles VALUES(?,?,?,?)", (role, name, rights, time.time()))
            elif not db.execute("UPDATE roles SET name=?,permissions=? WHERE id=?", (name, rights, role)).rowcount:
                raise NotFound("That role does not exist.")
            log(db, "role.saved", name, item=role, before=old and {"permissions": json.loads(old["permissions"])}, after={"permissions": json.loads(rights)})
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
    def invite(self, name, email, role: str, team: str) -> dict:
        """The secret is shown once. Only its hash is stored."""
        self._team(team, "org.manage" if team == EVERYWHERE else "team.manage")
        self._grantable(role, team)
        name, email, secret = _name(name), _email(email), secrets.token_urlsafe(32)
        with self.db.write() as db:
            db.execute("INSERT INTO invitations(id,secret_hash,name,email,team_id,role_id,invited_by,expires,created) VALUES(?,?,?,?,?,?,?,?,?)",
                       (new_id(), _hash(secret), name, email, team, role, access.current().id, time.time() + INVITATION_LIFE, time.time()))
            log(db, "person.invited", name, team="" if team == EVERYWHERE else team, after={"role": role, "everywhere": team == EVERYWHERE})
        return {"secret": secret}

    def invitations(self, team: str) -> list[dict]:
        self._team(team, "team.manage")
        return self.db.rows("SELECT i.id,i.name,i.email,r.name AS role,i.expires FROM invitations i JOIN roles r ON r.id=i.role_id WHERE i.team_id=? AND i.used IS NULL AND i.expires>? ORDER BY i.created DESC", team, time.time())

    def withdraw(self, invitation: str) -> None:
        row = self.db.one("SELECT name,team_id FROM invitations WHERE id=? AND used IS NULL", invitation)
        person = access.current()
        if not row or not person.can("team.manage", row["team_id"]):
            raise NotFound("That invitation does not exist any more.")
        with self.db.write() as db:
            db.execute("DELETE FROM invitations WHERE id=?", (invitation,))
            log(db, "person.uninvited", row["name"], team="" if row["team_id"] == EVERYWHERE else row["team_id"])

    def accept(self, secret: str) -> str:
        """Makes the person and their membership. The inviter must still be allowed to give this role."""
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            row = db.execute("UPDATE invitations SET used=? WHERE secret_hash=? AND used IS NULL AND expires>? RETURNING name,email,team_id,role_id,invited_by",
                             (time.time(), _hash(secret), time.time())).fetchone()
        inviter = row and self.actor(row["invited_by"])
        if not inviter:
            raise NotFound("This invitation is not valid any more. Ask for a new one.")
        with access.acting_as(inviter):
            self._team(row["team_id"], "org.manage" if row["team_id"] == EVERYWHERE else "team.manage")
            self._grantable(row["role_id"], row["team_id"])
            person = self.add_person(row["name"], row["email"])
            self.give(person, row["role_id"], row["team_id"], source="invitation")
        return person


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()
