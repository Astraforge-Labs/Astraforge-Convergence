# SPDX-License-Identifier: AGPL-3.0-only
import base64
import json
import tempfile
import time
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from astraforge.errors import AppError
from astraforge.vault import Vault
from tests.support import AppCase


class Azure:
    """Key Vault with real RSA keys, one for each version."""

    address = "azure:https://v.vault.azure.net/keys/astraforge"

    def __init__(self):
        self.keys, self.down, self.calls, self.token = {}, False, [], "t1"
        self.new()

    def new(self):
        from cryptography.hazmat.primitives.asymmetric import rsa

        self.keys[f"v{len(self.keys) + 1}"] = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def __call__(self, r):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        if r["host"] == "login.microsoftonline.com":
            return 200, {"access_token": self.token, "expires_in": 3600}
        self.calls.append(r["path"])
        if self.down:
            return 503, {}
        if r["headers"]["Authorization"] != "Bearer " + self.token:
            return 401, {}
        steps = r["path"].split("?")[0].split("/")[3:]
        if not steps:
            return 200, {"key": {"kid": f"https://v.vault.azure.net/keys/astraforge/{list(self.keys)[-1]}"}}
        if steps == ["rotate"]:
            self.new()
            return 200, {}
        key, value = self.keys[steps[0]], base64.urlsafe_b64decode(r["json"]["value"] + "==")
        how = padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None)
        done = key.public_key().encrypt(value, how) if steps[1] == "wrapkey" else key.decrypt(value, how)
        return 200, {"kid": "x", "value": base64.urlsafe_b64encode(done).decode().rstrip("=")}


class HashiCorp:
    address = "hashicorp:https://vault.example.com:8200/transit/astraforge"

    def __init__(self):
        self.keys, self.down, self.calls, self.token, self.sign_ins = {}, False, [], "t1", 0
        self.new()

    def new(self):
        import secrets

        self.keys[len(self.keys) + 1] = secrets.token_bytes(32)

    def __call__(self, r):
        from astraforge.keys import KeyProblem, decrypt, encrypt

        self.calls.append(r["path"])
        if self.down:
            return 503, {}
        if r["path"] == "/v1/auth/approle/login":
            self.sign_ins += 1
            return 200, {"auth": {"client_token": self.token, "lease_duration": 3600}}
        if r["headers"]["X-Vault-Token"] != self.token:
            return 403, {}
        what, data = r["path"].split("/")[3], r["json"]
        if what == "keys" and r["method"] == "GET":
            return 200, {"data": {"latest_version": max(self.keys)}}
        if what == "keys":
            self.new()
            return 200, {}
        bound = base64.b64decode(data["associated_data"])
        if what == "encrypt":
            return 200, {
                "data": {
                    "ciphertext": f"vault:v{data['key_version']}:"
                    + base64.b64encode(
                        encrypt(self.keys[data["key_version"]], base64.b64decode(data["plaintext"]), bound)
                    ).decode()
                }
            }
        _, version, text = data["ciphertext"].split(":")
        try:
            return 200, {
                "data": {
                    "plaintext": base64.b64encode(
                        decrypt(self.keys[int(version[1:])], base64.b64decode(text), bound)
                    ).decode()
                }
            }
        except KeyProblem:
            return 400, {}


class Cases:
    service: type

    def setUp(self):
        super().setUp()
        from astraforge import keys, keyservice

        self.module, self.keys = keyservice, keys
        self.remote = self.service()
        self.online(self.remote)
        env = {
            "AZURE_TENANT_ID": "tenant",
            "AZURE_CLIENT_ID": "c",
            "AZURE_CLIENT_SECRET": "s",
            "VAULT_ROLE_ID": "r",
            "VAULT_SECRET_ID": "s",
        }
        fake = patch.dict("os.environ", env)
        fake.start()
        self.addCleanup(fake.stop)

    def open(self, older=None):
        return Vault(self.app.db, self.keys.Envelope(self.module.open_service(self.remote.address, older)))

    def test_seal_open_and_rotate(self):
        vault = self.open()
        first = vault.put({"token": "the-secret"})
        blob = bytes(self.app.db.one("SELECT blob FROM secrets WHERE ref=?", first)["blob"])
        self.assertNotIn(b"the-secret", blob)
        self.assertEqual(self.open().get(first), {"token": "the-secret"})
        old = vault.protector.master_of(blob)
        self.assertNotEqual(vault.protector.master.add(), old)
        self.assertEqual(self.open().get(first), {"token": "the-secret"})  # an older version still opens
        self.assertGreaterEqual(vault.rewrap(), 1)
        self.assertNotIn(old, vault.masters_in_use())
        self.assertEqual(self.open().get(first), {"token": "the-secret"})

    def test_a_blob_from_another_place_is_refused(self):
        vault = self.open()
        one, two = vault.put({"token": "a"}), vault.put({"token": "b"})
        with self.app.db.write() as db:
            db.execute("UPDATE secrets SET blob=(SELECT blob FROM secrets WHERE ref=?) WHERE ref=?", (one, two))
        with self.assertRaises(AppError):
            self.open().get(two)

    def test_an_outage_is_bridged_for_a_short_time_and_then_recovers(self):
        vault = self.open()
        used, unused = vault.put({"token": "a"}), vault.put({"token": "b"})
        vault = self.open()
        vault.get(used)
        self.remote.down = True
        self.assertEqual(vault.get(used), {"token": "a"})
        with self.assertRaisesRegex(AppError, "cannot be read"):
            vault.get(unused)
        self.assertIn("error", vault.protector.master.problem[1])
        later = time.time() + 400
        with patch("astraforge.keyservice.time.time", side_effect=lambda: later), self.assertRaises(AppError):
            vault.get(used)
        self.remote.down = False
        self.assertEqual(vault.get(unused), {"token": "b"})
        self.assertIsNone(vault.protector.master.problem)

    def test_repeated_reads_do_not_ask_each_time(self):
        vault = self.open()
        ref = vault.put({"token": "a"})
        before = len(self.remote.calls)
        for _ in range(20):
            vault.get(ref)
        self.assertEqual(len(self.remote.calls), before)

    def test_a_token_that_ended_early_is_replaced(self):
        vault = self.open()
        ref = vault.put({"token": "a"})
        self.remote.token = "t2"
        vault.protector.master.kept.clear()
        self.assertEqual(vault.get(ref), {"token": "a"})

    def test_moving_from_a_key_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "keys.json"
            self.keys.FileKeys.create(path)
            file = self.keys.FileKeys(path)
            ref = Vault(self.app.db, self.keys.Envelope(file)).put({"token": "a"})
            with self.assertRaises(AppError):
                self.open().get(ref)
            vault = self.open(file)
            self.assertEqual(vault.get(ref), {"token": "a"})
            vault.rewrap()
        self.assertEqual(self.open().get(ref), {"token": "a"})


NEEDS = unittest.skipUnless(find_spec("cryptography"), "needs the server packages")


@NEEDS
class AzureTests(Cases, AppCase):
    service = Azure

    def test_managed_identity(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                seen.append((self.path, self.headers["X-IDENTITY-HEADER"]))
                body = json.dumps({"access_token": "from-identity", "expires_in": "3599"}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        local = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=local.serve_forever, daemon=True).start()
        self.addCleanup(local.server_close)
        self.addCleanup(local.shutdown)
        identity = self.module.AzureIdentity(
            {
                "IDENTITY_ENDPOINT": f"http://127.0.0.1:{local.server_port}/msi/token",
                "IDENTITY_HEADER": "h",
                "AZURE_CLIENT_ID": "id",
            }
        )
        self.assertEqual([identity.header(), identity.header()], [{"Authorization": "Bearer from-identity"}] * 2)
        self.assertEqual(len(seen), 1)
        self.assertIn("client_id=id", seen[0][0])


@NEEDS
class HashiCorpTests(Cases, AppCase):
    service = HashiCorp


@NEEDS
class AddressTests(unittest.TestCase):
    def test_wrong_addresses(self):
        from astraforge.keys import KeyProblem
        from astraforge.keyservice import open_service

        for address in (
            "x",
            "azure:http://v.vault.azure.net/keys/a",
            "azure:https://v.vault.azure.net/secrets/a",
            "azure:https://v.vault.azure.net/keys/a/v1",
            "hashicorp:http://v/transit/a",
            "hashicorp:https://v/transit",
        ):
            with self.subTest(address), self.assertRaises(KeyProblem):
                open_service(address)


if __name__ == "__main__":
    unittest.main()
