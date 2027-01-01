# SPDX-License-Identifier: AGPL-3.0-only
"""A request is a ticket in the project of the team, and a short talk with whoever asked. The two sides see different things."""

from __future__ import annotations

import json
import time

from ... import access
from ...db import new_id
from ...errors import AppError, Conflict, NotFound
from ...history import log

A_DAY, WORDS_A_DAY = 20, 100  # for each person
SAYS = {
    "open": "Waiting",
    "working": "Someone works on it",
    "done": "Done",
    "withdrawn": "Taken back",
    "closed": "Closed without a result",
}
GONE, NO_DESK = "That request does not exist any more.", "That team does not take requests."
FORM = {"name": "Something else", "asks": []}


def _forms(value) -> list[dict]:
    """The kinds of requests, each with up to eight questions."""
    if value in (None, ""):
        return [FORM]
    if not isinstance(value, list) or not 1 <= len(value) <= 12:
        raise AppError("Use 1 to 12 kinds of requests.")
    out = []
    for f in value:
        name = " ".join(str(f.get("name") or "").split())[:60] if isinstance(f, dict) else ""
        asks = (f.get("asks") or []) if name else None
        if not name or not isinstance(asks, list) or name.lower() in {o["name"].lower() for o in out}:
            raise AppError("Each kind of request needs a name of its own.")
        out.append({"name": name, "asks": [a for a in (" ".join(str(x or "").split())[:120] for x in asks[:8]) if a]})
    return out


class Requests:
    def __init__(self, app):
        self.app, self.db, self.notices = app, app.db, app.notices

    # -- who takes requests ---------------------------------------------------------------
    def save_desk(self, data: dict, desk: str | None = None) -> dict:
        name, about, forms = (
            " ".join(str(data.get("name") or "").split())[:80],
            str(data.get("about") or "").strip()[:500],
            _forms(data.get("forms")),
        )
        if not name:
            raise AppError("Enter a name, such as IT support.")
        with self.db.write() as db:
            if desk:
                row = db.execute("SELECT * FROM request_desks WHERE id=?", (desk,)).fetchone()
                access.reach(row and row["team_id"], "work.read", ("work",), NO_DESK)
                team = row["team_id"]
                db.execute(
                    "UPDATE request_desks SET name=?,about=?,forms=?,open=? WHERE id=?",
                    (name, about, json.dumps(forms), int(data.get("open") is not False), desk),
                )
            else:
                project = db.execute(
                    "SELECT id,team_id,closed FROM projects WHERE id=?", (str(data.get("project") or ""),)
                ).fetchone()
                access.reach(project and project["team_id"], "work.read", ("work",), "That project does not exist.")
                if project["closed"]:
                    raise AppError("Requests come from everyone, so they cannot go into a confidential project.")
                team, desk = project["team_id"], new_id()
                db.execute(
                    "INSERT INTO request_desks VALUES(?,?,?,?,?,?,1,?)",
                    (desk, team, project["id"], name, about, json.dumps(forms), time.time()),
                )
            log(db, "desk.saved", name, "open" if data.get("open") is not False else "closed", team, desk)
        return {"id": desk}

    def _desks(self, every: bool = False) -> list[dict]:
        """Anyone may read these, so they hold nothing about the work of the team."""
        rows = self.db.rows(
            "SELECT id,team_id AS team,name,about,forms,open FROM request_desks WHERE open=1 OR ?=1 ORDER BY lower(name)",
            int(every),
        )
        return [{**r, "forms": json.loads(r["forms"]), "open": bool(r["open"])} for r in rows]

    # -- lists ------------------------------------------------------------------------------
    @staticmethod
    def _shape(r: dict) -> dict:
        return {k: r[k] for k in ("id", "kind", "title", "state", "created", "updated", "desk")} | {
            "says": SAYS[r["state"]]
        }

    def page(self) -> dict:
        me = access.current()
        own = self.db.rows(
            "SELECT r.*,d.name AS desk FROM requests r JOIN request_desks d ON d.id=r.desk_id WHERE r.person_id=? ORDER BY r.updated DESC LIMIT 200",
            me.id,
        )
        where, teams = access.only("work.read", "r.team_id")
        asked = self.db.rows(
            f"""SELECT r.*,d.name AS desk,(SELECT w.ours FROM request_words w WHERE w.request_id=r.id ORDER BY w.created DESC LIMIT 1) AS last FROM requests r JOIN request_desks d ON d.id=r.desk_id
                                 WHERE {where} ORDER BY CASE WHEN r.state IN ('open','working') THEN 0 ELSE 1 END,r.created LIMIT 300""",
            *teams,
        )
        manage, every = me.teams("work.manage"), access.EVERYWHERE
        return {
            "desks": [{k: d[k] for k in ("id", "name", "about", "forms")} for d in self._desks()],
            "own": [self._shape(r) for r in own],
            "asked": [
                {**self._shape(r), "author": r["author"], "waits": r["state"] in ("open", "working") and r["last"] != 1}
                for r in asked
            ],
            "ours": [d for d in self._desks(True) if d["team"] in manage or every in manage],
        }

    def _row(self, db, request: str, work: bool = False) -> dict:
        """The person who asked, or the team that got it. For everyone else it does not exist."""
        row = db.execute(
            "SELECT r.*,d.name AS desk,d.project_id FROM requests r JOIN request_desks d ON d.id=r.desk_id WHERE r.id=?",
            (request,),
        ).fetchone()
        me = access.current()
        if (
            not row
            or row["person_id"] != me.id
            and not me.can("work.read", row["team_id"])
            or work
            and not me.can("work.comment", row["team_id"])
        ):
            raise NotFound(GONE)
        return dict(row)

    def show(self, request: str) -> dict:
        me = access.current()
        with self.db.read() as db:
            row = self._row(db, request)
            words = [
                dict(w)
                for w in db.execute(
                    "SELECT id,author,text,ours,created FROM request_words WHERE request_id=? ORDER BY created LIMIT 500",
                    (request,),
                ).fetchall()
            ]
            team = (
                me.can("work.read", row["team_id"])
                and db.execute("SELECT 1 AS ok FROM tasks WHERE id=?", (row["task_id"],)).fetchone()
            )
        return {
            **self._shape(row),
            "author": row["author"],
            "own": row["person_id"] == me.id,
            "words": [{**w, "ours": bool(w["ours"])} for w in words],
            "ticket": f"orchestrator/{row['project_id']}/ticket/{row['task_id']}" if team else "",
            "may": row["person_id"] == me.id or me.can("work.comment", row["team_id"]),
        }

    def card(self, add, person) -> None:
        if self.db.shared and person.can("work.edit"):
            add(
                "requests",
                "Requests that wait for your team",
                "work.edit",
                "r.team_id",
                """SELECT r.id,r.title,r.author,d.name FROM requests r JOIN request_desks d ON d.id=r.desk_id WHERE {where} AND r.state='open' ORDER BY r.created LIMIT 200""",
                lambda r: {"text": r["title"], "note": f"{r['author']}, {r['name']}", "to": f"requests/{r['id']}"},
                "Nobody waits for an answer of your team.",
                to="requests",
            )

    # -- asking and answering --------------------------------------------------------------------
    def ask(self, desk: str, data: dict, words: str = "", free: bool = False) -> dict:
        me, kind, title = (
            access.current(),
            str(data.get("kind") or ""),
            " ".join(str(data.get("title") or "").split())[:200],
        )
        text, given = (
            str(data.get("text") or "").strip()[:5000],
            data.get("answers") if isinstance(data.get("answers"), dict) else {},
        )
        place = self.db.one("SELECT * FROM request_desks WHERE id=? AND open=1", desk)
        if not place:
            raise NotFound(NO_DESK)
        form = next((f for f in json.loads(place["forms"]) if f["name"] == kind), None)
        if not form or not title:
            raise AppError("Choose a kind, and say in a few words what you need.")
        if (
            not free
            and self.db.one(
                "SELECT count(*) AS n FROM requests WHERE person_id=? AND created>?", me.id, time.time() - 86400
            )["n"]
            >= A_DAY
        ):
            raise AppError(f"These are {A_DAY} requests in a day. Write the next one tomorrow, or call them.")
        lines = [
            f"{a.rstrip(':')}{'' if a.endswith('?') else ':'} {str(given.get(a) or '').strip()[:1000] or 'Not said'}"
            for a in form["asks"]
        ]
        body, request, now = (
            "\n".join([*lines, *(["", text] if lines and text else [text] if text else [])]),
            new_id(),
            time.time(),
        )
        # the ticket belongs to the team, and the person who asks has no right there. Only this one step gets it
        with access.acting_as(access.Actor(me.id, me.name, {place["team_id"]: frozenset({"work.read", "work.edit"})})):
            task = self.app.projects.add_task(
                place["project_id"],
                {"title": title, "description": f"{kind}, asked by {me.name}{words}\n\n{body}".strip()},
            )["id"]
        with self.db.write() as db:
            db.execute(
                "INSERT INTO requests(id,desk_id,team_id,task_id,person_id,author,kind,title,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (request, desk, place["team_id"], task, me.id, me.name, kind, title, now, now),
            )
            if body:
                self._add(db, request, body, False)
            self.notices.wait(db, place["team_id"], "work.edit", f"Request: {title}", f"requests/{request}")
        return {"id": request}

    def send(self, desk: str, title: str, text: str) -> str:
        """For another module: one step of a list. The limit for each day is for what people write by hand."""
        kinds = next((d["forms"] for d in self._desks() if d["id"] == desk), None)
        if not kinds:
            raise NotFound(NO_DESK)
        return self.ask(desk, {"kind": kinds[-1]["name"], "title": title, "text": text}, free=True)["id"]

    def _add(self, db, request: str, text: str, ours: bool) -> None:
        now = time.time()
        db.execute(
            "INSERT INTO request_words VALUES(?,?,?,?,?,?)",
            (new_id(), request, access.current().name, text, int(ours), now),
        )
        db.execute("UPDATE requests SET updated=? WHERE id=?", (now, request))

    def say(self, request: str, text) -> dict:
        me, text = access.current(), str(text or "").strip()[:5000]
        if not text:
            raise AppError("Write something first.")
        with self.db.write() as db:
            row = self._row(db, request)
            ours = row["person_id"] != me.id
            if ours:
                self._row(db, request, work=True)
            if row["state"] == "withdrawn":
                raise Conflict("This request was taken back. Write a new one.")
            if (
                db.execute(
                    "SELECT count(*) AS n FROM request_words w JOIN requests r ON r.id=w.request_id WHERE r.id=? AND w.created>?",
                    (request, time.time() - 86400),
                ).fetchone()["n"]
                >= WORDS_A_DAY
            ):
                raise AppError("That is enough for today. Call each other.")
            self._add(db, request, text, ours)
            if ours:
                log(db, "request.answered", row["title"], team=row["team_id"], item=request)
                self.notices.own(db, {row["person_id"]}, "request", row["title"], f"requests/{request}", text[:200])
            else:
                self.notices.wait(
                    db, row["team_id"], "work.edit", f"{me.name} wrote: {row['title']}", f"requests/{request}"
                )
        return {}

    def withdraw(self, request: str) -> None:
        with self.db.write() as db:
            row = self._row(db, request)
            if row["person_id"] != access.current().id:
                raise NotFound(GONE)
            if row["state"] not in ("open", "working"):
                raise Conflict("This request is finished already.")
            db.execute("UPDATE requests SET state='withdrawn',updated=? WHERE id=?", (time.time(), request))
            log(db, "request.withdrawn", row["title"], team=row["team_id"], item=request)
            self.notices.wait(db, row["team_id"], "work.edit", f"Taken back: {row['title']}", f"requests/{request}")

    # -- what happens to the ticket -----------------------------------------------------------------
    def moved(self, db, task, event: str, more: dict) -> None:
        """Inside the write that moved the ticket. The person who asked hears of the state, and of nothing else."""
        if event != "moved":
            return
        row = db.execute("SELECT * FROM requests WHERE task_id=?", (task["id"],)).fetchone()
        now = db.execute("SELECT stage FROM tasks WHERE id=?", (task["id"],)).fetchone()
        if not row or not now or row["state"] == "withdrawn":
            return
        state = {0: "open", 3: "done"}.get(now["stage"], "working")
        if state != row["state"]:
            db.execute("UPDATE requests SET state=?,updated=? WHERE id=?", (state, time.time(), row["id"]))
            self.notices.own(db, {row["person_id"]}, "request", row["title"], f"requests/{row['id']}", SAYS[state])

    # -- ideas ----------------------------------------------------------------------------------------
    def for_ideas(self) -> list[list[str]]:
        return [[d["id"], d["name"]] for d in self._desks()]

    def take_idea(self, idea: dict, desk: str) -> tuple[str, str]:
        kinds = next((d["forms"] for d in self._desks() if d["id"] == desk), None)
        if not kinds:
            raise NotFound(NO_DESK)
        made = self.ask(
            desk,
            {"kind": kinds[-1]["name"], "title": idea["title"], "text": idea["text"]},
            f" from an idea with {idea['votes']} {'vote' if idea['votes'] == 1 else 'votes'}",
        )["id"]
        return f"requests/{made}", self.db.one("SELECT task_id FROM requests WHERE id=?", made)["task_id"]
