# SPDX-License-Identifier: AGPL-3.0-only
import json
import time
from unittest.mock import patch

from astraforge import access, server
from astraforge.access import EVERYWHERE
from astraforge.errors import AppError, Forbidden, NotFound
from tests.support import openai_reply
from tests.test_people import PeopleCase


class ControlTests(PeopleCase):
    def setUp(self):
        super().setUp()
        self.sent = []

        def reply(r):
            if r["host"] != "ai.example.com":
                return 404, {}
            self.sent.append(r["json"])
            return 200, openai_reply("An answer of some words.")

        self.online(reply)
        self.asha = self.person("Asha", ("tech_lead", self.red))
        self.ben = self.person("Ben", ("tech_lead", self.blue))
        self.admin = self.person("Ada", ("platform_admin", EVERYWHERE))

    def model(self, who, **more):
        return server.dispatch(
            self.app,
            who,
            "POST",
            "/api/models",
            {
                "provider": "custom",
                "base_url": "https://ai.example.com/v1",
                "model": "m",
                "key": "k",
                "context": 9000,
                "max_output": 1000,
                **more,
            },
        )["id"]

    def every_way(self, who, model, sensitivity="public"):
        """Each request that reaches a model. Returns the ones that got through."""
        app, through = self.app, []
        self.round = getattr(self, "round", 0) + 1
        repo = f"o/r{self.round}"
        team = next(iter(who.rights))
        with access.acting_as(access.LOCAL_PERSON):
            shop = app.applications.save(
                {"name": f"App {self.round}", "sensitivity": sensitivity, "repositories": repo, "team": team}
            )["id"]
            project = app.projects.create({"name": "P", "application": shop, "team": team})["id"]
            connection = app.connectors.save("github", "", {"token": "t"}, team)["id"]
        talk = self.call(who, "POST", "/api/conversations", {"model": model})["id"]
        for name, path, body in (
            ("chat", f"/api/conversations/{talk}/send", {"model": model, "text": "hi"}),
            ("planning", f"/api/projects/{project}/assist", {"model": model, "question": "q"}),
            (
                "code",
                "/api/code/propose",
                {
                    "model": model,
                    "connection": connection,
                    "repo": repo,
                    "path": "a.py",
                    "content": "x",
                    "request": "r",
                },
            ),
            ("test", f"/api/models/{model}/test", {}),
        ):
            before = len(self.sent)
            try:
                result = self.call(who, "POST", path, body)
                if hasattr(result, "__next__"):
                    list(result)
            except AppError:
                pass
            if len(self.sent) > before:
                through.append(name)
        return through

    def test_an_allowed_model_works_everywhere(self):
        self.assertEqual(self.every_way(self.asha, self.model(self.asha)), ["chat", "planning", "code", "test"])

    def test_a_model_of_the_organization_works_only_for_the_named_teams(self):
        model = self.model(self.admin, team=EVERYWHERE, teams=[self.red], name="Shared")
        self.assertEqual(
            self.every_way(self.asha, model), ["chat", "planning", "code"]
        )  # only administrators test and change it
        self.assertEqual(self.every_way(self.ben, model), [])
        self.assertEqual([m["name"] for m in self.call(self.asha, "GET", "/api/models")], ["Shared"])
        self.assertEqual(self.call(self.ben, "GET", "/api/models"), [])
        for method, body in (("PUT", {}), ("DELETE", {})):
            with self.assertRaises(Forbidden):
                self.call(self.asha, method, f"/api/models/{model}", body)
            with self.assertRaises(NotFound):
                self.call(self.ben, method, f"/api/models/{model}", body)
        self.assertNotIn("secret_ref", json.dumps(self.call(self.asha, "GET", "/api/models")))

    def test_someone_in_two_teams_uses_the_team_they_look_at(self):
        model = self.model(self.admin, team=EVERYWHERE, teams=[self.red])
        both = self.person("Cy", ("developer", self.red), ("developer", self.blue))
        talk = self.call(both, "POST", "/api/conversations", {"model": model})["id"]
        send = lambda team: list(
            server.dispatch(
                self.app, both, "POST", f"/api/conversations/{talk}/send", {"model": model, "text": "hi"}, team
            )
        )
        with self.assertRaises(AppError):
            send(self.blue)
        send(self.red)
        send(None)  # all of their teams: the one that may use this model. It was refused until somebody chose a team
        self.assertEqual([r["team_id"] for r in self.app.db.rows("SELECT team_id FROM ai_usage")], [self.red] * 2)

    def test_own_models_can_be_turned_off(self):
        model = self.model(self.asha)
        self.call(self.admin, "PUT", "/api/ai/policy", {"own_models": False, "unknown_as": "internal"})
        self.assertEqual(self.every_way(self.asha, model), [])
        with self.assertRaises(Forbidden):
            self.model(self.asha)
        self.assertTrue(self.model(self.admin, team=EVERYWHERE))

    def test_a_tech_lead_cannot_add_a_model_for_everyone(self):
        with self.assertRaises(AppError):
            self.model(self.asha, team=EVERYWHERE)

    def test_sensitive_code_stays_away_from_a_model_that_may_not_see_it(self):
        model = self.model(self.asha, max_sensitivity="internal")
        self.assertEqual(self.every_way(self.asha, model, "internal"), ["chat", "planning", "code", "test"])
        self.assertEqual(self.every_way(self.asha, model, "confidential"), ["chat", "test"])
        self.assertEqual(self.every_way(self.asha, model, "unknown"), ["chat", "planning", "code", "test"])
        self.call(self.admin, "PUT", "/api/ai/policy", {"own_models": True, "unknown_as": "confidential"})
        self.assertEqual(self.every_way(self.asha, model, "unknown"), ["chat", "test"])

    def test_a_new_online_model_starts_with_internal_data_only(self):
        self.model(self.asha)
        self.assertEqual(self.call(self.asha, "GET", "/api/models")[0]["max_sensitivity"], "internal")

    def test_a_limit_stops_the_next_request_and_ends_with_the_month(self):
        model = self.model(self.asha, price_in=1000, price_out=1000)
        for limit in ({"tokens": 1}, {"cost": 0.0001}):
            with self.subTest(limit):
                self.call(self.admin, "PUT", f"/api/ai/limits/{self.red}", {})
                self.assertEqual(self.every_way(self.asha, model), ["chat", "planning", "code", "test"])
                self.call(self.admin, "PUT", f"/api/ai/limits/{self.red}", limit)
                self.assertEqual(self.every_way(self.asha, model), [])
        self.assertTrue(self.every_way(self.ben, self.model(self.ben)))  # another team has its own limit
        with patch("astraforge.ai.month", return_value=time.time() + 60):
            self.assertIn("chat", self.every_way(self.asha, model))
        for wrong in ({"tokens": "x"}, {"tokens": -1}):
            with self.assertRaises(AppError):
                self.call(self.admin, "PUT", f"/api/ai/limits/{self.red}", wrong)

    def test_usage_shows_totals_and_no_names(self):
        model = self.model(self.asha, price_in=1000, price_out=0)
        self.every_way(self.asha, model)
        lead = self.person("Mo", ("manager", self.red))
        found = self.call(lead, "GET", "/api/ai/usage")
        self.assertEqual({r["purpose"] for r in found["rows"]}, {"chat", "planning", "code", "test"})
        self.assertTrue(
            all(
                r["tokens_in"] > 0 and r["tokens_out"] > 0 and abs(r["cost"] - r["tokens_in"] / 1000) < 1e-6
                for r in found["rows"]
            )
        )
        self.assertNotIn("Asha", json.dumps(found))
        self.assertEqual(self.call(self.person("Bo", ("manager", self.blue)), "GET", "/api/ai/usage")["rows"], [])

    def test_a_refused_request_is_not_counted(self):
        model = self.model(self.asha, base_url="https://down.example.com/v1")
        self.assertEqual(self.every_way(self.asha, model), [])
        self.assertEqual(self.app.db.rows("SELECT * FROM ai_usage"), [])
