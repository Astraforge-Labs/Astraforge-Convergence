# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import Facts


def sample(case):
    sync, item = "5" * 32, "6" * 32
    with case.app.db.write() as db:
        db.execute(
            "INSERT INTO syncs(id,project_id,connection_id,kind,settings,active,cursor,owner_id,owner,secret,created) VALUES(?,?,?,'jira','{\"project\": \"SECRET\"}',1,0,?,'Asha','',1)",
            (sync, case.project, case.connection, case.asha.id),
        )
        db.execute(
            "INSERT INTO sync_items(id,sync_id,project_id,task_id,remote_id,key,url,state,detail,conflict,base,version,local,checked) VALUES(?,?,?,?,'1','SECRET-1','https://x','conflict','SECRET','{\"title\": {\"here\": \"SECRET\", \"there\": \"x\"}}','{}','',1,1)",
            (item, sync, case.project, case.task),
        )
        db.execute("INSERT INTO sync_sending VALUES(?,?,?,NULL,1)", (sync, case.project, case.task))
        db.execute("INSERT INTO sync_comments VALUES(?,?,'1','x')", (item, case.project))
    return {"sync": sync, "sync_item": item}


def changes(do):
    jira = do(
        "POST /api/connections",
        {"connector": "jira", "fields": {"site": "acme", "email": "a@example.com", "token": "sk-very-secret-0001"}},
    )["id"]
    project = do("POST /api/projects", {"name": "Synced"})["id"]
    sync = do(
        "PUT /api/projects/<id>/sync",
        {"connection": jira, "project": "X", "states": {"To Do": "s0"}, "types": {"Task": "task"}},
        id=project,
    )["id"]
    do("POST /api/syncs/<id>/hook", id=sync)
    do("DELETE /api/syncs/<id>", id=sync)


facts = Facts(
    routes={
        "GET /api/projects/<id>/sync": "work.read",
        "PUT /api/projects/<id>/sync": "work.manage connection.use",
        "POST /api/syncs/look": "connection.use",
        "POST /api/syncs/<id>/run": "work.edit",
        "POST /api/syncs/<id>/hook": "work.manage",
        "DELETE /api/syncs/<id>": "work.manage",
        "POST /api/sync-items/<id>/settle": "work.edit",
    },
    no_event={"POST /api/syncs/look", "POST /api/syncs/<id>/run"},
    elsewhere={"POST /api/sync-items/<id>/settle"},
    ids={"syncs": "sync", "sync-items": "sync_item"},
    tables=("syncs", "sync_items", "sync_sending", "sync_comments"),
    sample=sample,
    changes=changes,
)
