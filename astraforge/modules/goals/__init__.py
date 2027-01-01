# SPDX-License-Identifier: AGPL-3.0-only
"""Goals: work that goes on for days, step by step, until it is proven. A goal follows fixed rules, asks no AI model, and stops for a person at every decision."""

from __future__ import annotations

from ... import access
from ...abilities import Ability
from ...ask import Look
from ...focus import Page as Shown
from ...places import Kind
from ...routing import Routes
from ...rowrules import PERSON, TEAM
from .. import Change, Module, Page
from .engine import Goals, ability, give_back, look, steer

routes = Routes()
TABLES = Change(
    """
CREATE TABLE goals(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL, author TEXT NOT NULL, team_id TEXT NOT NULL DEFAULT '', shared INTEGER NOT NULL DEFAULT 0, title TEXT NOT NULL, state TEXT NOT NULL, needs TEXT NOT NULL DEFAULT '',
  steps TEXT NOT NULL, place INTEGER NOT NULL DEFAULT 0, data TEXT NOT NULL DEFAULT '{}', events TEXT NOT NULL DEFAULT '[]', ends TEXT, version INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL, updated REAL NOT NULL);
CREATE INDEX goals_running ON goals(state, updated);
""",
    f"ALTER TABLE goals ENABLE ROW LEVEL SECURITY; CREATE POLICY own ON goals USING ({PERSON}) WITH CHECK ({PERSON}); CREATE POLICY shared ON goals FOR SELECT USING (shared=1 AND {TEAM});",
)


def start(app) -> Goals:
    goals = Goals(app)
    app.plans.abilities["goal.start"] = Ability(
        "Start a goal that goes on for days",
        "goal.run",
        ability.__doc__ or "",
        ability,
        "You can pause or stop it at any time. What it has done by then stays.",
        says="goal start find fix prove track follow until",
    )
    app.plans.abilities["goal.change"] = Ability(
        "Change a goal, pause it, let it go on, or stop it",
        "goal.run",
        'item (its number in goals), action ("pause", "go on" or "stop"), or a new title, or ends (a new last day)',
        steer,
        says="goal pause stop resume continue cancel change rename extend until move shorten",
    )
    app.plans.abilities["issue.return"] = Ability(
        "Send tickets of security issues back to their owners",
        "work.edit",
        "items: issues whose fix did not work, text (why)",
        give_back,
        says="return send back reopen again",
    )
    app.looks["goals"] = Look("Goals", "app.use", "no filters. What runs over days, and what it waits for", look)
    app.places.kinds["goal"] = Kind(
        "app.use",
        "SELECT g.id,g.title,g.person_id,g.shared,g.team_id,'unknown' AS level FROM goals g WHERE g.id=?",
        ("goals", ":id"),
        lambda r: "Goal",
        lambda r: r["title"],
        lambda r: (
            r["person_id"] == access.current().id
            or bool(r["shared"])
            and access.current().can("work.read", r["team_id"])
        ),
    )
    app.focus.pages["goals"] = Shown("Goals", "app.use", "goals", {}, "", "goal")
    app.day.running.append(goals.running)
    return goals


@routes("GET", "/api/goals", "app.use")
def list_goals(app, q):
    return app.part("goals").list()


@routes("POST", "/api/goals", "goal.run")
def add_goal(app, q):
    return app.part("goals").add(q)


@routes("GET", "/api/goals/<id>", "app.use")
def show_goal(app, q, id):
    return app.part("goals").show(id)


@routes("PUT", "/api/goals/<id>", "goal.run")
def change_goal(app, q, id):
    app.part("goals").change(id, q)
    return {}


@routes("POST", "/api/goals/<id>/state", "app.use")
def goal_state(app, q, id):
    app.part("goals").set_state(id, str(q.get("state") or ""))
    return {}


@routes("POST", "/api/goals/<id>/share", "app.use")
def share_goal(app, q, id):
    app.part("goals").share(id, str(q.get("team") or "") or None)
    return {}


module = Module(
    id="goals",
    name="Goals",
    about="Work that goes on for days, step by step, until it is proven.",
    start=start,
    routes=routes,
    changes=(TABLES,),
    moves=("goals",),
    events={
        "goal.started": "Started a goal",
        "goal.state": "Changed a goal",
        "goal.finished": "Finished a goal",
        "goal.shared": "Shared a goal",
    },
    page=Page("Goals", "list-checks", "goal.run work.read", after="made", group="insights", style="page.css"),
)
