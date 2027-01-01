# SPDX-License-Identifier: AGPL-3.0-only
from astraforge import access
from tests.modules import Facts


def sample(case):
    with (
        access.acting_as(access.SYSTEM),
        case.app.db.write() as db,
    ):  # only for administrators of the whole organization
        db.execute("INSERT INTO feedback_sorting VALUES(?,'other','small','')", (case.idea,))
        db.execute(
            "INSERT INTO improvements(id,title,feedback,spec,written,created) VALUES('imp','SECRET','[]','SECRET','person',1)"
        )
    return {}


facts = Facts(
    routes={
        "GET /api/improve": "app.system",
        "PUT /api/improve/schedule": "app.system model.use",
        "GET /api/lab-ideas": "scan.run",
        "PUT /api/improve/limit": "app.system",
        "POST /api/improve/sort": "app.system model.use",
        "POST /api/improve": "app.system model.use",
        "PUT /api/improve/<id>": "app.system",
        "DELETE /api/improve/<id>": "app.system",
        "POST /api/improve/<id>/approve": "app.system",
        "POST /api/improve/<id>/build": "app.system model.use",
        "GET /api/improve/<id>/package": "app.system",
        "POST /api/improve/<id>/tested": "app.system",
        "POST /api/improve/<id>/review": "app.system",
        "GET /api/improve/<id>/patch": "app.system",
    },
    elsewhere={
        "PUT /api/improve/schedule",
        "PUT /api/improve/limit",
        "POST /api/improve/sort",
        "POST /api/improve",
        "PUT /api/improve/<id>",
        "DELETE /api/improve/<id>",
        "POST /api/improve/<id>/approve",
        "POST /api/improve/<id>/build",
        "POST /api/improve/<id>/tested",
        "POST /api/improve/<id>/review",
    },
    sample=sample,
)  # a team never sees the two tables, see test_a_team_sees_nothing
