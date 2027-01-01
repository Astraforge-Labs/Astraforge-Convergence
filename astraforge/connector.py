# SPDX-License-Identifier: AGPL-3.0-only
"""Runs connectors described by the JSON files in connectors/. See docs/CONNECTORS.md."""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from . import access, net
from .approvals import Approvals
from .connection_access import IDENTITY, OPEN, ConnectionAccess
from .db import Database, new_id
from .errors import AppError, Forbidden, NotFound, ServiceError
from .history import log
from .vault import Vault

FOLDER = Path(__file__).parent / "connectors"
FIELD = re.compile(r"\{([a-z_]+)\}")
# How a connection can be limited to some repositories or projects. `asks`: where a request names one. `shows`: which part of a
# result names it, so that the others are left out. An action that is not here does not run on a limited connection.
LIMITS = {
    "github": {
        "word": "Repositories",
        "help": "owner/name, or owner/* for all of one owner",
        "asks": dict.fromkeys(("issues", "create_issue", "comment_issue", "close_issue"), "{owner}/{repo}"),
        "shows": {"repos": "title"},
    },
    "gitlab": {
        "word": "Projects",
        "help": "group/name, or group/* for all of one group",
        "asks": {"create_issue": "{project}", "comment_issue": "{project}"},
        "shows": {"projects": "title", "issues": "detail"},
    },
    "azure-devops": {
        "word": "Projects or repositories",
        "help": "Project/repository, or Project/* for a whole project",
        "asks": {"builds": "{project}", "repos": "{project}", "test_results": "{project}"},
        "shows": {"projects": "title", "all_repos": "title"},
    },
    "jira": {
        "word": "Projects",
        "help": "The key of each project, such as PAY",
        "asks": {"create_issue": "{project}", "comment_issue": "{key}"},
        "shows": {"issues": "key"},
    },
}
GONE = "That connection no longer exists."
PATTERNS = {"site": r"[A-Za-z0-9][A-Za-z0-9-]{0,62}", "host": r"[A-Za-z0-9][A-Za-z0-9.-]{0,200}"}


@lru_cache(maxsize=1)
def catalog() -> dict[str, dict]:
    items = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(FOLDER.glob("*.json"))]
    return {item["id"]: item for item in items}


def called(info: dict) -> set[str]:
    """What people call this tool: "Entra", "Microsoft Entra ID" and "entra-id" are the same."""
    full = re.sub(r"\s*\(.*\)", "", info["name"]).casefold()
    short = re.sub(r"^(?:microsoft|owasp|hashicorp) | (?:cloud|id)$", "", full)
    first = short.split()[0]
    alone = {first} if first not in ("azure", "power", "argo", "hugging", "key", "jira", "identity") else set()
    return {info["id"], info["id"].replace("-", " "), full, short} | alone


def named_in(text: str) -> list[dict]:
    """The tools that these words name. The longest name counts first, so that "Azure DevOps" does not mean Azure too."""
    items, left, found = catalog(), " ".join(text.casefold().split()), []
    names = sorted(((name, i) for i, info in items.items() for name in called(info)), key=lambda n: -len(n[0]))
    for name, record in names:
        new = re.sub(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", " ", left)
        if new != left:
            left = new
            found.append(record)
    return [items[i] for i in dict.fromkeys(found)]


def manifest(connector: str) -> dict:
    if connector not in catalog():
        raise NotFound("That connector is not available.")
    return catalog()[connector]


def dig(value, path: str):
    for part in path.split(".") if path else []:
        if isinstance(value, list):
            value = value[int(part)] if part.isdigit() and int(part) < len(value) else None
        elif isinstance(value, dict):
            value = value.get(part)
        else:
            return None
    return value


def fill(template: str, values: dict, encode: bool = True) -> str:
    def one(match):
        text = str(values.get(match[1], ""))
        return quote(text, safe="") if encode else text

    return FIELD.sub(one, template)


def fill_body(value, values: dict):
    if isinstance(value, dict):
        return {k: fill_body(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [fill_body(v, values) for v in value]
    return fill(value, values, encode=False) if isinstance(value, str) else value


def check_fields(fields: list[dict], given: dict) -> dict:
    values = {}
    for field in fields:
        text = str(given.get(field["id"], "") or "").strip()
        if not text:
            if field.get("optional"):
                values[field["id"]] = field.get("default", "")
                continue
            raise AppError(f"Enter {field['label']}.")
        if len(text) > 20000 or "\n" in text and not field.get("multiline"):
            raise AppError(f"{field['label']} is not valid.")
        kind = field.get("type", "text")
        if kind in PATTERNS and not re.fullmatch(PATTERNS[kind], text):
            raise AppError(f"{field['label']} is not valid. {field.get('help', '')}".strip())
        if kind == "url":
            parts = urlsplit(text)
            if (
                parts.scheme not in ("http", "https")
                or not parts.hostname
                or parts.query
                or parts.fragment
                or parts.username
            ):
                raise AppError(f"{field['label']} must be a full address, starting with https://")
            text = text.rstrip("/")
        values[field["id"]] = text
    return values


def fits(allowed: list[str], connector: str, place: str) -> bool:
    """Whether a repository or project is on the list. `Shop/*` covers everything in Shop, and Shop itself."""
    if not allowed:
        return True
    name = str(place or "").strip().lower()
    if connector == "jira":
        name = name.split("-")[0]
    elif "#" in name:
        name = name.split("#")[0]
    return (
        bool(name)
        and ".." not in name
        and any(
            name == a or a.endswith("/*") and (name == a[:-2] or name.startswith(a[:-1]))
            for a in map(str.lower, allowed)
        )
    )


class Connectors:
    def __init__(self, db: Database, vault: Vault, approvals: Approvals):
        self.db, self.vault = db, vault
        self.tokens: dict[str, tuple[str, float]] = {}
        self.lock = threading.Lock()
        self.access = ConnectionAccess(db)
        self.second = None  # set by the app
        self.grants = None  # set by Grants: tokens from a sign-in or a GitHub App
        approvals.handlers["connector"] = lambda p: self._run_write(p)

    # -- saved connections --------------------------------------------------
    def list(self, settings: bool = False) -> list[dict]:
        """The connections that this person may use. With `settings` also those that they only set up."""
        where, teams = access.only("connection.read")
        rows = self.db.rows(
            f"SELECT id,team_id AS team,connector,name,config,status,checked,allowed,read_only,personal,owner,owner_id,keyed,created,guard,team_id FROM connections WHERE {where} ORDER BY name",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        mine = self.access.mine()
        found = [
            {**r, "level": self.access.level(r, mine), "manage": self.access.manages(r)}
            for r in rows
            if r["connector"] in catalog()
        ]
        return [
            {
                **{k: v for k, v in r.items() if k != "team_id"},
                "people": self.db.shared and r["manage"],  # whether this person decides who may use it
                "config": json.loads(r["config"]),
                "allowed": json.loads(r["allowed"]),
                "read_only": bool(r["read_only"]),
                "personal": bool(r["personal"]),
                "keyed": r["keyed"] or r["created"],
            }
            for r in found
            if r["level"] or settings and r["manage"]
        ]

    def get(self, connection_id: str) -> dict:
        """A connection for work with it, and only for somebody who may use this one."""
        row = self._any(connection_id)
        if not row["level"]:
            if not row["manage"]:
                raise NotFound(GONE)
            raise Forbidden(f"You set up {row['name']}, but you are not on its list of people who may use it.")
        return row

    def _any(self, connection_id: str) -> dict:
        row = self.db.one("SELECT * FROM connections WHERE id=?", connection_id)
        # Code, scans and pipelines are reached through a connection, so their permissions count in its team.
        access.reach(
            row and row["team_id"],
            "connection.read",
            ("connection", "code", "scan", "pipeline"),
            GONE,
        )
        return {
            **row,
            "config": json.loads(row["config"]),
            "allowed": json.loads(row["allowed"]),
            "level": self.access.level(row),
            "manage": self.access.manages(row),
        }

    @staticmethod
    def place(data: dict) -> str:
        """The team for a new connection, by the right that its kind needs."""
        return access.team_for_new("connection.own" if data.get("personal") else "connection.manage", data.get("team"))

    @staticmethod
    def shared(row: dict) -> dict:
        """For something that works for the whole team, also when this person is away."""
        if row["personal"]:
            raise AppError(
                "This works for the whole team, so it needs a connection of the team and not one that belongs to one person."
            )
        return row

    def owned(self, connection_id: str) -> dict:
        """For changing it. A personal one belongs to its person, and the others to whoever manages connections."""
        row = self._any(connection_id)
        if not row["level"] and not row["manage"]:
            raise NotFound(GONE)
        if not row["manage"]:
            access.require("connection.own" if row["personal"] else "connection.manage", row["team_id"])
            if not row["personal"]:  # somebody on the list, without the right to set up identity tools
                access.require("connection.identity", row["team_id"])
        return row

    # -- limits -------------------------------------------------------------------
    @staticmethod
    def limits(connector: str, given) -> list[str]:
        """The list of repositories or projects, checked. An empty one is no limit."""
        found = list(
            dict.fromkeys(
                " ".join(str(x).split()).strip("/")
                for x in (given if isinstance(given, list) else str(given or "").replace(",", "\n").split("\n"))
                if str(x).strip()
            )
        )
        if not found:
            return []
        if connector not in LIMITS:
            raise AppError("This service cannot be limited here. Use a key that can do less.")
        if len(found) > 200 or any(
            len(x) > 200
            or not re.fullmatch(
                r"[A-Za-z0-9]{1,30}" if connector == "jira" else r"[\w. -]+(/[\w. -]+)*/([\w. -]+|\*)", x
            )
            or ".." in x
            for x in found
        ):
            raise AppError(f"One entry is not valid. Write {LIMITS[connector]['help']}.")
        return found

    @staticmethod
    def within(row: dict, place: str) -> None:
        """Refuses a repository or project that the connection is not for, whatever its key could open."""
        if not fits(row["allowed"], row["connector"], place):
            raise Forbidden(
                f"The connection {row['name']} is limited to {', '.join(row['allowed'][:5])}{' and more' if len(row['allowed']) > 5 else ''}."
            )

    @staticmethod
    def writes(row: dict) -> None:
        if row["read_only"]:
            raise Forbidden(f"The connection {row['name']} is for reading only.")
        if row["level"] != "change":
            raise Forbidden(f"You may read through {row['name']}, and not change anything with it.")

    def _bounded(self, row: dict, operation: dict, params: dict) -> None:
        if row["allowed"]:
            rules = LIMITS[row["connector"]]
            if operation["id"] in rules["asks"]:
                self.within(row, fill(rules["asks"][operation["id"]], params, encode=False))
            elif operation["id"] not in rules["shows"]:
                raise Forbidden(
                    f"This is not possible with {row['name']}, because it is limited to some {rules['word'].lower()}."
                )

    def change(self, connection_id: str, data: dict) -> dict:
        """A new name, new limits or a new key. The connection stays the same, so nothing that uses it has to be set up again."""
        row = self.owned(connection_id)
        info, me = manifest(row["connector"]), access.current()
        name = (" ".join(str(data.get("name") or row["name"]).split()))[:80]
        if set(data.get("fields") or {}) - {
            f["id"] for f in info["fields"] if f.get("type") == "secret"
        }:  # another address would get the saved key
            raise AppError("Only the key can be renewed. For another address or account, add a new connection.")
        allowed = self.limits(row["connector"], data["allowed"]) if "allowed" in data else row["allowed"]
        read_only = int(bool(data["read_only"])) if "read_only" in data else row["read_only"]
        secret = {k: str(v) for k, v in (data.get("fields") or {}).items() if v}
        self._forget(connection_id)
        waits = self._ask(row, name, bool(read_only), allowed)
        if waits:
            allowed, read_only = row["allowed"], row["read_only"]
        config, keyed = row["config"], row["keyed"]
        if secret:
            if config.get("service") or config.get("app"):
                raise AppError("Sign in again to renew this connection.")
            ids = {f["id"] for f in info["fields"] if f.get("type") == "secret"}
            kept = self.vault.get(row["secret_ref"])
            values = check_fields(info["fields"], {**config, **kept, **secret})
            new = {
                **row,
                "config": {k: v for k, v in values.items() if k not in ids},
                "secret_ref": self.vault.put({k: v for k, v in values.items() if k in ids}),
            }
            self.tokens.pop(connection_id, None)
            try:
                self.call(new, {"id": "test", **info["test"]}, {})
            except AppError:
                self.vault.drop(new["secret_ref"])
                self.tokens.pop(connection_id, None)
                raise
            self.vault.put({k: v for k, v in values.items() if k in ids}, row["secret_ref"])
            self.vault.drop(new["secret_ref"])
            config, keyed = new["config"], time.time()
        with self.db.write() as db:
            db.execute(
                "UPDATE connections SET name=?,allowed=?,read_only=?,config=?,keyed=? WHERE id=?",
                (name, json.dumps(allowed), read_only, json.dumps(config), keyed, connection_id),
            )
            log(
                db,
                "connection.changed",
                name,
                "new key" if secret else "done",
                row["team_id"],
                connection_id,
                {"allowed": ", ".join(row["allowed"]) or "everything", "reading only": bool(row["read_only"])},
                {"allowed": ", ".join(allowed) or "everything", "reading only": bool(read_only), "by": me.name},
            )
        return {"id": connection_id, **(waits or {})}

    # -- a second person for what can change things elsewhere ---------------------------
    def _ask(self, row: dict, name: str, read_only: bool, allowed: list[str]) -> dict | None:
        """A connection of a team that can change things in another tool, or in more places than before, needs a second person. An own one
        works only for its person, and each change with it still needs their yes."""
        info, wider = (
            manifest(row["connector"]),
            bool(row["allowed"]) and (not allowed or not set(allowed) <= set(row["allowed"])),
        )
        if (
            not self.second
            or row["personal"]
            or read_only
            or not (row["read_only"] or wider)
            or not (info.get("limit") or any(o.get("writes") for o in info["operations"]))
        ):
            return None
        return self.second.need(
            "connection.write",
            row["team_id"],
            row["id"],
            f"{name} may change things in {info['name']}",
            [
                f"It is limited to {', '.join(allowed)}" if allowed else "It has no limit here, only that of its key",
                *(["More places than before"] if wider else []),
            ],
            {"allowed": allowed, "team": row["team_id"]},
        )

    def join(self, second) -> None:
        self.second = second
        self.access.join(second)
        second.handle("connection.write", ("risk.approve",), self._open_up, "connection.manage")

    def _open_up(self, connection_id: str, payload: dict) -> None:
        with self.db.write() as db:
            row = db.execute(
                "UPDATE connections SET read_only=0,allowed=? WHERE id=? RETURNING name,team_id",
                (json.dumps(payload["allowed"]), connection_id),
            ).fetchone()
            if not row:
                raise NotFound("That connection no longer exists.")
            log(
                db,
                "connection.changed",
                row["name"],
                "done",
                row["team_id"],
                connection_id,
                after={"allowed": ", ".join(payload["allowed"]) or "everything", "reading only": False},
            )

    def _forget(self, connection_id: str) -> None:
        """What was asked before does not count any more, once the connection changed or is gone."""
        with self.db.write() as db:
            db.execute(
                "UPDATE seconds SET state='replaced' WHERE kind='connection.write' AND item=? AND state='asked'",
                (connection_id,),
            )

    def save(
        self,
        connector: str,
        name: str,
        given: dict,
        team: str | None = None,
        allowed=None,
        read_only: bool = False,
        personal: bool = False,
    ) -> dict:
        info, team = manifest(connector), self.place({"team": team, "personal": personal})
        values, limits, me = check_fields(info["fields"], given), self.limits(connector, allowed), access.current()
        identity = self.db.shared and info["category"] == "Identity"
        if identity:
            access.require("connection.identity", team)
        secret_ids = {f["id"] for f in info["fields"] if f.get("type") == "secret"}
        ref = self.vault.put({k: v for k, v in values.items() if k in secret_ids})
        config = {k: v for k, v in values.items() if k not in secret_ids}
        row = {"id": new_id(), "connector": connector, "name": (name.strip() or info["name"])[:80]}
        waits = self._ask(
            {**row, "team_id": team, "read_only": True, "personal": personal, "allowed": []},
            row["name"],
            bool(read_only),
            limits,
        )
        read_only = read_only or bool(waits)  # until someone agreed
        with self.db.write() as db:
            db.execute(
                "INSERT INTO connections(id,connector,name,config,secret_ref,created,team_id,allowed,read_only,owner_id,owner,keyed,personal,guard) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    row["id"],
                    connector,
                    row["name"],
                    json.dumps(config),
                    ref,
                    time.time(),
                    team,
                    json.dumps(limits),
                    int(bool(read_only)),
                    me.id,
                    me.name,
                    time.time(),
                    int(bool(personal)),
                    IDENTITY if identity and not personal else OPEN,
                ),
            )
            log(
                db,
                "connection.added",
                row["name"],
                team=team,
                item=row["id"],
                after={
                    "service": info["name"],
                    "limited to": ", ".join(limits) or "nothing",
                    "reading only": bool(read_only),
                    "only for": me.name if personal else "the team",
                },
            )
        return {**row, **(waits or {})}

    def remove(self, connection_id: str) -> None:
        row = self.owned(connection_id)
        self._forget(connection_id)
        with self.db.write() as db:
            db.execute("DELETE FROM connections WHERE id=?", (connection_id,))
            log(db, "connection.removed", row["name"], team=row["team_id"], item=connection_id)
        self.vault.drop(row["secret_ref"])
        self.tokens.pop(connection_id, None)

    def test(self, connection_id: str) -> dict:
        row = self.owned(connection_id)
        info = manifest(row["connector"])
        try:
            self.call(row, info["test"], {})
            status = "working"
            return {"status": status}
        except AppError:
            status = "failing"
            raise
        finally:
            with self.db.write() as db:
                db.execute("UPDATE connections SET status=?,checked=? WHERE id=?", (status, time.time(), connection_id))

    # -- requests -------------------------------------------------------------
    def token(self, row: dict) -> str:
        """The key of a connection, or the current token when someone signed in or installed an app."""
        if row["config"].get("service") or row["config"].get("app"):
            return self.grants.token(row)
        return self.vault.get(row["secret_ref"]).get("token", "")

    def _auth(self, row: dict, info: dict, values: dict) -> dict:
        auth = info["auth"]
        kind = auth["type"]
        if kind == "none":
            return {}
        if kind == "headers":
            return {k: v for k, v in fill_body(auth["headers"], values).items() if v}
        if kind == "basic":
            pair = fill(auth["user"], values, False) + ":" + fill(auth["password"], values, False)
            return {"Authorization": "Basic " + base64.b64encode(pair.encode()).decode()}
        with self.lock:
            token, expires = self.tokens.get(row["id"], ("", 0.0))
            if expires < time.time() + 60:
                url = fill(auth["url"], values, False) if auth["url"].startswith("{") else fill(auth["url"], values)
                options = {"allow_private": bool(info.get("self_hosted")), "timeout": 20}
                if kind == "oauth":
                    reply = net.request_json(url, form=urlencode(fill_body(auth["form"], values)), **options)
                    token, life = reply.get("access_token", ""), int(reply.get("expires_in", 600))
                else:  # session: sign in with a name and password, get a short-lived token back
                    reply = net.request_json(url, data=fill_body(auth["body"], values), **options)
                    token, life = reply if isinstance(reply, str) else "", 600
                if not token:
                    raise ServiceError(f"{info['name']} did not return a sign-in token.")
                self.tokens[row["id"]] = (token, time.time() + life)
        return {"Authorization": auth.get("header", "Bearer {token}").replace("{token}", token)}

    def call(self, row: dict, operation: dict, params: dict):
        info = manifest(row["connector"])
        values = {**row["config"], **self.vault.get(row["secret_ref"])}
        signed = row["config"].get("service") or row["config"].get("app")
        if signed:
            values = {**row["config"], "token": self.token(row)}
        base = info["base"]
        base = (
            f"https://api.atlassian.com/ex/jira/{row['config']['cloud']}"
            if signed == "jira"
            else fill(base, values, encode=False)
            if base.startswith("{")
            else fill(base, values)
        )
        merged = {**{k: v for k, v in values.items()}, **params}
        url = base + fill(operation["path"], merged)
        query = {k: v for k, v in fill_body(operation.get("query", {}), merged).items() if v != ""}
        if query:
            url += ("&" if "?" in url else "?") + urlencode(query, doseq=True)
        headers = {
            **info.get("headers", {}),
            **({"Authorization": "Bearer " + values["token"]} if signed == "jira" else self._auth(row, info, values)),
        }
        body = fill_body(operation["body"], merged) if "body" in operation else None
        try:
            reply = net.request_json(
                url,
                data=body,
                headers=headers,
                method=operation.get("method", "GET"),
                allow_private=bool(info.get("self_hosted")),
            )
        except ServiceError as exc:
            if exc.upstream_status == 401:
                self.tokens.pop(row["id"], None)
            raise
        check = operation.get("ok") or info.get("ok")
        if check and dig(reply, check) in (False, None):
            raise ServiceError(
                f"{info['name']} refused the request: {str(dig(reply, 'error') or 'no reason given')[:120]}"
            )
        if info.get("errors") and dig(reply, info["errors"]):
            raise ServiceError(f"{info['name']} refused the request. Check the key's permissions.")
        return reply

    @staticmethod
    def _operation(info: dict, operation_id: str) -> dict:
        found = next((o for o in info["operations"] if o["id"] == operation_id), None)
        if not found:
            raise NotFound("That action is not available.")
        return found

    def read(self, connection_id: str, operation_id: str, given: dict) -> list[dict]:
        row = self.get(connection_id)
        info = manifest(row["connector"])
        operation = self._operation(info, operation_id)
        if operation.get("writes"):
            raise AppError("This action changes data and needs approval.")
        params = check_fields(operation.get("params", []), given)
        self._bounded(row, operation, params)
        items = dig(self.call(row, operation, params), operation.get("items", ""))
        if isinstance(items, dict):
            items = list(items.values()) if operation.get("values") else [items]
        shape, result = operation["map"], []
        for item in (items or [])[:200]:
            entry = {key: self._cell(item, path, row["config"]) for key, path in shape.items()}
            if not str(entry.get("url", "")).startswith(("https://", "http://")):
                entry["url"] = ""
            if (
                row["allowed"]
                and operation_id in LIMITS[row["connector"]]["shows"]
                and not fits(
                    row["allowed"], row["connector"], entry.get(LIMITS[row["connector"]]["shows"][operation_id], "")
                )
            ):
                continue  # the key can see it, but this connection is not for it
            result.append(entry)
        return result

    @staticmethod
    def _cell(item, path: str, config: dict) -> str:
        if "{" in path:
            value = re.sub(
                r"\{([^}]+)\}", lambda m: str(config[m[1][1:]] if m[1].startswith("$") else dig(item, m[1]) or ""), path
            )
        else:
            value = dig(item, path) if path != "." else item
        if isinstance(value, (dict, list)):
            value = json.dumps(value)
        return "" if value is None else str(value)[:500]

    def prepare_write(self, approvals: Approvals, connection_id: str, operation_id: str, given: dict) -> dict:
        row = self.get(connection_id)
        info = manifest(row["connector"])
        operation = self._operation(info, operation_id)
        if not operation.get("writes"):
            raise AppError("This action only reads data.")
        params = check_fields(operation.get("params", []), given)
        self.writes(row)
        self._bounded(row, operation, params)
        ticket = approvals.ask(
            "connector",
            f"{operation['label']} in {row['name']}",
            {"connection": connection_id, "operation": operation_id, "params": params},
            row["team_id"],
        )
        shown = [
            {"label": f["label"], "value": params[f["id"]]} for f in operation.get("params", []) if params[f["id"]]
        ]
        return {**ticket, "details": shown}

    def _run_write(self, payload: dict) -> dict:
        row = self.get(payload["connection"])
        operation = self._operation(manifest(row["connector"]), payload["operation"])
        self.writes(row)  # the limits may have changed since it was prepared
        self._bounded(row, operation, payload["params"])
        reply = self.call(row, operation, payload["params"])
        url = self._cell(reply, operation.get("result_url", ""), row["config"]) if operation.get("result_url") else ""
        return {"message": f"{operation['label']}: done", "url": url if url.startswith("https://") else ""}
