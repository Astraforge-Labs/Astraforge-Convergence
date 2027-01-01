# SPDX-License-Identifier: AGPL-3.0-only
"""Legal hold and investigations. Both always need two people, and no other role comes near them."""

from __future__ import annotations

from ...routing import Routes
from ...rowrules import rule
from .. import Change, Module, Page
from .cases import Cases
from .holds import Holds

routes = Routes()
TABLES = Change(
    """
CREATE TABLE cases(
  id TEXT PRIMARY KEY, number INTEGER NOT NULL, title TEXT NOT NULL, reason TEXT NOT NULL, people TEXT NOT NULL, first TEXT NOT NULL, last TEXT NOT NULL, words TEXT NOT NULL, what TEXT NOT NULL, tell INTEGER NOT NULL,
  by_id TEXT NOT NULL, by_name TEXT NOT NULL, second_id TEXT NOT NULL, second_name TEXT NOT NULL, created REAL NOT NULL, until REAL NOT NULL, ended REAL, ended_by TEXT NOT NULL DEFAULT '');
""",
    rule("cases", "current_setting('app.person', true)='system'"),
)


class Service:
    def __init__(self, app):
        self.holds, self.cases = Holds(app), Cases(app)


@routes("GET", "/api/cases", "case.manage")
def page(app, q):
    return {**app.part("cases").cases.page(), "holds": app.part("cases").holds.list()}


@routes("POST", "/api/cases", "case.manage")
def ask(app, q):
    return app.part("cases").cases.ask(q)


@routes("POST", "/api/cases/<id>/search", "case.manage")
def search(app, q, id):
    return app.part("cases").cases.search(id)


@routes("POST", "/api/cases/<id>/read", "case.manage")
def read(app, q, id):
    return app.part("cases").cases.read(id, str(q.get("item") or ""))


@routes("POST", "/api/cases/<id>/export", "case.manage")
def export(app, q, id):
    return app.part("cases").cases.export(id)


@routes("POST", "/api/cases/<id>/end", "case.manage")
def end(app, q, id):
    app.part("cases").cases.end(id)
    return {}


@routes("POST", "/api/holds", "case.manage")
def hold(app, q):
    return app.part("cases").holds.start(q)


@routes("POST", "/api/holds/<id>/end", "case.manage")
def let_go(app, q, id):
    return app.part("cases").holds.end(id, q.get("reason"))


module = Module(
    id="cases",
    name="Legal hold and investigations",
    about="Keeps what must not be deleted, and lets two people read private data for a reason, inside limits and for a time.",
    start=Service,
    routes=routes,
    changes=(TABLES,),
    events={
        "hold.started": "Started a legal hold",
        "hold.agreed": "Agreed to a legal hold",
        "hold.ended": "Ended a legal hold",
        "case.opened": "Opened an investigation",
        "case.searched": "Listed what an investigation covers",
        "case.read": "Read an item in an investigation",
        "case.exported": "Exported an investigation",
        "case.ended": "Ended an investigation",
    },
    page=Page("Legal hold", "lock", "case.manage", after="evidence", group="setup", style="page.css", server=True),
)
