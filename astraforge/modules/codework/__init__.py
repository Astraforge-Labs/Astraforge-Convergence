# SPDX-License-Identifier: AGPL-3.0-only
"""Watched repositories: branches, pull requests, commits and runs find their ticket by themselves."""

from __future__ import annotations

from ...routing import Routes
from ...rowrules import TEAM, rule
from .. import Change, Module
from .watches import Watches

routes = Routes()
# "IF NOT EXISTS" and "IF EXISTS", because early copies made these tables in the core.
TABLES = Change(
    """
CREATE TABLE IF NOT EXISTS code_watches(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, connection_id TEXT NOT NULL REFERENCES connections(id) ON DELETE CASCADE, repo TEXT NOT NULL, owner_id TEXT NOT NULL, owner TEXT NOT NULL, secret TEXT NOT NULL,
  cursor REAL NOT NULL DEFAULT 0, held REAL NOT NULL DEFAULT 0, ran REAL, error TEXT NOT NULL DEFAULT '', found INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, UNIQUE(team_id, repo));
""",
    "DROP POLICY IF EXISTS own ON code_watches;" + rule("code_watches", TEAM),
)


def start(app) -> Watches:
    watches = Watches(app.db, app.github, app.people, app.jobs, app.tickets, app.vault)
    app.hooks["code"] = watches.rung
    app.closed.belongs["code_watches"] = "Watched repositories", "owner_id", "owner"
    return watches


@routes("GET", "/api/connections/<id>/repositories", "connection.read")
def watched(app, q, id):
    return app.part("codework").of(id)


@routes("POST", "/api/connections/<id>/repositories", "connection.use", "work.edit")
def watch_repository(app, q, id):
    return app.part("codework").add(id, q.get("repo"))


@routes("POST", "/api/repositories/<id>/run", "connection.use", "work.edit")
def look_at_repository(app, q, id):
    return app.part("codework").ask(id)


@routes("POST", "/api/repositories/<id>/hook", "connection.use", "work.edit")
def repository_hook(app, q, id):
    return app.part("codework").hook(id)


@routes("DELETE", "/api/repositories/<id>", "connection.use", "work.edit")
def unwatch_repository(app, q, id):
    app.part("codework").remove(id)
    return {}


module = Module(
    id="codework",
    name="Watched repositories",
    about="Work on GitHub, GitLab and Azure Repos finds its ticket by itself.",
    start=start,
    routes=routes,
    changes=(TABLES,),
    moves=("code_watches",),
    events={"code.watched": "Changed a watched repository", "code.hook": "Made a webhook secret for a repository"},
    connection="connection.js",
)
