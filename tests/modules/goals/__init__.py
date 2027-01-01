# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import Facts

GOAL = {"title": "Wait for spring", "steps": [{"kind": "until", "date": "2999-03-20"}]}


def sample(case):
    return {"goal": case.app.part("goals").add(GOAL)["id"]}


def changes(do):
    goal = do("POST /api/goals", GOAL)["id"]
    do("POST /api/goals/<id>/share", {"team": "personal"}, id=goal)
    do("POST /api/goals/<id>/state", {"state": "paused"}, id=goal)


facts = Facts(
    routes={
        "GET /api/goals": "app.use",
        "POST /api/goals": "goal.run",
        "GET /api/goals/<id>": "app.use",
        "PUT /api/goals/<id>": "goal.run",
        "POST /api/goals/<id>/state": "app.use",
        "POST /api/goals/<id>/share": "app.use",
    },
    ids={"goals": "goal"},
    tables=("goals",),
    no_event={"PUT /api/goals/<id>"},
    sample=sample,
    changes=changes,
)
