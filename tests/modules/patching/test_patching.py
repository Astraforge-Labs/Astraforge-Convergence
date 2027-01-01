# SPDX-License-Identifier: AGPL-3.0-only
"""Patching. deps.dev, osv.dev, endoflife.date, CISA and the code host are stand-ins, so this says nothing about the real services."""

import datetime
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

from tests.modules import need

need("patching")

from astraforge import __version__, access  # noqa: E402
from astraforge.errors import AppError, NotFound, ServiceError  # noqa: E402
from astraforge.modules.patching import KITS, service, sources  # noqa: E402
from tests.test_coding import CodeCase  # noqa: E402

NOW = datetime.date(2027, 3, 10)
KITS_AT = Path(service.__file__).parent / "kits"
REPORT = {
    "system": "ubuntu",
    "version": "22.04",
    "label": "Ubuntu 22.04 LTS",
    "restart": True,
    "software": [{"product": "postgresql", "version": "12.4"}, {"product": "<script>", "version": "1"}],
    "updates": [
        {"name": "openssl", "now": "3.0.2-0ubuntu1", "to": "3.0.2-0ubuntu1.18", "security": True},
        {"name": "vim<b>", "now": "8.2", "to": "8.3", "security": False},
    ],
}


def out(**given):
    return [{"version": v, "published": at, "deprecated": v in given.get("bad", ())} for v, at in given["all"].items()]


class RecommendTests(unittest.TestCase):
    def test_the_newest_of_the_same_line_that_is_a_few_days_old(self):
        versions = out(
            all={
                "2.1.0": "2026-01-01",
                "2.3.0": "2027-01-01",
                "2.4.0": "2027-03-09",
                "2.3.9": "2027-02-01",
                "2.9.0rc1": "2027-01-01",
                "3.0.0": "2027-02-02",
                "2.3.5": "2027-01-15",
            },
            bad=("2.3.9",),
        )
        self.assertEqual(
            sources.recommend("2.1.0", versions, NOW),
            {"better": "2.3.5", "better_date": "2027-01-15", "newest": "3.0.0", "newest_date": "2027-02-02"},
        )
        self.assertEqual(sources.recommend("3.0.0", versions, NOW)["better"], "")
        self.assertEqual(
            sources.recommend("0.4.1", out(all={"0.4.3": "2026-01-01", "0.5.0": "2026-01-01"}), NOW)["better"], "0.4.3"
        )
        self.assertEqual(
            sources.recommend("v1.2.0", out(all={"v1.10.0": "2026-01-01", "v1.9.0": "2026-01-01"}), NOW)["better"],
            "v1.10.0",
        )
        self.assertEqual(sources.recommend("latest", versions, NOW)["better"], "")

    def test_libraries_from_each_kind_of_file(self):
        files = {
            "requirements.txt": "Flask_Cors==3.0.1\nrequests>=2\n# x==1\nuvicorn[standard]==0.20.0 ; python_version>'3'\n",
            "web/package.json": json.dumps(
                {"dependencies": {"react": "^18.0.0", "left": "1.0.0"}, "devDependencies": {"vite": "~5.0.0"}}
            ),
            "web/package-lock.json": json.dumps(
                {"packages": {"node_modules/react": {"version": "18.2.0"}, "node_modules/deep": {"version": "1.0.0"}}}
            ),
            "go.mod": "module x\nrequire (\n\tgithub.com/a/b v1.2.3\n\tgolang.org/x/net v0.1.0 // indirect\n)\n",
            "app/App.csproj": '<PackageReference Include="Newtonsoft.Json" Version="12.0.1" />',
            "pom.xml": "<dependency><groupId>org.a</groupId><artifactId>b</artifactId><version>1.2</version></dependency>",
            "bad/package.json": "{",
            "x.py": "a==1",
        }
        self.assertEqual(
            {(i["ecosystem"], i["name"], i["version"]) for i in sources.libraries(files)},
            {
                ("PyPI", "flask-cors", "3.0.1"),
                ("PyPI", "uvicorn", "0.20.0"),
                ("npm", "react", "18.2.0"),
                ("npm", "left", "1.0.0"),
                ("Go", "github.com/a/b", "v1.2.3"),
                ("NuGet", "newtonsoft.json", "12.0.1"),
                ("Maven", "org.a:b", "1.2"),
            },
        )


class PatchCase(CodeCase):
    def setUp(self):
        super().setUp()
        self.patching = self.app.part("patching")
        self.remote.files = {
            "requirements.txt": "flask==2.1.0\nrequests==2.30.0\n",
            "package.json": '{"dependencies": {"react": "18.0.0"}}',
        }
        self.down, self.outside = set(), []
        self.attacked = [
            {
                "cveID": f"CVE-2020-{n:04}",
                "vulnerabilityName": "Old",
                "dateAdded": "2021-01-01",
                "dueDate": "2021-02-01",
                "knownRansomwareCampaignUse": "Unknown",
            }
            for n in range(1000, 1120)
        ]
        self.releases = {
            "flask": {"2.1.0": "2022-01-01", "2.3.3": "2023-08-01", "3.0.0": "2024-01-01"},
            "requests": {"2.30.0": "2023-05-01"},
            "react": {"18.0.0": "2022-03-01", "18.3.1": "2024-04-01"},
        }

    def answer(self, r):
        path = unquote(r["path"])
        if r["host"] in ("api.deps.dev", "api.osv.dev", "endoflife.date", "www.cisa.gov"):
            self.outside.append((r["host"], path, r["json"]))
            if r["host"] in self.down:
                return 503, {}
        if r["host"] == "api.deps.dev":
            found = self.releases.get(path.rsplit("/", 1)[-1])
            return (
                (
                    200,
                    {
                        "versions": [
                            {"versionKey": {"version": v}, "publishedAt": at + "T00:00:00Z"} for v, at in found.items()
                        ]
                    },
                )
                if found
                else (404, {})
            )
        if path.endswith("/querybatch"):
            return 200, {
                "results": [
                    {"vulns": [{"id": "GHSA-1"}]} if q["package"]["name"] == "flask" else {}
                    for q in r["json"]["queries"]
                ]
            }
        if "/vulns/" in path:
            return 200, {
                "id": "GHSA-1",
                "aliases": ["CVE-2023-30861"],
                "summary": "Session cookie leak",
                "modified": "2023-05-02T00:00:00Z",
                "affected": [
                    {
                        "package": {"name": "Flask"},
                        "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "2.2.5"}]}],
                    }
                ],
            }
        if r["host"] == "endoflife.date":
            return 200, {
                "result": {
                    "releases": [
                        {
                            "name": "22.04",
                            "isEol": False,
                            "eolFrom": "2027-04-01",
                            "latest": {"name": "22.04.5", "date": "2024-09-01"},
                        }
                    ]
                    if "ubuntu" in path
                    else [
                        {
                            "name": "12",
                            "isEol": True,
                            "eolFrom": "2024-11-14",
                            "latest": {"name": "12.22", "date": "2024-11-14"},
                        }
                    ]
                }
            }
        if r["host"] == "www.cisa.gov":
            return 200, {"vulnerabilities": self.attacked}
        return super().answer(r)

    def watch(self, who=None):
        made = self.call(who or self.lea, "POST", "/api/patching/places", {"connection": self.code, "repo": "o/r"})
        self.work(who or self.lea)
        return made["id"]

    def names(self, who, **q):
        return {i["name"]: i for i in self.call(who, "GET", "/api/patching/items", q)}


class LibraryTests(PatchCase):
    def test_a_repository_is_read_and_each_library_gets_a_word(self):
        self.watch()
        found = self.names(self.lea, all=True)
        self.assertEqual(
            {n: (i["state"], i["better"], i["newest"]) for n, i in found.items()},
            {"flask": ("weak", "2.3.3", "3.0.0"), "requests": ("current", "", ""), "react": ("update", "18.3.1", "")},
        )
        self.assertEqual(set(self.names(self.lea)), {"flask", "react"})
        one = self.call(self.lea, "GET", "/api/patching/items/" + found["flask"]["id"])
        self.assertEqual(
            (one["fixed"], one["about"][0]["cves"], one["about"][0]["date"], one["editable"]),
            (True, ["CVE-2023-30861"], "2023-05-02", True),
        )
        self.assertIn("not a proof", one["unsure"])
        sent = json.dumps(self.outside)
        for word in ("o/r", "Payments", "requirements"):
            self.assertNotIn(word, sent)  # only names and versions of public packages leave

    def test_attackers_use_it(self):
        self.watch()
        with access.acting_as(access.SYSTEM):
            self.attacked.append(
                {
                    "cveID": "CVE-2023-30861",
                    "vulnerabilityName": "Flask",
                    "dateAdded": "2027-01-02",
                    "dueDate": "2027-01-23",
                    "knownRansomwareCampaignUse": "Known",
                }
            )
            self.patching.read_attacks()
            self.patching.read_attacks()
        self.assertEqual(self.names(self.ben)["flask"]["state"], "attacked")
        told = [n for n in self.call(self.ben, "GET", "/api/notifications")["items"] if n["kind"] == "attacked"]
        self.assertEqual([n["title"] for n in told], ["flask 2.1.0 (CVE-2023-30861)"])  # once
        self.watch_again()
        self.assertEqual(self.names(self.ben)["flask"]["state"], "attacked")

    def watch_again(self):
        place = self.call(self.lea, "GET", "/api/patching")["places"][0]["id"]
        before = self.names(self.lea)["flask"]["id"]
        self.call(self.lea, "POST", f"/api/patching/places/{place}/look")
        self.work(self.lea)
        self.assertEqual(self.names(self.lea)["flask"]["id"], before)  # a link stays

    def test_issues_of_astra_cops_that_attackers_use(self):
        self.attacked.append(
            {
                "cveID": "CVE-2026-1111",
                "vulnerabilityName": "OpenSSL",
                "dateAdded": "2026-12-20",
                "dueDate": "2027-01-10",
            }
        )
        with access.acting_as(access.SYSTEM):
            self.patching.read_attacks()
        self.assertEqual([i["id"] for i in self.call(self.lea, "GET", "/api/patching")["issues"]], [self.issue])
        self.assertEqual(self.call(self.eve, "GET", "/api/patching")["issues"], [])

    def test_a_source_that_is_away_changes_nothing(self):
        self.watch()
        before = self.names(self.lea, all=True)
        self.down = {"api.deps.dev", "www.cisa.gov"}
        with access.acting_as(access.SYSTEM), self.assertRaises(ServiceError):
            self.patching.run(self.call(self.lea, "GET", "/api/patching")["places"][0]["id"])
        self.assertEqual(self.names(self.lea, all=True), before)
        with access.acting_as(access.SYSTEM), self.assertRaises(ServiceError):
            self.patching.read_attacks()
        self.attacked, self.down = [], set()
        with access.acting_as(access.SYSTEM), self.assertRaisesRegex(ServiceError, "old one stays"):
            self.patching.read_attacks()

    def test_it_stops_with_the_right_of_the_person(self):
        place = self.watch(self.ben)
        with access.acting_as(access.SYSTEM), self.app.db.write() as db:
            db.execute("DELETE FROM memberships WHERE person_id=?", (self.ben.id,))
        with access.acting_as(access.SYSTEM):
            self.patching.run(place)
        self.assertIn(
            "may not read this code any more", self.call(self.lea, "GET", "/api/patching")["places"][0]["error"]
        )

    def test_another_team_sees_and_changes_nothing(self):
        place = self.watch()
        item = self.names(self.lea)["flask"]["id"]
        page = self.call(self.eve, "GET", "/api/patching")
        self.assertEqual((page["items"], page["places"], page["machines"]), ([], [], []))
        for method, path in (
            ("GET", f"/api/patching/items/{item}"),
            ("POST", f"/api/patching/items/{item}/plan"),
            ("POST", f"/api/patching/places/{place}/look"),
            ("DELETE", f"/api/patching/places/{place}"),
        ):
            with self.subTest(path), self.assertRaises(NotFound):
                self.call(self.eve, method, path)

    def test_the_update_becomes_a_draft_after_a_yes(self):
        self.watch()
        item = self.names(self.ben)["flask"]["id"]
        plan = self.call(self.ben, "POST", f"/api/patching/items/{item}/plan", {"what": "update"})
        self.assertEqual(
            [x["text"] for x in plan["changes"][0]["diff"] if x["kind"] in "+-"], ["flask==2.1.0", "flask==2.3.3"]
        )
        self.yes(self.ben, plan)
        with access.acting_as(self.ben):
            self.assertEqual(
                self.app.github.open_file(self.code, "o/r", "main", "requirements.txt")["content"],
                "flask==2.3.3\nrequests==2.30.0\n",
            )
        with self.assertRaisesRegex(AppError, "needs the tool"):  # package.json needs its lock file
            self.do(self.ben, {"do": "patch.update", "items": ["patch:" + self.names(self.ben)["react"]["id"]]})
        self.remote.files["requirements.txt"] = "flask==2.1.0 --hash=sha256:aa\n"
        with self.assertRaisesRegex(AppError, "checksums"):
            self.do(self.lea, {"do": "patch.update", "items": ["patch:" + item]})

    def test_a_ticket_tells_where_how_and_when(self):
        self.watch()
        plan = self.do(
            self.ben,
            {"do": "patch.ticket", "items": ["patch:" + self.names(self.ben)["flask"]["id"]], "project": "Payments"},
        )
        self.yes(self.ben, plan)
        with access.acting_as(self.ben):
            row = self.app.db.one("SELECT title,description,priority FROM tasks WHERE title LIKE 'Update flask%'")
        self.assertEqual((row["title"], row["priority"]), ("Update flask to 2.3.3 in o/r", 3))
        for word in ("GHSA-1, 2023-05-02", "requirements.txt", "When: As soon as", "not a proof"):
            self.assertIn(word, row["description"])

    def test_the_ai_finds_them(self):
        self.watch()
        self.ask(self.ben, 'LOOK {"what": "patches", "urgent": true}', "Update flask first [1].")
        self.assertIn(
            "flask 2.1.0 in o/r | Known weakness | recommended 2.3.3 of 2023-08-01",
            self.asked[-1]["messages"][-1]["content"],
        )

    def test_a_good_day(self):
        with access.acting_as(self.lea):
            tomorrow = service.today() + datetime.timedelta(days=1)
            said = self.patching.when(self.red, False)
            self.assertRegex(said, r"^From (Monday|Tuesday|Wednesday|Thursday), ")
            now = time.time()
            self.app.releases.freeze(
                {
                    "name": "Year end",
                    "starts": str(service.today()),
                    "ends": str(tomorrow + datetime.timedelta(days=20)),
                }
            ) if hasattr(self.app.releases, "freeze") else None
            with self.app.db.write() as db:
                db.execute("DELETE FROM freezes")
                db.execute(
                    "INSERT INTO freezes(id,team_id,name,starts,ends,person) VALUES(?,?,?,?,?,?)",
                    ("f" * 32, self.red, "Year end", now - 100, now + 20 * 86400, "Lea"),
                )
            self.assertIn("after the freeze Year end", self.patching.when(self.red, False))
            self.assertIn("emergency release", self.patching.when(self.red, True))


class MachineTests(PatchCase):
    def machine(self, name="web-1"):
        return self.call(self.lea, "POST", "/api/patching/machines", {"name": name, "team": self.red})

    def test_a_machine_reports_with_its_own_key(self):
        made, other = self.machine(), self.machine("db-1")
        send = lambda key, to=made: self.app.hooks["patching"](
            to["id"], json.dumps(REPORT).encode(), {"x-astraforge-key": key}
        )
        self.assertEqual(
            [
                send("wrong"),
                send(""),
                send(other["key"]),
                send(made["key"]),
                self.app.hooks["patching"]("0" * 32, b"{}", {"x-astraforge-key": made["key"]}),
            ],
            [False, False, False, True, False],
        )
        self.work(self.lea)
        page = self.call(self.lea, "GET", "/api/patching")
        one = next(m for m in page["machines"] if m["name"] == "web-1")
        self.assertEqual(
            (one["system"], one["waiting"], one["security"], one["restart"]), ("Ubuntu 22.04 LTS", 2, 1, True)
        )
        found = self.names(self.lea, all=True)
        self.assertEqual(
            {n: i["state"] for n, i in found.items()},
            {"openssl": "weak", "vimb": "update", "postgresql": "ended", "Ubuntu 22.04 LTS": "update"},
        )
        self.assertEqual(found["postgresql"]["ends"], "2024-11-14")
        with access.acting_as(access.SYSTEM):
            self.assertNotIn(made["key"], json.dumps(self.app.db.rows("SELECT * FROM patch_machines"), default=str))

    def test_a_strange_report_is_refused(self):
        made = self.machine()
        for body in (b"", b"[]", b"{}", b"\xff", b'{"system": "x"}', b'{"system": 5, "updates": "x"}', b"[" * 100_000):
            with self.subTest(body[:20]):
                self.assertFalse(self.app.hooks["patching"](made["id"], body, {"x-astraforge-key": made["key"]}))
        self.assertTrue(
            self.app.hooks["patching"](
                made["id"],
                json.dumps(
                    {"system": "x", "updates": [5, None, {"name": ""}, {"name": "a" * 9000}], "software": [1]}
                ).encode(),
                {"x-astraforge-key": made["key"]},
            )
        )
        self.assertLessEqual(max(len(n) for n in self.names(self.lea, all=True)), 200)

    def test_a_report_from_a_file(self):
        made = self.machine()
        self.call(self.lea, "POST", f"/api/patching/machines/{made['id']}/report", {"text": json.dumps(REPORT)})
        self.assertIn("openssl", self.names(self.lea))
        with self.assertRaisesRegex(AppError, "not a report"):
            self.call(self.lea, "POST", f"/api/patching/machines/{made['id']}/report", {"text": "x"})
        with self.assertRaises(NotFound):
            self.call(self.eve, "POST", f"/api/patching/machines/{made['id']}/report", {"text": json.dumps(REPORT)})
        self.call(self.lea, "DELETE", "/api/patching/machines/" + made["id"])
        self.assertEqual(self.names(self.lea, all=True), {})
        self.assertFalse(
            self.app.hooks["patching"](made["id"], json.dumps(REPORT).encode(), {"x-astraforge-key": made["key"]})
        )

    @unittest.skipUnless(os.name == "posix" and Path("/etc/os-release").exists(), "needs Linux")
    def test_the_script_for_linux_makes_a_report_that_fits(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "report.json"
            subprocess.run(
                ["sh", str(KITS_AT / "report-linux.sh"), "file", str(file)],
                check=True,
                capture_output=True,
                timeout=120,
            )
            text = file.read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertEqual(set(data), {"system", "version", "label", "restart", "software", "updates"})
        self.call(self.lea, "POST", f"/api/patching/machines/{self.machine()['id']}/report", {"text": text})
        done = subprocess.run(
            ["sh", str(KITS_AT / "report-linux.sh"), "http://x.example.com/a", "/dev/null"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual((done.returncode, "https" in done.stderr), (2, True))

    def test_the_scripts_only_read(self):
        for name in KITS:
            text = self.call(self.lea, "GET", "/api/patching/kits/" + name)["text"]
            self.assertNotRegex(
                text,
                r"(?m)^(?!\s*#).*\b(apt-get install|dnf (install|upgrade|update)\b|yum update|\.Install\(|Install-WindowsUpdate|zypper (up|patch)|shutdown|Restart-Computer)",
            )
        for name in ("../page.js", "mac"):
            with self.assertRaises(NotFound):
                self.call(self.lea, "GET", "/api/patching/kits/" + name)


@unittest.skipUnless(__import__("importlib").util.find_spec("cryptography"), "needs the packages of the server edition")
class OwnTests(PatchCase):
    def setUp(self):
        super().setUp()
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ed25519

        self.key = ed25519.Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
        self.enterContext(patch.dict(os.environ, {"ASTRAFORGE_RELEASE_KEYS": public}))
        self.app.db.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.served = {}
        self.publish("9.0.0", b"wheel")
        self.admin = access.Actor(
            "admin", "Ada", {access.EVERYWHERE: frozenset({"app.use", "app.system", "scan.read"})}
        )

    def publish(self, version, data, sign=None):
        import hashlib

        listed = json.dumps(
            {
                "version": version,
                "files": {"astraforge.whl": hashlib.sha256(b"wheel").hexdigest()},
                "security": True,
                "notes": "Repairs",
            }
        ).encode()
        self.served = {
            "release.json": listed,
            "release.json.sig": (sign or self.key.sign(listed).hex()).encode(),
            "astraforge.whl": data,
        }

    def answer(self, r):
        if r["host"] == "releases.example.com":
            found = self.served.get(r["path"].rsplit("/", 1)[-1])
            return (200, found) if found is not None else (404, {})
        return super().answer(r)

    def step(self, name):
        return self.call(self.admin, "POST", "/api/patching/own/" + name)

    def test_only_a_signed_and_newer_release_is_loaded(self):
        with self.assertRaisesRegex(AppError, "address"):
            self.step("find")
        self.call(self.admin, "PUT", "/api/patching/own", {"address": "https://releases.example.com/astraforge/"})
        self.assertTrue(self.step("find")["known"]["newer"])
        made = self.step("fetch")
        self.assertEqual(
            {p.name for p in Path(made["folder"]).iterdir()}, {"release.json", "release.json.sig", "astraforge.whl"}
        )
        self.assertEqual(self.call(self.admin, "GET", "/api/patching")["own"]["ready"], "9.0.0")
        self.publish("9.0.1", b"other")
        with self.assertRaisesRegex(AppError, "was changed"):
            self.step("fetch")
        self.publish("9.0.1", b"wheel", sign="00" * 64)
        for name in ("find", "fetch"):
            with self.assertRaisesRegex(AppError, "signature"):
                self.step(name)
        self.publish(__version__, b"wheel")
        with self.assertRaisesRegex(AppError, "newest"):
            self.step("fetch")

    def test_the_address_and_the_right(self):
        for address in ("http://x.example.com", "file:///etc", "https://a@b.example.com", "https://x.example.com/?a=1"):
            with self.subTest(address), self.assertRaises(AppError):
                self.call(self.admin, "PUT", "/api/patching/own", {"address": address})
        for method, path in (("PUT", "/api/patching/own"), ("POST", "/api/patching/own/fetch")):
            with self.assertRaises(AppError):
                self.call(self.ben, method, path, {"address": ""})
        self.assertIsNone(self.call(self.ben, "GET", "/api/patching")["own"])


del CodeCase
