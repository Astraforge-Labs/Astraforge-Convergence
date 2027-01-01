# SPDX-License-Identifier: AGPL-3.0-only
"""Duties that come back, steps for joiners and leavers, and audits: who does what until when, and the proof that it was done."""

from __future__ import annotations

from ...abilities import Ability
from ...ask import Item, Look
from ...errors import Missing
from ...routing import Routes
from ...rowrules import TEAM, rule
from .. import Change, Module, Page
from .audits import Audits
from .duties import Duties
from .lists import Lists

routes = Routes()
OWNER = f"({TEAM} OR owner_id=current_setting('app.person', true))"
TABLES = Change(
    """
CREATE TABLE duties(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, note TEXT NOT NULL, every INTEGER NOT NULL, next TEXT NOT NULL, owner_id TEXT NOT NULL, owner TEXT NOT NULL,
  told TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE INDEX duties_by_owner ON duties(owner_id, next);
CREATE TABLE duty_done(id TEXT PRIMARY KEY, duty_id TEXT NOT NULL REFERENCES duties(id) ON DELETE CASCADE, due TEXT NOT NULL, person TEXT NOT NULL, note TEXT NOT NULL, time REAL NOT NULL);
CREATE INDEX duty_done_by_duty ON duty_done(duty_id, time);
CREATE TABLE step_plans(id TEXT PRIMARY KEY, team_id TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, steps TEXT NOT NULL, auto INTEGER NOT NULL DEFAULT 0, person_id TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE step_lists(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, plan TEXT NOT NULL, day TEXT NOT NULL, person_id TEXT NOT NULL, author TEXT NOT NULL, created REAL NOT NULL, finished REAL);
CREATE TABLE steps(
  id TEXT PRIMARY KEY, list_id TEXT NOT NULL REFERENCES step_lists(id) ON DELETE CASCADE, team_id TEXT NOT NULL, position INTEGER NOT NULL, title TEXT NOT NULL, about TEXT NOT NULL, due TEXT NOT NULL,
  owner_id TEXT NOT NULL, owner TEXT NOT NULL, request_id TEXT NOT NULL DEFAULT '', told TEXT NOT NULL DEFAULT '', done REAL, done_by TEXT NOT NULL DEFAULT '');
CREATE INDEX steps_by_list ON steps(list_id, position);
CREATE INDEX steps_by_owner ON steps(owner_id, done);
CREATE TABLE audits(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, title TEXT NOT NULL, scope TEXT NOT NULL, starts TEXT NOT NULL, ends TEXT NOT NULL, person_id TEXT NOT NULL, person TEXT NOT NULL, created REAL NOT NULL, finished REAL);
CREATE TABLE audit_items(
  id TEXT PRIMARY KEY, audit_id TEXT NOT NULL REFERENCES audits(id) ON DELETE CASCADE, team_id TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, audit TEXT NOT NULL, place TEXT NOT NULL DEFAULT '',
  owner_id TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL DEFAULT '', asked_id TEXT NOT NULL, asked_by TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '', answered_by TEXT NOT NULL DEFAULT '', answered REAL,
  result TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE INDEX audit_items_by_audit ON audit_items(audit_id, created);
CREATE INDEX audit_items_by_owner ON audit_items(owner_id, answered);
""",
    rule("duties", OWNER)
    + rule("duty_done", "EXISTS(SELECT 1 FROM duties d WHERE d.id=duty_id)")
    + "".join(rule(t, TEAM) for t in ("step_plans", "step_lists", "audits"))
    + rule("steps", OWNER)
    + rule("audit_items", OWNER),
)


class Service:
    def __init__(self, app):
        self.duties, self.lists, self.audits = Duties(app), Lists(app), Audits(app)


def card(add, person) -> None:
    """Own duties, steps and questions stand together. The rows belong to the person, so no team is asked."""
    add(
        "duties",
        "Duties and questions for you",
        "app.use",
        "d.team_id",
        """SELECT * FROM (
        SELECT id,title,next AS due,'duties' AS place,'' AS note,team_id FROM duties WHERE owner_id='{me}' AND next<>'' AND next<='{soon}'
        UNION ALL SELECT id,title,due,'duties',about,team_id FROM steps WHERE owner_id='{me}' AND done IS NULL
        UNION ALL SELECT id,title,'','duties',audit,team_id FROM audit_items WHERE owner_id='{me}' AND answered IS NULL AND kind='question') d WHERE ({{where}} OR 1=1) ORDER BY due LIMIT 200""".format(
            **Duties.mine(person)
        ),
        lambda r: {
            "text": r["title"],
            "note": r["note"],
            "due": r["due"],
            "late": bool(r["due"]) and r["due"] < Duties.today(),
            "to": r["place"],
        },
        "",
        to="duties",
    )


def look(app, q: dict):
    page = app.part("duties").duties.page()
    out = [
        Item(
            f"{'Own duty' if d['own'] else 'Duty of ' + d['owner']}: {d['title']} | due {d['next'] or 'no date'}{', late' if d['late'] else ''}{' | last done ' + d['last'] if d['last'] else ''}",
            raw=True,
        )
        for d in page["duties"]
    ]
    return out[:60], len(out)


def done_with(d, q: dict) -> None:
    """A duty that was done is evidence, so it needs the words of the person and their yes."""
    duties = [x for x in d.app.part("duties").duties.page()["duties"] if x["own"]]
    duty, note = d.among(duties, q.get("duty"), "duty", "title"), str(q.get("note") or "").strip()
    if not note:
        raise Missing("It needs a note.", f"What did you do for “{duty['title']}”, and what came out?")
    d.add(
        duty["title"], "POST", f"/api/duties/{duty['id']}/done", {"note": note}, fields=[["What was done", None, note]]
    )
    d.title, d.label = f"“{duty['title']}” is done", "Keep it"


def start(app) -> Service:
    service = Service(app)
    app.home_cards.append(card)
    if app.db.shared:
        app.plans.abilities["duty.done"] = Ability(
            "Say that an own duty was done",
            "app.use",
            "duty (its title), note (what was done and what came out, in the words of the person)",
            done_with,
            "This cannot be undone.",
            "This is kept as evidence.",
            says="duty done did finished checked reviewed complete",
        )
        app.looks["duties"] = Look("Duties", "app.use", "no filters", look)
    app.records["duties"] = service.duties.record
    app.listen("access.reviewed", service.duties.reviewed)
    app.jobs.handlers["duties.arrived"] = lambda payload, job: service.lists.arrived(
        payload["kind"], payload["name"]
    )  # a job, so that a mistake in the steps never stops the directory
    for event, kind in (("person.joined", "joiner"), ("person.left", "leaver")):
        app.listen(event, lambda who, kind=kind: app.jobs.add("duties.arrived", {"kind": kind, "name": who}))
    app.jobs.every("duties.look", 3600, lambda payload, job: {"told": service.duties.look() + service.lists.look()})
    return service


# -- duties -----------------------------------------------------------------------------
@routes("GET", "/api/duties", "app.use")
def page(app, q):
    return app.part("duties").duties.page()


@routes("POST", "/api/duties", "access.review")
def add(app, q):
    return app.part("duties").duties.save(q)


@routes("PUT", "/api/duties/<id>", "access.review")
def change(app, q, id):
    return app.part("duties").duties.save(q, id)


@routes("DELETE", "/api/duties/<id>", "access.review")
def remove(app, q, id):
    app.part("duties").duties.remove(id)
    return {}


@routes("POST", "/api/duties/<id>/done", "app.use")
def done(app, q, id):
    return app.part("duties").duties.done(id, q.get("note"))


@routes("POST", "/api/duty-start", "access.review")
def usual(app, q):
    return app.part("duties").duties.usual(q.get("team"))


# -- joiners and leavers ----------------------------------------------------------------------
@routes("GET", "/api/step-lists", "team.manage")
def lists(app, q):
    return app.part("duties").lists.page()


@routes("POST", "/api/step-lists", "team.manage")
def begin(app, q):
    return app.part("duties").lists.begin(q)


@routes("DELETE", "/api/step-lists/<id>", "team.manage")
def drop(app, q, id):
    app.part("duties").lists.remove(id)
    return {}


@routes("POST", "/api/step-plans", "team.manage")
def add_plan(app, q):
    return app.part("duties").lists.save_plan(q)


@routes("PUT", "/api/step-plans/<id>", "team.manage")
def change_plan(app, q, id):
    return app.part("duties").lists.save_plan(q, id)


@routes("DELETE", "/api/step-plans/<id>", "team.manage")
def remove_plan(app, q, id):
    app.part("duties").lists.remove_plan(id)
    return {}


@routes("POST", "/api/steps/<id>/done", "app.use")
def step(app, q, id):
    app.part("duties").lists.done(id, q.get("done") is not False)
    return {}


# -- audits ---------------------------------------------------------------------------------------
@routes("GET", "/api/audits", "evidence.read")
def audits(app, q):
    return app.part("duties").audits.page()


@routes("POST", "/api/audits", "evidence.export")
def add_audit(app, q):
    return app.part("duties").audits.add(q)


@routes("GET", "/api/audits/<id>", "evidence.read")
def audit(app, q, id):
    return app.part("duties").audits.show(id)


@routes("POST", "/api/audits/<id>/questions", "evidence.export")
def question(app, q, id):
    return app.part("duties").audits.ask(id, q)


@routes("POST", "/api/audits/<id>/sample", "evidence.export")
def sample(app, q, id):
    return app.part("duties").audits.sample(id, q)


@routes("POST", "/api/audits/<id>/finish", "evidence.export")
def finish(app, q, id):
    app.part("duties").audits.finish(id)
    return {}


@routes("POST", "/api/audits/<id>/export", "evidence.export")
def export(app, q, id):
    return app.part("duties").audits.package(id)


@routes("POST", "/api/audit-items/<id>/answer", "app.use")
def answer(app, q, id):
    app.part("duties").audits.answer(id, q.get("text"))
    return {}


@routes("PUT", "/api/audit-items/<id>", "evidence.export")
def result(app, q, id):
    app.part("duties").audits.result(id, q)
    return {}


module = Module(
    id="duties",
    name="Duties",
    about="Duties that come back, steps for joiners and leavers, and audits with their questions and answers.",
    needs=("requests",),
    start=start,
    routes=routes,
    changes=(TABLES,),
    events={
        "duty.saved": "Changed a duty",
        "duty.removed": "Removed a duty",
        "duty.done": "Did a duty",
        "steps.plan": "Changed steps for joiners or leavers",
        "steps.started": "Started steps for a person",
        "steps.removed": "Removed steps for a person",
        "step.done": "Did a step",
        "audit.added": "Started an audit",
        "audit.asked": "Asked in an audit",
        "audit.sampled": "Took a sample",
        "audit.answered": "Answered in an audit",
        "audit.result": "Wrote a result in an audit",
        "audit.finished": "Finished an audit",
        "audit.exported": "Exported an audit",
    },
    page=Page("Duties and audits", "list-checks", "app.use", after="evidence", style="page.css", server=True),
)
