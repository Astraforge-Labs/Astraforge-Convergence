# SPDX-License-Identifier: AGPL-3.0-only
"""Which mail needs someone. Only fixed rules on who wrote to whom, when, and the subject, so it works without an AI model and each answer has a reason."""

from __future__ import annotations

import re

MACHINE = re.compile(
    r"(?i)^(no-?reply|do-?not-?reply|donotreply|noreply|notifications?|newsletter|news|mailer-daemon|postmaster|bounce|alerts?|updates?|info|marketing|automated)[@+._-]"
)
MEETING = re.compile(
    r"(?i)^(accepted|declined|tentative|canceled|cancelled|automatic reply|out of office|undeliverable|delivery status|read)\b\s*:"
)
DATE = re.compile(
    r"(?i)\b(today|tomorrow|tonight|asap|urgent|immediately|eod|cob|deadline|due|overdue|last chance|final reminder|reminder|(?:by|until|before) (?:\d{1,2}|mon|tue|wed|thu|fri|sat|sun|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|noon|tomorrow|tonight|end)\w*)"
)
ASKS = re.compile(
    r"(?i)\?|\b(approval|approve|please|could you|can you|need(?:ed|s)? your|your (?:input|feedback|answer|decision|review)|action required|sign(?:ature)?\b|to sign|confirm|review|rsvp|question|request|waiting for you)"
)
TICKET = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{1,7}\b")
DAY, ENOUGH = 86400, 4


def reasons(
    m: dict, now: float, me: set[str], names: dict[str, str] | None = None, codes: set[str] = frozenset()
) -> tuple[int, list[str]]:
    """Points and the words for them. `names` are applications and releases that this person may see, `codes` those of their projects."""
    subject, points, why = m["title"], 0, []

    def add(n: int, text: str) -> None:
        nonlocal points
        points += n
        if n > 0:
            why.append(text)

    if m.get("bulk") or MACHINE.match(m["address"]) or MEETING.match(subject):
        points -= 6
    if m.get("answered"):
        return -9, []
    if m.get("flagged"):
        add(5, "You marked it")
    if m.get("direct"):  # a message in a chat, which someone wrote to this person or named them in
        add(4, "Written to you")
    elif me and m.get("to") is not None:
        to, copy = {a.lower() for a in m["to"]}, {a.lower() for a in m.get("cc") or ()}
        if to & me:
            add(2 if len(to) == 1 and not copy else 1, "Only to you" if len(to) == 1 and not copy else "To you")
        else:
            points -= 2
    if m.get("important"):
        add(2, "Marked as important")
    if m.get("other"):
        points -= 2
    if DATE.search(subject):
        add(2, "Has a date")
    if ASKS.search(subject):
        add(2, "Asks for something")
    keys = [k for k in TICKET.findall(subject) if k.split("-")[0] in codes]
    if keys:
        add(2, "Names " + ", ".join(keys[:3]))
    low = subject.lower()
    if found := [
        real
        for name, real in (names or {}).items()
        if len(name) > 3 and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", low)
    ]:
        add(1, "Names " + ", ".join(found[:3]))
    if m.get("unread"):
        points += 1
    if now - m["time"] > 14 * DAY:
        points -= 2
    elif why and now - m["time"] > 2 * DAY:
        why.append(f"Waits for {int((now - m['time']) // DAY)} days")
    return points, why


def needs(points: int) -> bool:
    return points >= ENOUGH
