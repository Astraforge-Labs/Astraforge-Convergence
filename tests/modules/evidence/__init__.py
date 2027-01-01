# SPDX-License-Identifier: AGPL-3.0-only
from astraforge import access
from tests.modules import Facts


def sample(case):
    return {"access_review": case.app.part("evidence").start_review(case.red)["id"]}


def changes(do):
    place = do("POST /api/environments", {"name": "Test", "repo": "o/e"})["id"]
    do(
        "POST /api/evidence/<id>/export",
        id=do("POST /api/releases", {"environment": place, "version": "1.0", "commit": "b" * 40})["id"],
    )
    team = do(
        "POST /api/teams", {"name": "Reviewed", "division": do("POST /api/divisions", {"name": "Reviewed"})["id"]}
    )["id"]
    with access.acting_as(access.SYSTEM):
        person = do.__self__.app.people.add_person("Rae", "rae@example.com")
    do("POST /api/teams/<id>/members", {"person": person, "role": "developer"}, id=team)
    review = do("POST /api/teams/<id>/access-reviews", id=team)["id"]
    do(
        "POST /api/access-reviews/<id>/finish",
        {"decisions": [{"person": person, "role": "developer", "keep": True}]},
        id=review,
    )


facts = Facts(
    routes={
        "GET /api/evidence": "evidence.read",
        "GET /api/evidence/<id>": "evidence.read",
        "POST /api/evidence/<id>/export": "evidence.export",
        "POST /api/teams/<id>/access-reviews": "access.review",
        "POST /api/access-reviews/<id>/finish": "access.review",
    },
    ids={"evidence": "release", "access-reviews": "access_review"},
    tables=("access_reviews",),
    sample=sample,
    changes=changes,
)
