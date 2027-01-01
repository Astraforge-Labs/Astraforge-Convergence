# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import Facts


def sample(case):
    with case.app.db.write() as db:
        db.execute(
            "INSERT INTO outside_changes VALUES('o1',?,?,?,'CHG0000001','SECRET','https://x','approved',1)",
            (case.red, case.release, case.connection),
        )
    return {}


facts = Facts(
    routes={
        "POST /api/releases/<id>/outside": "pipeline.read connection.use",
        "POST /api/releases/<id>/outside/prepare": "pipeline.read connection.change",
    },
    elsewhere={"POST /api/releases/<id>/outside", "POST /api/releases/<id>/outside/prepare"},
    tables=("outside_changes",),
    sample=sample,
)
