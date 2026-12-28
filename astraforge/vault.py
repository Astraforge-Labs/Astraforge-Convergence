# SPDX-License-Identifier: AGPL-3.0-only
"""Protects saved keys.

Windows: encrypted with DPAPI, so only the same Windows account on the same PC can read them.
Other systems: Python has no built-in system keychain, so keys rely on file permissions (0600).
"""
from __future__ import annotations

import base64
import json
import sys

from .db import Database, new_id

PROTECTION = "windows-account" if sys.platform == "win32" else "file-permissions"


def _dpapi(data: bytes, encrypt: bool) -> bytes:  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    function = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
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


def _seal(data: bytes) -> bytes:
    return b"D" + _dpapi(data, True) if sys.platform == "win32" else b"P" + base64.b64encode(data)


def _open(blob: bytes) -> bytes:
    if blob[:1] == b"D":
        if sys.platform != "win32":
            raise OSError("These keys were saved on Windows and cannot be read here.")
        return _dpapi(blob[1:], False)
    return base64.b64decode(blob[1:])


class Vault:
    def __init__(self, db: Database):
        self.db = db

    def put(self, values: dict, ref: str | None = None) -> str:
        ref = ref or new_id()
        blob = _seal(json.dumps(values).encode())
        with self.db.write() as db:
            db.execute("INSERT INTO secrets VALUES(?,?) ON CONFLICT(ref) DO UPDATE SET blob=excluded.blob", (ref, blob))
        return ref

    def get(self, ref: str | None) -> dict:
        row = self.db.one("SELECT blob FROM secrets WHERE ref=?", ref) if ref else None
        if not row:
            return {}
        try:
            return json.loads(_open(row["blob"]))
        except OSError:
            from .errors import AppError
            raise AppError("The saved key cannot be read on this Windows account. Enter it again.") from None

    def drop(self, ref: str | None) -> None:
        if ref:
            with self.db.write() as db:
                db.execute("DELETE FROM secrets WHERE ref=?", (ref,))
