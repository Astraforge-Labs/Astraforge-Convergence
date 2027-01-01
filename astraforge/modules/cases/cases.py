# SPDX-License-Identifier: AGPL-3.0-only
"""Investigations: two people may read what one person keeps private, for a reason, inside limits and for a time.

No role can read a private chat without a case, and nobody opens a case alone. Only the two people of a case can use it, they are
never the ones that it is about, and each look into it stands in the history. When its time is over, it shows nothing any more.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import io
import json
import time
import zipfile

from ... import __version__, access
from ...db import new_id
from ...errors import AppError, Conflict, NotFound
from ...history import log
from ...web import Response
from .holds import WHOLE, words

GONE = "That investigation does not exist, or it is not yours."
LONGEST, MOST, BYTES = 90, 1000, 200 * 1024 * 1024
WHAT = {
    "talk": "Messages with colleagues",
    "chats": "Chats with the AI",
    "files": "Files",
    "documents": "Documents and tables",
    "personal": "To-dos, calendar and what the AI remembers",
}
README = """Investigation {number}: {title}

Made by AstraForge Convergence {version} on {when}. items.json holds everything in one file for other tools.
Check that nothing was changed, with OpenSSL 1.1.1 or later:

  Files:           sha256sum -c SHA256SUMS
{check}"""


def _day(value, missing: str) -> str:
    try:
        return datetime.date.fromisoformat(str(value or "")).isoformat()
    except ValueError:
        raise AppError(missing) from None


def _time(moment) -> str:
    return datetime.datetime.fromtimestamp(moment, datetime.UTC).strftime("%Y-%m-%d %H:%M UTC") if moment else ""


class Cases:
    def __init__(self, app):
        self.app, self.db = app, app.db
        app.second.handle("case.open", ("case.manage",), lambda item, p: self._open(item, p))
        app.jobs.every("cases.look", 3600, lambda payload, job: {"ended": self.look()})

    # -- which there are -----------------------------------------------------------------
    def page(self) -> dict:
        me = access.require("case.manage").id
        with access.acting_as(access.SYSTEM):
            rows = self.db.rows(
                "SELECT * FROM cases WHERE by_id=? OR second_id=? ORDER BY created DESC LIMIT 200", me, me
            )
            people = self.db.rows("SELECT id,name,email,status FROM people ORDER BY lower(name)")
            teams, projects = (
                self.db.rows("SELECT id,name FROM teams ORDER BY lower(name)"),
                self.db.rows("SELECT id,name FROM projects WHERE closed=0 ORDER BY lower(name)"),
            )
        return {
            "cases": [self._shown(r) for r in rows],
            "what": WHAT,
            "longest": LONGEST,
            "choices": {
                "person": [
                    [p["id"], f"{p['name']} ({p['email'] or 'no email'}){'' if p['status'] == 'active' else ', left'}"]
                    for p in people
                    if p["id"] != me
                ],
                "team": [[t["id"], t["name"]] for t in teams],
                "project": [[p["id"], p["name"]] for p in projects],
            },
        }

    @staticmethod
    def _shown(r: dict) -> dict:
        return {
            **{
                k: r[k]
                for k in (
                    "id",
                    "number",
                    "title",
                    "reason",
                    "first",
                    "last",
                    "words",
                    "by_name",
                    "second_name",
                    "created",
                    "until",
                )
            },
            "people": list(json.loads(r["people"]).values()),
            "what": json.loads(r["what"]),
            "told": bool(r["tell"]),
            "open": not r["ended"] and r["until"] > time.time(),
        }

    def _row(self, case: str, running: bool = True) -> dict:
        me = access.require("case.manage").id
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT * FROM cases WHERE id=? AND (by_id=? OR second_id=?)", case, me, me)
        if not row:
            raise NotFound(GONE)
        if running and (row["ended"] or row["until"] <= time.time()):
            raise Conflict("This investigation has ended. Open a new one when it has to go on.")
        return row

    # -- opening and ending ----------------------------------------------------------------
    def ask(self, data: dict) -> dict:
        me = access.require("case.manage")
        title, reason = (
            words(data.get("title"), 160, "Enter a title."),
            words(data.get("reason"), 2000, "Write why. The second person reads it."),
        )
        given = data.get("people")
        if not isinstance(given, list) or not 1 <= len(set(map(str, given))) <= 20:
            raise AppError("Choose one to 20 people.")
        if me.id in given:
            raise AppError("Nobody investigates themselves.")
        with access.acting_as(access.SYSTEM):
            people = {
                p: (self.db.one("SELECT name FROM people WHERE id=?", p) or {"name": ""})["name"]
                for p in dict.fromkeys(map(str, given))
            }
        if not all(people.values()):
            raise NotFound("That person does not exist.")
        first, last = _day(data.get("first"), "Choose the first day."), _day(data.get("last"), "Choose the last day.")
        what = [k for k in WHAT if k in (data.get("what") or ())] if isinstance(data.get("what"), list) else list(WHAT)
        try:
            days = int(data.get("days") or 30)
        except (TypeError, ValueError):
            days = 0
        if last < first or not what or not 1 <= days <= LONGEST:
            raise AppError(
                "Choose what is looked at."
                if not what
                else "The last day is before the first one."
                if last < first
                else f"An investigation is open for one to {LONGEST} days."
            )
        found = {
            "title": title,
            "reason": reason,
            "people": people,
            "first": first,
            "last": last,
            "words": " ".join(str(data.get("words") or "").split())[:200],
            "what": what,
            "days": days,
            "tell": data.get("tell") is not False,
            "by": me.id,
            "by_name": me.name,
        }
        lines = [
            f"About: {', '.join(people.values())}",
            f"Why: {reason}",
            f"From {first} until {last}",
            "What: " + ", ".join(WHAT[k].lower() for k in what),
            f"Only with the words: {found['words']}"
            if found["words"]
            else "Without a limit by words, so everything in this time is shown",
            f"Open for {days} days",
            "They are told when it ends" if found["tell"] else "They are never told",
        ]
        case = new_id()
        return self.app.second.need(
            "case.open", WHOLE, case, "An investigation", lines, {**found, "not_for": list(people)}, strict=True
        ) or self._open(case, found)

    def _open(self, case: str, p: dict) -> dict:
        me, now = access.current(), time.time()
        if me.id in p["people"]:
            raise NotFound(GONE)
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            number = db.execute("SELECT coalesce(max(number),0)+1 AS n FROM cases").fetchone()["n"]
            db.execute(
                "INSERT INTO cases(id,number,title,reason,people,first,last,words,what,tell,by_id,by_name,second_id,second_name,created,until) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    case,
                    number,
                    p["title"],
                    p["reason"],
                    json.dumps(p["people"]),
                    p["first"],
                    p["last"],
                    p["words"],
                    json.dumps(p["what"]),
                    int(p["tell"]),
                    p["by"],
                    p["by_name"],
                    me.id,
                    me.name,
                    now,
                    now + p["days"] * 86400,
                ),
            )
        with self.db.write() as db:  # neither the title nor a name: whoever it is about may be able to read the history
            log(
                db,
                "case.opened",
                f"Investigation {number}",
                f"for {p['days']} days, about {len(p['people'])} {'person' if len(p['people']) == 1 else 'people'}",
                item=case,
            )
        return {"id": case}

    def end(self, case: str) -> None:
        self._row(case)
        self._close(case, access.current().name)

    def _close(self, case: str, by: str) -> None:
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            if not db.execute(
                "UPDATE cases SET ended=?,ended_by=? WHERE id=? AND ended IS NULL", (time.time(), by, case)
            ).rowcount:
                return
            row = dict(db.execute("SELECT * FROM cases WHERE id=?", (case,)).fetchone())
            if row["tell"]:
                self.app.notices.own(
                    db,
                    set(json.loads(row["people"])),
                    "privacy",
                    "Your private data was looked at in an investigation. It has ended",
                    "home",
                    f"Two people of your organization looked at what you kept from {row['first']} until {row['last']}: {', '.join(WHAT[k].lower() for k in json.loads(row['what']))}.",
                    once=f"case:{case}",
                )
        with self.db.write() as db:
            log(
                db,
                "case.ended",
                f"Investigation {row['number']}",
                "its time was over" if by == access.SYSTEM.name else "done",
                item=case,
            )

    def look(self) -> int:
        with access.acting_as(access.SYSTEM):
            late = self.db.rows("SELECT id FROM cases WHERE ended IS NULL AND until<=?", time.time())
            for row in late:
                self._close(row["id"], access.SYSTEM.name)
        return len(late)

    # -- looking --------------------------------------------------------------------------------
    def _all(self, row: dict, one: str = "") -> list[dict]:
        """Everything inside the limits, with its text. `one` asks for a single item in the same way, so no other door exists."""
        people, what = json.loads(row["people"]), json.loads(row["what"])
        start = datetime.datetime.combine(
            datetime.date.fromisoformat(row["first"]), datetime.time(), datetime.UTC
        ).timestamp()
        end = (
            datetime.datetime.combine(
                datetime.date.fromisoformat(row["last"]), datetime.time(), datetime.UTC
            ).timestamp()
            + 86400
        )
        wanted = row["words"].lower().split()
        fits = lambda text: not wanted or any(w in text.lower() for w in wanted)
        marks, who, out = ",".join("?" * len(people)), list(people), []

        def put(kind, record, person, title, moment, text, gone="", **more):
            item = f"{kind}:{record}"
            if start <= moment < end and fits(f"{title}\n{text}") and (not one or one == item):
                out.append(
                    {
                        "id": item,
                        "kind": kind.split(".")[0],
                        "person": people[person],
                        "title": title,
                        "time": moment,
                        "gone": gone,
                        "text": text,
                        **more,
                    }
                )

        def chat(record, person, title, messages, gone=""):
            inside = [m for m in messages if start <= m["created"] < end]
            if inside:
                put(
                    "chats" + gone,
                    record,
                    person,
                    title,
                    max(m["created"] for m in inside),
                    "\n\n".join(
                        f"[{_time(m['created'])}] {people[person] if m['role'] == 'user' else m['model'] or 'Assistant'}:\n{m['content']}"
                        for m in inside
                    ),
                    gone.strip("."),
                )

        with access.acting_as(access.SYSTEM):
            if "chats" in what:
                talks = self.db.rows(
                    f"SELECT id,person_id,title FROM conversations WHERE person_id IN ({marks})",  # astraforge-ignore: python-sql-text only ? marks
                    *who,
                )
                said: dict[str, list] = {}
                for m in self.db.rows(
                    f"SELECT m.conversation_id,m.role,m.content,m.model,m.created FROM messages m JOIN conversations c ON c.id=m.conversation_id WHERE c.person_id IN ({marks}) AND m.created>=? AND m.created<? ORDER BY m.id",  # astraforge-ignore: python-sql-text only ? marks
                    *who,
                    start,
                    end,
                ):
                    said.setdefault(m["conversation_id"], []).append(m)
                for t in talks:
                    chat(t["id"], t["person_id"], t["title"], said.get(t["id"], []))
            if "talk" in what:
                self._talks(row, who, marks, start, end, put, people)
            if "files" in what:
                for f in self.db.rows(
                    f"SELECT id,person_id,name,text,stored_id,created FROM files WHERE person_id IN ({marks}) AND created>=? AND created<?",  # astraforge-ignore: python-sql-text only ? marks
                    *who,
                    start,
                    end,
                ):
                    put("files", f["id"], f["person_id"], f["name"], f["created"], f["text"], stored=f["stored_id"])
            if "documents" in what:
                for d in self.db.rows(
                    f"SELECT id,person_id,kind,title,content,updated FROM made WHERE person_id IN ({marks}) AND kind<>'view' AND updated>=? AND updated<?",  # astraforge-ignore: python-sql-text only ? marks
                    *who,
                    start,
                    end,
                ):
                    put(
                        "documents",
                        d["id"],
                        d["person_id"],
                        d["title"],
                        d["updated"],
                        self._plain(d["kind"], d["content"]),
                    )
            if "personal" in what:
                for t in self.db.rows(
                    f"SELECT id,person_id,text,note,created FROM todos WHERE person_id IN ({marks})",  # astraforge-ignore: python-sql-text only ? marks
                    *who,
                ):
                    put("personal.todo", t["id"], t["person_id"], t["text"], t["created"], t["note"])
                for e in self.db.rows(
                    f"SELECT id,person_id,title,starts,place,people FROM events WHERE person_id IN ({marks})",  # astraforge-ignore: python-sql-text only ? marks
                    *who,
                ):
                    put(
                        "personal.event",
                        e["id"],
                        e["person_id"],
                        e["title"],
                        e["starts"],
                        f"{_time(e['starts'])}\n{e['place']}\n{', '.join(map(str, json.loads(e['people'] or '[]')))}",
                    )
                for m in self.db.rows(
                    f"SELECT id,person_id,text,created FROM memories WHERE person_id IN ({marks})",  # astraforge-ignore: python-sql-text only ? marks
                    *who,
                ):
                    put("personal.memory", m["id"], m["person_id"], m["text"][:80], m["created"], m["text"])
            self._kept(who, what, marks, put, chat)
        return sorted(out, key=lambda i: i["time"], reverse=True)

    def _talks(self, row, who, marks, start, end, put, people) -> None:
        """Conversations that one of these people was in, with what the others wrote in this time. Without it, nobody could understand them."""
        said: dict[str, list] = {}
        for m in self.db.rows(
            f"SELECT x.id,x.talk_id,x.author,x.text,x.created FROM talk_messages x WHERE x.created>=? AND x.created<? AND x.removed IS NULL AND x.talk_id IN (SELECT talk_id FROM talk_members WHERE person_id IN ({marks})) ORDER BY x.created",  # astraforge-ignore: python-sql-text only ? marks
            start,
            end,
            *who,
        ):
            said.setdefault(m["talk_id"], []).append(m)
        for talk, messages in said.items():
            members = self.db.rows(
                "SELECT person_id,name,since,gone FROM talk_members WHERE talk_id=? ORDER BY lower(name)", talk
            )
            for own in (m for m in members if m["person_id"] in people):
                inside = [
                    m
                    for m in messages
                    if m["created"] >= own["since"] and (not own["gone"] or m["created"] <= own["gone"])
                ]
                if inside:
                    put(
                        "talk",
                        f"{talk}.{own['person_id']}",
                        own["person_id"],
                        ", ".join(m["name"] for m in members)[:160],
                        inside[-1]["created"],
                        "\n\n".join(f"[{_time(m['created'])}] {m['author']}:\n{m['text']}" for m in inside),
                    )

    def _kept(self, who, what, marks, put, chat) -> None:
        """What a legal hold has kept, after the person deleted or changed it."""
        talks: dict[str, list] = {}
        titles: dict[str, tuple[str, str]] = {}
        for c in self.db.rows(
            f"SELECT id,kind,record,why,person_id,data,time FROM held_copies WHERE person_id IN ({marks}) ORDER BY id",  # astraforge-ignore: python-sql-text only ? marks
            *who,
        ):
            d, gone, mark = (
                json.loads(c["data"]),
                "deleted" if c["why"] == "delete" else "changed",
                f"{c['record']}.{c['id']}",
            )
            if c["kind"] == "messages" and "chats" in what:
                talks.setdefault(d["conversation_id"], []).append({**d, "person": c["person_id"]})
            elif c["kind"] == "conversations":
                titles[c["record"]] = d["title"], c["person_id"]
            elif c["kind"] == "talk_messages" and "talk" in what and d["text"]:
                put(
                    "talk",
                    mark,
                    c["person_id"],
                    d.get("names") or "A conversation",
                    d["created"],
                    f"[{_time(d['created'])}] {d['author']}:\n{d['text']}",
                    gone,
                )
            elif c["kind"] == "talk_files" and "talk" in what:
                put("talk", mark, c["person_id"], d["name"], d["created"], "", gone, stored=d["stored_id"])
            elif c["kind"] == "files" and "files" in what:
                put("files", mark, c["person_id"], d["name"], d["created"], d["text"], gone, stored=d["stored_id"])
            elif c["kind"] in ("made", "made_versions") and "documents" in what and d.get("kind") != "view":
                put(
                    "documents",
                    mark,
                    c["person_id"],
                    d["title"],
                    d.get("updated") or d["created"],
                    self._plain(d.get("kind") or "", d["content"]),
                    gone,
                )
            elif c["kind"] in ("todos", "events", "memories") and "personal" in what:
                put(
                    "personal",
                    mark,
                    c["person_id"],
                    (d.get("title") or d["text"])[:80],
                    d.get("starts") or d["created"],
                    "\n".join(str(d[k]) for k in ("text", "note", "place", "people") if d.get(k)),
                    gone,
                )
        for talk, messages in talks.items():
            title, person = titles.get(talk, ("A part of a conversation", messages[0]["person"]))
            chat(talk, person, title, sorted(messages, key=lambda m: m["id"]), ".deleted")

    @staticmethod
    def _plain(kind: str, content: str) -> str:
        data = json.loads(content)
        return (
            data["text"]
            if isinstance(data, dict) and isinstance(data.get("text"), str)
            else json.dumps(data, ensure_ascii=False, indent=1)
        )

    def _note(self, row: dict, event: str, about: str) -> None:
        with self.db.write() as db:
            log(db, event, f"Investigation {row['number']}", about, item=row["id"])

    def search(self, case: str) -> dict:
        """What there is, without its text."""
        row = self._row(case)
        found = self._all(row)
        self._note(row, "case.searched", f"{len(found)} items")
        return {
            "items": [{k: i[k] for k in ("id", "kind", "person", "title", "time", "gone")} for i in found[:MOST]],
            "total": len(found),
        }

    def read(self, case: str, item: str) -> dict:
        row = self._row(case)
        found = next(iter(self._all(row, str(item))), None)
        if not found:
            raise NotFound("That does not exist inside the limits of this investigation.")
        self._note(row, "case.read", f"one item: {found['kind']} {str(item).partition(':')[2][:40]}")
        return {k: found[k] for k in ("id", "kind", "person", "title", "time", "gone", "text")}

    def export(self, case: str) -> Response:
        row, files, size = self._row(case), {}, 0
        found = self._all(row)
        for n, i in enumerate(found, 1):
            i["number"] = n
            if stored := i.pop("stored", ""):
                try:
                    data = self.app.store.get(stored)
                except AppError as exc:
                    i["file"] = f"missing: {exc}"
                    continue
                i["file"] = f"files/{n:04}-{hashlib.sha256(data).hexdigest()[:12]}.bin"
                files[i["file"]], size = data, size + len(data)
            if size > BYTES:
                raise AppError("This is more than 200 MB. Open an investigation with narrower limits.")
        about = {
            **{k: v for k, v in self._shown(row).items() if k not in ("id", "open")},
            "created": _time(row["created"]),
            "until": _time(row["until"]),
            "exported": _time(time.time()),
            "exported_by": access.current().name,
        }
        files["items.json"] = json.dumps(
            {"about": about, "items": [{**i, "time": _time(i["time"])} for i in found]}, indent=1, ensure_ascii=False
        ).encode()
        signer = self.app.proofs.signer
        key = signer.public_key()
        files["README.txt"] = README.format(
            number=row["number"],
            title=row["title"],
            version=__version__,
            when=about["exported"],
            check="  Signature:       openssl pkeyutl -verify -pubin -inkey public-key.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig\n"
            if key
            else "",
        ).encode()
        sums = files["SHA256SUMS"] = "".join(
            f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
        ).encode()
        if key:
            files["SHA256SUMS.sig"], files["public-key.pem"] = (
                base64.b64decode(signer.sign(sums).partition(":")[2]),
                key.encode(),
            )
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        self._note(row, "case.exported", f"{len(found)} items, {hashlib.sha256(sums).hexdigest()}")
        return Response(
            200,
            out.getvalue(),
            "application/zip",
            {"Content-Disposition": f"attachment; filename=investigation-{row['number']}.zip"},
        )
