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
from .db import Database, new_id
from .errors import AppError, NotFound, ServiceError
from .history import log
from .vault import Vault

FOLDER = Path(__file__).parent / "connectors"
FIELD = re.compile(r"\{([a-z_]+)\}")
PATTERNS = {"site": r"[A-Za-z0-9][A-Za-z0-9-]{0,62}", "host": r"[A-Za-z0-9][A-Za-z0-9.-]{0,200}"}


@lru_cache(maxsize=1)
def catalog() -> dict[str, dict]:
    items = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(FOLDER.glob("*.json"))]
    return {item["id"]: item for item in items}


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
            if parts.scheme not in ("http", "https") or not parts.hostname or parts.query or parts.fragment or parts.username:
                raise AppError(f"{field['label']} must be a full address, starting with https://")
            text = text.rstrip("/")
        values[field["id"]] = text
    return values


class Connectors:
    def __init__(self, db: Database, vault: Vault, approvals: Approvals):
        self.db, self.vault = db, vault
        self.tokens: dict[str, tuple[str, float]] = {}
        self.lock = threading.Lock()
        self.grants = None  # set by Grants: tokens from a sign-in or a GitHub App
        approvals.handlers["connector"] = lambda p: self._run_write(p)

    # -- saved connections --------------------------------------------------
    def list(self) -> list[dict]:
        where, teams = access.only("connection.read")
        rows = self.db.rows(f"SELECT id,team_id AS team,connector,name,config,status,checked FROM connections WHERE {where} ORDER BY name", *teams)  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
        return [{**r, "config": json.loads(r["config"])} for r in rows if r["connector"] in catalog()]

    def get(self, connection_id: str) -> dict:
        row = self.db.one("SELECT * FROM connections WHERE id=?", connection_id)
        # Code, scans and pipelines are reached through a connection, so their permissions count in its team.
        access.reach(row and row["team_id"], "connection.read", ("connection", "code", "scan", "pipeline"), "That connection no longer exists.")
        return {**row, "config": json.loads(row["config"])}

    def save(self, connector: str, name: str, given: dict, team: str | None = None) -> dict:
        info, team = manifest(connector), access.team_for_new("connection.manage", team)
        values = check_fields(info["fields"], given)
        secret_ids = {f["id"] for f in info["fields"] if f.get("type") == "secret"}
        ref = self.vault.put({k: v for k, v in values.items() if k in secret_ids})
        config = {k: v for k, v in values.items() if k not in secret_ids}
        row = {"id": new_id(), "connector": connector, "name": (name.strip() or info["name"])[:80]}
        with self.db.write() as db:
            db.execute("INSERT INTO connections(id,connector,name,config,secret_ref,created,team_id) VALUES(?,?,?,?,?,?,?)",
                       (row["id"], connector, row["name"], json.dumps(config), ref, time.time(), team))
            log(db, "connection.added", row["name"], team=team, item=row["id"], after={"service": info["name"]})
        return row

    def remove(self, connection_id: str) -> None:
        row = self.get(connection_id)
        with self.db.write() as db:
            db.execute("DELETE FROM connections WHERE id=?", (connection_id,))
            log(db, "connection.removed", row["name"], team=row["team_id"], item=connection_id)
        self.vault.drop(row["secret_ref"])
        self.tokens.pop(connection_id, None)

    def test(self, connection_id: str) -> dict:
        row = self.get(connection_id)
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
        base = f"https://api.atlassian.com/ex/jira/{row['config']['cloud']}" if signed == "jira" else fill(base, values, encode=False) if base.startswith("{") else fill(base, values)
        merged = {**{k: v for k, v in values.items()}, **params}
        url = base + fill(operation["path"], merged)
        query = {k: v for k, v in fill_body(operation.get("query", {}), merged).items() if v != ""}
        if query:
            url += ("&" if "?" in url else "?") + urlencode(query, doseq=True)
        headers = {**info.get("headers", {}), **({"Authorization": "Bearer " + values["token"]} if signed == "jira" else self._auth(row, info, values))}
        body = fill_body(operation["body"], merged) if "body" in operation else None
        try:
            reply = net.request_json(url, data=body, headers=headers, method=operation.get("method", "GET"),
                                     allow_private=bool(info.get("self_hosted")))
        except ServiceError as exc:
            if exc.upstream_status == 401:
                self.tokens.pop(row["id"], None)
            raise
        check = operation.get("ok") or info.get("ok")
        if check and dig(reply, check) in (False, None):
            raise ServiceError(f"{info['name']} refused the request: {str(dig(reply, 'error') or 'no reason given')[:120]}")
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
        items = dig(self.call(row, operation, params), operation.get("items", ""))
        if isinstance(items, dict):
            items = list(items.values()) if operation.get("values") else [items]
        shape, result = operation["map"], []
        for item in (items or [])[:200]:
            entry = {key: self._cell(item, path, row["config"]) for key, path in shape.items()}
            if not str(entry.get("url", "")).startswith(("https://", "http://")):
                entry["url"] = ""
            result.append(entry)
        return result

    @staticmethod
    def _cell(item, path: str, config: dict) -> str:
        if "{" in path:
            value = re.sub(r"\{([^}]+)\}", lambda m: str(config[m[1][1:]] if m[1].startswith("$") else dig(item, m[1]) or ""), path)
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
        ticket = approvals.ask("connector", f"{operation['label']} in {row['name']}",
                               {"connection": connection_id, "operation": operation_id, "params": params}, row["team_id"])
        shown = [{"label": f["label"], "value": params[f["id"]]} for f in operation.get("params", []) if params[f["id"]]]
        return {**ticket, "details": shown}

    def _run_write(self, payload: dict) -> dict:
        row = self.get(payload["connection"])
        operation = self._operation(manifest(row["connector"]), payload["operation"])
        reply = self.call(row, operation, payload["params"])
        url = self._cell(reply, operation.get("result_url", ""), row["config"]) if operation.get("result_url") else ""
        return {"message": f"{operation['label']}: done", "url": url if url.startswith("https://") else ""}
