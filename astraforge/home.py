# SPDX-License-Identifier: AGPL-3.0-only
"""The first page: what waits for this person, by what they may do. Each line leads to the place where the work is done."""

from __future__ import annotations

import datetime
import time

from . import access


def page(app, modules: bool = True) -> dict:
    person, db, today, cards = access.current(), app.db, datetime.date.today().isoformat(), []

    def card(
        name: str, title: str, permission: str, column: str, query: str, shape, empty: str, *values, to: str = ""
    ) -> None:
        """A list of at most eight lines, with the full number."""
        if not person.can(permission):
            return
        where, teams = access.only(permission, column)
        rows = db.rows(query.format(where=where), *teams, *values)
        cards.append(
            {
                "id": name,
                "title": title,
                "count": len(rows),
                "items": [shape(r) for r in rows[:8]],
                "empty": empty,
                "to": to,
            }
        )

    card.put = cards.append  # for a card that is not a list of rows
    ticket = lambda r: {
        "text": f"{r['code']}-{r['number']} {r['title']}",
        "note": r["name"],
        "due": r["due"],
        "late": bool(r["due"] and r["due"] < today),
        "to": f"orchestrator/{r['project_id']}/ticket/{r['id']}",
        "ref": ("ticket", r["id"]),
    }
    who = "local" if person.id == access.LOCAL_PERSON.id else person.id

    waits = [w for w in app.second.list() if not w["own"]] if app.db.shared else []
    if waits:
        cards.append(
            {
                "id": "second",
                "title": "Needs you as the second person",
                "count": len(waits),
                "items": [{"text": w["title"], "note": f"{w['asked_name']} asked", "to": "waiting"} for w in waits[:8]],
                "empty": "",
                "to": "waiting",
            }
        )
    if person.can("risk.approve"):
        card(
            "exceptions",
            "Exceptions to decide",
            "risk.approve",
            "e.team_id",
            "SELECT e.id,e.issue_id,i.title,i.severity,e.until,e.asked_name FROM exceptions e JOIN issues i ON i.id=e.issue_id WHERE {where} AND e.state='asked' AND (e.asked_by<>? OR ?='local') ORDER BY i.severity DESC,e.created LIMIT 200",
            lambda r: {
                "text": r["title"],
                "note": f"{r['asked_name']} asks until {r['until']}",
                "severity": r["severity"],
                "to": "cops/exceptions",
                "ref": ("issue", r["issue_id"]),
            },
            "Nobody waits for a decision about an exception.",
            who,
            who,
            to="cops/exceptions",
        )
    if person.can("change.review"):
        card(
            "changes",
            "Changes to review",
            "change.review",
            "team_id",
            "SELECT id,title,repo,asked_name,reviewers FROM changes WHERE {where} AND state='asked' AND (asked_by<>? OR ?='local') ORDER BY created LIMIT 200",
            lambda r: {
                "text": r["title"],
                "note": f"{r['asked_name']}, {r['repo']}",
                "to": f"deploy/changes/{r['id']}",
                "ref": ("change", r["id"]),
            },
            "No change waits for a review.",
            who,
            who,
            to="deploy/changes",
        )
    if person.can("release.approve"):
        card(
            "releases",
            "Releases to decide",
            "release.approve",
            "r.team_id",
            "SELECT r.id,r.version,r.emergency,r.state,r.asked_name,e.name FROM releases r JOIN environments e ON e.id=r.environment_id WHERE {where} AND (r.state='asked' OR r.emergency=1 AND r.state IN ('done','failed') AND r.reviewed_name='') AND (r.asked_by<>? OR ?='local') ORDER BY r.emergency DESC,r.created LIMIT 200",
            lambda r: {
                "text": f"{r['version']} to {r['name']}",
                "note": f"Emergency by {r['asked_name']}, review it"
                if r["emergency"]
                else f"Asked by {r['asked_name']}",
                "late": bool(r["emergency"]),
                "to": f"deploy/releases/{r['id']}",
                "ref": ("release", r["id"]),
            },
            "No release waits for you.",
            who,
            who,
            to="deploy/releases",
        )
    if person.can("work.edit"):
        card(
            "mine",
            "Your tickets",
            "work.read",
            "p.team_id",
            "SELECT t.id,t.project_id,t.number,t.title,t.due,p.name,p.code FROM tasks t JOIN projects p ON p.id=t.project_id WHERE {where} AND t.stage<3 AND (t.owner_id=? OR ?='local' AND lower(t.owner) IN ('you','me')) ORDER BY t.stage DESC,CASE WHEN t.due IS NULL THEN 1 ELSE 0 END,t.due,t.priority DESC LIMIT 200",
            ticket,
            "No open ticket has your name.",
            who,
            who,
            to="orchestrator",
        )
        card(
            "failing",
            "Tickets with failing tests or runs",
            "work.read",
            "p.team_id",
            "SELECT DISTINCT t.id,t.project_id,t.number,t.title,t.due,p.name,p.code,w.label,w.status FROM linked_work w JOIN tasks t ON t.id=w.task_id JOIN projects p ON p.id=t.project_id WHERE {where} AND t.stage<3 AND w.kind IN ('test','run') AND (w.status LIKE '%fail%' AND w.status NOT LIKE '0 %') AND w.time>? ORDER BY t.number LIMIT 200",  # astraforge-ignore: python-sql-text a name, not SQL
            lambda r: {**ticket(r), "note": f"{r['label']}: {r['status']}"},
            "No linked test or run has failed in the last two weeks.",
            time.time() - 14 * 86400,
        )
    if person.can("work.plan"):
        card(
            "sprints",
            "Running sprints",
            "work.plan",
            "p.team_id",
            "SELECT s.name,s.ends,p.name AS project,p.id,(SELECT count(*) FROM tasks t WHERE t.sprint_id=s.id) AS total,(SELECT count(*) FROM tasks t WHERE t.sprint_id=s.id AND t.stage=3) AS done FROM sprints s JOIN projects p ON p.id=s.project_id WHERE {where} AND s.state='active' ORDER BY s.ends LIMIT 100",
            lambda r: {
                "text": f"{r['project']}: {r['name']}",
                "note": f"{r['done']} of {r['total']} tickets done",
                "due": r["ends"],
                "late": bool(r["ends"] and r["ends"] < today),
                "to": f"orchestrator/{r['id']}/plan",
                "ref": ("project", r["id"]),
            },
            "No sprint is running.",
        )
        card(
            "unowned",
            "Late or without an owner",
            "work.plan",
            "p.team_id",
            "SELECT t.id,t.project_id,t.number,t.title,t.due,p.name,p.code FROM tasks t JOIN projects p ON p.id=t.project_id WHERE {where} AND t.stage IN (0,1,2) AND (t.due<? OR t.stage>0 AND t.owner='') ORDER BY t.due LIMIT 200",
            ticket,
            "Every running ticket has an owner and is on time.",
            today,
        )
    if person.can("scan.run") or person.can("risk.approve") or person.can("change.review"):
        card(
            "issues",
            "Security issues past their deadline or soon",
            "scan.read",
            "team_id",
            "SELECT id,title,severity,repo,due FROM issues WHERE {where} AND state='open' AND joined_to IS NULL AND due<=? ORDER BY severity DESC,due LIMIT 200",
            lambda r: {
                "text": r["title"],
                "note": r["repo"],
                "severity": r["severity"],
                "due": r["due"],
                "late": r["due"] < today,
                "to": f"cops/issues/{r['id']}",
                "ref": ("issue", r["id"]),
            },
            "No issue is due within a week.",
            (datetime.date.today() + datetime.timedelta(days=7)).isoformat(),
            to="cops/issues",
        )
    if person.can("pipeline.run"):
        card(
            "ready",
            "Releases ready to start or running",
            "pipeline.run",
            "r.team_id",
            "SELECT r.id,r.version,r.state,e.name FROM releases r JOIN environments e ON e.id=r.environment_id WHERE {where} AND r.state IN ('approved','running') ORDER BY r.created LIMIT 100",
            lambda r: {
                "text": f"{r['version']} to {r['name']}",
                "note": "Running" if r["state"] == "running" else "Approved, start it",
                "to": f"deploy/releases/{r['id']}",
                "ref": ("release", r["id"]),
            },
            "Nothing is ready to release.",
            to="deploy/releases",
        )
    for add in app.home_cards:
        if modules or not getattr(add, "whole", False):  # the summary asks for the other cards itself
            add(card, person)
    if person.can("report.read"):
        where, teams = (
            access.only("report.read", "t.id")
            if app.db.shared or access.EVERYWHERE not in person.teams("report.read")
            else ("1=1", [])
        )
        names = {
            r["id"]: r["name"]
            for r in db.rows(
                f"SELECT t.id,t.name FROM teams t WHERE {where}",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *teams,
            )
        }
        found = totals(app, set(names))
        few = small(app, {t for t in names if not person.can("work.read", t)}) if app.db.shared else set()
        note = lambda t, n: (
            f"Fewer than {SMALL} members, so no numbers"
            if t in few
            else f"{n['open']} open tickets, {n['done']} done in 30 days"
            + (
                f", {n['issues']} open security issues"
                if person.can("report.security", t) or person.can("scan.read", t)
                else ""
            )
        )
        cards.append(
            {
                "id": "totals",
                "title": "Your teams",
                "count": len(found),
                "items": [
                    {"text": names[t], "note": note(t, n), "to": "teams"}
                    for t, n in sorted(found.items(), key=lambda x: names[x[0]].lower())
                ][:50],
                "empty": "You have no team yet.",
                "to": "",
            }
        )
    if app.db.shared and person.can("app.system"):
        with access.acting_as(access.SYSTEM):
            dead = db.rows("SELECT kind,error FROM jobs WHERE status='dead' ORDER BY finished DESC LIMIT 100")
        cards.append(
            {
                "id": "system",
                "title": "Failed background jobs",
                "count": len(dead),
                "items": [{"text": r["kind"], "note": r["error"] or "", "to": "admin/system"} for r in dead[:8]],
                "empty": "Every background job works.",
                "to": "admin/system",
            }
        )
    cards.sort(key=lambda c: c["count"] == 0)
    return {"name": person.name, "cards": cards}


SMALL = 4  # a team needs this many members before someone who does not see its work gets its numbers. The reports use the same
CORE = (
    "teams",
    "project",
    "model",
    "connection",
    "scan",
)  # who may do one of these sets AstraForge up, so the first page welcomes them


def steps(app) -> list[dict]:
    """The first steps, by what this person may do, and which of them are done."""
    person, db, found = access.current(), app.db, []

    def step(right: str, name: str, title: str, text: str, to: str, done: bool) -> None:
        if person.can(right):
            found.append({"id": name, "title": title, "text": text, "to": to, "done": done})

    def has(table: str, right: str) -> bool:
        where, teams = access.only(right)
        everybody = "team_id='*'" if table in ("models", "connections") else "1=0"  # one for the whole organization
        return bool(
            db.one(
                f"SELECT 1 AS x FROM {table} WHERE {where} OR {everybody} LIMIT 1",  # astraforge-ignore: python-sql-text fixed names of tables and our own text with ? marks
                *teams,
            )
        )

    if db.shared:
        step(
            "org.manage",
            "teams",
            "Make your teams",
            "Add teams, then invite people or connect your company sign-in.",
            "teams",
            bool(db.one("SELECT 1 AS x FROM teams LIMIT 1")),
        )
    step(
        "work.manage",
        "project",
        "Make a project",
        "A project has a board, sprints and tickets.",
        "orchestrator",
        has("projects", "work.read"),
    )
    step(
        "model.manage",
        "model",
        "Add an AI model",
        "The strongest one you can connect works best. A model on your own machine is for data that may not leave it.",
        "models",
        has("models", "model.read"),
    )
    step(
        "connection.manage",
        "connection",
        "Connect your code",
        "GitHub, GitLab or Azure Repos. Then you can scan a branch.",
        "connections",
        has("connections", "connection.read"),
    )
    step(
        "scan.run",
        "scan",
        "Scan a branch",
        "See risky code, stored secrets and vulnerable packages.",
        "cops",
        has("scans", "scan.read"),
    )
    for more in app.steps:  # from modules
        more(step, has)
    return found


def small(app, teams: set[str]) -> set[str]:
    """Teams whose numbers would say something about single people."""
    with access.acting_as(access.SYSTEM):
        sizes = {
            r["team"]: r["n"]
            for r in app.db.rows(
                "SELECT m.team_id AS team,count(DISTINCT m.person_id) AS n FROM memberships m JOIN people p ON p.id=m.person_id WHERE p.status='active' AND (m.ends IS NULL OR m.ends>?) GROUP BY m.team_id",
                time.time(),
            )
        }
    return {t for t in teams if sizes.get(t, 0) < SMALL}


def totals(app, teams: set[str]) -> dict[str, dict]:
    """Numbers only. A manager may see these without seeing any ticket, so they are read by the system for exactly these teams."""
    if not teams:
        return {}
    marks, found = ",".join("?" * len(teams)), {t: {"open": 0, "done": 0, "issues": 0} for t in teams}
    with access.acting_as(access.SYSTEM):
        for name, query, values in (
            (
                "open",
                f"SELECT p.team_id AS team,count(*) AS n FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.stage<3 AND p.team_id IN ({marks}) GROUP BY p.team_id",  # astraforge-ignore: python-sql-text only ? marks are added
                (),
            ),
            (
                "done",
                f"SELECT p.team_id AS team,count(DISTINCT m.task_id) AS n FROM task_moves m JOIN projects p ON p.id=m.project_id WHERE m.to_category=3 AND p.team_id IN ({marks}) AND m.time>? GROUP BY p.team_id",  # astraforge-ignore: python-sql-text only ? marks are added
                (time.time() - 30 * 86400,),
            ),
            (
                "issues",
                f"SELECT team_id AS team,count(*) AS n FROM issues WHERE state='open' AND joined_to IS NULL AND team_id IN ({marks}) GROUP BY team_id",  # astraforge-ignore: python-sql-text only ? marks are added
                (),
            ),
        ):
            for r in app.db.rows(query, *sorted(teams), *values):
                found[r["team"]][name] = r["n"]
    return found
