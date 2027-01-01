# SPDX-License-Identifier: AGPL-3.0-only
"""Signing in to other services with OAuth: authorization code with PKCE, refresh of tokens, and GitHub Apps.

A connection that a person signed in to works only while that person may still use connections in this team.
A GitHub App belongs to the team and not to a person.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from urllib.parse import urlencode

from . import access, net
from .db import new_id
from .errors import AppError, NotFound, ServiceError
from .history import log

TRY = 900
SERVICES = {
    "jira": {
        "name": "Jira Cloud",
        "authorize": "https://auth.atlassian.com/authorize",
        "token": "https://auth.atlassian.com/oauth/token",
        "json": True,
        "ask": {
            "audience": "api.atlassian.com",
            "scope": "read:jira-work write:jira-work read:jira-user offline_access",
            "prompt": "consent",
        },
        "help": "In the Atlassian developer console, create an OAuth 2.0 integration, add the Jira API with the scopes read:jira-work, write:jira-work and read:jira-user, and enter the callback address below.",
    },
    "slack": {
        "name": "Slack",
        "authorize": "https://slack.com/oauth/v2/authorize",
        "token": "https://slack.com/api/oauth.v2.access",
        "json": False,
        "ask": {"scope": "channels:read,chat:write"},
        "help": "At api.slack.com/apps, create an app, turn on token rotation and PKCE, and enter the callback address below. Slack needs an https:// address.",
    },
}


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class Grants:
    def __init__(self, db, vault, connectors, people, url: str):
        self.db, self.vault, self.connectors, self.people, self.url = db, vault, connectors, people, url
        connectors.grants = self

    def callback(self, port: int | None = None) -> str:
        return (self.url or f"http://127.0.0.1:{port}") + "/auth/connect"

    def services(self, port: int | None = None) -> dict:
        return {
            "callback": self.callback(port),
            "services": [{"id": k, "name": s["name"], "help": s["help"]} for k, s in SERVICES.items()],
            "github_app": self.db.shared,
        }

    # -- authorization code with PKCE ----------------------------------------------------
    def start(self, data: dict, port: int | None = None) -> dict:
        service = SERVICES.get(data.get("service"))
        client, secret = (
            str(data.get("client_id") or "").strip()[:300],
            str(data.get("client_secret") or "").strip()[:500],
        )
        if not service or not client:
            raise AppError("Choose a service and enter the client ID.")
        team = self.connectors.place(data)
        if data.get("connection") and self.connectors.owned(data["connection"])["team_id"] != team:
            raise NotFound("That connection no longer exists.")
        return {
            "url": self.begin(
                service,
                {
                    "client_id": client,
                    "client_secret": secret,
                    "service": data["service"],
                    "name": str(data.get("name") or service["name"])[:80],
                    "team": team,
                    "again": str(data.get("connection") or ""),
                    "personal": bool(data.get("personal")),
                },
                port,
            )
        }

    def begin(self, service: dict, kept: dict, port: int | None = None, page: str = "connections") -> str:
        """The address where the person signs in. `page` is the page of ours that goes on afterwards. The state works once, for this person and this page."""
        state, verifier = f"{page}~{secrets.token_urlsafe(32)}", secrets.token_urlsafe(48)
        ref = self.vault.put({**kept, "verifier": verifier, "page": page})
        with self.db.write() as db:
            old = [
                r["secret_ref"]
                for r in db.execute(
                    "DELETE FROM grant_attempts WHERE person_id=? AND expires<? RETURNING secret_ref",
                    (access.current().id, time.time()),
                ).fetchall()
            ]
            db.execute(
                "INSERT INTO grant_attempts VALUES(?,?,?,?)",
                (_digest(state), access.current().id, ref, time.time() + TRY),
            )
        for r in old:
            self.vault.drop(r)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return (
            service["authorize"]
            + "?"
            + urlencode(
                {
                    **service["ask"],
                    "client_id": kept["client_id"],
                    "redirect_uri": self.callback(port),
                    "response_type": "code",
                    "state": state,
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                }
            )
        )

    def taken(self, query: dict, page: str = "connections") -> dict:
        """What was kept when this person started. Everything else gets the same answer."""
        with self.db.write() as db:
            row = db.execute(
                "DELETE FROM grant_attempts WHERE state_hash=? AND person_id=? RETURNING secret_ref,expires",
                (_digest(str(query.get("state") or "")), access.current().id),
            ).fetchone()
        given = self.vault.get(row["secret_ref"]) if row else {}
        if row:
            self.vault.drop(row["secret_ref"])
        if not given or row["expires"] < time.time() or given.get("page", "connections") != page:
            raise AppError("This sign-in has expired. Start it again in AstraForge.")
        if query.get("error") or not query.get("code"):
            raise AppError("The other service did not allow the connection.")
        return given

    def exchange(self, service: dict, given: dict, code: str, port: int | None = None) -> dict:
        return self._ask(
            service,
            {
                "grant_type": "authorization_code",
                "client_id": given["client_id"],
                "client_secret": given["client_secret"],
                "code": code,
                "redirect_uri": self.callback(port),
                "code_verifier": given["verifier"],
            },
        )

    def refresh(self, service: dict, client: str, kept: dict) -> dict:
        fresh = self._ask(
            service,
            {
                "grant_type": "refresh_token",
                "client_id": client,
                "client_secret": kept.get("client_secret", ""),
                "refresh_token": kept["refresh"],
            },
        )
        return {**kept, **fresh, "refresh": fresh["refresh"] or kept["refresh"]}

    def finish(self, query: dict, port: int | None = None) -> str:
        """The person has to be the one who started. The state works once."""
        person, given = access.current(), self.taken(query)
        access.require("connection.own" if given.get("personal") else "connection.manage", given["team"])
        service = SERVICES[given["service"]]
        tokens = self.exchange(service, given, query["code"], port)
        kept, config = (
            {**tokens, "client_secret": given["client_secret"]},
            {
                "service": given["service"],
                "client_id": given["client_id"],
                "signed_by": person.id,
                "signed_name": person.name,
            },
        )
        if given["service"] == "jira":
            sites = net.request_json(
                "https://api.atlassian.com/oauth/token/accessible-resources",
                headers={"Authorization": "Bearer " + tokens["access"]},
            )
            if not sites:
                raise AppError("This account has no Jira site.")
            config |= {
                "cloud": sites[0]["id"],
                "site": sites[0]["url"].removeprefix("https://").split(".")[0],
                "site_url": sites[0]["url"],
            }
        if given["again"]:
            old = self.connectors.owned(given["again"])
            if old["connector"] != given["service"]:
                raise NotFound("That connection no longer exists.")
            self.vault.put(kept, old["secret_ref"])
            with self.db.write() as db:
                db.execute(
                    "UPDATE connections SET config=?,status='working',checked=?,keyed=? WHERE id=?",
                    (json.dumps(config), time.time(), time.time(), old["id"]),
                )
                log(db, "connection.signed_in", old["name"], team=old["team_id"], item=old["id"])
            return old["id"]
        return self._store(given["service"], given["name"], config, kept, given["team"], given.get("personal"))

    def _store(self, connector: str, name: str, config: dict, secret: dict, team: str, personal: bool = False) -> str:
        ref, connection = self.vault.put(secret), new_id()
        with self.db.write() as db:
            db.execute(
                "INSERT INTO connections(id,connector,name,config,secret_ref,created,team_id,status,checked,owner_id,owner,keyed,personal,read_only) VALUES(?,?,?,?,?,?,?,'working',?,?,?,?,?,?)",
                (
                    connection,
                    connector,
                    name,
                    json.dumps(config),
                    ref,
                    time.time(),
                    team,
                    time.time(),
                    access.current().id,
                    access.current().name,
                    time.time(),
                    int(bool(personal)),
                    int(self.db.shared and not personal),
                ),
            )
            log(
                db,
                "connection.added",
                name,
                team=team,
                item=connection,
                after={"service": connector, "only for": access.current().name if personal else "the team"},
            )
        return connection

    @staticmethod
    def _ask(service: dict, form: dict) -> dict:
        form = {k: v for k, v in form.items() if v}
        reply = net.request_json(service["token"], **({"data": form} if service["json"] else {"form": urlencode(form)}))
        reply = (
            reply.get("authed_user") or reply if service.get("person") else reply
        )  # Slack gives the token of a person inside
        if reply.get("ok") is False or not reply.get("access_token"):
            raise ServiceError("The other service did not accept the sign-in. Connect again.", 400)
        return {
            "access": reply["access_token"],
            "refresh": reply.get("refresh_token") or "",
            "expires": time.time() + int(reply["expires_in"]) if reply.get("expires_in") else None,
        }

    # -- using a connection ----------------------------------------------------------------
    def token(self, row: dict) -> str:
        """The current token. When it runs out, one request renews it and the others wait for that one."""
        config = row["config"]
        if config.get("signed_by") and config["signed_by"] != access.LOCAL_PERSON.id:
            person = self.people.actor(config["signed_by"])
            if not person or not person.can("connection.use", row["team_id"]):
                raise AppError(
                    f"{config.get('signed_name') or 'The person'} signed in to this connection and no longer has access. Sign in again with another account."
                )
        kept = self.vault.get(row["secret_ref"])
        if kept.get("app_key"):
            return self._app_token(row, kept)
        if not kept.get("expires") or kept["expires"] > time.time() + 60:
            return kept.get("access", "")
        with self.connectors.lock:
            if not self.db.shared:
                return self._renew(row)
            with self.db.write() as db:
                self.db.lock(db, "connections", row["id"])  # also between several servers
                return self._renew(row)

    def _renew(self, row: dict) -> str:
        kept = self.vault.get(row["secret_ref"])
        if kept["expires"] > time.time() + 60:
            return kept["access"]  # someone else was faster
        if not kept.get("refresh"):
            raise AppError("The sign-in for this connection has ended. Sign in again.")
        fresh = self.refresh(SERVICES[row["config"]["service"]], row["config"]["client_id"], kept)
        self.vault.put(fresh, row["secret_ref"])
        return fresh["access"]

    # -- GitHub Apps ------------------------------------------------------------------------
    def github_app(self, data: dict) -> dict:
        """The person makes the app on GitHub with a prepared form, and brings back its number and private key."""
        if not self.db.shared:
            raise AppError("GitHub Apps need the server edition. Use an access token here.")
        number, key = str(data.get("app_id") or "").strip(), str(data.get("key") or "").strip()
        if not number.isdigit() or "PRIVATE KEY" not in key or len(key) > 10000:
            raise AppError("Enter the App ID and the whole private key file.")
        team = access.team_for_new("connection.manage", data.get("team"))
        found = net.request_json(
            "https://api.github.com/app/installations", headers=self._github(self._signed(number, key))
        )
        wanted = str(data.get("account") or "").lower()
        match = [i for i in found if not wanted or i["account"]["login"].lower() == wanted]
        if len(match) != 1:
            raise AppError(
                "Install the app in your GitHub organization first."
                if not found
                else "Enter the GitHub account where the app is installed: "
                + ", ".join(i["account"]["login"] for i in found[:10])
            )
        name = str(data.get("name") or f"GitHub App for {match[0]['account']['login']}")[:80]
        return {
            "id": self._store(
                "github",
                name,
                {"app": number, "installation": match[0]["id"], "account": match[0]["account"]["login"]},
                {"app_key": key},
                team,
            )
        }

    @staticmethod
    def _signed(number: str, key: str) -> str:
        import jwt

        try:
            return jwt.encode(
                {"iat": int(time.time()) - 60, "exp": int(time.time()) + 540, "iss": number}, key, algorithm="RS256"
            )
        except (ValueError, TypeError, jwt.PyJWTError):
            raise AppError("That private key could not be read.") from None

    @staticmethod
    def _github(token: str) -> dict:
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _app_token(self, row: dict, kept: dict) -> str:
        with self.connectors.lock:
            token, expires = self.connectors.tokens.get(row["id"], ("", 0.0))
            if expires < time.time() + 60:
                reply = net.request_json(
                    f"https://api.github.com/app/installations/{int(row['config']['installation'])}/access_tokens",
                    data={},
                    headers=self._github(self._signed(row["config"]["app"], kept["app_key"])),
                )
                token = reply["token"]
                self.connectors.tokens[row["id"]] = (token, time.time() + 3300)
            return token
