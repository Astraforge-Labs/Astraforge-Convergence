# SPDX-License-Identifier: AGPL-3.0-only
"""Provisioning with SCIM 2.0 (RFC 7643 and 7644), for Entra ID, Okta, SailPoint and others.

A governance tool such as SailPoint sees every account, and one group for each role in each team, for example
"Payments: Developer". Other tools see only the people that they added. They push groups of their own, which get their
meaning from the mappings of a company sign-in. A deleted account is disabled, because the
history still needs it. When a tool takes access from unusually many people, it is paused until someone looks.
"""

from __future__ import annotations

import hmac
import json
import re
import secrets
import time
from datetime import UTC, datetime

from . import access
from .accounts import digest
from .db import Database, new_id
from .errors import AppError, Conflict, NotFound
from .history import log
from .people import People
from .sso import Directory

USER, GROUP = "urn:ietf:params:scim:schemas:core:2.0:User", "urn:ietf:params:scim:schemas:core:2.0:Group"
WORK = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"
API = "urn:ietf:params:scim:api:messages:2.0:"
PAGE, TOKEN_LIFE, FEW, SHARE = 200, 3600, 10, 0.25
KEPT = (
    "userName",
    "externalId",
    "displayName",
    "name",
    "emails",
    "title",
    "nickName",
    "userType",
    "locale",
    "timezone",
    "phoneNumbers",
    WORK,
)


class Problem(AppError):
    def __init__(self, status: int, detail: str, kind: str = ""):
        super().__init__(detail)
        self.status, self.kind = status, kind


def _bool(value) -> bool:
    """Entra ID sends "True" and "False" as text."""
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    if not isinstance(value, bool):
        raise Problem(400, "active must be true or false.", "invalidValue")
    return value


def _when(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# -- filters and paths -------------------------------------------------------------------------
WORDS = re.compile(r"""\s*(?:(\(|\)|\[|\])|("(?:[^"\\]|\\.)*")|([^\s()\[\]"]+))""")


class Filter:
    """`userName eq "a" and (active eq true or emails[type eq "work"].value sw "b")`"""

    def __init__(self, text: str):
        if len(text) > 2000 or text.count("(") + text.count("[") > 30:
            raise Problem(400, "The filter is too long.", "invalidFilter")
        self.words, self.at, end = [], 0, 0
        text = text.strip()
        while end < len(text):
            match = WORDS.match(text, end)
            if not match:
                self.fail()
            self.words.append(match[1] or match[2] or match[3])
            end = match.end()
        self.test = self.either()
        if self.at != len(self.words):
            self.fail()

    @staticmethod
    def fail():
        raise Problem(400, "This filter is not supported.", "invalidFilter")

    def next(self, wanted: str | None = None) -> str:
        word = self.words[self.at] if self.at < len(self.words) else ""
        if not word or wanted and word != wanted:
            self.fail()
        self.at += 1
        return word

    def peek(self) -> str:
        return self.words[self.at].lower() if self.at < len(self.words) else ""

    def either(self):
        left = self.both()
        while self.peek() == "or":
            self.next()
            left = (lambda a, b: lambda r: a(r) or b(r))(left, self.both())
        return left

    def both(self):
        left = self.single()
        while self.peek() == "and":
            self.next()
            left = (lambda a, b: lambda r: a(r) and b(r))(left, self.single())
        return left

    def single(self):
        if self.peek() == "not":
            self.next()
            inner = self.group("(", ")")
            return lambda r: not inner(r)
        if self.peek() == "(":
            return self.group("(", ")")
        name = self.next()
        if self.peek() == "[":
            inner = self.group("[", "]")
            rest = self.next()[1:] if self.peek().startswith(".") else None
            if rest is None:
                return lambda r: any(inner(v) for v in _all(r, name))
            compare = self.compare()
            return lambda r: any(
                compare([v.get(k)]) for v in _all(r, name) if inner(v) for k in v if k.lower() == rest.lower()
            )
        compare = self.compare()
        return lambda r: compare(_all(r, name))

    def group(self, start: str, stop: str):
        self.next(start)
        inner = self.either()
        self.next(stop)
        return inner

    def compare(self):
        how = self.next().lower()
        if how == "pr":
            return lambda values: any(v not in (None, "", [], {}) for v in values)
        word = self.next()
        try:
            wanted = json.loads(word if word.startswith('"') else word.lower())
        except ValueError:
            self.fail()
        same = lambda v: v.lower() if isinstance(v, str) else v
        tests = {
            "eq": lambda v, w: v == w,
            "ne": lambda v, w: v != w,
            "co": lambda v, w: str(w) in str(v),
            "sw": lambda v, w: str(v).startswith(str(w)),
            "ew": lambda v, w: str(v).endswith(str(w)),
            "gt": lambda v, w: v > w,
            "ge": lambda v, w: v >= w,
            "lt": lambda v, w: v < w,
            "le": lambda v, w: v <= w,
        }
        if how not in tests:
            self.fail()

        def check(values):
            found = [same(v.get("value")) if isinstance(v, dict) else same(v) for v in values]
            found = [v for v in found if v is not None]
            try:
                return (
                    any(tests[how](v, same(wanted)) for v in found)
                    if how != "ne"
                    else all(v != same(wanted) for v in found)
                )
            except TypeError:
                return False

        return check


def _split(name: str) -> list[str]:
    """`urn:…:User:department` and `name.givenName` as steps. The dots in an address of a schema stay."""
    for schema in (WORK, USER, GROUP):
        if name.lower().startswith(schema.lower()):
            rest = name[len(schema) :].lstrip(":.")
            return ([WORK] if schema == WORK else []) + (rest.split(".") if rest else [])
    return name.split(".")


def _all(resource, name: str) -> list:
    values = [resource]
    for step in _split(name):
        found = []
        for value in values:
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, dict):
                    found += [v for k, v in item.items() if k.lower() == step.lower()]
        values = found
    return [item for v in values for item in (v if isinstance(v, list) else [v])]


def patch(resource: dict, body: dict) -> dict:
    """The operations of one PATCH, in the ways that Entra ID, Okta and SailPoint write them."""
    operations = next((v for k, v in body.items() if k.lower() == "operations"), None)
    if not isinstance(operations, list) or not operations:
        raise Problem(400, "Operations are missing.", "invalidSyntax")
    resource = json.loads(json.dumps(resource))
    for operation in operations:
        op, path, value = str(operation.get("op", "")).lower(), operation.get("path"), operation.get("value")
        if op not in ("add", "replace", "remove"):
            raise Problem(400, "op must be add, replace or remove.", "invalidSyntax")
        if path:
            _change(resource, op, str(path), value)
        elif op == "remove" or not isinstance(value, dict):
            raise Problem(400, "This operation needs a path.", "noTarget")
        else:
            for name, inner in value.items():
                if name.lower() == WORK.lower() and isinstance(inner, dict):
                    for key, v in inner.items():
                        _change(resource, op, f"{WORK}:{key}", v)
                elif name.lower() not in ("schemas", "id", "meta"):
                    _change(resource, op, name, inner)
    return resource


def _key(target: dict, name: str) -> str:
    return next((k for k in target if k.lower() == name.lower()), name)


def _change(resource: dict, op: str, path: str, value) -> None:
    match = re.fullmatch(r"(.+?)\[(.+)\](?:\.(\w+))?", path.strip())
    if match:
        name, inner, rest = match[1], Filter(match[2]).test, match[3]
        steps = _split(name)
        items = resource.setdefault(_key(resource, steps[-1]), [])
        chosen = [i for i in items if isinstance(i, dict) and inner(i)]
        if op == "remove":
            if rest:
                [i.pop(_key(i, rest), None) for i in chosen]
            else:
                items[:] = [i for i in items if i not in chosen]
            return
        if not chosen:
            made = {m[1]: m[2] for m in re.finditer(r'(\w+)\s+eq\s+"([^"]*)"', match[2], re.I)}
            items.append(made)
            chosen = [made]
        for item in chosen:
            item.update({rest: value} if rest else value if isinstance(value, dict) else {"value": value})
        return
    steps, target = _split(path), resource
    for step in steps[:-1]:
        key = _key(target, step)
        target = target.setdefault(key, {})
        if not isinstance(target, dict):
            raise Problem(400, "That path is not supported.", "invalidPath")
    if not steps:
        raise Problem(400, "That path is not supported.", "invalidPath")
    key = _key(target, steps[-1])
    if key.lower() == "members":
        known = {m["value"]: m for m in target.get(key) or []}
        given = {
            str(m["value"] if isinstance(m, dict) else m): {"value": str(m["value"] if isinstance(m, dict) else m)}
            for m in (value if isinstance(value, list) else [value] if value else [])
        }
        target[key] = (
            list(
                (
                    {}
                    if op == "replace"
                    else known | given
                    if op == "add"
                    else {k: v for k, v in known.items() if given and k not in given}
                ).values()
            )
            if op != "replace"
            else list(given.values())
        )
    elif op == "remove":
        target.pop(key, None)
    elif op == "add" and isinstance(target.get(key), list):
        target[key] += [v for v in (value if isinstance(value, list) else [value]) if v not in target[key]]
    elif op == "add" and isinstance(target.get(key), dict) and isinstance(value, dict):
        target[key].update(value)
    else:
        target[key] = value


# -- the service ----------------------------------------------------------------------------------
class Scim:
    def __init__(self, db: Database, people: People, directory: Directory, url: str = ""):
        self.db, self.people, self.directory, self.base = db, people, directory, url + "/scim/v2"
        self.tell = None  # set by the app: says that someone came or left

    # -- administration
    def clients(self) -> dict:
        rows = self.db.rows(
            "SELECT id,name,provider_id AS provider,everyone,paused,used,created FROM scim_clients ORDER BY lower(name)"
        )
        return {
            "address": self.base,
            "token_address": self.base.removesuffix("/v2") + "/token",
            "clients": [{**r, "everyone": bool(r["everyone"])} for r in rows],
        }

    def add_client(self, data: dict) -> dict:
        name, provider = " ".join(str(data.get("name") or "").split())[:80], data.get("provider") or None
        if not name:
            raise AppError("Enter a name.")
        if provider and not self.db.one("SELECT 1 AS ok FROM identity_providers WHERE id=?", provider):
            raise NotFound("That provider does not exist.")
        client, token, secret = new_id(), secrets.token_urlsafe(40), secrets.token_urlsafe(40)
        with self.db.write() as db:
            db.execute(
                "INSERT INTO scim_clients(id,name,provider_id,everyone,token_hash,secret_hash,created) VALUES(?,?,?,?,?,?,?)",
                (client, name, provider, int(bool(data.get("everyone"))), digest(token), digest(secret), time.time()),
            )
            log(db, "provisioning.added", name, item=client, after={"everyone": bool(data.get("everyone"))})
        return {"id": client, "token": token, "client_id": client, "client_secret": secret}

    def remove_client(self, client: str) -> None:
        with self.db.write() as db:
            row = db.execute("DELETE FROM scim_clients WHERE id=? RETURNING name", (client,)).fetchone()
            if not row:
                raise NotFound("That does not exist any more.")
            log(db, "provisioning.removed", row["name"], item=client)

    def resume(self, client: str) -> None:
        with self.db.write() as db:
            row = db.execute(
                "UPDATE scim_clients SET paused=NULL,trusted=? WHERE id=? AND paused IS NOT NULL RETURNING name",
                (time.time(), client),
            ).fetchone()
            if not row:
                raise NotFound("That is not paused.")
            log(db, "provisioning.resumed", row["name"], item=client)

    # -- requests
    def token(self, form: dict, basic: tuple[str, str] | None) -> dict:
        """OAuth client credentials. SailPoint and Entra ID can use this instead of a long-lived token."""
        client, secret = basic or (form.get("client_id", ""), form.get("client_secret", ""))
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT id,secret_hash FROM scim_clients WHERE id=?", client)
            if form.get("grant_type") != "client_credentials" or not hmac.compare_digest(
                row["secret_hash"] if row else "", digest(secret)
            ):
                raise Problem(401, "The client is not known.")
            made = secrets.token_urlsafe(40)
            with self.db.write() as db:
                db.execute("DELETE FROM scim_tokens WHERE expires<?", (time.time(),))
                db.execute("INSERT INTO scim_tokens VALUES(?,?,?)", (digest(made), row["id"], time.time() + TOKEN_LIFE))
        return {"access_token": made, "token_type": "Bearer", "expires_in": TOKEN_LIFE}

    def _client(self, header: str) -> dict:
        kind, _, token = header.partition(" ")
        with access.acting_as(access.SYSTEM):
            hashed = digest(token.strip())
            row = (
                self.db.one(
                    "SELECT * FROM scim_clients WHERE token_hash=? OR id=(SELECT client_id FROM scim_tokens WHERE token_hash=? AND expires>?)",
                    hashed,
                    hashed,
                    time.time(),
                )
                if kind.lower() == "bearer"
                else None
            )
            if not row:
                raise Problem(401, "The token is not valid.")
            if (row["used"] or 0) < time.time() - 60:
                with self.db.write() as db:
                    db.execute("UPDATE scim_clients SET used=? WHERE id=?", (time.time(), row["id"]))
        return row

    def answer(
        self, method: str, path: str, query: dict, body: dict, header: str, match: str = ""
    ) -> tuple[int, dict | None]:
        """One request below /scim/v2."""
        try:
            client = self._client(header)
            actor = access.Actor(
                "scim:" + client["id"],
                client["name"],
                {access.EVERYWHERE: frozenset({"org.manage", "team.read", "team.manage"})},
            )
            with access.acting_as(actor):
                if method != "GET" and client["paused"]:
                    raise Problem(
                        503,
                        "Changes are paused, because this tool removed access from unusually many people. An administrator can look and resume under Teams, Company sign-in.",
                    )
                return self._route(client, method, [p for p in path.split("/") if p], query, body, match)
        except AppError as exc:
            status = getattr(exc, "status", 400)
            kind = getattr(exc, "kind", "") or ("uniqueness" if status == 409 else "")
            return status, {
                "schemas": [API + "Error"],
                "status": str(status),
                "detail": str(exc),
                **({"scimType": kind} if kind else {}),
            }

    def _route(
        self, client: dict, method: str, parts: list[str], query: dict, body: dict, match: str
    ) -> tuple[int, dict | None]:
        kind = parts[0] if parts else ""
        if kind in ("ServiceProviderConfig", "ResourceTypes", "Schemas") and method == "GET":
            return self._about(kind, parts[1:])
        if kind not in ("Users", "Groups") or len(parts) > 2:
            raise Problem(404, "There is nothing at this address.")
        users = kind == "Users"
        if len(parts) == 1:
            if method == "GET":
                return self._list(client, users, query)
            if method == "POST":
                made = self._add_user(client, body) if users else self._add_group(client, body)
                return 201, made
            raise Problem(405, "This method is not supported here.")
        found = self._user(client, parts[1]) if users else self._group(client, parts[1])
        if match and match != "*" and found["meta"]["version"] not in [m.strip() for m in match.split(",")]:
            raise Problem(412, "This record changed in the meantime.")
        if method == "GET":
            return 200, self._trim(found, query)
        if method == "DELETE":
            self._remove_user(client, found) if users else self._remove_group(client, found)
            return 204, None
        if method in ("PUT", "PATCH"):
            wanted = patch(found, body) if method == "PATCH" else body
            return 200, self._save_user(client, found, wanted) if users else self._save_group(client, found, wanted)
        raise Problem(405, "This method is not supported here.")

    @staticmethod
    def _trim(resource: dict, query: dict) -> dict:
        left = {n.strip().lower() for n in str(query.get("excludedAttributes", "")).split(",") if n.strip()}
        only = {n.strip().split(".")[0].lower() for n in str(query.get("attributes", "")).split(",") if n.strip()}
        return {
            k: v
            for k, v in resource.items()
            if k in ("id", "schemas") or k.lower() not in left and (not only or k.lower() in only)
        }

    def _list(self, client: dict, users: bool, query: dict) -> tuple[int, dict]:
        try:
            start, count = (
                max(1, int(query.get("startIndex") or 1)),
                min(PAGE, max(0, int(query["count"]) if query.get("count") not in (None, "") else PAGE)),
            )
        except ValueError:
            raise Problem(400, "startIndex and count must be numbers.", "invalidValue") from None
        with_members = "members" not in str(query.get("excludedAttributes", "")).lower()
        rows = self._users(client) if users else self._groups(client, with_members)
        if query.get("filter"):
            test = Filter(str(query["filter"])).test
            rows = [r for r in rows if test(r)]
        page = [self._trim(r, query) for r in rows[start - 1 : start - 1 + count]]
        return 200, {
            "schemas": [API + "ListResponse"],
            "totalResults": len(rows),
            "startIndex": start,
            "itemsPerPage": len(page),
            "Resources": page,
        }

    # -- users
    def _users(self, client: dict, person: str | None = None) -> list[dict]:
        where, values = ("1=1", []) if client["everyone"] else ("s.client_id=?", [client["id"]])
        if person:
            where, values = where + " AND p.id=?", [*values, person]
        rows = self.db.rows(
            f"""SELECT p.id,p.name,p.email,p.status,p.created,s.data,s.version,s.updated,s.deleted FROM people p LEFT JOIN scim_users s ON s.person_id=p.id
                                WHERE {where} AND (s.deleted IS NULL OR s.deleted=0) ORDER BY p.created,p.id""",
            *values,
        )
        groups: dict[str, list] = {}
        for m in self.db.rows(
            "SELECT m.person_id,m.team_id,m.role_id,coalesce(t.name,'Division '||d.name) AS team,r.name AS role FROM memberships m JOIN roles r ON r.id=m.role_id LEFT JOIN teams t ON t.id=m.team_id LEFT JOIN divisions d ON d.id=m.team_id WHERE ?='' OR m.person_id=?",
            person or "",
            person or "",
        ):
            groups.setdefault(m["person_id"], []).append(
                {
                    "value": self._pair(m["team_id"], m["role_id"]),
                    "display": f"{m['team'] or 'Everywhere'}: {m['role']}",
                    "type": "direct",
                }
            )
        return [self._shape_user(r, groups.get(r["id"], [])) for r in rows]

    def _shape_user(self, row: dict, groups: list) -> dict:
        data = (
            json.loads(row["data"])
            if row["data"]
            else {"userName": row["email"], "emails": [{"value": row["email"], "type": "work", "primary": True}]}
        )
        return {
            "schemas": [USER, *([WORK] if WORK in data else [])],
            "id": row["id"],
            **data,
            "displayName": data.get("displayName") or row["name"],
            "active": row["status"] == "active",
            "groups": groups,
            "meta": {
                "resourceType": "User",
                "created": _when(row["created"]),
                "lastModified": _when(row["updated"] or row["created"]),
                "location": f"{self.base}/Users/{row['id']}",
                "version": f'W/"{row["version"] or 0}-{row["status"]}"',
            },
        }

    def _user(self, client: dict, person: str) -> dict:
        found = self._users(client, person)
        if not found:
            raise Problem(404, "That user does not exist.")
        return found[0]

    @staticmethod
    def _user_values(body: dict) -> tuple[dict, str, str]:
        data = {
            name: body[k] for name in KEPT for k in body if k.lower() == name.lower() and body[k] not in (None, "", [])
        }
        user = str(data.get("userName") or "").strip()
        if not user:
            raise Problem(400, "userName is needed.", "invalidValue")
        name = data.get("name") if isinstance(data.get("name"), dict) else {}
        shown = (
            data.get("displayName")
            or name.get("formatted")
            or " ".join(filter(None, (name.get("givenName"), name.get("familyName"))))
            or user
        )
        mails = [m for m in data.get("emails") or [] if isinstance(m, dict) and m.get("value")]
        email = next(
            (m["value"] for m in mails if m.get("primary") in (True, "true", "True")),
            mails[0]["value"] if mails else user,
        )
        if len(json.dumps(data)) > 20000:
            raise Problem(400, "This record is too large.", "invalidValue")
        return data, str(shown)[:80], str(email) if "@" in str(email) else "unknown@invalid.example"

    def _external(self, client: dict, data: dict) -> str:
        """The same form that company sign-in uses, so that it finds this person."""
        return f"{client['provider_id'] or client['id']}:{data.get('externalId') or data['userName']}"

    def _add_user(self, client: dict, body: dict) -> dict:
        data, name, email = self._user_values(body)
        active, external = _bool(body.get("active", True)), self._external(client, data)
        before = self.db.one(
            "SELECT person_id,deleted,client_id FROM scim_users WHERE lower(user_name)=lower(?)", data["userName"]
        )
        if before and not (before["deleted"] and before["client_id"] == client["id"]):
            raise Conflict("Someone already has this userName.")
        if before:  # someone who comes back gets their own account and history again
            person = before["person_id"]
        else:
            known = self.db.one("SELECT id FROM people WHERE external_id=?", external)
            person = known["id"] if known else self.people.add_person(name, email, external)
        with self.db.write() as db:
            db.execute(
                """INSERT INTO scim_users(person_id,client_id,user_name,data,version,updated,deleted) VALUES(?,?,?,?,1,?,0) ON CONFLICT(person_id)
                          DO UPDATE SET client_id=excluded.client_id,user_name=excluded.user_name,data=excluded.data,version=scim_users.version+1,updated=excluded.updated,deleted=0""",
                (person, client["id"], data["userName"], json.dumps(data), time.time()),
            )
            db.execute("UPDATE people SET name=?,email=?,external_id=? WHERE id=?", (name, email, external, person))
        self._status(client, person, active)
        if active and self.tell:
            self.tell("person.joined", who=name)
        return self._user(client, person)

    def _save_user(self, client: dict, old: dict, body: dict) -> dict:
        data, name, email = self._user_values(body)
        active = _bool(next((v for k, v in body.items() if k.lower() == "active"), True))
        other = self.db.one(
            "SELECT person_id FROM scim_users WHERE lower(user_name)=lower(?) AND person_id<>?",
            data["userName"],
            old["id"],
        )
        if other:
            raise Conflict("Someone already has this userName.")
        if data != {k: old[k] for k in KEPT if k in old}:
            with self.db.write() as db:
                mine = db.execute("SELECT client_id FROM scim_users WHERE person_id=?", (old["id"],)).fetchone()
                db.execute(
                    """INSERT INTO scim_users(person_id,client_id,user_name,data,version,updated,deleted) VALUES(?,?,?,?,1,?,0) ON CONFLICT(person_id)
                              DO UPDATE SET user_name=excluded.user_name,data=excluded.data,version=scim_users.version+1,updated=excluded.updated""",
                    (old["id"], client["id"], data["userName"], json.dumps(data), time.time()),
                )
                row = db.execute("SELECT name,email FROM people WHERE id=?", (old["id"],)).fetchone()
                db.execute("UPDATE people SET name=?,email=? WHERE id=?", (name, email, old["id"]))
                if mine and mine["client_id"] == client["id"] and data.get("externalId") != old.get("externalId"):
                    db.execute("UPDATE people SET external_id=? WHERE id=?", (self._external(client, data), old["id"]))
                log(
                    db,
                    "person.changed",
                    name,
                    item=old["id"],
                    before={"name": row["name"], "email": row["email"]},
                    after={"name": name, "email": email},
                )
        self._status(client, old["id"], active)
        return self._user(client, old["id"])

    def _status(self, client: dict, person: str, active: bool) -> None:
        now = self.db.one("SELECT status FROM people WHERE id=?", person)["status"]
        if active != (now == "active"):
            if not active:
                self._removing(client, 1)
            self.people.set_status(person, "active" if active else "disabled")
            if not active and self.tell:
                self.tell("person.left", who=self.db.one("SELECT name FROM people WHERE id=?", person)["name"])

    def _remove_user(self, client: dict, user: dict) -> None:
        self._status(client, user["id"], False)
        with self.db.write() as db:
            db.execute(
                """INSERT INTO scim_users(person_id,client_id,user_name,data,version,updated,deleted) VALUES(?,?,?,?,1,?,1) ON CONFLICT(person_id)
                          DO UPDATE SET deleted=1,version=scim_users.version+1,updated=excluded.updated""",
                (
                    user["id"],
                    client["id"],
                    user["userName"],
                    json.dumps({k: user[k] for k in KEPT if k in user}),
                    time.time(),
                ),
            )
            rows = db.execute("SELECT group_id FROM scim_members WHERE person_id=?", (user["id"],)).fetchall()
            db.execute("DELETE FROM scim_members WHERE person_id=?", (user["id"],))
        if rows:
            self._map(client, user["id"])

    def _removing(self, client: dict, count: int) -> None:
        """A wrong filter or a broken export must not empty the organization."""
        with self.db.write() as db:
            self.db.lock(db, "scim_clients", client["id"])
            row = db.execute("SELECT trusted FROM scim_clients WHERE id=?", (client["id"],)).fetchone()
            since = max(time.time() - 86400, row["trusted"] or 0)
            done = db.execute(
                "SELECT coalesce(sum(count),0) FROM scim_removals WHERE client_id=? AND time>?", (client["id"], since)
            ).fetchone()[0]
            total = db.execute("SELECT count(*) FROM people WHERE status='active'").fetchone()[0]
            stop = (
                done + count > max(FEW, int(total * SHARE)) and not (row["trusted"] or 0) > time.time() - 3600
            )  # someone looked and resumed within the last hour
            if stop:
                db.execute("UPDATE scim_clients SET paused=? WHERE id=?", (time.time(), client["id"]))
                log(
                    db,
                    "provisioning.paused",
                    client["name"],
                    f"{done + count} removals within a day",
                    item=client["id"],
                )
            else:
                db.execute("INSERT INTO scim_removals VALUES(?,?,?)", (client["id"], time.time(), count))
        if stop:
            raise Problem(
                503,
                "Changes are paused, because this tool removed access from unusually many people. An administrator can look and resume under Teams, Company sign-in.",
            )

    # -- groups
    @staticmethod
    def _pair(team: str, role: str) -> str:
        return f"{'everywhere' if team == access.EVERYWHERE else team}.{role}"

    def _groups(self, client: dict, members: bool = True, only: str | None = None) -> list[dict]:
        teams = [
            {"id": access.EVERYWHERE, "name": "Everywhere", "created": 0},
            *self.db.rows("SELECT id,'Division '||name AS name,created FROM divisions ORDER BY lower(name)"),
            *self.db.rows("SELECT id,name,created FROM teams ORDER BY lower(name)"),
        ]
        roles = self.db.rows("SELECT id,name FROM roles ORDER BY lower(name)")
        found = (
            [
                {
                    "id": self._pair(t["id"], r["id"]),
                    "displayName": f"{t['name']}: {r['name']}",
                    "created": t["created"],
                    "version": 0,
                }
                for t in teams
                for r in roles
            ]
            if client["everyone"]
            else []
        )
        found += [
            {
                "id": g["id"],
                "displayName": g["name"],
                "externalId": g["external_id"],
                "created": g["created"],
                "version": g["version"],
            }
            for g in self.db.rows("SELECT * FROM scim_groups WHERE client_id=? ORDER BY lower(name)", client["id"])
        ]
        found = [g for g in found if only is None or g["id"] == only]
        inside: dict[str, list] = {}
        if members and found:
            for m in self.db.rows(
                "SELECT m.team_id,m.role_id,m.person_id,p.name FROM memberships m JOIN people p ON p.id=m.person_id ORDER BY m.created,p.id"
            ):
                inside.setdefault(self._pair(m["team_id"], m["role_id"]), []).append((m["person_id"], m["name"]))
            for m in self.db.rows(
                "SELECT m.group_id,m.person_id,p.name FROM scim_members m JOIN people p ON p.id=m.person_id ORDER BY p.id"
            ):
                inside.setdefault(m["group_id"], []).append((m["person_id"], m["name"]))
        result = []
        for g in found:
            people = [{"value": i, "display": n, "$ref": f"{self.base}/Users/{i}"} for i, n in inside.get(g["id"], [])]
            result.append(
                {
                    "schemas": [GROUP],
                    "id": g["id"],
                    **({"externalId": g["externalId"]} if g.get("externalId") else {}),
                    "displayName": g["displayName"],
                    **({"members": people} if members else {}),
                    "meta": {
                        "resourceType": "Group",
                        "created": _when(g["created"]),
                        "lastModified": _when(g["created"]),
                        "location": f"{self.base}/Groups/{g['id']}",
                        "version": f'W/"{g["version"]}-{digest(",".join(sorted(i for i, _ in inside.get(g["id"], []))))[:12]}"',
                    },
                }
            )
        return result

    def _group(self, client: dict, group: str) -> dict:
        found = self._groups(client, only=group)
        if not found:
            raise Problem(404, "That group does not exist.")
        return found[0]

    def _members(self, body: dict) -> set[str]:
        given = next((v for k, v in body.items() if k.lower() == "members"), None) or []
        ids = {str(m.get("value") if isinstance(m, dict) else m) for m in given}
        for person in ids:
            if not self.db.one("SELECT 1 AS ok FROM people WHERE id=?", person):
                raise Problem(400, "A member of this group does not exist.", "invalidValue")
        return ids

    def _add_group(self, client: dict, body: dict) -> dict:
        name = str(body.get("displayName") or "").strip()[:200]
        if not name:
            raise Problem(400, "displayName is needed.", "invalidValue")
        if not client["provider_id"]:
            raise Problem(
                400,
                "New groups need a company sign-in with mappings. A governance tool uses the groups that exist for each role in each team.",
                "invalidValue",
            )
        members, group = self._members(body), new_id()
        if any(g["displayName"].lower() == name.lower() for g in self._groups(client, False)):
            raise Conflict("A group with this name exists already.")
        with self.db.write() as db:
            db.execute(
                "INSERT INTO scim_groups VALUES(?,?,?,?,1,?)",
                (group, client["id"], name, body.get("externalId"), time.time()),
            )
            db.executemany("INSERT INTO scim_members VALUES(?,?)", [(group, m) for m in members])
            log(db, "group.added", name, item=group)
        for person in members:
            self._map(client, person)
        return self._group(client, group)

    def _save_group(self, client: dict, old: dict, body: dict) -> dict:
        now, wanted = {m["value"] for m in old["members"]}, self._members(body)
        gone, new = now - wanted, wanted - now
        if gone:
            self._removing(client, len(gone))
        row = self.db.one("SELECT * FROM scim_groups WHERE id=? AND client_id=?", old["id"], client["id"])
        if not row:
            team, _, role = old["id"].partition(".")
            team = access.EVERYWHERE if team == "everywhere" else team
            for person in sorted(new):
                self.people.give(person, role, team, source="scim:" + client["id"])
            for person in sorted(gone):
                self.people.take(person, role, team)
            return self._group(client, old["id"])
        name = str(body.get("displayName") or row["name"]).strip()[:200]
        with self.db.write() as db:
            db.execute(
                "UPDATE scim_groups SET name=?,external_id=?,version=version+1 WHERE id=?",
                (name, body.get("externalId") or row["external_id"], old["id"]),
            )
            for person in sorted(gone):
                db.execute("DELETE FROM scim_members WHERE group_id=? AND person_id=?", (old["id"], person))
            db.executemany(
                "INSERT INTO scim_members VALUES(?,?) ON CONFLICT DO NOTHING", [(old["id"], m) for m in sorted(new)]
            )
            log(db, "group.changed", name, f"{len(new)} added, {len(gone)} removed", item=old["id"])
        for person in sorted(wanted | gone if name != row["name"] else new | gone):
            self._map(client, person)
        return self._group(client, old["id"])

    def _remove_group(self, client: dict, group: dict) -> None:
        if not self.db.one("SELECT 1 AS ok FROM scim_groups WHERE id=? AND client_id=?", group["id"], client["id"]):
            raise Problem(
                400, "This group stands for a role in a team. It goes away with its team or role.", "mutability"
            )
        people = [m["value"] for m in group["members"]]
        if people:
            self._removing(client, len(people))
        with self.db.write() as db:
            db.execute("DELETE FROM scim_groups WHERE id=?", (group["id"],))
            log(db, "group.removed", group["displayName"], item=group["id"])
        for person in people:
            self._map(client, person)

    def _map(self, client: dict, person: str) -> None:
        """Roles from the groups that this tool pushed."""
        rows = self.db.rows(
            "SELECT g.name,g.external_id FROM scim_members m JOIN scim_groups g ON g.id=m.group_id WHERE m.person_id=? AND g.client_id=?",
            person,
            client["id"],
        )
        self.directory.apply(
            person, client["provider_id"], {v for r in rows for v in (r["name"], r["external_id"]) if v}
        )

    # -- what this server can do
    def _about(self, kind: str, rest: list[str]) -> tuple[int, dict]:
        yes, no = {"supported": True}, {"supported": False}
        if kind == "ServiceProviderConfig":
            return 200, {
                "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
                "patch": yes,
                "bulk": {**no, "maxOperations": 0, "maxPayloadSize": 0},
                "filter": {**yes, "maxResults": PAGE},
                "changePassword": no,
                "sort": no,
                "etag": yes,
                "authenticationSchemes": [
                    {
                        "type": "oauthbearertoken",
                        "name": "Bearer token",
                        "description": "A token from AstraForge, or one from the OAuth client credentials flow",
                        "primary": True,
                    }
                ],
                "meta": {"resourceType": "ServiceProviderConfig", "location": f"{self.base}/ServiceProviderConfig"},
            }
        if kind == "ResourceTypes":
            found = [
                {
                    "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"],
                    "id": n,
                    "name": n,
                    "endpoint": f"/{n}s",
                    "schema": s,
                    **({"schemaExtensions": [{"schema": WORK, "required": False}]} if n == "User" else {}),
                    "meta": {"resourceType": "ResourceType", "location": f"{self.base}/ResourceTypes/{n}"},
                }
                for n, s in (("User", USER), ("Group", GROUP))
            ]
        else:
            found = [
                {
                    "schemas": ["urn:ietf:params:scim:schemas:core:2.0:Schema"],
                    "id": i,
                    "name": n,
                    "description": n,
                    "attributes": a,
                    "meta": {"resourceType": "Schema", "location": f"{self.base}/Schemas/{i}"},
                }
                for i, n, a in SCHEMAS
            ]
        if rest:
            one = next((f for f in found if f["id"].lower() == rest[0].lower()), None)
            if not one:
                raise Problem(404, "There is nothing at this address.")
            return 200, one
        return 200, {
            "schemas": [API + "ListResponse"],
            "totalResults": len(found),
            "startIndex": 1,
            "itemsPerPage": len(found),
            "Resources": found,
        }


def _attribute(
    name: str,
    kind: str = "string",
    many: bool = False,
    needed: bool = False,
    unique: str = "none",
    mutable: str = "readWrite",
    inside: list | None = None,
) -> dict:
    return {
        "name": name,
        "type": kind,
        "multiValued": many,
        "description": name,
        "required": needed,
        "caseExact": False,
        "mutability": mutable,
        "returned": "default",
        "uniqueness": unique,
        **({"subAttributes": inside} if inside else {}),
    }


_VALUES = [_attribute("value"), _attribute("type"), _attribute("primary", "boolean")]
SCHEMAS = (
    (
        USER,
        "User",
        [
            _attribute("userName", needed=True, unique="server"),
            _attribute("externalId"),
            _attribute("displayName"),
            _attribute("active", "boolean"),
            _attribute("title"),
            _attribute("nickName"),
            _attribute("userType"),
            _attribute("locale"),
            _attribute("timezone"),
            _attribute("name", "complex", inside=[_attribute(n) for n in ("formatted", "familyName", "givenName")]),
            _attribute("emails", "complex", True, inside=_VALUES),
            _attribute("phoneNumbers", "complex", True, inside=_VALUES),
            _attribute(
                "groups",
                "complex",
                True,
                mutable="readOnly",
                inside=[_attribute("value", mutable="readOnly"), _attribute("display", mutable="readOnly")],
            ),
        ],
    ),
    (
        WORK,
        "EnterpriseUser",
        [_attribute(n) for n in ("employeeNumber", "costCenter", "organization", "division", "department")]
        + [_attribute("manager", "complex", inside=[_attribute("value"), _attribute("displayName")])],
    ),
    (
        GROUP,
        "Group",
        [
            _attribute("displayName", needed=True),
            _attribute("externalId"),
            _attribute(
                "members", "complex", True, inside=[_attribute("value"), _attribute("display", mutable="readOnly")]
            ),
        ],
    ),
)
