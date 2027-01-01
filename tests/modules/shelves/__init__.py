# SPDX-License-Identifier: AGPL-3.0-only
import base64

from astraforge import access
from tests.modules import Facts


def sample(case):
    s = case.app.part("shelves")
    shelf = s.add(case.red, "SECRET folder")["id"]
    return {"shelf": shelf, "shelf_item": s.put(shelf, {"name": "SECRET notes.md", "text": "SECRET text"})["id"]}


def changes(do):
    app = do.__self__.app
    with access.acting_as(access.LOCAL_PERSON):
        team = app.people.add_team("Shelf team", None)["id"]
    shelf = do("POST /api/shelves", {"team": team, "name": "Contracts"})["id"]
    do("PUT /api/shelves/<id>", {"name": "All contracts"}, id=shelf)
    item = do("POST /api/shelves/<id>/items", {"name": "a.txt", "data": base64.b64encode(b"one").decode()}, id=shelf)[
        "id"
    ]
    do("PUT /api/shelf-items/<id>", {"text": "two", "name": "a.txt", "version": 1}, id=item)
    do("POST /api/shelf-items/<id>/own", id=item)
    do("DELETE /api/shelf-items/<id>", id=item)
    do("POST /api/shelf-items/<id>/restore", id=item)
    empty = do("POST /api/shelves", {"team": team, "name": "Empty"})["id"]
    do("DELETE /api/shelves/<id>", id=empty)


facts = Facts(
    routes={
        "GET /api/shelves": "work.read",
        "POST /api/shelves": "work.edit",
        "GET /api/shelves/<id>": "work.read",
        "PUT /api/shelves/<id>": "work.edit",
        "DELETE /api/shelves/<id>": "work.edit",
        "POST /api/shelves/<id>/items": "work.edit",
        "GET /api/shelf-items/<id>": "work.read",
        "GET /api/shelf-items/<id>/content": "work.read",
        "PUT /api/shelf-items/<id>": "work.edit",
        "DELETE /api/shelf-items/<id>": "work.edit",
        "POST /api/shelf-items/<id>/restore": "work.edit",
        "POST /api/shelf-items/<id>/own": "work.read",
    },
    ids={"shelves": "shelf", "shelf-items": "shelf_item"},
    tables=("shelves", "shelf_items"),
    sample=sample,
    changes=changes,
)
