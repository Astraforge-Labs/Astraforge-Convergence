# SPDX-License-Identifier: AGPL-3.0-only
"""From feedback to a tested change with an AI model, and people in between. Off unless ASTRAFORGE_IMPROVE=on."""

from __future__ import annotations

from ...routing import Routes
from ...rowrules import rule
from .. import Change, Command, Module, Tab
from .engine import Improve, on

routes = Routes()
ALL = "current_setting('app.teams', true)='*'"  # only administrators of the whole organization
# "IF NOT EXISTS" and "IF EXISTS", because early copies made these tables in the core.
TABLES = Change(
    """
CREATE TABLE IF NOT EXISTS feedback_sorting(feedback_id TEXT PRIMARY KEY REFERENCES feedback(id) ON DELETE CASCADE, area TEXT NOT NULL, size TEXT NOT NULL, same_as TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS improvements(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, feedback TEXT NOT NULL, spec TEXT NOT NULL, written TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'draft', approved TEXT NOT NULL DEFAULT '', approver TEXT NOT NULL DEFAULT '',
  files TEXT NOT NULL DEFAULT '[]', change TEXT NOT NULL DEFAULT '', result TEXT NOT NULL DEFAULT '', reviews TEXT NOT NULL DEFAULT '[]', created REAL NOT NULL);
""",
    "".join(f"DROP POLICY IF EXISTS own ON {t};" + rule(t, ALL) for t in ("feedback_sorting", "improvements")),
)


def start(app) -> Improve:
    return Improve(app.db, app.models, people=app.people, jobs=app.jobs, routes=app.routes)


def test_change(change, result) -> int:
    from .builder import command

    return command(change, result)


@routes("GET", "/api/improve", "app.system")
def improve_page(app, q):
    return app.part("improve").page()


@routes("PUT", "/api/improve/limit", "app.system")
def improve_limit(app, q):
    app.part("improve").set_limit(q.get("tokens"))
    return {}


@routes("PUT", "/api/improve/schedule", "app.system", "model.use")
def improve_schedule(app, q):
    app.part("improve").set_schedule(q)
    return {}


@routes("GET", "/api/lab-ideas", "scan.run")
def lab_ideas(app, q):
    return {"ideas": app.part("improve").ideas()}


@routes("POST", "/api/improve/sort", "app.system", "model.use")
def improve_sort(app, q):
    return app.part("improve").sort(q.get("model"))


@routes("POST", "/api/improve", "app.system", "model.use")
def improve_draft(app, q):
    return app.part("improve").draft(q.get("feedback"), q.get("model"))


@routes("PUT", "/api/improve/<id>", "app.system")
def improve_save(app, q, id):
    app.part("improve").save(id, q)
    return {}


@routes("DELETE", "/api/improve/<id>", "app.system")
def improve_remove(app, q, id):
    app.part("improve").remove(id)
    return {}


@routes("POST", "/api/improve/<id>/approve", "app.system")
def improve_approve(app, q, id):
    app.part("improve").approve(id, str(q.get("seen")), q.get("files"))
    return {}


@routes("POST", "/api/improve/<id>/build", "app.system", "model.use")
def improve_build(app, q, id):
    app.part("improve").build(id, q.get("model"))
    return {}


@routes("GET", "/api/improve/<id>/package", "app.system")
def improve_package(app, q, id):
    return app.part("improve").package(id)


@routes("POST", "/api/improve/<id>/tested", "app.system")
def improve_tested(app, q, id):
    app.part("improve").tested(id, str(q.get("text")))
    return {}


@routes("POST", "/api/improve/<id>/review", "app.system")
def improve_review(app, q, id):
    return app.part("improve").review(id, str(q.get("seen")), q.get("yes") is True)


@routes("GET", "/api/improve/<id>/patch", "app.system")
def improve_patch(app, q, id):
    return app.part("improve").patch(id)


module = Module(
    id="improve",
    name="Improve",
    about="From feedback to a reviewed change with an AI model. Off unless ASTRAFORGE_IMPROVE=on.",
    start=start,
    routes=routes,
    changes=(TABLES,),
    ready=on,
    events={
        "improve.limit": "Set the limit for improvements",
        "improve.sorted": "Sorted feedback",
        "improve.schedule": "Changed the schedule for improvements",
        "improve.ideas": "Collected ideas for the security lab",
        "improve.drafted": "Started a specification",
        "improve.changed": "Changed a specification",
        "improve.approved": "Approved a specification",
        "improve.built": "Built a change",
        "improve.tested": "Added a test result",
        "improve.reviewed": "Reviewed a change",
        "improve.removed": "Removed an improvement",
    },
    tab=Tab("Improve", "settings", after="updates", permission="app.system"),
    commands=(
        Command(
            "improve",
            "test a change from the improvement page, without network and keys",
            ("change", "result"),
            test_change,
        ),
    ),
)
