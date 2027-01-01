# SPDX-License-Identifier: AGPL-3.0-only
"""What an ability is, and what the chat and a plan know while a change is prepared."""

from __future__ import annotations

import datetime
import re
import time
from collections.abc import Callable
from typing import NamedTuple

from .. import access
from ..errors import AppError, Missing, NotFound

LIFE, MOST, AT_ONCE = (
    900,
    500,
    20,
)  # how long a yes is possible, changes in one plan, and how many run while the person waits or without a yes
# The first compound-plan slice deliberately accepts only existing creation
# abilities. It cannot dispatch arbitrary routes or approve another action.
BATCH_CREATIONS = frozenset(("project.create", "ticket.create", "sprint.create", "list.add", "calendar.add"))
BATCH_ACTIONS = 20
BATCH_DIRECT_MAX = 100
BATCH_SAFE = BATCH_CREATIONS | {"ticket.move", "ticket.plan", "ticket.change"}

RESCUE = 45  # seconds until another worker takes a small plan that nobody has finished
SHORT = 600  # how long the page offers to take a change back. The chat can do it later too
GONE = "That plan does not exist any more."
CAN, SOME, NEVER = (
    "You can undo this. Items that someone has changed since are left alone.",
    "You can undo this. People who were told have already read the message.",
    "This cannot be undone.",
)
BACK = ["POST", "/api/bin/$id/restore", {}]
FIELDS = {
    "title": "Title",
    "description": "Description",
    "owner": "Owner",
    "priority": "Priority",
    "points": "Points",
    "due": "Due",
    "type": "Type",
    "parent_id": "Parent",
}
PRIORITY = {"low": 1, "normal": 2, "high": 3, "urgent": 4}


class Ability(NamedTuple):
    title: str
    right: str
    form: str  # what the model is told
    prepare: Callable  # (Draft, data) fills the draft
    undo: str = CAN
    asks: str = ""  # why it always waits for a yes
    own: bool = False  # only the person sees the result
    says: str = ""  # words of someone who wants this. After the AI has read something, at least one has to stand in what the person wrote
    light: bool = False  # touches nothing that others rely on, so a short message with its verb and its names is enough


SMALL_WORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "about",
    "that",
    "this",
    "you",
    "your",
    "all",
    "are",
    "was",
    "has",
    "new",
    "add",
}


class Said:
    """What one question in the chat allows. The desk fills it while it answers."""

    def __init__(self, words: str = "", own: str = "", strange: bool = False):
        self.words, self.own, self.strange = (
            words.lower(),
            own.lower(),
            strange,
        )  # all words of the chat, those of the person, and whether the model has read long text of others
        self.looked = strange
        self.attached = strange
        self.request = ""  # the current or resumed human request, never model text
        self.typed = None  # same-length typed-only request, with pasted parts blanked
        self.conversation = None
        self.offset = 0
        self.undo_previous = False
        self.resuming = False
        self.pasted = False  # the whole request was pasted, so somebody else may have written it
        self.opened = ""  # the item that is open beside the chat
        self.count, self.done = 0, set()  # changes without a yes in this answer, and what they were

    def names(self, item: dict | None) -> bool:
        """The person has named this item themselves, or it is open beside the chat."""
        return bool(item) and (
            item["id"] == self.opened
            or any(
                re.search(r"(?<![\w-])" + re.escape(value.casefold()) + r"(?![\w-])", self.own)
                for value in (item.get("title", ""), item.get("label", "") if item["kind"] == "ticket" else "")
                if value
            )
        )

    def wants(self, says: str) -> bool:
        """The last messages of the person speak of such a change. A text that the model has read cannot fake that. Before it has read anything, a yes to its own question counts too."""
        there = re.findall(
            r"\w+", (self.typed.lower() if self.typed is not None else self.own if self.looked else self.words)[-1500:]
        )
        return any(t == w or len(w) > 3 and t.startswith(w.removesuffix("e")) for w in says.split() for t in there)

    def knows(self, text: str) -> bool:
        """Whether one word of it stands in the chat. A model sometimes adds something that nobody has spoken of."""
        words = {w for w in re.findall(r"\w+", text.lower()) if len(w) > 2 or not w.isascii()} - SMALL_WORDS
        there = set(re.findall(r"\w+", self.words))
        return not words or any(
            w in there
            or not w.isascii()
            and w in self.words
            or len(w) > 3
            and any(len(t) > 3 and (t.startswith(w) or w.startswith(t)) for t in there)
            for w in words
        )


class Draft:
    """A plan while it is being made. `ask` resolves what the model names, and only to items that this person may see."""

    def __init__(self, app, known: dict[int, list]):
        self.app, self.known, self.steps, self.title, self.label, self.slow, self.undo = (
            app,
            known,
            [],
            "",
            "",
            False,
            "",
        )
        self.conversation: str | None = None
        self.import_file: str | None = None
        self.objective: str | None = None
        self.why, self.new = "", []  # why this one waits for a yes, and texts that the person should have said

    def add(
        self,
        text: str,
        method: str,
        path: str,
        body: dict,
        item: list | None = None,
        fields: list | None = None,
        check: dict | None = None,
        back: list | None = None,
        team: str = "",
        quiet: bool = False,
    ) -> int:
        """`check` names the item whose version must not have changed. `back` is the request that takes the change back."""
        if len(self.steps) >= MOST:
            raise AppError(f"This is more than {MOST} changes. Ask for a smaller part.")
        shown = None
        if item:
            found = self.app.places.open(*item)
            shown, team = (
                {"kind": found["kind"], "id": found["id"], "label": found["label"], "title": found["title"]},
                team or found["team"],
            )
        self.steps.append(
            {
                "text": text[:300],
                "item": shown,
                "fields": fields or [],
                "request": [method, path, body],
                "check": check,
                "back": back,
                "team": team,
                "state": "",
                "note": "",
                "result": {},
                "quiet": quiet,
            }
        )
        return len(self.steps) - 1

    # -- what the model means -----------------------------------------------------------
    def one(self, value, kind: str) -> str:
        """The id behind a number that was given out, or behind a key such as PAY-12."""
        if str(value).strip("[] ").isdigit() and int(str(value).strip("[] ")) in self.known:
            found = self.known[int(str(value).strip("[] "))]
            if found[0] != kind:
                raise AppError(f"[{value}] is not a {kind}.")
            return self.app.places.open(kind, found[1])["id"]
        if kind == "ticket" and re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,9}-\d{1,8}", str(value).strip()):
            from ..tickets import open_ticket

            return open_ticket(self.app.tickets, str(value))["id"]
        if re.fullmatch(
            kind + r":[0-9a-f]{32}", str(value).strip()
        ):  # from another assistant, which gets ids and no numbers
            return self.app.places.open(kind, str(value).strip()[-32:])["id"]
        raise AppError(f"Look up the {kind} first and use its number, such as [7].")

    def many(self, data: dict, kind: str) -> list[str]:
        """From `items`, a list of numbers or keys, or from `where`, the same filters as in a look."""
        if "where" in data:
            if not isinstance(data["where"], dict) or not any(data["where"].values()):
                raise AppError('where holds at least one filter, such as {"under": "PAY-3"}.')
            items, total = self.app.looks[kind + "s"].find(self.app, {**data["where"], "most": MOST})
            if total > MOST:
                raise AppError(f"{total} items fit. At most {MOST} can be changed at once.")
            found = [i.id for i in items]
        else:
            given = data.get("items", data.get("item"))
            found = [self.one(v, kind) for v in (given if isinstance(given, list) else [given])]
        if not found:
            raise AppError("Nothing fits to that.")
        return list(dict.fromkeys(found))

    def mine(self, kind: str, data: dict, *names: str) -> list[dict]:
        """Rows of the own list or calendar, by number, or by words that fit to exactly one of them."""
        given, me = data.get("items", data.get("item")), access.current().id
        table, column = ("todos", "text") if kind == "todo" else ("events", "title")
        if kind == "todo" and data.get("all"):
            done = data["all"] == "done"
            return [
                r
                for r in self.app.db.rows("SELECT * FROM todos WHERE person_id=? ORDER BY created", me)
                if (r["done"] is not None) == done
            ]
        values = [v for v in (given if isinstance(given, list) else [given]) if v not in (None, "")] or [
            words_of(data, *names)
        ]
        rows, found = [], []
        for v in values:
            v = v.get("text") or v.get("title") or "" if isinstance(v, dict) else v
            if str(v).strip("[] ").isdigit() or re.fullmatch(kind + ":[0-9a-f]{32}", str(v).strip()):
                found += self.app.db.rows(
                    f"SELECT * FROM {table} WHERE id=? AND person_id=?",  # astraforge-ignore: python-sql-text a name from this file
                    self.one(v, kind),
                    me,
                )
                continue
            words = str(v).lower().split()
            if not words:
                raise Missing("Say which one.", "Which one do you mean?")
            rows = rows or (
                self.app.db.rows("SELECT * FROM todos WHERE person_id=? AND done IS NULL ORDER BY created", me)
                if kind == "todo"
                else self.app.db.rows(
                    "SELECT * FROM events WHERE person_id=? AND ends>? ORDER BY starts", me, time.time() - 86400
                )
            )
            fits = [r for r in rows if r[column].lower() == " ".join(words)] or [
                r for r in rows if all(w in r[column].lower() for w in words)
            ]
            if not fits:
                raise AppError(
                    f"Nothing there fits to “{str(v)[:80]}”. Look at {'my_list' if kind == 'todo' else 'my_calendar'} and use the number."
                )
            if len(fits) > 1:
                name = lambda r: (
                    f"“{r[column][:60]}”"
                    + (
                        f" on {self.at(r['starts']):%A, %Y-%m-%d at %H:%M}"
                        if kind == "event"
                        else f" until {r['due']}"
                        if r["due"]
                        else ""
                    )
                )
                raise Missing(
                    f"{len(fits)} fit to that.", "Which one do you mean: " + ", ".join(name(r) for r in fits[:5]) + "?"
                )
            found += fits
        if not found:
            raise AppError("Nothing fits to that.")
        return list({r["id"]: r for r in found}.values())

    def among(self, rows: list[dict], value, what: str, column: str = "name") -> dict:
        """The row that a name or a number means. With a choice, the person is asked instead of a guess."""
        name = " ".join(str(value or "").casefold().split())
        number = name.strip("[] ")
        known = self.known.get(int(number), ["", ""])[1] if number.isdigit() else ""
        fits = (
            [r for r in rows if r["id"] in (known, name)]
            or [r for r in rows if str(r[column]).casefold() == name]
            or [r for r in rows if name and name in str(r[column]).casefold()]
            or (rows if len(rows) == 1 and not name else [])
        )
        if len(fits) == 1:
            return fits[0]
        if not rows:
            raise AppError(f"There is no {what} here that you may see.")
        choice = ", ".join(str(r[column]) for r in (fits or rows)[:8])
        raise Missing(f"It is not clear which {what} is meant.", f"Which {what} do you mean: {choice}?")

    def at(self, moment: float) -> datetime.datetime:
        """A moment in the time of the person."""
        return datetime.datetime.fromtimestamp(moment, datetime.UTC) + datetime.timedelta(minutes=self.offset)

    def project(self, value) -> dict:
        return self.app.projects.get(self.app.focus.project({"project": value}, self.known))

    def ticket(self, record: str, right: str = "work.edit") -> dict:
        row = self.app.db.one(
            "SELECT t.*,p.team_id,p.code,p.design FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?",
            record,
        )
        if not row or not access.current().can("work.read", row["team_id"]):
            raise NotFound("That ticket does not exist any more.")
        if not access.current().can(right, row["team_id"]):
            raise AppError(f"This person may not change {row['code']}-{row['number']}.")
        return row

    def owner(self, name, team: str) -> str:
        """A person who can see the ticket. In the personal edition any name is fine."""
        name = " ".join(str(name or "").split())[:80]
        if not name:
            return name
        people = [p["name"] for p in self.app.people.who_can("work.read", team)]
        found = [p for p in people if p.lower() == name.lower()] or [
            p for p in people if name.lower() in p.lower().split() or p.lower().startswith(name.lower())
        ]
        if not found and not self.app.db.shared:
            return name
        if len(set(found)) != 1:
            raise AppError(
                f"{'Several people are' if found else 'Nobody who can see this is'} called {name}. There are: {', '.join(people[:40])}."
            )
        return found[0]


def day(value) -> str | None:
    if not value:
        return None
    try:
        return datetime.date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise AppError("Write a date like 2027-01-15.") from None


def priority_of(value) -> int:
    found = PRIORITY.get(str(value).lower(), value)
    if not str(found).isdigit() or not 1 <= int(found) <= 4:
        raise AppError("Priority is low, normal, high or urgent.")
    return int(found)


def plural(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def words_of(q: dict, *names: str) -> str:
    """The first of these that holds words. A gap that a model left open, such as [title], counts as nothing."""
    for name in names:
        text = " ".join(str(q.get(name) or "").split()) if isinstance(q.get(name), (str, int, float)) else ""
        if text and not re.fullmatch(r"[\[<{(].*[\]>})]|\.\.\.|…", text):
            return text
    return ""
