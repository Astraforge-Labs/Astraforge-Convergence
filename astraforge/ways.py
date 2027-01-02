# SPDX-License-Identifier: AGPL-3.0-only
"""Which ways to sign in count, and that nobody is left outside by mistake.

A company can turn passwords off for everyone. One or two emergency administrators keep theirs, for the day when the
identity provider does not answer. No change here may leave the organization without an administrator who can get in.
"""

from __future__ import annotations

import json
import time

from . import access
from .db import Database
from .errors import AppError, Conflict
from .history import log
from .people import People

RULE, MOST = "signin_only_company", 2
ONLY = "Your organization uses only the company sign-in. Choose your company on the sign-in page."


class Ways:
    def __init__(self, db: Database, people: People):
        self.db, self.people, people.ways = db, people, self

    def rule(self) -> dict:
        return {"on": False, "emergency": [], **json.loads(self.db.setting(RULE, "{}"))}

    def password_counts(self, person: str) -> bool:
        rule = self.rule()
        return not rule["on"] or person in rule["emergency"]

    def everyone(self) -> list[dict]:
        """Each active person, with a password or not, the providers that they have connected, and whether they can repair a sign-in."""
        with access.acting_as(access.SYSTEM):
            found = {
                r["id"]: {**r, "password": bool(r["password"]), "administrator": False, "providers": set()}
                for r in self.db.rows(
                    "SELECT p.id,p.name,(SELECT count(*) FROM credentials c WHERE c.person_id=p.id) AS password FROM people p WHERE p.status='active' ORDER BY lower(p.name)"
                )
            }
            for r in self.db.rows(
                "SELECT i.person_id,i.provider_id FROM identities i JOIN identity_providers p ON p.id=i.provider_id WHERE p.enabled=1"
            ):
                if r["person_id"] in found:
                    found[r["person_id"]]["providers"].add(r["provider_id"])
            for r in self.db.rows(
                "SELECT m.person_id,r.permissions FROM memberships m JOIN roles r ON r.id=m.role_id WHERE m.team_id=? AND (m.ends IS NULL OR m.ends>?)",
                access.EVERYWHERE,
                time.time(),
            ):
                if r["person_id"] in found and "org.signin" in json.loads(r["permissions"]):
                    found[r["person_id"]]["administrator"] = True
        return list(found.values())

    @staticmethod
    def gets_in(person: dict, rule: dict, without: str = "") -> bool:
        counts = not rule["on"] or person["id"] in rule["emergency"]
        return bool(person["password"] and counts or person["providers"] - {without})

    def shut_out(self, people: list[dict], without: str = "", rule: dict | None = None) -> list[dict]:
        """Who of these gets in today, and would not after this change."""
        now = self.rule()
        return [
            {"id": p["id"], "name": p["name"]}
            for p in people
            if self.gets_in(p, now) and not self.gets_in(p, rule or now, without)
        ]

    def may_go(self, provider: str) -> None:
        """Before a provider is turned off or removed."""
        rule, people = self.rule(), self.everyone()
        with access.acting_as(access.SYSTEM):
            enabled = {r["id"] for r in self.db.rows("SELECT id FROM identity_providers WHERE enabled=1")}
        if provider not in enabled:
            return
        if rule["on"] and enabled == {provider}:
            raise Conflict(
                "Only the company sign-in counts, and this is the last one that is enabled. Allow passwords again first."
            )
        if not any(p["administrator"] and self.gets_in(p, rule, provider) for p in people):
            raise Conflict("No administrator could sign in any more. Connect one of them in another way first.")

    def keep(self, person: str, role: str = "") -> None:
        """Before somebody is disabled or loses a role everywhere. The last emergency administrator stays."""
        rule = self.rule()
        if not rule["on"] or person not in rule["emergency"]:
            return
        if role:
            row = self.db.one("SELECT permissions FROM roles WHERE id=?", role)
            if not row or "org.signin" not in json.loads(row["permissions"]):
                return
        left = {p["id"] for p in self.everyone() if p["administrator"] and p["password"]} & set(rule["emergency"])
        if left <= {person}:
            raise Conflict(
                "This is the last emergency administrator. Choose another one under Settings, Single sign-on first."
            )

    def only_company(self, on: bool, emergency: list) -> None:
        emergency = list(dict.fromkeys(str(e) for e in emergency or ()))
        if on:
            if not 1 <= len(emergency) <= MOST:
                raise AppError("Choose one or two emergency administrators. They keep their password.")
            able = {p["id"] for p in self.everyone() if p["administrator"] and p["password"]}
            if not set(emergency) <= able:
                raise AppError("An emergency administrator has to be an administrator with a password.")
            with access.acting_as(access.SYSTEM):
                if not self.db.one("SELECT 1 AS ok FROM identity_providers WHERE enabled=1 LIMIT 1"):
                    raise Conflict("Enable a company sign-in first.")
        else:
            emergency = self.rule()["emergency"]
        self._save({"on": on, "emergency": emergency})
        with self.db.write() as db:
            log(db, "signin.only", "Only the company sign-in" if on else "Passwords count again", "on" if on else "off")
        if on:
            with access.acting_as(access.SYSTEM), self.db.write() as db:
                for r in db.execute("SELECT DISTINCT person_id FROM sessions WHERE provider_id IS NULL").fetchall():
                    if r["person_id"] not in emergency:
                        db.execute("DELETE FROM sessions WHERE provider_id IS NULL AND person_id=?", (r["person_id"],))

    def rescued(self, person: str) -> None:
        """Whoever runs the server has made a way in for this person, so their password has to count."""
        rule = self.rule()
        if rule["on"] and person not in rule["emergency"]:
            self._save({**rule, "emergency": [person, *rule["emergency"]][:MOST]})

    def _save(self, rule: dict) -> None:
        self.db.set_setting(RULE, json.dumps(rule))
