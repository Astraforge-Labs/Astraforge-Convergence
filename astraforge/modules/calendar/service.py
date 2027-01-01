# SPDX-License-Identifier: AGPL-3.0-only
"""One calendar for the work: own events, those of Outlook or Google, sprints, deadlines, freezes, releases and who is away."""

from __future__ import annotations

import datetime
import json
import re
import time

from ... import access, net
from ...day import clock
from ...db import new_id
from ...errors import AppError, NotFound, ServiceError
from ...history import log
from . import ics

EVERY, AHEAD, BACK = 3600, 90, 7  # seconds between two looks, and days around today that are read
SOON = 10 * 60  # a reminder comes so long before an event
GONE = "This does not exist any more."
MAIL = re.compile(r"[^@\s,;<>\"]{1,64}@[A-Za-z0-9.-]{1,200}\.[A-Za-z]{2,20}")


def _day(value) -> str:
    try:
        return datetime.date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise AppError("Enter a day like 2027-01-15.") from None


class Calendar:
    def __init__(self, app):
        self.app, self.db = app, app.db
        app.jobs.every("calendar.plan", EVERY, lambda payload, job: self.plan())
        app.jobs.every("calendar.soon", 300, lambda payload, job: self.soon())
        app.jobs.handlers["calendar.read"] = lambda payload, job: self.fetch(payload["link"])

    # -- calendars from elsewhere -----------------------------------------------------------
    def links(self) -> list[dict]:
        return self.db.rows(
            "SELECT id,name,checked,error,events FROM calendar_links WHERE person_id=? ORDER BY lower(name)",
            access.current().id,
        )

    def add_link(self, q: dict) -> dict:
        """The address often is the only key to a calendar, so it is kept like a password."""
        name, address = " ".join(str(q.get("name") or "").split())[:80], str(q.get("address") or "").strip()
        address = re.sub(r"^webcal://", "https://", address)
        if not name or not address.startswith("https://") or len(address) > 2000:
            raise AppError("Enter a name, and the address of the calendar. It starts with https:// or webcal://.")
        me, link = access.current(), new_id()
        if len(self.links()) >= 10:
            raise AppError("Ten calendars are the most. Remove one first.")
        found, strange = self._read(address, int(q.get("offset") or 0))
        ref = self.app.vault.put({"address": address})
        with self.db.write() as db:
            db.execute(
                "INSERT INTO calendar_links(id,person_id,name,secret_ref,zone_offset,created) VALUES(?,?,?,?,?,?)",
                (link, me.id, name, ref, max(-840, min(840, int(q.get("offset") or 0))), time.time()),
            )
        self._keep(link, me.id, found, strange)
        return {"id": link, "events": len(found), "strange": strange}

    def remove_link(self, link: str) -> None:
        row = self.db.one("SELECT * FROM calendar_links WHERE id=? AND person_id=?", link, access.current().id)
        if not row:
            raise NotFound(GONE)
        with self.db.write() as db:
            db.execute("DELETE FROM events WHERE person_id=? AND source=?", (row["person_id"], link))
            db.execute("DELETE FROM calendar_links WHERE id=?", (link,))
        self.app.vault.drop(row["secret_ref"])

    def _read(self, address: str, offset: int) -> tuple[list[ics.Event], int]:
        with net.open_url(
            address,
            headers={"Accept": "text/calendar, */*"},
            timeout=60,
            redirect_hosts=("outlook.office365.com", "outlook.live.com", "calendar.google.com", "p.icloud.com"),
        ) as reply:
            if reply.status != 200:
                raise ServiceError(net.explain(reply.status, "The calendar"), reply.status)
            text = net.read_limited(reply, 10_000_000).decode("utf-8-sig", "replace")
        now = time.time()
        return ics.read(text, now - BACK * 86400, now + AHEAD * 86400, offset)

    def _keep(self, link: str, person: str, found: list[ics.Event], strange: int) -> None:
        with self.db.write() as db:
            kept = {
                r["outside_id"]: r
                for r in db.execute(
                    "SELECT id,outside_id,starts FROM events WHERE person_id=? AND source=?", (person, link)
                ).fetchall()
            }
            for e in found:
                old = kept.pop(e.id, None)
                if old:  # an answer to "how did it go" and a sent reminder stay, unless it was moved
                    db.execute(
                        "UPDATE events SET title=?,starts=?,ends=?,all_day=?,place=?,people=?,told=CASE WHEN starts=? THEN told ELSE 0 END WHERE id=?",
                        (e.title, e.starts, e.ends, int(e.all_day), e.place, json.dumps(e.people), e.starts, old["id"]),
                    )
                else:
                    db.execute(
                        "INSERT INTO events(id,person_id,source,outside_id,title,starts,ends,all_day,place,people) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                        (
                            new_id(),
                            person,
                            link,
                            e.id,
                            e.title,
                            e.starts,
                            e.ends,
                            int(e.all_day),
                            e.place,
                            json.dumps(e.people),
                        ),
                    )
            limit = time.time() - BACK * 86400
            for r in kept.values():  # removed there, so it goes here too. What is over stays
                if r["starts"] > limit:
                    db.execute("DELETE FROM events WHERE id=?", (r["id"],))
            db.execute(
                "UPDATE calendar_links SET checked=?,error=?,events=? WHERE id=?",
                (time.time(), f"{strange} events could not be read." if strange else "", len(found), link),
            )

    def plan(self) -> dict:
        rows = self.db.rows("SELECT id FROM calendar_links")
        for r in rows:
            self.app.jobs.add(
                "calendar.read", {"link": r["id"]}, once=f"calendar:{r['id']}:{int(time.time() // EVERY)}"
            )
        return {"calendars": len(rows)}

    def fetch(self, link: str) -> dict:
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT * FROM calendar_links WHERE id=?", link)
            if (
                row and self.db.shared and not self.app.people.actor(row["person_id"])
            ):  # someone who has left leaves no private calendar behind
                with self.db.write() as db:
                    db.execute("DELETE FROM events WHERE source=?", (link,))
                    db.execute("DELETE FROM calendar_links WHERE id=?", (link,))
                self.app.vault.drop(row["secret_ref"])
                row = None
            if not row:
                return {"skipped": True}
            try:
                found, strange = self._read(self.app.vault.get(row["secret_ref"])["address"], row["zone_offset"])
            except AppError as exc:
                with self.db.write() as db:
                    db.execute("UPDATE calendar_links SET error=? WHERE id=?", (str(exc)[:300], link))
                return {"error": True}
            self._keep(link, row["person_id"], found, strange)
        return {"events": len(found)}

    def soon(self, now: float | None = None) -> dict:
        """One message shortly before an event starts."""
        now, told = now or time.time(), 0
        with self.db.write() as db:
            for r in db.execute(
                "UPDATE events SET told=1 WHERE told=0 AND all_day=0 AND starts>? AND starts<=? RETURNING person_id,title,starts,place",
                (now, now + SOON),
            ).fetchall():
                told += db.execute(
                    "INSERT INTO notifications(id,person_id,team_id,kind,title,note,by_person,place,created,once) VALUES(?,?,?,?,?,?,?,?,?,NULL)",
                    (
                        new_id(),
                        r["person_id"],
                        access.PERSONAL_TEAM if not self.db.shared else "",
                        "soon",
                        f"{r['title'][:200]}, in {max(1, round((r['starts'] - now) / 60))} minutes",
                        r["place"][:300],
                        "Calendar",
                        "calendar",
                        now,
                    ),
                ).rowcount
        return {"told": told}

    # -- who is away ------------------------------------------------------------------------------
    def add_away(self, q: dict) -> dict:
        starts, ends, me = _day(q.get("starts")), _day(q.get("ends") or q.get("starts")), access.current()
        team = access.team_for_new("work.edit", q.get("team"))
        if not starts <= ends or (datetime.date.fromisoformat(ends) - datetime.date.fromisoformat(starts)).days > 366:
            raise AppError("The last day comes after the first one, and at most a year later.")
        away = new_id()
        with self.db.write() as db:
            db.execute(
                "INSERT INTO calendar_away(id,team_id,person_id,name,starts,ends) VALUES(?,?,?,?,?,?)",
                (away, team, me.id, me.name, starts, ends),
            )
            log(db, "calendar.away", me.name, f"{starts} to {ends}", team, away)
        return {"id": away}

    def remove_away(self, away: str) -> None:
        row, me = self.db.one("SELECT * FROM calendar_away WHERE id=?", away), access.current()
        if not row or not me.can("work.read", row["team_id"]):
            raise NotFound(GONE)
        if row["person_id"] != me.id:
            access.require("work.manage", row["team_id"])
        with self.db.write() as db:
            db.execute("DELETE FROM calendar_away WHERE id=?", (away,))
            log(db, "calendar.away", row["name"], "removed", row["team_id"], away)

    def missing(self, block: dict, today: datetime.date, until: datetime.date) -> str:
        """For the forecast of a burndown: who is away before the deadline. It says so and does not hide it in a number."""
        team = (
            self.db.one("SELECT team_id FROM projects WHERE id=?", block["project_id"])["team_id"]
            if block.get("project_id")
            else self.db.one(
                "SELECT p.team_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?", block["under"]
            )["team_id"]
        )
        rows = self.db.rows(
            "SELECT name,starts,ends FROM calendar_away WHERE team_id=? AND ends>=? AND starts<=?",
            team,
            today.isoformat(),
            until.isoformat(),
        )
        days = {r["name"]: 0 for r in rows}
        for r in rows:
            at, last = (
                max(today, datetime.date.fromisoformat(r["starts"])),
                min(until, datetime.date.fromisoformat(r["ends"])),
            )
            days[r["name"]] += sum((at + datetime.timedelta(days=n)).weekday() < 5 for n in range((last - at).days + 1))
        away = [f"{n} for {d} {'day' if d == 1 else 'days'}" for n, d in days.items() if d]
        return f"Away before the deadline: {', '.join(away[:8])}. The forecast does not count this." if away else ""

    # -- a time for a release -----------------------------------------------------------------------
    def plan_release(self, release: str, q: dict) -> dict:
        """Only a time in the calendar. It starts nothing."""
        found, me = self.app.places.open("release", release), access.current()
        row = self.db.one("SELECT asked_by,state,environment_id FROM releases WHERE id=?", found["id"])
        if row["asked_by"] != me.id:
            access.require("release.manage", found["team"])
        if row["state"] not in ("asked", "approved"):
            raise AppError("This release has started already.")
        try:
            at = float(q["at"]) if q.get("at") else None
        except (TypeError, ValueError):
            raise AppError("Enter when the release should start.") from None
        with self.db.write() as db:
            db.execute("DELETE FROM calendar_releases WHERE release_id=?", (found["id"],))
            if at:
                db.execute(
                    "INSERT INTO calendar_releases(release_id,team_id,at) VALUES(?,?,?)",
                    (found["id"], found["team"], at),
                )
            log(
                db,
                "calendar.release",
                found["title"],
                time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(at)) if at else "no time",
                found["team"],
                found["id"],
            )
            frozen = (
                db.execute(
                    "SELECT name FROM freezes WHERE team_id=? AND (environment_id IS NULL OR environment_id=?) AND starts<=? AND ends>=?",
                    (found["team"], row["environment_id"], at or 0, at or 0),
                ).fetchone()
                if at
                else None
            )
        return {"warning": f"{frozen['name']} is a freeze at that time." if frozen else ""}

    # -- invitations --------------------------------------------------------------------------------
    def invite(self, q: dict) -> dict:
        """Puts the meeting into the own calendar and sends one invitation to each address. The answer comes to the inbox of the person."""
        to = list(dict.fromkeys(a.strip().lower() for a in q.get("to") or [] if isinstance(a, str) and a.strip()))
        if not to or len(to) > 50 or not all(MAIL.fullmatch(a) for a in to):
            raise AppError("Name the email addresses of one to 50 people.")
        made = self.app.day.add_event({**q, "people": to})
        event = self.db.one("SELECT * FROM events WHERE id=?", made["id"])
        me = access.current()
        own = self.db.one("SELECT email FROM people WHERE id=?", me.id)
        sender = own["email"] if own and own["email"] else ""
        text = str(q.get("text") or "")[:2000]
        file = ics.write(
            event["id"],
            event["title"],
            event["starts"],
            event["ends"],
            place=event["place"],
            text=text,
            sender=sender,
            to=to,
            stamp=time.time(),
        )
        if not self.app.notices.mail_settings()["host"] or not sender:
            return {**made, "file": file, "sent": 0}
        failed = []
        for address in to:
            try:
                self.app.notices.email(
                    address,
                    event["title"],
                    "\n\n".join(filter(None, [f"{me.name} invites you: {event['title']}", event["place"], text])),
                    calendar=file,
                    reply_to=sender,
                )
            except ServiceError:
                failed.append(address)
        with self.db.write() as db:
            if len(failed) < len(to):
                db.execute("UPDATE events SET sent=1 WHERE id=?", (event["id"],))
            log(db, "calendar.invited", event["title"], f"{len(to) - len(failed)} of {len(to)} sent")
        if failed:
            raise ServiceError(
                f"The meeting is in your calendar, but these did not get an invitation: {', '.join(failed[:10])}."
            )
        return {**made, "file": file, "sent": len(to)}

    def tell(self, event: str, what: str) -> dict:
        """Sends the new time to those who were invited, or that the meeting does not take place."""
        row = self.app.day._event(event)
        to, me = [a for a in json.loads(row["people"]) if MAIL.fullmatch(a)], access.current()
        if what not in ("changed", "cancelled"):
            raise AppError("Say what has changed.")
        if not row["sent"] or not to:
            raise AppError("AstraForge has sent no invitation for this event.")
        own = self.db.one("SELECT email FROM people WHERE id=?", me.id)
        sender = own["email"] if own and own["email"] else ""
        if not self.app.notices.mail_settings()["host"] or not sender:
            raise AppError("AstraForge cannot send mail at the moment.")
        off = what == "cancelled"
        file = ics.write(
            row["id"],
            row["title"],
            row["starts"],
            row["ends"],
            place=row["place"],
            sender=sender,
            to=to,
            stamp=time.time(),
            sequence=row["sent"],
            cancelled=off,
        )
        with self.db.write() as db:
            db.execute("UPDATE events SET sent=sent+1 WHERE id=?", (event,))
        failed = []
        for address in to:
            try:
                self.app.notices.email(
                    address,
                    ("Cancelled: " if off else "Changed: ") + row["title"],
                    f"{me.name} {'has cancelled' if off else 'has changed'}: {row['title']}"
                    + (f"\n\n{row['place']}" if row["place"] and not off else ""),
                    calendar=file,
                    reply_to=sender,
                )
            except ServiceError:
                failed.append(address)
        with self.db.write() as db:
            log(
                db,
                "calendar.invited",
                row["title"],
                f"{len(to) - len(failed)} of {len(to)} told that it {'does not take place' if off else 'has changed'}",
            )
        if failed:
            raise ServiceError(f"These did not get the message: {', '.join(failed[:10])}.")
        return {"sent": len(to)}

    def file(self, event: str) -> dict:
        row = self.app.day._event(event)
        return {
            "name": re.sub(r"[^\w -]", "", row["title"])[:60].strip() + ".ics",
            "text": ics.write(
                row["id"], row["title"], row["starts"], row["ends"], place=row["place"], stamp=time.time()
            ),
        }

    # -- the page --------------------------------------------------------------------------------------
    def page(self, q: dict) -> dict:
        """Everything between two days that this person may see."""
        first, last, when = _day(q.get("from")), _day(q.get("until")), clock(q)
        days = (datetime.date.fromisoformat(last) - datetime.date.fromisoformat(first)).days
        if not 0 <= days <= 100:
            raise AppError("Look at most at 100 days.")
        start = (
            datetime.datetime.combine(datetime.date.fromisoformat(first), datetime.time(), datetime.UTC).timestamp()
            - when.offset * 60
        )
        end, me, db, out = start + (days + 1) * 86400, access.current(), self.db, []
        on = lambda moment: when.at(moment).date().isoformat()
        add = lambda kind, title, a, b, note="", to="", own=False, id="", at="", outside=False: out.append(
            {
                "kind": kind,
                "title": title,
                "from": a,
                "to": b,
                "note": note,
                "place": to,
                "own": own,
                "id": id,
                "at": at,
                "outside": outside,
            }
        )
        for e in self.app.day.events(start, end):
            add(
                "event",
                e["title"],
                on(e["starts"]),
                on(max(e["starts"], e["ends"] - 1)),
                e["place"],
                "",
                True,
                e["id"],
                "" if e["all_day"] else f"{when.at(e['starts']):%H:%M}",
                e["outside"],
            )
        where, teams = access.only("work.read", "p.team_id")
        if me.can("work.read"):
            for s in db.rows(
                f"SELECT s.name,s.starts,s.ends,p.id,p.code FROM sprints s JOIN projects p ON p.id=s.project_id WHERE {where} AND s.starts<=? AND s.ends>=? ORDER BY s.starts LIMIT 100",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *teams,
                last,
                first,
            ):
                add(
                    "sprint",
                    f"{s['code']}: {s['name']}",
                    s["starts"],
                    s["ends"],
                    "Sprint",
                    f"orchestrator/{s['id']}/plan",
                )
            for t in db.rows(
                f"SELECT t.id,t.number,t.title,t.due,t.type,t.owner,p.code FROM tasks t JOIN projects p ON p.id=t.project_id WHERE {where} AND t.stage<3 AND t.due>=? AND t.due<=? AND (t.type IN ('epic','feature') OR t.owner_id=? OR ?='local' AND lower(t.owner) IN ('you','me')) ORDER BY t.due LIMIT 200",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *teams,
                first,
                last,
                me.id,
                me.id,
            ):
                add(
                    "deadline",
                    f"{t['code']}-{t['number']} {t['title']}",
                    t["due"],
                    t["due"],
                    "Due",
                    f"open/ticket/{t['id']}",
                )
            where, teams = access.only("work.read", "a.team_id")
            for a in db.rows(
                f"SELECT a.* FROM calendar_away a WHERE {where} AND a.starts<=? AND a.ends>=? ORDER BY a.starts LIMIT 200",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *teams,
                last,
                first,
            ):
                add(
                    "away",
                    "You are away" if a["person_id"] == me.id else f"{a['name']} is away",
                    a["starts"],
                    a["ends"],
                    "",
                    "",
                    a["person_id"] == me.id,
                    a["id"],
                )
        if me.can("pipeline.read"):
            where, teams = access.only("pipeline.read", "f.team_id")
            for f in db.rows(
                f"SELECT f.name,f.starts,f.ends FROM freezes f WHERE {where} AND f.starts<? AND f.ends>=? ORDER BY f.starts LIMIT 50",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *teams,
                end,
                start,
            ):
                add("freeze", f"Freeze: {f['name']}", on(f["starts"]), on(f["ends"]), "No releases", "deploy/releases")
            where, teams = access.only("pipeline.read", "r.team_id")
            for r in db.rows(
                f"SELECT r.id,r.version,r.state,r.finished,e.name AS environment,c.at FROM releases r JOIN environments e ON e.id=r.environment_id LEFT JOIN calendar_releases c ON c.release_id=r.id WHERE {where} AND (c.at>=? AND c.at<? AND r.state IN ('asked','approved') OR r.finished>=? AND r.finished<?) ORDER BY r.created LIMIT 100",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *teams,
                start,
                end,
                start,
                end,
            ):
                moment = r["finished"] or r["at"]
                add(
                    "release",
                    f"{r['version']} to {r['environment']}",
                    on(moment),
                    on(moment),
                    {"done": "Done", "failed": "Failed"}.get(r["state"], "Planned"),
                    f"deploy/releases/{r['id']}",
                    at=f"{when.at(moment):%H:%M}",
                )
        order = {"freeze": 0, "sprint": 1, "away": 2, "event": 3, "release": 4, "deadline": 5}
        out.sort(key=lambda x: (x["from"], order[x["kind"]], x["at"], x["title"]))
        return {"today": when.today, "items": out, "links": self.links(), "waiting": self._waiting()}

    def _waiting(self) -> list[dict]:
        """Releases that have no time yet."""
        if not access.current().can("pipeline.read"):
            return []
        where, teams = access.only("pipeline.read", "r.team_id")
        return self.db.rows(
            f"SELECT r.id,r.version,e.name AS environment FROM releases r JOIN environments e ON e.id=r.environment_id LEFT JOIN calendar_releases c ON c.release_id=r.id WHERE {where} AND r.state IN ('asked','approved') AND c.at IS NULL ORDER BY r.created LIMIT 20",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
