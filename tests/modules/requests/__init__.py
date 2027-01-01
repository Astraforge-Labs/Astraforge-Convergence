# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import Facts


def sample(case):
    service = case.app.part("requests")
    desk = service.save_desk({"project": case.project, "name": "Front desk"})["id"]
    return {
        "desk": desk,
        "request": service.ask(desk, {"kind": "Something else", "title": "SECRET request", "text": "SECRET"})["id"],
    }


def changes(do):
    project = do("POST /api/projects", {"name": "Help", "code": "HLP"})["id"]
    desk = do("POST /api/request-desks", {"project": project, "name": "Help"})["id"]
    do("PUT /api/request-desks/<id>", {"name": "Helpers"}, id=desk)
    made = do("POST /api/requests/<id>", {"kind": "Something else", "title": "A chair"}, id=desk)["id"]
    do("POST /api/requests/<id>/withdraw", id=made)


facts = Facts(
    routes={
        "GET /api/requests": "app.use",
        "POST /api/requests/<id>": "app.use",
        "GET /api/requests/<id>": "app.use",
        "POST /api/requests/<id>/words": "app.use",
        "POST /api/requests/<id>/withdraw": "app.use",
        "POST /api/request-desks": "work.manage",
        "PUT /api/request-desks/<id>": "work.manage",
    },
    ids={"requests": "request", "request-desks": "desk"},
    tables=("requests",),
    elsewhere={"POST /api/requests/<id>/words"},
    sample=sample,
    changes=changes,
)
