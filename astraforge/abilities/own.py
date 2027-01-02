# SPDX-License-Identifier: AGPL-3.0-only
"""How changes to what belongs to one person are prepared: list, calendar, documents, tables, memory and bin."""

from __future__ import annotations

import datetime
import json
import re

from .. import access, sheets
from ..ai import LEVELS
from ..errors import AppError, Missing
from .base import BACK, SOME, Draft, day, plural, words_of
from .rules import NAMES


def todo(d: Draft, q: dict) -> None:
    given = q.get("tasks") or q.get("items") or [q]
    for t in given if isinstance(given, list) else [given]:
        t = t if isinstance(t, dict) else {"text": t}
        text, due = words_of(t, "text", "title", "task", "name")[:500], day(t.get("due") or t.get("date"))
        if not text:
            raise Missing(
                "Each task needs a text.",
                "What should I put on your list? You can add a day, such as “Send the report by Friday”.",
            )
        d.add(
            text,
            "POST",
            "/api/todos",
            {"text": text, "due": due},
            fields=[["Until", None, due]] if due else [],
            back=["DELETE", "/api/todos/$id", {}],
        )
    d.title = f"Add {plural(len(d.steps), 'task')} to your own list"
    d.label = "Add to my list"


def change_todo(d: Draft, q: dict) -> None:
    """Text, day, or ticked off."""
    wanted = {
        **(q["set"] if isinstance(q.get("set"), dict) else {}),
        **{k: q[k] for k in ("due", "done", "new_text") if k in q},
    }
    if q.get("items", q.get("item")) and q.get("text"):
        wanted.setdefault("text", q["text"])
    if "new_text" in wanted:
        wanted["text"] = wanted.pop("new_text")
    for t in d.mine("todo", q, "text", "title", "task", "name"):
        old = {"text": t["text"], "due": t["due"], "done": t["done"] is not None}
        new = {
            **old,
            **({"text": " ".join(str(wanted["text"]).split())[:500] or t["text"]} if "text" in wanted else {}),
            **({"due": day(wanted["due"])} if "due" in wanted else {}),
            **({"done": wanted["done"] not in (False, "false", "no", 0, None)} if "done" in wanted else {}),
        }
        shown = [
            [
                n,
                old[k] if k != "done" else ("done" if old[k] else "open"),
                new[k] if k != "done" else ("done" if new[k] else "open"),
            ]
            for n, k in (("Text", "text"), ("Until", "due"), ("State", "done"))
            if new[k] != old[k]
        ]
        if shown:
            at = d.add(
                t["text"],
                "PUT",
                f"/api/todos/{t['id']}",
                {k: new[k] for k in new if new[k] != old[k]},
                ["todo", t["id"]],
                shown,
                d.app.plans.now("todo", t["id"]),
                ["PUT", f"/api/todos/{t['id']}", {k: old[k] for k in old if new[k] != old[k]}],
            )
            if (
                new["done"]
                and not old["done"]
                and t["kind"] == "ticket"
                and d.app.db.one("SELECT 1 AS ok FROM tasks WHERE id=? AND stage<3", t["record"])
            ):
                d.steps[at]["note"] = "Its ticket stays open."
    if not d.steps:
        raise AppError("It is like that already." if wanted else "Say what changes: text, due or done.")
    off = all(s["request"][2] == {"done": True} for s in d.steps)
    d.title = d.label = (
        f"Tick off {plural(len(d.steps), 'task')}" if off else f"Change {plural(len(d.steps), 'task')} on your list"
    )


def remove_todo(d: Draft, q: dict) -> None:
    for t in d.mine("todo", q, "text", "title", "task", "name"):
        d.add(
            t["text"],
            "DELETE",
            f"/api/todos/{t['id']}",
            {},
            ["todo", t["id"]],
            check=d.app.plans.now("todo", t["id"]),
            back=BACK,
        )
    if not d.steps:
        raise AppError("The list is empty.")
    d.title, d.label = f"Move {plural(len(d.steps), 'task')} of your list to the bin", "Move to the bin"


def _memory(d: Draft, q: dict, *names: str) -> dict:
    words, rows = (
        words_of(q, *names).lower().split(),
        d.app.db.rows("SELECT * FROM memories WHERE person_id=? ORDER BY created", access.current().id),
    )
    fits = [r for r in rows if r["text"].lower() == " ".join(words)] or [
        r for r in rows if words and all(w in r["text"].lower() for w in words)
    ]
    if len(fits) != 1:
        raise AppError(
            "Name one line of what is remembered, in its own words. "
            + (
                "These lines are there: " + " / ".join(r["text"] for r in rows[:20])
                if rows
                else "Nothing is remembered yet."
            )
        )
    return fits[0]


def forget(d: Draft, q: dict) -> None:
    found = _memory(d, q, "text", "item", "line")
    d.add(
        found["text"],
        "DELETE",
        f"/api/memories/{found['id']}",
        {},
        check=d.app.plans.now("memory", found["id"]),
        back=["POST", "/api/memories", {"text": found["text"]}],
    )
    d.title, d.label = "Forget this about you", "Forget it"


def change_memory(d: Draft, q: dict) -> None:
    found, text = _memory(d, q, "text", "item", "line"), " ".join(str(q.get("to") or "").split())[:300]
    if not text:
        raise Missing("Say what it should be, in to.", f"What should I remember instead of “{found['text']}”?")
    d.add(
        found["text"],
        "PUT",
        f"/api/memories/{found['id']}",
        {"text": text},
        fields=[["Text", found["text"], text]],
        check=d.app.plans.now("memory", found["id"]),
        back=["PUT", f"/api/memories/{found['id']}", {"text": found["text"]}],
    )
    d.title = d.label = "Change what is remembered"


def remove_made(d: Draft, q: dict) -> None:
    given = q.get("items", q.get("item"))
    for i in dict.fromkeys(d.one(v, "made") for v in (given if isinstance(given, list) else [given])):
        row = d.app.db.one("SELECT title,kind,person_id,shared FROM made WHERE id=?", i)
        if row["person_id"] != access.current().id:
            raise AppError(f"“{row['title']}” belongs to someone else.")
        at = d.add(
            row["title"], "DELETE", f"/api/made/{i}", {}, ["made", i], check=d.app.plans.now("made", i), back=BACK
        )
        if row["shared"]:
            d.steps[at]["note"] = "The team sees it no longer."
    d.title, d.label = (
        f"Move {plural(len(d.steps), 'document or view') if len(d.steps) == 1 else str(len(d.steps)) + ' documents and views'} to the bin",
        "Move to the bin",
    )


def _own_made(d: Draft, q: dict, *kinds: str) -> dict:
    """A document or a table of this person, by its number or by words of its title that fit to exactly one."""
    given = q.get("item", q.get("items"))
    given = given[0] if isinstance(given, list) and len(given) == 1 else given
    if str(given or "").strip("[] ").isdigit() or re.fullmatch("made:[0-9a-f]{32}", str(given or "").strip()):
        found = d.app.day.open(d.one(given, "made"))
    else:
        words = str(given or words_of(q, "title", "name")).lower().split()
        fits = [
            m for m in d.app.day.made() if m["kind"] in kinds and words and all(w in m["title"].lower() for w in words)
        ]
        if len(fits) != 1:
            raise Missing(
                "Name one of them by its number. Look at documents first."
                if not fits
                else "Several fit: " + ", ".join(m["title"] for m in fits[:6]),
                "Which document do you mean?",
            )
        found = d.app.day.open(fits[0]["id"])
    if not found["own"]:
        raise AppError(f"“{found['title']}” belongs to someone else.")
    if found["kind"] not in kinds:
        raise AppError(
            f"“{found['title']}” is a {'table. Use sheet.change' if found['kind'] == 'sheet' else 'document. Use document.change' if found['kind'] == 'document' else 'view. Change it with SHOW'}."
        )
    if found["shared"]:
        d.why = "Your team reads this, so look at the change first."
    return found


def _new_made(d: Draft, title: str, kind: str, content: dict, about: str) -> None:
    d.app.day._content(kind, content)  # says now what is wrong, and not only after a yes
    d.add(
        title,
        "POST",
        "/api/made",
        {"kind": kind, "title": title, "content": content, "conversation": d.conversation},
        fields=[["Length", None, about]],
        back=["DELETE", "/api/made/$id", {}],
    )
    d.steps[-1]["shows"] = kind
    d.title, d.label = f"Make the {'table' if kind == 'sheet' else 'document'} “{title}”", "Make it"


def _whole(q: dict) -> str:
    """A text with its lines."""
    return next(
        (q[k].strip() for k in ("text", "content", "markdown", "body") if isinstance(q.get(k), str) and q[k].strip()),
        "",
    )


def new_document(d: Draft, q: dict) -> None:
    text, title = _whole(q), words_of(q, "title", "name")[:160]
    if not text:
        raise Missing(
            "Write the whole text of the document in text, as Markdown.", "What should stand in the document?"
        )
    title = title or re.sub(r"[#*`]", "", text.split("\n")[0]).strip()[:80] or "Document"
    _new_made(d, title, "document", {"text": text}, f"{len(text.split()):,} words")


def change_document(d: Draft, q: dict) -> None:
    found, text, edits = _own_made(d, q, "document"), _whole(q), q.get("edits")
    new = found["content"]["text"]
    if isinstance(edits, list) and edits:
        for e in edits[:50]:
            old, then = str((e or {}).get("find") or ""), str((e or {}).get("replace") or "")
            if not old:
                new = new.rstrip() + "\n\n" + then
            elif new.count(old) != 1:
                raise AppError(
                    f"“{old[:80]}” stands in the document {new.count(old)} times. Each find must stand there exactly once. Look at the document first."
                )
            else:
                new = new.replace(old, then)
    elif text:
        new = text
    else:
        raise Missing(
            "Say what changes: edits, a list of {find, replace}, or the whole new text.",
            "What should I change in the document?",
        )
    title = words_of(q, "new_title")[:160] or found["title"]
    d.app.day._content("document", {"text": new})
    _changed_made(d, found, title, {"text": new}, _lines(found["content"]["text"], new))


def _changed_made(d: Draft, found: dict, title: str, content: dict, lines: list) -> None:
    d.add(
        found["title"],
        "PUT",
        f"/api/made/{found['id']}",
        {"title": title, "content": content, "version": found["version"]},
        ["made", found["id"]],
        [["Title", found["title"], title]] if title != found["title"] else [],
        check=d.app.plans.now("made", found["id"]),
        back=["POST", f"/api/made/{found['id']}/versions/{found['version']}", {}],
    )
    d.steps[-1]["diff"] = lines
    d.steps[-1]["shows"] = found["kind"]
    d.title, d.label = f"Change “{found['title']}”", "Change it"


def _lines(before: str, after: str) -> list[dict]:
    from ..github import diff

    return diff(before, after)[:400]


def new_sheet(d: Draft, q: dict) -> None:
    given = {k: q[k] for k in ("sheets", "rows") if k in q}
    if not given:
        raise Missing(
            'Give the table in rows, a list of rows, or in sheets, a list of {"name", "rows"}.',
            "What should stand in the table?",
        )
    content = sheets.check(given)
    title = words_of(q, "title", "name")[:160] or content["sheets"][0]["name"]
    rows = sum(len(s["rows"]) for s in content["sheets"])
    _new_made(
        d,
        title,
        "sheet",
        content,
        f"{plural(rows, 'row')}{' in ' + plural(len(content['sheets']), 'sheet') if len(content['sheets']) > 1 else ''}",
    )


def change_sheet(d: Draft, q: dict) -> None:
    found, cells = _own_made(d, q, "sheet"), q.get("cells")
    new = found["content"]
    if isinstance(cells, dict) and cells:
        new = sheets.change(new, cells)
    if isinstance(q.get("add_rows"), list):
        name = str(q.get("sheet") or new["sheets"][0]["name"]).lower()
        if name not in {s["name"].lower() for s in new["sheets"]}:
            raise AppError(
                "There is no sheet with that name. There are: " + ", ".join(s["name"] for s in new["sheets"]) + "."
            )
        new = sheets.check(
            {
                "sheets": [
                    {**s, "rows": [*s["rows"], *q["add_rows"]]} if s["name"].lower() == name else s
                    for s in new["sheets"]
                ]
            }
        )
    if q.get("sheets") or q.get("rows"):
        new = sheets.check({k: q[k] for k in ("sheets", "rows") if k in q})
    if new == found["content"]:
        raise Missing(
            'Say what changes: cells, such as {"B2": 5}, or add_rows, a list of rows, or the whole new sheets.',
            "What should I change in the table?",
        )
    _changed_made(
        d,
        found,
        words_of(q, "new_title")[:160] or found["title"],
        new,
        _lines(sheets.text(found["content"]), sheets.text(new)),
    )


def _binned(d: Draft, q: dict) -> list[dict]:
    """Things in the bin, by number, or by words that fit to exactly one."""
    given, there = q.get("items", q.get("item")), d.app.bin.list()
    found = []
    for v in given if isinstance(given, list) else [given or words_of(q, "text", "title", "name")]:
        if str(v).strip("[] ").isdigit():
            record = d.one(v, "binned")
            found += [b for b in there if b["id"] == record]
            continue
        words = str(v or "").lower().split()
        fits = [b for b in there if words and all(w in b["title"].lower() for w in words)]
        if len(fits) != 1:
            raise AppError(
                f"{len(fits) or 'Nothing'} in the bin {'fit' if len(fits) > 1 else 'fits'} to “{str(v)[:80]}”. Look at bin and use the number."
            )
        found += fits
    return list({b["id"]: b for b in found}.values())


def restore(d: Draft, q: dict) -> None:
    for b in _binned(d, q):
        d.add(
            b["title"],
            "POST",
            f"/api/bin/{b['id']}/restore",
            {},
            fields=[["Kind", None, b["kind_name"]]],
            check={"kind": "bin", "id": b["id"], "there": 1},
            team="" if b["own"] else d.app.places.open("binned", b["id"])["team"],
        )
    d.title, d.label = f"Bring {plural(len(d.steps), 'item')} back from the bin", "Bring back"


def empty(d: Draft, q: dict) -> None:
    for b in [b for b in d.app.bin.list() if b["own"]] if q.get("all") else _binned(d, q):
        d.add(b["title"], "DELETE", f"/api/bin/{b['id']}", {}, fields=[["Kind", None, b["kind_name"]]])
    if not d.steps:
        raise AppError("The bin holds nothing of this person.")
    d.title, d.label = f"Delete {plural(len(d.steps), 'item')} for good", "Delete for good"


def remember(d: Draft, q: dict) -> None:
    text = " ".join(str(q.get("text") or "").split())[:300]
    if not text:
        raise Missing("Say what to remember.", "What should I remember about you?")
    d.add(text, "POST", "/api/memories", {"text": text}, back=["DELETE", "/api/memories/$id", {}])
    d.title, d.label = "Remember this about you", "Remember it"


def _moment(value: str) -> datetime.datetime:
    try:
        return datetime.datetime.fromisoformat(value).replace(tzinfo=datetime.UTC)
    except ValueError:
        raise AppError(f"starts and ends are written like 2027-01-19T14:00, not like {value[:40]}.") from None


def _span(first: datetime.datetime, last: datetime.datetime) -> str:
    return f"{first:%A, %Y-%m-%d, %H:%M} to {last:{'%H:%M' if last.date() == first.date() else '%Y-%m-%d, %H:%M'}}"


def change_event(d: Draft, q: dict) -> None:
    """A new time keeps the length, and a new day keeps the time, when nothing else is said."""
    wanted = {
        **{k: v for k, v in q.items() if k not in ("do", "set", "item", "items", "kind_of_line")},
        **(q["set"] if isinstance(q.get("set"), dict) else {}),
    }
    if not q.get("items", q.get("item")):  # a title without a number says which event is meant
        for k in ("title", "name", "text", "summary"):
            wanted.pop(k, None)
        wanted |= {"title": q["new_title"]} if q.get("new_title") else {}
    for e in d.mine("event", q, "title", "name", "text", "summary"):
        if e["source"]:
            raise AppError(
                f"“{e['title']}” comes from another calendar, such as Outlook or Google, which AstraForge only reads. The person changes it there, and it changes here too."
            )
        first, last, begin, end = (
            d.at(e["starts"]),
            d.at(e["ends"]),
            words_of(wanted, "starts", "start", "when", "to"),
            words_of(wanted, "ends", "end"),
        )
        new_first = _moment(begin) if begin else first
        if begin and len(begin) <= 10:
            new_first = new_first.replace(hour=first.hour, minute=first.minute)
        new_last = _moment(end) if end else new_first + (last - first)
        if end and len(end) <= 10:
            new_last = new_last.replace(hour=last.hour, minute=last.minute)
        if str(wanted.get("minutes") or "").isdigit() and not end:
            new_last = new_first + datetime.timedelta(minutes=int(wanted["minutes"]))
        if new_last < new_first:
            raise AppError("It has to end after it starts.")
        old = {
            "title": e["title"],
            "starts": e["starts"],
            "ends": e["ends"],
            "place": e["place"],
            "people": json.loads(e["people"]),
        }
        new = {
            **old,
            "title": words_of(wanted, "title", "name")[:200] or e["title"],
            "starts": new_first.timestamp() - d.offset * 60,
            "ends": new_last.timestamp() - d.offset * 60,
        }
        if "place" in wanted:
            new["place"] = str(wanted["place"] or "")[:300]
        if isinstance(wanted.get("people"), list):
            new["people"] = [str(p)[:100] for p in wanted["people"]][:50]
        shown = [["Title", old["title"], new["title"]]] if new["title"] != old["title"] else []
        shown += (
            [["When", _span(first, last), _span(new_first, new_last)]]
            if (new["starts"], new["ends"]) != (old["starts"], old["ends"])
            else []
        )
        shown += [
            [n, a, b]
            for n, a, b in (
                ("Where", old["place"], new["place"]),
                ("With", ", ".join(old["people"]), ", ".join(new["people"])),
            )
            if a != b
        ]
        if not shown:
            continue
        at = d.add(
            e["title"],
            "PUT",
            f"/api/events/{e['id']}",
            {k: new[k] for k in new if new[k] != old[k]},
            ["event", e["id"]],
            shown,
            d.app.plans.now("event", e["id"]),
            ["PUT", f"/api/events/{e['id']}", {k: old[k] for k in old if new[k] != old[k]}],
        )
        if e["sent"]:
            d.add(
                "Send the change to the people who were invited",
                "POST",
                f"/api/calendar/events/{e['id']}/tell",
                {"what": "changed"},
                fields=[["To", None, ", ".join(new["people"])[:600]]],
            )
            d.why, d.undo = "This sends the change to the people who were invited.", SOME
        elif new["people"]:
            d.steps[at]["note"] = "The people in it are not told."
    if not d.steps:
        raise AppError(
            "It is like that already."
            if set(wanted)
            & {"starts", "start", "when", "to", "ends", "end", "minutes", "title", "name", "place", "people"}
            else "Say what changes: starts, ends, title, place or people."
        )
    events = [s for s in d.steps if s["item"]]
    moved = [s for s in events if any(f[0] == "When" for f in s["fields"])]
    d.title = (
        f"{'Move' if moved else 'Change'} “{events[0]['text']}”"
        + (f" to {next(f[2] for f in moved[0]['fields'] if f[0] == 'When')}" if moved else "")
        if len(events) == 1
        else f"Change {plural(len(events), 'event')}"
    )
    d.label = "Change and tell them" if d.why else "Change it"


def remove_event(d: Draft, q: dict) -> None:
    for e in d.mine("event", q, "title", "name", "text", "summary"):
        if e["source"]:
            raise AppError(
                f"“{e['title']}” comes from another calendar, such as Outlook or Google, which AstraForge only reads. The person removes it there, and it goes here too."
            )
        if e["sent"]:
            d.add(
                "Tell the people who were invited that it does not take place",
                "POST",
                f"/api/calendar/events/{e['id']}/tell",
                {"what": "cancelled"},
                fields=[["To", None, ", ".join(json.loads(e["people"]))[:600]]],
            )
            d.why, d.undo = "This tells the people who were invited.", SOME
        at = d.add(
            e["title"],
            "DELETE",
            f"/api/events/{e['id']}",
            {},
            ["event", e["id"]],
            [["When", None, _span(d.at(e["starts"]), d.at(e["ends"]))]],
            d.app.plans.now("event", e["id"]),
            BACK,
        )
        if not e["sent"] and json.loads(e["people"]):
            d.steps[at]["note"] = "The people in it are not told."
    events = [s for s in d.steps if s["item"]]
    d.title = (
        f"Move “{events[0]['text']}” to the bin"
        if len(events) == 1
        else f"Move {plural(len(events), 'event')} to the bin"
    )
    d.label = "Take it back and tell them" if d.why else "Move to the bin"


def event(d: Draft, q: dict) -> None:
    title, begin, end = (
        words_of(q, "title", "name", "text", "summary")[:200],
        words_of(q, "starts", "start", "when"),
        words_of(q, "ends", "end"),
    )
    if not title or not begin:
        lacks = " and ".join(
            w for w, there in (("a title", title), ("starts, like 2027-01-19T14:00", begin)) if not there
        )
        raise Missing(
            f"An event needs {lacks}.",
            "What should I put into your calendar, and when does it start? For example: “Dentist, tomorrow at 10:00”."
            if not title
            else f"When does “{title}” start? For example: “tomorrow at 10:00”.",
        )
    first = _moment(begin)
    last = _moment(end) if end else first + datetime.timedelta(minutes=30)
    if len(begin) <= 10:
        raise Missing("The time of day is missing.", f"At what time does “{title}” start?")
    starts, ends = (t.timestamp() - d.offset * 60 for t in (first, last))
    people = [str(p)[:100] for p in q.get("people") or []][:50] if isinstance(q.get("people") or [], list) else []
    d.add(
        title,
        "POST",
        "/api/events",
        {"title": title, "starts": starts, "ends": ends, "people": people, "place": str(q.get("place") or "")[:300]},
        fields=[["When", None, _span(first, last)], *([["With", None, ", ".join(people)]] if people else [])],
        back=["DELETE", "/api/events/$id", {}],
    )
    d.title, d.label = f"Put “{title}” into your calendar", "Add it"


def share_made(d: Draft, q: dict) -> None:
    """Gives the people of a team the link to an own document, table or view."""
    found = d.among(d.app.day.made(), words_of(q, "item", "title"), "document", "title")
    teams = [t for t in d.app.people.structure()["teams"] if access.current().can("work.edit", t["id"])]
    team = d.among(teams, words_of(q, "team"), "team")
    path = f"/api/made/{found['id']}/share"
    d.add(
        found["title"],
        "POST",
        path,
        {"team": team["id"]},
        ["made", found["id"]],
        [["Open for", "only you", team["name"]]],
        back=["POST", path, {"team": ""}],
    )
    d.title = d.label = f"Share “{found['title']}” with {team['name']}"


DAY = {
    "from": "The day starts",
    "to": "The day ends",
    "suggestions": "Suggestions",
    "sentence": "The sentence on the home page",
    "level": "What the AI may do by itself",
}


def day_settings(d: Draft, q: dict) -> None:
    """The own day and home page. The AI can lower what it may do by itself, and only the person raises it, in the settings."""
    old, wanted = d.app.day.settings(), {k: q[k] for k in DAY if k in q}
    if "level" in wanted and wanted["level"] not in LEVELS:
        raise AppError(f"level is one of {', '.join(LEVELS)}.")
    if "level" in wanted and LEVELS.index(wanted["level"]) > LEVELS.index(old["level"]):
        raise AppError("Only the person lets the AI do more by itself, in Settings, Your day.")
    new = {**old, **wanted}
    show = lambda k, v: f"{int(v):02}:00" if k in ("from", "to") else NAMES[v] if k == "level" else "on" if v else "off"
    shown = [[DAY[k], show(k, old[k]), show(k, new[k])] for k in wanted if new[k] != old[k]]
    if not shown:
        raise AppError(f"Say what changes: {', '.join(DAY)}.")
    d.add(
        "Your day",
        "PUT",
        "/api/day/settings",
        wanted,
        fields=shown,
        back=["PUT", "/api/day/settings", {k: old[k] for k in wanted}],
    )
    d.title = d.label = "Change your day"


def feedback(d: Draft, q: dict) -> None:
    title, text = words_of(q, "title")[:200], words_of(q, "text")[:5000]
    if not title:
        raise Missing("It needs a title.", "What should be better, in a few words?")
    d.add(
        title,
        "POST",
        "/api/feedback",
        {"title": title, "text": text, "kind": str(q.get("kind") or "idea")},
        fields=[["Details", None, text]] if text else [],
    )
    d.title, d.label = "Send feedback about AstraForge", "Send it"


def name_chat(d: Draft, q: dict) -> None:
    if not d.conversation:
        raise AppError("There is no conversation to name.")
    name = words_of(q, "name", "title")[:120]
    if not name:
        raise Missing("It needs a name.", "What should this chat be called?")
    path, now = f"/api/conversations/{d.conversation}", d.app.chat.get(d.conversation)["title"]
    d.add(name, "PUT", path, {"title": name}, fields=[["Name", now, name]], back=["PUT", path, {"title": now}])
    d.title = d.label = f"Call this chat “{name}”"


def file_chat(d: Draft, q: dict) -> None:
    """Puts this chat into a folder. A folder that is not there yet is made."""
    if not d.conversation:
        raise AppError("There is no conversation to put away.")
    name = words_of(q, "folder", "name", "to")[:80]
    if not name:
        raise Missing("Which folder?", "Into which folder should this chat go?")
    path, now = f"/api/conversations/{d.conversation}", d.app.chat.get(d.conversation)["folder_id"]
    folder = next((f["id"] for f in d.app.chat.folders() if f["name"].casefold() == name.casefold()), None)
    if not folder:
        folder = {"$step": d.add(f"The folder {name}", "POST", "/api/folders", {"name": name})}
    d.add("This chat", "PUT", path, {"folder": folder}, back=["PUT", path, {"folder": now}])
    d.title = d.label = f"Put this chat into the folder {name}"


def _file(d: Draft, q: dict) -> dict:
    return d.among(d.app.files.list(), words_of(q, "file", "item"), "file")


def name_file(d: Draft, q: dict) -> None:
    file, name = _file(d, q), words_of(q, "name", "to")[:150]
    if not name:
        raise Missing("It needs a name.", f"What should {file['name']} be called?")
    path = f"/api/my-files/{file['id']}"
    d.add(
        file["name"],
        "PUT",
        path,
        {"name": name},
        fields=[["Name", file["name"], name]],
        back=["PUT", path, {"name": file["name"]}],
    )
    d.title = d.label = f"Rename {file['name']}"


def remove_file(d: Draft, q: dict) -> None:
    file = _file(d, q)
    d.add(file["name"], "DELETE", f"/api/my-files/{file['id']}", {})
    d.title = d.label = f"Delete {file['name']}"
