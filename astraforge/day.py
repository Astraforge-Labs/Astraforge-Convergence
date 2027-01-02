# SPDX-License-Identifier: AGPL-3.0-only
"""One day of one person: the line of the day, the sentence that fits this moment, an own list, what was made here, and what the AI may remember.

Everything in this file belongs to one person. Colleagues, managers and administrators of the app do not see it, and the
history says at most that something was shared. Someone who runs the server and holds its keys could still read the data.

No model writes the sentence. Fixed rules choose it from facts, so it is there at once, costs nothing and cannot invent anything.
"""

from __future__ import annotations

import datetime
import json
import re
import time
from typing import NamedTuple

from . import access, home, ideas, sheets
from .ai import LEVELS
from .db import new_id
from .errors import AppError, Conflict, NotFound
from .files import search_words
from .history import log

NUMBERS = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve")
START = {
    "sentence": True,
    "suggestions": True,
    "memory": True,
    "level": "normal",
    "from": 8,
    "to": 18,
}  # level: how far the AI may go by itself, see abilities/rules.py
LIMITS = {"todos": 500, "memories": 200, "made": 1000, "events": 5000}
KINDS = ("document", "sheet", "view")
VERSIONS = 50  # earlier versions of one document
SIZE = 400_000  # characters of one document or view
ASK_FOR = 90 * 60  # how long after a meeting the page asks about it
SOON, AFTER_RELEASE, CLOSING = 20 * 60, 60 * 60, 90 * 60
KEEP_LEAVERS = 90  # days until the private things of someone who left are deleted
PLAIN = (
    "call",
    "meeting",
    "review",
    "workshop",
    "interview",
    "demo",
    "sync",
    "retrospective",
    "planning",
    "lunch",
    "talk",
    "training",
)
GONE = "That does not exist any more."


def count(n: int, one: str, many: str = "") -> str:
    """Three issues, 14 issues, one issue."""
    return f"{NUMBERS[n] if n < len(NUMBERS) else n} {one if n == 1 else many or one + 's'}"


def _text(value, limit: int, missing: str) -> str:
    text = " ".join(str(value or "").split())[:limit]
    if not text:
        raise AppError(missing)
    return text


def _date(value) -> str | None:
    if not value:
        return None
    try:
        return datetime.date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise AppError("Enter a real date.") from None


class Clock(NamedTuple):
    """The person's own time. The browser says how far it is from UTC."""

    now: float
    offset: int  # minutes

    def at(self, moment: float) -> datetime.datetime:
        return datetime.datetime.fromtimestamp(moment, datetime.UTC) + datetime.timedelta(minutes=self.offset)

    @property
    def here(self) -> datetime.datetime:
        return self.at(self.now)

    @property
    def today(self) -> str:
        return self.here.date().isoformat()

    def start(self, days: int = 0) -> float:
        """Midnight of today, or of a day after it."""
        midnight = datetime.datetime.combine(
            self.here.date() + datetime.timedelta(days=days), datetime.time(), datetime.UTC
        )
        return midnight.timestamp() - self.offset * 60


def clock(q: dict, now: float | None = None) -> Clock:
    try:
        offset = int(q.get("offset") or 0)
    except (TypeError, ValueError):
        raise AppError("The time zone is not valid.") from None
    return Clock(now or time.time(), max(-840, min(840, offset)))


def _plain(title: str, kind: str, content: str) -> str:
    """The words of something that was made, without the signs that JSON puts around them."""
    return f"{title}\n{json.loads(content)['text'] if kind == 'document' else content}"


class Day:
    def __init__(self, app):
        self.app, self.db = app, app.db
        self.running: list = []  # modules add functions that return what runs for this person, each with text, note and to
        self.private: list[str] = list(
            PRIVATE
        )  # tables with an own person_id that go when someone has left. A module may add its own
        self.lines: list = []  # modules add functions that get the start and end of a day and return marks for the line
        app.jobs.every("private.clean", 86400, lambda payload, job: self.clean())

    @staticmethod
    def me() -> str:
        return access.current().id

    # -- settings -----------------------------------------------------------------------
    def settings(self) -> dict:
        row = self.db.one("SELECT data FROM person_settings WHERE person_id=?", self.me())
        kept = json.loads(row["data"]) if row else {}
        if kept.pop("ask", False) and "level" not in kept:  # a switch until version 1.0
            kept["level"] = "ask"
        return {**START, **kept}

    def save_settings(self, data: dict) -> dict:
        new = {
            **self.settings(),
            **{k: bool(data[k]) for k in ("sentence", "suggestions", "memory") if k in data},
        }
        try:
            new |= {k: int(data[k]) for k in ("from", "to") if k in data}
        except (TypeError, ValueError):
            raise AppError("The day has to end after it starts.") from None
        if "level" in data:
            if data["level"] not in LEVELS:
                raise AppError("Choose how far the AI may go: look, ask, normal or auto.")
            new["level"] = data["level"]
        if not 0 <= new["from"] < new["to"] <= 24:
            raise AppError("The day has to end after it starts.")
        with self.db.write() as db:
            db.execute(
                "INSERT INTO person_settings VALUES(?,?) ON CONFLICT(person_id) DO UPDATE SET data=excluded.data",
                (self.me(), json.dumps(new)),
            )
        return new

    def _room(self, db, table: str) -> None:
        if (
            db.execute(
                f"SELECT count(*) AS n FROM {table} WHERE person_id=?",  # astraforge-ignore: python-sql-text a name from this file
                (self.me(),),
            ).fetchone()["n"]
            >= LIMITS[table]
        ):
            raise AppError("There is no more room. Remove something first.")

    # -- the own list -------------------------------------------------------------------
    def add(self, data: dict) -> dict:
        text, due, kind, record = (
            _text(data.get("text"), 500, "Write what you want to do."),
            _date(data.get("due")),
            str(data.get("kind") or ""),
            str(data.get("record") or ""),
        )
        if kind or record:
            self.app.places.open(kind, record)  # only something that this person may see
        todo = new_id()
        with self.db.write() as db:
            self._room(db, "todos")
            db.execute(
                "INSERT INTO todos(id,person_id,text,note,due,kind,record,mark,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    todo,
                    self.me(),
                    text,
                    " ".join(str(data.get("note") or "").split())[:300],
                    due,
                    kind,
                    record,
                    str(data.get("mark") or "")[:200],
                    time.time(),
                ),
            )
        return {"id": todo}

    def change(self, todo: str, data: dict) -> dict:
        """Two devices of one person may both change the list. The last change of each field counts."""
        with self.db.write() as db:
            row = db.execute("SELECT * FROM todos WHERE id=? AND person_id=?", (todo, self.me())).fetchone()
            if not row:
                raise NotFound(GONE)
            done = row["done"] if "done" not in data else (row["done"] or time.time()) if data["done"] else None
            db.execute(
                "UPDATE todos SET text=?,due=?,done=? WHERE id=?",
                (
                    _text(data["text"], 500, "Write what you want to do.") if "text" in data else row["text"],
                    _date(data["due"]) if "due" in data else row["due"],
                    done,
                    todo,
                ),
            )
        open_ticket = bool(
            done
            and row["kind"] == "ticket"
            and self.db.one("SELECT 1 AS ok FROM tasks WHERE id=? AND stage<3", row["record"])
        )
        return {
            "ticket": row["record"] if open_ticket and "done" in data else None
        }  # the page asks whether the ticket itself is done

    def remove(self, todo: str) -> str:
        """Moves it to the bin. The answer is its place there."""
        with self.db.write() as db:
            row = db.execute("SELECT text FROM todos WHERE id=? AND person_id=?", (todo, self.me())).fetchone()
            if not row:
                raise NotFound(GONE)
            return self.app.bin.own(db, "todo", todo, row["text"])

    def tomorrow(self, when: Clock) -> dict:
        """Moves what is open and due today, or has no date, to tomorrow."""
        with self.db.write() as db:
            moved = db.execute(
                "UPDATE todos SET due=? WHERE person_id=? AND done IS NULL AND (due IS NULL OR due<=?)",
                (when.at(when.start(1)).date().isoformat(), self.me(), when.today),
            ).rowcount
        return {"moved": moved}

    def _link(self, kind: str, record: str) -> dict | None:
        try:
            found = self.app.places.open(kind, record)
            return {"kind": kind, "id": record, "label": found["label"], "title": found["title"]}
        except NotFound:
            return None

    def list(self, when: Clock) -> list[dict]:
        rows = self.db.rows(
            "SELECT * FROM todos WHERE person_id=? AND (done IS NULL OR done>=?) ORDER BY CASE WHEN done IS NULL THEN 0 ELSE 1 END,CASE WHEN due IS NULL THEN 1 ELSE 0 END,due,created LIMIT 200",
            self.me(),
            when.start(),
        )
        return [
            {
                **{k: r[k] for k in ("id", "text", "note", "due")},
                "done": r["done"] is not None,
                "late": bool(r["due"] and r["due"] < when.today and not r["done"]),
                "link": self._link(r["kind"], r["record"]) if r["kind"] else None,
            }
            for r in rows
        ]

    # -- suggestions --------------------------------------------------------------------
    def suggestions(self, when: Clock, cards: list[dict], events: list[dict]) -> list[dict]:
        """Each has its reason. Nothing enters the list by itself, and one that was refused does not come back."""
        me, found = self.me(), []
        used = {r["mark"] for r in self.db.rows("SELECT mark FROM todos WHERE person_id=? AND mark<>''", me)} | {
            r["mark"] for r in self.db.rows("SELECT mark FROM todo_refused WHERE person_id=?", me)
        }

        def offer(mark: str, text: str, why: str, kind: str = "", record: str = "", due: str | None = None) -> None:
            if mark not in used and len(found) < 5:
                found.append(
                    {"mark": mark, "text": text[:300], "why": why[:200], "kind": kind, "record": record, "due": due}
                )

        for c in cards:
            if c["id"] in ("releases", "changes", "exceptions"):
                for i in c["items"]:
                    kind, record = i["ref"]
                    offer(
                        f"{c['id']}:{record}",
                        f"Decide: {i['text']}",
                        i.get("note") or "Waits for your decision",
                        kind,
                        record,
                        when.today,
                    )
        for n in self.db.rows(
            "SELECT id,title,by_person,place,created FROM notifications WHERE person_id=? AND kind='mentioned' AND created>? ORDER BY created DESC LIMIT 30",
            me,
            when.now - 14 * 86400,
        ):
            task = re.fullmatch(r"orchestrator/[0-9a-f]{32}/ticket/([0-9a-f]{32})", n["place"])
            if (
                task
                and not self.db.one(
                    "SELECT 1 AS ok FROM comments WHERE task_id=? AND person_id=? AND created>?",
                    task[1],
                    me,
                    n["created"],
                )
                and self.db.one("SELECT 1 AS ok FROM tasks WHERE id=? AND stage<3", task[1])
            ):
                offer(
                    f"mention:{n['id']}",
                    f"Reply to {n['by_person']}: {n['title']}",
                    f"{n['by_person']} named you on {when.at(n['created']):%A}",
                    "ticket",
                    task[1],
                )
        soon = (when.here.date() + datetime.timedelta(days=2)).isoformat()
        for c in cards:
            for i in c["items"] if c["id"] == "mine" else ():
                if i["due"] and i["due"] <= soon:
                    offer(
                        f"ticket:{i['ref'][1]}:{i['due']}",
                        i["text"].split(" ", 1)[-1],
                        f"Your ticket, {'late since' if i['due'] < when.today else 'due'} {i['due']}",
                        *i["ref"],
                        due=i["due"],
                    )
        for e in events:
            if e["own"] and e["people"] and e["starts"] > when.now and not e["all_day"]:
                offer(
                    f"event:{e['id']}",
                    f"Prepare for {e['title']}",
                    f"Today at {when.at(e['starts']):%H:%M}, with {', '.join(e['people'][:3])}",
                    due=when.today,
                )
        return found

    def accept(self, mark: str, when: Clock) -> dict:
        """Only what AstraForge offers now can be added this way."""
        for s in self.page(when)["suggestions"]:
            if s["mark"] == mark:
                return self.add(
                    {
                        "text": s["text"],
                        "note": s["why"],
                        "due": s["due"],
                        "kind": s["kind"],
                        "record": s["record"],
                        "mark": mark,
                    }
                )
        raise NotFound("That suggestion is not there any more.")

    def refuse(self, mark: str) -> None:
        with self.db.write() as db:
            db.execute(
                "INSERT INTO todo_refused VALUES(?,?,?) ON CONFLICT DO NOTHING",
                (self.me(), str(mark or "")[:200], time.time()),
            )

    # -- the own calendar -----------------------------------------------------------------
    @staticmethod
    def _values(data: dict) -> dict:
        title = _text(data.get("title"), 200, "Enter a title.")
        try:
            starts, ends = float(data["starts"]), float(data["ends"])
        except (KeyError, TypeError, ValueError):
            raise AppError("Enter when it starts and ends.") from None
        if not 0 < starts <= ends <= starts + 31 * 86400 or ends > 32503680000:
            raise AppError("It has to end after it starts.")
        people = (
            [" ".join(str(p).split())[:100] for p in data.get("people") or [] if str(p).strip()][:100]
            if isinstance(data.get("people") or [], list)
            else []
        )
        return {
            "title": title,
            "starts": starts,
            "ends": ends,
            "all_day": int(bool(data.get("all_day"))),
            "place": str(data.get("place") or "")[:300],
            "people": json.dumps(people),
        }

    def add_event(self, data: dict) -> dict:
        values, event = self._values(data), new_id()
        with self.db.write() as db:
            self._room(db, "events")
            db.execute(
                "INSERT INTO events(id,person_id,source,outside_id,title,starts,ends,all_day,place,people) VALUES(?,?,'',?,?,?,?,?,?,?)",
                (event, self.me(), event, *values.values()),
            )
        return {"id": event}

    def change_event(self, event: str, data: dict) -> dict:
        """What is not named stays as it is. With a new time it reminds again, and asks again how it went."""
        old = self._event(event)
        if old["source"]:
            raise AppError(
                f"“{old['title']}” comes from another calendar, which AstraForge only reads. Change it there, and it changes here too."
            )
        new = self._values(
            {
                **{k: old[k] for k in ("title", "starts", "ends", "all_day", "place")},
                "people": json.loads(old["people"]),
                **{k: data[k] for k in ("title", "starts", "ends", "all_day", "place", "people") if k in data},
            }
        )
        moved = (new["starts"], new["ends"]) != (old["starts"], old["ends"])
        with self.db.write() as db:
            db.execute(
                f"UPDATE events SET title=?,starts=?,ends=?,all_day=?,place=?,people=?{',told=0,answered=NULL,ask_after=0' if moved else ''} WHERE id=? AND person_id=?",  # astraforge-ignore: python-sql-text both parts are fixed text in this file
                (*new.values(), event, self.me()),
            )
        return {"id": event, "invited": len(json.loads(new["people"])) if old["sent"] else 0}

    def _event(self, event: str) -> dict:
        row = self.db.one("SELECT * FROM events WHERE id=? AND person_id=?", event, self.me())
        if not row:
            raise NotFound("That event does not exist any more.")
        return row

    def remove_event(self, event: str) -> str:
        """Moves it to the bin. The answer is its place there."""
        row = self._event(event)
        if row["source"]:
            raise AppError(
                f"“{row['title']}” comes from another calendar, which AstraForge only reads. Remove it there, and it goes here too."
            )
        with self.db.write() as db:
            if not db.execute("SELECT 1 AS ok FROM events WHERE id=? AND person_id=?", (event, self.me())).fetchone():
                raise NotFound("That event does not exist any more.")
            return self.app.bin.own(db, "event", event, row["title"])

    @staticmethod
    def _shown(r: dict) -> dict:
        return {
            **{k: r[k] for k in ("id", "title", "starts", "ends", "place", "answered", "ask_after")},
            "all_day": bool(r["all_day"]),
            "people": json.loads(r["people"]),
            "own": True,
            "outside": bool(r["source"]),
            "invited": bool(r["sent"]),
            "to": "",
        }

    def event(self, event: str) -> dict:
        return self._shown(self._event(event))

    def events(self, starts: float, ends: float) -> list[dict]:
        rows = self.db.rows(
            "SELECT * FROM events WHERE person_id=? AND starts<? AND ends>=? AND NOT (ends=? AND starts<ends) ORDER BY starts,title LIMIT 500",
            self.me(),
            ends,
            starts,
            starts,
        )
        return [self._shown(r) for r in rows]

    def answer(self, event: str, data: dict, now: float | None = None) -> dict:
        """After a meeting: notes, nothing to do, or ask me later. It asks once."""
        row, what, now = self._event(event), data.get("answer"), now or time.time()
        if what not in ("notes", "nothing", "later"):
            raise AppError("Choose an answer.")
        made = (
            self.keep(
                {
                    "kind": "document",
                    "title": f"Notes: {row['title']}",
                    "content": {"text": str(data.get("text") or "")},
                }
            )
            if what == "notes"
            else {}
        )
        with self.db.write() as db:
            db.execute(
                "UPDATE events SET answered=?,ask_after=? WHERE id=?",
                (None if what == "later" else now, now + 3600 if what == "later" else row["ask_after"], event),
            )
        return made

    def _marks(self, when: Clock) -> list[dict]:
        """Everything on the line of today, with the work that this person may see."""
        starts, ends, person, today = when.start(), when.start(1), access.current(), when.today
        found = self.events(starts, ends)

        def mark(title: str, at: float | None, to: str, record: str) -> None:
            found.append(
                {
                    "id": record,
                    "title": title[:200],
                    "starts": at or starts,
                    "ends": at or starts,
                    "all_day": at is None,
                    "people": [],
                    "own": False,
                    "outside": False,
                    "place": "",
                    "answered": 1,
                    "ask_after": 0,
                    "to": to,
                }
            )

        if person.can("pipeline.read"):
            where, teams = access.only("pipeline.read", "r.team_id")
            for r in self.db.rows(
                f"SELECT r.id,r.version,r.state,r.finished,e.name FROM releases r JOIN environments e ON e.id=r.environment_id WHERE {where} AND r.finished>=? AND r.finished<? AND r.state IN ('done','failed') ORDER BY r.finished LIMIT 20",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *teams,
                starts,
                ends,
            ):
                mark(
                    f"{r['version']} {'reached' if r['state'] == 'done' else 'failed in'} {r['name']}",
                    r["finished"],
                    f"deploy/releases/{r['id']}",
                    r["id"],
                )
            where, teams = access.only("pipeline.read")
            for r in self.db.rows(
                f"SELECT id,name,starts,ends FROM freezes WHERE {where} AND (starts>=? AND starts<? OR ends>=? AND ends<?) LIMIT 20",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *teams,
                starts,
                ends,
                starts,
                ends,
            ):
                begins = starts <= r["starts"] < ends
                mark(
                    f"Freeze {'starts' if begins else 'ends'}: {r['name']}",
                    r["starts"] if begins else r["ends"],
                    "deploy/releases",
                    r["id"],
                )
        if person.can("work.read"):
            where, teams = access.only("work.read", "p.team_id")
            for r in self.db.rows(
                f"SELECT s.id,s.name,s.starts,p.id AS project,p.name AS title FROM sprints s JOIN projects p ON p.id=s.project_id WHERE {where} AND s.state IN ('active','planned') AND (s.ends=? OR s.starts=?) LIMIT 20",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *teams,
                today,
                today,
            ):
                mark(
                    f"{r['title']}: {r['name']} {'starts' if r['starts'] == today else 'ends'}",
                    None,
                    f"orchestrator/{r['project']}/plan",
                    r["id"],
                )
            me = "local" if person.id == access.LOCAL_PERSON.id else person.id
            for r in self.db.rows(
                f"SELECT t.id,t.title,t.project_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE {where} AND t.stage<3 AND t.due=? AND (t.owner_id=? OR ?='local' AND lower(t.owner) IN ('you','me')) LIMIT 10",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *teams,
                today,
                me,
                me,
            ):
                mark(f"Due: {r['title']}", None, f"orchestrator/{r['project_id']}/ticket/{r['id']}", r["id"])
        for more in self.lines:
            for title, at, to, record in more(starts, ends):
                mark(title, at, to, record)
        return sorted(found, key=lambda e: (not e["all_day"], e["starts"]))

    # -- the sentence -------------------------------------------------------------------
    @staticmethod
    def _named(title: str) -> str:
        """A meeting inside a sentence: the call with the auditor, or its title in quotes."""
        first = title.split(" ", 1)[0]
        return "the " + first.lower() + title[len(first) :] if first.lower() in PLAIN else f"“{title}”"

    def sentence(
        self, when: Clock, marks: list[dict], cards: list[dict], todos: list[dict], talks: list[dict], steps: list[dict]
    ) -> dict:
        """The first rule that fits. Each answer names the actions that make sense at this moment."""
        name, hour, now = (
            "" if self.me() == access.LOCAL_PERSON.id else access.current().name.split()[0],
            when.here.hour,
            when.now,
        )
        hello = (
            ("Good morning" if 4 <= hour < 12 else "Good afternoon" if 12 <= hour < 17 else "Good evening")
            + (f", {name}" if name else "")
            + "."
        )
        lead = hello + " " if 4 <= hour < 12 else ""
        ai, by = access.current().can("model.use") and bool(self.app.models.list()), {c["id"]: c for c in cards}

        def say(rule: str, title: str, text: str, *actions: dict, about: str = "") -> dict:
            return {"rule": rule, "title": title, "text": text, "actions": [a for a in actions if a], "about": about}

        ask = lambda label, text: {"label": label, "ask": text} if ai else None
        go = lambda label, to: {"label": label, "to": to}

        ended = [
            e
            for e in marks
            if e["own"]
            and not e["all_day"]
            and not e["answered"]
            and e["ends"] <= now < max(e["ends"], e["ask_after"]) + ASK_FOR
            and e["ask_after"] <= now
            and e["ends"] > e["starts"]
        ]
        if ended:
            e = max(ended, key=lambda e: e["ends"])
            ago = int((now - e["ends"]) / 60)
            return say(
                "after",
                f"How did {self._named(e['title'])} go?",
                f"It ended {'just now' if ago < 2 else f'{ago} minutes ago'}. "
                + (
                    "Tell me in a few words, and I prepare the notes and the tasks. "
                    if ai
                    else "Write down what you want to keep. "
                )
                + "I was not there, so I only know what you write.",
                {"label": "Write my notes", "do": "notes"},
                {"label": "Nothing to do", "do": "nothing"},
                {"label": "Ask me later", "do": "later"},
                about=e["id"],
            )
        soon = [e for e in marks if e["own"] and not e["all_day"] and 0 < e["starts"] - now <= SOON]
        if soon:
            minutes = max(1, int((soon[0]["starts"] - now) / 60))
            title = self._named(soon[0]["title"])
            return say(
                "soon",
                f"{title[0].upper()}{title[1:]} starts in {minutes} minute{'s' if minutes > 1 else ''}.",
                soon[0]["place"]
                or (
                    f"With {', '.join(soon[0]['people'][:4])}."
                    if soon[0]["people"]
                    else "This is what stands in your calendar."
                ),
                ask(
                    "Prepare me",
                    f"Prepare me for “{soon[0]['title']}”. Which open tickets, issues and releases fit to it?",
                ),
                about=soon[0]["id"],
            )
        released = [
            e for e in marks if e["to"].startswith("deploy/releases/") and 0 <= now - e["starts"] < AFTER_RELEASE
        ]
        if released:
            r = released[-1]
            return say(
                "released",
                f"{r['title']}.",
                f"That was at {when.at(r['starts']):%H:%M}.",
                go("Look at the release", r["to"]),
                ask("What was in it?", f"What was in the release “{r['title']}”?"),
            )
        facts, actions = [], []
        late = [i for i in by.get("issues", {}).get("items", []) if i["late"] and i["severity"] == 4]
        if late:
            names = {self._application(i["ref"][1]) for i in late}
            where = names.pop() if len(names) == 1 else ""
            facts.append(
                (
                    f"{where} needs you first."
                    if where
                    else f"{count(len(late), 'critical issue')} {'is' if len(late) == 1 else 'are'} past the deadline.",
                    f"{count(len(late), 'critical issue')} {'is' if len(late) == 1 else 'are'} late there."
                    if where
                    else f"The oldest was due on {min(i['due'] for i in late)}.",
                )
            )
            actions.append(
                ask(
                    "Show them and their owners",
                    f"Show me the late critical issues{' in ' + where if where else ''}, and who owns them",
                )
                or go("Show them", "cops/issues?severity=4&late=1")
            )
        waiting = [i for c in ("releases", "exceptions", "changes") for i in by.get(c, {}).get("items", [])]
        total = sum(by.get(c, {}).get("count", 0) for c in ("releases", "exceptions", "changes"))
        if waiting:
            facts.append(
                (
                    f"{waiting[0]['text']} waits for your decision."
                    if total == 1
                    else f"{count(total, 'decision')} wait for you.",
                    f"{waiting[0]['text']} waits for your decision."
                    if total == 1
                    else f"{count(total, 'decision')} wait for you, first {waiting[0]['text']}.",
                )
            )
            actions.append(go(f"Decide: {waiting[0]['text']}"[:60], waiting[0]["to"]))
        mine = [i for i in by.get("mine", {}).get("items", []) if i["late"]]
        if mine:
            facts.append(
                (
                    f"{count(len(mine), 'ticket')} of yours {'is' if len(mine) == 1 else 'are'} late.",
                    f"{count(len(mine), 'ticket')} of yours {'is' if len(mine) == 1 else 'are'} late, first {mine[0]['text']}.",
                )
            )
            actions.append(go("Open the first one", mine[0]["to"]))
        if facts:
            rest = " ".join(f[1] for f in facts[1:3])
            alone = facts[0][1] if facts[0][1] != facts[0][0] else ""
            return say(
                "waiting",
                lead + facts[0][0],
                " ".join(filter(None, [alone, rest])) or "Nothing else is urgent.",
                *actions[:2],
                ask("What changed since yesterday?", "What changed since yesterday that I should know about?"),
            )
        if talks and talks[0]["unfinished"] and now - talks[0]["updated"] < 86400:
            return say(
                "unfinished",
                f"You stopped in the middle of “{talks[0]['title']}”.",
                "Nothing is urgent, so you could go on there.",
                go("Go on", "chat/" + talks[0]["id"]),
            )
        if (
            any(s["id"] in home.CORE for s in steps)
            and not any(s["done"] for s in steps)
            and not todos
            and not any(e["own"] for e in marks)
        ):
            return say(
                "first",
                f"Welcome{', ' + name if name else ''}. This page learns your day from what you connect.",
                "Nothing is connected yet, so there is nothing to show, and nothing is made up. Start with one of these. The others can wait.",
                *(go(s["title"], s["to"]) for s in steps[:4]),
            )
        done, open_ = [t for t in todos if t["done"]], [t for t in todos if not t["done"]]
        if when.here.hour * 60 + when.here.minute >= self.settings()["to"] * 60 - CLOSING / 60 and (done or open_):
            title = (
                "Everything on your list is done."
                if not open_
                else f"{count(len(done), 'thing')} done, {count(len(open_), 'thing').lower()} open."
                if done
                else f"{count(len(open_), 'thing')} on your list {'is' if len(open_) == 1 else 'are'} still open."
            )
            return say(
                "evening",
                title,
                "You can stop here for today."
                if not open_
                else f"{'It can' if len(open_) == 1 else 'They can'} wait until tomorrow.",
                {"label": "Move them to tomorrow" if len(open_) > 1 else "Move it to tomorrow", "do": "tomorrow"}
                if open_
                else None,
                ask(
                    "Write a short summary of my day",
                    "Write three short lines about what I did today, from my list and the history. Name nothing that you did not look up.",
                ),
            )
        next_ = next((e for e in marks if e["own"] and not e["all_day"] and e["starts"] > now), None)
        text = (
            f"Next is {self._named(next_['title'])} at {when.at(next_['starts']):%H:%M}."
            if next_
            else f"{count(len(open_), 'thing')} on your list {'is' if len(open_) == 1 else 'are'} open."
            if open_
            else "Nothing is urgent right now."
            if any(c["count"] for c in cards if c["id"] not in ("totals", "summary"))
            else "Nothing waits for you right now."
        )
        return say(
            "quiet",
            hello,
            text,
            *(ideas.ideas(when.here.toordinal()) if ai else ()),
        )

    def _application(self, issue: str) -> str:
        row = self.db.one(
            "SELECT a.name FROM issues i JOIN applications a ON a.id=i.application_id WHERE i.id=?", issue
        )
        return row["name"] if row else ""

    # -- the page -----------------------------------------------------------------------
    def _talks(self) -> list[dict]:
        if not access.current().can("model.use"):
            return []
        rows = self.db.rows(
            "SELECT id,title,updated FROM conversations WHERE person_id=? AND EXISTS(SELECT 1 FROM messages m WHERE m.conversation_id=conversations.id) ORDER BY updated DESC LIMIT 4",
            self.me(),
        )
        for r in rows:
            last = self.db.one(
                "SELECT role,finish FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT 1", r["id"]
            )
            r["unfinished"] = last["role"] == "user" or last["finish"] in ("length", "stopped", "failed")
        return rows

    def page(self, when: Clock) -> dict:
        first, settings, steps = home.page(self.app), self.settings(), home.steps(self.app)
        cards, marks, todos, talks = first["cards"], self._marks(when), self.list(when), self._talks()
        for e in marks:
            e["ended"] = e["ends"] <= when.now
        there = {
            **settings,
            "now": when.here.hour + when.here.minute / 60,
            "clock": f"{when.here:%H:%M}",
            "date": when.today,
        }
        for e in marks:  # hours of this day, so that the page does not have to know about time zones
            e["from"], e["until"] = ((e.pop(k) - when.start()) / 3600 for k in ("starts", "ends"))
            e["at"] = "Today" if e["all_day"] else f"{when.at(when.start() + e['from'] * 3600):%H:%M}"
        shown = [
            {**e, "starts": when.start() + e["from"] * 3600, "ends": when.start() + e["until"] * 3600} for e in marks
        ]
        return {
            "settings": there,
            "name": first["name"],
            "cards": cards,
            "steps": steps,
            "events": [{k: v for k, v in e.items() if k not in ("answered", "ask_after")} for e in marks],
            "todos": todos,
            "talks": talks,
            "plans": self.app.plans.waiting(),
            "suggestions": self.suggestions(when, cards, shown) if settings["suggestions"] else [],
            "made": self.made()[:5],
            "running": [r for f in self.running for r in f()][:5],
            "sentence": self.sentence(when, shown, cards, todos, talks, steps)
            if settings["sentence"]
            else {"rule": "off", "title": "What do you need?", "text": "", "actions": [], "about": ""},
        }

    # -- made here: documents and views ----------------------------------------------------
    def made(self) -> list[dict]:
        """Pinned first, then the newest."""
        rows = self.db.rows(
            "SELECT id,kind,title,shared,team_id AS team,pinned,updated,opened FROM made WHERE person_id=? ORDER BY pinned DESC,updated DESC LIMIT 200",
            self.me(),
        )
        return [
            {
                **r,
                "shared": bool(r["shared"]),
                "pinned": bool(r["pinned"]),
                "own": True,
                "stale": r["kind"] == "view"
                and not r["pinned"]
                and not r["shared"]
                and time.time() - r["opened"] > 90 * 86400,
            }
            for r in rows
        ]

    def library(self, text: str = "") -> list[dict]:
        """Own documents and tables for the page My files, with words in the title or inside."""
        words, given = search_words(text), ""
        for _ in words:
            given += " AND (lower(m.title) LIKE ? ESCAPE '\\' OR lower(m.content) LIKE ? ESCAPE '\\')"
        rows = self.db.rows(
            f"SELECT m.id,m.title AS name,m.kind AS look,length(m.content) AS size,m.updated AS created,m.shared,m.conversation_id,c.title AS talk FROM made m LEFT JOIN conversations c ON c.id=m.conversation_id AND c.person_id=m.person_id WHERE m.person_id=? AND m.kind IN ('document','sheet'){given} ORDER BY m.updated DESC LIMIT 300",  # astraforge-ignore: python-sql-text every part is our own text with ? marks
            self.me(),
            *(w for w in words for _ in (0, 1)),
        )
        return [{**r, "shared": bool(r["shared"])} for r in rows]

    def shared(self) -> list[dict]:
        where, teams = access.only("work.read")
        rows = self.db.rows(
            f"SELECT id,kind,title,author,team_id AS team,updated FROM made WHERE shared=1 AND person_id<>? AND {where} ORDER BY updated DESC LIMIT 200",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            self.me(),
            *teams,
        )
        return [{**r, "shared": True, "pinned": False, "own": False} for r in rows]

    def _content(self, kind: str, content) -> str:
        if kind not in KINDS or not isinstance(content, dict):
            raise AppError("This cannot be kept.")
        if kind == "document" and not isinstance(content.get("text"), str):
            raise AppError("Write something first.")
        if kind == "sheet":
            content = sheets.check(content)
        if kind == "view":
            content = self.app.views.check(content)  # only what the table of blocks knows is kept
        text = json.dumps(content, ensure_ascii=False)
        if len(text) > SIZE:
            raise AppError("This is too long to keep.")
        return text

    def keep(self, data: dict) -> dict:
        kind, title, item, now = (
            str(data.get("kind") or ""),
            _text(data.get("title"), 160, "Enter a title."),
            new_id(),
            time.time(),
        )
        content = self._content(kind, data.get("content"))
        with self.db.write() as db:
            self._room(db, "made")
            talk = db.execute(
                "SELECT id FROM conversations WHERE id=? AND person_id=?",
                (str(data.get("conversation") or ""), self.me()),
            ).fetchone()
            db.execute(
                "INSERT INTO made(id,person_id,author,kind,title,content,conversation_id,pinned,opened,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    item,
                    self.me(),
                    access.current().name,
                    kind,
                    title,
                    content,
                    talk and talk["id"],
                    int(bool(data.get("pinned"))),
                    now,
                    now,
                    now,
                ),
            )
        return {"id": item, "title": title, "kind": kind}

    def _made(self, db, item: str, own: bool = True):
        """The owner, or for reading also someone of the team that it is shared with. Everybody else gets the same answer as for nothing."""
        row = db.execute("SELECT * FROM made WHERE id=?", (item,)).fetchone()
        if (
            not row
            or row["person_id"] != self.me()
            and (own or not row["shared"] or not access.current().can("work.read", row["team_id"]))
        ):
            raise NotFound(GONE)
        return row

    def open(self, item: str) -> dict:
        with self.db.write() as db:
            row, now = dict(self._made(db, item, own=False)), time.time()
            if row["person_id"] == self.me() and now - row["opened"] > 3600:
                db.execute("UPDATE made SET opened=? WHERE id=?", (now, item))
        return {
            **{k: row[k] for k in ("id", "kind", "title", "author", "version", "updated", "conversation_id")},
            "content": json.loads(row["content"]),
            "team": row["team_id"],
            "shared": bool(row["shared"]),
            "pinned": bool(row["pinned"]),
            "own": row["person_id"] == self.me(),
        }

    def rewrite(self, item: str, data: dict) -> dict:
        with self.db.write() as db:
            row = self._made(db, item)
            if "content" in data and data.get("version") != row["version"]:
                raise Conflict("This changed on another device. Reload to see the latest version.")
            title = _text(data["title"], 160, "Enter a title.") if "title" in data else row["title"]
            content = self._content(row["kind"], data["content"]) if "content" in data else row["content"]
            changed = title != row["title"] or content != row["content"]
        if changed and row["shared"] and row["kind"] != "view":
            self.app.careful.share(_plain(title, row["kind"], content), row["team_id"], data.get("sure") is True)
        with self.db.write() as db:
            if self._made(db, item)["version"] != row["version"]:
                raise Conflict("This changed on another device. Reload to see the latest version.")
            if row["kind"] == "view" and content != row["content"]:  # one step back
                before = {k: v for k, v in json.loads(row["content"]).items() if k != "before"}
                content = json.dumps({**json.loads(content), "before": before}, ensure_ascii=False)
            if changed:
                db.execute(
                    "INSERT INTO made_versions VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
                    (item, row["version"], row["title"], row["content"], row["updated"]),
                )
                db.execute(
                    "DELETE FROM made_versions WHERE made_id=? AND version<=?", (item, row["version"] - VERSIONS)
                )
            db.execute(
                "UPDATE made SET title=?,content=?,pinned=?,version=version+?,updated=? WHERE id=?",
                (
                    title,
                    content,
                    int(bool(data["pinned"])) if "pinned" in data else row["pinned"],
                    int(changed),
                    time.time() if changed else row["updated"],
                    item,
                ),
            )
        return {"version": row["version"] + changed}

    def versions(self, item: str) -> list[dict]:
        """Newest first, without the one that counts now."""
        with self.db.read() as db:
            self._made(db, item)
            return [
                dict(r)
                for r in db.execute(
                    "SELECT version,title,created,length(content) AS letters FROM made_versions WHERE made_id=? ORDER BY version DESC",
                    (item,),
                ).fetchall()
            ]

    def version(self, item: str, number: str) -> dict:
        with self.db.read() as db:
            self._made(db, item)
            row = db.execute(
                "SELECT version,title,content,created FROM made_versions WHERE made_id=? AND version=?",
                (item, int(number) if number.isdigit() and len(number) < 9 else -1),
            ).fetchone()
        if not row:
            raise NotFound("That version does not exist any more.")
        return {**dict(row), "content": json.loads(row["content"])}

    def go_back(self, item: str, number: str) -> dict:
        """An earlier version counts again. The present one becomes an earlier one, so nothing is lost."""
        old = self.version(item, number)
        with self.db.read() as db:
            now = self._made(db, item)["version"]
        return self.rewrite(
            item,
            {
                "title": old["title"],
                "content": {k: v for k, v in old["content"].items() if k != "before"},
                "version": now,
            },
        )

    def share(self, item: str, team: str | None, sure: bool = False) -> None:
        """Gives the people of one team the link. It never gives them a right: numbers and items stay limited to what each of them may see."""
        if team:
            access.require("work.edit", team)
            with self.db.read() as db:
                row = self._made(db, item)
            if row["kind"] != "view":  # a view holds no values, only what it asks for
                self.app.careful.share(_plain(row["title"], row["kind"], row["content"]), team, sure)
        with self.db.write() as db:
            row = self._made(db, item)
            if team:
                if (
                    team not in (access.PERSONAL_TEAM,)
                    and not db.execute("SELECT 1 AS ok FROM teams WHERE id=?", (team,)).fetchone()
                ):
                    raise NotFound("That team does not exist.")
            db.execute("UPDATE made SET shared=?,team_id=? WHERE id=?", (int(bool(team)), team or "", item))
            log(
                db,
                "made.shared",
                {"document": "A document", "sheet": "A table"}.get(row["kind"], "A view"),
                "shared" if team else "private again",
                team or row["team_id"],
                item,
            )

    def discard(self, item: str) -> str:
        """Moves it to the bin. The answer is its place there."""
        with self.db.write() as db:
            return self.app.bin.own(db, "made", item, self._made(db, item)["title"])

    # -- memory ------------------------------------------------------------------------
    def memories(self) -> list[dict]:
        return self.db.rows("SELECT id,text,created FROM memories WHERE person_id=? ORDER BY created", self.me())

    def remember(self, text, memory: str | None = None) -> dict:
        text = _text(text, 300, "Write what the AI should remember.")
        with self.db.write() as db:
            if memory:
                if not db.execute(
                    "UPDATE memories SET text=? WHERE id=? AND person_id=?", (text, memory, self.me())
                ).rowcount:
                    raise NotFound(GONE)
            else:
                self._room(db, "memories")
                memory = new_id()
                db.execute("INSERT INTO memories VALUES(?,?,?,?)", (memory, self.me(), text, time.time()))
        return {"id": memory}

    def forget(self, memory: str) -> None:
        """One line, or everything with "all"."""
        with self.db.write() as db:
            if (
                not db.execute(
                    "DELETE FROM memories WHERE person_id=? AND (id=? OR ?='all')", (self.me(), memory, memory)
                ).rowcount
                and memory != "all"
            ):
                raise NotFound(GONE)

    def known(self) -> str:
        """What goes to the model with each question, newest first and at most about 500 tokens."""
        if not self.settings()["memory"]:
            return ""
        lines, room = [], 2000
        for m in reversed(self.memories()):
            room -= len(m["text"]) + 3
            if room < 0:
                break
            lines.append("- " + m["text"])
        return "\n".join(lines)

    # -- people who left ------------------------------------------------------------------
    def clean(self, now: float | None = None) -> dict:
        """Deletes the private things of people who left, after the days that the organization has set. The work of the team stays."""
        now, days, gone = now or time.time(), int(self.db.setting("keep_leavers", str(KEEP_LEAVERS))), 0
        with self.db.write() as db:
            db.execute("DELETE FROM leavers WHERE person_id NOT IN (SELECT id FROM people WHERE status='disabled')")
            for p in db.execute("SELECT id FROM people WHERE status='disabled'").fetchall():
                db.execute("INSERT INTO leavers VALUES(?,?) ON CONFLICT DO NOTHING", (p["id"], now))
            for p in db.execute("SELECT person_id FROM leavers WHERE since<=?", (now - days * 86400,)).fetchall():
                removed = sum(
                    db.execute(
                        f"DELETE FROM {table} WHERE person_id=?",  # astraforge-ignore: python-sql-text names from this file
                        (p["person_id"],),
                    ).rowcount
                    for table in self.private
                )
                gone += removed > 0
        return {"cleaned": gone}


PRIVATE = (
    "plans",
    "bin",
    "todos",
    "todo_refused",
    "memories",
    "person_settings",
    "made",
    "events",
    "files",
    "conversations",
    "folders",
    "drafts",
    "notice_settings",
    "notifications",
)
