# SPDX-License-Identifier: AGPL-3.0-only
"""The record of a release for auditors, and reviews of access."""

from tests.modules import need

need("evidence")

import hashlib
import io
import json
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

from astraforge import access
from astraforge.errors import AppError, Conflict, Forbidden, NotFound
from astraforge.modules.evidence import record
from tests.test_security import A, Base, ReleaseCase, sarif


class EvidenceTests(ReleaseCase):
    def test_evidence_can_be_checked_without_astraforge(self):
        self.call(self.lead, "POST", "/api/projects", {"name": "Payments", "code": "PAY"})
        project = (
            self.app.db.one("SELECT id FROM projects")["id"]
            if not self.app.db.shared
            else self.call(self.lead, "GET", "/api/projects")[0]["id"]
        )
        self.call(self.lead, "POST", f"/api/projects/{project}/tasks", {"title": "Faster payments"})
        self.good()
        change = self.call(
            self.dev,
            "POST",
            "/api/changes",
            {"kind": "access", "repo": "o/r", "commit": A, "title": "PAY-1 access", "note": "Omar reads logs"},
        )["id"]
        self.call(self.lead, "POST", f"/api/changes/{change}/decide", {"yes": True})
        self.scan(sarif(), commit=A)
        self.ship(self.test)
        release = self.ship(self.live)
        self.assertEqual(
            {p["name"]: p["current"]["version"] for p in self.call(self.dev, "GET", "/api/releases")["environments"]},
            {"Test": "1.0", "Production": "1.0"},
        )
        self.assertEqual(
            [
                self.shown(release)["mine"],
                next(r for r in self.call(self.lead, "GET", "/api/releases")["releases"] if r["id"] == release)["mine"],
            ],
            [False, True],
        )
        self.app.history.seal()
        auditor = self.person("Ada", ("auditor", self.red))
        shown = self.call(auditor, "GET", f"/api/evidence/{release}")
        missing = {c["id"] for c in shown["controls"] if not c["found"]}
        self.assertEqual(missing, {"AF-08"})
        with self.assertRaises(NotFound):
            self.call(self.other, "GET", f"/api/evidence/{release}")
        with self.assertRaises(Forbidden):
            self.call(self.dev, "GET", f"/api/evidence/{release}")
        package = self.call(auditor, "POST", f"/api/evidence/{release}/export")
        with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(io.BytesIO(package.body)) as archive:
            archive.extractall(folder)
            for line in (Path(folder) / "SHA256SUMS").read_text().splitlines():
                digest, name = line.split("  ")
                self.assertEqual(hashlib.sha256((Path(folder) / name).read_bytes()).hexdigest(), digest)
            record = json.loads((Path(folder) / "record.json").read_text(encoding="utf-8"))
            self.assertEqual([(t["ticket"], t["done"]) for t in record["tickets"]], [("PAY-1", False)])
            self.assertTrue(record["history"] and all(h["hash"] for h in record["history"]))
            if self.app.db.shared and shutil.which("openssl"):
                command = [
                    "openssl",
                    "pkeyutl",
                    "-verify",
                    "-pubin",
                    "-inkey",
                    "public-key.pem",
                    "-rawin",
                    "-in",
                    "SHA256SUMS",
                    "-sigfile",
                    "SHA256SUMS.sig",
                ]
                self.assertEqual(subprocess.run(command, cwd=folder, capture_output=True).returncode, 0)
                (Path(folder) / "SHA256SUMS").write_text("changed")
                self.assertNotEqual(subprocess.run(command, cwd=folder, capture_output=True).returncode, 0)

    def test_a_control_is_missing_without_its_proof(self):
        good = {
            "release": {"approvals": [{}], "approvals_needed": 1, "emergency": False, "review": ""},
            "tickets": [{}],
            "reviews": [{"state": "approved"}],
            "tests": [{"passed": 1}],
            "scans": [{}],
            "exceptions": [],
            "access_reviews": [{}],
            "history": [{"hash": "x"}],
        }
        found = lambda **more: {c["id"] for c in self.app.part("evidence").controls({**good, **more}) if not c["found"]}
        self.assertEqual(found(), set())
        cases = {
            "AF-01": {"tickets": []},
            "AF-02": {"reviews": [{"state": "asked"}]},
            "AF-03": {"tests": [{"passed": 0}]},
            "AF-04": {"release": {**good["release"], "approvals": []}},
            "AF-05": {"release": {**good["release"], "emergency": True}},
            "AF-06": {"scans": []},
            "AF-07": {"exceptions": [{"reason": "x", "until": ""}]},
            "AF-08": {"access_reviews": []},
            "AF-09": {"history": [{"hash": None}]},
        }
        for control, more in cases.items():
            with self.subTest(control):
                self.assertEqual(found(**more), {control})
        self.assertEqual(found(release={**good["release"], "approvals": [{}], "approvals_needed": 2}), {"AF-04"})

    def test_the_control_list_uses_our_own_words(self):
        text = json.dumps(record.CONTROLS)
        self.assertLess(len(text), 6000)
        self.assertFalse(re.search(r"\bshall\b|the entity|©|COSO", text))


class AccessReviewTests(Base):
    def test_a_review_of_access(self):
        review = self.call(self.lead, "POST", f"/api/teams/{self.red}/access-reviews")["id"]
        members = self.app.people.members(self.red)
        with self.assertRaisesRegex(AppError, "Decide about"):
            self.call(self.lead, "POST", f"/api/access-reviews/{review}/finish", {"decisions": []})
        said = [{"person": m["id"], "role": m["role"], "keep": m["id"] != self.ops.id} for m in members]
        self.assertEqual(
            self.call(self.lead, "POST", f"/api/access-reviews/{review}/finish", {"decisions": said}), {"removed": 1}
        )
        self.assertFalse(self.people.actor(self.ops.id).can("work.read", self.red))
        with self.assertRaises(Conflict):
            self.call(self.lead, "POST", f"/api/access-reviews/{review}/finish", {"decisions": said})
        kept = self.call(self.lead, "GET", "/api/evidence")["reviews"][0]
        self.assertEqual(
            {d["name"] for d in kept["decisions"] if "Own access" in d["note"]},
            {next(m["name"] for m in members if m["id"] == self.lead.id)},
        )

    def test_the_chat_starts_a_review_and_decides_nothing(self):
        with access.acting_as(self.lead):
            plan = self.app.plans.prepare({"do": "access.review", "team": "Red"}, {})
            self.assertEqual(plan["status"], "waiting")
            self.assertEqual(self.app.plans.yes(plan["id"])["done"], 1)
        self.assertIsNone(self.call(self.lead, "GET", "/api/evidence")["reviews"][0]["finished"])
        self.assertTrue(self.people.actor(self.ops.id).can("work.read", self.red))

    def test_an_auditor_has_an_end_date(self):
        ada = self.people.add_person("Ada", "ada@example.com")
        self.people.give(ada, "auditor", self.red, ends=time.time() + 3600)
        self.call(self.people.actor(ada), "GET", "/api/evidence")
        with patch("time.time", return_value=time.time() + 7200), self.assertRaises(Forbidden):
            self.call(self.people.actor(ada), "GET", "/api/evidence")


class CardTests(Base):
    def test_auditors_see_the_latest_releases(self):
        for role in ("auditor", "compliance"):
            with self.subTest(role):
                self.assertIn(
                    "evidence",
                    [
                        c["id"]
                        for c in self.call(self.person(f"Person {role}", (role, self.red)), "GET", "/api/home")["cards"]
                    ],
                )
        self.assertNotIn("evidence", [c["id"] for c in self.call(self.dev, "GET", "/api/home")["cards"]])


del Base, ReleaseCase
