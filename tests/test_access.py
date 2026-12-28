# SPDX-License-Identifier: AGPL-3.0-only
import http.client
import json
import re
import threading
import unittest

from astraforge import access, server
from astraforge.access import Actor
from astraforge.errors import Forbidden
from tests.support import AppCase

# The reviewed list. A new or changed route must be changed here too, so that someone looks at it.
EXPECTED = {
    "POST /api/example": "work.manage scan.run application.manage",
    "DELETE /api/example": "work.manage scan.run application.manage",
    "GET /api/improve": "app.manage",
    "PUT /api/improve/schedule": "app.manage model.use",
    "GET /api/lab-ideas": "scan.run",
    "PUT /api/improve/limit": "app.manage",
    "POST /api/improve/sort": "app.manage model.use",
    "POST /api/improve": "app.manage model.use",
    "PUT /api/improve/<id>": "app.manage",
    "DELETE /api/improve/<id>": "app.manage",
    "POST /api/improve/<id>/approve": "app.manage",
    "POST /api/improve/<id>/build": "app.manage model.use",
    "GET /api/improve/<id>/package": "app.manage",
    "POST /api/improve/<id>/tested": "app.manage",
    "POST /api/improve/<id>/review": "app.manage",
    "GET /api/improve/<id>/patch": "app.manage",
    "GET /api/measures": "app.use",
    "GET /api/measures/read": "app.use",
    "GET /api/measures/split": "app.use",
    "POST /api/measures/count": "app.manage",
    "POST /api/dashboards": "app.use",
    "PUT /api/dashboards/<id>": "app.use",
    "DELETE /api/dashboards/<id>": "app.use",
    "GET /api/feedback": "app.use",
    "POST /api/feedback": "app.use",
    "POST /api/feedback/link": "app.manage",
    "PUT /api/feedback/<id>": "app.manage",
    "DELETE /api/feedback/<id>": "app.use",
    "POST /api/feedback/<id>/vote": "app.use",
    "GET /api/feedback/<id>/prepare": "app.manage",
    "POST /api/errors": "app.use",
    "GET /api/updates": "app.manage",
    "PUT /api/updates/teams/<id>": "app.manage",
    "PUT /api/updates/features/<name>": "app.manage",
    "POST /api/updates/release": "app.manage",
    "GET /api/connections/sign-in": "connection.manage",
    "POST /api/connections/sign-in": "connection.manage",
    "POST /api/connections/sign-in/finish": "connection.manage",
    "POST /api/connections/github-app": "connection.manage",
    "GET /api/projects/<id>/sync": "work.read",
    "PUT /api/projects/<id>/sync": "work.manage connection.use",
    "POST /api/syncs/look": "connection.use",
    "POST /api/syncs/<id>/run": "work.edit",
    "POST /api/syncs/<id>/hook": "work.manage",
    "DELETE /api/syncs/<id>": "work.manage",
    "POST /api/sync-items/<id>/settle": "work.edit",
    "POST /api/releases/<id>/outside": "pipeline.read connection.use",
    "POST /api/releases/<id>/outside/prepare": "pipeline.read connection.change",
    "GET /api/home": "app.use",
    "GET /api/issues": "scan.read",
    "GET /api/issues/<id>": "scan.read",
    "POST /api/issues/<id>/split": "scan.run",
    "POST /api/issues/<id>/mark": "risk.approve scan.read",
    "POST /api/issues/<id>/task": "work.edit scan.read",
    "POST /api/issues/<id>/exceptions": "work.edit scan.read",
    "PUT /api/issue-branch": "scan.run",
    "GET /api/issue-branches": "scan.read",
    "GET /api/connections/<id>/repositories": "connection.read",
    "POST /api/connections/<id>/repositories": "connection.use work.edit",
    "POST /api/repositories/<id>/run": "connection.use work.edit",
    "POST /api/repositories/<id>/hook": "connection.use work.edit",
    "DELETE /api/repositories/<id>": "connection.use work.edit",
    "GET /api/issue-deadlines": "scan.read",
    "PUT /api/issue-deadlines": "application.manage",
    "GET /api/exceptions": "scan.read",
    "POST /api/exceptions/<id>/decide": "risk.approve",
    "POST /api/exceptions/<id>/end": "scan.read work.edit",
    "POST /api/proofs": "scan.read",
    "GET /api/proofs/<id>": "scan.read",
    "GET /api/changes": "work.read",
    "POST /api/changes": "work.edit",
    "GET /api/changes/<id>": "work.read",
    "POST /api/changes/<id>/decide": "change.review work.read",
    "POST /api/tests": "work.edit",
    "POST /api/tests/from-service": "work.edit connection.use",
    "GET /api/tests/<id>": "work.read",
    "GET /api/projects/<id>/tests": "work.read",
    "GET /api/releases": "pipeline.read",
    "POST /api/releases": "pipeline.read work.edit",
    "POST /api/releases/<id>/decide": "release.approve",
    "POST /api/releases/<id>/start": "pipeline.run",
    "POST /api/releases/<id>/finish": "pipeline.run",
    "POST /api/releases/<id>/review": "release.approve",
    "POST /api/environments": "release.manage",
    "PUT /api/environments/<id>": "release.manage",
    "DELETE /api/environments/<id>": "release.manage",
    "POST /api/environments/<id>/lock": "release.manage",
    "POST /api/freezes": "release.manage",
    "DELETE /api/freezes/<id>": "release.manage",
    "GET /api/evidence": "history.read",
    "GET /api/evidence/<id>": "history.read",
    "POST /api/evidence/<id>/export": "history.read",
    "POST /api/teams/<id>/access-reviews": "team.manage",
    "POST /api/access-reviews/<id>/finish": "team.manage",
    "POST /api/projects/<id>/sprints": "work.manage", "PUT /api/sprints/<id>": "work.manage", "DELETE /api/sprints/<id>": "work.manage", "POST /api/sprints/<id>/start": "work.manage", "POST /api/sprints/<id>/close": "work.manage",
    "POST /api/tasks/<id>/plan": "work.edit", "PUT /api/projects/<id>/shares": "work.manage", "POST /api/tasks/<id>/needs": "work.edit", "DELETE /api/needs/<id>": "work.edit",
    "GET /api/projects/<id>/rules": "work.read", "POST /api/projects/<id>/rules": "work.manage", "PUT /api/rules/<id>": "work.manage", "DELETE /api/rules/<id>": "work.manage",
    "GET /api/tasks/<id>": "work.read", "GET /api/tickets/<key>": "work.read", "GET /api/projects/<id>/people": "work.read", "POST /api/tasks/<id>/comments": "work.edit", "PUT /api/comments/<id>": "work.edit", "DELETE /api/comments/<id>": "work.edit",
    "POST /api/tasks/<id>/watch": "work.read", "POST /api/tasks/<id>/files": "work.edit", "GET /api/files/<id>": "work.read", "DELETE /api/files/<id>": "work.edit", "POST /api/links": "work.edit",
    "GET /api/notifications": "app.use", "POST /api/notifications/seen": "app.use", "GET /api/notifications/settings": "app.use", "PUT /api/notifications/settings": "app.use",
    "GET /api/mail": "app.manage", "PUT /api/mail": "app.manage", "POST /api/mail/test": "app.manage", "GET /api/projects/<id>/channel": "work.manage", "PUT /api/projects/<id>/channel": "work.manage", "GET /api/search": "app.use",
    "PUT /api/projects/<id>/design": "work.manage", "POST /api/projects/<id>/views": "work.read", "DELETE /api/views/<id>": "work.read",
    "GET /api/system": "app.manage",
    "GET /api/ai/policy": "model.read", "PUT /api/ai/policy": "app.manage", "GET /api/ai/usage": "report.read", "PUT /api/ai/limits/<id>": "app.manage",
    "GET /api/tokens": "app.use", "POST /api/tokens": "app.use", "DELETE /api/tokens/<id>": "app.use", "POST /api/device": "app.use", "POST /api/device/look": "app.use", "GET /api/openapi.json": "app.use",
    "GET /api/clients": "org.manage", "POST /api/clients": "org.manage", "DELETE /api/clients/<id>": "org.manage",
    "GET /api/identity/provisioning": "org.manage", "POST /api/identity/provisioning": "org.manage", "DELETE /api/identity/provisioning/<id>": "org.manage", "POST /api/identity/provisioning/<id>/resume": "org.manage",
    "GET /api/identity/providers": "org.manage", "POST /api/identity/providers": "org.manage", "PUT /api/identity/providers/<id>": "org.manage", "DELETE /api/identity/providers/<id>": "org.manage",
    "GET /api/teams/<id>/invitations": "team.manage", "DELETE /api/invitations/<id>": "team.manage",
    "GET /api/applications": "application.read", "GET /api/applications/<id>": "application.read", "POST /api/applications": "application.manage", "PUT /api/applications/<id>": "application.manage",
    "DELETE /api/applications/<id>": "application.manage", "POST /api/applications/import": "application.manage",
    "GET /api/account": "app.use", "POST /api/account/password": "app.use", "POST /api/account/sign-out-everywhere": "app.use", "POST /api/people/<id>/reset": "org.manage",
    "GET /api/me": "app.use", "GET /api/organization": "team.read", "POST /api/divisions": "org.manage", "POST /api/teams": "org.manage",
    "GET /api/teams/<id>/members": "team.read", "POST /api/teams/<id>/members": "team.manage", "DELETE /api/teams/<id>/members/<person>/<role>": "team.manage",
    "POST /api/teams/<id>/invitations": "team.manage", "GET /api/teams/<id>/why": "team.read", "GET /api/people": "org.manage", "PUT /api/people/<id>": "org.manage",
    "GET /api/roles": "team.read", "POST /api/roles": "org.manage", "PUT /api/roles/<id>": "org.manage", "DELETE /api/roles/<id>": "org.manage",
    "GET /api/jobs": "app.manage", "GET /api/jobs/<id>": "app.use", "POST /api/jobs/<id>/retry": "app.manage",
    "GET /api/status": "app.use", "PUT /api/appearance": "app.manage", "GET /api/history": "history.read", "GET /api/history/export": "history.read", "POST /api/history/check": "history.read",
    "GET /api/providers": "model.read", "GET /api/models": "model.read", "POST /api/models/discover": "model.manage", "POST /api/models": "model.manage",
    "PUT /api/models/<id>": "model.manage", "DELETE /api/models/<id>": "model.manage", "POST /api/models/<id>/test": "model.manage",
    "POST /api/chatgpt/start": "model.manage", "POST /api/chatgpt/sign-out": "model.manage",
    "GET /api/conversations": "model.use", "POST /api/conversations": "model.use", "GET /api/conversations/<id>": "model.use", "PUT /api/conversations/<id>": "model.use",
    "DELETE /api/conversations/<id>": "model.use", "POST /api/room": "model.use", "POST /api/conversations/<id>/send": "model.use",
    "GET /api/projects": "work.read", "POST /api/projects": "work.manage", "GET /api/projects/<id>": "work.read", "PUT /api/projects/<id>": "work.manage",
    "DELETE /api/projects/<id>": "work.manage", "POST /api/projects/<id>/tasks": "work.edit", "POST /api/projects/<id>/import": "work.edit",
    "POST /api/projects/<id>/assist": "work.read model.use", "PUT /api/tasks/<id>": "work.edit", "POST /api/tasks/<id>/move": "work.edit",
    "POST /api/tasks/<id>/links": "work.edit", "DELETE /api/tasks/<id>": "work.edit",
    "GET /api/connectors": "connection.read", "GET /api/connections": "connection.read", "POST /api/connections": "connection.manage",
    "DELETE /api/connections/<id>": "connection.manage", "POST /api/connections/<id>/test": "connection.manage",
    "POST /api/connections/<id>/read": "connection.use", "POST /api/connections/<id>/prepare": "connection.change", "POST /api/approvals/<id>/confirm": "app.use",
    "POST /api/code/branches": "code.read", "POST /api/code/tree": "code.read", "POST /api/code/open": "code.read", "POST /api/code/checks": "code.read",
    "POST /api/code/save": "code.edit", "POST /api/code/add": "code.edit", "POST /api/code/discard": "code.edit", "POST /api/code/review": "code.read",
    "POST /api/code/propose": "code.edit model.use", "POST /api/code/publish": "code.publish",
    "GET /api/scans": "scan.read", "GET /api/scans/<id>": "scan.read", "POST /api/scans": "scan.run", "POST /api/scans/import": "scan.run", "POST /api/scans/compare": "scan.read",
    "POST /api/deploy/build": "pipeline.read", "GET /api/deploy/starters": "pipeline.read", "POST /api/deploy/runs": "pipeline.read", "POST /api/deploy/prepare": "pipeline.run",
}


def actor(*permissions, team="team-1"):
    return Actor("local", "Test person", {team: frozenset(permissions)})


class ActorTests(unittest.TestCase):
    def test_rights_belong_to_a_team(self):
        person = Actor("p1", "Asha", {"a": frozenset({"work.edit"}), "b": frozenset({"work.read"})})
        self.assertTrue(person.can("work.edit", "a"))
        self.assertFalse(person.can("work.edit", "b"))
        self.assertFalse(person.can("work.edit", "c"))
        self.assertEqual((person.can("work.edit"), person.can("scan.run")), (True, False))
        self.assertEqual(person.teams("work.read"), {"b"})

    def test_a_right_everywhere_covers_each_team(self):
        person = Actor("p1", "Asha", {access.EVERYWHERE: frozenset({"history.read"})})
        self.assertTrue(person.can("history.read", "any-team"))
        self.assertFalse(person.can("work.read", "any-team"))

    def test_a_misspelled_permission_is_an_error_not_a_no(self):
        with self.assertRaises(ValueError):
            access.LOCAL_PERSON.can("work.raed")

    def test_no_person_means_no_access(self):
        with self.assertRaises(Forbidden):
            access.current()
        with self.assertRaises(Forbidden):
            access.require("work.read")

    def test_the_person_is_cleared_after_use_and_after_an_error(self):
        with self.assertRaises(RuntimeError), access.acting_as(actor("work.read")):
            self.assertEqual(access.current().name, "Test person")
            raise RuntimeError
        with self.assertRaises(Forbidden):
            access.current()

    def test_people_in_parallel_requests_do_not_mix(self):
        seen, ready = {}, threading.Barrier(8)

        def work(number):
            with access.acting_as(Actor(str(number), str(number), {})):
                ready.wait(5)
                seen[number] = access.current().id
        threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(seen, {n: str(n) for n in range(8)})


class RouteTests(AppCase):
    def test_every_route_is_on_the_reviewed_list(self):
        self.assertEqual({f"{r.method} {r.path}": " ".join(r.permissions) for r in server.ROUTES}, EXPECTED)

    def test_a_route_without_a_known_permission_stops_the_start(self):
        for permissions in ((), ("made.up",)):
            added = server.Route("GET", "/api/new", permissions, lambda app, q: {})
            server.ROUTES.append(added)
            try:
                with self.assertRaisesRegex(RuntimeError, "GET /api/new"):
                    server.make_server(self.app, 0)
            finally:
                server.ROUTES.remove(added)

    def test_person_without_rights_is_refused_everywhere_before_any_work(self):
        for r in server.ROUTES:
            with self.subTest(r.path), self.assertRaises(Forbidden):
                server.dispatch(None, actor(), r.method, re.sub(r"<\w+>", "x", r.path), {})  # app is None: any use of it would fail

    def test_each_route_needs_all_of_its_permissions(self):
        everything = set(access.PERMISSIONS)
        for r in server.ROUTES:
            for missing in r.permissions:
                with self.subTest(f"{r.path} without {missing}"), self.assertRaises(Forbidden):
                    server.dispatch(None, actor(*everything - {missing}), r.method, re.sub(r"<\w+>", "x", r.path), {})

    def test_permission_reaches_the_service_as_the_same_person(self):
        seen = []
        self.app.projects.list = lambda: seen.append(access.current()) or []
        person = actor("work.read")
        server.dispatch(self.app, person, "GET", "/api/projects", {})
        self.assertEqual(seen, [person])

    def test_a_streamed_answer_keeps_its_person_to_the_end(self):
        def events():
            for _ in range(2):
                yield {"name": access.current().name}
        self.app.chat.send = lambda *args: events()
        stream = server.dispatch(self.app, actor("model.use"), "POST", "/api/conversations/x/send", {})
        with access.acting_as(Actor("p2", "Someone else", {})):
            self.assertEqual([e["name"] for e in stream], ["Test person"] * 2)
            self.assertEqual(access.current().name, "Someone else")

    def test_server_answers_403_and_changes_nothing(self):
        running = server.make_server(self.app, 0)
        running.gate.person = lambda request: actor("work.read")
        threading.Thread(target=running.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(running.server_close)
        self.addCleanup(running.shutdown)
        port = running.server_port
        link = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        self.addCleanup(link.close)
        link.request("POST", "/api/projects", json.dumps({"name": "x"}), {"Host": f"127.0.0.1:{port}", "Origin": f"http://127.0.0.1:{port}",
                     "Content-Type": "application/json", "Cookie": f"astraforge_{port}={self.app.key}"})
        reply = link.getresponse()
        self.assertEqual((reply.status, json.loads(reply.read())["error"]), (403, "You do not have access to do this."))
        self.assertEqual(self.app.projects.list(), [])


class ApprovalTests(AppCase):
    def test_confirming_needs_the_right_for_that_kind_of_change(self):
        done = []
        for kind, right in access.APPROVAL_RIGHTS.items():
            self.app.approvals.handlers[kind] = lambda payload: done.append(payload) or {}
            ticket = self.app.approvals.ask(kind, "Change", {}, "team-1")
            with self.subTest(kind):
                with access.acting_as(actor(*set(access.PERMISSIONS) - {right})), self.assertRaises(Forbidden):
                    self.app.approvals.confirm(ticket["id"])
                self.assertEqual(done, [])
                with access.acting_as(actor(right)):
                    self.app.approvals.confirm(ticket["id"])  # a refused try does not use up the request
                self.assertEqual(done.pop(), {})

    def test_every_kind_of_change_has_a_right(self):
        self.assertEqual(set(self.app.approvals.handlers), set(access.APPROVAL_RIGHTS))
