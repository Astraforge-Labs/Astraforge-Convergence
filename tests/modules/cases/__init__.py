# SPDX-License-Identifier: AGPL-3.0-only
from astraforge import access
from tests.modules import Facts

CASE = {"title": "SECRET case", "reason": "SECRET reason", "first": "2026-01-01", "last": "2030-01-01"}


def sample(case):
    """A person without rights is what both are about. The one who asks is the person of the personal edition, who needs no second one."""
    s, someone = case.app.part("cases"), case.app.people.everyone()[0]["id"]
    with access.acting_as(access.LOCAL_PERSON):
        return {
            "case": s.cases.ask({**CASE, "people": [someone]})["id"],
            "hold": s.holds.start({"kind": "person", "target": someone, "reason": "SECRET reason"})["id"],
        }


def changes(do):
    app = do.__self__.app
    with access.acting_as(access.LOCAL_PERSON):
        someone = app.people.add_person("Sam", "sam@example.com")
    case = do("POST /api/cases", {**CASE, "people": [someone]})["id"]
    with access.acting_as(access.SYSTEM), app.db.write() as db:
        db.execute("INSERT INTO memories(id,person_id,text,created) VALUES('m1',?,'Likes tea',1790000000)", (someone,))
    do("POST /api/cases/<id>/search", id=case)
    do("POST /api/cases/<id>/read", {"item": "personal.memory:m1"}, id=case)
    do("POST /api/cases/<id>/export", id=case)
    do("POST /api/cases/<id>/end", id=case)
    hold = do("POST /api/holds", {"kind": "person", "target": someone, "reason": "A court"})["id"]
    do("POST /api/holds/<id>/end", {"reason": "It is over"}, id=hold)


facts = Facts(
    routes={
        "GET /api/cases": "case.manage",
        "POST /api/cases": "case.manage",
        "POST /api/cases/<id>/search": "case.manage",
        "POST /api/cases/<id>/read": "case.manage",
        "POST /api/cases/<id>/export": "case.manage",
        "POST /api/cases/<id>/end": "case.manage",
        "POST /api/holds": "case.manage",
        "POST /api/holds/<id>/end": "case.manage",
    },
    ids={"cases": "case", "holds": "hold"},
    sample=sample,
    changes=changes,
)
