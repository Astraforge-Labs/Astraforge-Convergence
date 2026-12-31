# SPDX-License-Identifier: AGPL-3.0-only
from astraforge import access
from tests.modules import Facts


def turn_on(app, **more) -> None:
    with access.acting_as(access.LOCAL_PERSON):
        app.part("talk").save_settings({"on": True, **more})


def sample(case):
    """Between two people of the red team. The one who asks for it is in it."""
    service, me = case.app.part("talk"), access.current()
    turn_on(case.app, everyone=True)
    mate = service.people()[0]["id"]
    talk = service.start([mate], "SECRET group")["id"]
    message = service.send(talk, {"text": "SECRET words", "files": [{"name": "SECRET.txt", "data": "eA=="}]})["id"]
    with access.acting_as(access.SYSTEM):
        file = case.app.db.one("SELECT id FROM talk_files WHERE message_id=?", message)["id"]
    return {"talk": talk, "talk_message": message, "talk_file": file, "talker": me.id}


facts = Facts(
    routes={"GET /api/talk": "app.use", "GET /api/talk/unread": "app.use", "GET /api/talk/people": "app.use", "POST /api/talk": "app.use", "POST /api/talk/about/<kind>/<id>": "app.use", "PUT /api/talk/out": "app.use",
            "GET /api/talks/<id>": "app.use", "PUT /api/talks/<id>": "app.use", "DELETE /api/talks/<id>": "app.use", "POST /api/talks/<id>/messages": "app.use", "POST /api/talks/<id>/ask": "model.use",
            "PUT /api/talk-messages/<id>": "app.use", "DELETE /api/talk-messages/<id>": "app.use", "GET /api/talk-files/<id>": "app.use", "GET /api/talk-settings": "app.use", "PUT /api/talk-settings": "app.manage"},
    # what belongs to the people of a conversation leaves no event, so that nobody can read out of the history who talks to whom
    no_event={"POST /api/talk", "POST /api/talk/about/<kind>/<id>", "PUT /api/talk/out", "PUT /api/talks/<id>", "DELETE /api/talks/<id>", "POST /api/talks/<id>/messages", "PUT /api/talk-messages/<id>", "DELETE /api/talk-messages/<id>"},
    elsewhere={"POST /api/talks/<id>/ask"}, ids={"talks": "talk", "talk-messages": "talk_message", "talk-files": "talk_file", "talk": "task"}, tables=("talks", "talk_members", "talk_messages", "talk_files"), sample=sample,
    changes=lambda do: do("PUT /api/talk-settings", {"on": True}))
