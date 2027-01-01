# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import Facts


def sample(case):
    away, link = case.app.part("calendar").add_away({"starts": "2027-01-04", "ends": "2027-01-05"})["id"], "9" * 32
    from astraforge import access

    with case.app.db.write() as db:
        team = db.execute("SELECT team_id FROM calendar_away WHERE id=?", (away,)).fetchone()["team_id"]
        db.execute(
            "INSERT INTO calendar_links(id,person_id,name,secret_ref,created) VALUES(?,?,'SECRET calendar','',1)",
            (link, access.current().id),
        )
        release = db.execute("SELECT id FROM releases WHERE team_id=?", (team,)).fetchone()
        if release:
            db.execute("INSERT INTO calendar_releases(release_id,team_id,at) VALUES(?,?,1)", (release["id"], team))
    return {"away": away, "calendar_link": link}


def changes(do):
    away = do("POST /api/calendar/away", {"starts": "2027-01-04"})["id"]
    do("DELETE /api/calendar/away/<id>", id=away)


facts = Facts(
    routes={
        "GET /api/calendar": "app.use",
        "POST /api/calendar/links": "app.use",
        "DELETE /api/calendar/links/<id>": "app.use",
        "POST /api/calendar/away": "work.edit",
        "DELETE /api/calendar/away/<id>": "app.use",
        "PUT /api/calendar/releases/<id>": "pipeline.read",
        "POST /api/calendar/invite": "app.use",
        "POST /api/calendar/events/<id>/tell": "app.use",
        "GET /api/calendar/events/<id>/file": "app.use",
    },
    ids={"calendar": "away"},
    tables=("calendar_away", "calendar_links"),
    no_event={"POST /api/calendar/links", "DELETE /api/calendar/links/<id>"},
    elsewhere={"PUT /api/calendar/releases/<id>", "POST /api/calendar/invite", "POST /api/calendar/events/<id>/tell"},
    sample=sample,
    changes=changes,
)
