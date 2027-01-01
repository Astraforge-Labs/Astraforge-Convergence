# SPDX-License-Identifier: AGPL-3.0-only
"""Whether a change of the AI runs at once or waits for a yes.

The model understands what the person wants, in any words. Nothing here reads the sentence to guess whether it was a request. What
decides is what the change does, how far the person lets the AI go, and where the words in front of the model came from:

- the level: look only, ask first, normal or autonomous. The person sets it, and the organization and each model can lower it
- what reaches other people or other tools, what cannot be taken back, and many changes together wait for a yes
- when the model has read text that others may have written, a change runs by itself only when the own typed words of the person hold
  it. So an order that is hidden in a mail or a file never runs
- what the person has said must stay is not touched at all

The rights of the person count in each case, because every step runs through the same door as a click.
"""

from __future__ import annotations

import json

from .. import access
from ..ai import LEVELS
from ..errors import Conflict
from ..objectives import creates, is_detail
from . import orders
from .base import AT_ONCE, CAN, CREATED_AT_ONCE, Draft, Said
from .orders import Reader

NAMES = {"look": "Look only", "ask": "Ask first", "normal": "Normal", "auto": "Autonomous"}
DRAFTS = ("code.change", "patch.update")  # only in the own working copy, and publishing it always waits for a yes
MADE = (["POST", "/api/made"], ["POST", "/api/memories"])  # new records that are no part of a larger request
NEARBY = "This conversation holds a file or a pasted text, and you did not name this yourself, so look at it first."
TITLES = "The AI has read what others wrote, and you did not speak of this change yourself, so look at it first."
OTHERS = "The AI has read text that other people may have written, so look at this first."


def lowest(*levels: str) -> str:
    """The strictest of these. An empty one sets no limit."""
    return min((v for v in levels if v in LEVELS), key=LEVELS.index, default="normal")


def level(app, autonomy: str = "") -> tuple[str, str]:
    """How far the AI may go for this person with this model, and who has set that."""
    given = (
        ("person", app.day.settings()["level"]),
        ("organization", app.models.control.policy()["level"]),
        ("model", autonomy or "auto"),
    )
    found = lowest(*(v for _, v in given))
    return found, next(who for who, v in given if v == found)


ASKS = {
    "person": "You want to be asked before each change.",
    "organization": "Your organization wants a yes before each change.",
    "model": "This model has to ask before each change.",
}
LOOKS = {
    "person": "You let the AI only look, in Settings, Your day. It changes nothing.",
    "organization": "Your organization lets the AI only look. It changes nothing.",
    "model": "This model may only look. Choose another model, or make the change yourself.",
}


def is_new(step: dict) -> bool:
    return creates(step) or is_detail(step) or step["request"][:2] in MADE


def _can_go_back(step: dict) -> bool:
    return bool(step["back"] or step.get("already") or step["quiet"])


def _deletes(name: str) -> bool:
    return name.endswith((".delete", ".remove"))


def why(app, groups: list[tuple], draft: Draft, said: Said | None) -> str | None:
    """Why this waits for a yes. None means that it runs at once. `groups` holds the name, the ability and the steps of each part."""
    if said is None or access.through_token():  # a button, a goal and another assistant always show the change first
        return ""
    shown = [s for s in draft.steps if not s["quiet"]]
    for step in shown:
        if not creates(step) and orders.spared(app, said, step):
            raise Conflict(f"The person said that this stays as it is: {step['text']}. Nothing was prepared.")
    if said.level == "ask":
        return ASKS[said.level_of]
    if draft.why:
        return draft.why
    if not said.request.strip():
        return "Your message names no change, so look at this first."
    if said.pasted:
        return "You pasted this request, so look at it first."
    free = said.level == "auto"
    alone = access.current().id == access.LOCAL_PERSON.id  # then nobody else sees the board or the team calendar
    for _, ability, steps in groups:
        if ability.asks and not ((free or alone) and ability.undo == CAN and all(_can_go_back(s) for s in steps)):
            return ability.asks
    gone = [(name, [s for s in steps if not s["quiet"]]) for name, _, steps in groups if _deletes(name)]
    many = sum(len(steps) for _, steps in gone)
    if many > 1 and not free and not orders.clear(app, said, gone):
        return f"This deletes {many} items, so look at them first."
    if not free and any(not _is_meant(app, said, s) for _, steps in gone for s in steps):
        return "You did not name this item, so look at it before it is deleted."
    if not free and any(orders.has_twin(app, s) for _, steps in gone for s in steps):
        return "More than one item has this name, so check that this is the right one."
    most = CREATED_AT_ONCE if all(is_new(s) for s in shown) else AT_ONCE
    if not free and said.count + len(shown) > most:
        return "These are many changes, so look at them first."
    if (said.foreign or said.small) and not _in_own_words(app, groups, draft, said, free):
        return OTHERS if said.foreign else "This small model may have misunderstood you, so look at it first."
    shared = [
        s
        for name, ability, steps in groups
        for s in steps
        if not (s["quiet"] or s.get("already") or name in DRAFTS or _is_private(name, ability) and is_new(s))
    ]
    if (said.nearby or said.titles and not free) and not all(
        _is_meant(app, said, s) or orders.speaks_of_change(app, said, s) for s in shared
    ):
        return NEARBY if said.nearby else TITLES
    return None


def _is_private(name: str, ability) -> bool:
    """Only the person sees it. A line of the memory is no such thing, because it goes with every later question."""
    return ability.own and name != "memory.add"


def _is_meant(app, said: Said, step: dict) -> bool:
    """Whether the person has spoken of this item, or of something new with such a name, in any words."""
    names = [] if is_new(step) else orders.names_of(app, step)
    return bool(said.opened) and Reader.item(step)[1] == said.opened or said.spoke_of(names or [step["text"]])


def _in_own_words(app, groups: list[tuple], draft: Draft, said: Said, free: bool) -> bool:
    """Whether the person has typed this change themselves, so that no text of others can have asked for it."""
    made = _made_before(app, draft.objective)
    for name, ability, steps in groups:
        steps = [] if name in DRAFTS else [s for s in steps if not s["quiet"]]
        private = _is_private(name, ability)
        new = [s for s in steps if is_new(s)]
        if new and not (private and (free or not said.foreign)) and not all(orders.in_own_words(said, s) for s in new):
            return False
        old = [
            s for s in steps if not is_new(s) and not s.get("already") and (s.get("item") or {}).get("id") not in made
        ]
        if private and not said.foreign and not _deletes(name):
            old = [s for s in old if orders.names_of(app, s)]  # all but the name of a chat or a file
        if (
            old
            and not orders.clear(app, said, [(name, old)], made)
            and (said.small or not all(orders.named(app, said, s) for s in old))
        ):
            return False
    return True


def _made_before(app, objective: str | None) -> set[str]:
    """The tickets that this same request has created, which "assign them to Ben" means."""
    rows = (
        app.db.rows("SELECT steps FROM plans WHERE objective_id=? AND person_id=?", objective, access.current().id)
        if objective
        else []
    )
    steps = [s for r in rows for s in json.loads(r["steps"]) if s["state"] == "done" and creates(s)]
    return {s["result"]["id"] for s in steps if s["result"].get("id")}
