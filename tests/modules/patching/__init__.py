# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import Facts


def sample(case):
    machine = case.app.part("patching").add_machine({"name": "web-1"})["id"]
    case.app.part("patching").bring(
        machine, '{"system": "ubuntu", "updates": [{"name": "openssl", "now": "1", "to": "2", "security": true}]}'
    )
    connection = case.app.connectors.list()[0]["id"]
    place = "e" * 32
    from astraforge import access

    with case.app.db.write() as db:
        team = db.execute("SELECT team_id FROM patch_machines WHERE id=?", (machine,)).fetchone()["team_id"]
        db.execute(
            "INSERT INTO patch_places(id,team_id,connection_id,repo,branch,person_id,author,created) VALUES(?,?,?,?,?,?,?,?)",
            (place, team, connection, "o/r", "main", access.current().id, "R", 1.0),
        )
        db.execute(
            "INSERT INTO patch_told(team_id,item,cve,time) VALUES(?,?,?,?)", (team, "openssl", "CVE-2020-1000", 1.0)
        )
        item = db.execute("SELECT id FROM patch_items WHERE machine_id=? AND name='openssl'", (machine,)).fetchone()[
            "id"
        ]
    return {"patch_place": place, "patch_machine": machine, "patch_item": item}


def changes(do):
    machine = do("POST /api/patching/machines", {"name": "web-1"})["id"]
    do("POST /api/patching/machines/<id>/report", {"text": '{"system": "ubuntu", "updates": []}'}, id=machine)
    do("DELETE /api/patching/machines/<id>", id=machine)
    do("PUT /api/patching/own", {"address": ""})


facts = Facts(
    routes={
        "GET /api/patching": "scan.read",
        "GET /api/patching/items": "scan.read",
        "GET /api/patching/items/<id>": "scan.read",
        "POST /api/patching/items/<id>/plan": "scan.read",
        "POST /api/patching/places": "scan.run code.read",
        "POST /api/patching/places/<id>/look": "scan.run",
        "DELETE /api/patching/places/<id>": "scan.run",
        "POST /api/patching/machines": "scan.run",
        "POST /api/patching/machines/<id>/report": "scan.run",
        "DELETE /api/patching/machines/<id>": "scan.run",
        "GET /api/patching/kits/<name>": "scan.read",
        "PUT /api/patching/own": "app.system",
        "POST /api/patching/own/<step>": "app.system",
    },
    ids={"places": "patch_place", "machines": "patch_machine", "items": "patch_item"},
    tables=("patch_places", "patch_machines", "patch_items", "patch_told"),
    no_event={"POST /api/patching/items/<id>/plan", "POST /api/patching/places/<id>/look"},
    elsewhere={"POST /api/patching/places", "DELETE /api/patching/places/<id>", "POST /api/patching/own/<step>"},
    sample=sample,
    changes=changes,
)
