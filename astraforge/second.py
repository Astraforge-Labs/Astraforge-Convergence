# SPDX-License-Identifier: AGPL-3.0-only
"""Changes that need a second person: weaker protection, strong rights, and serious findings that are said to be nothing.

The service that makes the change asks `need` first. When someone else could agree, the change is stored and waits. When nobody
else holds the right, as in a team of one, it goes on at once and the history says that nobody else could agree.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from . import access
from .db import Database, new_id
from .errors import AppError, Conflict, NotFound
from .history import log

LIFE = 14 * 86400
GONE = "That request does not exist any more."
_agreed: ContextVar[bool] = ContextVar("astraforge_agreed", default=False)


@contextmanager
def agreed() -> Iterator[None]:
    mark = _agreed.set(True)
    try:
        yield
    finally:
        _agreed.reset(mark)


class Second:
    def __init__(self, db: Database, people, notices):
        self.db, self.people, self.notices = db, people, notices
        self.kinds: dict[str, tuple[tuple[str, ...], Callable[[str, dict], dict | None], str]] = {}
        self.refused: dict[
            str, Callable[[str, dict], None]
        ] = {}  # what happens when nobody agrees, for a change that counts from the first moment

    def handle(
        self, kind: str, rights: tuple[str, ...], function: Callable[[str, dict], dict | None], asks: str = ""
    ) -> None:
        """`rights`: whoever holds one of them may agree. `function` gets the item and the payload, and makes the change.

        `asks` is the right of the person who asked, which they still need in the end. Without it one of `rights` is.
        """
        self.kinds[kind] = rights, function, asks

    def others(self, kind: str, team: str, only: set[str] | None = None) -> list[dict]:
        """People who could agree. A service account is nobody, because its owner would agree with themselves."""
        me, found = access.current().id, {}
        machines = {r["person_id"]: r["owner_id"] for r in self.db.rows("SELECT person_id,owner_id FROM api_clients")}
        for right in self.kinds[kind][0]:
            for p in self.people.who_can(right, team):
                if (
                    p["id"] not in machines
                    and p["id"] not in (me, machines.get(me))
                    and (only is None or p["id"] in only)
                ):
                    found[p["id"]] = p
        return list(found.values())

    def need(
        self,
        kind: str,
        team: str,
        item: str,
        title: str,
        lines: list[str],
        payload: dict,
        only: set[str] | None = None,
        strict: bool = False,
    ) -> dict | None:
        """None: make the change now. Otherwise it waits, and this is the answer for the person.

        `only` holds the people who may know of a confidential item. One of them has to agree.
        With `strict` nobody goes on alone, and the history does not say what it is about. People named in payload["not_for"] never see it.
        """
        if (
            _agreed.get()
            or access.current() in (access.SETUP, access.SYSTEM)
            or access.current().id == access.LOCAL_PERSON.id
        ):
            return None
        others, me, now = (
            [p for p in self.others(kind, team, only) if p["id"] not in payload.get("not_for", ())],
            access.current(),
            time.time(),
        )
        if strict and not others:
            raise Conflict(
                "This always needs two people, and nobody else has the right for it. Give it to a second person first."
            )
        if not others and only is not None and self.others(kind, team):
            raise Conflict(
                "This is confidential, and nobody who could agree may see it. Add a second person to it first."
            )
        if not others:
            with self.db.write() as db:
                log(
                    db,
                    "second.nobody",
                    title,
                    "nobody else could agree",
                    "" if team == access.EVERYWHERE else team,
                    item,
                )
            return None
        text = json.dumps(payload, sort_keys=True)
        with self.db.write() as db:
            old = db.execute(
                "SELECT id,payload FROM seconds WHERE kind=? AND team_id=? AND item=? AND asked_by=? AND state='asked' AND expires>?",
                (kind, team, item, me.id, now),
            ).fetchall()
            if any(r["payload"] == text for r in old):
                raise Conflict("You asked for this already. It waits for a second person.")
            for r in old:
                db.execute("UPDATE seconds SET state='replaced' WHERE id=?", (r["id"],))
            made = new_id()
            db.execute(
                "INSERT INTO seconds(id,kind,team_id,item,title,lines,payload,state,asked_by,asked_name,created,expires) VALUES(?,?,?,?,?,?,?,'asked',?,?,?,?)",
                (
                    made,
                    kind,
                    team,
                    item,
                    title[:300],
                    json.dumps([str(x)[:300] for x in lines][:20]),
                    text,
                    me.id,
                    me.name,
                    now,
                    now + LIFE,
                ),
            )
            log(
                db,
                "second.asked",
                title,
                "waits for a second person",
                "" if team == access.EVERYWHERE else team,
                item,
                after=None if strict else {"changes": "; ".join(lines)[:300]},
            )
            self.notices.say(db, team, {p["id"] for p in others}, "waiting", title, "waiting", right="app.use")
        return {
            "waits": made,
            "message": "This needs a second person. "
            + (f"{others[0]['name']} was asked." if len(others) == 1 else f"{len(others)} people were asked."),
        }

    # -- reading and deciding -------------------------------------------------------------
    def _mine(self, row) -> bool:
        me = access.current()
        return any(
            me.can(right, row["team_id"]) for right in self.kinds.get(row["kind"], ((),))[0]
        ) and me.id not in json.loads(row["payload"]).get("not_for", ())

    def list(self) -> list[dict]:
        """What waits for this person, and what they asked for themselves."""
        me = access.current()
        rows = self.db.rows(
            "SELECT * FROM seconds WHERE state='asked' AND expires>? ORDER BY created DESC LIMIT 500", time.time()
        )
        return [
            {
                "id": r["id"],
                "kind": r["kind"],
                "team": r["team_id"],
                "title": r["title"],
                "lines": json.loads(r["lines"]),
                "asked_name": r["asked_name"],
                "created": r["created"],
                "expires": r["expires"],
                "own": r["asked_by"] == me.id,
            }
            for r in rows
            if r["asked_by"] == me.id or self._mine(r)
        ]

    def decide(self, wish: str, yes: bool, note="") -> dict:
        person, now = access.current(), time.time()
        if access.through_token():
            raise AppError("A second person has to sign in for this. A token cannot do it.")
        with self.db.write() as db:
            self.db.lock(db, "seconds", wish)
            row = db.execute("SELECT * FROM seconds WHERE id=?", (wish,)).fetchone()
            if not row or not (self._mine(row) or row["asked_by"] == person.id):
                raise NotFound(GONE)
            if row["state"] != "asked" or row["expires"] <= now:
                raise Conflict("This request has ended already.")
            own = row["asked_by"] == person.id
            if own and yes or yes and not any(p["id"] == person.id for p in self._could(row)):
                raise AppError("Someone else has to decide this, because you asked for it.")
            asker, (rights, _, asks) = self.people.actor(row["asked_by"]), self.kinds.get(row["kind"], ((), None, ""))
            place = json.loads(row["payload"]).get("team") or row["team_id"]
            if yes and (not asker or not any(asker.can(right, place) for right in ((asks,) if asks else rights))):
                raise Conflict("Whoever asked for this may not do it any more.")
            db.execute(
                "UPDATE seconds SET state=?,decided_by=?,decided_name=?,note=?,decided=? WHERE id=?",
                (
                    "taken back" if own else "agreed" if yes else "refused",
                    person.id,
                    person.name,
                    str(note or "")[:2000],
                    now,
                    wish,
                ),
            )
            log(
                db,
                "second.decided",
                row["title"],
                "taken back"
                if own
                else f"agreed, asked by {row['asked_name']}"
                if yes
                else f"refused, asked by {row['asked_name']}",
                "" if row["team_id"] == access.EVERYWHERE else row["team_id"],
                row["item"],
            )
        result = {}
        if yes:
            try:
                with agreed(), access.through(f"Asked by {row['asked_name']}"):
                    result = self.kinds[row["kind"]][1](row["item"], json.loads(row["payload"])) or {}
            except BaseException:
                with self.db.write() as db:  # nothing was changed, so it can be decided again
                    db.execute("UPDATE seconds SET state='asked',decided_by=NULL,decided_name='' WHERE id=?", (wish,))
                raise
        elif stop := self.refused.get(row["kind"]):
            with agreed():
                stop(row["item"], json.loads(row["payload"]))
        if not own:
            with self.db.write() as db:
                self.notices.say(
                    db,
                    row["team_id"],
                    {row["asked_by"]},
                    "decided",
                    f"{'Agreed' if yes else 'Refused'}: {row['title']}",
                    "waiting",
                    right="app.use",
                )
        return result

    def _could(self, row) -> list[dict]:
        """Whoever may agree, seen from the person who asked: neither they nor the owner of their service account."""
        with access.acting_as(access.Actor(row["asked_by"], row["asked_name"], {})):
            return [
                p
                for p in self.others(row["kind"], row["team_id"])
                if p["id"] not in json.loads(row["payload"]).get("not_for", ())
            ]
