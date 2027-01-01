# SPDX-License-Identifier: AGPL-3.0-only
import json

from astraforge import access
from astraforge.errors import AppError, Conflict, NotFound
from astraforge.yamlish import documents
from tests.support import AppCase
from tests.test_work import FakeGitHub

BACKSTAGE = """# our services
apiVersion: backstage.io/v1alpha1
kind: Component
metadata:
  name: payments-api
  title: Payments API
  description: >
    Takes card payments
    for the web shop.
  annotations:
    github.com/project-slug: o/payments
    pagerduty.com/integration-key: 'x: y # z'
  tags: [python, "pci"]
  links:
    - url: https://wiki.example.com/pay
      title: Wiki
      icon: docs
    - url: javascript:alert(1)
spec:
  type: service
  lifecycle: production
  owner: group:default/payments-team
---
apiVersion: backstage.io/v1alpha1
kind: Group
metadata: {}
---
apiVersion: backstage.io/v1alpha1
kind: Component
metadata:
  name: old-tool
  annotations:
    backstage.io/source-location: url:https://github.com/o/old-tool/tree/main/
spec:
  owner: unknown
"""


class YamlTests(AppCase):
    def test_what_catalogue_files_use(self):
        for text, wanted in (
            (
                "a: 1\nb: true\nc:\nd: ~\ne: 'it''s'\nf: \"x\\ty\"",
                [{"a": "1", "b": True, "c": None, "d": None, "e": "it's", "f": "x\ty"}],
            ),
            ("a:\n- x\n- y: 1\n  z: 2\n-\n  q: 3\nb: []", [{"a": ["x", {"y": "1", "z": "2"}, {"q": "3"}], "b": []}]),
            ("a:\n  - - 1\n    - 2\n  - 3", [{"a": [["1", "2"], "3"]}]),
            ("a: |\n  one\n    two\n\n  three\nb: x", [{"a": "one\n  two\n\nthree", "b": "x"}]),
            (
                "a: long text\n  that goes on # note\nb: url:https://x.example/#y",
                [{"a": "long text that goes on", "b": "url:https://x.example/#y"}],
            ),
            ("---\n# nothing\n---\n- 1\n...\n", [["1"]]),
            ("a: [x, y z ,'p, q', \"r\"]", [{"a": ["x", "y z", "p, q", "r"]}]),
            ("", []),
        ):
            with self.subTest(text):
                self.assertEqual(documents(text), wanted)

    def test_what_is_not_supported_is_an_error_with_a_line(self):
        for text in (
            "a: &x 1",
            "b: 1\na: *x",
            "a: !!python/object:os.system x",
            "a: {b: c}",
            "a: [x, [y]]",
            "a: [x: y]",
            "a: 1\na: 2",
            "a: 'x",
            "a:\n\tb: 1",
            "a: 1\n   b: 2\n c: 3",
            "a:\n  b: 1\n c: 2",
            "a: 1\njust text",
            "<<: x",
            "\n".join("  " * n + "a:" for n in range(40)),
            "x\n" * 30000,
        ):
            with self.subTest(text[:40]), self.assertRaisesRegex(AppError, "[Ll]ine|long"):
                documents(text)


class CatalogTests(AppCase):
    def add(self, name="Shop", **more):
        return self.app.applications.save(
            {
                "name": name,
                "owner": "Asha",
                "reviewers": "asha, ben",
                "repositories": "https://github.com/o/r.git",
                **more,
            }
        )["id"]

    def scan(self, repo="o/r"):
        return self.app.cops.import_sarif(repo, "main", '{"runs": []}')

    def test_a_repository_resolves_to_its_owner_and_reviewers(self):
        self.add(importance=4)
        found = self.app.applications.resolve(access.PERSONAL_TEAM, "O/R")
        self.assertEqual(
            (found["name"], found["owner"], found["reviewers"], found["importance"]),
            ("Shop", "Asha", ["asha", "ben"], 4),
        )
        self.assertIsNone(self.app.applications.resolve(access.PERSONAL_TEAM, "o/other"))

    def test_scans_projects_and_pull_requests_point_to_the_application(self):
        early = self.scan()
        self.scan("o/none")
        shop = self.add()
        late = self.scan()
        project = self.app.projects.create({"name": "P", "application": shop})["id"]
        remote = FakeGitHub()
        self.online(remote)
        connection = self.app.connectors.save("github", "", {"token": "t"})["id"]
        self.app.github.save_draft(connection, "o/r", "main", "src/a.py", "x = 2\n", "x = 1\n", "a" * 40)
        ticket = self.app.github.prepare(connection, "o/r", "main", "Change", "")
        self.assertEqual(ticket["application"]["reviewers"], ["asha", "ben"])
        self.app.approvals.confirm(ticket["id"])
        found = self.app.applications.get(shop)
        self.assertEqual(
            ({s["id"] for s in found["scans"]}, found["projects"], [(p["number"], p["title"]) for p in found["pulls"]]),
            ({early, late}, [{"id": project, "name": "P"}], [(7, "Change")]),
        )
        self.assertEqual([r["repo"] for r in self.app.applications.list()["without_application"]], ["o/none"])
        self.app.applications.save({"name": "Shop", "repositories": ["o/none"]}, shop)
        self.assertEqual([r["repo"] for r in self.app.applications.list()["without_application"]], ["o/r"])
        self.app.applications.remove(shop)
        self.assertEqual(len(self.app.applications.list()["without_application"]), 2)
        self.assertIsNone(self.app.projects.get(project)["application_id"])

    def test_a_repository_and_a_name_belong_to_one_application(self):
        self.add()
        with self.assertRaisesRegex(Conflict, "belongs to Shop"):
            self.add("Other")
        self.assertEqual(len(self.app.applications.list()["applications"]), 1)  # nothing is left behind
        with self.assertRaises(Conflict):
            self.add("shop", repositories="")

    def test_wrong_values(self):
        for more in (
            {"name": " "},
            {"importance": 9},
            {"sensitivity": "x"},
            {"stage": "x"},
            {"links": [{"url": "javascript:alert(1)"}]},
            {"repositories": "just-a-name"},
            {"repositories": "../../etc/passwd?x"},
        ):
            with self.subTest(more), self.assertRaises(AppError):
                self.app.applications.save({"name": "A", **more})
        with self.assertRaises(NotFound):
            self.app.projects.create({"name": "P", "application": "missing"})

    def test_backstage_import_adds_updates_and_keeps_what_the_file_does_not_say(self):
        text = BACKSTAGE.replace("metadata: {}", "metadata:\n  name: team-a")
        self.assertEqual(
            self.app.applications.import_backstage(text, None), {"added": 2, "updated": 0, "skipped": ["Group team-a"]}
        )
        pay, old = sorted(self.app.applications.list()["applications"], key=lambda a: a["name"] == "old-tool")
        self.assertEqual(
            (pay["name"], pay["owner"], pay["stage"], pay["description"], pay["repositories"], pay["links"]),
            (
                "Payments API",
                "payments-team",
                "production",
                "Takes card payments for the web shop.",
                ["o/payments"],
                [{"title": "Wiki", "url": "https://wiki.example.com/pay"}],
            ),
        )
        self.assertEqual((old["owner"], old["repositories"]), ("", ["o/old-tool"]))
        self.app.applications.save(
            {**pay, "importance": 4, "reviewers": ["asha"], "repositories": ["o/payments", "o/extra"]}, pay["id"]
        )
        self.assertEqual(self.app.applications.import_backstage(text, None)["updated"], 2)
        again = self.app.applications.get(pay["id"])
        self.assertEqual(
            (again["importance"], again["reviewers"], again["repositories"]), (4, ["asha"], ["o/extra", "o/payments"])
        )

    def test_import_is_all_or_nothing(self):
        self.add("Taken", repositories="o/old-tool")
        with self.assertRaises(Conflict):
            self.app.applications.import_backstage(BACKSTAGE.replace("metadata: {}", "metadata:\n  name: x"), None)
        self.assertEqual([a["name"] for a in self.app.applications.list()["applications"]], ["Taken"])
        for text in ("a: 1", "apiVersion: backstage.io/v1alpha1\nkind: Component", json.dumps({"x": 1})):
            with self.subTest(text), self.assertRaises(AppError):
                self.app.applications.import_backstage(text, None)
