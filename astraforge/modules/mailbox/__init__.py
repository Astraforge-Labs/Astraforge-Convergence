# SPDX-License-Identifier: AGPL-3.0-only
"""Mail and chat messages that need someone: Outlook, Gmail, Teams and Slack. Each person connects their own, only for reading."""

from __future__ import annotations

import time

from ...ask import Item, Look
from ...routing import Routes
from ...rowrules import PERSON, rule
from .. import Change, Module, Page, Tab
from .service import Mailbox

routes = Routes()
TABLES = Change(
    """
CREATE TABLE mail_links(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, secret_ref TEXT NOT NULL, config TEXT NOT NULL, level TEXT NOT NULL, checked REAL, error TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE INDEX mail_links_by_person ON mail_links(person_id);
CREATE TABLE mail_choices(person_id TEXT NOT NULL, mail_id TEXT NOT NULL, link_id TEXT NOT NULL, state TEXT NOT NULL, until REAL NOT NULL, time REAL NOT NULL, PRIMARY KEY(person_id, mail_id));
""",
    rule("mail_links", PERSON) + rule("mail_choices", PERSON),
)


def look(app, q: dict):
    """What waits, or the text of one mail. The words of a mail are someone else's, so nothing that others see is changed after it without a yes."""
    box, words = app.part("mailbox"), str(q.get("text") or "").lower().split()[:6]
    found = [m for m in box.list()["needs"] if all(w in f"{m['title']} {m['from']}".lower() for w in words)]
    if q.get("read") and len(found) == 1 and found[0]["readable"]:
        mail = box.read(found[0]["id"])
        return [
            Item(
                f"{mail['title']} | from {mail['from']} {mail['address']}\n{mail['text'][: max(600, min(20_000, int(q.get('room') or 6000) - 300))]}",
                raw=True,
                level=box.level(),
            )
        ], 1
    return [
        Item(
            f"{m['title']} | from {m['from']}, {time.strftime('%Y-%m-%d', time.gmtime(m['time']))} | {', '.join(m['why'])}",
            raw=True,
            level=box.level(),
        )
        for m in found[:20]
    ], len(found)


def start(app) -> Mailbox:
    box = Mailbox(app)
    app.day.private += ["mail_links", "mail_choices"]
    app.looks["my_mail"] = Look(
        "Your mail", "app.use", "text, read (true, when one fits)", look, inside=True, strange=True
    )
    app.home_cards.append(
        lambda add, person: (
            add.put(
                {
                    "id": "mailbox",
                    "title": "Mail that needs you",
                    "count": 0,
                    "items": [],
                    "empty": "No mail waits for an answer.",
                    "to": "mailbox",
                    "later": "/mailbox/card",
                }
            )
            if box.links()
            else None
        )
    )
    return box


@routes("GET", "/api/mailbox", "app.use")
def page(app, q):
    return app.part("mailbox").list(q.get("again") == "1")


@routes("GET", "/api/mailbox/card", "app.use")
def card(app, q):
    return app.part("mailbox").card()


@routes("POST", "/api/mailbox/connect", "app.use")
def connect(app, q):
    return app.part("mailbox").connect(str(q.get("kind") or ""))


@routes("POST", "/api/mailbox/finish", "app.use")
def finish(app, q):
    return app.part("mailbox").finish(q)


@routes("DELETE", "/api/mailbox/links/<id>", "app.use")
def disconnect(app, q, id):
    app.part("mailbox").disconnect(id)
    return {}


@routes("POST", "/api/mailbox/mails/<id>/choose", "app.use")
def choose(app, q, id):
    app.part("mailbox").choose(id, str(q.get("what") or ""))
    return {}


@routes("POST", "/api/mailbox/mails/<id>/read", "app.use")
def read(app, q, id):
    return app.part("mailbox").read(id)


@routes("POST", "/api/mailbox/mails/<id>/draft", "model.use")
def draft(app, q, id):
    return app.part("mailbox").draft(id, str(q.get("model") or ""), q.get("wish"))


@routes("GET", "/api/mail-apps", "app.system")
def apps(app, q):
    return app.part("mailbox").show_apps()


@routes("PUT", "/api/mail-apps/<kind>", "app.system")
def save_app(app, q, kind):
    return app.part("mailbox").save_app(kind, q)


module = Module(
    id="mailbox",
    name="Mail that needs you",
    about="Shows each person what in their own mail and chats needs an answer.",
    start=start,
    routes=routes,
    changes=(TABLES,),
    events={
        "mailbox.app": "Changed how mailboxes are connected",
        "mailbox.connected": "Connected an own mailbox",
        "mailbox.removed": "Disconnected an own mailbox",
    },
    page=Page("Mail that needs you", "inbox", "app.use", after="made", style="page.css"),
    tab=Tab("Mail and chats", "settings", after="mail,updates", permission="app.system"),
)
