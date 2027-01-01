# SPDX-License-Identifier: AGPL-3.0-only
"""Reads and writes calendar files (iCalendar, RFC 5545), as Outlook, Google and others share them.

It understands events, all-day events, time zones and the usual ways to repeat. What it does not understand is counted and
said, and never guessed.
"""

from __future__ import annotations

import calendar
import datetime
import re
from collections.abc import Iterator
from typing import NamedTuple

from ...errors import AppError

UTC, DAY = datetime.UTC, datetime.timedelta(days=1)
DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
MOST = 5000


class Event(NamedTuple):
    id: str
    title: str
    starts: float
    ends: float
    all_day: bool
    place: str
    people: list


def _lines(text: str) -> Iterator[tuple[str, dict, str]]:
    """Name, parameters and value of each line. Long lines are folded in the file."""
    for line in re.sub(r"\r?\n[ \t]", "", text).splitlines():
        found = re.match(
            r'([A-Za-z0-9-]+)((?:;[A-Za-z0-9-]+=(?:"[^"]*"|[^";:,]*)(?:,(?:"[^"]*"|[^";:,]*))*)*):(.*)$', line, re.S
        )
        if found:
            yield (
                found[1].upper(),
                {k.upper(): v.strip('"') for k, v in re.findall(r';([A-Za-z0-9-]+)=("[^"]*"|[^;:]*)', found[2])},
                found[3],
            )


def _plain(text: str) -> str:
    return " ".join(re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], text).split())


def _blocks(text: str) -> tuple[list[list], dict[str, list]]:
    """The events and the time zones of the file, each as its lines."""
    events, zones, stack, now, part = [], {}, [], None, None
    for name, given, value in _lines(text):
        if name == "BEGIN":
            stack.append(value.upper())
            if stack[-1] == "VEVENT":
                now = []
            elif stack[-1] == "VTIMEZONE":
                now = {"id": "", "rules": []}
            elif stack[-1] in ("STANDARD", "DAYLIGHT") and isinstance(now, dict):
                part = {}
        elif name == "END":
            ended = stack.pop() if stack else ""
            if ended == "VEVENT" and isinstance(now, list):
                events.append(now)
                now = None
                if len(events) > MOST:
                    raise AppError(f"This calendar has more than {MOST} events. Share a smaller part of it.")
            elif ended == "VTIMEZONE" and isinstance(now, dict):
                zones[now["id"]] = now["rules"]
                now = None
            elif ended in ("STANDARD", "DAYLIGHT") and part is not None and isinstance(now, dict):
                now["rules"].append(part)
                part = None
        elif stack and stack[-1] == "VEVENT" and isinstance(now, list):
            now.append((name, given, value))
        elif stack and stack[-1] == "VTIMEZONE" and name == "TZID" and isinstance(now, dict):
            now["id"] = value
        elif part is not None:
            part[name] = value
    return events, zones


def _offset(rules: list[dict], local: datetime.datetime) -> datetime.timedelta:
    """How far a local time is from UTC, from the rules in the file itself."""
    best = None
    for rule in rules:
        shift = re.fullmatch(r"([+-])(\d\d)(\d\d)(\d\d)?", rule.get("TZOFFSETTO", ""))
        begin = re.match(r"(\d{8}T\d{6})", rule.get("DTSTART", ""))
        if not shift or not begin:
            continue
        starts = datetime.datetime.strptime(begin[1], "%Y%m%dT%H%M%S")
        value = datetime.timedelta(hours=int(shift[2]), minutes=int(shift[3])) * (1 if shift[1] == "+" else -1)
        since = starts
        if "FREQ=YEARLY" in rule.get("RRULE", ""):
            month = int((re.search(r"BYMONTH=(\d+)", rule["RRULE"]) or [0, starts.month])[1])
            day = re.search(r"BYDAY=(-?\d)([A-Z]{2})", rule["RRULE"])
            for year in (local.year, local.year - 1):
                on = (
                    _nth(year, month, int(day[1]), DAYS[day[2]])
                    if day and day[2] in DAYS
                    else datetime.date(year, month, min(starts.day, 28))
                )
                since = datetime.datetime.combine(on, starts.time()) if on else starts
                if since <= local:
                    break
        if since <= local and (best is None or since > best[0]):
            best = (since, value)
    if best:
        return best[1]
    first = next((r for r in rules if re.fullmatch(r"[+-]\d{4}", r.get("TZOFFSETTO", ""))), None)
    return (
        datetime.timedelta(hours=int(first["TZOFFSETTO"][1:3]), minutes=int(first["TZOFFSETTO"][3:5]))
        * (1 if first["TZOFFSETTO"][0] == "+" else -1)
        if first
        else datetime.timedelta(0)
    )


def _nth(year: int, month: int, n: int, weekday: int) -> datetime.date | None:
    days = [
        d
        for d in range(1, calendar.monthrange(year, month)[1] + 1)
        if datetime.date(year, month, d).weekday() == weekday
    ]
    return datetime.date(year, month, days[n - 1 if n > 0 else n]) if n and abs(n) <= len(days) else None


class Time(NamedTuple):
    local: datetime.datetime
    zone: str  # "" is UTC, "?" floats with the reader, otherwise a name
    day: bool


def _time(given: dict, value: str) -> Time | None:
    if re.fullmatch(r"\d{8}", value):
        return Time(datetime.datetime.strptime(value, "%Y%m%d"), "?", True)
    found = re.fullmatch(r"(\d{8}T\d{6})(Z?)", value)
    return (
        Time(datetime.datetime.strptime(found[1], "%Y%m%dT%H%M%S"), "" if found[2] else given.get("TZID", "?"), False)
        if found
        else None
    )


def read(text: str, first: float, last: float, offset: int = 0) -> tuple[list[Event], int]:
    """The events between two moments, and how many could not be read. `offset` in minutes is for times without a zone."""
    if "BEGIN:VCALENDAR" not in text[:2000].upper():
        raise AppError("This is not a calendar. Copy the address that ends with .ics.")
    blocks, zones = _blocks(text)
    strange, out, moved = 0, [], {}

    def utc(t: Time) -> float:
        if t.zone == "":
            shift = datetime.timedelta(0)
        elif t.zone in zones:
            shift = _offset(zones[t.zone], t.local)
        elif t.zone == "?":
            shift = datetime.timedelta(minutes=offset)
        else:
            try:
                from zoneinfo import ZoneInfo

                shift = t.local.replace(tzinfo=ZoneInfo(t.zone)).utcoffset() or datetime.timedelta(0)
            except Exception:
                raise ValueError(t.zone) from None
        return (t.local - shift).replace(tzinfo=UTC).timestamp()

    prepared = []
    for lines in blocks:
        got: dict[str, tuple] = {}
        many: dict[str, list] = {}
        for name, given, value in lines:
            got.setdefault(name, (given, value))
            many.setdefault(name, []).append((given, value))
        start = _time(*got["DTSTART"]) if "DTSTART" in got else None
        if not start:
            strange += 1
            continue
        if got.get("STATUS", ({}, ""))[1].upper() == "CANCELLED":
            if "RECURRENCE-ID" in got:
                moved[(got.get("UID", ({}, ""))[1], got["RECURRENCE-ID"][1].rstrip("Z"))] = None
            continue
        prepared.append((got, many, start))
        if "RECURRENCE-ID" in got:
            moved[(got.get("UID", ({}, ""))[1], got["RECURRENCE-ID"][1].rstrip("Z"))] = True
    for got, many, start in prepared:
        try:
            end = _time(*got["DTEND"]) if "DTEND" in got else None
            length = (
                end.local - start.local
                if end and end.zone == start.zone
                else datetime.timedelta(seconds=utc(end) - utc(start))
                if end
                else _length(got.get("DURATION", ({}, ""))[1]) or (DAY if start.day else datetime.timedelta(0))
            )
            uid, title = (
                got.get("UID", ({}, ""))[1] or f"{got['DTSTART'][1]}{got.get('SUMMARY', ({}, ''))[1]}",
                _plain(got.get("SUMMARY", ({}, ""))[1])[:200] or "Event",
            )
            people = [_plain(g.get("CN") or re.sub(r"(?i)^mailto:", "", v))[:100] for g, v in many.get("ATTENDEE", [])][
                :50
            ]
            left_out = {v.strip().rstrip("Z") for _, values in many.get("EXDATE", []) for v in values.split(",")}
            for at in _repeat(start, got.get("RRULE", ({}, ""))[1], first, last, utc):
                stamp = at.local.strftime("%Y%m%d" if at.day else "%Y%m%dT%H%M%S")
                if stamp in left_out or "RECURRENCE-ID" not in got and (uid, stamp) in moved:
                    continue
                begin = utc(at)
                if begin <= last and begin + length.total_seconds() >= first:
                    out.append(
                        Event(
                            f"{uid}:{stamp}"[:300],
                            title,
                            begin,
                            begin + max(0.0, length.total_seconds() - (1 if at.day else 0)),
                            at.day,
                            _plain(got.get("LOCATION", ({}, ""))[1])[:300],
                            people,
                        )
                    )
        except (ValueError, OverflowError, KeyError, IndexError, TypeError):
            strange += 1
    return sorted(out, key=lambda e: e.starts)[:MOST], strange


def _length(text: str) -> datetime.timedelta | None:
    found = re.fullmatch(r"\+?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", text)
    return (
        datetime.timedelta(
            **{k: int(v or 0) for k, v in zip(("weeks", "days", "hours", "minutes", "seconds"), found.groups())}
        )
        if found and text not in ("", "P")
        else None
    )


def _repeat(start: Time, rule: str, first: float, last: float, utc) -> Iterator[Time]:
    if not rule:
        yield start
        return
    parts = dict(p.upper().split("=", 1) for p in rule.split(";") if "=" in p)
    every, freq = max(1, int(parts.get("INTERVAL", 1))), parts.get("FREQ")
    if freq not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY") or set(parts) - {
        "FREQ",
        "INTERVAL",
        "COUNT",
        "UNTIL",
        "BYDAY",
        "BYMONTHDAY",
        "BYMONTH",
        "WKST",
        "BYSETPOS",
    }:
        raise ValueError(rule)
    until, count = _time({}, parts["UNTIL"]) if "UNTIL" in parts else None, int(parts.get("COUNT", 0))
    named = [re.fullmatch(r"([+-]?\d{0,2})([A-Z]{2})", d) for d in parts.get("BYDAY", "").split(",") if d]
    if any(not d or d[2] not in DAYS for d in named):
        raise ValueError(rule)
    base, seen = start.local.date(), 0
    for n in range(4000):
        if freq == "DAILY":
            days = [base + DAY * n * every]
            if named:
                days = [d for d in days if d.weekday() in {DAYS[x[2]] for x in named}]
        elif freq == "WEEKLY":
            monday = base - DAY * base.weekday() + DAY * 7 * n * every
            days = [monday + DAY * d for d in sorted({DAYS[x[2]] for x in named} or {base.weekday()})]
        else:
            step = n * every * (12 if freq == "YEARLY" else 1)
            year, month = base.year + (base.month - 1 + step) // 12, (base.month - 1 + step) % 12 + 1
            if freq == "YEARLY" and "BYMONTH" in parts:
                month = int(parts["BYMONTH"])
            size = calendar.monthrange(year, month)[1]
            if named:
                days = sorted(
                    {
                        d
                        for x in named
                        for d in (
                            [_nth(year, month, int(x[1]), DAYS[x[2]])]
                            if x[1]
                            else [
                                datetime.date(year, month, k)
                                for k in range(1, size + 1)
                                if datetime.date(year, month, k).weekday() == DAYS[x[2]]
                            ]
                        )
                        if d
                    }
                )
                if "BYSETPOS" in parts and days:
                    at = int(parts["BYSETPOS"])
                    days = [days[at - 1 if at > 0 else at]] if abs(at) <= len(days) else []
            else:
                wanted = [int(k) for k in parts.get("BYMONTHDAY", str(base.day)).split(",")]
                days = sorted(
                    datetime.date(year, month, k if k > 0 else size + 1 + k)
                    for k in wanted
                    if 0 < (k if k > 0 else size + 1 + k) <= size
                )
        for day in days:
            if day < base:
                continue
            at = start._replace(local=datetime.datetime.combine(day, start.local.time()))
            if until and (at.local > until.local if until.zone == start.zone or until.day else utc(at) > utc(until)):
                return
            seen += 1
            if count and seen > count:
                return
            moment = utc(at)
            if moment > last:
                return
            if moment >= first - 40 * 86400:
                yield at


def _fold(line: str) -> str:
    """At most 75 bytes for each line of the file."""
    out, data = [], line.encode()
    while len(data) > 73:
        cut = 73
        while data[cut] & 0xC0 == 0x80:
            cut -= 1
        out.append(data[:cut].decode())
        data = data[cut:]
    return "\r\n ".join([*out, data.decode()])


def _text(value: str) -> str:
    return re.sub(r"([\\;,])", r"\\\1", " ".join(value.split()))


def write(
    uid: str,
    title: str,
    starts: float,
    ends: float,
    *,
    place: str = "",
    text: str = "",
    sender: str = "",
    to: list[str] | None = None,
    stamp: float = 0,
    sequence: int = 0,
    cancelled: bool = False,
) -> str:
    """An invitation that Outlook, Google and others can open. The same `uid` never becomes a second event, and a higher `sequence` replaces what was sent before."""
    at = lambda t: datetime.datetime.fromtimestamp(t, UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Astraforge Labs//AstraForge//EN",
        "METHOD:CANCEL" if cancelled else "METHOD:REQUEST" if sender else "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{uid}@astraforge",
        f"DTSTAMP:{at(stamp or starts)}",
        f"DTSTART:{at(starts)}",
        f"DTEND:{at(ends)}",
        "SUMMARY:" + _text(title),
        *(["LOCATION:" + _text(place)] if place else []),
        *(["DESCRIPTION:" + _text(text)] if text else []),
        *([f"ORGANIZER:mailto:{sender}"] if sender else []),
        *(f"ATTENDEE;ROLE=REQ-PARTICIPANT;RSVP=TRUE:mailto:{a}" for a in to or []),
        f"SEQUENCE:{sequence}",
        *(["STATUS:CANCELLED"] if cancelled else []),
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(_fold(x) for x in lines) + "\r\n"
