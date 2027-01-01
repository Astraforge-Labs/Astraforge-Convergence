# SPDX-License-Identifier: AGPL-3.0-only
"""Reads the person's own message as a list of orders, without a model.

The model understands the person, and `rules.py` decides what runs at once. This reading is the second opinion for the few cases in
which the model may have been misled: when text of other people is in front of it, when it is a small one, and before several items
are deleted. Then a change of something that exists starts without a further yes only when

1. every part of the message is understood, as an order or as a courtesy, and
2. each effect of the change belongs to one of these orders: the same item, the same field and the same value.

Everything else is shown first and waits for a yes. So a sentence that this file cannot read costs one click and never does
harm, and there is no list of dangerous words that could be incomplete.

A pattern of `ORDERS` says what an order looks like. Its groups mean:

    op, op2   the words that make it an order. They must be typed. A pasted text can name an item or a value, never an order
    target    the items: names, keys such as PAY-12, or "it" for what the sentence before has named
    value     what the field becomes
"""

from __future__ import annotations

import datetime
import re
from collections.abc import Iterator
from typing import NamedTuple

from .. import access, board

LONGEST, PARTS, WAYS = 600, 16, 60  # a longer or more tangled message is no short order, and waits for a yes

COURTESY = r"please|ok(?:ay)?|hey|hi|hello|yes|yeah|yep|sure|thanks(?: a lot)?|thank you(?: very much)?|now|just|great|good|cheers"
OPENING = (
    rf"(?:{COURTESY}|and|then|also|so|(?:can|could|would|will) you|i (?:want|need) you to|i(?:'d| would) like you to"
    r"|i (?:want|need) to|go ahead and|let['’]?s)"
)
ASKED = re.compile(
    r"\b(?:can|could|would|will) you\b", re.I
)  # "Can you delete it?" is an order, "Delete it?" is a question
LEAD = re.compile(rf"\s*(?:{OPENING}\b[\s,.!]*)*", re.I)
TAIL = re.compile(rf"(?:[\s,]+(?:{COURTESY}|for me|asap|right away|at once))+\s*$", re.I)
POLITE = re.compile(rf"\s*(?:(?:{COURTESY})\b[\s,.!]*)+", re.I)
BOUNDARY = re.compile(r"\s*[;\n]+\s*|[.!?]+(?=\s|$)\s*|\s*,\s*(?:(?:and|then)\s+)?|\s+(?:and then|and|then|&)\s+", re.I)
KINDS = ("ticket", "todo", "event", "project", "sprint", "made", "memory")

LIST = r"(?:\s+(?:from|on|in) (?:my|the) (?:own )?(?:list|to-?dos?|to-?do list|calendar|board|documents))?"
GONE = r"(?:any ?more|any longer)"
STATE = r"(?P<value>done|finished|completed?|closed|in progress|in review|urgent|(?:low|normal|medium|high) priority)"
ORDERS = (
    (
        "delete",
        rf"(?P<op>delete|remove|erase|trash|drop|bin|cancel|scrap|forget|get rid of|throw away) (?P<target>.+?){LIST}",
    ),
    ("delete", rf"(?P<target>.+?) (?P<op>can go|can be deleted|is not needed {GONE})"),
    ("name", rf"i (?P<op>don['’]?t need|do not need|no longer need) (?P<target>.+?)(?: {GONE})?"),
    ("done", rf"(?P<op>tick off|check off|tick|complete|finish|close|resolve) (?P<target>.+?){LIST}"),
    ("done", r"i(?:['’]m| am)? (?P<op>done with|finished with|finished|completed) (?P<target>.+?)"),
    ("watch", r"(?P<op>watch|follow|unwatch|stop watching|stop following) (?P<target>.+?)"),
    ("reopen", r"(?P<op>reopen|open again) (?P<target>.+?)"),
    ("start", r"(?:i )?(?P<op>started|start|started work on|start work on) (?P<target>.+?)"),
    ("owner", r"(?P<op>assign|reassign|give|hand) (?P<target>.+?) to (?P<value>.+?)"),
    ("owner", r"(?P<op>make) (?P<value>.+?) (?P<op2>the owner of) (?P<target>.+?)"),
    ("owner", r"i(?:['’]ll| will) (?P<op>take) (?P<target>.+?)"),
    (
        "comment",
        r"(?P<op>comment on|write a comment on|add a comment to) (?P<target>.+?)(?:\s*:\s*| that | saying )(?P<value>.+)",
    ),
    ("wait", r"(?:(?:make|let) )?(?P<target>.+?) (?P<op>waits? for|is blocked by|depends on) (?P<value>.+?)"),
    ("free", r"(?P<target>.+?) (?P<op>no longer waits for|does not wait for) (?P<value>.+?)"),
    ("due", r"(?P<op>add a due date to) (?P<target>.+?)"),
    (
        "due",
        r"(?P<op>set the due date of|change the due date of|move the due date of) (?P<target>.+?) to (?P<value>.+?)",
    ),
    ("due", r"(?P<op>make|set|change|move) (?P<target>.+?) (?P<op2>due)(?: (?:to|on|by))? (?P<value>.+?)"),
    ("due", r"(?P<target>.+?) (?P<op>is due)(?: (?:on|by))? (?P<value>.+?)"),
    (
        "field",
        r"(?P<op>change|set|update) the (?P<field>title|name|owner|priority|points|type|goal|place|description) of (?P<target>.+?) to (?P<value>.+)",
    ),
    (
        "field",
        r"(?P<op>change|set|update) (?P<target>.+?)(?:['’]s)? (?P<field>title|name|owner|priority|points|type|goal|place|description) (?:to|as) (?P<value>.+)",
    ),
    ("title", r"(?P<op>rename) (?P<target>.+?) (?:to|as|into) (?P<value>.+)"),
    (
        "set",
        r"(?P<op>set|make|mark|put|move|plan|schedule|reschedule|change|edit|update|shift|postpone|push|add|estimate) (?P<target>.+?) (?:back )?(?:to|into|in|as|at|on|by) (?P<value>.+)",
    ),
    ("set", r"(?P<op>set|make|mark|put) (?P<target>.+?) (?P<value>\S+(?: (?:progress|review|priority|points))?)"),
    ("is", rf"(?P<target>.+?) (?P<op>is|are) {STATE}"),
    (
        "write",
        r"(?P<op>change|replace|edit|rewrite|update|shorten|extend|correct|fix|improve|translate|finish|add|remove|delete|put|insert|write)\b(?P<target>.*)",
    ),
)
HEDGE = re.compile(r"\b(?:if|when|once|after|unless|until|before|maybe|perhaps|whether|should|might)\b", re.I)
CREATE = re.compile(
    r"(?P<op>create|add|make|open|log|raise|set up|plan|put|book|schedule|register|start|begin|prepare|build) (?:me |us )?(?:a|an|another|one|two|three|four|five|six|seven|eight|nine|ten|\d+|some|the)\b"
    r".*?\b(?:tickets?|tasks?|bugs?|stor(?:y|ies)|epics?|projects?|sprints?|events?|meetings?|calls?|appointments?|reminders?|to-?dos?|applications?|environments?)\b.*",
    re.I | re.S,
)

NOTE = re.compile(  # something new for the own list or calendar, without naming a kind
    r"(?P<op>remind) me (?:to|about|of|on|at|in|that|tomorrow|today|every)\b.+"
    r"|(?P<op2>put|add|write|note) .+ (?:on|to|in|into) my (?:own )?(?:to-?do list|list|to-?dos|calendar)(?: (?:for|on|at)\b.+)?",
    re.I | re.S,
)

LOOK = re.compile(  # a question beside an order, as long as it does not ask about that order
    r"(?:(?:show|list|find|display|search|summari[sz]e)|what(?:['’]s| is| are)|which|who(?:['’]s| is| has)|how many)\b.+\??",
    re.I | re.S,
)
DOUBT = re.compile(
    r"\b(?:it|that|this|them|then|happens?|really|sure|mean|not|why|delete|remove|erase|close|move|assign|change|set|cancel|undo)\b",
    re.I,
)
TELL = re.compile(
    r"(?:tell|inform|notify|message|ask)\b.+|let\b.+\bknow\b.*", re.I | re.S
)  # only at the end, because what follows can be the message

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = {
    name: n
    for n, names in enumerate(
        "january february march april may june july august september october november december".split(), 1
    )
    for name in (names, names[:3], names[:4])
}
STATES = {  # the words for the four kinds of states, whatever a board calls its columns
    0: ("to do", "todo", "backlog", "open"),
    1: ("in progress", "inprogress", "progress", "doing", "started"),
    2: ("review", "in review", "resolved"),
    3: ("done", "closed", "finished", "complete", "completed", "resolved"),
}
PRIORITIES = {
    "low": "Low",
    "normal": "Normal",
    "medium": "Normal",
    "high": "High",
    "urgent": "Urgent",
    "critical": "Urgent",
}
PRONOUNS = frozenset(
    ("it", "this", "that", "them", "these", "both", "this one", "that one", "both of them")
    + tuple(f"this {kind}" for kind in ("ticket", "task", "event", "meeting", "document", "table", "project", "to-do"))
)
TYPES = "tickets?|tasks?|to-?dos?|items?|events?|meetings?|appointments?|documents?|tables?|sheets?|projects?|sprints?|notes?"


class Text(NamedTuple):
    """A part of the message, and the same part with everything that was pasted blanked out."""

    words: str
    typed: str

    def cut(self, start: int, end: int) -> Text:
        return Text(self.words[start:end], self.typed[start:end])


class Order(NamedTuple):
    act: str
    items: frozenset  # of (kind, id)
    value: str = ""
    field: str = ""


def clean(value: str) -> str:
    return " ".join(value.strip(" \t\"'“”‘’`.,!?").casefold().split())


def subject(value: str) -> str:
    """The name without "the", "my" or the kind of the item around it."""
    value = re.sub(rf"^(?:(?:the|my|a|an|our|{TYPES}|called|named)\s+)+", "", clean(value))
    return clean(re.sub(rf"\s+(?:{TYPES})$", "", value))


def read_day(value: str, today: datetime.date) -> datetime.date | None:
    """The day that the words mean, or None when they say more than a day."""
    value = re.sub(r"^(?:on|by|the)\s+", "", clean(value))
    if value in ("today", "tomorrow"):
        return today + datetime.timedelta(days=value == "tomorrow")
    if value == "next week":
        return today + datetime.timedelta(days=7)
    found = re.fullmatch(r"in (\d{1,3}) (day|week)s?", value)
    if found:
        return today + datetime.timedelta(days=int(found[1]) * (7 if found[2] == "week" else 1))
    found = re.fullmatch(rf"(next |this )?({'|'.join(WEEKDAYS)})", value)
    if found:
        ahead = (WEEKDAYS.index(found[2]) - today.weekday()) % 7
        return today + datetime.timedelta(days=ahead or (7 if found[1] == "next " else 0))
    found = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", value)
    year, month, day = (int(n) for n in found.groups()) if found else (0, 0, 0)
    if not found:
        found = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?(?: of)? ([a-z]+)\.?,?(?: (\d{4}))?", value)
        day, name, given = found.groups() if found else (0, "", None)
        if not found:
            found = re.fullmatch(r"([a-z]+)\.? (\d{1,2})(?:st|nd|rd|th)?,?(?: (\d{4}))?", value)
            name, day, given = found.groups() if found else ("", 0, None)
        if name not in MONTHS:
            return None
        month, day = MONTHS[name], int(day)
        year = int(given) if given else today.year + ((month, day) < (today.month, today.day))
    try:
        return datetime.date(year, month, day)
    except ValueError:
        return None


def read_time(value: str) -> tuple[int, int] | None:
    found = re.fullmatch(r"(?:at )?(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?(?: o['’]?clock)?", clean(value))
    if not found:
        return None
    hour, minute = int(found[1]), int(found[2] or 0)
    if found[3] and 1 <= hour <= 12:
        hour = hour % 12 + (12 if found[3] == "pm" else 0)
    return (hour, minute) if hour < 24 and minute < 60 else None


class Reader:
    """Reads one message for the items of one plan."""

    def __init__(self, app, said, steps: list[dict], created: set[str] = frozenset()):
        self.app, self.db, self.said = app, app.db, said
        self.me = access.current()
        self.kinds = tuple(dict.fromkeys(k for k, _ in map(self.item, steps) if k))
        self.opened = (
            frozenset(
                (kind, said.opened) for kind in self.kinds if any(self.item(s) == (kind, said.opened) for s in steps)
            )
            if said.opened
            else frozenset()
        )
        self.created = frozenset(("ticket", t) for t in created)  # what "them" means after "create 3 tickets and …"
        self.known: dict[str, frozenset] = {}
        self.ways = self._read()

    @staticmethod
    def item(step: dict) -> tuple[str, str]:
        """What a step changes. A line of the memory and a sprint stand in its check."""
        named = step.get("item") or {}
        check = step.get("check") or {}
        return (
            (check["kind"], check["id"])
            if check.get("kind") in ("memory", "sprint")
            else (named.get("kind", ""), named.get("id", ""))
        )

    # -- reading ------------------------------------------------------------------------------
    def _read(self) -> list[list[Order]]:
        """Every way to understand the whole message, each as the orders that it holds."""
        words = self.said.request
        typed = self.said.typed
        if not words.strip() or len(words) > LONGEST or len(typed) != len(words):
            return []
        return self._parts(Text(words, typed), frozenset(), {})

    def _parts(self, text: Text, before: frozenset, seen: dict, depth: int = 0) -> list[list[Order]]:
        """A text as one order, because a name or a value can hold "and" or a comma, and as several orders."""
        if depth > PARTS:
            return []
        key = (len(text.words), before)
        if key in seen:
            return seen[key]
        ways = self._one(text, before)
        if before and TELL.fullmatch(text.words.strip()) and not HEDGE.search(text.words):
            ways.append([])
        for mark in BOUNDARY.finditer(text.words):
            if not text.words[mark.end() :].strip():
                continue
            for first in self._one(text.cut(0, mark.end() if "?" in mark[0] else mark.start()), before):
                named = next((o.items for o in reversed(first) if o.items), before)
                rest = self._parts(text.cut(mark.end(), len(text.words)), named, seen, depth + 1)
                ways += [first + way for way in rest]
            if len(ways) > WAYS:
                break
        seen[key] = ways[:WAYS]
        return seen[key]

    def _one(self, text: Text, before: frozenset) -> list[list[Order]]:
        """A text as one order. A courtesy holds no order, and a text that is not understood gives no way at all."""
        if not text.words.strip() or POLITE.fullmatch(text.words):
            return [[]]
        if LOOK.fullmatch(text.words.strip()) and not HEDGE.search(text.words) and not DOUBT.search(text.words):
            return [[]]
        start = LEAD.match(text.words).end()
        if text.words.rstrip().endswith("?") and not ASKED.search(text.words[:start]):
            return []
        end = len(text.words.rstrip().rstrip(".!? \t\n"))
        courtesy = TAIL.search(text.words[start:end])
        return self._orders(text.cut(start, end), before) or (
            self._orders(text.cut(start, start + courtesy.start()), before) if courtesy else []
        )

    def _orders(self, text: Text, before: frozenset) -> list[list[Order]]:
        ways = []
        for act, pattern in ORDERS:
            for match in self._matches(pattern, text.words):
                found = match.groupdict()
                items = self._items(found["target"], before, act) if self._is_typed(match, text) else None
                order = Order(act, items, found.get("value") or "", clean(found.get("field") or ""))
                if items and self._makes_sense(act, found) and [order] not in ways:
                    ways.append([order])
        made = CREATE.fullmatch(text.words) or NOTE.fullmatch(text.words)
        if made and self._is_typed(made, text) and not HEDGE.search(text.words):
            ways.append([Order("create", self.created)])
        return ways

    @staticmethod
    def _matches(pattern: str, words: str) -> Iterator[re.Match]:
        """Every place where the name can end, because it may hold the word before the value, as in "Move to Azure"."""
        shortest = 1
        for _ in range(8):
            match = re.fullmatch(
                pattern.replace("(?P<target>.+?)", f"(?P<target>.{{{shortest},}}?)"), words, re.I | re.S
            )
            if not match:
                return
            yield match
            shortest = len(match["target"]) + 1
            if "(?P<target>.+?)" not in pattern:
                return

    @staticmethod
    def _is_typed(match: re.Match, text: Text) -> bool:
        return all(
            text.typed[match.start(name) : match.end(name)] == value
            for name, value in match.groupdict().items()
            if name.startswith("op") and value is not None
        )

    def _makes_sense(self, act: str, found: dict) -> bool:
        """A value that nobody can read means that the sentence says something else."""
        value = found.get("value")
        if act == "due" and value is not None:
            return bool(read_day(value, self.today))
        if act == "write":  # only in an own document or table, which keeps every earlier version
            return "made" in self.kinds
        if act in ("wait", "free"):
            return bool(self._find(value, "ticket"))
        return True

    # -- items --------------------------------------------------------------------------------
    def _items(self, target: str, before: frozenset, act: str) -> frozenset:
        """The items that the words name. Each name has to mean exactly one item that this person may see."""
        name = clean(target)
        if act == "write":
            return self._document(name, before)
        if name in PRONOUNS:
            return before or self.opened
        kept = re.fullmatch(r"(.+?) (?:but (?:keep|not)|except|and not) (.+)", name)
        if kept:
            wanted, spared = self._items(kept[1], before, act), self._items(kept[2], before, act)
            return wanted if spared and not wanted & spared else frozenset()
        if name in ("my late ticket", "the late ticket"):
            return self._late(name.startswith("my "))
        found = self._named(name)
        if found:
            return found
        parts = [p for p in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*", name) if p]
        each = [self._named(p) for p in parts] if 1 < len(parts) <= PARTS else []
        return frozenset().union(*each) if each and all(each) else frozenset()

    def _named(self, name: str) -> frozenset:
        if name not in self.known:
            self.known[name] = next(
                (
                    frozenset({(kind, found)})
                    for kind in dict.fromkeys(self.kinds + KINDS)
                    if (found := self._find(name, kind))
                ),
                frozenset(),
            )
        return self.known[name]

    def _find(self, name: str, kind: str) -> str | None:
        """The one item of this kind with that name or key, or the only open one that holds all its words."""
        short, rows_near = subject(name), lambda words: self._rows(kind, words, True) if words else []
        rows = self._rows(kind, short, False)
        exact = [
            r["id"] for r in rows if {clean(name), short} & {clean(str(v)) for k, v in r.items() if k != "id" and v}
        ]
        if exact:
            return exact[0] if len(set(exact)) == 1 else None
        begins = [r["id"] for r in rows_near(short) if str(r["name"]).casefold().startswith(short + ":")]
        if len(begins) == 1:  # "Phase 2" is enough for "Phase 2: Integrations"
            return begins[0]
        words = [w for w in re.findall(r"[\w-]+", short) if len(w) > 2]
        if not words or len(words) != len(short.split()):
            return None
        near = [
            r["id"] for r in rows_near(short) if set(words) <= set(re.findall(r"[\w-]+", str(r["name"]).casefold()))
        ]
        return near[0] if len(near) == 1 else None

    def _rows(self, kind: str, name: str, near: bool) -> list[dict]:
        """Candidates, and never more than this person may see."""
        mine = {
            "todo": "SELECT id,text AS name FROM todos WHERE person_id=?",
            "event": "SELECT id,title AS name FROM events WHERE person_id=?",
            "made": "SELECT id,title AS name FROM made WHERE person_id=?",
            "memory": "SELECT id,text AS name FROM memories WHERE person_id=?",
        }
        if near:  # part of a name means what is still open
            mine["todo"] = "SELECT id,text AS name FROM todos WHERE person_id=? AND done IS NULL"
            mine["event"] = "SELECT id,title AS name FROM events WHERE person_id=? AND ends>?"
        if kind in mine:
            later = (datetime.datetime.now(datetime.UTC).timestamp() - 86400,) if kind == "event" and near else ()
            return self.db.rows(mine[kind], self.me.id, *later)
        shared = {
            "project": "SELECT p.id,p.name,p.code,p.team_id FROM projects p",
            "sprint": "SELECT s.id,s.name,s.name || ' in ' || p.name AS long,s.name || ' in ' || p.code AS short,p.team_id FROM sprints s JOIN projects p ON p.id=s.project_id",
            "ticket": "SELECT t.id,t.title AS name,p.code || '-' || CAST(t.number AS TEXT) AS key,p.team_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE ",
        }
        if (
            kind not in shared
        ):  # an issue or an application is never named in a short order, so its change waits for a yes
            return []
        if kind != "ticket":
            rows = self.db.rows(shared[kind])
        elif near:
            longest = max(name.split(), key=len).replace("\\", "").replace("%", "").replace("_", "")
            rows = self.db.rows(shared[kind] + "t.stage<3 AND lower(t.title) LIKE ? LIMIT 500", f"%{longest}%")
        else:
            rows = self.db.rows(
                shared[kind] + "lower(t.title)=lower(?) OR lower(p.code || '-' || CAST(t.number AS TEXT))=lower(?)",
                name,
                name,
            )
        return [{k: v for k, v in r.items() if k != "team_id"} for r in rows if self.me.can("work.read", r["team_id"])]

    def _late(self, mine: bool) -> frozenset:
        """A filter names a ticket only when exactly one fits."""
        found, total = self.app.looks["tickets"].find(self.app, {"late": True, "mine": mine, "most": 2})
        return frozenset({("ticket", found[0].id)}) if total == 1 and len(found) == 1 else frozenset()

    def _document(self, words: str, before: frozenset) -> frozenset:
        """An own document: named somewhere in the sentence, open beside the chat, or the only one of this conversation."""
        named = [
            r["id"]
            for r in self._rows("made", "", False)
            if re.search(r"(?<![\w-])" + re.escape(clean(r["name"])) + r"(?![\w-])", words)
        ]
        if named:
            return frozenset({("made", named[0])}) if len(named) == 1 else frozenset()
        if self.opened:
            return self.opened
        here = (
            self.db.rows(
                "SELECT id FROM made WHERE person_id=? AND conversation_id=? AND shared=0",
                self.me.id,
                self.said.conversation,
            )
            if self.said.conversation
            else []
        )
        return frozenset({("made", here[0]["id"])}) if len(here) == 1 else before

    # -- comparing ----------------------------------------------------------------------------
    @property
    def today(self) -> datetime.date:
        return self._local(datetime.datetime.now(datetime.UTC)).date()

    def _local(self, moment: datetime.datetime) -> datetime.datetime:
        return moment + datetime.timedelta(minutes=self.said.offset)

    def allows(self, name: str, step: dict, orders: list[Order]) -> bool:
        """Whether these orders hold everything that this step does."""
        if step.get("already"):  # nothing changes
            return True
        item = self.item(step)
        mine = [o for o in orders if item in o.items]
        if not item[1] or not mine:
            return False
        if name.endswith((".remove", ".delete")):
            return any(o.act in ("delete", "name") for o in mine)  # what is not needed can go
        if name in ("document.change", "sheet.change"):
            return not step["fields"] and any(o.act in ("write", "set", "title") for o in mine)
        return bool(step["fields"]) and all(
            any(self._fits(o, field, new, step) for o in mine) for field, _, new in step["fields"]
        )

    def _fits(self, order: Order, field: str, new, step: dict) -> bool:
        """Whether an order asks for exactly this new value of this field."""
        act, value = order.act, clean(order.value)
        general = act in ("set", "is") or act == "field" and order.field == field.casefold()
        same = lambda: bool(value) and value == clean(str(new))
        if field == "State":
            word = {"done": "done", "reopen": "backlog", "start": "in progress"}.get(act) or (value if general else "")
            return bool(word) and self._is_state(re.sub(r"^the | column$", "", word), str(new), step)
        if field == "Owner":
            return act in ("owner", "field") and (act == "owner" or general) and self._is_person(value, new, step)
        if field in ("Due", "Until"):
            return (
                act == "due" and not value or (act == "due" or general) and str(read_day(value, self.today)) == str(new)
            )
        if field == "When":
            return general and self._is_moment(value, step)
        if field == "Priority":
            return general and PRIORITIES.get(value.removesuffix(" priority")) == new
        if field == "Points":
            return general and re.fullmatch(r"(\d+)(?: points?)?", value) is not None and value.split()[0] == str(new)
        if field == "Sprint":
            return general and self._is_sprint(value, str(new), step)
        if field == "Parent":
            return general and self._find(order.value, "ticket") == step["request"][2].get("parent_id")
        if field == "Watching":
            return act == "watch"
        if field == "Comment":
            return act == "comment" and same()
        if field == "Waits for":
            return act in ("wait", "free") and self._find(order.value, "ticket") == self._other(step, new)
        if field in ("Title", "Text", "Name"):
            return (act in ("title", "set") or act == "field" and order.field in ("title", "name")) and same()
        return act == "field" and general and same()

    def _is_state(self, word: str, new: str, step: dict) -> bool:
        if step["item"]["kind"] == "todo":
            return word in STATES[3 if new == "done" else 0]
        if word == new.casefold():
            return True
        row = self.db.one(
            "SELECT p.design FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?", step["item"]["id"]
        )
        target = step["request"][2].get("state")
        kind = (
            next((s["category"] for s in board.read(row["design"])["states"] if s["id"] == target), None)
            if row
            else None
        )
        return kind is not None and word in STATES.get(kind, ())

    def _is_person(self, value: str, new, step: dict) -> bool:
        if value in ("me", "myself"):
            return new == self.me.name
        people = {p["name"] for p in self.app.people.who_can("work.read", step["team"])}
        fits = {p for p in people if p.casefold() == value} or {
            p for p in people if value in p.casefold().split() or p.casefold().startswith(value)
        }
        return fits == {new}

    def _is_moment(self, value: str, step: dict) -> bool:
        """A time keeps the day, a day keeps the time, and both keep the length."""
        old, new = step["back"][2], {**step["back"][2], **step["request"][2]}
        if "ends" in old and round(new["ends"] - new["starts"]) != round(old["ends"] - old["starts"]):
            return False
        first, last = (self._local(datetime.datetime.fromtimestamp(v["starts"], datetime.UTC)) for v in (old, new))
        day, time = read_day(value, self.today), read_time(value)
        both = re.fullmatch(r"(.+?) (?:at )?(\d.*)", value)
        if day is None and time is None and both:
            day, time = read_day(both[1], self.today), read_time(both[2])
            if day is None or time is None:
                return False
        if day is None and time is None:
            return False
        return last.date() == (day or first.date()) and (last.hour, last.minute) == (time or (first.hour, first.minute))

    def _is_sprint(self, value: str, new: str, step: dict) -> bool:
        value = re.sub(r"^(?:the )?(?:sprint (?=.))?", "", value)
        if value == new.casefold() or value == new.casefold().removeprefix("sprint "):
            return True
        state = {"next sprint": "planned", "running sprint": "active", "current sprint": "active"}.get(value)
        target = step["request"][2].get("sprint")
        row = state and self.db.one("SELECT state FROM sprints WHERE id=?", target)
        return bool(row) and row["state"] == state

    def _other(self, step: dict, new) -> str | None:
        """The ticket at the other end of a link that is made or taken away."""
        if step["request"][0] == "POST":
            return step["request"][2].get("other")
        return ((step.get("back") or [None, None, {}])[2] or {}).get("other")


def clear(app, said, groups: list[tuple[str, list[dict]]], created: set[str] = frozenset()) -> bool:
    """Whether the person's message orders every change of these groups, which are pairs of an ability and its steps."""
    steps = [s for _, group in groups for s in group]
    if all(s.get("already") for s in steps):
        return True
    reader = Reader(app, said, steps, created)
    return any(all(reader.allows(name, s, way) for name, group in groups for s in group) for way in reader.ways)


def _pasted(said) -> set[str]:
    """Each pasted part of a message. One that is a whole value, such as a title, was chosen by the person."""
    marks = "".join("\n" if t != w else "\0" if w.strip() else w for w, t in zip(said.request, said.typed, strict=True))
    parts = [(m.start(), m.end()) for m in re.finditer(r"\n(?:\s*\n)*", marks)] if said.request != said.typed else []
    return {clean(said.request[a:b]) for a, b in parts}


def in_own_words(said, step: dict) -> bool:
    """Whether every text of something new stands in what the person has typed, so that no file has written it."""
    body, pasted = step["request"][2], _pasted(said)
    texts = [
        v
        for k, v in body.items()
        if isinstance(v, str) and v.strip() and k != "type" and not k.endswith(("_id", "due"))
    ]
    return bool(texts) and all(
        mentions(said.typed, v) or clean(v) in pasted or re.fullmatch(r"[\d:T-]{10,}", v) for v in texts
    )


def named(app, said, step: dict) -> bool:
    """Whether the person has typed the name of the item and every new value, in whatever sentence."""
    item = (step.get("item") or {}).get("id")
    return (
        bool(step["fields"])
        and (bool(item) and item == said.opened or any(mentions(said.typed, name) for name in names_of(app, step)))
        and all(new not in (None, "") and mentions(said.typed, str(new)) for _, _, new in step["fields"])
    )


def names_of(app, step: dict) -> list[str]:
    """Every name of the item of a step, as it is stored and not as a card shortens it."""
    kind, record = Reader.item(step)
    queries = {
        "todo": "SELECT text AS a,NULL AS b FROM todos WHERE id=?",
        "event": "SELECT title AS a,NULL AS b FROM events WHERE id=?",
        "made": "SELECT title AS a,NULL AS b FROM made WHERE id=?",
        "memory": "SELECT text AS a,NULL AS b FROM memories WHERE id=?",
        "sprint": "SELECT name AS a,NULL AS b FROM sprints WHERE id=?",
        "project": "SELECT name AS a,code AS b FROM projects WHERE id=?",
        "ticket": "SELECT t.title AS a,p.code || '-' || CAST(t.number AS TEXT) AS b FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?",
    }
    row = app.db.one(queries[kind], record) if kind in queries else None
    return [v for v in (row["a"], row["b"]) if v] if row else []


STATE_WORDS = {  # what people say about a ticket in such a column
    0: "backlog open reopen todo later",
    1: "progress start begin began doing work working",
    2: "review check test testing",
    3: "done close finish complete resolve ready fixed through solved",
}
A_DAY = re.compile(
    rf"\d|\b(?:today|tomorrow|week|month|year|{'|'.join(WEEKDAYS)}|{'|'.join(m for m in MONTHS if len(m) > 3 or m == 'may')})\b",
    re.I,
)


def speaks_of_change(app, said, step: dict) -> bool:
    """Whether the person spoke of every new value, in any words, such as "the late ones are through" for the column Done.

    A plain question about the work asks for no change.
    """
    typed = said.typed.strip()
    if not step["fields"] or typed.endswith("?") and not ASKED.search(typed):
        return False
    return all(_came_up(app, said, step, field, new) for field, _, new in step["fields"])


def _came_up(app, said, step: dict, field: str, new) -> bool:
    words = [str(new)] if new not in (None, "") else [field]
    if field == "State":
        row = app.db.one(
            "SELECT p.design FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?", Reader.item(step)[1]
        )
        states = board.read(row["design"])["states"] if row else []
        kind = next((s["category"] for s in states if s["name"] == new), None)
        words.append(STATE_WORDS.get(kind, ""))
    elif field in ("Due", "Until", "When"):
        return bool(A_DAY.search(said.typed))
    elif field == "Owner" and new == access.current().name:
        words.append("mine myself")
    elif field in ("Sprint", "Priority", "Points"):
        words.append(field)
    return said.spoke_of(words, now=True)


def has_twin(app, step: dict) -> bool:
    """Whether another item of this kind has the same name, so that the name alone does not say which one is meant."""
    kind, record = Reader.item(step)
    queries = {
        "todo": "SELECT 1 AS n FROM todos a JOIN todos b ON b.person_id=a.person_id AND b.id<>a.id AND lower(b.text)=lower(a.text) WHERE a.id=? AND b.done IS NULL",
        "event": "SELECT 1 AS n FROM events a JOIN events b ON b.person_id=a.person_id AND b.id<>a.id AND lower(b.title)=lower(a.title) WHERE a.id=? AND b.ends>=a.starts",
        "made": "SELECT 1 AS n FROM made a JOIN made b ON b.person_id=a.person_id AND b.id<>a.id AND lower(b.title)=lower(a.title) WHERE a.id=?",
    }
    return kind in queries and bool(app.db.one(queries[kind], record))


SPARED = re.compile(
    r"\b(?:but\s+keep|except|excluding|without changing|(?:do not|don['’]?t|never)\s+(?:delete|remove|close|change|move|erase|trash))\b",
    re.I,
)


def spared(app, said, step: dict) -> bool:
    """Whether the person has said that this very item must stay as it is."""
    found = SPARED.search(said.request)
    return bool(found) and any(mentions(said.request[found.start() :], name) for name in names_of(app, step))


def mentions(text: str, name: str) -> bool:
    return bool(
        name.strip() and re.search(r"(?<![\w-])" + re.escape(name.strip().casefold()) + r"(?![\w-])", text.casefold())
    )
