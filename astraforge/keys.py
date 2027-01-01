# SPDX-License-Identifier: AGPL-3.0-only
"""Key protection for the server edition.

Each secret is encrypted with its own data key (AES-256-GCM). A master key, which never enters the database,
encrypts the data keys. A copy of the database alone therefore reveals nothing.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import stat
import sys
import tempfile
import threading
from pathlib import Path
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

FORMAT = 1
NONCE = 12


class KeyProblem(Exception):
    """A secret cannot be opened, or the master key is not usable."""


class MasterKeys(Protocol):
    def active(self) -> str: ...
    def wrap(self, name: str, data: bytes, bound: bytes) -> bytes: ...
    def unwrap(self, name: str, data: bytes, bound: bytes) -> bytes: ...


def encrypt(key: bytes, data: bytes, bound: bytes) -> bytes:
    nonce = secrets.token_bytes(NONCE)
    return nonce + AESGCM(key).encrypt(nonce, data, bound)


def decrypt(key: bytes, data: bytes, bound: bytes) -> bytes:
    try:
        return AESGCM(key).decrypt(data[:NONCE], data[NONCE:], bound)
    except (InvalidTag, ValueError):
        raise KeyProblem("A saved key was changed or belongs to another master key.") from None


class FileKeys:
    """Master keys in one protected file. The file is read again when it changes, so rotation needs no restart."""

    def __init__(self, path: Path):
        self.path, self.lock, self.stamp = path, threading.Lock(), None
        self.keys: dict[str, bytes] = {}
        self.current = ""
        self._load()

    @staticmethod
    def create(path: Path) -> None:
        if path.exists():
            raise KeyProblem(
                f"{path} already exists. Losing a master key loses every saved key, so it is never replaced."
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        name = secrets.token_hex(6)
        FileKeys._write(path, {name: secrets.token_bytes(32)}, name)

    @staticmethod
    def _write(path: Path, keys: dict[str, bytes], active: str) -> None:
        text = json.dumps(
            {"active": active, "keys": {n: base64.b64encode(k).decode() for n, k in keys.items()}}, indent=1
        )
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name)  # created for this account only
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                file.write(text)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def _load(self) -> None:
        with self.lock:
            try:
                info = self.path.stat()
                stamp = (info.st_mtime_ns, info.st_size, info.st_ino)
                if stamp == self.stamp:
                    return
                if sys.platform != "win32" and info.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
                    raise KeyProblem(
                        f"Other accounts can read {self.path}. Allow only the AstraForge account, for example with chmod 600."
                    )
                found = json.loads(self.path.read_text(encoding="utf-8"))
                keys = {n: base64.b64decode(k, validate=True) for n, k in found["keys"].items()}
                if found["active"] not in keys or any(len(k) != 32 for k in keys.values()):
                    raise ValueError
            except OSError:
                raise KeyProblem(f"The master key file {self.path} cannot be read.") from None
            except (ValueError, KeyError, TypeError, AttributeError):
                raise KeyProblem(f"The master key file {self.path} is damaged. Restore it from its backup.") from None
            self.keys, self.current, self.stamp = keys, found["active"], stamp

    def active(self) -> str:
        self._load()
        return self.current

    def wrap(self, name: str, data: bytes, bound: bytes) -> bytes:
        return encrypt(self._key(name), data, bound)

    def unwrap(self, name: str, data: bytes, bound: bytes) -> bytes:
        return decrypt(self._key(name), data, bound)

    def _key(self, name: str) -> bytes:
        if name not in self.keys:
            self._load()
        if name not in self.keys:
            raise KeyProblem("The master key for a saved key is missing. Restore the key file from its backup.")
        return self.keys[name]

    def add(self) -> str:
        """Makes a new active key and keeps the old ones."""
        self._load()
        name = secrets.token_hex(6)
        self._write(self.path, {**self.keys, name: secrets.token_bytes(32)}, name)
        self._load()
        return name

    def forget(self, used: set[str]) -> list[str]:
        """Removes master keys that no secret uses."""
        self._load()
        old = [n for n in self.keys if n not in used and n != self.current]
        if old:
            self._write(self.path, {n: k for n, k in self.keys.items() if n not in old}, self.current)
            self._load()
        return old


class Envelope:
    """Seals one secret for one place, so that copying a row to another place does not work."""

    label = "envelope"

    def __init__(self, master: MasterKeys):
        self.master = master

    def seal(self, ref: str, data: bytes) -> bytes:
        name, key = self.master.active(), secrets.token_bytes(32)
        wrapped = self.master.wrap(name, key, self._bound(ref, name))
        return (
            b"E"
            + json.dumps(
                {
                    "v": FORMAT,
                    "master": name,
                    "key": base64.b64encode(wrapped).decode(),
                    "data": base64.b64encode(encrypt(key, data, self._bound(ref, name))).decode(),
                }
            ).encode()
        )

    def open(self, ref: str, blob: bytes) -> bytes:
        if blob[:1] != b"E":
            raise KeyProblem("A saved key is not encrypted yet. Run: astraforge keys rotate")
        try:
            box = json.loads(blob[1:])
            if box["v"] != FORMAT:
                raise ValueError
            bound = self._bound(ref, box["master"])
            return decrypt(
                self.master.unwrap(box["master"], base64.b64decode(box["key"]), bound),
                base64.b64decode(box["data"]),
                bound,
            )
        except (ValueError, KeyError, TypeError):
            raise KeyProblem("A saved key is damaged.") from None

    def master_of(self, blob: bytes) -> str | None:
        return json.loads(blob[1:])["master"] if blob[:1] == b"E" else None

    # -- files. Their content can lie elsewhere, so it is kept apart from its key. A new master key changes only the small part --------
    def file_key(self, ref: str) -> str:
        """A new data key for one file, wrapped with the master key."""
        name = self.master.active()
        return json.dumps(
            {
                "v": FORMAT,
                "master": name,
                "key": base64.b64encode(
                    self.master.wrap(name, secrets.token_bytes(32), self._bound(ref, name))
                ).decode(),
            }
        )

    def _file_key(self, ref: str, header: str) -> bytes:
        try:
            box = json.loads(header)
            if box["v"] != FORMAT:
                raise ValueError
            return self.master.unwrap(box["master"], base64.b64decode(box["key"]), self._bound(ref, box["master"]))
        except (ValueError, KeyError, TypeError):
            raise KeyProblem("The key of a file is damaged.") from None

    def seal_file(self, ref: str, header: str, data: bytes) -> bytes:
        return encrypt(self._file_key(ref, header), data, self._bound(ref, "file"))

    def open_file(self, ref: str, header: str, data: bytes) -> bytes:
        return decrypt(self._file_key(ref, header), data, self._bound(ref, "file"))

    def rewrap_file(self, ref: str, header: str) -> str | None:
        """The same data key under the active master key, or None when it is there already."""
        name = self.master.active()
        if json.loads(header)["master"] == name:
            return None
        return json.dumps(
            {
                "v": FORMAT,
                "master": name,
                "key": base64.b64encode(
                    self.master.wrap(name, self._file_key(ref, header), self._bound(ref, name))
                ).decode(),
            }
        )

    @staticmethod
    def _bound(ref: str, master: str) -> bytes:
        return json.dumps(["astraforge", FORMAT, ref, master]).encode()
