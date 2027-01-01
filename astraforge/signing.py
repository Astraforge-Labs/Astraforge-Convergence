# SPDX-License-Identifier: AGPL-3.0-only
"""Signs results, so that nobody can change them afterwards without notice.

The server edition signs with Ed25519: anyone with the public key can check it, for example with OpenSSL.
The personal edition has no packages, so it uses a keyed hash that only this copy of AstraForge can check.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets

from .db import Database
from .vault import Vault

REF = "signing-key"


class Signer:
    def __init__(self, db: Database, vault: Vault):
        self.db, self.vault = db, vault

    def _key(self) -> str:
        found = self.vault.get(REF)
        if not found:
            blob = self.vault.protector.seal(REF, json.dumps({"key": secrets.token_hex(32)}).encode())
            with self.db.write() as db:  # the first server wins
                db.execute("INSERT INTO secrets VALUES(?,?) ON CONFLICT(ref) DO NOTHING", (REF, blob))
            found = self.vault.get(REF)
        return found["key"]

    def _private(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(self._key()))

    def sign(self, data: bytes) -> str:
        if self.db.shared:
            return "ed25519:" + base64.b64encode(self._private().sign(data)).decode()
        return "keyed:" + hmac.new(bytes.fromhex(self._key()), data, hashlib.sha256).hexdigest()

    def valid(self, data: bytes, signature: str) -> bool:
        kind, _, value = signature.partition(":")
        if kind == "keyed":
            return hmac.compare_digest(hmac.new(bytes.fromhex(self._key()), data, hashlib.sha256).hexdigest(), value)
        if kind != "ed25519" or not self.db.shared:
            return False
        from cryptography.exceptions import InvalidSignature

        try:
            self._private().public_key().verify(base64.b64decode(value), data)
            return True
        except (InvalidSignature, ValueError):
            return False

    def public_key(self) -> str:
        """PEM, or nothing in the personal edition."""
        if not self.db.shared:
            return ""
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        return self._private().public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()


def plain(value) -> bytes:
    """The same bytes for the same content."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
