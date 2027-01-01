# SPDX-License-Identifier: AGPL-3.0-only
"""Steps for someone who joins or leaves. A step belongs to a person of the team, or goes as a request to another team. No step gives a right by itself."""

from __future__ import annotations

import datetime
import json
import time

from ... import access
from ...db import new_id
from ...errors import AppError, NotFound
from ...history import log
from .duties import Duties, day

KINDS, GONE = {"joiner": "joins", "leaver": "leaves"}, "Those steps do not exist any more."


class Lists:
    def __init__(self, app):
        self.app, self.db, self.people, self.notices = app, app.db, app.people, app.notices

    def _row(self, table: str, item: str) -> dict:
        row = self.db.one(
            {"plans": "SELECT * FROM step_plans WHERE id=?", "lists": "SELECT * FROM step_lists WHERE id=?"}[table],
            item,
        )
        access.reach(row and row["team_id"], "team.manage", ("team",), GONE)
        return row

    def _desks(self) -> dict[str, str]:
        return {d["id"]: d["name"] for d in self.app.part("requests").page()["desks"]}

    # -- plans --------------------------------------------------------------------------------
    def save_plan(self, data: dict, plan: str | None = None) -> dict:
        kind, name, steps, out = (
            data.get("kind"),
            " ".join(str(data.get("name") or "").split())[:80],
            data.get("steps"),
            [],
        )
        if kind not in KINDS or not name or not isinstance(steps, list) or not 1 <= len(steps) <= 30:
            raise AppError("Choose joiner or leaver, a name, and 1 to 30 steps.")
        team, desks = (
            self._row("plans", plan)["team_id"] if plan else access.team_for_new("team.manage", data.get("team")),
            self._desks(),
        )
        for s in steps:
            title = " ".join(str(s.get("title") or "").split())[:160] if isinstance(s, dict) else ""
            who, _, item = str(s.get("who") or "").partition(":") if title else ("", "", "")
            try:
                days = int(s.get("days") or 0) if title else 999
            except (TypeError, ValueError):
                days = 999
            if not title or not -90 <= days <= 90 or who not in ("person", "desk"):
                raise AppError("Each step needs a title, a day from 90 before to 90 after, and who does it.")
            if who == "desk" and item not in desks:
                raise NotFound("That team does not take requests.")
            out.append(
                {
                    "title": title,
                    "days": days,
                    "who": f"{who}:{item if who == 'desk' else self.app.part('duties').duties.person(team, item)[0]}",
                }
            )
        with self.db.write() as db:
            if plan:
                db.execute(
                    "UPDATE step_plans SET kind=?,name=?,steps=?,auto=? WHERE id=?",
                    (kind, name, json.dumps(out), int(bool(data.get("auto"))), plan),
                )
            else:
                plan = new_id()
                db.execute(
                    "INSERT INTO step_plans VALUES(?,?,?,?,?,?,?,?)",
                    (
                        plan,
                        team,
                        kind,
                        name,
                        json.dumps(out),
                        int(bool(data.get("auto"))),
                        access.current().id,
                        time.time(),
                    ),
                )
            log(db, "steps.plan", name, f"{len(out)} steps", team, plan)
        return {"id": plan}

    def remove_plan(self, plan: str) -> None:
        row = self._row("plans", plan)
        with self.db.write() as db:
            db.execute("DELETE FROM step_plans WHERE id=?", (plan,))
            log(db, "steps.plan", row["name"], "removed", row["team_id"], plan)

    # -- one person -----------------------------------------------------------------------------
    def begin(self, data: dict) -> dict:
        plan, name, first = (
            self._row("plans", str(data.get("plan") or "")),
            " ".join(str(data.get("name") or "").split())[:80],
            day(data.get("day") or Duties.today()),
        )
        if not name:
            raise AppError("Enter the name of the person.")
        made, now, me, desks, asks = new_id(), time.time(), access.current(), self._desks(), []
        about = f"{name} {KINDS[plan['kind']]} on {first}"
        with self.db.write() as db:
            db.execute(
                "INSERT INTO step_lists VALUES(?,?,?,?,?,?,?,?,?,NULL)",
                (made, plan["team_id"], plan["kind"], name, plan["name"], first, me.id, me.name, now),
            )
            for n, s in enumerate(json.loads(plan["steps"])):
                step, (who, _, item) = new_id(), s["who"].partition(":")
                due = (datetime.date.fromisoformat(first) + datetime.timedelta(days=s["days"])).isoformat()
                person = (
                    {"id": "", "name": desks.get(item, "Nobody takes this any more")}
                    if who == "desk"
                    else db.execute("SELECT id,name FROM people WHERE id=? AND status='active'", (item,)).fetchone()
                    or {"id": me.id, "name": me.name}
                )
                db.execute(
                    "INSERT INTO steps(id,list_id,team_id,position,title,about,due,owner_id,owner) VALUES(?,?,?,?,?,?,?,?,?)",
                    (step, made, plan["team_id"], n, s["title"], about, due, person["id"], person["name"]),
                )
                if who == "desk" and item in desks:
                    asks.append((step, item, f"{s['title']}: {name}", f"{about}. Please do this until {due}."))
                elif person["id"] != me.id:
                    self.notices.own(db, {person["id"]}, "duty", s["title"], "duties", f"{about}. Until {due}")
            log(db, "steps.started", name, plan["name"], plan["team_id"], made)
        for step, desk, title, text in asks:
            request = self.app.part("requests").send(desk, title, text)
            with self.db.write() as db:
                db.execute("UPDATE steps SET request_id=? WHERE id=?", (request, step))
        return {"id": made}

    def arrived(self, kind: str, name: str) -> None:
        """The directory added or ended someone. The steps start in the name of whoever made the plan, with the rights that this person has today."""
        with access.acting_as(access.SYSTEM):
            plans = self.db.rows("SELECT id,person_id,team_id FROM step_plans WHERE kind=? AND auto=1", kind)
        for p in plans:
            who = self.people.actor(p["person_id"])
            if who and who.can("team.manage", p["team_id"]):
                with access.acting_as(who):
                    self.begin({"plan": p["id"], "name": name})

    def _steps(self, lists: list[str]) -> list[dict]:
        if not lists:
            return []
        marks = ",".join("?" * len(lists))
        with (
            self.db.read() as db,
            self.db.everything(db),
        ):  # of a request only its state is read, also when a colleague sent it
            rows = [
                dict(r)
                for r in db.execute(
                    f"SELECT s.*,r.state FROM steps s LEFT JOIN requests r ON r.id=s.request_id WHERE s.list_id IN ({marks}) ORDER BY s.position",  # astraforge-ignore: python-sql-text only ? marks are added
                    lists,
                ).fetchall()
            ]
        return [
            {
                **{k: r[k] for k in ("id", "list_id", "title", "due", "owner", "done_by")},
                "request": bool(r["request_id"]),
                "done": r["done"] is not None or r["state"] == "done",
                "late": r["done"] is None and r["state"] != "done" and r["due"] < Duties.today(),
            }
            for r in rows
        ]

    def page(self) -> dict:
        where, teams = access.only("team.manage")
        lists = self.db.rows(
            f"SELECT id,team_id AS team,kind,name,plan,day,author,created FROM step_lists WHERE {where} ORDER BY created DESC LIMIT 100",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        plans = self.db.rows(
            f"SELECT id,team_id AS team,kind,name,steps,auto FROM step_plans WHERE {where} ORDER BY kind,lower(name)",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        steps = self._steps([r["id"] for r in lists])
        return {
            "lists": [
                {
                    **r,
                    "steps": [{k: v for k, v in s.items() if k != "list_id"} for s in steps if s["list_id"] == r["id"]],
                }
                for r in lists
            ],
            "plans": [{**p, "steps": json.loads(p["steps"]), "auto": bool(p["auto"])} for p in plans],
            "desks": [{"id": i, "name": n} for i, n in self._desks().items()],
        }

    def remove(self, item: str) -> None:
        row = self._row("lists", item)
        with self.db.write() as db:
            db.execute("DELETE FROM step_lists WHERE id=?", (item,))
            log(db, "steps.removed", row["name"], team=row["team_id"], item=item)

    def done(self, step: str, yes: bool) -> None:
        me = access.current()
        with self.db.write() as db:
            row = db.execute("SELECT * FROM steps WHERE id=?", (step,)).fetchone()
            if not row or row["owner_id"] != me.id and not me.can("team.manage", row["team_id"]):
                raise NotFound("That step does not exist any more.")
            db.execute(
                "UPDATE steps SET done=?,done_by=? WHERE id=?",
                (time.time() if yes else None, me.name if yes else "", step),
            )
            log(db, "step.done", row["title"], f"{row['about']}{'' if yes else ', open again'}", row["team_id"], step)

    def look(self) -> int:
        """Once for each step that is late: to its owner, and to whoever started the list."""
        told = 0
        with access.acting_as(access.SYSTEM):
            late = self.db.rows(
                """SELECT s.*,l.person_id AS starter FROM steps s JOIN step_lists l ON l.id=s.list_id LEFT JOIN requests r ON r.id=s.request_id
                                   WHERE s.done IS NULL AND s.due<? AND s.told='' AND coalesce(r.state,'')<>'done'""",
                Duties.today(),
            )
            for s in late:
                with self.db.write() as db:
                    told += self.notices.own(
                        db,
                        {s["owner_id"], s["starter"]},
                        "duty",
                        f"Late: {s['title']}",
                        "duties",
                        f"{s['about']}. {s['owner']}, until {s['due']}",
                    )
                    db.execute("UPDATE steps SET told='late' WHERE id=?", (s["id"],))
        return told
