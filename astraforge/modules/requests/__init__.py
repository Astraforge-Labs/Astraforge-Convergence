# SPDX-License-Identifier: AGPL-3.0-only
"""Requests to another team, such as IT support. Whoever asks sees only the own request, and the team works on a ticket."""

from __future__ import annotations

from ...abilities import Ability
from ...ask import Item, Look
from ...errors import AppError, Missing
from ...routing import Routes
from ...rowrules import PERSON, area, rule
from .. import Change, Module, Page
from .service import Requests

routes = Routes()
OWN_OR_TEAM = f"({PERSON} OR {area('work')})"
TABLES = Change(
    """
CREATE TABLE request_desks(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, name TEXT NOT NULL, about TEXT NOT NULL, forms TEXT NOT NULL,
  open INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL);
CREATE TABLE requests(
  id TEXT PRIMARY KEY, desk_id TEXT NOT NULL REFERENCES request_desks(id) ON DELETE CASCADE, team_id TEXT NOT NULL, task_id TEXT NOT NULL, person_id TEXT NOT NULL, author TEXT NOT NULL,
  kind TEXT NOT NULL, title TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'open', created REAL NOT NULL, updated REAL NOT NULL);
CREATE INDEX requests_by_person ON requests(person_id, created);
CREATE INDEX requests_by_task ON requests(task_id);
CREATE INDEX requests_by_desk ON requests(desk_id, state);
CREATE TABLE request_words(id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id) ON DELETE CASCADE, author TEXT NOT NULL, text TEXT NOT NULL, ours INTEGER NOT NULL, created REAL NOT NULL);
CREATE INDEX request_words_by_request ON request_words(request_id, created);
""",
    rule("request_desks", "current_setting('app.person', true)<>''")
    + rule("requests", OWN_OR_TEAM)
    + rule("request_words", "EXISTS(SELECT 1 FROM requests r WHERE r.id=request_id)"),
)  # the rule of the request applies inside


def look(app, q: dict):
    """Only the own requests, and which teams take some."""
    page = app.part("requests").page()
    words = str(q.get("text") or "").lower().split()
    own = [r for r in page["own"] if all(w in r["title"].lower() for w in words)]
    out = [Item(f"Own request to {r['desk']}: {r['title']} | {r['says']}", raw=True) for r in own[:40]]
    return [
        *out,
        *(
            Item(
                f"Takes requests: {d['name']} | {d['about'] or 'no description'} | kinds: {', '.join(f['name'] for f in d['forms'])}",
                raw=True,
            )
            for d in page["desks"]
        ),
    ], len(own) + len(page["desks"])


def send(d, q: dict) -> None:
    desks, wanted = d.app.part("requests").page()["desks"], str(q.get("to") or "").strip().lower()
    found = [x for x in desks if x["name"].lower() == wanted] or [
        x for x in desks if wanted and wanted in x["name"].lower()
    ]
    if len(found) != 1:
        raise AppError(f"Name one of these: {', '.join(x['name'] for x in desks) or 'nobody takes requests yet'}.")
    title, text = str(q.get("title") or "").strip()[:200], str(q.get("text") or "").strip()[:5000]
    if not title:
        raise AppError("Say in a few words what the person needs.")
    kind = next(
        (f["name"] for f in found[0]["forms"] if f["name"].lower() == str(q.get("kind") or "").strip().lower()),
        found[0]["forms"][0]["name"],
    )
    d.add(
        f"Ask {found[0]['name']}: {title}",
        "POST",
        f"/api/requests/{found[0]['id']}",
        {"kind": kind, "title": title, "text": text},
        fields=[["Kind", kind], ["What", title], *([["Details", text]] if text else [])],
    )
    d.title, d.label = f"Send a request to {found[0]['name']}", "Send it"


def reply(d, q: dict) -> None:
    own = [r for r in d.app.part("requests").page()["own"]]
    found, text = d.among(own, q.get("request"), "request", "title"), str(q.get("text") or "").strip()[:5000]
    if not text:
        raise Missing("It needs a text.", f"What should I add to “{found['title']}”?")
    d.add(
        found["title"], "POST", f"/api/requests/{found['id']}/words", {"text": text}, fields=[["Message", None, text]]
    )
    d.title, d.label = f"Write to {found['desk']}", "Send it"


def withdraw_own(d, q: dict) -> None:
    own = [r for r in d.app.part("requests").page()["own"] if r["state"] in ("open", "working")]
    found = d.among(own, q.get("request"), "request", "title")
    d.add(found["title"], "POST", f"/api/requests/{found['id']}/withdraw", {})
    d.title = d.label = f"Withdraw “{found['title']}”"


def start(app) -> Requests:
    service = Requests(app)
    app.projects.listeners.append(service.moved)
    app.feedback.takers["desk"] = ("A team that takes requests", service.for_ideas, service.take_idea)
    app.home_cards.append(service.card)
    if not app.db.shared:  # alone there is no other team
        return service
    app.looks["requests"] = Look("Requests", "app.use", "text. Own ones, and which teams take some", look, strange=True)
    app.plans.abilities["request.send"] = Ability(
        "Ask another team for something",
        "app.use",
        "to (a team from the look requests, such as IT support), title, text, kind",
        send,
        "The team can close the request again.",
        "The other team reads this.",
        says="ask request report need want broken help support tell send",
    )
    app.plans.abilities["request.reply"] = Ability(
        "Add a message to an own request",
        "app.use",
        "request (its title), text",
        reply,
        "This cannot be undone.",
        "The other team reads this.",
        says="tell add reply answer write say request still",
    )
    app.plans.abilities["request.withdraw"] = Ability(
        "Withdraw an own request",
        "app.use",
        "request (its title)",
        withdraw_own,
        "This cannot be undone. You can ask again.",
        "The other team stops working on it.",
        says="withdraw cancel stop request back need",
    )
    return service


@routes("GET", "/api/requests", "app.use")
def page(app, q):
    return app.part("requests").page()


@routes("POST", "/api/requests/<id>", "app.use")
def ask(app, q, id):
    return app.part("requests").ask(id, q)


@routes("GET", "/api/requests/<id>", "app.use")
def show(app, q, id):
    return app.part("requests").show(id)


@routes("POST", "/api/requests/<id>/words", "app.use")
def say(app, q, id):
    return app.part("requests").say(id, q.get("text"))


@routes("POST", "/api/requests/<id>/withdraw", "app.use")
def withdraw(app, q, id):
    app.part("requests").withdraw(id)
    return {}


@routes("POST", "/api/request-desks", "work.manage")
def add_desk(app, q):
    return app.part("requests").save_desk(q)


@routes("PUT", "/api/request-desks/<id>", "work.manage")
def change_desk(app, q, id):
    return app.part("requests").save_desk(q, id)


module = Module(
    id="requests",
    name="Requests",
    about="Ask another team for something, such as IT support, and follow only the own request.",
    start=start,
    routes=routes,
    changes=(TABLES,),
    events={
        "request.answered": "Answered a request",
        "request.withdrawn": "Took a request back",
        "desk.saved": "Changed who takes requests",
    },
    page=Page(
        "Requests",
        "message-square",
        "app.use",
        after="orchestrator",
        group="orchestrator",
        style="page.css",
        server=True,
    ),
)
