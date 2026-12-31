# SPDX-License-Identifier: AGPL-3.0-only
"""Reports: totals for each day, dashboards and their charts. It reads the core's tables and changes none of them."""
from __future__ import annotations

import time

from ... import access
from ...routing import Routes
from ...rowrules import PERSON, TEAM, rule
from .. import Change, Module, Page
from . import blocks
from .measures import Measures
from .summary import Summary
from ...ask import Item, Look

routes = Routes()
# "IF NOT EXISTS" and "IF EXISTS", because early copies made these tables in the core.
TABLES = Change("""
CREATE TABLE IF NOT EXISTS daily_totals(day INTEGER NOT NULL, team_id TEXT NOT NULL, project_id TEXT NOT NULL, measure TEXT NOT NULL, value REAL NOT NULL, n INTEGER NOT NULL, PRIMARY KEY(team_id, measure, day, project_id));
CREATE INDEX IF NOT EXISTS daily_totals_by_day ON daily_totals(day);
CREATE TABLE IF NOT EXISTS dashboards(id TEXT PRIMARY KEY, person_id TEXT NOT NULL, team_id TEXT NOT NULL, name TEXT NOT NULL, items TEXT NOT NULL, created REAL NOT NULL);
""", "DROP POLICY IF EXISTS own ON daily_totals; DROP POLICY IF EXISTS own ON dashboards; DROP POLICY IF EXISTS shared ON dashboards;"
     + rule("daily_totals", TEAM) + rule("dashboards", PERSON) + f"CREATE POLICY shared ON dashboards FOR SELECT USING (team_id<>'' AND ({TEAM} OR team_id='*'));")


def start(app) -> Measures:
    measures = Measures(app.db, app.jobs)
    measures.allowed = lambda: app.updates.allowed("dashboards")
    blocks.add(app.views, measures)
    summary = measures.summary = Summary(app, measures)
    card = lambda add, person: summary.card(add, person)  # noqa: E731
    card.whole = True
    app.home_cards.append(card)
    app.looks["totals"] = Look("Totals of the teams", "report.read", "days (7, 30 or 90). Tickets done, releases and security issues as numbers, with the time before. No single ticket", look)
    app.jobs.every("reports.summary", 3600, lambda payload, job: {"told": summary.look()})
    return measures


def look(app, q: dict):
    found = app.part("reports").summary.read(q.get("days"))
    return [Item(f"{x['text']} | {x['note']}", raw=True) for x in found["lines"]], len(found["lines"])


@routes("GET", "/api/summary", "app.use")
def weekly(app, q):
    return app.part("reports").summary.read(q.get("days"))


@routes("GET", "/api/measures", "app.use")
def page(app, q):
    return app.part("reports").scopes()


@routes("GET", "/api/measures/read", "app.use")
def read(app, q):
    return app.part("reports").read(q)


@routes("GET", "/api/measures/split", "app.use")
def split(app, q):
    return app.part("reports").split(q)


@routes("POST", "/api/measures/count", "app.manage")
def count(app, q):
    with access.acting_as(access.SYSTEM):
        app.jobs.add("measures.count", {"again": True}, once=f"measures.again:{int(time.time() // 60)}")
    return {}


@routes("POST", "/api/dashboards", "app.use")
def add_dashboard(app, q):
    return app.part("reports").save_dashboard(q)


@routes("PUT", "/api/dashboards/<id>", "app.use")
def save_dashboard(app, q, id):
    return app.part("reports").save_dashboard(q, id)


@routes("DELETE", "/api/dashboards/<id>", "app.use")
def remove_dashboard(app, q, id):
    app.part("reports").remove_dashboard(id)
    return {}


module = Module(
    id="reports", name="Reports", about="Dashboards with totals for teams and projects.",
    start=start, routes=routes, changes=(TABLES,),
    events={"dashboard.saved": "Saved a dashboard", "dashboard.removed": "Removed a dashboard"},
    switch=("dashboards", "Dashboards", "Totals for projects and teams"),
    page=Page("Reports", "chart", "report.read report.security report.release work.read scan.read pipeline.read", after="applications", style="page.css"))
