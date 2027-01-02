# SPDX-License-Identifier: AGPL-3.0-only
"""What the AI may do, what needs a yes first, and how it is taken back.

The model names an ability and what it should do. This file turns that into a plan: exact requests to AstraForge, with the
items, the old and the new values, and the version of each item. Fixed rules in `rules.py` decide, and never the model, whether the
plan starts at once or waits for the yes of the person.

Every item is read again before it is changed or taken back. One that changed in the meantime is left alone. Each request runs
through the same door as a click, with the rights that the person has at that moment, so the AI can never do more than the person.
"""

from __future__ import annotations

import hashlib
import json
import re
import time

from .. import access, coding
from ..ai import STOPPED
from ..db import new_id
from ..errors import AppError, Conflict, Forbidden, NotFound
from ..history import log
from ..objectives import may_count, once
from . import rules
from .base import (
    AT_ONCE,
    BATCH_ACTIONS,
    BATCH_SAFE,
    CAN,
    GONE,
    LIFE,
    MOST,
    RESCUE,
    SHORT,
    Ability,
    Draft,
    Said,
    day,
    plural,
)
from .catalog import ABILITIES, ALSO

# what an item looks like, by kind. A change is taken back only while this is what the change has left
MARKS = {
    "ticket": "SELECT version FROM tasks WHERE id=?",
    "todo": "SELECT text,due,CASE WHEN done IS NULL THEN 0 ELSE 1 END AS done FROM todos WHERE id=?",
    "event": "SELECT title,starts,ends,place,people FROM events WHERE id=?",
    "memory": "SELECT text FROM memories WHERE id=?",
    "sprint": "SELECT name,goal,starts,ends,people,state FROM sprints WHERE id=?",
    "comment": "SELECT text FROM comments WHERE id=?",
    "need": "SELECT other_task FROM task_needs WHERE id=?",
    "project": "SELECT (SELECT count(*) FROM tasks t WHERE t.project_id=p.id) AS tickets FROM projects p WHERE p.id=?",
    "settings": "SELECT name,code,design FROM projects WHERE id=?",
    "applications": "SELECT name,description,owner,importance,sensitivity,stage FROM applications WHERE id=?",
    "made": "SELECT version FROM made WHERE id=?",
}


class Plans:
    def __init__(self, app):
        self.app, self.db, self.abilities = app, app.db, dict(ABILITIES)  # a module may add its own ability in `start`
        app.jobs.handlers["plan"] = lambda payload, job: self._run(
            payload["plan"], bool(payload.get("back")), bool(payload.get("all"))
        )
        app.jobs.every("plans.clean", 86400, lambda payload, job: self._clean())

    def able(self) -> list[str]:
        """What this person may do through the AI. Their own rights always count too."""
        me = access.current()
        if self.app.models.control.stopped():
            return []
        return [n for n, a in self.abilities.items() if self._may(me, a)]

    @staticmethod
    def _may(me: access.Actor, ability: Ability) -> bool:
        """The right "ai.change" is about work that others share. What belongs to the person needs no more than the chat itself."""
        return me.can(ability.right) and (ability.own or me.can("ai.change"))

    def _may_change(self, said: Said | None) -> None:
        level, who = rules.level(self.app, said.autonomy if said else "")
        if said:
            said.level, said.level_of = level, who
        if level == "look":
            raise Forbidden(rules.LOOKS[who])

    # -- making ---------------------------------------------------------------------------
    def prepare(
        self,
        data: dict,
        known: dict | None = None,
        offset: int = 0,
        conversation: str | None = None,
        life: int = LIFE,
        source: str = "",
        said: Said | None = None,
        *,
        import_file: str | None = None,
        objective: str | None = None,
        note: str = "",
    ) -> dict:
        """With `said`, what the person asked for in the chat, small changes start at once. Everything else waits for the yes."""
        name = str(data.get("do")).strip()
        if name == "plan.batch":
            return self._batch(data, known, offset, conversation, life, source, objective=objective, said=said)
        if name == "plan.import_checklist":
            return self._import_checklist(data, known, offset, conversation, life, source, objective=objective)

        name = name if name in self.abilities else ALSO.get(name.lower().replace(" ", "_"), "")
        ability = self.abilities.get(name)
        if self.app.models.control.stopped():
            raise AppError(STOPPED)
        self._may_change(said)
        if not access.current().can("ai.change") and not (ability and ability.own):
            raise Forbidden(
                "Your role lets you ask the AI, but not change anything through it. You can make this change yourself in the tab."
            )
        if not ability or not access.current().can(ability.right):
            raise NotFound(
                "That is not possible here, or this person may not do it. AstraForge has these: "
                + ", ".join(self.able())
                + "."
            )
        draft = Draft(self.app, known or {})
        draft.offset, draft.undo, draft.conversation = offset, ability.undo, conversation
        draft.import_file, draft.objective = import_file, objective
        ability.prepare(draft, data)
        if name == "list.remove" and data.get("all"):
            draft.why = f"This deletes {len(draft.steps)} items, so look at them first."
        same = {json.dumps(s["request"], sort_keys=True) for s in draft.steps}
        if said and said.done >= same:  # a model that repeats itself does not do it twice
            raise AppError("This was done already in this answer. Do not write it again, and say that it is done.")
        why = note or rules.why(self.app, [(name, ability, draft.steps)], draft, said)
        if said and why is not None and self._join(said.waiting.get(name, ""), ability, draft, why, objective):
            return self.get(said.waiting[name])
        plan, now = new_id(), time.time()
        with self.db.write() as db:
            self._once(db, objective, draft.steps)
            db.execute(
                "INSERT INTO plans(id,person_id,conversation_id,title,label,undo,steps,status,slow,source,created,expires,why,direct,objective_id) VALUES(?,?,?,?,?,?,?,'waiting',?,?,?,?,?,?,?)",
                (
                    plan,
                    access.current().id,
                    conversation,
                    draft.title[:300],
                    draft.label[:80],
                    draft.undo,
                    json.dumps(draft.steps),
                    int(draft.slow),
                    source[:100],
                    now,
                    now + life,
                    why or "",
                    int(why is None),
                    objective,
                ),
            )
        if why is None:
            said.count, said.done = said.count + len(draft.steps), said.done | same
            self._start(plan, "plan.asked")
        elif said and not rules.deletes(name):  # each deletion keeps its own card, so that one too many can be refused
            said.waiting[name] = plan
        return self.get(plan)

    def _join(self, plan: str, ability: Ability, draft: Draft, why: str, objective: str | None) -> bool:
        """Puts more of the same into the plan of this answer that waits already, so that the person is asked once and not each time."""
        if not plan or any("needs" in s or '"$step"' in json.dumps(s["request"]) for s in draft.steps):
            return False
        with self.db.write() as db:
            self.db.lock(db, "plans", plan)
            row = self._row(db, plan)
            steps = json.loads(row["steps"])
            teams = {s["team"] for s in steps + draft.steps}
            if (
                row["status"] != "waiting"
                or (row["why"], row["undo"], bool(row["slow"])) != (why, draft.undo, draft.slow)
                or len(teams) > 1
                or len(steps) + len(draft.steps) > MOST
            ):
                return False
            if any(s["request"] == old["request"] for s in draft.steps for old in steps):
                raise AppError("This was prepared already in this answer. Do not write it again. It waits for the yes.")
            self._once(db, objective, draft.steps)
            steps += draft.steps
            count = sum(not s["quiet"] for s in steps)
            db.execute(
                "UPDATE plans SET steps=?,title=?,label=? WHERE id=?",
                (
                    json.dumps(steps),
                    (draft.several or ability.title + " ({})").format(count)[:300],
                    f"Yes to all {count}",
                    plan,
                ),
            )
        return True

    def _import_checklist(
        self,
        data: dict,
        known: dict | None,
        offset: int,
        conversation: str | None,
        life: int,
        source: str,
        objective: str | None = None,
    ) -> dict:
        """Turn an owned, visible spreadsheet into a reviewable project plan."""
        from .. import work_import

        if self.app.models.control.stopped():
            raise AppError(STOPPED)
        actor = access.current()
        if not all(actor.can(right) for right in ("ai.change", "work.manage", "work.edit")):
            raise Forbidden("You need permission to create a project and its tickets.")
        draft = Draft(self.app, known or {})
        record = draft.one(data.get("file"), "upload")
        meta = self.app.files.get(record)
        if meta["note"]:
            raise AppError("This file could not be read completely. Fix it before importing to avoid missing rows.")
        text = self.app.files.text(record)
        if meta["look"] == "xlsx":
            rows, notes = work_import.read_xlsx(text)
        elif meta["look"] == "text" and meta["name"].lower().endswith(".csv"):
            rows, notes = work_import.read_csv(text)
        else:
            raise AppError(
                "I can read a plan from an Excel or a CSV file. Save this one as Excel or CSV, and attach it again."
            )
        team = access.team_for_new("work.manage", None)
        if not actor.can("work.edit", team):
            raise Forbidden("You may not create tickets in that team.")
        self.app.projects.check_import(text, team)
        tickets, unknown = [], []
        people = {p["name"].casefold(): p["name"] for p in self.app.people.who_can("work.read", team)}
        for row in rows:
            safe = {}
            for field in ("title", "description", "phase"):
                value, hidden = self.app.careful.clean(row[field], team, None)
                safe[field] = value + (" [Sensitive data removed]" if hidden else "")
                if self.app.db.shared:
                    self.app.careful.share(safe[field], team, False)
            owner = people.get(row["owner"].casefold(), "")  # only an exact name, so that nobody gets work by a guess
            if row["owner"] and not owner:
                safe["description"] += f"\nOwner in the file: {row['owner']}"
                unknown.append(row["owner"])
            keep = {k: row[k] for k in ("priority", "state", "number", "points")}
            tickets.append({**safe, **keep, "due": day(row["due"]), "owner": owner})
        if unknown:
            names = list(dict.fromkeys(unknown))
            notes.append(f"Nobody here has the name {', '.join(names[:10])}, so these tickets have no owner yet.")
        ambiguous = sum(bool(r["date_note"]) for r in rows)
        if ambiguous:
            notes.append(f"{plural(ambiguous, 'date')} could not be read for sure. The tickets say which.")
        # Compiles the existing project creation and existing durable approval.
        # Do not take the model's claimed row count or execution instructions.
        name = str(data.get("name") or "").strip()[:80]
        plan_data = {"do": "project.create", "name": name, "code": data.get("code"), "tickets": tickets}
        about = " ".join([f"The file has {plural(len(rows), 'open row')}.", *notes])
        actions = [plan_data]
        if data.get("start") or data.get("end"):
            try:
                duration = int(data.get("sprint_days", 7))
                reminders = int(data.get("reminders", 0))
            except (TypeError, ValueError):
                raise AppError("Sprint length and reminder count must be whole numbers.") from None
            sprints, weekdays = work_import.schedule(tickets, day(data.get("start")), day(data.get("end")), duration)
            plan_data["sprints"] = sprints
            if not 0 <= reminders <= min(10, len(weekdays)):
                raise AppError("Choose at most 10 reminders, one per business day.")
            for i in range(reminders):
                date = weekdays[min(len(weekdays) - 1, (i + 1) * len(weekdays) // reminders - 1)]
                actions.append({"do": "calendar.add", "title": f"Review {name} checklist", "starts": f"{date}T09:00"})
        elif data.get("reminders"):
            raise AppError("Give a start and end date before scheduling reminders.")
        if data.get("personal_todo") is True:
            actions.append(
                {"do": "list.add", "tasks": [{"text": f"Review {name} checklist", "due": day(data.get("end"))}]}
            )
        plan_data["tickets"] = work_import.tree(tickets)
        track = None
        if data.get("track_goal") is True:
            if "goals" not in self.app.parts or not actor.can("goal.run", team):
                raise Forbidden(
                    "Project goals are unavailable to this person. Remove track_goal or ask an administrator."
                )
            track = {"title": f"Complete {name} checklist", "ends": day(data.get("end"))}
        return (
            self._batch(
                {"actions": actions},
                known,
                offset,
                conversation,
                life,
                source,
                depend_on_first=True,
                import_file=record,
                track_goal=track,
                objective=objective,
                note=about,
            )
            if len(actions) > 1 or track
            else self.prepare(
                plan_data,
                known,
                offset,
                conversation,
                life,
                source,
                said=None,
                import_file=record,
                objective=objective,
                note=about,
            )
        )

    def _batch(
        self,
        data: dict,
        known: dict | None,
        offset: int,
        conversation: str | None,
        life: int,
        source: str,
        depend_on_first: bool = False,
        *,
        import_file: str | None = None,
        track_goal: dict | None = None,
        objective: str | None = None,
        said: Said | None = None,
        note: str = "",
    ) -> dict:
        """Compile compatible reversible actions to one persistent plan.

        Children go through the same authorized ability preparers as single
        changes. No child is saved or executed until the entire preview is ready.
        Cross-action references are not accepted yet; nested project tickets
        use the existing server-generated step references.
        """
        if self.app.models.control.stopped():
            raise AppError(STOPPED)
        self._may_change(said)
        actions = data.get("actions")
        if not isinstance(actions, list) or not (1 if track_goal else 2) <= len(actions) <= BATCH_ACTIONS:
            raise AppError(f"A batch needs 2 to {BATCH_ACTIONS} actions.")
        draft = Draft(self.app, known or {})
        draft.offset, draft.conversation, draft.undo = offset, conversation, CAN
        draft.import_file, draft.objective = import_file, objective
        seen, groups = set(), []
        for action in actions:
            if not isinstance(action, dict):
                raise AppError("Each action in a batch must be an object.")
            name = str(action.get("do"))
            ability = self.abilities.get(name)
            if name not in BATCH_SAFE or not ability or not self._may(access.current(), ability):
                raise AppError("That action is not available in this batch. No changes were made.")
            if name == "ticket.change" and set(action.get("set") or {}) != {"owner"}:
                raise AppError("Only assignment is supported as a ticket change in a batch.")
            canonical = json.dumps(action, sort_keys=True)
            if canonical in seen or '"$step"' in canonical:
                raise AppError("A batch cannot repeat an action or supply internal step references.")
            seen.add(canonical)
            first = len(draft.steps)
            ability.prepare(draft, action)
            groups.append((name, ability, draft.steps[first:]))
            if depend_on_first and first:
                for step in draft.steps[first:]:
                    step["needs"] = [0]  # server-generated: project creation must succeed
            if len(draft.steps) == first:
                raise AppError("An action had nothing to do. No changes were made.")
            if name == "project.create" and action.get("tickets"):
                team = draft.steps[first]["team"]
                if not access.current().can("work.edit", team):
                    raise Forbidden("This person may not create tickets in that team.")
        requests = [json.dumps(s["request"], sort_keys=True) for s in draft.steps]
        if len(requests) != len(set(requests)):
            raise AppError("A batch cannot contain identical changes.")
        if len({s["team"] for s in draft.steps if s["team"]}) > 1:
            raise AppError("Choose one team for a creation batch. Personal work may be included.")
        draft.title = draft.label = "Create work"
        if track_goal:
            if not import_file or draft.steps[0]["request"][:2] != ["POST", "/api/projects"]:
                raise AppError("A tracked import goal needs a newly created project.")
            needs = [n for n, step in enumerate(draft.steps) if step["team"]]
            at = draft.add(
                track_goal["title"],
                "POST",
                "/api/goals",
                {**track_goal, "track_project": {"$step": 0}},
                fields=[
                    ["Completion", None, "All actual project tickets completed"],
                    ["Target date", None, track_goal["ends"] or "Not set"],
                ],
                team="",
            )
            draft.steps[at]["needs"] = needs
            draft.undo = "You can undo eligible project, ticket and calendar changes. The goal is a separate monitor; stop it in Goals if no longer needed."
            draft.title = draft.label = "Create work and track goal"
        why = note or rules.why(self.app, groups, draft, said)
        direct = why is None
        plan, now = new_id(), time.time()
        with self.db.write() as db:
            self._once(db, objective, draft.steps)
            db.execute(
                "INSERT INTO plans(id,person_id,conversation_id,title,label,undo,steps,status,slow,source,created,expires,why,direct,objective_id) VALUES(?,?,?,?,?,?,?,'waiting',?,?,?,?,?,?,?)",
                (
                    plan,
                    access.current().id,
                    conversation,
                    draft.title,
                    draft.label,
                    draft.undo,
                    json.dumps(draft.steps),
                    int(draft.slow),
                    source[:100],
                    now,
                    now + life,
                    why or "",
                    int(direct),
                    objective,
                ),
            )
        if direct:
            said.count += len(draft.steps)
            said.done |= set(requests)
            self._start(plan, "plan.asked")
        return self.get(plan)

    def _once(self, db, objective: str | None, steps: list[dict], plan: str = "") -> None:
        """Work of one request is done once, also when the model forgets that it has done it, or when two answers run at a time."""
        if not objective:
            return
        self.db.lock(db, "objectives", objective)
        if not db.execute(
            "SELECT 1 FROM objectives WHERE id=? AND person_id=?", (objective, access.current().id)
        ).fetchone():
            raise Conflict("This request does not exist any more. Ask again.")
        past = {
            key
            for row in db.execute(
                "SELECT id,steps,status,expires FROM plans WHERE objective_id=? AND person_id=?",
                (objective, access.current().id),
            )
            if row["id"] != plan
            and row["status"] not in ("refused", "undone")
            and not (row["status"] == "waiting" and row["expires"] < time.time())
            for s in json.loads(row["steps"])
            if may_count(s) and (not plan or s["state"])  # a plan that waits too does not keep this one from running
            for key in once(s)
        }
        if any(past & once(s) for s in steps):
            raise Conflict(
                "Some of this was already prepared or done for this request. Do not repeat it. Go on with what is missing."
            )

    def now(self, kind: str, record) -> dict:
        """A check for a step: this item has to look then as it looks now."""
        return {"kind": kind, "id": record, **(self._version({"kind": kind, "id": record}) or {})}

    def _row(self, db, plan: str):
        row = db.execute("SELECT * FROM plans WHERE id=? AND person_id=?", (plan, access.current().id)).fetchone()
        if not row:
            raise NotFound(GONE)
        return row

    def _shape(self, row) -> dict:
        steps = [s for s in json.loads(row["steps"]) if not s.get("quiet") or s["state"] in ("failed", "conflict")]
        states = [s["state"] for s in steps]
        status = "expired" if row["status"] == "waiting" and row["expires"] < time.time() else row["status"]
        return {
            **{k: row[k] for k in ("id", "title", "label", "undo", "expires", "source", "conversation_id", "why")},
            "direct": bool(row["direct"]),
            "status": status,
            "total": len(steps),
            "done": states.count("done"),
            "failed": sum(s in ("failed", "conflict") for s in states),
            "finished": sum(bool(s) and s != "started" for s in states)
            if status == "running"
            else sum(s in ("undone", "kept") for s in states),
            "can_undo": status in ("done", "stopped") and any(s["state"] == "done" and s["back"] for s in steps),
            "undo_until": self._undo_until(row, status),
            "can_force": status == "undone" and any(s["state"] == "kept" and s.get("again") for s in steps),
            "changes": [
                {
                    **{k: s[k] for k in ("text", "item", "fields", "state", "note")},
                    "url": s["result"].get("url", ""),
                    "diff": s.get("diff", []),
                    **self._made(s),
                }
                for s in steps
            ],
        }

    @staticmethod
    def _made(step: dict) -> dict:
        """A document or a table that a step has made or changed, so that the card can lead to it and offer it as a file."""
        item = step["item"]["id"] if step["item"] else step["result"].get("id")
        return (
            {"made": {"id": item, "kind": step["shows"]}}
            if step.get("shows") and item and step["state"] == "done"
            else {}
        )

    def _undo_until(self, row, status: str) -> float:
        """The page offers to take a change back for a few minutes, and only while everything is still as the change left it."""
        until = (row["finished"] or 0) + SHORT
        if status not in ("done", "stopped") or until < time.time():
            return 0
        steps = json.loads(row["steps"])
        done = {
            json.dumps(self._watched(s) or n): s for n, s in enumerate(steps) if s["state"] == "done" and s["back"]
        }.values()  # the last step for each item
        return until if done and all(self._trouble(s, steps) is None for s in done) else 0

    def get(self, plan: str) -> dict:
        with self.db.read() as db:
            row = self._row(db, plan)
        return self._shape(row)

    def recent(self, words: str = "") -> list[dict]:
        """What the AI has changed for this person in the last month, newest first."""
        rows = self.db.rows(
            "SELECT * FROM plans WHERE person_id=? AND status IN ('done','stopped','undone','running','undoing') AND finished IS NOT NULL ORDER BY finished DESC LIMIT 200",
            access.current().id,
        )
        return [
            self._shape(r) | {"finished_at": r["finished"]}
            for r in rows
            if all(w in r["title"].lower() for w in words.lower().split()[:6])
        ]

    def waiting(self) -> list[dict]:
        """For the first page: what was prepared outside of a chat and waits for this person."""
        rows = self.db.rows(
            "SELECT * FROM plans WHERE person_id=? AND status='waiting' AND conversation_id IS NULL AND expires>? ORDER BY created LIMIT 10",
            access.current().id,
            time.time(),
        )
        return [self._shape(r) for r in rows]

    # -- the yes ----------------------------------------------------------------------------
    def _take(
        self,
        plan: str,
        now: tuple[str, ...],
        next_: str,
        event: str = "plan.agreed",
        job: dict | None = None,
        seen: int | None = None,
    ) -> dict:
        """Changes the state once, also when two servers or two clicks ask at the same moment."""
        with self.db.write() as db:
            self._row(db, plan)
            self.db.lock(db, "plans", plan)
            row = dict(self._row(db, plan))
            if row["status"] not in now:
                raise Conflict("This was answered already." if row["status"] != "waiting" else "This has not started.")
            if row["status"] == "waiting" and row["expires"] < time.time():
                raise Conflict("This waited too long. Ask again, so that you see what is true now.")
            if seen is not None and seen != sum(not s.get("quiet") for s in json.loads(row["steps"])):
                raise Conflict("More was added to this while you read it. Look at all of it, and say yes then.")
            if next_ == "running" and row.get("objective_id"):
                self._once(db, row["objective_id"], json.loads(row["steps"]), plan)
            db.execute("UPDATE plans SET status=? WHERE id=?", (next_, plan))
            if job:
                big = row["slow"] and next_ == "running" or len(json.loads(row["steps"])) > AT_ONCE
                self.app.jobs.add(
                    "plan", {"plan": plan, **job}, once=self._job_name(plan, job), delay=0 if big else RESCUE, db=db
                )
                row["big"] = big
            if next_ == "running":
                steps = json.loads(row["steps"])
                team = next((s["team"] for s in steps if s["team"]), "")
                visible = [s for s in steps if s["team"] == team] if team else steps
                log(
                    db, event, self._name(row, steps), f"{sum(not s.get('quiet') for s in visible)} changes", team, plan
                )
        return row

    def yes(self, plan: str, seen: int | None = None) -> dict:
        """`seen` is how many changes the card has shown. The yes counts for exactly those."""
        if access.through_token():
            raise AppError("A yes is given in AstraForge itself, after someone has looked at the changes.")
        if self.app.models.control.stopped():
            raise AppError(STOPPED)
        self._start(plan, "plan.agreed", seen)
        return self.get(plan)

    def _start(self, plan: str, event: str, seen: int | None = None) -> None:
        job = {"back": False, "all": False}
        self._now(plan, self._take(plan, ("waiting",), "running", event, job, seen), job)

    @staticmethod
    def _job_name(plan: str, job: dict) -> str:
        return f"undo:{plan}:{int(job['all'])}" if job["back"] else f"plan:{plan}"

    def _now(self, plan: str, row: dict, job: dict) -> None:
        """A small plan runs while the person waits. Its job is only there to go on with it when the app is stopped halfway."""
        if row["big"]:
            return
        self._run(plan, job["back"], job["all"])
        with self.db.write() as db:
            db.execute("DELETE FROM jobs WHERE once=? AND status='waiting'", (self._job_name(plan, job),))

    def no(self, plan: str) -> dict:
        self._take(plan, ("waiting",), "refused")
        return self.get(plan)

    def stop(self, plan: str) -> dict:
        """What is done stays done and can be undone."""
        with self.db.write() as db:
            self._row(db, plan)
            db.execute("UPDATE plans SET stop=1 WHERE id=? AND status='running'", (plan,))
        return self.get(plan)

    def undo(self, plan: str, all_: bool = False) -> dict:
        """Takes back what nobody has changed since. With `all_` also the rest, which only the person starts, after they have seen it."""
        if access.through_token():
            raise AppError("This is done in AstraForge itself.")
        job = {"back": True, "all": all_}
        self._now(plan, self._take(plan, ("undone",) if all_ else ("done", "stopped"), "undoing", job=job), job)
        return self.get(plan)

    @staticmethod
    def _name(row, steps: list[dict]) -> str:
        """For the history, which says nothing about the list, the calendar and the documents of a person."""
        return row["title"] if any(s["team"] for s in steps) else "Their own things"

    # -- running ------------------------------------------------------------------------------
    def _version(self, check: dict) -> dict | None:
        """What an item looks like now, in the words of a check."""
        kind, record = check["kind"], check["id"]
        if kind == "draft":
            return coding.draft_mark(self.app, record)
        if kind == "issue":
            row = self.db.one(
                "SELECT i.state,(SELECT t.id FROM tasks t WHERE t.id=i.task_id) AS task FROM issues i WHERE i.id=?",
                record,
            )
            return row and {k: row[k] for k in ("state", "task") if k in check}
        if kind == "bin":
            return {"there": 1} if self.app.bin.has(record) else None
        return self.db.one(MARKS[kind], record)

    def _mark(self, watch: dict) -> dict | None:
        """What a change has left behind. A ticket counts its versions, and taking back a later change is one more, so here its content counts."""
        if watch["kind"] != "ticket":
            return self._version(watch)
        row = self.db.one(
            "SELECT title,description,owner,priority,points,due,type,parent_id,state,stage,fields,sprint_id FROM tasks WHERE id=?",
            watch["id"],
        )
        return row and {"content": hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()}

    def _watched(self, step: dict) -> dict | None:
        """The item that has to be untouched before a step is taken back."""
        if step["check"] and step["check"]["kind"] == "draft":
            return {"kind": "draft", "id": step["check"]["id"]}
        found = re.match(
            r"/api/(tasks|todos|events|memories|sprints|bin|comments|needs|projects|made|applications)/([^/]+)",
            step["back"][1].replace("$id", step["result"].get("id") or "-"),
        )
        if not found:
            return None
        if found[1] == "projects" and step["back"][0] == "PUT":  # its name or its board, and not what it holds
            return {"kind": "settings", "id": found[2]}
        if found[1] == "tasks" and step["back"][1].endswith("/needs"):
            return None
        return {
            "kind": {
                "tasks": "ticket",
                "todos": "todo",
                "events": "event",
                "memories": "memory",
                "sprints": "sprint",
                "comments": "comment",
                "needs": "need",
                "projects": "project",
            }.get(found[1], found[1]),
            "id": found[2],
        }

    def _trouble(self, step: dict, steps: list[dict]) -> str | None:
        """Why a step is not simply taken back. None says that everything is as this plan left it."""
        mine = {
            s["result"].get("id") for s in steps if s is not step and s["state"] == "done"
        }  # what the plan itself has put below
        watch, made = self._watched(step), step["back"][1] == "/api/tasks/$id"
        if not watch:
            return None
        after = step["result"].get("after")
        now = self._mark(watch) if after or watch["kind"] != "ticket" else self._version(watch)
        if not after and watch["kind"] == "ticket" and "version" in step["result"]:  # from a version before this one
            after = {"version": step["result"]["version"]}
        if now is None:
            return "This is not in the bin any more." if watch["kind"] == "bin" else "This was removed already."
        if watch["kind"] == "project":
            others = (
                {r["id"] for r in self.db.rows("SELECT id FROM tasks WHERE project_id=?", watch["id"])}
                | {r["id"] for r in self.db.rows("SELECT id FROM sprints WHERE project_id=?", watch["id"])}
            ) - mine
            return "This project holds other tickets or sprints now, so it was left alone." if others else None
        if after is not None and now != after:
            return "This was changed since, so it was left alone."
        if made and (
            {r["id"] for r in self.db.rows("SELECT id FROM tasks WHERE parent_id=?", watch["id"])} - mine
            or self.db.one(
                "SELECT 1 AS ok FROM comments WHERE task_id=? UNION SELECT 1 FROM attachments WHERE task_id=?",
                watch["id"],
                watch["id"],
            )
        ):
            return "People have worked on this ticket since, so it was left alone."
        return None

    def _save(self, plan: str, steps: list[dict]) -> bool:
        """Keeps how far it is. The answer is whether someone wants to stop."""
        with self.db.write() as db:
            return bool(
                db.execute("UPDATE plans SET steps=? WHERE id=? RETURNING stop", (json.dumps(steps), plan)).fetchone()[
                    "stop"
                ]
            )

    @staticmethod
    def _fill(value, steps: list[dict]):
        """Puts in the ids of what earlier steps of this plan have made."""
        if isinstance(value, dict) and "$step" in value:
            made = steps[value["$step"]]["result"].get("id")
            if not made:
                raise Conflict("Something that this needs was not made.")
            return value["path"].replace("$id", made) if "path" in value else made
        return {k: Plans._fill(v, steps) for k, v in value.items()} if isinstance(value, dict) else value

    def _run(self, plan: str, back: bool = False, all_: bool = False) -> dict:
        """One change after the other. After a crash it goes on, and a change that may or may not have happened is not done twice."""
        with self.db.read() as db:
            row = dict(self._row(db, plan))
        if row["status"] != ("undoing" if back else "running"):
            return {}
        steps, own, stopped, mark = json.loads(row["steps"]), {}, False, {"via": f"Prepared by the AI, plan {plan[:8]}"}
        if not back and row.get("objective_id"):
            try:
                with self.db.write() as db:
                    self._once(db, row["objective_id"], steps, plan)
            except Conflict as exc:
                stopped = True
                for step in steps:
                    if step["state"] in ("", "started"):
                        step["state"], step["note"] = "failed", str(exc)[:300]
                self._save(plan, steps)
        with access.through(mark["via"]):
            for step in reversed(steps) if back else steps:
                if back:
                    if step["back"] and (
                        step["state"] == "done" or all_ and step["state"] == "kept" and step.get("again")
                    ):
                        self._back(step, plan, steps, all_)
                    continue
                if stopped or step["state"] not in ("", "started"):
                    continue
                if step["state"] == "started":
                    step["state"], step["note"] = (
                        "failed",
                        "AstraForge stopped at this moment. Check whether this was done.",
                    )
                    step["unsure"] = True
                    self._save(plan, steps)
                    continue
                stopped = self._save(plan, [({**s, "state": "started"} if s is step else s) for s in steps])
                if not stopped:
                    self._step(step, steps, own)
                    self._save(plan, steps)
        status = "undone" if back else "stopped" if stopped else "done"
        with self.db.write() as db:
            db.execute(
                "UPDATE plans SET status=?,steps=?,finished=? WHERE id=?",
                (status, json.dumps(steps), time.time(), plan),
            )
            seen = [s for s in steps if not s.get("quiet")]
            done, team = (
                sum(s["state"] in (("undone",) if back else ("done",)) for s in seen),
                next((s["team"] for s in steps if s["team"]), ""),
            )
            visible = [s for s in seen if s["team"] == team] if team else seen
            visible_done = sum(s["state"] in (("undone",) if back else ("done",)) for s in visible)
            log(
                db,
                "plan.undone" if back else "plan.finished",
                self._name(row, steps),
                f"{visible_done} of {len(visible)} {'taken back' if back else 'done'}",
                team,
                plan,
            )
            if (row["slow"] or len(steps) > AT_ONCE) and team:
                self.app.notices.say(
                    db,
                    team,
                    {row["person_id"]},
                    "ready",
                    f"{row['title']}: {done} of {len(seen)} {'taken back' if back else 'done'}",
                    f"chat/{row['conversation_id']}" if row["conversation_id"] else "home",
                )
        self.app.tell("plan.finished", plan=plan, status=status)
        return {"done": done}

    def _step(self, step: dict, steps: list[dict], own: dict) -> None:
        check, (method, path, body) = step["check"], step["request"]
        try:
            if any(steps[n]["state"] != "done" for n in step.get("needs", [])):
                raise Conflict("A prerequisite did not finish; this change was not attempted.")
            if check:
                key, now = (check["kind"], str(check["id"])), self._version(check)
                expected = own.get(key) or {k: v for k, v in check.items() if k not in ("kind", "id")}
                if now != expected:
                    step["state"], step["note"] = (
                        "conflict",
                        "Someone removed this in the meantime."
                        if now is None
                        else "This changed after you saw it, so it was left alone.",
                    )
                    return
                if "version" in body and "version" in expected:
                    body = {**body, "version": expected["version"]}
            if step.get("already"):
                item = self.app.places.open(step["item"]["kind"], step["item"]["id"])
                if not access.current().can("work.edit", item["team"]):
                    raise Forbidden("You no longer have permission to edit this ticket.")
                step["state"] = "done"
                return
            result = self.app.request(method, self._fill(path, steps), self._fill(body, steps))
            if isinstance(result, dict) and result.get("job"):
                result = self._job(result["job"])
            step["state"], step["result"] = (
                "done",
                {k: v for k, v in result.items() if k in ("id", "version", "url")} if isinstance(result, dict) else {},
            )
            if check and check["kind"] == "draft":
                step["result"] = {}
            elif check and (after := self._version(check)):  # the next step with the same item has to find this
                own[key] = after
            if step["back"] and (watch := self._watched(step)):
                step["result"]["after"] = self._mark(watch)
        except AppError as exc:
            step["state"], step["note"] = "failed", str(exc)[:300]

    def _job(self, job: str) -> dict:
        """Waits for work that another worker does, such as a scan."""
        for _ in range(3600):
            found = self.app.jobs.status(job)
            if found["status"] == "done":
                return found["result"] or {}
            if found["status"] == "dead":
                raise AppError(found["error"] or "It did not work.")
            time.sleep(0.5)
        raise AppError("This takes longer than half an hour. Look at it later.")

    def _back(self, step: dict, plan: str, steps: list[dict], all_: bool = False) -> None:
        method, path, body = step["back"]
        watch, step["again"] = self._watched(step), False
        try:
            trouble = self._trouble(step, steps)
            if trouble:
                now = self._version(watch)
                if now is None or watch["kind"] == "project" or not all_:
                    step["again"] = now is not None and watch["kind"] != "project"
                    raise Conflict(trouble)
            if watch and watch["kind"] == "ticket" and method != "POST":
                body = {**body, "version": self._version(watch)["version"]}
            self.app.request(method, path.replace("$id", step["result"].get("id") or ""), body)
            step["state"], step["note"] = "undone", ""
        except AppError as exc:
            step["state"], step["note"] = "kept", str(exc)[:300]
        self._save(plan, steps)

    def _clean(self) -> dict:
        """Plans keep old and new values, so they go after a month. The history keeps what was changed."""
        with self.db.write() as db:
            return {"removed": db.execute("DELETE FROM plans WHERE created<?", (time.time() - 30 * 86400,)).rowcount}
