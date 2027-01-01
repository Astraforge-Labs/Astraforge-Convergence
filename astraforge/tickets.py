# SPDX-License-Identifier: AGPL-3.0-only
"""The ticket page: comments with mentions, watchers, files, linked work and the history of one ticket."""

from __future__ import annotations

import json
import re
import time

from . import access, board
from .db import Database, new_id
from .errors import AppError, NotFound
from .files import PICTURES, answer
from .history import log
from .web import Response

FILE_LIMIT, FILES, PROJECT_LIMIT = 10 * 1024 * 1024, 100, 1024 * 1024 * 1024
OTHERS = {"pdf": b"%PDF-", "zip": b"PK", "docx": b"PK", "xlsx": b"PK", "pptx": b"PK"}
TEXTS = ("txt", "md", "csv", "json", "log", "yml", "yaml", "xml", "sarif", "patch", "diff")
WORK = ("branch", "commit", "comparison", "pull", "run", "test", "scan", "report", "deployment", "review")
TICKET = re.compile(r"(?<![A-Z0-9])([A-Z][A-Z0-9]{1,9})-(\d{1,9})(?!\d)")
GONE = "That task no longer exists."


def check_file(name: str, data: bytes) -> str:
    """The type to answer with. What a file is called must match what it contains."""
    ending = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ending in PICTURES and data.startswith(PICTURES[ending][0]) and (ending != "webp" or data[8:12] == b"WEBP"):
        return PICTURES[ending][1]
    if ending in OTHERS and data.startswith(OTHERS[ending]):
        return "application/octet-stream"
    if ending in TEXTS and b"\0" not in data:
        try:
            data.decode("utf-8")
            return "application/octet-stream"
        except UnicodeDecodeError:
            pass
    allowed = ", ".join(sorted({*PICTURES, *OTHERS, *TEXTS}))
    raise AppError(f"This file cannot be added. Its content must match its ending. Allowed: {allowed}.")


class Tickets:
    def __init__(self, db: Database, people, notices):
        self.db, self.people, self.notices, self.planning = db, people, notices, None
        self.store = None  # set by the app: where the content of files lies
        self.tell = lambda db, task, event, more=None: None  # set by the app: says that something happened to a ticket

    def _task(self, db, task_id: str):
        row = db.execute(
            "SELECT t.*,p.team_id,p.name AS project,p.design,p.code FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?",
            (task_id,),
        ).fetchone()
        access.reach(row and row["team_id"], "work.read", ("work",), GONE)
        return row

    def page(self, task_id: str) -> dict:
        with self.db.read() as db:
            task = dict(self._task(db, task_id))
            design = board.read(task.pop("design"))
            me = access.current().id
            comments = [
                dict(r)
                for r in db.execute(
                    "SELECT id,person_id,author,text,created,edited FROM comments WHERE task_id=? ORDER BY created",
                    (task_id,),
                ).fetchall()
            ]
            files = [
                dict(r)
                for r in db.execute(
                    "SELECT id,name,type,size,author,created FROM attachments WHERE task_id=? ORDER BY created",
                    (task_id,),
                ).fetchall()
            ]
            watching = [
                r["person_id"]
                for r in db.execute("SELECT person_id FROM watchers WHERE task_id=?", (task_id,)).fetchall()
            ]
            with self.db.everything(
                db
            ):  # whoever sees a ticket sees what happened to it, also without a right to the whole history
                events = [
                    dict(r)
                    for r in db.execute(
                        "SELECT time,action,person,target,result,old_values,new_values FROM activity WHERE item=? AND team_id=? ORDER BY id DESC LIMIT 200",
                        (task_id, task["team_id"]),
                    ).fetchall()
                ]
            links = [
                {**dict(r), "status": "", "time": None}
                for r in db.execute(
                    "SELECT id,kind,label,target FROM task_links WHERE task_id=?", (task_id,)
                ).fetchall()
            ]
            links += [
                dict(r)
                for r in db.execute(
                    "SELECT id,kind,label,target,status,time FROM linked_work WHERE task_id=? ORDER BY time DESC LIMIT 200",
                    (task_id,),
                ).fetchall()
            ]
            below = [
                dict(r)
                for r in db.execute(
                    "SELECT id,number,title,type,stage FROM tasks WHERE parent_id=? ORDER BY number", (task_id,)
                ).fetchall()
            ]
            parent = db.execute(
                "SELECT id,number,title,type FROM tasks WHERE id=?", (task["parent_id"] or "",)
            ).fetchone()
        for comment in comments:
            comment["own"] = comment.pop("person_id") == me
        for event in events:
            event["before"], event["after"] = (json.loads(event.pop(k) or "{}") for k in ("old_values", "new_values"))
        return {
            **task,
            "fields": json.loads(task["fields"]),
            "state": board.state_of(design, task["state"], task["stage"])["id"],
            "design": design,
            "key": f"{task['code']}-{task['number']}" if task["code"] else "",
            "comments": comments,
            "files": files,
            "watching": me in watching,
            "watchers": len(watching),
            "history": events,
            "links": links,
            **self.planning.around(task_id),
            "below": below,
            "parent": dict(parent) if parent else None,
        }

    def team(self, project: str) -> list[dict]:
        """Who can see this project, for the owner field and for mentions."""
        row = self.db.one("SELECT team_id FROM projects WHERE id=?", project)
        access.reach(row and row["team_id"], "work.read", ("work",), "That project no longer exists.")
        return self.people.who_can("work.read", row["team_id"], project=project)

    # -- comments -----------------------------------------------------------------
    def comment(self, task_id: str, text) -> dict:
        text = str(text or "").strip()[:20000]
        if not text:
            raise AppError("Write a comment first.")
        person, comment = access.current(), new_id()
        with self.db.write() as db:
            task = self._task(db, task_id)
            db.execute(
                "INSERT INTO comments(id,task_id,project_id,person_id,author,text,created) VALUES(?,?,?,?,?,?,?)",
                (comment, task_id, task["project_id"], person.id, person.name, text, time.time()),
            )
            log(db, "comment.added", task["title"], team=task["team_id"], item=task_id)
            named = self._mentioned(db, text, task["team_id"], task["project_id"])
            self.notices.tell(db, task, "mentioned", named)
            self.notices.tell(db, task, "commented", self.notices.interested(db, task) - named)
            if not person.id.startswith("rule:"):
                db.execute(
                    "INSERT INTO watchers VALUES(?,?,?) ON CONFLICT DO NOTHING",
                    (task_id, task["project_id"], person.id),
                )
            self.notices.announce(db, task, "commented", f"{person.name} commented")
            self.tell(db, task, "commented")
        return {"id": comment}

    def _mentioned(self, db, text: str, team: str, project: str) -> set[str]:
        """Only people who can see the ticket. Naming someone else tells them nothing and gives them nothing."""
        found, rest = set(), text.lower()
        for person in sorted(self.people.who_can("work.read", team, db, project), key=lambda p: -len(p["name"])):
            name = "@" + person["name"].lower()
            if re.search(re.escape(name) + r"(?!\w)", rest):
                found.add(person["id"])
                rest = rest.replace(name, " ")
        return found

    def _own_comment(self, db, comment: str):
        row = db.execute(
            "SELECT c.*,p.team_id FROM comments c JOIN projects p ON p.id=c.project_id WHERE c.id=?", (comment,)
        ).fetchone()
        access.reach(row and row["team_id"], "work.read", ("work",), "That comment does not exist any more.")
        return row

    def edit_comment(self, comment: str, text) -> None:
        text = str(text or "").strip()[:20000]
        with self.db.write() as db:
            row = self._own_comment(db, comment)
            if row["person_id"] != access.current().id or not text:
                raise AppError("You can change only your own comments, and a comment needs text.")
            db.execute("UPDATE comments SET text=?,edited=? WHERE id=?", (text, time.time(), comment))
            log(db, "comment.changed", "Comment", team=row["team_id"], item=row["task_id"])

    def remove_comment(self, comment: str) -> None:
        with self.db.write() as db:
            row = self._own_comment(db, comment)
            if row["person_id"] != access.current().id:
                access.require("work.manage", row["team_id"])
            db.execute("DELETE FROM comments WHERE id=?", (comment,))
            log(db, "comment.removed", "Comment", team=row["team_id"], item=row["task_id"])

    def watch(self, task_id: str, on: bool) -> None:
        with self.db.write() as db:
            task, person = self._task(db, task_id), access.current().id
            if on:
                db.execute(
                    "INSERT INTO watchers VALUES(?,?,?) ON CONFLICT DO NOTHING", (task_id, task["project_id"], person)
                )
            else:
                db.execute("DELETE FROM watchers WHERE task_id=? AND person_id=?", (task_id, person))

    # -- files --------------------------------------------------------------------
    def attach(self, task_id: str, name, data: bytes) -> dict:
        name = re.sub(r"[\x00-\x1f\x7f/\\]", "", str(name or "").strip())[-150:] or "file"
        if len(data) > FILE_LIMIT:
            raise AppError("A file can have up to 10 MB.")
        kind, file, person = check_file(name, data), new_id(), access.current()
        with self.db.read() as db:
            self._task(db, task_id)  # nothing is put away for a ticket that this person may not see
        self.store.check(data)
        key = (
            self.store.put(data) if self.store.outside else ""
        )  # in the database the content stays beside the file, where the rules of the ticket guard it
        with self.db.write() as db:
            task = self._task(db, task_id)
            self.db.lock(db, "projects", task["project_id"])
            count = db.execute("SELECT count(*) AS n FROM attachments WHERE task_id=?", (task_id,)).fetchone()["n"]
            used = db.execute(
                "SELECT coalesce(sum(size),0) AS n FROM attachments WHERE project_id=?", (task["project_id"],)
            ).fetchone()["n"]
            if count >= FILES or int(used) + len(data) > PROJECT_LIMIT:
                raise AppError("There is no room for another file. Remove one first.")
            db.execute(
                "INSERT INTO attachments(id,task_id,project_id,name,type,size,data,person_id,author,created,stored_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    file,
                    task_id,
                    task["project_id"],
                    name,
                    kind,
                    len(data),
                    b"" if key else data,
                    person.id,
                    person.name,
                    time.time(),
                    key,
                ),
            )
            log(db, "file.added", name, team=task["team_id"], item=task_id)
        return {"id": file}

    def _file(self, db, file: str, columns: str = "a.name,a.task_id,a.person_id"):
        row = db.execute(
            f"SELECT {columns},p.team_id FROM attachments a JOIN projects p ON p.id=a.project_id WHERE a.id=?", (file,)
        ).fetchone()
        access.reach(row and row["team_id"], "work.read", ("work",), "That file does not exist any more.")
        return row

    def download(self, file: str) -> Response:
        with self.db.read() as db:
            row = self._file(db, file, "a.name,a.type,a.data,a.stored_id")
        return answer(
            row["name"], row["type"], self.store.get(row["stored_id"]) if row["stored_id"] else bytes(row["data"])
        )

    def detach(self, file: str) -> None:
        with self.db.write() as db:
            row = self._file(db, file, "a.name,a.task_id,a.person_id,a.stored_id")
            if row["person_id"] != access.current().id:
                access.require("work.manage", row["team_id"])
            db.execute("DELETE FROM attachments WHERE id=?", (file,))
            log(db, "file.removed", row["name"], team=row["team_id"], item=row["task_id"])
        self.store.drop(filter(None, [row["stored_id"]]))

    # -- linked work ----------------------------------------------------------------
    def record(
        self,
        team: str,
        text: str,
        kind: str,
        target: str,
        label: str,
        status: str = "",
        at: float | None = None,
        fresh: bool = False,
    ) -> int:
        """Links a branch, run, scan or release to every ticket whose number stands in `text`, such as PAY-12.

        A message that arrives again changes the same link, and an older message does not replace a newer one.
        The answer is the number of tickets, or with `fresh` only of those that did not have this link before.
        """
        if kind not in WORK:
            raise AppError("Unknown link.")
        found, at = 0, at or time.time()
        with (
            self.db.write() as db,
            self.db.everything(db),
        ):  # whoever scans or releases may have no right to tickets, and sees only a number
            for code, number in sorted(set(TICKET.findall(text[:5000].upper())))[:20]:
                task = db.execute(
                    "SELECT t.id,t.title,t.project_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE p.code=? AND p.team_id=? AND t.number=?",
                    (code, team, int(number)),
                ).fetchone()
                if not task:
                    continue
                before = db.execute(
                    "SELECT status FROM linked_work WHERE task_id=? AND kind=? AND target=?",
                    (task["id"], kind, target[:2000]),
                ).fetchone()
                changed = db.execute(
                    """INSERT INTO linked_work(id,task_id,project_id,kind,label,target,status,time) VALUES(?,?,?,?,?,?,?,?)
                                        ON CONFLICT(task_id,kind,target) DO UPDATE SET label=excluded.label,status=excluded.status,time=excluded.time WHERE linked_work.time<=excluded.time""",
                    (new_id(), task["id"], task["project_id"], kind, label[:200], target[:2000], status[:60], at),
                ).rowcount
                found += before is None or not fresh
                if changed and (before is None or before["status"] != status[:60]):
                    self.tell(
                        db,
                        {"id": task["id"], "project_id": task["project_id"]},
                        "linked",
                        {"label": label[:200], "status": status[:60]},
                    )
                    log(db, "work.linked", label[:200], status[:60] or "linked", team=team, item=task["id"])
        return found

    def links_of(self, given: dict) -> dict:
        """From a pipeline: a link that names its tickets itself."""
        team = access.team_for_new("work.edit", given.get("team"))
        target = str(given.get("url") or "")
        if not target.startswith(("https://", "http://")):
            raise AppError("Enter a full web address.")
        at = given.get("time")
        return {
            "linked": self.record(
                team,
                f"{given.get('tickets') or ''} {given.get('text') or ''}",
                str(given.get("kind") or ""),
                target,
                str(given.get("label") or target),
                str(given.get("status") or ""),
                float(at) if at else None,
            )
        }


def open_ticket(tickets: Tickets, key: str) -> dict:
    """Finds a ticket by its short name, such as PAY-12."""
    found = TICKET.fullmatch(key.strip().upper())
    where, teams = access.only("work.read", "p.team_id")
    row = tickets.db.one(
        f"SELECT t.id,t.project_id AS project FROM tasks t JOIN projects p ON p.id=t.project_id WHERE p.code=? AND t.number=? AND {where}",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
        *((found[1], int(found[2])) if found else ("", 0)),
        *teams,
    )
    if not row:
        raise NotFound(GONE)
    return row
