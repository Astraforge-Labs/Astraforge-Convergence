# SPDX-License-Identifier: AGPL-3.0-only
"""With answers as Microsoft documents them. Nothing here was tried with a real tenant."""

import json

from astraforge import access
from astraforge.access import EVERYWHERE
from astraforge.errors import AppError, Forbidden, ServiceError
from tests.modules import need
from tests.modules.purview import ID
from tests.support import openai_reply
from tests.test_people import PeopleCase

BLOCK = [
    {"@odata.type": "#microsoft.graph.restrictAccessAction", "action": "restrictAccess", "restrictionAction": "block"}
]


class PurviewTests(PeopleCase):
    def setUp(self):
        need("purview")
        super().setUp()
        self.scopes = [
            {
                "activities": "uploadText,downloadText",
                "executionMode": "evaluateInline",
                "locations": [{"value": ID}],
                "policyActions": [],
            }
        ]
        self.process, self.state, self.down, self.says = [], "notModified", False, "An answer."

        def reply(r):
            if r["host"] == "ai.example.com":
                return 200, openai_reply(self.says)
            if self.down:
                return 503, {}
            if r["host"] == "login.microsoftonline.com":
                return 200, {"access_token": "a-token", "expires_in": 3599}
            if r["path"].endswith("/compute"):
                return 200, {"value": self.scopes}, {"ETag": '"one"'}
            if r["path"].endswith("/processContent"):
                text = json.dumps(r["json"])
                return 200, {
                    "protectionScopeState": self.state,
                    "policyActions": BLOCK if any(w in text for w in self.process) else [],
                    "processingErrors": [],
                }
            return 200, {"id": "7c1f8f10-cba8-4a8d-9449-db4b876d1ef7"}

        self.net = self.online(reply)
        self.lea, self.ada = (
            self.person("Lea", ("tech_lead", self.red)),
            self.person("Ada", ("platform_admin", EVERYWHERE)),
        )
        with access.acting_as(self.lea):
            self.model = self.add_model(context=32000)
            self.chat = self.app.chat.create(self.model)["id"]
        self.save()

    def save(self, **more):
        with access.acting_as(self.ada):
            return self.app.part("purview").save(
                {"on": True, "tenant": ID, "client": ID, "secret": "the-secret", **more}
            )

    def send(self, text="Hello"):
        return list(
            self.call(self.lea, "POST", f"/api/conversations/{self.chat}/send", {"model": self.model, "text": text})
        )

    def asked(self, end):
        return [r for r in self.net.requests if r["path"].split("?")[0].endswith(end)]

    def test_question_and_answer_are_reported_in_the_documented_form(self):
        self.send("What is new?")
        question, answer = (r["json"]["contentToProcess"] for r in self.asked("/processContent"))
        self.assertEqual(
            (question["activityMetadata"]["activity"], question["contentEntries"][0]["content"]["data"]),
            ("uploadText", "What is new?"),
        )
        self.assertEqual(
            (answer["activityMetadata"]["activity"], answer["contentEntries"][0]["content"]["data"]),
            ("downloadText", "An answer."),
        )
        self.assertEqual(question["contentEntries"][0]["correlationId"], answer["contentEntries"][0]["correlationId"])
        self.assertEqual(
            question["protectedAppMetadata"]["applicationLocation"],
            {"@odata.type": "microsoft.graph.policyLocationApplication", "value": ID},
        )
        request = self.asked("/processContent")[0]
        self.assertEqual(
            (request["headers"]["If-None-Match"], request["headers"]["Authorization"]), ('"one"', "Bearer a-token")
        )
        self.assertIn("/users/lea%40example.com?", self.asked("lea%40example.com")[0]["path"])
        self.send("And now?")
        self.assertEqual(
            [len(self.asked(x)) for x in ("/compute", "/token", "lea%40example.com", "/processContent")], [1, 1, 1, 4]
        )  # the rules are kept for an hour
        self.state = "modified"
        self.send("Third")
        self.assertGreaterEqual(len(self.asked("/compute")), 2)

    def test_a_question_that_purview_stops_reaches_no_model(self):
        self.process = ["project falcon"]
        with self.assertRaisesRegex(Forbidden, "Purview"):
            self.send("Tell me about project falcon")
        self.assertEqual(self.asked("/chat/completions"), [])
        with access.acting_as(self.lea):
            self.assertEqual(self.app.chat.get(self.chat)["messages"], [])
            with self.assertRaises(Forbidden):
                self.app.models.ask(self.model, "s", "project falcon", "planning", "public")

    def test_an_answer_that_purview_stops_is_not_kept(self):
        self.process, self.says = ["falcon flies"], "The falcon flies."
        self.assertIn("does not let this go on", self.send("Tell me")[-2]["text"])
        with access.acting_as(self.lea):
            self.assertNotIn("falcon", json.dumps(self.app.chat.get(self.chat)["messages"]))

    def test_when_purview_is_away_the_choice_of_the_company_counts(self):
        self.down = True
        with self.assertRaisesRegex(ServiceError, "does not answer"):
            self.send()
        self.assertEqual(self.asked("/chat/completions"), [])
        self.save(away="go")
        self.assertEqual(self.send()[-1]["type"], "done")

    def test_only_what_a_rule_covers_leaves_the_server(self):
        self.scopes = [
            {"activities": "uploadText", "executionMode": "evaluateOffline", "locations": [{"value": "another-app"}]},
            {"activities": "downloadText", "executionMode": "evaluateOffline", "locations": [{"value": ID}]},
        ]
        self.send()
        self.assertEqual(
            [r["json"]["contentToProcess"]["activityMetadata"]["activity"] for r in self.asked("/processContent")],
            ["downloadText"],
        )
        with access.acting_as(self.lea):
            self.assertIn("is recorded", self.app.part("purview").test()["answer"])

    def test_off_means_that_nobody_is_asked_and_weaker_needs_two(self):
        bo = self.person("Bo", ("platform_admin", EVERYWHERE))
        waits = self.save(on=False)["waits"]
        self.send()
        self.assertEqual(len(self.asked("/processContent")), 2)
        with access.acting_as(bo):
            self.app.second.decide(waits, True)
        self.net.requests.clear()
        self.send()
        self.assertEqual({r["host"] for r in self.net.requests}, {"ai.example.com"})

    def test_settings_are_checked_and_never_show_the_secret(self):
        for bad in ({"tenant": "contoso"}, {"client": "../x"}, {"away": "maybe"}):
            with self.assertRaises(AppError):
                self.save(**bad)
        self.assertNotIn("the-secret", json.dumps(self.call(self.ada, "GET", "/api/purview")))
        with self.assertRaises(Forbidden):
            self.call(self.lea, "GET", "/api/purview")
