# SPDX-License-Identifier: AGPL-3.0-only
"""Asks a real model the sentences of `tests/sentences.py`, and shows how well it understands people.

    python tools/try_model.py                       40 sentences with the first model of your AstraForge
    python tools/try_model.py --model "GPT" --all   every sentence with the model of this name

The model and its key come from your own AstraForge. The work does not: each run fills a new, empty copy with invented tickets, and
removes it at the end, so nothing of yours is changed. The questions use your plan or your key, as if you had typed them.
"""

from __future__ import annotations

import argparse
import datetime
import json
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from astraforge import access
from astraforge.errors import AppError, UsageLimit
from astraforge.server import App
from tests.sentences import INTENTS

TODAY = datetime.datetime.now(datetime.UTC).date()
DAYS = {
    "{tomorrow}": (TODAY + datetime.timedelta(days=1)).isoformat(),
    "{friday}": (TODAY + datetime.timedelta(days=(4 - TODAY.weekday()) % 7 or 7)).isoformat(),
}


def fill(app) -> None:
    """The work that the sentences speak of."""
    day = app.day
    for text in ("Buy milk", "Send the report", "Call Ravi"):
        day.add({"text": text})
    start = datetime.datetime.fromisoformat(DAYS["{tomorrow}"] + "T10:00+00:00").timestamp()
    day.add_event({"title": "Review call", "starts": start, "ends": start + 1800})
    day.keep({"kind": "document", "title": "Offer", "content": {"text": "Hello"}})
    project = app.projects.create({"name": "Payments", "code": "PAY"})["id"]
    titles = ("Card payments", "Refunds", "Fix totals", "Write a test", "Old work")
    for title in (*titles, "Fix login", "Move to Azure", "Pay invoices"):
        app.projects.add_task(project, {"title": title})
    sprint = {"name": "Sprint 1", "goal": "", "starts": DAYS["{friday}"], "ends": DAYS["{friday}"]}
    app.request("POST", f"/api/projects/{project}/sprints", sprint)


def steps(app, plan: str) -> set[str]:
    """What a plan does to which item. The words of something new may differ."""
    row = app.db.one("SELECT steps FROM plans WHERE id=?", plan)
    found = set()
    for step in json.loads(row["steps"]):
        method, path, body = step["request"]
        if not step["quiet"]:
            keys = ("state", "sprint", "sprint_id", "owner", "priority", "due", "other") if step["item"] else ()
            found.add(
                json.dumps([method, path, {k: body[k] for k in keys if body.get(k)}], sort_keys=True, default=str)
            )
    return found


def ask(app, model: str, intent: dict, text: str) -> tuple[bool, str]:
    """Whether the model proposed the change that is meant, and what it did or said instead."""
    line = json.dumps(intent["do"])
    for name, date in DAYS.items():
        line = line.replace(name, date)
    first = app.looks["documents"].find(app, {"text": "Offer"})[0][0]
    wanted = steps(app, app.plans.prepare(json.loads(line), {1: ["made", first.id, "", ""]})["id"])
    talk, plans, words = app.chat.create(model)["id"], [], ""
    for event in app.chat.send(talk, model, text):
        if event["type"] == "limit":
            raise UsageLimit(event["message"], event["reset_at"])
        if event["type"] == "plan":
            plans.append(event["plan"])
        words = "" if event["type"] == "again" else words + event.get("text", "")
    did = set().union(*(steps(app, p["id"]) for p in plans)) if plans else set()
    for plan in reversed(plans):
        if app.plans.get(plan["id"])["can_undo"]:
            app.plans.undo(plan["id"])
    return wanted <= did, "; ".join(p["title"] for p in plans) or words[:160]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--model", default="", help="a part of the name of the model")
    parser.add_argument("--all", action="store_true", help="every sentence, and not 40 of them")
    parser.add_argument("--data", type=Path, help="the data folder of your AstraForge, when it is not the usual one")
    args = parser.parse_args()
    real = App(args.data)
    with access.acting_as(access.LOCAL_PERSON), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        fits = [m for m in real.models.list() if args.model.casefold() in m["name"].casefold()]
        if not fits:
            print("There is no such model. Add one in AstraForge first, in Set up, AI models.")
            return 1
        row, trial = real.models.get(fits[0]["id"]), App(Path(folder))
        fill(trial)
        copy = {"provider": "custom", "name": row["name"], "model": row["model"], "key": "none"}
        copy |= {k: row[k] for k in ("context", "max_output", "autonomy")}
        model = trial.models.add({**copy, "base_url": "https://example.com/v1"})["id"]
        trial.models.talk = lambda m, *rest, **more: real.models.talk(row, *rest, **more)
        sentences = [(i, text) for i in INTENTS if i.get("alone", True) for text in i["says"]]
        if not args.all:
            sentences = random.Random(1).sample(sentences, 40)
        print(f"{row['name']}: {len(sentences)} sentences. Ctrl C stops.\n")
        good, missed, started = 0, [], time.time()
        for n, (intent, text) in enumerate(sentences, 1):
            try:
                right, did = ask(trial, model, intent, text)
            except UsageLimit as exc:
                print(f"\nStopped: {exc}")
                break
            except AppError as exc:
                right, did = False, str(exc)
            good += right
            if not right:
                missed.append((text, intent["do"]["do"], did))
            print(f"{n:4} {'ok    ' if right else 'MISSED'} {text}")
        else:
            n += 1
        asked = n - 1
        print(f"\n{good} of {asked} understood, in {round(time.time() - started)} seconds.")
        for text, meant, did in missed:
            print(f"\n  {text}\n    meant: {meant}\n    got:   {did}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
