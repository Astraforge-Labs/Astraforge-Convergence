# SPDX-License-Identifier: AGPL-3.0-only
"""Other AI assistants. The assistant is a stand-in that writes the messages of the protocol."""

import io
import json
import sys
from unittest.mock import patch

from astraforge import access
from astraforge.errors import AppError, Forbidden, NotFound
from tests.test_ask import AskCase


class AssistantTests(AskCase):
    def rpc(self, who, method, params=None, number=1):
        with access.using_token():
            return self.call(
                who, "POST", "/api/mcp", {"jsonrpc": "2.0", "id": number, "method": method, "params": params or {}}
            )

    def tool(self, who, name, **given):
        found = self.rpc(who, "tools/call", {"name": name, "arguments": given})["result"]
        return found["content"][0]["text"], found["isError"]

    def test_the_start_of_a_conversation(self):
        self.assertEqual(
            self.rpc(self.ben, "initialize", {"protocolVersion": "2025-06-18"})["result"]["protocolVersion"],
            "2025-06-18",
        )
        self.assertEqual(
            self.rpc(self.ben, "initialize", {"protocolVersion": "1999"})["result"]["protocolVersion"], "2025-11-25"
        )
        self.assertEqual(self.rpc(self.ben, "ping")["result"], {})
        self.assertEqual(self.rpc(self.ben, "resources/list")["error"]["code"], -32601)
        self.assertEqual(
            self.call(self.ben, "POST", "/api/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"}).status,
            202,
        )
        for wrong in (
            {},
            {"jsonrpc": "1.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "id": {}, "method": "ping"},
            {"jsonrpc": "2.0", "id": 1, "method": 5},
        ):
            self.assertEqual(self.call(self.ben, "POST", "/api/mcp", wrong)["error"]["code"], -32600)

    def test_the_tools_name_only_what_this_person_may_do(self):
        tools = {t["name"]: t for t in self.rpc(self.ben, "tools/list")["result"]["tools"]}
        self.assertEqual(set(tools), {"look_up", "prepare_change", "plan_status"})
        self.assertIn("ticket.create", tools["prepare_change"]["inputSchema"]["properties"]["do"]["enum"])
        self.assertNotIn("project.create", tools["prepare_change"]["inputSchema"]["properties"]["do"]["enum"])

    def test_look_prepare_and_the_yes_of_the_person(self):
        said, wrong = self.tool(self.ben, "look_up", what="tickets", filters={"late": True})
        self.assertFalse(wrong)
        self.assertIn(f"ticket:{self.task} PAY-3 Fix totals", said)
        self.assertNotIn("FOREIGN", said)
        said, wrong = self.tool(
            self.ben, "prepare_change", do="ticket.close", values={"items": [f"ticket:{self.task}"]}
        )
        self.assertFalse(wrong, said)
        plan = said.split("plan ")[1][:32]
        self.assertIn("still waits", self.tool(self.ben, "plan_status", plan=plan)[0])
        for what in ("yes", "undo"):
            with access.using_token(), self.assertRaises(AppError):
                self.call(self.ben, "POST", f"/api/plans/{plan}/{what}")
        with access.acting_as(self.ben):
            waiting = self.app.plans.waiting()
            self.assertEqual([(p["id"], p["source"]) for p in waiting], [(plan, "Another assistant")])
        self.call(self.ben, "POST", f"/api/plans/{plan}/yes")
        self.assertIn("1 of 1 done", self.tool(self.ben, "plan_status", plan=plan)[0])
        self.assertTrue(self.tool(self.lea, "plan_status", plan=plan)[1])  # a plan of someone else

    def test_items_of_others_and_sensitive_data(self):
        self.assertTrue(
            self.tool(self.ben, "prepare_change", do="ticket.close", values={"items": [f"ticket:{self.foreign_task}"]})[
                1
            ]
        )
        with self.assertRaises(Forbidden):
            self.call(self.lea, "PUT", "/api/assistants", {"level": "public"})  # only an administrator
        self.app.db.set_setting("assistants_level", "public")
        said, _ = self.tool(self.ben, "look_up", what="tickets")
        self.assertNotIn("Fix totals", said)
        self.assertIn("left out", said)
        self.app.db.set_setting("assistants_level", "off")
        self.assertIn(
            "turned off",
            self.rpc(self.ben, "tools/call", {"name": "look_up", "arguments": {"what": "tickets"}})["error"]["message"],
        )

    def test_private_chats_and_files_stay_in_astraforge(self):
        with access.acting_as(self.ben):
            self.app.files.add("diary.txt", b"private words")
        for what in ("my_files", "my_file", "my_chats"):
            self.assertNotIn(what, json.dumps(self.rpc(self.ben, "tools/list")))
            said, _ = self.tool(self.ben, "look_up", what=what, filters={"item": "diary"})
            self.assertIn("does not exist", said)

    def test_strange_calls(self):
        for name, given in (
            ("look_up", {}),
            ("look_up", {"what": "secrets"}),
            ("look_up", {"what": "tickets", "filters": "x"}),
            ("prepare_change", {}),
            ("prepare_change", {"do": "release.approve"}),
            ("prepare_change", {"do": "ticket.close", "values": []}),
            ("plan_status", {"plan": "x"}),
        ):
            with self.subTest(name=name, given=given):
                self.assertTrue(self.tool(self.ben, name, **given)[1])
        self.assertIn("error", self.rpc(self.ben, "tools/call", {"name": "shell"}))

    def test_on_the_same_computer(self):
        if self.app.db.shared:
            return
        from astraforge.stdio import talk

        with access.acting_as(access.LOCAL_PERSON):
            self.app.projects.create({"name": "Garden", "code": "GAR"})
        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            "not json",
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "look_up", "arguments": {"what": "projects"}},
                }
            ),
        ]
        out = io.StringIO()
        with (
            patch("astraforge.server.App", lambda: self.app),
            patch.object(self.app.db, "close", lambda: None),
            patch.object(sys, "stdin", io.StringIO("\n".join(lines) + "\n")),
            patch.object(sys, "stdout", out),
        ):
            self.assertEqual(talk("/api/mcp"), 0)
        said = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([m.get("id") for m in said], [1, None, 2])
        self.assertIn("Garden", said[2]["result"]["content"][0]["text"])

    def test_nobody_reaches_it_without_the_right_to_open_the_app(self):
        with self.assertRaises((NotFound, AppError)):
            self.call(access.Actor("x", "X", {}), "POST", "/api/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"})


del AskCase
