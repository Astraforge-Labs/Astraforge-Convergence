# SPDX-License-Identifier: AGPL-3.0-only
import json
import os
import re
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from astraforge import server
from astraforge.errors import AppError
from astraforge.vault import Vault
from tests.support import AppCase


@unittest.skipUnless(find_spec("cryptography"), "needs the server packages")
class EnvelopeTests(AppCase):
    def setUp(self):
        super().setUp()
        from astraforge import keys

        self.keys = keys
        self.path = Path(self.folder.name) / "test-master.json"
        keys.FileKeys.create(self.path)
        self.master = keys.FileKeys(self.path)
        self.vault = Vault(self.app.db, keys.Envelope(self.master))

    def blob(self, ref):
        return bytes(self.app.db.one("SELECT blob FROM secrets WHERE ref=?", ref)["blob"])

    def store(self, ref, blob):
        with self.app.db.write() as db:
            db.execute("UPDATE secrets SET blob=? WHERE ref=?", (blob, ref))

    def test_the_database_alone_reveals_nothing(self):
        ref = self.vault.put({"token": "very-secret-value"})
        self.assertEqual(self.vault.get(ref), {"token": "very-secret-value"})
        stored = self.blob(ref)
        self.assertNotIn(b"very-secret", stored)
        for key in self.master.keys.values():
            self.assertNotIn(key.hex().encode(), stored.hex().encode())
        again = self.vault.put({"token": "very-secret-value"})
        self.assertNotEqual(json.loads(stored[1:])["data"], json.loads(self.blob(again)[1:])["data"])

    def test_changed_moved_or_foreign_data_is_refused(self):
        ref, other = self.vault.put({"token": "a"}), self.vault.put({"token": "b"})
        good = self.blob(ref)
        box = json.loads(good[1:])
        flip = lambda text: ("B" if text[20] == "A" else "A").join((text[:20], text[21:]))
        bad = [good[:-9], b"E{}", b"", b"X" + good[1:], self.blob(other)] + [
            b"E" + json.dumps({**box, name: flip(box[name])}).encode() for name in ("key", "data")
        ]
        for blob in bad:
            with self.subTest(blob[:30]):
                self.store(ref, blob)
                with self.assertRaisesRegex(AppError, "cannot be read"):
                    self.vault.get(ref)
        self.store(ref, good)
        self.assertEqual(self.vault.get(ref), {"token": "a"})

    def test_rotation_while_another_server_runs(self):
        running = Vault(self.app.db, self.keys.Envelope(self.keys.FileKeys(self.path)))  # its own view of the file
        refs = [self.vault.put({"n": n}) for n in range(5)]
        old = self.master.active()
        self.master.add()
        self.assertEqual([running.get(r) for r in refs], [{"n": n} for n in range(5)])
        late = running.put({"n": "late"})  # already uses the new key
        self.assertEqual(self.vault.rewrap(), 5)
        self.assertEqual(self.vault.rewrap(), 0)
        self.assertEqual([running.get(r) for r in [*refs, late]], [*({"n": n} for n in range(5)), {"n": "late"}])
        self.assertEqual(self.vault.masters_in_use(), {self.master.active()})
        self.assertEqual(self.master.forget(self.vault.masters_in_use()), [old])
        self.assertEqual(running.get(refs[0]), {"n": 0})

    def test_a_master_key_in_use_is_never_removed(self):
        self.vault.put({"n": 1})
        self.master.add()
        self.assertEqual(self.master.forget(self.vault.masters_in_use()), [])

    def test_a_value_saved_during_rotation_is_kept(self):
        ref = self.vault.put({"n": "old"})
        self.master.add()
        seal = self.vault.protector.seal

        def seal_late(which, data):  # someone saves a new value at the worst moment
            self.vault.protector.seal = seal
            self.vault.put({"n": "new"}, ref)
            return seal(which, data)

        self.vault.protector.seal = seal_late
        self.assertEqual(self.vault.rewrap(), 0)
        self.assertEqual(self.vault.get(ref), {"n": "new"})

    def test_keys_from_before_encryption_are_sealed(self):
        ref = self.vault.put({})
        self.store(ref, b"P" + b"eyJuIjogMX0=")
        with self.assertRaises(AppError):
            self.vault.get(ref)
        self.assertEqual(self.vault.rewrap(), 1)
        self.assertEqual(self.vault.get(ref), {"n": 1})

    def test_the_key_file_is_protected_and_never_replaced(self):
        with self.assertRaisesRegex(self.keys.KeyProblem, "already exists"):
            self.keys.FileKeys.create(self.path)
        self.assertNotIn(re.search(r'"([\w+/]{43}=)"', self.path.read_text())[1], repr(self.master) + repr(self.vault))
        if sys.platform != "win32":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.path.chmod(0o644)
            with self.assertRaisesRegex(self.keys.KeyProblem, "Other accounts"):
                self.keys.FileKeys(self.path)

    def test_a_missing_or_damaged_file_gives_a_clear_reason(self):
        with tempfile.TemporaryDirectory() as folder:
            for text in (None, "", "{}", '{"active":"a","keys":{"a":"c2hvcnQ="}}', "[]"):
                path = Path(folder) / "k.json"
                if text is not None:
                    path.write_text(text, encoding="utf-8")
                    os.chmod(path, 0o600)
                with self.subTest(text), self.assertRaisesRegex(self.keys.KeyProblem, "cannot be read|damaged"):
                    self.keys.FileKeys(path)


class NoKeyLeavesTests(AppCase):
    def test_no_route_returns_a_saved_key(self):
        from astraforge import access

        self.add_model(key="PLANTED-KEY")
        connection = self.app.connectors.save("github", "", {"token": "PLANTED-KEY"})["id"]
        model = self.app.models.list()[0]["id"]
        self.app.port = 7320
        for r in server.ROUTES:
            if r.method != "GET":
                continue
            for name in (connection, model):
                try:
                    answer = server.dispatch(self.app, access.LOCAL_PERSON, "GET", r.path.replace("<id>", name), {})
                except (AppError, KeyError) as exc:
                    answer = str(exc)
                self.assertNotIn("PLANTED", json.dumps(answer), r.path)
