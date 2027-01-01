# SPDX-License-Identifier: AGPL-3.0-only
"""Two-way sync with Jira and Azure Boards. A tab in each project, a job every two minutes, and webhooks on the server."""

from __future__ import annotations

from ...routing import Routes
from ...rowrules import PROJECT, rule
from .. import Change, Module, Tab
from .engine import Syncs

routes = Routes()
# "IF NOT EXISTS" and "IF EXISTS", because early copies made these tables in the core.
TABLES = Change(
    """
CREATE TABLE IF NOT EXISTS syncs(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL UNIQUE REFERENCES projects(id) ON DELETE CASCADE, connection_id TEXT NOT NULL, kind TEXT NOT NULL, settings TEXT NOT NULL, active INTEGER NOT NULL,
  cursor REAL NOT NULL, held REAL NOT NULL DEFAULT 0, ran REAL, error TEXT NOT NULL DEFAULT '', owner_id TEXT NOT NULL, owner TEXT NOT NULL, secret TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sync_items(
  id TEXT PRIMARY KEY, sync_id TEXT NOT NULL REFERENCES syncs(id) ON DELETE CASCADE, project_id TEXT NOT NULL, task_id TEXT, remote_id TEXT NOT NULL, key TEXT NOT NULL, url TEXT NOT NULL,
  state TEXT NOT NULL, detail TEXT NOT NULL, conflict TEXT NOT NULL DEFAULT '', base TEXT NOT NULL, version TEXT NOT NULL, local INTEGER NOT NULL, tries INTEGER NOT NULL DEFAULT 0, checked REAL NOT NULL, UNIQUE(sync_id, remote_id));
CREATE INDEX IF NOT EXISTS sync_items_by_task ON sync_items(task_id);
CREATE TABLE IF NOT EXISTS sync_sending(sync_id TEXT NOT NULL REFERENCES syncs(id) ON DELETE CASCADE, project_id TEXT NOT NULL, task_id TEXT NOT NULL, remote_id TEXT, created REAL NOT NULL, PRIMARY KEY(sync_id, task_id));
CREATE TABLE IF NOT EXISTS sync_comments(item_id TEXT NOT NULL REFERENCES sync_items(id) ON DELETE CASCADE, project_id TEXT NOT NULL, remote_id TEXT NOT NULL, comment_id TEXT NOT NULL, PRIMARY KEY(item_id, remote_id));
CREATE INDEX IF NOT EXISTS sync_comments_by_comment ON sync_comments(comment_id);
""",
    "".join(
        f"DROP POLICY IF EXISTS own ON {t};" + rule(t, PROJECT)
        for t in ("syncs", "sync_items", "sync_sending", "sync_comments")
    )
    + "DROP POLICY IF EXISTS sync_now ON jobs; CREATE POLICY sync_now ON jobs FOR INSERT WITH CHECK (person_id='system' AND kind='sync');",
)


def start(app) -> Syncs:
    syncs = Syncs(app.db, app.connectors, app.people, app.jobs, app.projects, app.tickets, app.vault)
    syncs.switch = app.updates
    app.hooks["sync"] = syncs.rung
    app.closed.belongs["syncs"] = "Syncs with another tool", "owner_id", "owner"
    return syncs


@routes("GET", "/api/projects/<id>/sync", "work.read")
def sync_of(app, q, id):
    return app.part("sync").of(id)


@routes("PUT", "/api/projects/<id>/sync", "work.manage", "connection.use")
def save_sync(app, q, id):
    return app.part("sync").save(id, q)


@routes("POST", "/api/syncs/look", "connection.use")
def look_at_tracker(app, q):
    return app.part("sync").look(q["connection"], q.get("project"))


@routes("POST", "/api/syncs/<id>/run", "work.edit")
def run_sync(app, q, id):
    return app.part("sync").ask(id)


@routes("POST", "/api/syncs/<id>/hook", "work.manage")
def sync_hook(app, q, id):
    return app.part("sync").hook(id)


@routes("DELETE", "/api/syncs/<id>", "work.manage")
def remove_sync(app, q, id):
    app.part("sync").remove(id)
    return {}


@routes("POST", "/api/sync-items/<id>/settle", "work.edit")
def settle_sync(app, q, id):
    app.part("sync").settle(id, q.get("choice") or {})
    return {}


EVENTS = {
    "sync.hook": "Made a new webhook secret",
    "sync.removed": "Removed a sync",
    "sync.saved": "Saved a sync",
    "sync.settled": "Settled a conflict",
}
module = Module(
    id="sync",
    name="Two-way sync",
    about="Keeps projects and Jira or Azure Boards the same.",
    start=start,
    routes=routes,
    changes=(TABLES,),
    moves=("syncs", "sync_items", "sync_sending", "sync_comments"),
    events=EVENTS,
    switch=("sync", "Two-way sync", "Jira and Azure Boards"),
    tab=Tab("Sync", "orchestrator", after="rules,tests"),
)
