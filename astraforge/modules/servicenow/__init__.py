# SPDX-License-Identifier: AGPL-3.0-only
"""ServiceNow: a release can wait for a change request, and an emergency or a failed release can open an incident."""

from __future__ import annotations

from ...routing import Routes
from ...rowrules import TEAM, rule
from .. import Change, Module
from .outside import Outside

routes = Routes()
# "IF NOT EXISTS" and "IF EXISTS", because early copies made these tables in the core.
TABLES = Change(
    """
CREATE TABLE IF NOT EXISTS outside_changes(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, release_id TEXT NOT NULL REFERENCES releases(id) ON DELETE CASCADE, connection_id TEXT NOT NULL, number TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL,
  approval TEXT NOT NULL, checked REAL NOT NULL, UNIQUE(release_id, number));
""",
    "DROP POLICY IF EXISTS own ON outside_changes;" + rule("outside_changes", TEAM),
)


def start(app) -> Outside:
    outside = Outside(app.db, app.connectors, app.approvals)
    app.releases.checks[outside.id] = outside
    return outside


@routes("POST", "/api/releases/<id>/outside", "pipeline.read", "connection.use")
def link_outside(app, q, id):
    return app.part("servicenow").link(id, str(q.get("connection") or ""), q.get("number"))


@routes("POST", "/api/releases/<id>/outside/prepare", "pipeline.read", "connection.change")
def prepare_outside(app, q, id):
    return app.part("servicenow").prepare(id, str(q.get("connection") or ""), q.get("kind") == "incident")


module = Module(
    id="servicenow",
    name="ServiceNow",
    about="Change requests that hold back a release, and incidents.",
    start=start,
    routes=routes,
    changes=(TABLES,),
    moves=("outside_changes",),
    events={"release.linked": "Linked a change request"},
    release="release.js",
)
