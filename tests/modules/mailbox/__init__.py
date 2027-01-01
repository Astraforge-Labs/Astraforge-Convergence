# SPDX-License-Identifier: AGPL-3.0-only
import json
import time

from astraforge import access
from tests.modules import Facts


def box(app, person: str, name: str, kind: str = "outlook", level: str = "full", expires=None, link: str = "") -> str:
    """A connected mailbox, as the sign-in leaves it."""
    from astraforge.db import new_id

    link, ref = (
        link or new_id(),
        app.vault.put({"access": "a-token", "refresh": "again", "expires": expires, "client_secret": "s"}),
    )
    with access.acting_as(access.SYSTEM), app.db.write() as db:
        db.execute(
            "INSERT INTO mail_links(id,person_id,kind,name,secret_ref,config,level,created) VALUES(?,?,?,?,?,?,?,?)",
            (link, person, kind, name, ref, json.dumps({"client": "c", "tenant": "common"}), level, time.time()),
        )
    return link


def sample(case):
    link = box(case.app, access.current().id, "SECRET@example.com")
    case.app.part("mailbox").seen[link] = (
        time.time() + 10**7,
        [
            {
                "id": "5" * 32,
                "key": "k",
                "thread": "t",
                "title": "SECRET question?",
                "from": "SECRET",
                "address": "s@example.com",
                "to": ["secret@example.com"],
                "time": time.time(),
                "url": "",
                "link": link,
                "kind": "outlook",
            }
        ],
    )
    return {"mail_link": link, "mail": "5" * 32}


def changes(do):
    app = do.__self__.app
    do("PUT /api/mail-apps/<kind>", {"client": "c", "secret": "SECRET", "tenant": "common"}, kind="outlook")
    do("DELETE /api/mailbox/links/<id>", id=box(app, access.LOCAL_PERSON.id, "me@example.com"))


facts = Facts(
    routes={
        "GET /api/mailbox": "app.use",
        "GET /api/mailbox/card": "app.use",
        "POST /api/mailbox/connect": "app.use",
        "POST /api/mailbox/finish": "app.use",
        "DELETE /api/mailbox/links/<id>": "app.use",
        "POST /api/mailbox/mails/<id>/choose": "app.use",
        "POST /api/mailbox/mails/<id>/read": "app.use",
        "POST /api/mailbox/mails/<id>/draft": "model.use",
        "GET /api/mail-apps": "app.system",
        "PUT /api/mail-apps/<kind>": "app.system",
    },
    no_event={"POST /api/mailbox/connect", "POST /api/mailbox/mails/<id>/choose", "POST /api/mailbox/mails/<id>/read"},
    elsewhere={"POST /api/mailbox/finish", "POST /api/mailbox/mails/<id>/draft"},
    ids={"mailbox": "mail"},
    tables=("mail_links",),
    sample=sample,
    changes=changes,
)
