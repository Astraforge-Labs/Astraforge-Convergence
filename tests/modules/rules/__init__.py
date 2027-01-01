# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import Facts

RULE = {"name": "Hand over", "trigger": "moved", "actions": [{"do": "priority", "value": "4"}]}


def sample(case):
    rules = case.app.part("rules")
    rule = rules.save(case.project, {**RULE, "name": "SECRET rule", "trigger": "daily"})["id"]
    rules._note({"id": rule, "project_id": case.project, "name": "SECRET rule"}, case.task, "done", "SECRET")
    return {"rule": rule}


def changes(do):
    project = do("POST /api/projects", {"name": "With rules"})["id"]
    rule = do("POST /api/projects/<id>/rules", RULE, id=project)["id"]
    do("PUT /api/rules/<id>", {**RULE, "active": False}, id=rule)
    do("DELETE /api/rules/<id>", id=rule)


facts = Facts(
    routes={
        "GET /api/projects/<id>/rules": "work.read",
        "POST /api/projects/<id>/rules": "work.manage",
        "PUT /api/rules/<id>": "work.manage",
        "DELETE /api/rules/<id>": "work.manage",
    },
    ids={"rules": "rule"},
    tables=("rules", "rule_runs"),
    sample=sample,
    changes=changes,
)
