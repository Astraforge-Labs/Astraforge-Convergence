# SPDX-License-Identifier: AGPL-3.0-only
"""What the chat can do with duties, steps and audits. Each change waits for a yes, because others see it or it is evidence."""

from __future__ import annotations

from ... import access
from ...abilities import Ability
from ...abilities.base import Draft, day, words_of
from ...errors import AppError, Missing

KEPT = "This is kept as evidence."


def _team(d: Draft, right: str, wanted: str = "") -> dict:
    """The team that is meant, out of those in which the person holds the right."""
    me = access.current()
    return d.among([t for t in d.app.people.structure()["teams"] if me.can(right, t["id"])], wanted, "team")


def _person(d: Draft, team: str, wanted: str) -> dict:
    return d.among(d.app.people.who_can("app.use", team), wanted, "person")


def done(d: Draft, q: dict) -> None:
    """A duty that was done is evidence, so it needs the words of the person and their yes."""
    duties = [x for x in d.app.part("duties").duties.page()["duties"] if x["own"]]
    duty, note = d.among(duties, q.get("duty"), "duty", "title"), str(q.get("note") or "").strip()
    if not note:
        raise Missing("It needs a note.", f"What did you do for “{duty['title']}”, and what came out?")
    d.add(
        duty["title"], "POST", f"/api/duties/{duty['id']}/done", {"note": note}, fields=[["What was done", None, note]]
    )
    d.title, d.label = f"“{duty['title']}” is done", "Keep it"


def add(d: Draft, q: dict) -> None:
    title = words_of(q, "title", "duty", "text")[:160]
    if not title:
        raise Missing("It needs a title.", "What has to be done again and again?")
    every = str(q.get("every") or "0")
    if not every.isdigit() or int(every) > 1100:
        raise AppError("every is a number of days, such as 90. 0 means once.")
    team = _team(d, "access.review", words_of(q, "team"))
    owner = _person(d, team["id"], words_of(q, "owner")) if words_of(q, "owner") else None
    first = day(q.get("next"))
    d.add(
        title,
        "POST",
        "/api/duties",
        {"team": team["id"], "title": title, "every": int(every), "next": first, "owner": owner and owner["id"]},
        fields=[
            ["Comes back", None, f"every {every} days" if int(every) else "once"],
            *([["First on", None, first]] if first else []),
            ["Owner", None, owner["name"] if owner else access.current().name],
        ],
        back=["DELETE", "/api/duties/$id", {}],
        team=team["id"],
    )
    d.title, d.label = f"Add a duty to {team['name']}", "Add it"


def begin(d: Draft, q: dict) -> None:
    """The steps for somebody who starts or leaves. They come from a plan that the team has written before."""
    plans = d.app.part("duties").lists.page()["plans"]
    plan, name, first = d.among(plans, words_of(q, "plan"), "plan"), words_of(q, "person", "name"), day(q.get("day"))
    if not name:
        raise Missing("The name is missing.", "Who starts or leaves, and on which day?")
    d.add(
        f"{plan['name']} for {name}",
        "POST",
        "/api/step-lists",
        {"plan": plan["id"], "name": name, "day": first},
        fields=[["Day", None, first or "today"]],
    )
    d.title, d.label = f"Start the steps for {name}", "Start them"


def step(d: Draft, q: dict) -> None:
    found = d.among(d.app.part("duties").duties.page()["steps"], words_of(q, "step", "title", "item"), "step", "title")
    path = f"/api/steps/{found['id']}/done"
    d.new.append(words_of(q, "step", "title", "item") or found["title"])
    d.add(found["title"], "POST", path, {"done": True}, back=["POST", path, {"done": False}])
    d.title = d.label = f"“{found['title']}” is done"


def answer(d: Draft, q: dict) -> None:
    questions = d.app.part("duties").duties.page()["questions"]
    found, text = d.among(questions, words_of(q, "question", "item"), "question", "title"), str(q.get("text") or "")
    if not text.strip():
        raise Missing("The answer is missing.", f"What should I answer to “{found['title']}”?")
    path = f"/api/audit-items/{found['id']}/answer"
    d.add(found["title"], "POST", path, {"text": text.strip()}, fields=[["Answer", None, text.strip()]])
    d.title, d.label = f"Answer a question of the audit {found['audit']}", "Send it"


def audit(d: Draft, q: dict) -> None:
    title, starts, ends = words_of(q, "title", "name")[:160], day(q.get("starts")), day(q.get("ends"))
    if not title or not starts or not ends:
        raise Missing("An audit needs a title and a time.", "What is the audit called, and which time does it cover?")
    team = _team(d, "evidence.export", words_of(q, "team"))
    body = {"title": title, "starts": starts, "ends": ends, "scope": str(q.get("scope") or ""), "team": team["id"]}
    d.add(title, "POST", "/api/audits", body, fields=[["Time", None, f"{starts} to {ends}"]], team=team["id"])
    d.title, d.label = f"Start the audit {title}", "Start it"


def ask(d: Draft, q: dict) -> None:
    open_ = [a for a in d.app.part("duties").audits.page()["audits"] if not a["finished"]]
    found, text = d.among(open_, words_of(q, "audit"), "audit", "title"), str(q.get("text") or "").strip()[:2000]
    if not text:
        raise Missing("The question is missing.", "What do you want to ask?")
    if found["team"] == access.EVERYWHERE:
        raise AppError("An audit of the whole company asks its questions on its own page.")
    person = _person(d, found["team"], words_of(q, "to", "person"))
    path = f"/api/audits/{found['id']}/questions"
    d.add(person["name"], "POST", path, {"text": text, "person": person["id"]}, fields=[["Question", None, text]])
    d.title, d.label = f"Ask {person['name']} a question for {found['title']}", "Send it"


ABILITIES = {
    "duty.done": Ability(
        "Say that an own duty was done",
        "app.use",
        "duty (its title), note (what was done and what came out, in the words of the person)",
        done,
        "This cannot be undone.",
        KEPT,
        says="duty done did finished checked reviewed complete",
    ),
    "duty.add": Ability(
        "Add a duty that comes back",
        "access.review",
        "title, every (days between two times, 0 for once), next (the first day), owner (a name), team",
        add,
        asks="The owner is told.",
        says="duty add create make remind every review test again",
    ),
    "steps.start": Ability(
        "Start the steps for somebody who joins or leaves",
        "team.manage",
        "plan (its name), person (the name), day",
        begin,
        "You can remove the list in Duties and audits. Who was told has read it already.",
        "Several people are told what to do.",
        says="join joins joiner leave leaves leaver start starts begin onboard offboard steps new",
    ),
    "step.done": Ability(
        "Tick off an own step for a joiner or leaver",
        "app.use",
        "step (its title)",
        step,
        light=True,
        says="step done did finished complete tick",
    ),
    "audit.answer": Ability(
        "Answer a question of an auditor",
        "app.use",
        "question (some words of it), text (the answer, in the words of the person)",
        answer,
        "You can answer again until the audit is finished.",
        KEPT,
        says="answer reply say tell audit question write",
    ),
    "audit.start": Ability(
        "Start an audit",
        "evidence.export",
        "title, starts, ends (the time it covers), scope, team",
        audit,
        "An audit stays. Finish it when it is not needed.",
        KEPT,
        says="audit start add create new make begin",
    ),
    "audit.ask": Ability(
        "Ask somebody a question for an audit",
        "evidence.export",
        "audit (its title), to (the name of a person), text",
        ask,
        "This cannot be undone.",
        "This person is asked in your name.",
        says="ask question audit send",
    ),
}
