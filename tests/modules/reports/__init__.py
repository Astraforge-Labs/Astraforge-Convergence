# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import Facts


def sample(case):
    with case.app.db.write() as db:
        db.execute("INSERT INTO daily_totals VALUES(1,?,'','done',5,0)", (case.red,))
    return {"board": case.app.part("reports").save_dashboard({"name": "SECRET board", "items": ["done"]})["id"]}


def changes(do):
    board = do("POST /api/dashboards", {"name": "Mine", "items": ["done"]})["id"]
    do("PUT /api/dashboards/<id>", {"name": "Mine too", "items": ["open"]}, id=board)
    do("DELETE /api/dashboards/<id>", id=board)


facts = Facts(
    routes={
        "GET /api/measures": "app.use",
        "GET /api/measures/read": "app.use",
        "GET /api/measures/split": "app.use",
        "GET /api/summary": "app.use",
        "POST /api/measures/count": "app.manage",
        "POST /api/dashboards": "app.use",
        "PUT /api/dashboards/<id>": "app.use",
        "DELETE /api/dashboards/<id>": "app.use",
    },
    no_event={"POST /api/measures/count"},
    ids={"dashboards": "board"},
    tables=("daily_totals", "dashboards"),
    sample=sample,
    changes=changes,
)
