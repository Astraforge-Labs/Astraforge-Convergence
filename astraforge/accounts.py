# SPDX-License-Identifier: AGPL-3.0-only
"""Local sign-in for the server edition: password, authenticator code and sessions.

Company sign-in replaces this for most people. Local accounts stay for setup and emergencies.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from contextvars import ContextVar
from functools import cache
from pathlib import Path
from urllib.parse import quote, urlencode

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.totp import TOTP

from . import access, style
from .db import Database, new_id
from .errors import AppError, Conflict, Forbidden, NotFound
from .history import log
from .people import ADMIN, People
from .vault import Vault
from .ways import ONLY, Ways

SESSION, IDLE, ENROLMENT, RESET, STEP = 8 * 3600, 30 * 60, 15 * 60, 24 * 3600, 30
FRESH = 10 * 60  # how long a sign-in through the company proves who somebody is
WINDOW, PER_PAIR, PER_CLIENT, PER_LOGIN = 15 * 60, 5, 50, 30


COMMON = re.compile(
    "administrator|admin|welcome|letmein|iloveyou|login|secret|master|access|monkey|dragon|football|baseball|princess|sunshine|superman|batman|michael|jordan|hello|charlie|shadow|qazwsx|asdf|zxcv|summer|winter|spring|autumn|company|changeme|default|trustno1|whatever|starwars|computer|internet|january|february|march|april|june|july|august|september|october|november|december|[0-9]+"
)


def _simple(plain: str, password: str) -> bool:
    """Series, repeats, and one well-known word with some numbers. These fill the lists that attackers try first."""
    steps = [ord(b) - ord(a) for a, b in zip(password, password[1:])]
    series = sum(a == b and abs(a) <= 1 for a, b in zip(steps, steps[1:]))
    repeated = any(password == (password[:n] * len(password))[: len(password)] for n in range(1, 7))
    return (
        repeated
        or series >= len(password) // 2
        or plain.isascii()
        and len(plain) == len(password.strip())
        and len(COMMON.sub("", plain)) < 4
    )


@cache
def _known() -> frozenset[str]:
    return frozenset(
        line
        for line in (Path(__file__).parent / "leaked.txt").read_text(encoding="utf-8").splitlines()
        if not line.startswith("#")
    )


def leaked(password: str, env=os.environ) -> bool:
    """Whether a password stands in a published leak. Nobody outside is asked.

    A short list comes with AstraForge. ASTRAFORGE_LEAKED names a larger one: the file with SHA-1 values, sorted by value, that the
    official downloader of Have I Been Pwned makes. It has a billion lines, so only a few places in it are read.
    """
    if password.lower() in _known():
        return True
    if not (path := env.get("ASTRAFORGE_LEAKED")):
        return False
    wanted = (
        hashlib.sha1(password.encode(), usedforsecurity=False).hexdigest().upper().encode()
    )  # the form of that list, not a protection
    try:
        with open(path, "rb") as file:
            low, high = 0, file.seek(0, os.SEEK_END)
            while low < high:
                middle = (low + high) // 2
                file.seek(max(0, middle - 1))
                if middle:
                    file.readline()  # to the start of the next line
                at, line = file.tell(), file.readline()
                if not line or line[:40].upper() > wanted:
                    high = middle
                elif line[:40].upper() == wanted:
                    return True
                else:
                    low = at + len(line)
    except OSError as exc:
        print(f"Leaked passwords: {path} cannot be read: {type(exc).__name__}", flush=True)
    return False


def device_of(agent: str) -> str:
    """A browser and a system in plain words, such as Firefox on Windows."""
    first = lambda pairs: next((name for mark, name in pairs if mark in agent), "")
    browser = first(
        (("Edg", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari"))
    )
    system = first(
        (
            ("Windows", "Windows"),
            ("Android", "Android"),
            ("iPhone", "iPhone"),
            ("iPad", "iPad"),
            ("Mac OS", "a Mac"),
            ("CrOS", "ChromeOS"),
            ("Linux", "Linux"),
        )
    )
    return " on ".join(filter(None, [browser, system])) or "Another program"


_this: ContextVar[str] = ContextVar(
    "astraforge_session", default=""
)  # the session of this request, so that the list can mark it


class Refused(AppError):
    status = 401


class TooMany(AppError):
    status = 429


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def code_at(secret: bytes, step: int) -> str:
    # Authenticator apps support this form everywhere. SHA-1 is safe in this use (RFC 6238).
    return TOTP(secret, 6, SHA1(), STEP).generate(step * STEP).decode()


class Accounts:
    def __init__(self, db: Database, vault: Vault, people: People, hasher: PasswordHasher | None = None):
        self.db, self.vault, self.people, self.ways = db, vault, people, Ways(db, people)
        self.hasher = hasher or PasswordHasher()
        self.nobody = self.hasher.hash(
            secrets.token_urlsafe(16)
        )  # compared when the account does not exist, so that both take as long
        self.slots = threading.BoundedSemaphore(4)  # each check uses 64 MB

    # -- first administrator --------------------------------------------------
    def setup_code(self) -> str | None:
        """A new one-time code while nobody can sign in, otherwise None."""
        with access.acting_as(access.SYSTEM):
            if self.db.one("SELECT 1 AS ok FROM credentials LIMIT 1"):
                return None
        code = secrets.token_urlsafe(18)
        self.db.set_setting("setup_code", digest(code))
        return code

    def begin_setup(self, code: str, name: str, email: str, password: str) -> dict:
        saved = self.db.setting("setup_code")
        if not saved or not hmac.compare_digest(saved, digest(code)):
            raise Refused("That setup code is not right. The server shows it when it starts.")
        return self._begin("setup", password, {"code": code, "name": name, "email": self._login(email)})

    # -- invitations and resets -------------------------------------------------
    def begin_join(self, secret: str, password: str) -> dict:
        with access.acting_as(access.SYSTEM):
            row = self.db.one(
                "SELECT name,email FROM invitations WHERE secret_hash=? AND used IS NULL AND expires>?",
                digest(secret),
                time.time(),
            )
        if not row:
            raise NotFound("This invitation is not valid any more. Ask for a new one.")
        if self.ways.rule()["on"]:
            raise Refused(ONLY)
        return self._begin(
            "join", password, {"secret": secret, "name": row["name"], "email": self._login(row["email"])}
        )

    def rescue(self, login: str) -> tuple[str, str]:
        """For whoever runs the server, when no administrator can sign in any more. Returns the name and the secret of a reset link."""
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            person = db.execute(
                "SELECT p.id,p.name FROM people p JOIN credentials c ON c.person_id=p.id WHERE c.login=? AND p.status='active'",
                (str(login).strip().lower(),),
            ).fetchone()
            if not person:
                raise NotFound("No active person signs in here with that address and a password.")
            secret = secrets.token_urlsafe(32)
            db.execute(
                "INSERT INTO memberships VALUES(?,?,'access_admin','manual',NULL,?) ON CONFLICT(person_id,team_id,role_id) DO UPDATE SET ends=NULL",
                (person["id"], access.EVERYWHERE, time.time()),
            )
            db.execute("DELETE FROM resets WHERE person_id=?", (person["id"],))
            db.execute("INSERT INTO resets VALUES(?,?,?)", (digest(secret), person["id"], time.time() + RESET))
            log(
                db,
                "account.rescued",
                person["name"],
                "on the server itself, without a second person",
                item=person["id"],
            )
        self.ways.rescued(person["id"])
        return person["name"], secret

    def _private(self, person: str) -> list[str]:
        """What even an administrator does not see, and would see with the sign-in of this person."""
        with access.acting_as(access.SYSTEM):
            named = self.db.one("SELECT count(*) AS n FROM named WHERE person_id=?", person)["n"]
            own = self.db.one("SELECT count(*) AS n FROM connections WHERE owner_id=? AND personal=1", person)["n"]
        return [*(["Confidential items"] if named else []), *(["Own connections to other tools"] if own else [])]

    def make_reset(self, person: str) -> dict:
        """For an administrator, who passes the link on. The person's sessions end when they use it."""
        secret = secrets.token_urlsafe(32)
        row = self.db.one("SELECT name FROM people WHERE id=? AND status='active'", person)
        if not row:
            raise NotFound("That person does not exist.")
        if not self.ways.password_counts(person):
            raise AppError("Your organization uses only the company sign-in, so a new password would not count.")
        holder = self.people.actor(person)
        strong = self.people.strong(set().union(*holder.rights.values()) if holder and holder.rights else ())
        private = self._private(person)
        if (strong or private) and self.people.second:  # whoever holds the link can sign in as this person
            waits = self.people.second.need(
                "person.reset",
                access.EVERYWHERE,
                person,
                f"Reset the sign-in of {row['name']}",
                ["Whoever has the link can sign in as this person", *strong, *private],
                {},
            )
            if waits:
                return waits
        with access.acting_as(access.SYSTEM):
            if not self.db.one(
                "SELECT 1 AS ok FROM credentials WHERE person_id=? UNION SELECT 1 FROM identities WHERE person_id=?",
                person,
                person,
            ):
                raise AppError("This person has no way to sign in yet. Send an invitation.")
        with self.db.write() as db:
            log(db, "account.reset_link", row["name"])
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("DELETE FROM resets WHERE person_id=?", (person,))
            db.execute("INSERT INTO resets VALUES(?,?,?)", (digest(secret), person, time.time() + RESET))
        return {"secret": secret}

    def begin_reset(self, secret: str, password: str) -> dict:
        with access.acting_as(access.SYSTEM):
            row = self.db.one(
                "SELECT r.person_id,c.login,p.email,p.name FROM resets r JOIN people p ON p.id=r.person_id LEFT JOIN credentials c ON c.person_id=p.id "
                "WHERE r.secret_hash=? AND r.expires>? AND p.status='active'",
                digest(secret),
                time.time(),
            )
        if not row:
            raise NotFound("This link is not valid any more. Ask for a new one.")
        if not self.ways.password_counts(row["person_id"]):
            raise Refused(ONLY)
        # someone who came only through the company gets a password for the address that is known
        email = row["login"] or self._login(row["email"])
        return self._begin("reset", password, {"secret": secret, "name": row["name"], "email": email})

    # -- setting up the authenticator app -------------------------------------------
    def _login(self, email: str) -> str:
        login = str(email or "").strip().lower()
        with access.acting_as(access.SYSTEM):
            if self.db.one("SELECT 1 AS ok FROM credentials WHERE login=?", login):
                raise Conflict("Someone already signs in with this email address.")
        return login

    def _new_password(self, password, email: str) -> str:
        password = str(password or "")
        if not 12 <= len(password) <= 256:
            raise AppError("Use at least 12 characters. A few unrelated words work well.")
        plain = re.sub(r"[^a-z0-9]", "", password.lower())
        name = re.sub(r"[^a-z0-9]", "", email.split("@")[0].lower())
        if (
            len(set(password)) < 5
            or len(name) > 3
            and name in plain
            or any(w in plain for w in ("password", "astraforge", "123456", "qwerty"))
            or _simple(plain, password)
        ):
            raise AppError("That password is too easy to guess. Use a few unrelated words.")
        if leaked(password):
            raise AppError(
                "That password stands in a published list of stolen ones, so attackers try it first. Use a few unrelated words."
            )
        with self.slots:
            return self.hasher.hash(password)

    def _begin(self, kind: str, password: str, data: dict) -> dict:
        if not str(data["name"] or "").strip() or "@" not in data["email"]:
            raise AppError("Enter your name and email address.")
        ticket, secret = secrets.token_urlsafe(32), secrets.token_bytes(20)
        data |= {
            "kind": kind,
            "password": self._new_password(password, data["email"]),
            "secret_key": base64.b32encode(secret).decode(),
        }
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("INSERT INTO enrolments VALUES(?,?)", (digest(ticket), time.time() + ENROLMENT))
        self.vault.put(data, "enrol-" + digest(ticket))
        label = quote(f"AstraForge:{data['email']}")
        return {
            "ticket": ticket,
            "email": data["email"],
            "key": data["secret_key"],
            "link": f"otpauth://totp/{label}?"
            + urlencode({"secret": data["secret_key"], "issuer": "AstraForge", "digits": 6, "period": STEP}),
        }

    def finish(self, ticket: str, code: str, client: str) -> tuple[str, list[str]]:
        """Checks the first code, then makes the account. Returns a session and the recovery codes, which are shown once."""
        reference = "enrol-" + digest(ticket)
        self._limit(reference, client)
        with access.acting_as(access.SYSTEM):
            alive = self.db.one(
                "SELECT 1 AS ok FROM enrolments WHERE ticket_hash=? AND expires>?", digest(ticket), time.time()
            )
        data = self.vault.get(reference) if alive else {}
        if not data:
            raise NotFound("This step took too long. Start again.")
        secret = base64.b32decode(data["secret_key"])
        step = self._matching_step(secret, code)
        if step is None:
            self._failed(reference, client)
            raise Refused("That code is not right. Check the time on your phone and type the newest code.")
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            if not db.execute("DELETE FROM enrolments WHERE ticket_hash=?", (digest(ticket),)).rowcount:
                raise Conflict("This was already finished. Sign in.")
        self.vault.drop(reference)
        person = {
            "setup": self._make_admin,
            "join": lambda d: self.people.accept(d["secret"]),
            "reset": self._use_reset,
        }[data["kind"]](data)
        codes = ["-".join(re.findall("....", secrets.token_hex(6))) for _ in range(10)]
        seed = self.vault.put({"totp": data["secret_key"]}, "totp-" + person)
        now = time.time()
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("DELETE FROM credentials WHERE person_id=?", (person,))
            db.execute("DELETE FROM recovery_codes WHERE person_id=?", (person,))
            db.execute("DELETE FROM sessions WHERE person_id=?", (person,))
            db.execute(
                "INSERT INTO credentials(person_id,login,password,totp_ref,totp_last,changed) VALUES(?,?,?,?,?,?)",
                (person, data["email"], data["password"], seed, step, now),
            )
            db.executemany(
                "INSERT INTO recovery_codes VALUES(?,?,NULL)", [(person, digest(c.replace("-", ""))) for c in codes]
            )
        self.note(person, {"setup": "account.setup", "join": "account.joined", "reset": "account.reset"}[data["kind"]])
        return self.session(person), codes

    def _make_admin(self, data: dict) -> str:
        with (
            access.acting_as(access.SYSTEM),
            self.db.write() as db,
        ):  # the code works once, also when used twice at the same moment
            if not db.execute(
                "DELETE FROM settings WHERE key='setup_code' AND value=?", (digest(data["code"]),)
            ).rowcount:
                raise Conflict("The setup was already finished. Sign in.")
        with access.acting_as(access.SETUP):
            person = self.people.add_person(data["name"], data["email"])
            self.people.give(person, ADMIN, access.EVERYWHERE, source="setup")
        return person

    def _use_reset(self, data: dict) -> str:
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            row = db.execute(
                "DELETE FROM resets WHERE secret_hash=? AND expires>? RETURNING person_id",
                (digest(data["secret"]), time.time()),
            ).fetchone()
        if not row:
            raise NotFound("This link is not valid any more. Ask for a new one.")
        return row["person_id"]

    # -- signing in ---------------------------------------------------------------------
    def sign_in(self, login: str, password: str, code: str, client: str, old_session: str | None = None) -> str:
        login = str(login or "").strip().lower()[:254]
        self._limit(login, client)
        with access.acting_as(access.SYSTEM):
            row = self.db.one(
                "SELECT c.*,p.status FROM credentials c JOIN people p ON p.id=c.person_id WHERE c.login=?", login
            )
        right = self._password_is(row["password"] if row else self.nobody, password)
        if not (row and right and row["status"] == "active" and self._second_factor(row, str(code or ""))):
            self._failed(login, client)
            if row:
                self.note(row["person_id"], "account.failed", "refused")
            raise Refused("The email address, password or code is not right.")
        if not self.ways.password_counts(row["person_id"]):
            self.note(row["person_id"], "account.failed", "only the company sign-in counts")
            raise Refused(ONLY)
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("DELETE FROM attempts WHERE login=? AND client=?", (digest(login), client))
            if self.hasher.check_needs_rehash(row["password"]):
                db.execute(
                    "UPDATE credentials SET password=? WHERE person_id=?",
                    (self.hasher.hash(password), row["person_id"]),
                )
        self.end(old_session)
        self.note(row["person_id"], "account.signed_in")
        return self.session(row["person_id"])

    def _password_is(self, stored: str, password) -> bool:
        with self.slots:
            try:
                return self.hasher.verify(stored, str(password or "")[:256])
            except (VerificationError, InvalidHashError):
                return False

    @staticmethod
    def _matching_step(secret: bytes, code) -> int | None:
        code, now = re.sub(r"\s", "", str(code or "")), int(time.time() // STEP)
        found = None
        for step in (now - 1, now, now + 1):  # clocks differ a little
            if hmac.compare_digest(code_at(secret, step).encode(), code.encode()):
                found = step
        return found

    def _second_factor(self, row: dict, code: str) -> bool:
        """Each code works once, also when two requests bring it at the same moment."""
        plain = re.sub(r"[\s-]", "", code).lower()
        with access.acting_as(access.SYSTEM):
            if re.fullmatch(r"\d{6}", plain):
                step = self._matching_step(base64.b32decode(self.vault.get(row["totp_ref"])["totp"]), plain)
                if step is None:
                    return False
                with self.db.write() as db:
                    return (
                        db.execute(
                            "UPDATE credentials SET totp_last=? WHERE person_id=? AND totp_last<?",
                            (step, row["person_id"], step),
                        ).rowcount
                        == 1
                    )
            with self.db.write() as db:
                return (
                    db.execute(
                        "UPDATE recovery_codes SET used=? WHERE person_id=? AND code_hash=? AND used IS NULL",
                        (time.time(), row["person_id"], digest(plain)),
                    ).rowcount
                    == 1
                )

    def _limit(self, login: str, client: str) -> None:
        with access.acting_as(access.SYSTEM):
            rows = self.db.rows(
                "SELECT login,client FROM attempts WHERE time>? AND (login=? OR client=?) LIMIT 500",
                time.time() - WINDOW,
                digest(login),
                client,
            )
        same_login, same_client = (
            [r for r in rows if r["login"] == digest(login)],
            [r for r in rows if r["client"] == client],
        )
        if (
            len([r for r in same_login if r["client"] == client]) >= PER_PAIR
            or len(same_login) >= PER_LOGIN
            or len(same_client) >= PER_CLIENT
        ):
            raise TooMany("Too many attempts. Wait 15 minutes and try again.")

    def _failed(self, login: str, client: str) -> None:
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("INSERT INTO attempts VALUES(?,?,?)", (digest(login), client, time.time()))

    def note(self, person: str, event: str, result: str = "done") -> None:
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT name FROM people WHERE id=?", person)
        with access.acting_as(access.Actor(person, row["name"], {})), self.db.write() as db:
            log(db, event, row["name"], result, item=person)

    # -- sessions -----------------------------------------------------------------------------
    def session(self, person: str, provider: str | None = None) -> str:
        token, now = secrets.token_urlsafe(32), time.time()
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute(
                "INSERT INTO sessions(token_hash,person_id,created,seen,expires,provider_id,id) VALUES(?,?,?,?,?,?,?)",
                (digest(token), person, now, now, now + SESSION, provider, new_id()),
            )
        return token

    def who(self, token: str | None, agent: str = "", touch: bool = True) -> access.Actor | None:
        """Without `touch` a request does not count as use. A page asks for news by itself, and someone who went away has to be signed out all the same."""
        _this.set("")
        if not token:
            return None
        now = time.time()
        with access.acting_as(access.SYSTEM):
            row = self.db.one(
                "SELECT person_id,seen,id,device FROM sessions WHERE token_hash=? AND expires>? AND seen>?",
                digest(token),
                now,
                now - IDLE,
            )
            if not row:
                return None
            _this.set(row["id"])
            if touch and (row["seen"] < now - 60 or not row["device"]):
                with self.db.write() as db:
                    db.execute(
                        "UPDATE sessions SET seen=?,device=?,id=? WHERE token_hash=?",
                        (now, row["device"] or device_of(agent), row["id"] or new_id(), digest(token)),
                    )
        return self.people.actor(row["person_id"])

    def end(self, token: str | None) -> dict | None:
        """Returns whose session it was, and through which provider."""
        if not token:
            return None
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            row = db.execute(
                "DELETE FROM sessions WHERE token_hash=? RETURNING person_id,provider_id", (digest(token),)
            ).fetchone()
        return row and {"person": row["person_id"], "provider": row["provider_id"]}

    def end_all(self, person: str) -> None:
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("DELETE FROM sessions WHERE person_id=?", (person,))

    # -- the person's own account ------------------------------------------------------------------
    def mine(self) -> dict:
        person = access.current().id
        row = self.db.one("SELECT login,changed FROM credentials WHERE person_id=?", person)
        left = self.db.one("SELECT count(*) AS n FROM recovery_codes WHERE person_id=? AND used IS NULL", person)["n"]
        rows = self.db.rows(
            "SELECT id,device,created,seen FROM sessions WHERE person_id=? AND expires>? AND seen>? ORDER BY seen DESC",
            person,
            time.time(),
            time.time() - IDLE,
        )
        active = [{**r, "this": r["id"] == _this.get()} for r in rows]
        with access.acting_as(access.SYSTEM):
            this = self.db.one("SELECT provider_id FROM sessions WHERE id=?", _this.get()) if _this.get() else None
        return {
            "through_company": bool(this and this["provider_id"]),
            "login": row and row["login"],
            "password_counts": bool(row) and self.ways.password_counts(person),
            "changed": row and row["changed"],
            "recovery_codes": left,
            "sessions": active,
        }

    def end_one(self, session: str) -> None:
        """One of the own devices, such as one that was left behind."""
        with self.db.write() as db:
            row = db.execute(
                "DELETE FROM sessions WHERE id=? AND person_id=? AND id<>'' RETURNING device",
                (session, access.current().id),
            ).fetchone()
        if not row:
            raise NotFound("That sign-in has ended already.")
        self.note(access.current().id, "account.signed_out", row["device"])

    def change_password(self, old: str, new: str, code: str, client: str) -> None:
        """Ends every session, so a stolen one ends too."""
        person = access.current().id
        self._limit("change-" + person, client)
        row = self.db.one("SELECT * FROM credentials WHERE person_id=?", person)
        if not row:
            raise Forbidden("You sign in another way. Change your password there.")
        hashed = self._new_password(new, row["login"])
        if not self._password_is(row["password"], old) or not self._second_factor(row, code):
            self._failed("change-" + person, client)
            raise AppError("The current password or code is not right.")
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute("UPDATE credentials SET password=?,changed=? WHERE person_id=?", (hashed, time.time(), person))
        self.end_all(person)
        self.note(person, "account.password")

    def confirm(self, token: str | None, password: str, code: str, client: str) -> str:
        """The person of this session, after they have shown who they are once more. For a change of how they sign in.

        With a password they type it, and a code. Without one they have to have come through their company just now.
        """
        who = self.who(token)
        if not who:
            raise Refused("Sign in first.")
        self._limit("change-" + who.id, client)
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT * FROM credentials WHERE person_id=?", who.id)
        if not row or not self.ways.password_counts(who.id):
            if not self._just_came():
                raise Refused("Sign in through your company again, and then connect this within ten minutes.")
            return who.id
        if not self._password_is(row["password"], password) or not self._second_factor(row, code):
            self._failed("change-" + who.id, client)
            raise Refused("The password or code is not right.")
        return who.id

    def _just_came(self) -> bool:
        """Whether this very session began through the company a few minutes ago."""
        with access.acting_as(access.SYSTEM):
            return bool(
                self.db.one(
                    "SELECT 1 AS ok FROM sessions WHERE id=? AND provider_id IS NOT NULL AND created>?",
                    _this.get(),
                    time.time() - FRESH,
                )
            )

    def drop_password(self) -> None:
        """From here on only the company sign-in counts. It has to work in this very session, and one administrator keeps a password."""
        person, rule = access.current().id, self.ways.rule()
        if rule["on"] and person in rule["emergency"]:
            raise Conflict("You are an emergency administrator, so you keep your password.")
        with access.acting_as(access.SYSTEM):
            way = self.db.one(
                "SELECT p.id FROM sessions s JOIN identity_providers p ON p.id=s.provider_id AND p.enabled=1 JOIN identities i ON i.provider_id=p.id AND i.person_id=s.person_id WHERE s.id=? AND s.person_id=?",
                _this.get(),
                person,
            )
            if not way:
                raise Conflict("Sign in through your company first, so that it is certain that this works.")
            others = self.db.rows(
                "SELECT DISTINCT m.person_id FROM memberships m JOIN people p ON p.id=m.person_id JOIN credentials c ON c.person_id=p.id WHERE m.role_id=? AND m.team_id=? AND p.status='active' AND (m.ends IS NULL OR m.ends>?)",
                ADMIN,
                access.EVERYWHERE,
                time.time(),
            )
            if [r["person_id"] for r in others] == [person]:
                raise Conflict(
                    "You are the only administrator with a password. Keep it for the day when the company sign-in does not work."
                )
            row = self.db.one("SELECT totp_ref FROM credentials WHERE person_id=?", person)
            if not row:
                raise NotFound("You have no password here any more.")
            with self.db.write() as db:
                for table in ("credentials", "recovery_codes", "resets"):
                    db.execute(
                        f"DELETE FROM {table} WHERE person_id=?",  # astraforge-ignore: python-sql-text a name from this line
                        (person,),
                    )
                db.execute("DELETE FROM sessions WHERE person_id=? AND provider_id IS NULL", (person,))
        self.vault.drop(row["totp_ref"])
        self.note(person, "account.password_off")

    def clean(self) -> None:
        """Runs once a day as housekeeping."""
        now = time.time()
        with self.db.write() as db:
            db.execute("DELETE FROM sessions WHERE expires<? OR seen<?", (now, now - IDLE))
            db.execute("DELETE FROM attempts WHERE time<?", (now - WINDOW,))
            db.execute("DELETE FROM resets WHERE expires<?", (now,))
            for row in db.execute("SELECT ticket_hash FROM enrolments WHERE expires<?", (now,)).fetchall():
                reference = "enrol-" + row["ticket_hash"]
                db.execute("DELETE FROM secrets WHERE ref=?", (reference,))
            db.execute("DELETE FROM enrolments WHERE expires<?", (now,))


class SignInPages:
    """The requests that work before someone has signed in. Everything else needs a session."""

    def __init__(self, accounts: Accounts, sso, cookie: str, secure: bool):
        self.accounts, self.sso, self.cookie = accounts, sso, cookie
        self.set = f"{cookie}={{}}; HttpOnly; SameSite=Strict; Path=/" + ("; Secure" if secure else "")

    def answer(self, path: str, body: dict, client: str, session: str | None) -> tuple[dict, str | None]:
        """Returns the reply and the cookie to set, if any."""
        a, text = self.accounts, lambda key: str(body.get(key) or "")
        if path == "/auth/sign-in":
            return {}, self.set.format(a.sign_in(text("email"), text("password"), text("code"), client, session))
        if path == "/auth/sign-out":
            ended = a.end(session)
            if ended:
                a.note(ended["person"], "account.signed_out")
            return {"next": self.sso.leave(ended["provider"]) if ended else None}, self.set.format("") + "; Max-Age=0"
        if path in ("/auth/setup", "/auth/join", "/auth/reset"):
            a._limit("begin-" + client, client)
            try:
                if path == "/auth/setup":
                    return a.begin_setup(text("secret"), text("name"), text("email"), text("password")), None
                return (a.begin_join if path == "/auth/join" else a.begin_reset)(text("secret"), text("password")), None
            except (Refused, NotFound):
                a._failed("begin-" + client, client)
                raise
        if path == "/auth/finish":
            token, codes = a.finish(text("ticket"), text("code"), client)
            return {"codes": codes}, self.set.format(token)
        raise NotFound("Not found.")


def look(db: Database) -> dict:
    """The name and colour for the sign-in page. Nothing else is public."""
    saved = style.saved(db)
    return {k: saved[k] for k in ("name", "brand") if k in saved}
