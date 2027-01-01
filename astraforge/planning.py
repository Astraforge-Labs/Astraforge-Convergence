# SPDX-License-Identifier: AGPL-3.0-only
"""Backlog order, sprints with their history, capacity by person, and tickets that wait for other tickets."""

from __future__ import annotations

import json
import time

from . import access
from .db import Database, new_id
from .errors import AppError, Conflict, NotFound
from .history import changes, log
from .projects import same_version

SHARES = {"nothing": "Nothing", "state": "Only how far it is", "title": "Its title, date and how far it is"}
STAGES = ("Not started", "In progress", "In review", "Done")
GONE = "That sprint does not exist any more."


class Planning:
    def __init__(self, db: Database, projects):
        self.db, self.projects = db, projects

    # -- sprints ----------------------------------------------------------------------
    def of(self, db, project: str) -> list[dict]:
        rows = db.execute(
            "SELECT id,name,goal,starts,ends,state,people,start_report,end_report FROM sprints WHERE project_id=? ORDER BY CASE state WHEN 'active' THEN 0 WHEN 'planned' THEN 1 ELSE 2 END, created",
            (project,),
        ).fetchall()
        return [
            {**dict(r), **{k: json.loads(r[k]) if r[k] else None for k in ("people", "start_report", "end_report")}}
            for r in rows
        ]

    def _sprint(self, db, sprint: str):
        row = db.execute(
            "SELECT s.*,p.team_id FROM sprints s JOIN projects p ON p.id=s.project_id WHERE s.id=?", (sprint,)
        ).fetchone()
        access.reach(row and row["team_id"], "work.read", ("work",), GONE)
        self.db.lock(db, "projects", row["project_id"])
        return db.execute(
            "SELECT s.*,p.team_id FROM sprints s JOIN projects p ON p.id=s.project_id WHERE s.id=?", (sprint,)
        ).fetchone()

    @staticmethod
    def _values(data: dict) -> dict:
        from .projects import _date, _number, _text

        name, starts, ends = _text(data.get("name"), 80), _date(data.get("starts")), _date(data.get("ends"))
        if not name:
            raise AppError("Enter a name for the sprint.")
        if starts and ends and ends < starts:
            raise AppError("The sprint must end after it starts.")
        people = {
            _text(n, 80): _number(p, 0, 1000, "Capacity")
            for n, p in list((data.get("people") or {}).items())[:100]
            if _text(n, 80)
        }
        return {
            "name": name,
            "goal": _text(data.get("goal"), 1000),
            "starts": starts,
            "ends": ends,
            "people": json.dumps({n: p for n, p in people.items() if p}),
        }

    def add(self, project: str, data: dict) -> dict:
        values, sprint = self._values(data), new_id()
        with self.db.write() as db:
            team = self.projects._project(db, project)
            db.execute(
                "INSERT INTO sprints(id,project_id,name,goal,starts,ends,people,state,created) VALUES(?,?,?,?,?,?,?,'planned',?)",
                (sprint, project, *values.values(), time.time()),
            )
            log(db, "sprint.added", values["name"], team=team, item=project)
        return {"id": sprint}

    def change(self, sprint: str, data: dict) -> None:
        values = self._values(data)
        with self.db.write() as db:
            old = self._sprint(db, sprint)
            if old["state"] == "closed":
                raise Conflict("This sprint is closed. Its report stays as it is.")
            db.execute(
                "UPDATE sprints SET name=?,goal=?,starts=?,ends=?,people=? WHERE id=?", (*values.values(), sprint)
            )
            log(
                db,
                "sprint.changed",
                values["name"],
                team=old["team_id"],
                item=old["project_id"],
                **changes(old, values),
            )
            if old["state"] == "active":
                self._show(db, old["project_id"], {**dict(old), **values})

    def remove(self, sprint: str) -> None:
        with self.db.write() as db:
            old = self._sprint(db, sprint)
            if old["state"] != "planned":
                raise Conflict("Only a sprint that has not started can be removed.")
            db.execute("UPDATE tasks SET sprint_id=NULL WHERE sprint_id=?", (sprint,))
            db.execute("DELETE FROM sprints WHERE id=?", (sprint,))
            log(db, "sprint.removed", old["name"], team=old["team_id"], item=old["project_id"])

    @staticmethod
    def _show(db, project: str, sprint: dict | None) -> None:
        """The project line shows the active sprint, which the version before this one also reads."""
        total = sum(json.loads(sprint["people"]).values()) if sprint else 0
        db.execute(
            "UPDATE projects SET sprint=?,starts=?,ends=?,capacity=? WHERE id=?",
            (sprint["name"] if sprint else "", sprint and sprint["starts"], sprint and sprint["ends"], total, project),
        )

    @staticmethod
    def _tickets(db, sprint: str) -> list[dict]:
        """For the report, which everyone in the team reads later. Confidential tickets are not in it."""
        return [
            dict(r)
            for r in db.execute(
                "SELECT id,number,title,points,owner,stage FROM tasks WHERE sprint_id=? AND closed=0 ORDER BY number",
                (sprint,),
            ).fetchall()
        ]

    def start(self, sprint: str) -> dict:
        with self.db.write() as db:
            old = self._sprint(db, sprint)
            if old["state"] != "planned":
                raise Conflict("This sprint has started already.")
            running = db.execute(
                "SELECT name FROM sprints WHERE project_id=? AND state='active'", (old["project_id"],)
            ).fetchone()
            if running:
                raise Conflict(f"Close {running['name']} first. One sprint runs at a time.")
            tickets = self._tickets(db, sprint)
            report = {
                "time": time.time(),
                "points": sum(t["points"] for t in tickets),
                "capacity": sum(json.loads(old["people"]).values()),
                "tickets": tickets,
            }
            db.execute("UPDATE sprints SET state='active',start_report=? WHERE id=?", (json.dumps(report), sprint))
            self._show(db, old["project_id"], dict(old))
            log(
                db,
                "sprint.started",
                old["name"],
                f"{len(tickets)} tickets, {report['points']} points",
                old["team_id"],
                old["project_id"],
            )
        return report

    def close(self, sprint: str, to: str | None) -> dict:
        """What is not done moves to the next sprint or back to the backlog. The report never changes afterwards."""
        with self.db.write() as db:
            old = self._sprint(db, sprint)
            if old["state"] != "active":
                raise Conflict("Only a running sprint can be closed.")
            if (
                to
                and not db.execute(
                    "SELECT 1 AS ok FROM sprints WHERE id=? AND project_id=? AND state='planned'",
                    (to, old["project_id"]),
                ).fetchone()
            ):
                raise NotFound(GONE)
            tickets, began = self._tickets(db, sprint), json.loads(old["start_report"] or '{"tickets": []}')
            first, now = {t["id"] for t in began["tickets"]}, {t["id"] for t in tickets}
            done = [t for t in tickets if t["stage"] == 3]
            people: dict[str, int] = {}
            for t in done:
                people[t["owner"] or "Unassigned"] = people.get(t["owner"] or "Unassigned", 0) + t["points"]
            report = {
                "time": time.time(),
                "planned": began.get("points", 0),
                "done": sum(t["points"] for t in done),
                "people": people,
                "finished": done,
                "unfinished": [t for t in tickets if t["stage"] != 3],
                "added": [t for t in tickets if t["id"] not in first],
                "taken_out": [t for t in began["tickets"] if t["id"] not in now],
            }
            db.execute("UPDATE sprints SET state='closed',end_report=? WHERE id=?", (json.dumps(report), sprint))
            with self.db.everything(db):  # a confidential ticket moves on too
                db.execute("UPDATE tasks SET sprint_id=? WHERE sprint_id=? AND stage<3", (to or None, sprint))
            self._show(db, old["project_id"], None)
            log(
                db,
                "sprint.closed",
                old["name"],
                f"{len(done)} of {len(tickets)} tickets done",
                old["team_id"],
                old["project_id"],
            )
        return report

    def place(self, task_id: str, sprint: str | None, before: str | None, version: int | None = None) -> None:
        """Puts a ticket into a sprint or the backlog, above `before` or at the end."""
        with self.db.write() as db:
            task = self.projects._task(db, task_id)
            self.db.lock(db, "projects", task["project_id"])
            same_version(db, task_id, version)
            name = "Backlog"
            if sprint:
                row = db.execute(
                    "SELECT name,state FROM sprints WHERE id=? AND project_id=?", (sprint, task["project_id"])
                ).fetchone()
                if not row:
                    raise NotFound(GONE)
                if row["state"] == "closed":
                    raise Conflict("That sprint is closed.")
                name = row["name"]
            order = [
                (r["id"], r["rank"])
                for r in db.execute(
                    "SELECT id,rank FROM tasks WHERE project_id=? AND coalesce(sprint_id,'')=? AND id<>? ORDER BY rank,number",
                    (task["project_id"], sprint or "", task_id),
                ).fetchall()
            ]
            at = next((i for i, r in enumerate(order) if r[0] == before), len(order))
            low = order[at - 1][1] if at else (order[0][1] - 2048 if order else 0)
            high = order[at][1] if at < len(order) else low + 2048
            rank = (low + high) / 2
            db.execute(
                "UPDATE tasks SET sprint_id=?,rank=?,version=version+1,updated=? WHERE id=?",
                (sprint or None, rank, time.time(), task_id),
            )
            if high - low < 1e-6:
                ids = [r[0] for r in order]
                ids.insert(at, task_id)
                for index, item in enumerate(ids, 1):
                    db.execute("UPDATE tasks SET rank=? WHERE id=?", (index * 1024, item))
            if (task["sprint_id"] or "") != (sprint or ""):
                was = db.execute("SELECT name FROM sprints WHERE id=?", (task["sprint_id"] or "",)).fetchone()
                log(
                    db,
                    "task.planned",
                    task["title"],
                    team=task["team_id"],
                    item=task_id,
                    before={"sprint": was["name"] if was else "Backlog"},
                    after={"sprint": name},
                )

    # -- waiting for other tickets ---------------------------------------------------------
    def share(self, project: str, what: str) -> None:
        if what not in SHARES:
            raise AppError("Choose what other teams may see.")
        with self.db.write() as db:
            team = self.projects._project(db, project)
            old = db.execute("SELECT name,shares FROM projects WHERE id=?", (project,)).fetchone()
            db.execute("UPDATE projects SET shares=? WHERE id=?", (what, project))
            log(
                db,
                "project.shared",
                old["name"],
                team=team,
                item=project,
                before={"other_teams_see": old["shares"]},
                after={"other_teams_see": what},
            )

    def wait_for(self, task_id: str, other: str) -> dict:
        """`task_id` cannot finish before `other`. The person must be able to see both."""
        with self.db.write() as db:
            task, needed = self.projects._task(db, task_id), None
            needed = db.execute(
                "SELECT t.id,t.project_id,t.title,p.team_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?",
                (str(other or ""),),
            ).fetchone()
            if not needed or not access.current().can("work.read", needed["team_id"]):
                raise NotFound("That ticket does not exist, or you may not see it.")
        if self._leads_to(needed["id"], task_id):
            raise Conflict("These tickets would wait for each other.")
        link = new_id()
        with self.db.write() as db:
            if not db.execute(
                "INSERT INTO task_needs(id,project_id,task_id,other_project,other_task,created) VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (link, task["project_id"], task_id, needed["project_id"], needed["id"], time.time()),
            ).rowcount:
                raise Conflict("It waits for that ticket already.")
            log(db, "task.waits", task["title"], team=task["team_id"], item=task_id)
        return {"id": link}

    def _leads_to(self, start: str, goal: str) -> bool:
        with access.acting_as(access.SYSTEM):  # a circle can run through teams that this person does not see
            seen, open_ = set(), [start]
            while open_:
                at = open_.pop()
                if at == goal:
                    return True
                if at not in seen and len(seen) < 5000:
                    seen.add(at)
                    open_ += [
                        r["other_task"] for r in self.db.rows("SELECT other_task FROM task_needs WHERE task_id=?", at)
                    ]
        return False

    def stop_waiting(self, link: str) -> None:
        with self.db.write() as db:
            row = db.execute(
                "SELECT n.task_id,t.title,p.team_id FROM task_needs n JOIN projects p ON p.id=n.project_id JOIN tasks t ON t.id=n.task_id WHERE n.id=?",
                (link,),
            ).fetchone()
            access.reach(row and row["team_id"], "work.read", ("work",), "That link does not exist any more.")
            db.execute("DELETE FROM task_needs WHERE id=?", (link,))
            log(db, "task.waits_not", row["title"], team=row["team_id"], item=row["task_id"])

    def around(self, task_id: str) -> dict:
        """What this ticket waits for, and what waits for it. The caller has checked access to the ticket itself."""
        return {
            "needs": self._sides("n.task_id=?", "other_task", task_id),
            "needed_by": self._sides("n.other_task=?", "task_id", task_id),
        }

    def _sides(self, where: str, side: str, *values) -> list[dict]:
        person, found = access.current(), []
        with access.acting_as(access.SYSTEM):
            rows = self.db.rows(
                f"SELECT n.id AS link,n.task_id AS mine,t.id,t.project_id,t.number,t.title,t.stage,t.due,p.name AS project,p.code,p.team_id,p.shares,t.closed+p.closed AS closed FROM task_needs n JOIN tasks t ON t.id=n.{side} JOIN projects p ON p.id=t.project_id WHERE {where} ORDER BY n.created",  # astraforge-ignore: python-sql-text the added parts are our own text
                *values,
            )
        mine = (
            {
                r["id"]
                for r in self.db.rows(
                    f"SELECT id FROM tasks WHERE id IN ({','.join('?' * len(rows))})",  # astraforge-ignore: python-sql-text only ? marks are added
                    *(r["id"] for r in rows),
                )
            }
            if rows
            else set()
        )
        for r in rows:
            sees = person.can("work.read", r["team_id"]) and r["id"] in mine
            what = "all" if sees else "nothing" if r["closed"] else r["shares"]
            found.append(
                {
                    "link": r["link"],
                    "mine": r["mine"],
                    "id": r["id"] if sees else None,
                    "project_id": r["project_id"] if sees else None,
                    "project": r["project"] if sees else "Confidential" if r["closed"] else "Another team",
                    "code": r["code"] if sees else None,
                    "number": r["number"] if sees else None,
                    "title": r["title"]
                    if what in ("all", "title")
                    else "A confidential ticket"
                    if r["closed"]
                    else "A ticket of another team",
                    "due": r["due"] if what in ("all", "title") else None,
                    "stage": r["stage"] if what != "nothing" else None,
                    "progress": STAGES[r["stage"]] if what != "nothing" else "Not shown",
                }
            )
        return found

    def blocked(self, project: str) -> set[str]:
        """Tickets with something unfinished in front of them, as far as this person may know it."""
        return {
            r["mine"]
            for r in self._sides("n.project_id=?", "other_task", project)
            if r["stage"] is not None and r["stage"] < 3
        }
