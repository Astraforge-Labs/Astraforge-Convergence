# SPDX-License-Identifier: AGPL-3.0-only
import json
import os
import re
import unittest
from unittest.mock import patch

from astraforge import connector, net
from astraforge.errors import AppError, Conflict, ServiceError
from tests.support import AppCase

SAMPLE = {
    "site": "acme",
    "host": "acme.example.com",
    "url": "https://acme.example.com",
    "text": "value",
    "secret": "s3cret-value",
}


def place(target, path, value):
    """Builds a reply that has `value` at `path`."""
    parts = path.split(".")
    for index, part in enumerate(parts):
        last = index == len(parts) - 1
        if part.isdigit():
            while len(target) <= int(part):
                target.append(None)
            part = int(part)
            current = target[part]
        else:
            current = target.get(part)
        if last:
            target[part] = value
        else:
            if current is None:
                current = [] if parts[index + 1].isdigit() else {}
                target[part] = current
            target = current


def sample_item(shape):
    item = {}
    for path in shape.values():
        for name in re.findall(r"\{([^$}][^}]*)\}", path) if "{" in path else [path]:
            place(item, name, "https://x.example/" + name if name.endswith(("url", "Url", "href", "web")) else name)
    return item


class ManifestTests(unittest.TestCase):
    def test_example_in_the_guide_is_valid(self):
        guide = (connector.FOLDER.parent.parent / "docs" / "CONNECTORS.md").read_text(encoding="utf-8")
        example, real = json.loads(guide.split("```json")[1].split("```")[0]), connector.catalog()["sentry"]
        self.assertLessEqual(set(example), set(real) | {"self_hosted"})
        self.assertEqual((set(example["auth"]), set(example["test"])), (set(real["auth"]), {"path"}))

    def test_every_manifest_is_complete(self):
        self.assertGreaterEqual(len(connector.catalog()), 45)
        for name, info in connector.catalog().items():
            with self.subTest(name):
                self.assertRegex(name, r"^[a-z0-9-]+$")
                self.assertTrue(info["docs"].startswith("https://"))
                self.assertIn(info["evidence"]["level"], ("spec", "docs"))
                self.assertTrue(
                    info["base"].startswith("https://") or info["base"].startswith("{url}") and info["self_hosted"]
                )
                allowed = {f["id"] for f in info["fields"]} | {"token"}
                self.assertLessEqual(set(connector.FIELD.findall(json.dumps([info["auth"], info["base"]]))), allowed)
                if "logo" in info:
                    self.assertTrue((connector.FOLDER.parent / "web" / "logos" / (info["logo"] + ".svg")).is_file())
                for operation in info["operations"]:
                    names = {p["id"] for p in operation.get("params", [])} | allowed
                    self.assertLessEqual(
                        set(
                            connector.FIELD.findall(
                                json.dumps(
                                    [
                                        operation["path"],
                                        operation.get("query"),
                                        {} if "query {" in json.dumps(operation.get("body")) else operation.get("body"),
                                    ]
                                )
                            )
                        ),
                        names,
                    )
                    self.assertTrue(operation.get("writes") or operation["map"].get("title"))


class RuntimeTests(AppCase):
    def connect(self, name, **changes):
        info = connector.manifest(name)
        fields = {f["id"]: changes.get(f["id"], SAMPLE[f.get("type", "text")]) for f in info["fields"]}
        return self.app.connectors.save(name, "", fields)["id"]

    def test_every_read_action_sends_a_valid_request_and_maps_the_reply(self):
        for name, info in connector.catalog().items():
            for operation in (o for o in info["operations"] if not o.get("writes")):
                with self.subTest(f"{name}/{operation['id']}"):
                    item = sample_item(operation["map"])
                    body = {}
                    if operation.get("values"):
                        place(body, operation["items"], {"one": item})
                    elif operation.get("items"):
                        place(body, operation["items"], [item])
                    else:
                        body = [item]
                    if isinstance(body, dict) and (operation.get("ok") or info.get("ok")):
                        body[operation.get("ok") or info["ok"]] = True

                    def reply(r):
                        if r["path"].endswith(("/token", "/Logon")):
                            return 200, "session-token" if r["path"].endswith("Logon") else {
                                "access_token": "issued",
                                "expires_in": 600,
                            }
                        return 200, body

                    fake = self.online(reply)
                    params = {p["id"]: "value" for p in operation.get("params", [])}
                    rows = self.app.connectors.read(self.connect(name), operation["id"], params)
                    self.assertEqual(len(rows), 1)
                    self.assertTrue(rows[0]["title"])
                    request = fake.requests[-1]
                    self.assertNotIn("{", request["path"])
                    self.assertNotIn("s3cret", request["path"])
                    if info["auth"]["type"] != "none":
                        self.assertTrue(
                            any(
                                "s3cret" in v or "issued" in v or "session-token" in v or v.startswith("Basic ")
                                for v in request["headers"].values()
                            )
                        )
                    fake.__exit__()

    def test_failed_sign_in_and_refused_replies_are_reported(self):
        fake = self.online(lambda r: (200, {"ok": False, "error": "invalid_auth"}))
        with self.assertRaisesRegex(ServiceError, "invalid_auth"):
            self.app.connectors.test(self.connect("slack"))
        self.assertEqual(self.app.connectors.list()[0]["status"], "failing")
        fake.__exit__()
        self.online(lambda r: (403, {"message": "s3cret-value leaked"}))
        with self.assertRaises(ServiceError) as caught:
            self.app.connectors.test(self.connect("github"))
        self.assertNotIn("s3cret", str(caught.exception))

    def test_values_cannot_change_the_address(self):
        for name, field, bad in (
            ("jira", "site", "evil.com/x"),
            ("okta", "domain", "a.com/../b"),
            ("okta", "domain", "user@evil.com"),
            ("gitlab", "url", "https://a@b.com"),
            ("grafana", "url", "file:///etc"),
        ):
            with self.subTest(bad), self.assertRaises(AppError):
                self.connect(name, **{field: bad})
        fake = self.online(lambda r: (200, []))
        self.app.connectors.read(self.connect("github"), "issues", {"owner": "../../user", "repo": "x?y=1"})
        self.assertTrue(fake.requests[-1]["path"].startswith("/repos/..%2F..%2Fuser/x%3Fy%3D1/issues?"))

    def test_write_needs_approval_and_runs_once(self):
        fake = self.online(lambda r: (200, {"html_url": "https://github.com/a/b/issues/1"}))
        connection, values = self.connect("github"), {"owner": "a", "repo": "b", "title": "Hello"}
        with self.assertRaisesRegex(AppError, "approval"):
            self.app.connectors.read(connection, "create_issue", values)
        ticket = self.app.connectors.prepare_write(self.app.approvals, connection, "create_issue", values)
        self.assertEqual(fake.requests, [])
        self.assertEqual(self.app.approvals.confirm(ticket["id"])["url"], "https://github.com/a/b/issues/1")
        self.assertEqual((fake.requests[0]["method"], fake.requests[0]["json"]["title"]), ("POST", "Hello"))
        with self.assertRaises(Conflict):
            self.app.approvals.confirm(ticket["id"])
        self.assertEqual(len(fake.requests), 1)

    def test_expired_approval_does_nothing(self):
        fake = self.online(lambda r: (200, {}))
        ticket = self.app.connectors.prepare_write(
            self.app.approvals, self.connect("github"), "create_issue", {"owner": "a", "repo": "b", "title": "x"}
        )
        with (
            patch("astraforge.approvals.time.time", return_value=ticket["expires"] + 1),
            self.assertRaisesRegex(Conflict, "expired"),
        ):
            self.app.approvals.confirm(ticket["id"])
        self.assertEqual(fake.requests, [])

    def test_removing_a_connection_deletes_its_key(self):
        connection = self.connect("github")
        self.app.connectors.remove(connection)
        self.assertEqual(self.app.db.rows("SELECT * FROM secrets"), [])


class NetworkTests(unittest.TestCase):
    def blocked(self, url, words, address=None, **options):
        found = [(2, 1, 6, "", (address, 443))] if address else None
        with (
            patch.object(net.urllib.request, "getproxies", return_value={}),
            patch.object(net.socket, "getaddrinfo", return_value=found) if address else patch("builtins.id"),
            self.assertRaisesRegex(AppError, words),
        ):
            net.request_json(url, **options)

    def test_this_pc_can_be_reached_by_both_of_its_addresses(self):
        for address in ("127.0.0.1", "::1"):  # localhost often means ::1 on Windows
            with patch.object(net.socket, "getaddrinfo", return_value=[(2, 1, 6, "", (address, 443))]):
                self.assertEqual(net._resolve("localhost", 443, True), (address, True))

    def test_unsafe_addresses(self):
        self.blocked("https://internal.example", "private network", "10.0.0.5")
        self.blocked("https://meta.example", "not allowed", "169.254.169.254", allow_private=True)
        self.blocked("https://mapped.example", "private network", "::ffff:10.0.0.5")
        self.blocked("http://public.example", "https://", "93.184.216.34", allow_private=True)
        self.blocked("ftp://x.example", "not valid")
        self.blocked("https://user:pw@x.example", "not valid")
        self.blocked("https://x.example", "line break", headers={"Authorization": "a\r\nb"})
        with patch.dict(os.environ, {"https_proxy": "http://proxy.example:8080", "no_proxy": ""}):
            self.blocked("https://169.254.169.254/latest", "not allowed", "169.254.169.254")
            self.blocked("https://10.0.0.5/", "private network", "10.0.0.5")


class RedirectTests(AppCase):
    def test_redirects_are_stopped(self):
        self.online(lambda r: (302, b"", {"Location": "https://evil.example/"}))
        with self.assertRaisesRegex(ServiceError, "redirected"):
            net.request_json("https://api.example.com/x", headers={"Authorization": "Bearer k"})

    def test_allowed_redirect_drops_the_key(self):
        fake = self.online(
            lambda r: (302, b"", {"Location": "https://files.example/y"}) if r["path"] == "/x" else (200, b"data")
        )
        with net.open_url(
            "https://api.example.com/x", headers={"Authorization": "Bearer k"}, redirect_hosts=("files.example",)
        ) as reply:
            self.assertEqual(reply.read(), b"data")
        self.assertNotIn("Authorization", fake.requests[1]["headers"])
