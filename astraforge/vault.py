# SPDX-License-Identifier: AGPL-3.0-only
"""Protects saved keys in the personal edition. The server edition uses keys.py.

Windows: encrypted with DPAPI, so only the same Windows account on the same PC can read them.
Other systems: Python has no built-in system keychain, so keys rely on file permissions (0600).
"""

from __future__ import annotations

import base64
import json
import sys

from . import access
from .db import Database, new_id
from .errors import AppError


def _dpapi(data: bytes, encrypt: bool) -> bytes:  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    function = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    function.argtypes = [
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(Blob),
    ]
    function.restype = wintypes.BOOL
    buffer = ctypes.create_string_buffer(data, len(data))
    source, target = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), Blob()
    ui_forbidden = 0x1
    if not function(ctypes.byref(source), None, None, None, None, ui_forbidden, ctypes.byref(target)):
        raise OSError(ctypes.get_last_error(), "Windows could not protect or read the saved key.")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel32.LocalFree(target.data)


class PersonalProtector:
    """Windows account encryption, or file permissions where Python has nothing better."""

    label = "windows-account" if sys.platform == "win32" else "file-permissions"

    def seal(self, ref: str, data: bytes) -> bytes:
        return b"D" + _dpapi(data, True) if sys.platform == "win32" else b"P" + base64.b64encode(data)

    def open(self, ref: str, blob: bytes) -> bytes:
        if blob[:1] == b"P":
            return base64.b64decode(blob[1:])
        if blob[:1] != b"D" or sys.platform != "win32":
            raise OSError("These keys were saved somewhere else and cannot be read here.")
        return _dpapi(blob[1:], False)


class Vault:
    def __init__(self, db: Database, protector=None):
        self.db, self.protector = db, protector or PersonalProtector()

    @property
    def protection(self) -> str:
        return self.protector.label

    def put(self, values: dict, ref: str | None = None) -> str:
        ref = ref or new_id()
        blob = self.protector.seal(ref, json.dumps(values).encode())
        with self.db.write() as db:
            db.execute("INSERT INTO secrets VALUES(?,?) ON CONFLICT(ref) DO UPDATE SET blob=excluded.blob", (ref, blob))
        return ref

    def get(self, ref: str | None) -> dict:
        row = self.db.one("SELECT blob FROM secrets WHERE ref=?", ref) if ref else None
        if not row:
            return {}
        try:
            return json.loads(self.protector.open(ref, bytes(row["blob"])))
        except Exception as exc:
            print(
                f"Saved key {ref}: {type(exc).__name__}: {exc}", file=sys.stderr
            )  # our own words, see keys.py and above
            raise AppError("A saved key cannot be read. Enter it again, or ask your administrator.") from None

    def drop(self, ref: str | None) -> None:
        if ref:
            with self.db.write() as db:
                db.execute("DELETE FROM secrets WHERE ref=?", (ref,))

    def rewrap(self) -> int:
        """Seals every secret again with the active master key. Safe while the app runs and safe to repeat."""
        active, changed = self.protector.master.active(), 0
        for row in self.db.rows("SELECT ref FROM secrets"):
            blob = self.db.one("SELECT blob FROM secrets WHERE ref=?", row["ref"])
            if not blob or self.protector.master_of(old := bytes(blob["blob"])) == active:
                continue
            plain = (
                PersonalProtector().open(row["ref"], old) if old[:1] == b"P" else self.protector.open(row["ref"], old)
            )
            sealed = self.protector.seal(row["ref"], plain)
            with self.db.write() as db:  # skipped if someone saved a newer value in between
                changed += db.execute(
                    "UPDATE secrets SET blob=? WHERE ref=? AND blob=?", (sealed, row["ref"], old)
                ).rowcount
        with access.acting_as(
            access.SYSTEM
        ):  # the keys of files that lie outside the database. Their content stays as it is
            for row in self.db.rows("SELECT id,sealed FROM stored WHERE sealed<>''"):
                if new := self.protector.rewrap_file("file:" + row["id"], row["sealed"].lstrip("?")):
                    with self.db.write() as db:
                        changed += db.execute(
                            "UPDATE stored SET sealed=? WHERE id=? AND sealed=?",
                            ("?" * row["sealed"].startswith("?") + new, row["id"], row["sealed"]),
                        ).rowcount
        return changed

    def masters_in_use(self) -> set[str]:
        with access.acting_as(access.SYSTEM):
            files = {
                json.loads(r["sealed"].lstrip("?"))["master"]
                for r in self.db.rows("SELECT sealed FROM stored WHERE sealed<>''")
            }
        return files | {
            self.protector.master_of(bytes(r["blob"])) for r in self.db.rows("SELECT blob FROM secrets")
        } - {None}
