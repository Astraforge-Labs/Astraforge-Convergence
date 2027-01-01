# SPDX-License-Identifier: AGPL-3.0-only
"""Rules of a project: when something happens to a ticket, and it matches, do something.

A rule acts as "Rule: name" and never has more rights than its owner has at that moment. Rules can start each other,
but only a few times in a row, and the same rule never runs twice for one start, and there is a limit by ticket and hour. Then the chain stops and names the rule.
"""

from __future__ import annotations

import datetime
import json
import time
from contextvars import ContextVar

from ... import access, board
from ...db import Database, new_id
from ...errors import AppError, NotFound
from ...history import log

TRIGGERS = {
    "added": "A ticket is added",
    "moved": "A ticket moves",
    "changed": "A ticket changes",
    "commented": "Someone comments",
    "linked": "Work is linked",
    "daily": "Every day",
}
TESTS = (
    "type",
    "priority",
    "state",
    "category",
    "owner",
    "label",
    "status",
    "due_in",
    "age",
)  # `label` and `status` belong to linked work
SIGNS = {
    "is": lambda a, b: str(a).lower() == str(b).lower(),
    "is_not": lambda a, b: str(a).lower() != str(b).lower(),
    "at_least": lambda a, b: a not in (None, "") and float(a) >= float(b),
    "at_most": lambda a, b: a not in (None, "") and float(a) <= float(b),
    "contains": lambda a, b: str(b).lower() in str(a or "").lower(),
}
ACTIONS = ("move", "assign", "priority", "comment", "tell")
CHAIN, HOURLY, KEEP = 5, 60, 90 * 86400
NEEDS = "work.edit"
_chain: ContextVar[tuple[str, ...]] = ContextVar(
    "astraforge_rule_chain", default=()
)  # the rules that led to the current change


def check(data: dict, design: dict) -> dict:
    name = " ".join(str(data.get("name") or "").split())[:60]
    if not name or data.get("trigger") not in TRIGGERS:
        raise AppError("A rule needs a name and a start.")
    states = {s["id"] for s in design["states"]}
    conditions = []
    for c in (data.get("conditions") or [])[:10]:
        if c.get("field") not in TESTS or c.get("sign") not in SIGNS or c.get("value") in (None, ""):
            raise AppError("Fill in every condition.")
        if c["sign"] in ("at_least", "at_most"):
            try:
                float(c["value"])
            except ValueError:
                raise AppError("At least and at most need a number.") from None
        conditions.append({k: str(c[k])[:200] for k in ("field", "sign", "value")})
    actions = []
    for a in (data.get("actions") or [])[:5]:
        kind, value = a.get("do"), str(a.get("value") or "").strip()[:2000]
        if (
            kind not in ACTIONS
            or not value
            or kind == "move"
            and value not in states
            or kind == "priority"
            and value not in ("1", "2", "3", "4")
        ):
            raise AppError("Fill in every action.")
        actions.append({"do": kind, "value": value})
    if not actions:
        raise AppError("A rule needs at least one action.")
    return {"name": name, "trigger": data["trigger"], "conditions": conditions, "actions": actions}


class Rules:
    def __init__(self, db: Database, people, jobs, projects, tickets, notices):
        self.db, self.people, self.jobs, self.projects, self.tickets, self.notices = (
            db,
            people,
            jobs,
            projects,
            tickets,
            notices,
        )
        jobs.handlers["rules"] = lambda payload, job: self.run(**payload)
        jobs.every("rules.daily", 86400, lambda payload, job: self.daily())
        projects.listeners.append(self.happened)

    # -- keeping ----------------------------------------------------------------------
    def _project(self, project: str) -> dict:
        row = self.db.one("SELECT team_id,design FROM projects WHERE id=?", project)
        access.reach(row and row["team_id"], "work.read", ("work",), "That project no longer exists.")
        return row

    def list(self, project: str) -> dict:
        self._project(project)
        rules = self.db.rows(
            "SELECT id,name,start,conditions,actions,active,owner,owner_id FROM rules WHERE project_id=? ORDER BY lower(name)",
            project,
        )
        runs = self.db.rows(
            "SELECT r.id,r.rule,r.time,r.result,r.detail,t.id AS task,t.number,t.title FROM rule_runs r LEFT JOIN tasks t ON t.id=r.task_id WHERE r.project_id=? ORDER BY r.time DESC LIMIT 100",
            project,
        )
        return {
            "rules": [
                {
                    **r,
                    "trigger": r.pop("start"),
                    "conditions": json.loads(r["conditions"]),
                    "actions": json.loads(r["actions"]),
                    "active": bool(r["active"]),
                    "own": r.pop("owner_id") == access.current().id,
                }
                for r in rules
            ],
            "runs": runs,
        }

    def save(self, project: str, data: dict, rule: str | None = None) -> dict:
        """Whoever saves a rule becomes its owner, because it acts with that person's rights."""
        found = self._project(project)
        self.switch.need("rules", found["team_id"])
        values, person, new = check(data, board.read(found["design"])), access.current(), rule or new_id()
        kept = (
            values["name"],
            values["trigger"],
            json.dumps(values["conditions"]),
            json.dumps(values["actions"]),
            int(data.get("active", True) is not False),
            person.id,
            person.name,
        )
        with self.db.write() as db:
            if rule:
                if not db.execute(
                    "UPDATE rules SET name=?,start=?,conditions=?,actions=?,active=?,owner_id=?,owner=? WHERE id=? AND project_id=?",
                    (*kept, rule, project),
                ).rowcount:
                    raise NotFound("That rule does not exist any more.")
            else:
                db.execute(
                    "INSERT INTO rules(name,start,conditions,actions,active,owner_id,owner,id,project_id,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (*kept, new, project, time.time()),
                )
            log(db, "rule.saved", values["name"], "on" if kept[4] else "off", team=found["team_id"], item=project)
        return {"id": new}

    def of(self, rule: str) -> str:
        row = self.db.one(
            "SELECT r.project_id,p.team_id FROM rules r JOIN projects p ON p.id=r.project_id WHERE r.id=?", rule
        )
        access.reach(row and row["team_id"], "work.read", ("work",), "That rule does not exist any more.")
        return row["project_id"]

    def remove(self, rule: str) -> None:
        project = self.of(rule)
        with self.db.write() as db:
            row = db.execute("DELETE FROM rules WHERE id=? RETURNING name", (rule,)).fetchone()
            log(
                db,
                "rule.removed",
                row["name"] if row else "",
                team=self.db.one("SELECT team_id FROM projects WHERE id=?", project)["team_id"],
                item=project,
            )

    # -- running -----------------------------------------------------------------------
    def happened(self, db, task, event: str, more: dict) -> None:
        """Called inside the write that changed the ticket, so that a rule starts exactly when the change is kept."""
        if db.execute(
            "SELECT 1 AS ok FROM rules WHERE project_id=? AND start=? AND active=1", (task["project_id"], event)
        ).fetchone():
            self._start(db, task["id"], event, more, _chain.get())

    def _start(self, db, task: str, event: str, more: dict, chain: tuple[str, ...], once: str | None = None) -> None:
        with access.acting_as(access.SYSTEM):
            self.jobs.add("rules", {"task": task, "event": event, "more": more, "chain": list(chain)}, once=once, db=db)

    def daily(self) -> dict:
        today, count = datetime.date.today().isoformat(), 0
        with self.db.write() as db:
            db.execute("DELETE FROM rule_runs WHERE time<?", (time.time() - KEEP,))
            for row in db.execute(
                "SELECT DISTINCT t.id FROM tasks t JOIN rules r ON r.project_id=t.project_id WHERE r.start='daily' AND r.active=1 AND t.stage<3"
            ).fetchall():
                self._start(db, row["id"], "daily", {}, (), once=f"daily:{today}:{row['id']}")
                count += 1
        return {"tickets": count}

    def run(self, task: str, event: str, more: dict, chain: list[str]) -> dict:
        """A job of the system. Each rule then runs with the rights of its owner."""
        row = self.db.one(
            "SELECT t.*,p.team_id,p.design,p.closed AS inside FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?",
            task,
        )
        if (
            not row or row["closed"] or row["inside"] or not self.switch.on("rules", row["team_id"])
        ):  # a rule works for the whole team
            return {}
        ran = 0
        for rule in self.db.rows(
            "SELECT * FROM rules WHERE project_id=? AND start=? AND active=1 ORDER BY created", row["project_id"], event
        ):
            if not self._matches(rule, row, more):
                continue
            if rule["id"] in chain or len(chain) >= CHAIN:
                self._note(
                    rule,
                    task,
                    "stopped",
                    f"{rule['name']} would run again in the same chain."
                    if rule["id"] in chain
                    else f"More than {CHAIN} rules started each other.",
                )
                continue
            if (
                self.db.one(
                    "SELECT count(*) AS n FROM rule_runs WHERE task_id=? AND result='done' AND time>?",
                    task,
                    time.time() - 3600,
                )["n"]
                >= HOURLY
            ):
                self._note(rule, task, "stopped", f"Rules changed this ticket {HOURLY} times within an hour.")
                continue
            ran += 1
            self._act(rule, row, tuple(chain))
        return {"ran": ran}

    def _matches(self, rule: dict, task: dict, more: dict) -> bool:
        design = board.read(task["design"])
        state = board.state_of(design, task["state"], task["stage"])
        due = task["due"] and (datetime.date.fromisoformat(task["due"]) - datetime.date.today()).days
        facts = {
            "type": task["type"],
            "priority": task["priority"],
            "state": state["id"],
            "category": state["category"],
            "owner": task["owner"],
            "due_in": due,
            "age": int((time.time() - task["updated"]) / 86400),
            **more,
        }
        return all(SIGNS[c["sign"]](facts.get(c["field"], ""), c["value"]) for c in json.loads(rule["conditions"]))

    def _act(self, rule: dict, task: dict, chain: tuple[str, ...]) -> None:
        owner = (
            access.LOCAL_PERSON
            if rule["owner_id"] == access.LOCAL_PERSON.id and not self.db.shared
            else self.people.actor(rule["owner_id"])
        )
        if not owner or not owner.can(NEEDS, task["team_id"]):
            self._note(rule, task["id"], "refused", f"{rule['owner']} may not change this project any more.")
            return
        # Its own name, in one team only, with nothing but the rights for tickets that the owner has now.
        rights = owner.within(task["team_id"]).rights[task["team_id"]] & {"work.read", "work.edit"}
        me = access.Actor(f"rule:{rule['id']}", f"Rule: {rule['name']}", {task["team_id"]: frozenset(rights)})
        mark, done = _chain.set((*chain, rule["id"])), []
        try:
            with access.acting_as(me, ("work.edit",)):
                for action in json.loads(rule["actions"]):
                    done.append(self._do(action, task["id"]))
            self._note(rule, task["id"], "done", ", ".join(done))
        except AppError as exc:
            self._note(rule, task["id"], "failed", str(exc))
        finally:
            _chain.reset(mark)

    def _do(self, action: dict, task: str) -> str:
        kind, value = action["do"], action["value"]
        now = self.db.one("SELECT * FROM tasks WHERE id=?", task)
        if kind == "move":
            if now["state"] != value:
                self.projects.move_task(task, None, None, value)
            return "moved"
        if kind in ("assign", "priority"):
            field = "owner" if kind == "assign" else "priority"
            if str(now[field]) != value:
                self.projects.update_task(
                    task,
                    {
                        **{
                            k: now[k] for k in ("title", "description", "owner", "priority", "points", "due", "version")
                        },
                        field: value,
                    },
                )
            return "assigned" if kind == "assign" else "priority set"
        if kind == "comment":
            self.tickets.comment(task, value)
            return "commented"
        with self.db.write() as db:
            row = self.projects._task(db, task)
            to = (
                self.notices.interested(db, row)
                if value == "owner"
                else {
                    p["id"]
                    for p in self.people.who_can("work.read", row["team_id"], db)
                    if p["name"].lower() == value.lower()
                }
            )
            self.notices.tell(db, row, "rule", to)
        return f"told {len(to)}"

    def _note(self, rule: dict, task: str, result: str, detail: str) -> None:
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute(
                "INSERT INTO rule_runs VALUES(?,?,?,?,?,?,?,?)",
                (new_id(), rule["project_id"], rule["id"], rule["name"], task, time.time(), result, detail[:300]),
            )
