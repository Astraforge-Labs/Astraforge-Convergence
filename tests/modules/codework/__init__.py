# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import Facts


def sample(case):
    watch = "7" * 32
    with case.app.db.write() as db:
        db.execute(
            "INSERT INTO code_watches(id,team_id,connection_id,repo,owner_id,owner,secret,created) VALUES(?,?,?,'SECRET/repo',?,'Asha','',1)",
            (watch, case.red, case.connection, case.asha.id),
        )
    return {"watch": watch}


CHANGE = "connection.use work.edit"
facts = Facts(
    routes={
        "GET /api/connections/<id>/repositories": "connection.read",
        "POST /api/connections/<id>/repositories": CHANGE,
        "POST /api/repositories/<id>/run": CHANGE,
        "POST /api/repositories/<id>/hook": CHANGE,
        "DELETE /api/repositories/<id>": CHANGE,
    },
    no_event={"POST /api/repositories/<id>/run"},
    elsewhere={
        "POST /api/connections/<id>/repositories",
        "POST /api/repositories/<id>/hook",
        "DELETE /api/repositories/<id>",
    },
    ids={"repositories": "watch"},
    tables=("code_watches",),
    sample=sample,
)
