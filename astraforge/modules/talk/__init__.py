# SPDX-License-Identifier: AGPL-3.0-only
"""Astra Talk: messages between people, in groups, and beside a ticket, a release or an issue. Off until the company turns it on."""

from __future__ import annotations

from ... import access
from ...routing import Routes
from .. import Module, Page, Tab
from .service import Talk

routes = Routes()


@routes("GET", "/api/talk", "app.use")
def talks(app, q):
    return app.part("talk").list()


@routes("GET", "/api/talk/unread", "app.use")
def unread(app, q):
    return app.part("talk").unread()


@routes("GET", "/api/talk/people", "app.use")
def people(app, q):
    return app.part("talk").people()


@routes("POST", "/api/talk", "app.use")
def start(app, q):
    return app.part("talk").start(q.get("people"), q.get("name"))


@routes("POST", "/api/talk/about/<kind>/<id>", "app.use")
def about(app, q, kind, id):
    return app.part("talk").about(kind, id)


@routes("PUT", "/api/talk/out", "app.use")
def out(app, q):
    app.part("talk").stay_out(q.get("out") is True)
    return {}


@routes("GET", "/api/talks/<id>", "app.use")
def talk(app, q, id):
    return app.part("talk").open(id, q.get("before"))


@routes("PUT", "/api/talks/<id>", "app.use")
def change(app, q, id):
    app.part("talk").change(id, q)
    return {}


@routes("DELETE", "/api/talks/<id>", "app.use")
def leave(app, q, id):
    app.part("talk").leave(id)
    return {}


@routes("POST", "/api/talks/<id>/messages", "app.use")
def send(app, q, id):
    return app.part("talk").send(id, q)


@routes("POST", "/api/talks/<id>/ask", "model.use")
def ask(app, q, id):
    return app.part("talk").ask(id, str(q.get("model") or ""), str(q.get("what") or ""))


@routes("PUT", "/api/talk-messages/<id>", "app.use")
def edit(app, q, id):
    app.part("talk").edit(id, q)
    return {}


@routes("DELETE", "/api/talk-messages/<id>", "app.use")
def take_back(app, q, id):
    app.part("talk").take_back(id)
    return {}


@routes("GET", "/api/talk-files/<id>", "app.use")
def file(app, q, id):
    return app.part("talk").file(id)


@routes("GET", "/api/talk-settings", "app.use")
def settings(app, q):
    service, me = app.part("talk"), access.current()
    return {
        "out": me.id in service._out(),
        "able": service.able(me),
        "on": service.settings()["on"],
        **(service.show_settings() if me.can("app.manage") else {}),
    }


@routes("PUT", "/api/talk-settings", "app.manage")
def save_settings(app, q):
    return app.part("talk").save_settings(q)


module = Module(
    id="talk",
    name="Astra Talk",
    about="Messages between people, in groups, and beside a ticket, a release or an issue. Off until the company turns it on.",
    start=Talk,
    routes=routes,
    events={"talk.changed": "Changed Astra Talk"},
    page=Page(
        "Astra Talk", "message-square", "app.use", after="files", group="insights", style="page.css", server=True
    ),
    tab=Tab("Astra Talk", "settings", after="day,tokens", server=True),
)
