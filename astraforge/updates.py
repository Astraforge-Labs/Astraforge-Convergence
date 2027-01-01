# SPDX-License-Identifier: AGPL-3.0-only
"""Rolling out new things step by step, and checking a release before it is installed.

Teams are in one of three groups: early, standard and stable. A feature is on for a group and the ones before it.
A release is a package with a signed list of its files. Without a valid signature by a key that the administrator trusts, it is refused.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

from . import __version__, access
from .db import Database
from .errors import AppError, Forbidden, NotFound
from .history import log

GROUPS = ("early", "standard", "stable")
STAGES = ("off", *GROUPS)
FEATURES: dict[str, tuple[str, str]] = {}  # name and meaning by id. Modules add theirs
WATCH, RISE, LEAST = 86400, 3.0, 6.0  # how long a new step is watched, and which rise of errors in an hour stops it


class Updates:
    def __init__(self, db: Database, jobs, errors, people, notices):
        self.db, self.errors, self.people, self.notices = db, errors, people, notices
        jobs.every("updates.watch", 300, lambda payload, job: self.watch())

    # -- groups and features ----------------------------------------------------------------
    def _rules(self) -> dict[str, dict]:
        return {r["feature"]: r for r in self.db.rows("SELECT * FROM feature_rules")}

    def group(self, team: str) -> str:
        row = self.db.one("SELECT name FROM team_groups WHERE team_id=?", team)
        return row["name"] if row else "standard"

    def on(self, feature: str, team: str) -> bool:
        """Without a rule a feature is on for everyone."""
        rule = self._rules().get(feature)
        return rule is None or rule["stage"] != "off" and GROUPS.index(self.group(team)) <= GROUPS.index(rule["stage"])

    def allowed(self, feature: str):
        """The same answer for many teams with two questions to the database."""
        rule = self._rules().get(feature)
        if rule is None:
            return lambda team: True
        names = {r["team_id"]: r["name"] for r in self.db.rows("SELECT team_id,name FROM team_groups")}
        return lambda team: (
            rule["stage"] != "off" and GROUPS.index(names.get(team, "standard")) <= GROUPS.index(rule["stage"])
        )

    def need(self, feature: str, team: str | None) -> None:
        if team and not self.on(feature, team):
            raise Forbidden(f"{FEATURES[feature][0]} is not turned on for this team yet.")

    def features(self) -> list[str]:
        """What is on for this person, in any of their teams. Only for the menu; the services check the team."""
        person, rules = access.current(), self._rules()
        if not rules:
            return list(FEATURES)
        teams = [t for t in person.rights if t != access.EVERYWHERE] or [access.PERSONAL_TEAM]
        everywhere = access.EVERYWHERE in person.rights
        return [
            f
            for f in FEATURES
            if f not in rules or rules[f]["stage"] != "off" and (everywhere or any(self.on(f, t) for t in teams))
        ]

    def page(self) -> dict:
        rules, names = (
            self._rules(),
            {r["team_id"]: r["name"] for r in self.db.rows("SELECT team_id,name FROM team_groups")},
        )
        return {
            "features": [
                {
                    "id": k,
                    "name": n,
                    "about": a,
                    "stage": rules[k]["stage"] if k in rules else "stable",
                    "since": rules[k]["since"] if k in rules else None,
                    "stopped": rules[k]["stopped"] if k in rules else "",
                }
                for k, (n, a) in FEATURES.items()
            ],
            "teams": [
                {**t, "group": names.get(t["id"], "standard")}
                for t in self.db.rows("SELECT id,name FROM teams ORDER BY lower(name)")
            ],
            "errors": self.errors.list(),
            "update": self.known(),
            "version": __version__,
        }

    def set_group(self, team: str, name: str) -> None:
        if name not in GROUPS:
            raise AppError("Choose early, standard or stable.")
        row = self.db.one("SELECT name FROM teams WHERE id=?", team)
        if not row:
            raise NotFound("That team does not exist.")
        with self.db.write() as db:
            db.execute(
                "INSERT INTO team_groups VALUES(?,?) ON CONFLICT(team_id) DO UPDATE SET name=excluded.name",
                (team, name),
            )
            log(db, "update.group", row["name"], name, item=team)

    def set_feature(self, feature: str, stage: str) -> None:
        if feature not in FEATURES or stage not in STAGES:
            raise NotFound("That feature does not exist.")
        self._put(feature, stage, "")

    def _put(self, feature: str, stage: str, stopped: str) -> None:
        with self.db.write() as db:
            old = db.execute("SELECT stage FROM feature_rules WHERE feature=?", (feature,)).fetchone()
            before = old["stage"] if old else "stable"
            db.execute(
                "INSERT INTO feature_rules VALUES(?,?,?,?,?) ON CONFLICT(feature) DO UPDATE SET stage=excluded.stage,before_stage=excluded.before_stage,since=excluded.since,stopped=excluded.stopped",
                (feature, stage, before, time.time(), stopped),
            )
            log(
                db,
                "feature.switched",
                FEATURES[feature][0],
                "stopped" if stopped else "",
                before={"for": before},
                after={"for": stage},
            )

    def watch(self, now: float | None = None) -> dict:
        """Goes one step back when errors rise after a feature reached more teams."""
        now, stopped = now or time.time(), []
        for feature, rule in self._rules().items():
            if (
                feature not in FEATURES
                or rule["stopped"]
                or now - rule["since"] > WATCH
                or STAGES.index(rule["stage"]) <= STAGES.index(rule["before_stage"])
            ):
                continue
            before, after = (
                self.errors.rate(rule["since"] - WATCH, rule["since"] - 3600),
                self.errors.rate(rule["since"], now),
            )
            if after >= LEAST and after > RISE * before:
                self._put(feature, rule["before_stage"], f"Errors rose from {before:.1f} to {after:.1f} in an hour.")
                stopped.append(feature)
                with self.db.write() as db:
                    admins = {p["id"] for p in self.people.who_can("app.system", access.EVERYWHERE, db)}
                    self.notices.say(
                        db,
                        access.EVERYWHERE,
                        admins,
                        "waiting",
                        f"{FEATURES[feature][0]} was stopped, because errors rose",
                        "admin/updates",
                        right="app.system",
                    )
        return {"stopped": stopped}

    # -- releases ---------------------------------------------------------------------------------
    def known(self) -> dict | None:
        """The newest signed list that an administrator has shown to this server."""
        kept = self.db.setting("known_release")
        if not kept:
            return None
        found = json.loads(kept)
        late = bool(found["security"] and found["deadline"] and found["deadline"] < datetime.date.today().isoformat())
        return {
            **found,
            "newer": newer(found["version"], __version__),
            "late": late and newer(found["version"], __version__),
        }

    def tell(self, manifest: str, signature: str) -> dict:
        found = check_manifest(manifest.encode(), signature, trusted())
        self.db.set_setting(
            "known_release", json.dumps({k: found[k] for k in ("version", "security", "deadline", "notes")})
        )
        with self.db.write() as db:
            log(db, "update.known", found["version"], "security fix" if found["security"] else "")
        return self.known()


def _library():
    """Signatures come from the cryptography package. The personal edition has no packages, so it says what is missing."""
    try:
        from cryptography.hazmat.primitives.asymmetric import ed25519

        return ed25519
    except ImportError:
        raise AppError(
            "Signed releases need the cryptography package: python -m pip install --require-hashes -r requirements-server.txt"
        ) from None


def _signed(key: bytes, data: bytes, signature: bytes) -> bool:
    library = _library()
    from cryptography.exceptions import InvalidSignature

    try:
        library.Ed25519PublicKey.from_public_bytes(key).verify(signature, data)
        return True
    except (InvalidSignature, ValueError):
        return False


def newer(a: str, b: str) -> bool:
    def parts(version: str) -> tuple:
        """1.0.0rc1 comes before 1.0.0."""
        numbers, rest = re.match(r"([\d.]*)(.*)", version).groups()
        return [int(n) for n in numbers.split(".") if n], not rest, [int(n) for n in re.findall(r"\d+", rest)]

    return parts(a) > parts(b)


def trusted() -> list[bytes]:
    """Public keys, one for each line in hex, that may sign releases."""
    text = os.environ.get("ASTRAFORGE_RELEASE_KEYS", "")
    keys = [bytes.fromhex(k) for k in re.findall(r"\b[0-9a-f]{64}\b", text.lower())]
    if not keys:
        raise AppError(
            "No key for releases is trusted. Set ASTRAFORGE_RELEASE_KEYS to the public key of whoever makes your releases."
        )
    return keys


def check_manifest(data: bytes, signature: str, keys: list[bytes]) -> dict:
    try:
        sign = bytes.fromhex(signature.strip())
    except ValueError:
        sign = b""
    if len(sign) != 64 or not any(_signed(k, data, sign) for k in keys):
        raise AppError("The signature is not valid, so this release is refused.")
    try:
        found = json.loads(data)
        if (
            not re.fullmatch(r"\d+\.\d+\.\d+[\w.-]{0,20}", found["version"])
            or not found["files"]
            or any(
                not re.fullmatch(r"[\w][\w.+-]{0,150}", n) or not re.fullmatch(r"[0-9a-f]{64}", h)
                for n, h in found["files"].items()
            )
        ):
            raise ValueError
        if found.get("deadline"):
            datetime.date.fromisoformat(found["deadline"])
        return {
            "version": found["version"],
            "files": found["files"],
            "security": bool(found.get("security")),
            "deadline": found.get("deadline") or "",
            "notes": str(found.get("notes") or "")[:2000],
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        raise AppError("The list of this release is not complete, so it is refused.") from None


def check_folder(folder: Path, keys: list[bytes], now: str = __version__) -> dict:
    """The check before an installation. Every file in the folder has to be on the signed list, with the same content."""
    try:
        data, signature = (
            (folder / "release.json").read_bytes(),
            (folder / "release.json.sig").read_text(encoding="ascii"),
        )
    except (OSError, UnicodeDecodeError):
        raise AppError("release.json or its signature is missing, so this release is refused.") from None
    found = check_manifest(data, signature, keys)
    here = {p.name for p in folder.iterdir()} - {"release.json", "release.json.sig"}
    if here != set(found["files"]):
        raise AppError(
            "Files are missing or do not belong to this release: " + ", ".join(sorted(here ^ set(found["files"]))[:5])
        )
    for name, digest in found["files"].items():
        if (folder / name).is_symlink() or hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest:
            raise AppError(f"{name} was changed, so this release is refused.")
    if newer(now, found["version"]):
        raise AppError(f"Version {found['version']} is older than the installed version {now}, so it is refused.")
    return found


def command(what: str, folder: Path) -> int:
    """astraforge release key|sign|check FOLDER"""
    if what == "key":
        path = folder / "release-key"
        if path.exists():
            raise AppError(f"{path} exists already.")
        made = _library().Ed25519PrivateKey.generate()
        folder.mkdir(parents=True, exist_ok=True)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            file.write(made.private_bytes_raw().hex())
        print(
            f"Private key: {path}\nKeep it offline and never put it into a repository.\nPublic key for ASTRAFORGE_RELEASE_KEYS:\n{made.public_key().public_bytes_raw().hex()}"
        )
        return 0
    if what == "sign":
        key = os.environ.get("ASTRAFORGE_RELEASE_PRIVATE_KEY", "").strip()
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise AppError("Set ASTRAFORGE_RELEASE_PRIVATE_KEY for this one command.")
        about = (
            json.loads((folder / "release.json").read_text(encoding="utf-8"))
            if (folder / "release.json").exists()
            else {"version": __version__}
        )
        files = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.iterdir())
            if p.is_file() and p.name not in ("release.json", "release.json.sig")
        }
        data = json.dumps({**about, "files": files}, indent=1, sort_keys=True).encode()
        (folder / "release.json").write_bytes(data)
        (folder / "release.json.sig").write_text(
            _library().Ed25519PrivateKey.from_private_bytes(bytes.fromhex(key)).sign(data).hex() + "\n",
            encoding="ascii",
        )
        print(f"Signed {len(files)} files of version {about['version']}.")
        return 0
    try:
        found = check_folder(folder, trusted())
    except AppError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(
        f"Version {found['version']} is signed and complete."
        + (f" It fixes a security problem. Install it before {found['deadline']}." if found["security"] else "")
    )
    return 0
