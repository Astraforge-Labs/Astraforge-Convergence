# SPDX-License-Identifier: AGPL-3.0-only
"""Access for other tools: personal tokens, service accounts with OAuth client credentials, and device sign-in.

A token can only do what its owner can do right now, limited to the permissions chosen for it. Only hashes are stored.
"""

from __future__ import annotations

import hmac
import json
import re
import secrets
import time

from . import access
from .accounts import Refused, TooMany, digest
from .db import Database, new_id
from .errors import AppError, Conflict, NotFound
from .history import log
from .people import People

PREFIX, LONGEST, APP_LIFE, DEVICE_LIFE, DEVICE_TRY, WAIT = "afp_", 366, 3600, 30 * 86400, 900, 5
WARN = 14 * 86400  # before a service account ends
NEVER = (
    access.ORGANIZATION | access.DECIDES
)  # managing people and settings, and every decision, needs someone who signed in
LETTERS = "BCDFGHJKLMNPQRSTVWXZ"  # no vowels, so that a code never spells a word


class Tokens:
    def __init__(self, db: Database, people: People, url: str = ""):
        self.db, self.people, self.url = db, people, url
        self.notices = None  # set by the app

    # -- personal tokens --------------------------------------------------------
    @staticmethod
    def _scopes(given) -> list[str]:
        scopes = sorted(set(given)) if isinstance(given, list) else []
        if not scopes or not set(scopes) <= access.PERMISSIONS.keys() - NEVER:
            raise AppError(
                "Choose at least one permission. A token cannot manage people or settings, and it cannot decide or approve."
            )
        return sorted({*scopes, "app.use"})

    def list(self) -> list[dict]:
        rows = self.db.rows(
            "SELECT id,name,kind,scopes,expires,used,created FROM api_tokens WHERE person_id=? AND kind<>'app' AND expires>? ORDER BY created DESC",
            access.current().id,
            time.time(),
        )
        return [{**r, "scopes": json.loads(r["scopes"])} for r in rows]

    def create(self, name, scopes, days) -> dict:
        name = " ".join(str(name or "").split())[:80]
        try:
            days = int(days)
        except (TypeError, ValueError):
            days = 0
        if not name or not 1 <= days <= LONGEST:
            raise AppError(f"Enter a name and an end between 1 and {LONGEST} days from now.")
        return {"token": self._make(access.current().id, name, "personal", self._scopes(scopes), days * 86400)}

    def _make(self, person: str, name: str, kind: str, scopes: list[str], life: float) -> str:
        token = PREFIX + secrets.token_urlsafe(36)
        with self.db.write() as db:
            item = new_id()
            db.execute(
                "INSERT INTO api_tokens(id,person_id,name,kind,token_hash,scopes,expires,created) VALUES(?,?,?,?,?,?,?,?)",
                (item, person, name, kind, digest(token), json.dumps(scopes), time.time() + life, time.time()),
            )
            if kind != "app":
                log(db, "token.created", name, item=item, after={"scopes": scopes, "days": round(life / 86400, 1)})
        return token

    def revoke(self, token: str) -> None:
        with self.db.write() as db:
            row = db.execute(
                "DELETE FROM api_tokens WHERE id=? AND person_id=? RETURNING name", (token, access.current().id)
            ).fetchone()
            if not row:
                raise NotFound("That token does not exist any more.")
            log(db, "token.revoked", row["name"], item=token)

    def who(self, header: str) -> access.Actor | None:
        """The owner of a token, with the rights that both the owner and the token have."""
        kind, _, token = header.partition(" ")
        if kind.lower() != "bearer" or not token.startswith(PREFIX):
            return None
        with access.acting_as(access.SYSTEM):
            row = self.db.one(
                "SELECT id,person_id,scopes,used FROM api_tokens WHERE token_hash=? AND expires>?",
                digest(token),
                time.time(),
            )
            if not row:
                return None
            if (row["used"] or 0) < time.time() - 60:
                with self.db.write() as db:
                    db.execute("UPDATE api_tokens SET used=? WHERE id=?", (time.time(), row["id"]))
        owner, scopes = self.people.actor(row["person_id"]), frozenset(json.loads(row["scopes"])) - NEVER
        return owner and access.Actor(
            owner.id, owner.name, {team: rights & scopes for team, rights in owner.rights.items() if rights & scopes}
        )

    # -- service accounts ------------------------------------------------------------
    def clients(self) -> list[dict]:
        rows = self.db.rows(
            "SELECT c.id,c.name,c.person_id AS person,c.scopes,c.created,c.owner,c.ends,p.status FROM api_clients c JOIN people p ON p.id=c.person_id ORDER BY lower(c.name)"
        )
        return [{**r, "scopes": json.loads(r["scopes"])} for r in rows]

    def add_client(self, name, scopes, days=LONGEST) -> dict:
        """Makes a person of its own for the tool. It gets roles in teams like anyone else. Whoever makes it owns it."""
        try:
            days = int(days or LONGEST)
        except (TypeError, ValueError):
            days = 0
        if not 1 <= days <= LONGEST:
            raise AppError(f"A service account ends between 1 and {LONGEST} days from now.")
        scopes, secret, client = self._scopes(scopes), secrets.token_urlsafe(40), new_id()
        person = self.people.add_person(name, "service@invalid.example", "client:" + client)
        with self.db.write() as db:
            me = access.current()
            db.execute(
                "INSERT INTO api_clients(id,name,person_id,secret_hash,scopes,created,owner_id,owner,ends) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    client,
                    " ".join(str(name).split())[:80],
                    person,
                    digest(secret),
                    json.dumps(scopes),
                    time.time(),
                    me.id,
                    me.name,
                    time.time() + days * 86400,
                ),
            )
        return {"client_id": client, "client_secret": secret, "person": person}

    def renew_client(self, client: str, days=LONGEST) -> dict:
        """A new secret and a new end. The one before stops working at once."""
        try:
            days = int(days or LONGEST)
        except (TypeError, ValueError):
            days = 0
        if not 1 <= days <= LONGEST:
            raise AppError(f"A service account ends between 1 and {LONGEST} days from now.")
        secret, me = secrets.token_urlsafe(40), access.current()
        with self.db.write() as db:
            row = db.execute(
                "UPDATE api_clients SET secret_hash=?,ends=?,owner_id=?,owner=? WHERE id=? RETURNING name,person_id",
                (digest(secret), time.time() + days * 86400, me.id, me.name, client),
            ).fetchone()
            if not row:
                raise NotFound("That service account does not exist any more.")
            log(db, "client.renewed", row["name"], item=client, after={"days": days, "owner": me.name})
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("DELETE FROM api_tokens WHERE person_id=? AND kind='app'", (row["person_id"],))
        return {"client_id": client, "client_secret": secret}

    def remove_client(self, client: str) -> None:
        row = self.db.one("SELECT person_id FROM api_clients WHERE id=?", client)
        if not row:
            raise NotFound("That service account does not exist any more.")
        self.people.set_status(row["person_id"], "disabled")
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("DELETE FROM api_tokens WHERE person_id=?", (row["person_id"],))
            db.execute("DELETE FROM api_clients WHERE id=?", (client,))

    # -- device sign-in (RFC 8628) -------------------------------------------------------
    def begin_device(self, name: str, scope: str) -> dict:
        scopes = self._scopes([s for s in scope.split() if s] or sorted(access.PERMISSIONS.keys() - NEVER))
        code, short = secrets.token_urlsafe(40), "".join(secrets.choice(LETTERS) for _ in range(8))
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("DELETE FROM device_codes WHERE expires<?", (time.time(),))
            if db.execute("SELECT count(*) FROM device_codes").fetchone()[0] > 5000:
                raise TooMany("Too many devices are waiting. Try again in a few minutes.")
            db.execute(
                "INSERT INTO device_codes(code_hash,short_hash,name,scopes,expires) VALUES(?,?,?,?,?)",
                (
                    digest(code),
                    digest(short),
                    " ".join(name.split())[:80] or "A device",
                    json.dumps(scopes),
                    time.time() + DEVICE_TRY,
                ),
            )
        return {
            "device_code": code,
            "user_code": f"{short[:4]}-{short[4:]}",
            "verification_uri": self.url + "/#settings/device",
            "expires_in": DEVICE_TRY,
            "interval": WAIT,
        }

    @staticmethod
    def _short(code) -> str:
        return digest(re.sub(r"[^A-Z]", "", str(code or "").upper()))

    def look_device(self, code) -> dict:
        """What someone is about to allow. Guessing is limited for each person."""
        person = access.current().id
        who = digest("device-" + person)
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            tries = db.execute(
                "SELECT count(*) FROM attempts WHERE login=? AND time>?", (who, time.time() - 900)
            ).fetchone()[0]
            if tries >= 10:
                raise TooMany("Too many attempts. Wait 15 minutes and try again.")
            row = db.execute(
                "SELECT name,scopes FROM device_codes WHERE short_hash=? AND person_id IS NULL AND expires>?",
                (self._short(code), time.time()),
            ).fetchone()
            if not row:
                db.execute("INSERT INTO attempts VALUES(?,?,?)", (who, "device", time.time()))
        if not row:
            raise NotFound("That code is not right or has expired. Start again on the device.")
        return {"name": row["name"], "scopes": json.loads(row["scopes"])}

    def allow_device(self, code) -> None:
        found, person = self.look_device(code), access.current().id
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            if not db.execute(
                "UPDATE device_codes SET person_id=? WHERE short_hash=? AND person_id IS NULL AND expires>?",
                (person, self._short(code), time.time()),
            ).rowcount:
                raise Conflict("This code was used in the meantime.")
        with self.db.write() as db:
            log(db, "device.allowed", found["name"], after={"scopes": found["scopes"]})

    # -- the token address -------------------------------------------------------------------
    def grant(self, form: dict, basic: tuple[str, str] | None) -> tuple[int, dict]:
        kind = form.get("grant_type", "")
        if kind == "client_credentials":
            client, secret = basic or (form.get("client_id", ""), form.get("client_secret", ""))
            with access.acting_as(access.SYSTEM):
                row = self.db.one("SELECT * FROM api_clients WHERE id=?", client)
                if not hmac.compare_digest(row["secret_hash"] if row else "", digest(secret)):
                    return 401, {"error": "invalid_client"}
                if row["ends"] and row["ends"] < time.time():
                    return 401, {
                        "error": "invalid_client",
                        "error_description": "This service account has ended. Its owner can renew it.",
                    }
                token = self._make(row["person_id"], row["name"], "app", json.loads(row["scopes"]), APP_LIFE)
            return 200, {"access_token": token, "token_type": "Bearer", "expires_in": APP_LIFE}
        if kind == "urn:ietf:params:oauth:grant-type:device_code":
            with access.acting_as(access.SYSTEM), self.db.write() as db:
                row = db.execute(
                    "SELECT * FROM device_codes WHERE code_hash=?", (digest(form.get("device_code", "")),)
                ).fetchone()
                if not row or row["expires"] < time.time():
                    return 400, {"error": "expired_token"}
                early = (row["asked"] or 0) > time.time() - WAIT + 1
                db.execute("UPDATE device_codes SET asked=? WHERE code_hash=?", (time.time(), row["code_hash"]))
                if not row["person_id"]:
                    return 400, {"error": "slow_down" if early else "authorization_pending"}
                if not db.execute("DELETE FROM device_codes WHERE code_hash=?", (row["code_hash"],)).rowcount:
                    return 400, {"error": "expired_token"}
            person = self.people.actor(row["person_id"])
            if not person:
                return 400, {"error": "access_denied"}
            with access.acting_as(person):
                token = self._make(person.id, row["name"], "device", json.loads(row["scopes"]), DEVICE_LIFE)
            return 200, {"access_token": token, "token_type": "Bearer", "expires_in": DEVICE_LIFE}
        return 400, {"error": "unsupported_grant_type"}

    def clean(self) -> None:
        with self.db.write() as db:
            db.execute("DELETE FROM api_tokens WHERE expires<?", (time.time(),))
            db.execute("DELETE FROM device_codes WHERE expires<?", (time.time(),))
        if self.notices:
            for r in self.db.rows(
                "SELECT id,name,owner_id,ends FROM api_clients WHERE ends IS NOT NULL AND ends<?", time.time() + WARN
            ):
                with self.db.write() as db:
                    self.notices.say(
                        db,
                        access.EVERYWHERE,
                        {r["owner_id"]},
                        "ready",
                        f"The service account {r['name']} {'has ended' if r['ends'] < time.time() else 'ends soon'}. Renew it, or remove it",
                        "teams/signin",
                        once=f"client:{r['id']}:{int(r['ends'])}:{int(r['ends'] < time.time())}",
                        right="org.signin",
                    )


def session_only() -> None:
    """For requests that a token must never make, such as creating more tokens."""
    if access.through_token():
        raise Refused("Sign in to AstraForge for this. A token cannot do it.")
