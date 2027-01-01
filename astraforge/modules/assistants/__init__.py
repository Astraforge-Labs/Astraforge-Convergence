# SPDX-License-Identifier: AGPL-3.0-only
"""AstraForge for other AI assistants, through the Model Context Protocol. They look things up and prepare changes, with the rights of the person
whose token they use. They never say yes: a person does that in AstraForge.
"""

from __future__ import annotations

from ...errors import AppError
from ...history import log
from ...routing import Routes
from ...stdio import talk as listen
from ...web import Response
from .. import Command, Module, Tab
from .protocol import Assistants

routes = Routes()


@routes("POST", "/api/mcp", "app.use")
def talk(app, q):
    """One message of the protocol, and one answer. A message without an id gets no answer."""
    said = app.part("assistants").handle({k: v for k, v in q.items() if k != "looking_at"})
    return said if said is not None else Response(202, b"", "application/json")


@routes("GET", "/api/assistants", "app.use")
def settings(app, q):
    return app.part("assistants").settings()


@routes("PUT", "/api/assistants", "app.ai")
def save(app, q):
    if q.get("level") not in ("off", "public", "internal", "confidential", "restricted"):
        raise AppError("Choose a value from the list.")
    app.db.set_setting("assistants_level", q["level"])
    with app.db.write() as db:
        log(db, "assistants.level", "Other AI assistants", q["level"], team="*")
    return {}


module = Module(
    id="assistants",
    name="Other AI assistants",
    about="Lets assistants such as Claude, ChatGPT or an editor look things up here and prepare changes.",
    start=Assistants,
    routes=routes,
    events={
        "assistant.looked": "Another assistant looked something up",
        "assistants.level": "Changed what other assistants may see",
    },
    tab=Tab("Other assistants", "settings", after="tokens,day"),
    commands=(
        Command("mcp", "answer an AI assistant on this computer (personal edition)", (), lambda: listen("/api/mcp")),
    ),
)
