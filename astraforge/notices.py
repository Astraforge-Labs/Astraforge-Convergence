# SPDX-License-Identifier: AGPL-3.0-only
"""Messages to people: inside the app, by email, and to a team's channel in Slack or Microsoft Teams.

A message is written only for someone who can see the ticket, and that is checked again when an email leaves.
"""

from __future__ import annotations

import datetime
import json
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from . import access, net
from .db import Database, new_id
from .errors import AppError, ServiceError
from .history import log
from .vault import Vault

KINDS = {
    "assigned": "gave you a ticket",
    "mentioned": "mentioned you",
    "commented": "commented",
    "moved": "moved a ticket",
    "due": "Due soon",
    "rule": "A rule wrote to you",
    "waiting": "waits for you",
    "decided": "answered you",
    "ready": "Finished for you",
    "attacked": "Attackers use this",
    "soon": "Starts soon",
    "refused": "Look at this",
    "request": "answered your request",
    "idea": "answered your idea",
    "duty": "Needs doing",
    "summary": "Your summary",
    "privacy": "About your data",
    "message": "Someone wrote to you",
}
START = {
    "email": ["assigned", "mentioned", "waiting", "decided", "request", "duty", "summary", "privacy", "message"],
    "app": list(KINDS),
    "zone": "",
    "offset": 0,
    "quiet": None,
}
OWN = (
    "soon",
    "request",
    "idea",
    "duty",
    "summary",
    "privacy",
    "message",
)  # about something of the person alone, so no right of a team is asked
KEEP = 90 * 86400
CHANNELS = {
    "slack": re.compile(r"hooks\.slack\.com"),
    "teams": re.compile(r"[\w.-]+\.(webhook\.office\.com|logic\.azure\.com|environment\.api\.powerplatform\.com)"),
}
PLACE = "orchestrator/{project_id}/ticket/{id}"


class Notices:
    def __init__(self, db: Database, vault: Vault, people, jobs, url: str = ""):
        self.db, self.vault, self.people, self.jobs, self.url = db, vault, people, jobs, url
        self.closed = None  # set by the app: who may hear about a confidential item
        self.smtp = smtplib  # tests put a stand-in here
        jobs.every("notices.send", 60, lambda payload, job: {"sent": self.send()})
        jobs.every("notices.due", 3600, lambda payload, job: {"due": self.due()})
        jobs.handlers["channel"] = lambda payload, job: self._post(**payload)

    # -- writing --------------------------------------------------------------------
    def interested(self, db, task) -> set[str]:
        return {
            r["person_id"]
            for r in db.execute("SELECT person_id FROM watchers WHERE task_id=?", (task["id"],)).fetchall()
        } | ({task["owner_id"]} if task["owner_id"] else set())

    def tell(self, db, task, kind: str, people: set[str], text: str = "", once: str = "") -> int:
        """`task` is a row with its team. Nobody hears about their own change, and nobody hears about a ticket they cannot see."""
        return self.say(
            db,
            task["team_id"],
            people,
            kind,
            task["title"],
            PLACE.format(**{k: task[k] for k in ("project_id", "id")}),
            text,
            once,
            about=(("project", task["project_id"]), ("ticket", task["id"])),
        )

    def say(
        self,
        db,
        team: str,
        people: set,
        kind: str,
        title: str,
        place: str,
        text: str = "",
        once: str = "",
        right: str = "work.read",
        about: tuple = (),
    ) -> int:
        """`about` names what the message is about, so that only the right people hear of a confidential item."""
        only = self.closed.only(db, *about) if about and people and self.closed else None
        people = people if only is None else set(people) & only
        me, told, may = (
            access.current(),
            0,
            {p["id"] for p in self.people.who_can(right, team, db, dict(about).get("project", ""))}
            if people
            else set(),
        )
        for person in sorted(filter(None, people)):
            if person not in may or person == me.id and kind not in ("due", "ready", "attacked", "refused"):
                continue
            told += db.execute(
                "INSERT INTO notifications(id,person_id,team_id,kind,title,note,by_person,place,created,once) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (
                    new_id(),
                    person,
                    team,
                    kind,
                    title[:300],
                    text[:500],
                    me.name,
                    place,
                    time.time(),
                    f"{once}:{person}" if once else None,
                ),
            ).rowcount
        return told

    def own(self, db, people: set, kind: str, title: str, place: str, text: str = "", once: str = "") -> int:
        """Something that belongs to these people alone, such as an answer to what they asked. The caller has checked that it is theirs."""
        me, told = access.current(), 0
        for person in sorted(filter(None, people)):
            if person == me.id and kind in ("request", "idea"):
                continue
            told += db.execute(
                "INSERT INTO notifications(id,person_id,team_id,kind,title,note,by_person,place,created,once) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (
                    new_id(),
                    person,
                    access.EVERYWHERE,
                    kind,
                    title[:300],
                    text[:500],
                    "" if kind in ("duty", "summary", "privacy") else me.name,
                    place,
                    time.time(),
                    f"{once}:{person}" if once else None,
                ),
            ).rowcount
        return told

    def wait(
        self, db, team: str, right: str, title: str, place: str, names: list[str] | None = None, about: tuple = ()
    ) -> int:
        """Tells everyone who may decide, or only those that the catalogue names."""
        wanted = {n.lower() for n in names or []}
        return self.say(
            db,
            team,
            {p["id"] for p in self.people.who_can(right, team, db) if not wanted or p["name"].lower() in wanted},
            "waiting",
            title,
            place,
            right=right,
            about=about,
        )

    def announce(self, db, task, event: str, text: str) -> None:
        """Queues a message for the team's channel, if the project has one and wants this event."""
        row = db.execute(
            "SELECT id FROM project_channels WHERE project_id=? AND events LIKE ?", (task["project_id"], f'%"{event}"%')
        ).fetchone()
        if (
            row and self.closed.only(db, ("project", task["project_id"]), ("ticket", task["id"])) is None
        ):  # a channel has readers whom nobody named
            with access.acting_as(access.SYSTEM):
                self.jobs.add(
                    "channel",
                    {
                        "channel": row["id"],
                        "number": task["number"],
                        "title": task["title"],
                        "text": text,
                        "place": PLACE.format(project_id=task["project_id"], id=task["id"]),
                    },
                    db=db,
                )

    @staticmethod
    def _still(person, r) -> bool:
        """Whether someone may still read what they were told. Rights are checked now, not only when it was written."""
        if r["kind"] in OWN:
            return True
        if r["team_id"] == access.EVERYWHERE:
            return any(person.can(right) for right in access.ORGANIZATION)
        return person.can("app.use" if r["kind"] in ("waiting", "decided") else "work.read", r["team_id"])

    # -- reading ----------------------------------------------------------------------
    def list(self) -> dict:
        person = access.current()
        wanted = set(self.settings()["app"])
        rows = self.db.rows(
            "SELECT id,team_id,kind,title,note,by_person,place,created,seen FROM notifications WHERE person_id=? ORDER BY created DESC LIMIT 100",
            person.id,
        )
        rows = [
            {**r, "team": r.pop("team_id"), "text": KINDS[r["kind"]]}
            for r in rows
            if r["kind"] in wanted and self._still(person, r)
        ]
        return {"unread": sum(r["seen"] is None for r in rows), "items": rows}

    def seen(self, notice: str | None) -> None:
        with self.db.write() as db:
            db.execute(
                "UPDATE notifications SET seen=? WHERE person_id=? AND seen IS NULL AND (id=? OR ?='')",
                (time.time(), access.current().id, notice or "", notice or ""),
            )

    def settings(self, person: str | None = None) -> dict:
        row = self.db.one("SELECT data FROM notice_settings WHERE person_id=?", person or access.current().id)
        if not row:
            return dict(START)
        kept = {**START, **json.loads(row["data"])}
        since = [
            k
            for k in KINDS
            if k
            not in kept.get(
                "kinds",
                [
                    x
                    for x in KINDS
                    if x
                    not in ("attacked", "soon", "refused", "request", "idea", "duty", "summary", "privacy", "message")
                ],
            )
        ]  # a kind that came later is on until someone turns it off
        return {**kept, "app": [*kept["app"], *since]}

    def save_settings(self, data: dict) -> None:
        pick = lambda name: [k for k in KINDS if k in (data.get(name) or [])]
        quiet = data.get("quiet") or None
        if quiet and not (
            isinstance(quiet, list)
            and len(quiet) == 2
            and all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(t)) for t in quiet)
        ):
            raise AppError("Enter the quiet hours as times, such as 18:00 and 08:00.")
        offset = data.get("offset")
        kept = {
            "email": pick("email"),
            "app": pick("app"),
            "kinds": list(KINDS),
            "zone": str(data.get("zone") or "")[:60],
            "offset": max(-840, min(840, int(offset or 0))),
            "quiet": quiet,
        }
        with self.db.write() as db:
            db.execute(
                "INSERT INTO notice_settings VALUES(?,?) ON CONFLICT(person_id) DO UPDATE SET data=excluded.data",
                (access.current().id, json.dumps(kept)),
            )

    # -- time ---------------------------------------------------------------------------
    @staticmethod
    def local(settings: dict, now: float) -> datetime.datetime:
        """The person's own time. Without time zone data on this computer, the last known offset is used."""
        there = datetime.datetime.fromtimestamp(now, datetime.UTC)
        try:
            return there.astimezone(ZoneInfo(settings["zone"])) if settings["zone"] else there
        except (KeyError, ValueError, OSError):
            return there.astimezone(datetime.timezone(datetime.timedelta(minutes=settings["offset"])))

    def quiet(self, settings: dict, now: float) -> bool:
        if not settings["quiet"]:
            return False
        clock, (start, end) = self.local(settings, now).strftime("%H:%M"), settings["quiet"]
        return start <= clock < end if start <= end else clock >= start or clock < end

    # -- jobs ---------------------------------------------------------------------------
    def due(self, now: float | None = None) -> int:
        """Once for each ticket and date, on the day before in the owner's own time zone."""
        now, told = now or time.time(), 0
        soon = datetime.datetime.fromtimestamp(now + 2 * 86400, datetime.UTC).date().isoformat()
        old = datetime.datetime.fromtimestamp(now - 2 * 86400, datetime.UTC).date().isoformat()
        for task in self.db.rows(
            "SELECT t.id,t.project_id,t.title,t.due,t.owner_id,p.team_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.owner_id IS NOT NULL AND t.stage<3 AND t.due BETWEEN ? AND ?",
            old,
            soon,
        ):
            today = self.local(self.settings(task["owner_id"]), now).date()
            if (datetime.date.fromisoformat(task["due"]) - today).days in (0, 1):
                with self.db.write() as db:
                    told += self.tell(
                        db,
                        task,
                        "due",
                        {task["owner_id"]},
                        f"Due {task['due']}",
                        once=f"due:{task['id']}:{task['due']}",
                    )
        return told

    def send(self, now: float | None = None) -> int:
        """One email for each person with everything new. Rights are checked now, not only when the message was written."""
        now, sent = now or time.time(), 0
        with self.db.write() as db:
            db.execute("DELETE FROM notifications WHERE created<?", (now - KEEP,))
        mail = self.mail_settings()
        for row in self.db.rows("SELECT DISTINCT person_id FROM notifications WHERE mailed=0"):
            person, settings = self.people.actor(row["person_id"]), self.settings(row["person_id"])
            if mail["host"] and person and self.quiet(settings, now):
                continue  # it goes out with the first run after the quiet hours
            waiting = self.db.rows(
                "SELECT id,team_id,kind,title,note,by_person,place FROM notifications WHERE person_id=? AND mailed=0 AND seen IS NULL ORDER BY created LIMIT 50",
                row["person_id"],
            )
            to = self.db.one("SELECT email FROM people WHERE id=? AND status='active'", row["person_id"])
            items = [n for n in waiting if person and n["kind"] in settings["email"] and self._still(person, n)]
            if mail["host"] and to and items:
                lines = [
                    f"{n['by_person'] + ' ' if n['by_person'] and n['kind'] not in ('due', 'ready') else ''}{KINDS[n['kind']]}: {n['title']}\n{self.url}/#{n['place']}"
                    for n in items
                ]
                self.email(
                    to["email"],
                    items[0]["title"] if len(items) == 1 else f"{len(items)} updates",
                    "\n\n".join(lines) + "\n\nChange what you receive in Settings, Notifications.",
                )
                sent += 1
            with self.db.write() as db:
                db.execute(
                    "UPDATE notifications SET mailed=1 WHERE person_id=? AND created<=?", (row["person_id"], now)
                )
        return sent

    # -- email --------------------------------------------------------------------------
    def mail_settings(self) -> dict:
        return {"host": "", "port": 587, "user": "", "sender": "", **json.loads(self.db.setting("mail", "{}"))}

    def save_mail(self, data: dict) -> None:
        old, host, sender = (
            self.mail_settings(),
            str(data.get("host") or "").strip().lower(),
            str(data.get("sender") or "").strip(),
        )
        port = int(data.get("port") or 587)
        if host and (
            not re.fullmatch(r"[a-z0-9.-]{1,253}", host)
            or port not in (25, 465, 587, 2525)
            or not re.fullmatch(r"[^@\s<>\"',;]+@[^@\s<>\"',;]+", sender)
        ):
            raise AppError("Enter the mail server, port 25, 465, 587 or 2525, and the address that sends.")
        ref = old.get("secret_ref")
        if data.get("password"):
            ref = self.vault.put({"password": str(data["password"])}, ref)
        self.db.set_setting(
            "mail",
            json.dumps(
                {
                    "host": host,
                    "port": port,
                    "user": str(data.get("user") or "").strip()[:200],
                    "sender": sender,
                    "secret_ref": ref,
                }
            ),
        )
        with self.db.write() as db:
            log(db, "mail.saved", host or "Email turned off", team=access.EVERYWHERE)

    def email(self, to: str, subject: str, text: str, calendar: str = "", reply_to: str = "") -> None:
        """With `calendar`, the text of an invitation, the mail program of the other person shows buttons to accept it."""
        mail, message = self.mail_settings(), EmailMessage()
        if not mail["host"]:
            raise AppError("Add a mail server first.")
        clean = lambda value: re.sub(r"[\r\n]+", " ", value)[:200]
        message["Subject"], message["From"], message["To"] = (
            clean("AstraForge: " + subject),
            clean(mail["sender"]),
            clean(to),
        )
        message["Auto-Submitted"] = "auto-generated"
        message.set_content(text)
        if reply_to:
            message["Reply-To"] = clean(reply_to)
        if calendar:
            message.add_alternative(
                calendar, subtype="calendar", params={"method": "CANCEL" if "METHOD:CANCEL" in calendar else "REQUEST"}
            )
        try:
            safe = ssl.create_default_context()
            client = (
                self.smtp.SMTP_SSL(mail["host"], mail["port"], timeout=20, context=safe)
                if mail["port"] == 465
                else self.smtp.SMTP(mail["host"], mail["port"], timeout=20)
            )
            with client:
                if mail["port"] != 465:
                    client.starttls(context=safe)  # a server without encryption is refused
                if mail["user"]:
                    client.login(mail["user"], self.vault.get(mail.get("secret_ref")).get("password", ""))
                client.send_message(message)
        except (smtplib.SMTPException, OSError) as exc:
            raise ServiceError(f"The mail server did not accept the message ({type(exc).__name__}).") from None

    # -- a team's channel ------------------------------------------------------------------
    def channel(self, project: str) -> dict | None:
        row = self.db.one(
            "SELECT c.id,c.kind,c.events,c.titles,p.team_id FROM projects p LEFT JOIN project_channels c ON c.project_id=p.id WHERE p.id=?",
            project,
        )
        access.reach(row and row["team_id"], "work.read", ("work",), "That project no longer exists.")
        return (
            {"kind": row["kind"], "events": json.loads(row["events"]), "titles": bool(row["titles"])}
            if row["id"]
            else None
        )

    def save_channel(self, project: str, data: dict) -> None:
        self.channel(project)
        kind, address = data.get("kind"), str(data.get("url") or "").strip()
        with self.db.write() as db:
            team = db.execute("SELECT team_id FROM projects WHERE id=?", (project,)).fetchone()["team_id"]
            old = db.execute("SELECT * FROM project_channels WHERE project_id=?", (project,)).fetchone()
            if not kind:
                db.execute("DELETE FROM project_channels WHERE project_id=?", (project,))
                log(db, "channel.removed", "Team channel", team=team, item=project)
        if not kind:
            self.vault.drop(old and old["secret_ref"])
            return
        if kind not in CHANNELS:
            raise AppError("Choose Slack or Microsoft Teams.")
        if not address and not (old and old["kind"] == kind):
            raise AppError("Paste the webhook address of the channel.")
        if address:
            parts = urlsplit(address)
            if (
                parts.scheme != "https"
                or not CHANNELS[kind].fullmatch(parts.hostname or "")
                or parts.username
                or parts.port not in (None, 443)
            ):
                raise AppError("That is not a webhook address of this service.")
        ref = self.vault.put({"url": address}, old["secret_ref"] if old else None) if address else old["secret_ref"]
        events = json.dumps([e for e in ("added", "moved", "commented") if e in (data.get("events") or [])])
        with self.db.write() as db:
            db.execute(
                """INSERT INTO project_channels(id,project_id,kind,secret_ref,events,titles) VALUES(?,?,?,?,?,?)
                          ON CONFLICT(project_id) DO UPDATE SET kind=excluded.kind,secret_ref=excluded.secret_ref,events=excluded.events,titles=excluded.titles""",
                (new_id(), project, kind, ref, events, int(bool(data.get("titles")))),
            )
            log(db, "channel.saved", {"slack": "Slack", "teams": "Microsoft Teams"}[kind], team=team, item=project)

    def _post(self, channel: str, number: int, title: str, text: str, place: str) -> dict:
        """Titles leave only when the team chose that, because a channel can hold people who may not see the project."""
        row = self.db.one(
            "SELECT c.*,p.name,p.code FROM project_channels c JOIN projects p ON p.id=c.project_id WHERE c.id=?",
            channel,
        )
        if not row:
            return {}
        plain = lambda value: re.sub(r"[<>&*_`\[\]@]", " ", value)[:200]
        line = f"{row['code']}-{number} {plain(title) if row['titles'] else ''}".strip() + f": {plain(text)}"
        body = (
            {"text": f"{line}\n{self.url}/#{place}"}
            if row["kind"] == "slack"
            else {
                "type": "message",
                "attachments": [
                    {
                        "contentType": "application/vnd.microsoft.card.adaptive",
                        "content": {
                            "type": "AdaptiveCard",
                            "version": "1.4",
                            "body": [{"type": "TextBlock", "text": line, "wrap": True}],
                            "actions": [{"type": "Action.OpenUrl", "title": "Open", "url": f"{self.url}/#{place}"}]
                            if self.url
                            else [],
                        },
                    }
                ],
            }
        )
        with net.open_url(
            self.vault.get(row["secret_ref"])["url"],
            method="POST",
            headers={"Content-Type": "application/json"},
            body=json.dumps(body).encode(),
        ) as reply:
            net.read_limited(reply)
        return {}


def search(app, text: str) -> list[dict]:
    """Looks only through records that the person may open."""
    words, person, found = str(text or "").lower().split()[:6], access.current(), []
    if not words or len(" ".join(words)) < 2:
        return []

    def like(*columns: str) -> tuple[str, list[str]]:
        each = " AND ".join("(" + " OR ".join(f"lower({c}) LIKE ? ESCAPE '\\'" for c in columns) + ")" for _ in words)
        return each, ["%" + re.sub(r"([\\%_])", r"\\\1", w) + "%" for w in words for _ in columns]

    def look(permission: str, team: str, columns: tuple[str, ...], query: str, shape) -> None:
        if person.can(permission):
            allowed, teams = access.only(permission, team)
            match, values = like(*columns)
            found.extend(shape(r) for r in app.db.rows(query.format(where=f"{allowed} AND {match}"), *teams, *values))

    ticket = "orchestrator/{project_id}/ticket/{id}"
    look(
        "work.read",
        "p.team_id",
        ("t.title", "t.description", "p.code || '-' || t.number", "p.name"),
        "SELECT t.id,t.project_id,t.title,t.number,p.name,p.code,p.team_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE {where} ORDER BY t.updated DESC LIMIT 12",
        lambda r: {
            "title": f"{r['code']}-{r['number']} {r['title']}",
            "kind": r["name"],
            "place": ticket.format(**r),
            "team": r["team_id"],
            "icon": "list-checks",
        },
    )
    look(
        "work.read",
        "p.team_id",
        ("c.text",),
        "SELECT t.id,t.project_id,t.title,t.number,p.code,p.team_id,c.author FROM comments c JOIN tasks t ON t.id=c.task_id JOIN projects p ON p.id=t.project_id WHERE {where} ORDER BY c.created DESC LIMIT 6",
        lambda r: {
            "title": f"{r['code']}-{r['number']} {r['title']}",
            "kind": f"Comment by {r['author']}",
            "place": ticket.format(**r),
            "team": r["team_id"],
            "icon": "message-square",
        },
    )
    look(
        "application.read",
        "team_id",
        ("name", "description"),
        "SELECT id,name,team_id FROM applications WHERE {where} ORDER BY lower(name) LIMIT 6",
        lambda r: {
            "title": r["name"],
            "kind": "Application",
            "place": "applications",
            "team": r["team_id"],
            "icon": "layers",
        },
    )
    look(
        "scan.read",
        "s.team_id",
        ("f.title", "f.path", "s.repo"),
        "SELECT f.title,f.path,s.repo,s.team_id,s.id FROM findings f JOIN scans s ON s.id=f.scan_id WHERE {where} AND s.created=(SELECT max(x.created) FROM scans x WHERE x.team_id=s.team_id AND x.repo=s.repo AND x.branch=s.branch) ORDER BY f.severity DESC LIMIT 6",
        lambda r: {
            "title": r["title"],
            "kind": f"{r['repo']} {r['path']}",
            "place": f"cops/findings/{r['id']}",
            "team": r["team_id"],
            "icon": "shield-alert",
        },
    )
    if person.can("model.use"):  # what belongs to this person alone
        found += [
            {
                "title": c["title"],
                "kind": c["found"] or "Chat",
                "place": f"chat/{c['id']}",
                "team": "",
                "icon": "message-square",
            }
            for c in app.chat.list(text)[:6]
        ]
    found += [
        {"title": f["name"], "kind": "My files", "place": f"files/{f['id']}", "team": "", "icon": "folder"}
        for f in app.files.list(text)[:6]
    ]
    return list({(f["place"], f["title"], f["kind"]): f for f in found}.values())
