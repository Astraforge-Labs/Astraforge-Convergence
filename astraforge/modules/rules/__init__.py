# SPDX-License-Identifier: AGPL-3.0-only
"""Rules of a project: when something happens to a ticket, do something small. Not the rules of the scanner, those are in astraforge/rules.py."""

from __future__ import annotations

from ...routing import Routes
from ...rowrules import PROJECT, rule
from .. import Change, Module, Tab
from .automation import Rules

routes = Routes()
# "IF NOT EXISTS" and "IF EXISTS", because early copies made these tables in the core.
TABLES = Change(
    """
CREATE TABLE IF NOT EXISTS rules(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, name TEXT NOT NULL, start TEXT NOT NULL, conditions TEXT NOT NULL, actions TEXT NOT NULL,
  active INTEGER NOT NULL, owner_id TEXT NOT NULL, owner TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS rule_runs(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, rule_id TEXT NOT NULL, rule TEXT NOT NULL, task_id TEXT NOT NULL, time REAL NOT NULL,
  result TEXT NOT NULL, detail TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS rule_runs_by_project ON rule_runs(project_id, time);
CREATE INDEX IF NOT EXISTS rule_runs_by_task ON rule_runs(task_id, time);
""",
    "".join(f"DROP POLICY IF EXISTS own ON {t};" + rule(t, PROJECT) for t in ("rules", "rule_runs"))
    + "DROP POLICY IF EXISTS rules_now ON jobs; CREATE POLICY rules_now ON jobs FOR INSERT WITH CHECK (person_id='system' AND kind='rules');",
)  # a change by a person may start this


def start(app) -> Rules:
    rules = Rules(app.db, app.people, app.jobs, app.projects, app.tickets, app.notices)
    rules.switch = app.updates
    app.closed.belongs["rules"] = "Rules of a project", "owner_id", "owner"
    return rules


@routes("GET", "/api/projects/<id>/rules", "work.read")
def list_rules(app, q, id):
    return app.part("rules").list(id)


@routes("POST", "/api/projects/<id>/rules", "work.manage")
def add_rule(app, q, id):
    return app.part("rules").save(id, q)


@routes("PUT", "/api/rules/<id>", "work.manage")
def change_rule(app, q, id):
    return app.part("rules").save(app.part("rules").of(id), q, id)


@routes("DELETE", "/api/rules/<id>", "work.manage")
def remove_rule(app, q, id):
    app.part("rules").remove(id)
    return {}


module = Module(
    id="rules",
    name="Rules",
    about="Small steps that run when something happens to a ticket.",
    start=start,
    routes=routes,
    changes=(TABLES,),
    moves=("rules", "rule_runs"),
    events={"rule.removed": "Removed a rule", "rule.saved": "Saved a rule"},
    switch=("rules", "Rules", "Small steps that run by themselves"),
    tab=Tab("Rules", "orchestrator", after="tests"),
)
