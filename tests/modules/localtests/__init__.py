# SPDX-License-Identifier: AGPL-3.0-only
import time

from astraforge import access
from tests.modules import Facts


def sample(case):
    with access.acting_as(access.SYSTEM), case.app.db.write() as db:
        db.execute(
            "INSERT INTO local_tests(project_id,folder,command,text,updated) VALUES(?,'/SECRET','SECRET','SECRET',?)",
            (case.project, time.time()),
        )
    return {}


facts = Facts(
    routes={
        "GET /api/local-tests/<id>": "work.read",
        "PUT /api/local-tests/<id>": "work.edit",
        "POST /api/local-tests/<id>/run": "work.edit",
    },
    elsewhere={
        "PUT /api/local-tests/<id>",
        "POST /api/local-tests/<id>/run",
    },  # only in the personal edition, see test_localtests.py
    ids={"local-tests": "project"},
    tables=("local_tests",),
    sample=sample,
)
