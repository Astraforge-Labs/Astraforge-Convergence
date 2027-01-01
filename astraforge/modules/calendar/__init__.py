# SPDX-License-Identifier: AGPL-3.0-only
"""The calendar: own events with those of Outlook, Google and others, sprints, deadlines, freezes, releases, who is away, reminders and invitations."""

from __future__ import annotations

import datetime

from ...abilities import Ability
from ...ask import Item, Look
from ...day import clock
from ...errors import AppError, Missing
from ...focus import Page as Shown
from ...places import KINDS
from ...routing import Routes
from ...rowrules import PERSON, TEAM, rule
from .. import Change, Module, Page
from .service import Calendar

routes = Routes()
TABLES = Change(
    """
CREATE TABLE calendar_links(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL, name TEXT NOT NULL, secret_ref TEXT NOT NULL, zone_offset INTEGER NOT NULL DEFAULT 0, checked REAL, error TEXT NOT NULL DEFAULT '', events INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE TABLE calendar_away(id TEXT PRIMARY KEY, team_id TEXT NOT NULL, person_id TEXT NOT NULL, name TEXT NOT NULL, starts TEXT NOT NULL, ends TEXT NOT NULL);
CREATE INDEX calendar_away_by_team ON calendar_away(team_id, starts);
CREATE TABLE calendar_releases(release_id TEXT PRIMARY KEY REFERENCES releases(id) ON DELETE CASCADE, team_id TEXT NOT NULL, at REAL NOT NULL);
""",
    rule("calendar_links", PERSON) + rule("calendar_away", TEAM) + rule("calendar_releases", TEAM),
)


def look(app, q: dict):
    when = clock(q)
    try:
        days = max(1, min(90, int(q.get("days") or 14)))
    except (TypeError, ValueError):
        raise AppError("Days is a number.") from None
    first = datetime.date.fromisoformat(when.today)
    found = [
        i
        for i in app.part("calendar").page(
            {"from": when.today, "until": (first + datetime.timedelta(days=days)).isoformat(), "offset": when.offset}
        )["items"]
        if i["kind"] != "event"
    ]  # own events have their own look
    out = []
    for i in found[:40]:
        part = i["place"].split("/")
        kind, record = (
            ("ticket", part[-1])
            if i["kind"] == "deadline"
            else ("release", part[-1])
            if i["kind"] == "release"
            else ("project", part[1])
            if i["kind"] == "sprint"
            else ("", "")
        )
        out.append(
            Item(
                f"{i['from']}{' to ' + i['to'] if i['to'] != i['from'] else ''}{' ' + i['at'] if i['at'] else ''} | {i['title']} | {i['note'] or i['kind']}",
                *((kind, record) if kind in KINDS else ()),
            )
        )
    return out, len(found)


def invite(d, q: dict) -> None:
    title = " ".join(str(q.get("title") or "").split())[:200]
    try:
        starts, ends = (
            datetime.datetime.fromisoformat(str(q[k])).replace(tzinfo=datetime.UTC).timestamp() - d.offset * 60
            for k in ("starts", "ends")
        )
    except (KeyError, ValueError):
        raise AppError("A meeting needs starts and ends, like 2027-01-19T14:00.") from None
    to = [str(a) for a in q.get("to") or []] if isinstance(q.get("to"), list) else []
    if not title or not to:
        raise AppError("A meeting needs a title, and the email addresses in to. Ask the person for them.")
    d.add(
        f"Invite to: {title}",
        "POST",
        "/api/calendar/invite",
        {
            "title": title,
            "starts": starts,
            "ends": ends,
            "to": to,
            "place": str(q.get("place") or "")[:300],
            "text": str(q.get("text") or "")[:2000],
        },
        fields=[
            ["When", None, f"{q['starts']} to {q['ends']}".replace("T", " ")],
            ["To", None, ", ".join(to)[:600]],
            *([["Where", None, str(q["place"])[:300]]] if q.get("place") else []),
            *([["Text", None, str(q["text"])[:600]]] if q.get("text") else []),
        ],
    )
    d.title, d.label = f"Invite {len(to)} {'person' if len(to) == 1 else 'people'} to {title}", "Send the invitation"


def away(d, q: dict) -> None:
    first, last = str(q.get("starts") or ""), str(q.get("ends") or q.get("starts") or "")
    if not first:
        raise Missing("The days are missing.", "From when until when are you away?")
    d.add(
        "Away",
        "POST",
        "/api/calendar/away",
        {"starts": first, "ends": last},
        fields=[["From", None, first], ["Until", None, last]],
        back=["DELETE", "/api/calendar/away/$id", {}],
    )
    d.title = d.label = "Say that you are away"


def start(app) -> Calendar:
    found = Calendar(app)
    app.day.private.append("calendar_links")
    app.views.around.append(found.missing)
    app.looks["calendar"] = Look(
        "Calendar of the work",
        "work.read",
        "days (from today on, 14 without a number). Sprints, deadlines, freezes, releases, who is away. Own meetings: my_calendar",
        look,
    )
    app.plans.abilities["calendar.invite"] = Ability(
        "Invite people to a meeting",
        "app.use",
        "title, starts and ends (2027-01-19T14:00 in the time of the person), to (email addresses that the person gave), place, text. It also stands in the own calendar",
        invite,
        "Delete the event to take the invitation back. The people get a message then.",
        "This sends mail to other people.",
    )
    app.plans.abilities["away.add"] = Ability(
        "Say when the person is away",
        "work.edit",
        "starts, ends (the first and the last day, 2027-01-19)",
        away,
        asks="Your team sees it in the calendar.",
        says="away holiday vacation leave off sick absent out travel",
    )
    app.focus.pages["calendar"] = Shown("Calendar", "app.use", "calendar", {})
    app.steps.append(
        lambda step, has: step(
            "app.use",
            "calendar",
            "Bring in your calendar",
            "Outlook, Google or any calendar with an address. Only you see its events.",
            "calendar",
            bool(found.links()),
        )
    )
    return found


@routes("GET", "/api/calendar", "app.use")
def page(app, q):
    return app.part("calendar").page(q)


@routes("POST", "/api/calendar/links", "app.use")
def add_link(app, q):
    return app.part("calendar").add_link(q)


@routes("DELETE", "/api/calendar/links/<id>", "app.use")
def remove_link(app, q, id):
    app.part("calendar").remove_link(id)
    return {}


@routes("POST", "/api/calendar/away", "work.edit")
def add_away(app, q):
    return app.part("calendar").add_away(q)


@routes("DELETE", "/api/calendar/away/<id>", "app.use")
def remove_away(app, q, id):
    app.part("calendar").remove_away(id)
    return {}


@routes("PUT", "/api/calendar/releases/<id>", "pipeline.read")
def plan_release(app, q, id):
    return app.part("calendar").plan_release(id, q)


@routes("POST", "/api/calendar/invite", "app.use")
def send_invite(app, q):
    return app.part("calendar").invite(q)


@routes("POST", "/api/calendar/events/<id>/tell", "app.use")
def tell(app, q, id):
    return app.part("calendar").tell(id, str(q.get("what") or ""))


@routes("GET", "/api/calendar/events/<id>/file", "app.use")
def event_file(app, q, id):
    return app.part("calendar").file(id)


module = Module(
    id="calendar",
    name="Calendar",
    about="Own events with those of Outlook and Google, sprints, deadlines, freezes, releases, who is away, reminders and invitations.",
    start=start,
    routes=routes,
    changes=(TABLES,),
    moves=("calendar_away", "calendar_releases"),
    events={
        "calendar.away": "Changed when someone is away",
        "calendar.release": "Planned a time for a release",
        "calendar.invited": "Sent an invitation",
    },
    page=Page("Calendar", "calendar", "app.use", after="home", group="orchestrator", style="page.css"),
)
