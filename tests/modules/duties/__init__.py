# SPDX-License-Identifier: AGPL-3.0-only
from astraforge import access
from tests.modules import Facts

PLAN = {"kind": "joiner", "name": "SECRET steps", "steps": [{"title": "SECRET step", "days": 1, "who": "person:"}]}


def sample(case):
    s = case.app.part("duties")
    plan = s.lists.save_plan(PLAN)["id"]
    made = s.lists.begin({"plan": plan, "name": "SECRET person"})["id"]
    audit = s.audits.add({"title": "SECRET audit", "starts": "2026-01-01", "ends": "2026-12-31"})["id"]
    return {
        "duty": s.duties.save({"title": "SECRET duty", "every": 90})["id"],
        "step_plan": plan,
        "step_list": made,
        "step": case.app.db.one("SELECT id FROM steps WHERE list_id=?", made)["id"],
        "audit": audit,
        "audit_item": s.audits.ask(audit, {"text": "SECRET question", "person": access.current().id})["id"],
    }


def changes(do):
    app = do.__self__.app
    duty = do("POST /api/duties", {"title": "Look", "every": 30})["id"]
    do("PUT /api/duties/<id>", {"title": "Look again", "every": 30}, id=duty)
    do("POST /api/duties/<id>/done", {"note": "Done"}, id=duty)
    do("DELETE /api/duties/<id>", id=duty)
    do("POST /api/duty-start", {})
    plan = do("POST /api/step-plans", {**PLAN, "name": "Steps", "steps": [{"title": "One", "who": "person:"}]})["id"]
    do("PUT /api/step-plans/<id>", {**PLAN, "name": "Steps", "steps": [{"title": "One", "who": "person:"}]}, id=plan)
    made = do("POST /api/step-lists", {"plan": plan, "name": "Someone"})["id"]
    do("POST /api/steps/<id>/done", id=app.db.one("SELECT id FROM steps WHERE list_id=?", made)["id"])
    do("DELETE /api/step-lists/<id>", id=made)
    do("DELETE /api/step-plans/<id>", id=plan)
    audit = do("POST /api/audits", {"title": "Year", "starts": "2026-01-01", "ends": "2026-12-31"})["id"]
    item = do("POST /api/audits/<id>/questions", {"text": "Why?", "person": access.LOCAL_PERSON.id}, id=audit)["id"]
    do("POST /api/audits/<id>/sample", {"from": "releases"}, id=audit)
    do("POST /api/audit-items/<id>/answer", {"text": "So"}, id=item)
    do("PUT /api/audit-items/<id>", {"result": "fine"}, id=item)
    do("POST /api/audits/<id>/export", id=audit)
    do("POST /api/audits/<id>/finish", id=audit)


facts = Facts(
    routes={
        "GET /api/duties": "app.use",
        "POST /api/duties": "access.review",
        "PUT /api/duties/<id>": "access.review",
        "DELETE /api/duties/<id>": "access.review",
        "POST /api/duties/<id>/done": "app.use",
        "POST /api/duty-start": "access.review",
        "GET /api/step-lists": "team.manage",
        "POST /api/step-lists": "team.manage",
        "DELETE /api/step-lists/<id>": "team.manage",
        "POST /api/step-plans": "team.manage",
        "PUT /api/step-plans/<id>": "team.manage",
        "DELETE /api/step-plans/<id>": "team.manage",
        "POST /api/steps/<id>/done": "app.use",
        "GET /api/audits": "evidence.read",
        "POST /api/audits": "evidence.export",
        "GET /api/audits/<id>": "evidence.read",
        "POST /api/audits/<id>/questions": "evidence.export",
        "POST /api/audits/<id>/sample": "evidence.export",
        "POST /api/audits/<id>/finish": "evidence.export",
        "POST /api/audits/<id>/export": "evidence.export",
        "POST /api/audit-items/<id>/answer": "app.use",
        "PUT /api/audit-items/<id>": "evidence.export",
    },
    ids={
        "duties": "duty",
        "step-lists": "step_list",
        "step-plans": "step_plan",
        "steps": "step",
        "audits": "audit",
        "audit-items": "audit_item",
    },
    tables=("duties", "step_plans", "step_lists", "steps", "audits", "audit_items"),
    sample=sample,
    changes=changes,
)
