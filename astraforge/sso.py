# SPDX-License-Identifier: AGPL-3.0-only
"""Company sign-in with OpenID Connect, for example Entra ID, Okta, Ping or Keycloak.

Authorization code flow with PKCE, state and nonce. A person is recognized by issuer and subject, never by email
address, because an address can move to someone else. Someone who has an account already connects it themselves, signed in
and with their password. Roles come only from mappings that an administrator made, and from what was given by hand.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from typing import NamedTuple
from urllib.parse import urlencode, urlsplit

import jwt

from . import access, net
from .accounts import Accounts, Refused, digest
from .db import Database, new_id
from .errors import AppError, Conflict, NotFound, ServiceError
from .history import log
from .people import MEMBER, STARTED, People
from .vault import Vault

ALGORITHMS = (
    "RS256",
    "RS384",
    "RS512",
    "PS256",
    "PS384",
    "PS512",
    "ES256",
    "ES384",
    "EdDSA",
)  # only signatures that need the provider's private key
TRY, LEEWAY, KEYS_FOR = 600, 60, 3600
NO_ACCESS = "You signed in, but nobody has given you access to AstraForge yet. Ask your administrator."
NOT_CONNECTED = (
    NO_ACCESS
    + " You have an account with a password here? Sign in with it, and connect your company sign-in in Settings, Account."
)
THERE_ALREADY = (
    "There is an account with your address here already. Sign in the way you did before, then open Settings, Account, and connect your company sign-in. "
    "After that, this button opens the same account."
)
STOPPED = "The sign-in could not be completed. Start again."
ENTRA = "https://login.microsoftonline.com/"
KINDS = {  # what each kind sends: the claim with groups or roles, and the one that provisioning knows a person by
    "entra": ("roles", "oid"),
    "okta": ("groups", "sub"),
    "other": ("groups", "sub"),
}


# who gets an account at the first sign-in. The number is what the table holds, and 1 was the only other choice at first
ADDS = {"nobody": 0, "mapped": 1, "everyone": 2}


class Tested(NamedTuple):
    """What came back from a test. Nobody was signed in."""

    lines: list[str]


def issuer_of(kind: str, place: str) -> str:
    """The address of the provider, from what an administrator knows: the tenant ID of Entra, or the address of Okta."""
    place = str(place or "").strip()
    if kind == "entra" and not place.startswith("https://"):
        if not re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", place):
            raise AppError("Enter the tenant ID. In Entra ID it stands under Overview, and looks like 1b4e28ba-2fa1-…")
        return f"{ENTRA}{place.lower()}/v2.0"
    if kind == "okta":
        place = re.sub(r"-admin(\.okta(?:preview|-emea)?\.com)", r"\1", place).rstrip("/")
        place = place if "://" in place or not place else "https://" + place
    parts = urlsplit(place)
    if parts.scheme != "https" or not parts.hostname or parts.query or parts.fragment or parts.username:
        raise AppError("Enter the address of the provider, starting with https://.")
    return place


def place_of(kind: str, issuer: str) -> str:
    """The same the other way round, for the form."""
    if kind == "entra" and issuer.startswith(ENTRA):
        return issuer[len(ENTRA) :].split("/")[0]
    return issuer.removeprefix("https://") if kind == "okta" else issuer


class Directory:
    """Turns groups and app roles of an identity provider into roles in teams. Used by sign-in and by provisioning."""

    def __init__(self, db: Database, people: People):
        self.db, self.people = db, people

    def mappings(self, provider: str) -> list[dict]:
        return self.db.rows(
            "SELECT value,team_id AS team,role_id AS role FROM role_mappings WHERE provider_id=? ORDER BY value,team_id,role_id",
            provider,
        )

    def save(self, db, provider: str, mappings: list) -> None:
        wanted = set()
        for m in mappings[:2000]:
            value, team, role = str(m.get("value") or "").strip()[:300], m.get("team"), m.get("role")
            if (
                not value
                or not db.execute("SELECT 1 FROM roles WHERE id=?", (role,)).fetchone()
                or team != access.EVERYWHERE
                and not db.execute(
                    "SELECT 1 AS ok FROM teams WHERE id=? UNION SELECT 1 FROM divisions WHERE id=?", (team, team)
                ).fetchone()
            ):
                raise AppError("Each mapping needs a group or role name, a team and a role.")
            wanted.add((provider, value, team, role))
        db.execute("DELETE FROM role_mappings WHERE provider_id=?", (provider,))
        db.executemany("INSERT INTO role_mappings VALUES(?,?,?,?)", sorted(wanted))

    def wanted(self, provider: str, values: set[str]) -> set[tuple[str, str]]:
        return {(m["team"], m["role"]) for m in self.mappings(provider) if m["value"] in values}

    def apply(self, person: str, provider: str, values: set[str]) -> None:
        """Gives and takes the roles that come from this provider. Roles given by hand stay."""
        source, wanted = "sso:" + provider, self.wanted(provider, values)
        with self.db.write() as db:
            name = db.execute("SELECT name FROM people WHERE id=?", (person,)).fetchone()["name"]
            roles = dict(db.execute("SELECT id,name FROM roles").fetchall())
            now = {
                (r["team_id"], r["role_id"])
                for r in db.execute(
                    "SELECT team_id,role_id FROM memberships WHERE person_id=? AND source=?", (person, source)
                ).fetchall()
            }
            for team, role in sorted(now - wanted):
                try:
                    self.people.keep_an_admin(db, person, role, team)
                except Conflict:
                    log(db, "membership.kept", f"{roles[role]} for {name}, the last administrator", "kept", item=person)
                    continue
                db.execute(
                    "DELETE FROM memberships WHERE person_id=? AND team_id=? AND role_id=? AND source=?",
                    (person, team, role, source),
                )
                log(
                    db,
                    "membership.removed",
                    f"{roles[role]} from {name}",
                    team="" if self.people._wide(team) else team,
                    item=person,
                    before={"source": "company sign-in"},
                )
            for team, role in sorted(wanted - now):
                if db.execute(
                    "INSERT INTO memberships VALUES(?,?,?,?,NULL,?) ON CONFLICT(person_id,team_id,role_id) DO NOTHING",
                    (person, team, role, source, time.time()),
                ).rowcount:
                    log(
                        db,
                        "membership.given",
                        f"{roles[role]} to {name}",
                        team="" if self.people._wide(team) else team,
                        item=person,
                        after={"role": roles[role], "source": "company sign-in"},
                    )


class SignOn:
    def __init__(self, db: Database, vault: Vault, people: People, accounts: Accounts, url: str = ""):
        self.db, self.vault, self.people, self.accounts, self.url = db, vault, people, accounts, url
        self.directory = Directory(db, people)
        self.lock = threading.Lock()
        self.cache: dict[str, tuple[float, dict, dict]] = {}  # issuer: time, configuration, keys
        self.asked: dict[str, float] = {}

    @property
    def redirect(self) -> str:
        return self.url + "/auth/sso/callback"

    # -- administration -----------------------------------------------------------
    def list(self) -> dict:
        rows = self.db.rows(
            "SELECT id,kind,name,issuer,client_id,claim,match_claim,add_people,enabled,tested FROM identity_providers ORDER BY lower(name)"
        )
        ways = self.accounts.ways
        rule, people = ways.rule(), ways.everyone()
        return {
            "redirect": self.redirect,
            "newcomers": self.people.newcomers(),
            "only": {
                **rule,
                "shut_out": [] if rule["on"] else ways.shut_out(people, rule={"on": True, "emergency": []}),
                "able": [{"id": p["id"], "name": p["name"]} for p in people if p["administrator"] and p["password"]],
            },
            "providers": [
                {
                    **r,
                    "place": place_of(r["kind"], r["issuer"]),
                    "people": sum(r["id"] in p["providers"] for p in people),
                    "shut_out": ways.shut_out(people, r["id"]) if r["enabled"] else [],
                    "add_people": next(name for name, n in ADDS.items() if n == r["add_people"]),
                    "enabled": bool(r["enabled"]),
                    "mappings": self.directory.mappings(r["id"]),
                }
                for r in rows
            ],
        }

    def public(self) -> list[dict]:
        with access.acting_as(access.SYSTEM):
            return self.db.rows("SELECT id,name FROM identity_providers WHERE enabled=1 ORDER BY lower(name)")

    def save(self, data: dict, provider: str | None = None) -> dict:
        """Keeps the settings. A new provider is off, and `switch` turns it on after a test."""
        old = provider and self._row(provider)
        kind = str(data.get("kind") or (old["kind"] if old else "other"))
        if kind not in KINDS:
            raise AppError("Choose Entra ID, Okta or another provider.")
        name, client = (str(data.get(k) or "").strip() for k in ("name", "client_id"))
        claim, match = (
            str(data.get(k) or d).strip() for k, d in zip(("claim", "match_claim"), KINDS[kind], strict=True)
        )
        issuer = issuer_of(kind, data.get("issuer") or data.get("place"))
        if not name or not client:
            raise AppError("Enter a name and the client ID.")
        adds = data.get("add_people", old["add_people"] if old else "everyone")
        adds = ADDS.get(adds, adds)
        if adds not in ADDS.values():
            raise AppError("Choose who gets an account at the first sign-in.")
        if not re.fullmatch(r"[\w:./-]{1,100}", claim) or not re.fullmatch(r"\w{1,60}", match):
            raise AppError("The name of a claim is not valid.")
        self._configuration(issuer, fresh=True)  # a wrong address is noticed now and not at the first sign-in
        secret = str(data.get("secret") or "").strip()
        known = self.vault.get(old["secret_ref"]).get("secret", "") if old and old["secret_ref"] else ""
        ref = self.vault.put({"secret": secret}, old and old["secret_ref"]) if secret else old and old["secret_ref"]
        same = old and (old["issuer"], old["client_id"], known) == (issuer, client, secret or known)
        values = {
            "kind": kind,
            "name": name[:80],
            "issuer": issuer,
            "client_id": client[:200],
            "claim": claim,
            "match_claim": match,
            "add_people": int(adds),
            "tested": old["tested"] if same else None,  # other credentials have to show that they work
        }
        names = {r["id"]: r["name"] for r in self.db.rows("SELECT id,name FROM roles")}
        with self.db.write() as db:
            if old:
                if (
                    old["issuer"] != issuer
                    and db.execute("SELECT 1 FROM identities WHERE provider_id=?", (provider,)).fetchone()
                ):
                    raise Conflict("People already signed in through this issuer. Add the new one as another provider.")
                db.execute(
                    "UPDATE identity_providers SET kind=?,name=?,issuer=?,client_id=?,claim=?,match_claim=?,add_people=?,tested=?,secret_ref=? WHERE id=?",
                    (*values.values(), ref, provider),
                )
            else:
                provider = new_id()
                db.execute(
                    "INSERT INTO identity_providers(id,kind,name,issuer,client_id,claim,match_claim,add_people,tested,secret_ref,created,enabled) VALUES(?,?,?,?,?,?,?,?,?,?,?,0)",
                    (provider, *values.values(), ref, time.time()),
                )
            given = [m for m in data.get("mappings") or [] if isinstance(m, dict)]
            strong = self._strong(db, provider, given)
            self.directory.save(db, provider, [m for m in given if m not in strong])
            log(
                db, "provider.saved", name, item=provider, after={**values, "mappings": len(data.get("mappings") or [])}
            )
        if strong:  # a mapping gives a role to everyone in a group of the directory
            waits = self.people.second.need(
                "signin.mappings",
                access.EVERYWHERE,
                provider,
                f"Groups of {name} get strong roles",
                [f"{m['value']} gives {names[m['role']]}" for m in strong],
                {"mappings": given},
            )
            if waits:
                return {"id": provider, **waits}
            self.map(provider, given)
        return {"id": provider}

    def switch(self, provider: str, on: bool) -> dict:
        """Turns a way to sign in on or off. On needs a test that has passed, and off may leave no administrator outside."""
        row = self._row(provider)
        if on and not row["tested"]:
            raise Conflict("Test the sign-in first. Then it can be enabled.")
        if not on:
            self.accounts.ways.may_go(provider)
        with self.db.write() as db:
            db.execute("UPDATE identity_providers SET enabled=? WHERE id=?", (int(on), provider))
            log(db, "provider.switched", row["name"], "on" if on else "off", item=provider)
        if not on:
            self._end_sessions(provider)
        return {"id": provider, "enabled": on}

    def only_company(self, on: bool, emergency: list | None = None) -> dict:
        """Passwords stop for everyone but one or two administrators, or count again. That protects less, so a second person agrees."""
        ways = self.accounts.ways
        if not on and ways.rule()["on"] and self.people.second:
            waits = self.people.second.need(
                "signin.passwords",
                access.EVERYWHERE,
                "",
                "Passwords count again for everyone",
                ["People can sign in with a password of AstraForge, beside the company sign-in"],
                {},
            )
            if waits:
                return waits
        ways.only_company(on, emergency or [])
        return {"on": on}

    def _strong(self, db, provider: str, mappings: list) -> list:
        rights = {
            r["id"]: json.loads(r["permissions"]) for r in db.execute("SELECT id,permissions FROM roles").fetchall()
        }
        now = {
            (m["value"], m["team_id"], m["role_id"])
            for m in db.execute(
                "SELECT value,team_id,role_id FROM role_mappings WHERE provider_id=?", (provider,)
            ).fetchall()
        }
        return [
            m
            for m in mappings
            if self.people.strong(rights.get(m.get("role"), ()))
            and (str(m.get("value") or "").strip()[:300], m.get("team"), m.get("role")) not in now
        ]

    def map(self, provider: str, mappings: list) -> None:
        name = self._row(provider)["name"]
        with self.db.write() as db:
            self.directory.save(db, provider, mappings)
            log(db, "provider.saved", name, item=provider, after={"mappings": len(mappings)})

    def remove(self, provider: str) -> None:
        row = self._row(provider)
        self.accounts.ways.may_go(provider)
        self._end_sessions(provider)
        source = "sso:" + provider
        with self.db.write() as db:
            db.execute("DELETE FROM memberships WHERE source=?", (source,))
            db.execute("DELETE FROM identity_providers WHERE id=?", (provider,))
            log(db, "provider.removed", row["name"], item=provider)
        self.vault.drop(row["secret_ref"])

    def _row(self, provider: str) -> dict:
        row = self.db.one("SELECT * FROM identity_providers WHERE id=?", provider)
        if not row:
            raise NotFound("That provider does not exist.")
        return row

    def _end_sessions(self, provider: str) -> None:
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("DELETE FROM sessions WHERE provider_id=?", (provider,))

    # -- talking to the provider --------------------------------------------------------
    def _configuration(self, issuer: str, fresh: bool = False) -> dict:
        kept = self.cache.get(issuer)
        if kept and not fresh and kept[0] > time.time() - KEYS_FOR:
            return kept[1]
        found = net.request_json(
            issuer.rstrip("/") + "/.well-known/openid-configuration", timeout=10, allow_private=True
        )
        if not isinstance(found, dict) or found.get("issuer") != issuer:
            raise ServiceError(
                f"This address says that its issuer is {str(found.get('issuer') if isinstance(found, dict) else None)[:200]}. Use exactly that."
            )
        for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            if not str(found.get(name, "")).startswith("https://"):
                raise ServiceError(f"The provider does not give a safe {name}.")
        self.cache[issuer] = (time.time(), found, self._fetch_keys(found["jwks_uri"]))
        return found

    @staticmethod
    def _fetch_keys(address: str) -> dict:
        keys = {}
        for key in net.request_json(address, timeout=10, allow_private=True).get("keys", []):
            if key.get("use", "sig") == "sig" and key.get("kty") in ("RSA", "EC", "OKP"):  # never a shared key
                try:
                    keys[key.get("kid", "")] = jwt.PyJWK(
                        key,
                        algorithm=key.get("alg")
                        or {
                            "RSA": "RS256",
                            "EC": {"P-256": "ES256", "P-384": "ES384"}.get(key.get("crv"), "ES256"),
                            "OKP": "EdDSA",
                        }[key["kty"]],
                    )
                except jwt.PyJWTError:
                    continue
        return keys

    def _key(self, issuer: str, kid: str):
        """Providers change their keys. An unknown one is looked up again, but at most once a minute."""
        self._configuration(issuer)
        moment, configuration, keys = self.cache[issuer]
        if kid not in keys:
            with self.lock:
                if self.asked.get(issuer, 0) < time.time() - 60:
                    self.asked[issuer] = time.time()
                    keys = self._fetch_keys(configuration["jwks_uri"])
                    self.cache[issuer] = (moment, configuration, keys)
        if kid not in keys:
            raise Refused(STOPPED)
        return keys[kid]

    def claims(self, row: dict, token: str, nonce: str) -> dict:
        try:
            head = jwt.get_unverified_header(token)
            if head.get("alg") not in ALGORITHMS or "crit" in head:
                raise Refused(STOPPED)
            found = jwt.decode(
                token,
                self._key(row["issuer"], head.get("kid", "")).key,
                algorithms=[head["alg"]],
                audience=row["client_id"],
                issuer=row["issuer"],
                leeway=LEEWAY,
                options={"require": ["exp", "iat", "iss", "aud", "sub"], "strict_aud": False},
            )
        except (jwt.PyJWTError, TypeError, ValueError):
            raise Refused(STOPPED) from None
        party = found.get("azp")
        if (
            not hmac.compare_digest(str(found.get("nonce", "")).encode(), nonce.encode())
            or party
            and party != row["client_id"]
            or isinstance(found["aud"], list)
            and len(found["aud"]) > 1
            and not party
        ):
            raise Refused(STOPPED)
        return found

    # -- signing in ------------------------------------------------------------------------
    def start(self, provider: str, connect: str = "", invitation: str = "", test: str = "") -> tuple[str, str]:
        """Returns the address of the provider, and a value for a cookie that ties the reply to this browser.

        `connect` is a person who has just proven who they are, and wants to sign in this way too. `invitation` is the secret of one.
        `test` is the administrator who wants to see whether it works, also before it is enabled.
        """
        with access.acting_as(access.SYSTEM):
            row = self._usable(provider, bool(test))
            if not row:
                raise NotFound("That way to sign in does not exist any more.")
            if self.db.one("SELECT count(*) AS n FROM sso_attempts WHERE expires>?", time.time())["n"] > 20000:
                raise ServiceError("Too many people are signing in right now. Try again in a few minutes.")
            configuration = self._configuration(row["issuer"])
            state, nonce, verifier, browser = (secrets.token_urlsafe(32) for _ in range(4))
            with self.db.write() as db:
                db.execute(
                    "INSERT INTO sso_attempts VALUES(?,?,?,?)",
                    (digest(state), row["id"], digest(browser), time.time() + TRY),
                )
            self.vault.put(
                {"nonce": nonce, "verifier": verifier, "connect": connect, "invitation": invitation, "test": test},
                "sso-" + digest(state),
            )
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        address = configuration["authorization_endpoint"]
        return address + ("&" if "?" in address else "?") + urlencode(
            {
                "client_id": row["client_id"],
                "response_type": "code",
                "redirect_uri": self.redirect,
                "scope": "openid profile email",
                "state": state,
                "nonce": nonce,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        ), browser

    def _usable(self, provider: str, test: bool) -> dict | None:
        row = self.db.one("SELECT * FROM identity_providers WHERE id=?", provider)
        return row if row and (row["enabled"] or test) else None

    def finish(self, query: dict, browser: str | None, old_session: str | None) -> str | Tested:
        """The person comes back. The answer is their new session, or what a test has found."""
        state = str(query.get("state") or "")
        with access.acting_as(access.SYSTEM):
            with self.db.write() as db:
                attempt = db.execute(
                    "DELETE FROM sso_attempts WHERE state_hash=? RETURNING provider_id,browser_hash,expires",
                    (digest(state),),
                ).fetchone()
            if (
                not attempt
                or attempt["expires"] < time.time()
                or not browser
                or not hmac.compare_digest(attempt["browser_hash"], digest(browser))
            ):
                raise Refused(STOPPED)
            kept = self.vault.get("sso-" + digest(state))
            self.vault.drop("sso-" + digest(state))
            row = self._usable(attempt["provider_id"], bool(kept.get("test")))
            if not row or "iss" in query and query["iss"] != row["issuer"]:
                raise Refused(STOPPED)
            if query.get("error") or not query.get("code"):
                code = re.search(r"AADSTS\d{4,8}", str(query.get("error_description") or ""))
                raise Refused(
                    "The sign-in was cancelled or refused by your company's sign-in page."
                    + (f" Entra ID calls the reason {code[0]}." if code else "")
                )
            found = self.claims(row, self._exchange(row, str(query["code"]), kept["verifier"]), kept["nonce"])
            values = self._values(row, found)
            if kept.get("test"):
                return self._passed(row, found, values, kept["test"])
            if kept.get("connect") or kept.get("invitation"):
                person = self._connect(row, found, kept.get("connect"), kept.get("invitation"))
            else:
                person, first = self._person(row, found, values)
            if not self.db.one(
                "SELECT 1 AS ok FROM scim_groups g JOIN scim_clients c ON c.id=g.client_id WHERE c.provider_id=? LIMIT 1",
                row["id"],
            ):  # otherwise the pushed groups decide
                self.directory.apply(person, row["id"], values)
            if not (kept.get("connect") or kept.get("invitation")):  # there, somebody has chosen the role
                self._welcome(row, person, first)
        who = self.people.actor(person)
        if not who or not (who.rights or who.guest):
            raise Refused(NO_ACCESS)
        self.accounts.end(old_session)
        self.accounts.note(person, "account.signed_in", f"through {row['name']}")
        return self.accounts.session(person, row["id"])

    def _passed(self, row: dict, claims: dict, values: set[str], tester: str) -> Tested:
        """Everything that a real sign-in checks was right. Says who came back and what they would get, and changes nobody."""
        with self.db.write() as db:
            # not when somebody has changed the credentials in the meantime
            db.execute(
                "UPDATE identity_providers SET tested=? WHERE id=? AND client_id=? AND issuer=?",
                (time.time(), row["id"], row["client_id"], row["issuer"]),
            )
        self.accounts.note(tester, "provider.tested", row["name"])
        known = self.db.one(
            "SELECT p.name FROM identities i JOIN people p ON p.id=i.person_id WHERE i.provider_id=? AND i.subject=?",
            row["id"],
            claims["sub"],
        )
        who = claims.get("name") or claims.get("preferred_username") or claims.get("email") or "somebody without a name"
        address = claims.get("email") or claims.get("preferred_username") or ""
        gives = sorted(values & {m["value"] for m in self.directory.mappings(row["id"])})
        return Tested(
            [
                f"{row['name']} says that you are {who}{f' ({address})' if address and address != who else ''}.",
                f"This account opens the account of {known['name']} here."
                if known
                else "This account is not connected to anybody here yet. Each person connects theirs under Settings, Account.",
                f"Groups or roles that give something here: {', '.join(gives)}."
                if gives
                else "No group or role of this account gives something here. Roles are given under Teams then.",
            ]
        )

    def _exchange(self, row: dict, code: str, verifier: str) -> str:
        configuration = self._configuration(row["issuer"])
        secret = self.vault.get(row["secret_ref"]).get("secret", "")
        form, headers = (
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect,
                "code_verifier": verifier,
                "client_id": row["client_id"],
            },
            {},
        )
        if secret and "client_secret_post" in configuration.get(
            "token_endpoint_auth_methods_supported", ["client_secret_basic"]
        ):
            form["client_secret"] = secret
        elif secret:
            pair = urlencode({row["client_id"]: secret}).replace("=", ":", 1)
            headers["Authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
        try:
            reply = net.request_json(
                configuration["token_endpoint"], form=urlencode(form), headers=headers, timeout=15, allow_private=True
            )
        except ServiceError:
            raise ServiceError(
                "Your company's sign-in service did not accept AstraForge. An administrator should check the client ID and secret."
            ) from None
        return str(reply.get("id_token") or "")

    @staticmethod
    def _values(row: dict, claims: dict) -> set[str]:
        if row["claim"] in (claims.get("_claim_names") or {}):
            raise Refused(
                "You are in more groups than Entra ID sends at sign-in. Your administrator should use app roles, or limit the groups to those assigned to the application."
            )
        value = claims.get(row["claim"])
        for part in row["claim"].split(".") if value is None else ():  # nested, such as realm_access.roles
            value = (
                (claims if value is None else value).get(part)
                if isinstance(claims if value is None else value, dict)
                else None
            )
            if value is None:
                break
        return {str(v) for v in ([value] if isinstance(value, str) else value if isinstance(value, list) else [])}

    @staticmethod
    def _outside(row: dict, claims: dict) -> str | None:
        """How provisioning knows this person. None when the provider does not say it, because nobody may be found by a missing value."""
        value = claims.get(row["match_claim"])
        return f"{row['id']}:{value}" if isinstance(value, (str, int)) and str(value).strip() else None

    def _connect(self, row: dict, claims: dict, person: str, invitation: str) -> str:
        """Ties this account of the company to a person who is here already, or to one who has just been invited."""
        known = self._outside(row, claims)  # provisioning finds the person by this later
        for other in (
            self.db.one("SELECT person_id FROM identities WHERE provider_id=? AND subject=?", row["id"], claims["sub"]),
            known and self.db.one("SELECT id AS person_id FROM people WHERE external_id=?", known),
        ):
            if other and other["person_id"] != person:
                raise Refused("This company account belongs to another person in AstraForge already.")
        if person:
            now = self.db.one("SELECT status FROM people WHERE id=?", person)
            if not now or now["status"] != "active":
                raise Refused(NO_ACCESS)
            there = self.db.one("SELECT subject FROM identities WHERE provider_id=? AND person_id=?", row["id"], person)
            if there and there["subject"] != claims["sub"]:
                raise Refused("Another company account is connected to you already. Disconnect it first.")
        else:
            person = self.people.accept(invitation)
        with self.db.write() as db:
            db.execute(
                "INSERT INTO identities VALUES(?,?,?) ON CONFLICT DO NOTHING", (row["id"], claims["sub"], person)
            )
            if known:
                db.execute("UPDATE people SET external_id=? WHERE id=? AND external_id IS NULL", (known, person))
        self.accounts.note(person, "account.connected", row["name"])
        return person

    def connected(self, person: str) -> list[dict]:
        """Every way of the company to sign in, and whether this person uses it."""
        with access.acting_as(access.SYSTEM):
            return [
                {**r, "connected": bool(r["connected"])}
                for r in self.db.rows(
                    "SELECT p.id,p.name,(SELECT count(*) FROM identities i WHERE i.provider_id=p.id AND i.person_id=?) AS connected FROM identity_providers p WHERE p.enabled=1 ORDER BY lower(p.name)",
                    person,
                )
            ]

    def disconnect(self, provider: str) -> None:
        """Takes a way to sign in away again. The password has to be there, or nobody could come back."""
        person, source, ours = access.current().id, "sso:" + provider, provider + ":%"
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT name FROM identity_providers WHERE id=?", provider)
            ways = self.accounts.ways
            me = next((p for p in ways.everyone() if p["id"] == person), None)
            if me and not ways.gets_in(me, ways.rule(), provider):
                raise Conflict("This is your only way to sign in, so it stays.")
            with self.db.write() as db:
                gone = db.execute(
                    "DELETE FROM identities WHERE provider_id=? AND person_id=?", (provider, person)
                ).rowcount
                db.execute("UPDATE people SET external_id=NULL WHERE id=? AND external_id LIKE ?", (person, ours))
                db.execute("DELETE FROM sessions WHERE provider_id=? AND person_id=?", (provider, person))
                db.execute("DELETE FROM memberships WHERE person_id=? AND source=?", (person, source))
        if not gone or not row:
            raise NotFound("That is not connected any more.")
        self.accounts.note(person, "account.disconnected", row["name"])

    def _welcome(self, row: dict, person: str, first: bool) -> None:
        """What each new person starts with, whatever roles come on top. Nobody whom the company lets in stands before a closed door.

        Where only mapped groups open the door, somebody without one stays out, also when provisioning made the account."""
        start = self.people.newcomers()
        who = self.people.actor(person)
        everyone = row["add_people"] == ADDS["everyone"]
        if not everyone and who and not who.rights and self.directory.mappings(row["id"]):
            return
        with access.acting_as(access.SETUP):
            if first and start["team"] != access.OWN:
                self.people.give(person, start["role"], start["team"], source=STARTED)
            elif (first or everyone) and who and not who.rights and not who.guest:
                self.people.give(person, MEMBER, access.OWN, source=STARTED)

    def _person(self, row: dict, claims: dict, values: set[str]) -> tuple[str, bool]:
        """The person with this subject, and whether this is the first time. Then it is someone who was provisioned before, or a new person."""
        known = self.db.one(
            "SELECT i.person_id,p.status FROM identities i JOIN people p ON p.id=i.person_id WHERE i.provider_id=? AND i.subject=?",
            row["id"],
            claims["sub"],
        )
        if known:
            if known["status"] != "active":
                raise Refused(NO_ACCESS)
            return known["person_id"], False
        name = str(claims.get("name") or claims.get("preferred_username") or claims.get("email") or "New person")
        email = str(claims.get("email") or claims.get("preferred_username") or "")
        outside = self._outside(row, claims)
        provisioned = outside and self.db.one("SELECT id,status FROM people WHERE external_id=?", outside)
        if provisioned and provisioned["status"] != "active":
            raise Refused(NOT_CONNECTED)
        if not provisioned:
            # A second, empty account would take the place of the one that this person has. Joining them by the address would be unsafe
            same = self.db.rows("SELECT status FROM people WHERE lower(email)=lower(?)", email) if "@" in email else []
            if any(p["status"] == "active" for p in same):
                raise Refused(THERE_ALREADY)
            if not self._may_start(row, values):
                raise Refused(NOT_CONNECTED)  # nothing is stored about someone without access
            if same:  # turned off here, which a new account must not get around
                raise Refused(NO_ACCESS)
        person = (
            provisioned["id"]
            if provisioned
            else self.people.add_person(
                name,
                email if "@" in email else "unknown@invalid.example",
                outside,
            )
        )
        with self.db.write() as db:
            db.execute(
                "INSERT INTO identities VALUES(?,?,?) ON CONFLICT(provider_id,subject) DO NOTHING",
                (row["id"], claims["sub"], person),
            )
        found = self.db.one(
            "SELECT person_id FROM identities WHERE provider_id=? AND subject=?", row["id"], claims["sub"]
        )
        return found["person_id"], True

    def _may_start(self, row: dict, values: set[str]) -> bool:
        """Whether somebody new gets an account. "mapped" without any mapping means everyone, because then roles are given here."""
        return row["add_people"] == ADDS["everyone"] or bool(
            row["add_people"] and (self.directory.wanted(row["id"], values) or not self.directory.mappings(row["id"]))
        )

    # -- signing out ------------------------------------------------------------------------------
    def leave(self, provider: str | None) -> str | None:
        """The page of the provider that ends its own session, so that the next click does not sign in again."""
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT * FROM identity_providers WHERE id=?", provider) if provider else None
        try:
            address = row and self._configuration(row["issuer"]).get("end_session_endpoint")
        except AppError:
            return None
        return (
            address
            + ("&" if "?" in address else "?")
            + urlencode({"client_id": row["client_id"], "post_logout_redirect_uri": self.url + "/"})
            if str(address or "").startswith("https://")
            else None
        )

    def clean(self) -> None:
        with self.db.write() as db:
            for row in db.execute("SELECT state_hash FROM sso_attempts WHERE expires<?", (time.time(),)).fetchall():
                reference = "sso-" + row["state_hash"]
                db.execute("DELETE FROM secrets WHERE ref=?", (reference,))
            db.execute("DELETE FROM sso_attempts WHERE expires<?", (time.time(),))
