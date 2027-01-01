# SPDX-License-Identifier: AGPL-3.0-only
"""How a goal goes on.

A goal is a list of steps from the table at the end of this file. A step looks at what is true now and says: done, wait, or a
person has to decide. So it does not matter how often it looks, and a goal goes on after a restart without doing anything twice.
Everything that changes something is a plan that waits for the yes of the person, as in a chat.
"""

from __future__ import annotations

import datetime
import json
import re
import time

from ... import access, board
from ...db import new_id
from ...errors import AppError, Conflict, Forbidden, NotFound
from ...history import log

GONE, WEEK, OPEN = "That goal does not exist any more.", 7 * 86400, ("running", "waiting", "paused")
SEVERITY = ("critical", "high", "medium", "low")
WAIT, ASK, DONE = "wait", "ask", "done"


class Goals:
    def __init__(self, app):
        self.app, self.db = app, app.db
        app.jobs.every("goals.look", 300, lambda payload, job: self._all())
        app.jobs.handlers["goal"] = lambda payload, job: self.go_on(payload["goal"])
        app.listen("plan.finished", lambda plan, status: self._after(plan))

    # -- making ---------------------------------------------------------------------------
    def check(self, data: dict) -> dict:
        """A goal from the outside, made safe. Without steps it is the way from an issue to a release."""
        title, ends = " ".join(str(data.get("title") or "").split())[:160], _day(data.get("ends"))
        given = data.get("steps") or (
            [{"kind": "project_done", "project_id": data["track_project"]}]
            if data.get("track_project")
            else _release_steps(data)
        )
        if not isinstance(given, list) or not 1 <= len(given) <= 12:
            raise AppError("A goal has 1 to 12 steps.")
        steps = []
        for s in given:
            kind = STEPS.get(str(s.get("kind"))) if isinstance(s, dict) else None
            if not kind:
                raise AppError(f"A step is one of: {', '.join(STEPS)}.")
            steps.append({"kind": s["kind"], **kind.check(self.app, s)})
        if not title:
            title = STEPS[steps[0]["kind"]].say(steps[0])
        return {"title": title, "ends": ends, "steps": steps}

    def add(self, data: dict) -> dict:
        found, goal, now = self.check(data), new_id(), time.time()
        with self.db.write() as db:
            if (
                db.execute(
                    "SELECT count(*) AS n FROM goals WHERE person_id=? AND state IN ('running','waiting','paused')",
                    (access.current().id,),
                ).fetchone()["n"]
                >= 50
            ):
                raise AppError("You have 50 goals already. Stop one first.")
            db.execute(
                "INSERT INTO goals(id,person_id,author,title,state,steps,ends,events,created,updated) VALUES(?,?,?,?,'running',?,?,?,?,?)",
                (
                    goal,
                    access.current().id,
                    access.current().name,
                    found["title"],
                    json.dumps(found["steps"]),
                    found["ends"],
                    json.dumps([{"time": now, "text": "Started"}]),
                    now,
                    now,
                ),
            )
            log(db, "goal.started", "their own goal", item=goal)
        self.app.jobs.add("goal", {"goal": goal})
        return {"id": goal}

    # -- reading ----------------------------------------------------------------------------
    def _row(self, goal: str, own: bool = True) -> dict:
        row = self.db.one("SELECT * FROM goals WHERE id=?", goal)
        if (
            not row
            or row["person_id"] != access.current().id
            and (own or not row["shared"] or not access.current().can("work.read", row["team_id"]))
        ):
            raise NotFound(GONE)
        return {**row, **{k: json.loads(row[k]) for k in ("steps", "data", "events")}}

    def list(self) -> dict:
        where, teams = access.only("work.read")
        rows = self.db.rows(
            f"SELECT id,title,author,state,needs,place,steps,ends,updated,person_id,shared FROM goals WHERE person_id=? OR shared=1 AND {where} ORDER BY CASE state WHEN 'waiting' THEN 0 WHEN 'running' THEN 1 WHEN 'paused' THEN 2 ELSE 3 END,updated DESC LIMIT 200",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            access.current().id,
            *teams,
        )
        return {
            "goals": [
                {
                    **{k: r[k] for k in ("id", "title", "author", "state", "needs", "ends", "updated")},
                    "place": r["place"],
                    "steps": len(json.loads(r["steps"])),
                    "own": r["person_id"] == access.current().id,
                }
                for r in rows
            ]
        }

    def running(self) -> list[dict]:
        """For the first page."""
        rows = self.db.rows(
            "SELECT id,title,state,needs,place,steps FROM goals WHERE person_id=? AND state IN ('running','waiting') ORDER BY updated DESC LIMIT 5",
            access.current().id,
        )
        return [
            {
                "text": r["title"],
                "note": "Waits for you"
                if r["state"] == "waiting"
                else f"Step {r['place'] + 1} of {len(json.loads(r['steps']))}",
                "to": f"goals/{r['id']}",
                "symbol": "list-checks",
            }
            for r in rows
        ]

    def show(self, goal: str) -> dict:
        row = self._row(goal, own=False)
        own = row["person_id"] == access.current().id
        if own and row["state"] in ("running", "waiting") and time.time() - row["updated"] > 5:
            self.go_on(goal)
            row = self._row(goal)
        steps = []
        for n, s in enumerate(row["steps"]):
            kept = row["data"].get(str(n), {})
            steps.append(
                {
                    "title": STEPS[s["kind"]].say(s),
                    "state": "done"
                    if n < row["place"] or row["state"] == "done"
                    else "now"
                    if n == row["place"] and row["state"] in OPEN
                    else "",
                    "note": kept.get("note", ""),
                    "plan": kept.get("plan") if own and n == row["place"] else None,
                    "results": kept.get("results", []),
                    "proofs": kept.get("proofs", []),
                }
            )
        return {
            **{k: row[k] for k in ("id", "title", "author", "state", "needs", "ends", "created")},
            "own": own,
            "shared": bool(row["shared"]),
            "team": row["team_id"],
            "steps": steps,
            "events": row["events"][::-1][:100],
        }

    # -- changing -------------------------------------------------------------------------------
    def change(self, goal: str, data: dict) -> None:
        row = self._row(goal)
        title = " ".join(str(data.get("title") or row["title"]).split())[:160]
        with self.db.write() as db:
            db.execute(
                "UPDATE goals SET title=?,ends=?,version=version+1 WHERE id=?",
                (title, _day(data["ends"]) if "ends" in data else row["ends"], goal),
            )

    def set_state(self, goal: str, state: str) -> None:
        row, able = self._row(goal), {"paused": ("running", "waiting"), "running": ("paused",), "stopped": OPEN}
        if state not in able:
            raise AppError("A goal can be paused, go on or stop.")
        if row["state"] not in able[state]:
            raise Conflict("That is not possible now. Reload to see how the goal stands.")
        with self.db.write() as db:
            db.execute(
                "UPDATE goals SET state=?,needs='',version=version+1,events=? WHERE id=?",
                (
                    state,
                    json.dumps(
                        [
                            *row["events"],
                            {
                                "time": time.time(),
                                "text": {
                                    "paused": "You paused it",
                                    "running": "You let it go on",
                                    "stopped": "You stopped it. What was done stays",
                                }[state],
                            },
                        ][-200:]
                    ),
                    goal,
                ),
            )
            log(db, "goal.state", "their own goal", state, item=goal)
        plan = row["data"].get(str(row["place"]), {}).get("plan")
        if state == "stopped" and plan:  # nothing of it waits for a yes any more
            try:
                self.app.plans.no(plan)
            except AppError:
                pass
        if state == "running":
            self.app.jobs.add("goal", {"goal": goal})

    def share(self, goal: str, team: str | None) -> None:
        self._row(goal)
        if team:
            access.require("work.edit", team)
        with self.db.write() as db:
            db.execute("UPDATE goals SET shared=?,team_id=? WHERE id=?", (int(bool(team)), team or "", goal))
            log(db, "goal.shared", "A goal", "shared" if team else "private again", team or "", goal)

    # -- going on ----------------------------------------------------------------------------------
    def _all(self) -> dict:
        """Lets each running goal look again, as the person that it belongs to. Whoever left or lost the right stops it."""
        if self.app.models.control.stopped():
            return {"looked": 0}
        rows, found = (
            self.db.rows(
                "SELECT id,person_id FROM goals WHERE state IN ('running','waiting') ORDER BY updated LIMIT 5000"
            ),
            0,
        )
        for r in rows:
            person = self.app.jobs.person(r["person_id"])
            if person is None or not person.can("goal.run"):
                self._end(r["id"], "stopped", "Stopped, because the person that it belongs to has no access any more.")
                continue
            with access.acting_as(person):
                found += bool(
                    self.app.jobs.add("goal", {"goal": r["id"]}, once=f"goal:{r['id']}:{int(time.time() // 300)}")
                )
        return {"looked": found}

    def _after(self, plan: str) -> None:
        """A plan of a goal was finished, so the goal does not have to wait for the next look."""
        for r in self.db.rows("SELECT id FROM goals WHERE person_id=? AND state='waiting'", access.current().id):
            self.app.jobs.add("goal", {"goal": r["id"]}, once=f"goal:{r['id']}:{plan}")

    def _end(self, goal: str, state: str, text: str) -> None:
        with self.db.write() as db:
            row = db.execute("SELECT events FROM goals WHERE id=?", (goal,)).fetchone()
            db.execute(
                "UPDATE goals SET state=?,needs='',events=?,updated=?,version=version+1 WHERE id=?",
                (
                    state,
                    json.dumps([*json.loads(row["events"]), {"time": time.time(), "text": text}][-200:]),
                    time.time(),
                    goal,
                ),
            )

    def go_on(self, goal: str) -> dict:
        """As many steps as are possible now. Two servers may look at the same moment; the version lets only one of them write."""
        try:
            row = self._row(goal)
        except NotFound:
            return {}
        if row["state"] not in ("running", "waiting") or self.app.models.control.stopped():
            return {}
        place, data, events, state, needs = row["place"], row["data"], row["events"], "running", ""
        for _ in range(30):
            if place >= len(row["steps"]):
                state = "done"
                break
            step, kept = row["steps"][place], data.setdefault(str(place), {})
            before = kept.get("note")
            try:
                with access.acting_as(access.current(), ()):
                    what, note = STEPS[step["kind"]].run(Turn(self.app, row, place, data, kept), step)
            except Forbidden:
                what, note = ASK, "You do not have the right for this step any more. Ask for it, or stop the goal."
            except AppError as exc:
                what, note = ASK, str(exc)
            kept["note"] = note[:500]
            if note != before:
                events.append({"time": time.time(), "text": note[:500]})
            if what == DONE:
                place += 1
            elif isinstance(what, int):  # back to an earlier step
                for n in range(what, len(row["steps"])):
                    data.pop(str(n), None)
                place = what
            else:
                state, needs = ("waiting", note[:300]) if what == ASK else ("running", "")
                break
        if row["ends"] and row["ends"] < _today() and state != "done" and not data.get("over"):
            data["over"] = True
            events.append({"time": time.time(), "text": f"The date {row['ends']} has passed"})
        with self.db.write() as db:
            if not db.execute(
                "UPDATE goals SET place=?,data=?,events=?,state=?,needs=?,updated=?,version=version+1 WHERE id=? AND version=?",
                (place, json.dumps(data), json.dumps(events[-200:]), state, needs, time.time(), goal, row["version"]),
            ).rowcount:
                return {}
            if state == "done":
                log(db, "goal.finished", "their own goal", item=goal)
            team = next((d["team"] for d in data.values() if isinstance(d, dict) and d.get("team")), "")
            if state in ("done", "waiting") and (state, needs) != (row["state"], row["needs"]) and team:
                self.app.notices.say(
                    db,
                    team,
                    {row["person_id"]},
                    "ready",
                    f"{row['title']}: {'reached' if state == 'done' else needs}"[:300],
                    f"goals/{goal}",
                )
        return {"state": state}


def _today() -> str:
    return datetime.date.today().isoformat()


def _day(value) -> str | None:
    if not value:
        return None
    try:
        return datetime.date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise AppError("Write a date like 2027-01-15.") from None


def _count(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


class Turn:
    """What one look at a step may use. `kept` belongs to this step, and `found` holds the issues of the goal."""

    def __init__(self, app, goal: dict, place: int, data: dict, kept: dict):
        self.app, self.db, self.goal, self.place, self.data, self.kept = app, app.db, goal, place, data, kept

    @property
    def found(self) -> list[str]:
        return next((d["found"] for d in self.data.values() if isinstance(d, dict) and "found" in d), [])

    def before(self, kind: str) -> dict:
        """What an earlier step of this kind has kept."""
        return next(
            (
                self.data.get(str(n), {})
                for n, s in enumerate(self.goal["steps"])
                if s["kind"] == kind and n < self.place
            ),
            {},
        )

    def index(self, kind: str) -> int:
        return next(n for n, s in enumerate(self.goal["steps"]) if s["kind"] == kind)

    def plan(self, data: dict, wait: str) -> tuple[str, dict | None]:
        """Prepares a change once and waits for the yes. The second value is the plan when it was carried out."""
        if self.kept.get("plan"):
            try:
                plan = self.app.plans.get(self.kept["plan"])
            except NotFound:
                plan = {"status": "expired"}
            if plan["status"] in ("done", "stopped"):
                return "", plan
            if plan["status"] == "refused":
                raise AppError("You said no to this step. Change the goal, or stop it.")
            if plan["status"] in ("waiting", "running"):
                return wait, None
        self.kept["plan"] = self.app.plans.prepare(data, {}, life=WEEK, source=f"Goal: {self.goal['title']}"[:100])[
            "id"
        ]
        return wait, None

    def issues(self) -> list[dict]:
        """The issues of the goal as they are now, each with its ticket."""
        marks = ",".join("?" * len(self.found))
        rows = (
            self.db.rows(
                f"SELECT i.id,i.title,i.state,i.team_id,i.repo,i.path,i.fingerprint,i.fixed_at,t.id AS task,t.stage,(SELECT max(m.time) FROM task_moves m WHERE m.task_id=t.id AND m.to_category=3) AS finished FROM issues i LEFT JOIN tasks t ON t.id=i.task_id WHERE i.id IN ({marks}) ORDER BY i.severity DESC,i.title",  # astraforge-ignore: python-sql-text only ? marks are added
                *self.found,
            )
            if self.found
            else []
        )
        return [r for r in rows if access.current().can("scan.read", r["team_id"])]

    def scan(self, team: str, repo: str) -> dict | None:
        """The newest scan of the branch that the issues of this repository follow."""
        return self.db.one(
            "SELECT s.* FROM scans s JOIN repo_branches b ON b.team_id=s.team_id AND b.repo=s.repo AND b.branch=s.branch WHERE s.team_id=? AND s.repo=? ORDER BY s.created DESC LIMIT 1",
            team,
            repo,
        )


# -- the steps ------------------------------------------------------------------------------------
class Find:
    """severity (the lowest: critical, high, medium, low), repository, text, late (true). Finds the open security issues"""

    @staticmethod
    def check(app, s: dict) -> dict:
        level = str(s.get("severity") or "").lower()
        if level and level not in SEVERITY:
            raise AppError("Severity is critical, high, medium or low.")
        return {
            "where": {
                k: v
                for k, v in (
                    ("severity", level),
                    ("repository", str(s.get("repository") or "")[:200]),
                    ("text", str(s.get("text") or "")[:100]),
                    ("owner", str(s.get("owner") or "")[:100]),
                    ("late", bool(s.get("late"))),
                )
                if v
            }
        }

    @staticmethod
    def say(s: dict) -> str:
        w = s["where"]
        return " ".join(
            filter(
                None,
                [
                    "Find the",
                    "late" if w.get("late") else "",
                    (w["severity"] + (" and higher" if w["severity"] not in ("critical", "low") else ""))
                    if w.get("severity") and w["severity"] != "low"
                    else "open",
                    "issues",
                    f"in {w['repository']}" if w.get("repository") else "",
                    f"with “{w['text']}”" if w.get("text") else "",
                ],
            )
        )

    @staticmethod
    def run(t: Turn, s: dict):
        items, total = t.app.looks["issues"].find(t.app, {**s["where"], "state": "open", "most": 200})
        if total > 200:
            return ASK, f"{total} issues fit. A goal can hold 200. Stop it and choose a smaller part."
        t.kept["found"] = [i.id for i in items]
        rows = t.issues()
        t.kept["team"] = rows[0]["team_id"] if rows else ""
        t.kept["scans"] = {
            f"{team} {repo}": scan["id"]
            for team, repo in {(r["team_id"], r["repo"]) for r in rows}
            if (scan := t.scan(team, repo))
        }
        return DONE, f"{_count(total, 'issue')} found" if total else "No open issue fits, so there is nothing to fix"


class Give:
    """due. Gives the found issues to their owners as tickets, after a yes"""

    @staticmethod
    def check(app, s: dict) -> dict:
        return {"due": _day(s.get("due")), "project": str(s.get("project") or "")[:80]}

    @staticmethod
    def say(s: dict) -> str:
        return "Give them to the owners" + (f", due {s['due']}" if s["due"] else "")

    @staticmethod
    def run(t: Turn, s: dict):
        without = [r for r in t.issues() if r["state"] == "open" and not r["task"]]
        if not without:
            return DONE, "Every issue has a ticket" if t.found else "Nothing to give"
        wait, plan = t.plan(
            {
                "do": "issue.give",
                "items": ["issue:" + r["id"] for r in without],
                **({"due": s["due"]} if s["due"] else {}),
                **({"project": s["project"]} if s["project"] else {}),
            },
            f"Say yes to {_count(len(without), 'ticket')} for the owners",
        )
        if plan is None:
            return ASK, wait
        t.kept.pop("plan")  # what could not be made is prepared again
        return (
            ASK,
            f"{plan['done']} of {plan['total']} tickets were made. {next((c['note'] for c in plan['changes'] if c['note']), '')}".strip(),
        )


class Fixed:
    """no values. Waits until the owners have finished the tickets"""

    @staticmethod
    def check(app, s: dict) -> dict:
        return {}

    @staticmethod
    def say(s: dict) -> str:
        return "Wait for the fixes"

    @staticmethod
    def run(t: Turn, s: dict):
        rows = t.issues()
        left = [r for r in rows if r["state"] == "open" and r["stage"] != 3]
        if not left:
            return (
                DONE,
                f"The owners have finished {'all ' if len(rows) > 1 else ''}{_count(len(rows), 'ticket')}"
                if rows
                else "Nothing to wait for",
            )
        lost = [r for r in left if not r["task"]]
        if lost:
            return t.index("give") if any(
                x["kind"] == "give" for x in t.goal["steps"]
            ) else ASK, f"{_count(len(lost), 'issue')} {'has' if len(lost) == 1 else 'have'} no ticket any more"
        return WAIT, f"{len(rows) - len(left)} of {len(rows)} are finished"


class Prove:
    """no values. A new scan has to show that each problem is gone. One that was only silenced does not count"""

    @staticmethod
    def check(app, s: dict) -> dict:
        return {}

    @staticmethod
    def say(s: dict) -> str:
        return "Prove the fixes with a new scan"

    @staticmethod
    def run(t: Turn, s: dict):
        rows, results, waiting = t.issues(), [], set()
        for r in rows:
            scan = t.scan(r["team_id"], r["repo"])
            if r["state"] == "fixed":
                results.append(
                    {
                        "id": r["id"],
                        "title": r["title"],
                        "result": "fixed",
                        "why": "The new scan does not find it any more",
                    }
                )
            elif r["state"] in ("accepted", "wrong"):
                results.append(
                    {
                        "id": r["id"],
                        "title": r["title"],
                        "result": "decided",
                        "why": "Someone has decided that it may stay"
                        if r["state"] == "accepted"
                        else "Someone has marked it as not a problem",
                    }
                )
            elif not scan or scan["created"] <= (r["finished"] or 0):
                waiting.add((r["team_id"], r["repo"]))
            else:
                quiet = t.db.one(
                    "SELECT 1 AS ok FROM findings WHERE scan_id=? AND fingerprint=? AND suppressed=1",
                    scan["id"],
                    r["fingerprint"],
                )
                results.append(
                    {
                        "id": r["id"],
                        "title": r["title"],
                        "result": "silenced" if quiet else "open",
                        "why": "The warning was switched off, and the problem is still there"
                        if quiet
                        else "This scan did not finish"
                        if scan["status"] != "complete"
                        else "The new scan still finds it",
                    }
                )
        t.kept["results"] = results
        if waiting:
            return Prove._scan(t, sorted(waiting))
        bad = [x for x in results if x["result"] in ("silenced", "open")]
        if bad:
            wait, plan = t.plan(
                {
                    "do": "issue.return",
                    "items": ["issue:" + x["id"] for x in bad],
                    "text": "The new scan does not show a fix. " + " ".join(sorted({x["why"] + "." for x in bad})),
                },
                f"{len(results) - len(bad)} of {len(results)} are proven. {bad[0]['title']}: {bad[0]['why'].lower()}",
            )
            return (ASK, wait) if plan is None else (t.index("fixed"), "The tickets went back to their owners")
        t.kept["proofs"] = Prove._keep(t)
        fixed = sum(x["result"] == "fixed" for x in results)
        return DONE, (
            f"{'All ' if fixed > 1 else ''}{_count(fixed, 'fix')[:-1] + 'es' if fixed != 1 else '1 fix'} proven"
            if fixed == len(results)
            else f"{fixed} proven, {len(results) - fixed} decided by a person"
        ) if results else "Nothing to prove"

    @staticmethod
    def _scan(t: Turn, places: list):
        """Reading the code again changes nothing, so it needs no other yes. It starts once for each finished state."""
        asked = t.kept.setdefault("asked", {})
        for team, repo in places:
            code = [
                c
                for c in t.app.connectors.list()
                if c["team"] == team and c["connector"] in ("github", "gitlab", "azure-devops")
            ]
            branch = t.db.one("SELECT branch FROM repo_branches WHERE team_id=? AND repo=?", team, repo)
            if len(code) != 1 or not branch or not access.current().can("scan.run", team):
                return ASK, f"Scan {repo} again, or import new results"
            key = f"{team} {repo}"
            if time.time() - asked.get(key, 0) > 3600:
                asked[key] = time.time()
                with access.acting_as(access.current(), ("scan.run",)):
                    t.app.jobs.add("scan", {"connection": code[0]["id"], "repo": repo, "branch": branch["branch"]})
        return WAIT, "A new scan is running"

    @staticmethod
    def _keep(t: Turn) -> list[str]:
        """The comparison of the scan at the start with the newest one, signed."""
        kept = []
        for key, old in (t.before("find").get("scans") or {}).items():
            team, repo = key.split(" ", 1)
            new = t.scan(team, repo)
            if new and new["id"] != old:
                try:
                    kept.append(t.app.proofs.keep(t.app.cops.compare(old, new["id"]))["id"])
                except AppError:  # only the last ten scans of a branch are kept
                    continue
        return kept


class Ask:
    """environment, version, commit (without one, the commit of the newest scan), repository. Asks for a release when nothing stands in the way"""

    @staticmethod
    def check(app, s: dict) -> dict:
        found = {k: str(s.get(k) or "").strip()[:200] for k in ("environment", "version", "commit", "repository")}
        if not found["environment"] or not found["version"]:
            raise AppError("Name the environment and the version of the release.")
        places = [
            p
            for p in app.releases.overview()["environments"]
            if p["name"].lower() == found["environment"].lower() and found["repository"].lower() in p["repo"].lower()
        ]
        if len(places) != 1:
            raise AppError(
                "Name one environment, and the repository when several have one with that name. There are: "
                + (
                    ", ".join(f"{p['name']} of {p['repo']}" for p in app.releases.overview()["environments"][:30])
                    or "none yet"
                )
                + "."
            )
        return {**found, "place": places[0]["id"], "environment": places[0]["name"]}

    @staticmethod
    def say(s: dict) -> str:
        return f"Ask for the release {s['version']} to {s['environment']}"

    @staticmethod
    def run(t: Turn, s: dict):
        place = next((p for p in t.app.releases.overview()["environments"] if p["id"] == s["place"]), None)
        if not place:
            return ASK, "The environment does not exist any more"
        t.kept["team"] = place["team"]
        scan = t.scan(place["team"], place["repo"])
        commit = s["commit"] or (scan["commit_id"] if scan else "")
        there = [
            r
            for r in t.app.releases.overview()["releases"]
            if r["environment"] == place["id"]
            and r["version"] == s["version"]
            and r["state"] in ("asked", "approved", "running", "done")
        ]
        if there:
            t.kept["release"] = there[0]["id"]
            return DONE, f"The release {s['version']} was asked for"
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
            return (
                ASK,
                f"AstraForge does not know the commit of {place['repo']}. Ask for the release {s['version']} yourself",
            )
        problems = t.app.releases.blockers(place["id"], commit)
        if problems:
            return WAIT, "In the way: " + " ".join(problems)
        wait, plan = t.plan(
            {
                "do": "release.ask",
                "environment": place["name"],
                "repository": place["repo"],
                "version": s["version"],
                "commit": commit,
            },
            f"Everything is ready. Say yes to ask for the release {s['version']}",
        )
        if plan is None:
            return ASK, wait
        t.kept.pop("plan")
        return ASK, next((c["note"] for c in plan["changes"] if c["note"]), "The release could not be asked for")


class Approved:
    """no values. Waits until a person has approved the release. A goal never approves"""

    @staticmethod
    def check(app, s: dict) -> dict:
        return {}

    @staticmethod
    def say(s: dict) -> str:
        return "A person approves"

    @staticmethod
    def run(t: Turn, s: dict):
        release = t.before("release").get("release")
        row = next((r for r in t.app.releases.overview()["releases"] if r["id"] == release), None)
        if not row:
            return ASK, "The release does not exist any more"
        if row["state"] == "asked":
            return WAIT, "The release waits for an approval"
        if row["state"] in ("approved", "running", "done"):
            return DONE, "You can release. " + (
                f"Approved by {', '.join(row['approved'])}" if row["approved"] else "No approval is needed there"
            )
        return ASK, f"The release was {'refused' if row['state'] == 'refused' else row['state']}"


class Tickets:
    """where: the filters of a look at tickets, such as {"under": "PAY-3"}. Waits until none of them is open"""

    @staticmethod
    def check(app, s: dict) -> dict:
        where = s.get("where")
        if (
            not isinstance(where, dict)
            or not {k for k, v in where.items() if v} & {"under", "text", "project"}
            or not set(where) <= {"under", "text", "project", "owner", "type"}
        ):
            raise AppError('where names tickets, such as {"under": "PAY-3"}.')
        app.looks["tickets"].find(app, where)  # a wrong key says so now and not in three days
        return {"where": {k: str(v)[:200] for k, v in where.items() if v}}

    @staticmethod
    def say(s: dict) -> str:
        w = s["where"]
        return (
            "Wait until all tickets "
            + (
                f"under {w['under']}"
                if w.get("under")
                else f"of {w['project']}"
                if w.get("project")
                else f"with “{w['text']}”"
            )
            + " are done"
        )

    @staticmethod
    def run(t: Turn, s: dict):
        items, total = t.app.looks["tickets"].find(t.app, {**s["where"], "state": "open"})
        if items and not t.kept.get("team"):
            t.kept["team"] = t.app.places.open("ticket", items[0].id)["team"]
        return (WAIT, f"{_count(total, 'ticket')} still open") if total else (DONE, "All tickets are done")


class ProjectDone:
    """project (name/code) or project_id. Wait for every real project ticket; missing or inaccessible work never counts as done"""

    @staticmethod
    def _visible(app, project: str) -> dict:
        found = app.projects.get(project)
        with app.db.read() as db, app.db.everything(db):
            total = db.execute("SELECT count(*) AS n FROM tasks WHERE project_id=?", (project,)).fetchone()["n"]
        if total != len(found["tasks"]):
            raise AppError("Project completion cannot be verified with your current access.")
        return found

    @staticmethod
    def check(app, s: dict) -> dict:
        project = str(s.get("project_id") or "") or app.focus.project({"project": s.get("project")}, {})
        found = ProjectDone._visible(app, project)
        if not 1 <= len(found["tasks"]) <= 5000:
            raise AppError("Choose a project with 1 to 5,000 tickets to track.")
        return {"project_id": project, "initial": [r["id"] for r in found["tasks"]]}

    @staticmethod
    def say(s: dict) -> str:
        return "Complete all tracked project tickets"

    @staticmethod
    def run(t: Turn, s: dict):
        found = ProjectDone._visible(t.app, s["project_id"])
        tasks = {r["id"]: r["stage"] for r in found["tasks"]}
        if not set(s["initial"]) <= tasks.keys():
            return (
                ASK,
                "Some tracked work is missing or inaccessible. Review the project before marking this goal complete.",
            )
        if any(stage < 3 for stage in tasks.values()):
            return WAIT, "Tracked project tickets remain open."
        return DONE, "Every tracked project ticket is completed."


class Do:
    """change: one change that can be prepared, such as {"do": "ticket.comment", "items": ["PAY-3"], "text": "..."}. It waits for a yes when its turn comes"""

    @staticmethod
    def check(app, s: dict) -> dict:
        change = s.get("change")
        ability = app.plans.abilities.get(str(change.get("do"))) if isinstance(change, dict) else None
        if (
            not ability
            or change["do"] == "goal.start"
            or not access.current().can(ability.right)
            or len(json.dumps(change)) > 20_000
        ):
            raise AppError("change is something that this person can prepare, such as ticket.comment.")
        return {"change": change, "title": ability.title}

    @staticmethod
    def say(s: dict) -> str:
        return s["title"]

    @staticmethod
    def run(t: Turn, s: dict):
        wait, plan = t.plan(s["change"], f"Say yes: {s['title'].lower()}")
        return (ASK, wait) if plan is None else (DONE, f"{plan['title']}: {plan['done']} of {plan['total']} done")


class Until:
    """date. Waits for that day"""

    @staticmethod
    def check(app, s: dict) -> dict:
        if not _day(s.get("date")):
            raise AppError("Name the day, like 2027-01-15.")
        return {"date": _day(s["date"])}

    @staticmethod
    def say(s: dict) -> str:
        return f"Wait until {s['date']}"

    @staticmethod
    def run(t: Turn, s: dict):
        return (DONE, f"It is {_today()}") if _today() >= s["date"] else (WAIT, f"Waits until {s['date']}")


STEPS = {
    "find": Find,
    "give": Give,
    "fixed": Fixed,
    "prove": Prove,
    "release": Ask,
    "approved": Approved,
    "tickets": Tickets,
    "project_done": ProjectDone,
    "do": Do,
    "until": Until,
}


def _release_steps(q: dict) -> list[dict]:
    """From an issue to a release: find, give, wait, prove, and with an environment also ask and wait for the approval."""
    steps = [
        {"kind": "find", **{k: q.get(k) for k in ("severity", "repository", "text", "late")}},
        {"kind": "give", "due": q.get("due"), "project": q.get("project")},
        {"kind": "fixed"},
        {"kind": "prove"},
    ]
    if q.get("environment"):
        steps += [
            {"kind": "release", **{k: q.get(k) for k in ("environment", "version", "commit", "repository")}},
            {"kind": "approved"},
        ]
    return steps


# -- for the AI ---------------------------------------------------------------------------------------
def ability(d, q: dict) -> None:
    data = {k: v for k, v in q.items() if k != "do"}
    found = d.app.part("goals").check(data)
    d.add(
        found["title"],
        "POST",
        "/api/goals",
        {**data, "title": found["title"]},
        fields=[[f"Step {n}", None, STEPS[s["kind"]].say(s)] for n, s in enumerate(found["steps"], 1)]
        + ([["Until", None, found["ends"]]] if found["ends"] else []),
    )
    d.title, d.label = f"Start the goal “{found['title']}”", "Start the goal"


ability.__doc__ = (
    'title, ends (a day). For "find our critical issues, give them to the owners, prove the fixes and tell me when we can release": severity, repository, due, environment, version. '
    "For something else, steps: a list of "
    + "; ".join(f'{{"kind": "{n}"}} {s.__doc__}' for n, s in STEPS.items())
    + ". It goes on by itself for days, asks before each change, and never approves"
)


def give_back(d, q: dict) -> None:
    """The ticket goes back into work, with a comment that says why."""
    text = str(q.get("text") or "").strip()[:2000] or "The fix did not work. Please look again."
    for i in d.many(q, "issue"):
        issue = d.app.issues.get(i)
        if not issue["task"]:
            raise AppError(f"“{issue['title']}” has no ticket.")
        t = d.ticket(issue["task"]["id"])
        design = board.read(t["design"])
        now, target = (
            board.state_of(design, t["state"], t["stage"]),
            next((s for s in design["states"] if s["category"] == 1), design["states"][0]),
        )
        if now["id"] != target["id"]:
            d.add(
                t["title"],
                "POST",
                f"/api/tasks/{t['id']}/move",
                {"state": target["id"], "version": t["version"]},
                ["ticket", t["id"]],
                [["State", now["name"], target["name"]]],
                {"kind": "ticket", "id": t["id"], "version": t["version"]},
                ["POST", f"/api/tasks/{t['id']}/move", {"state": now["id"]}],
            )
        d.add(
            t["title"],
            "POST",
            f"/api/tasks/{t['id']}/comments",
            {"text": text},
            ["ticket", t["id"]],
            [["Comment", None, text]],
            back=["DELETE", "/api/comments/$id", {}],
        )
    d.title = d.label = "Send the tickets back to their owners"


def look(app, q: dict):
    from ...ask import Item

    rows = app.part("goals").list()["goals"]
    return [
        Item(
            f"{g['title']} | {g['state']} | step {min(g['place'] + 1, g['steps'])} of {g['steps']}{' | needs a person: ' + g['needs'] if g['needs'] else ''}{', until ' + g['ends'] if g['ends'] else ''}",
            "goal",
            g["id"],
        )
        for g in rows[:40]
    ], len(rows)


def steer(d, q: dict) -> None:
    """A goal that was stopped does not start again, so that one asks."""
    word = str(q.get("action") or q.get("state") or "").strip().lower().replace("_", " ")
    state = {
        "pause": "paused",
        "paused": "paused",
        "go on": "running",
        "resume": "running",
        "continue": "running",
        "start": "running",
        "running": "running",
        "stop": "stopped",
        "stopped": "stopped",
        "cancel": "stopped",
    }.get(word)
    goal = d.app.places.open("goal", d.one(q.get("item", q.get("goal")), "goal"))
    row = d.app.part("goals")._row(goal["id"])
    new = {k: v for k, v in (("title", str(q.get("title") or "").strip()[:160]), ("ends", _day(q.get("ends")))) if v}
    if not word and new:
        old = {k: row[k] for k in new}
        shown = [[{"title": "Name", "ends": "Last day"}[k], old[k], v] for k, v in new.items()]
        path = f"/api/goals/{goal['id']}"
        d.add(goal["title"], "PUT", path, new, ["goal", goal["id"]], shown, back=["PUT", path, old])
        d.title = d.label = f"Change the goal {goal['title']}"
        return
    if not state:
        raise AppError("action is pause, go on or stop. Or give a new title, or a new last day as ends.")
    other = {"paused": "running", "running": "paused"}.get(state)
    d.add(
        goal["title"],
        "POST",
        f"/api/goals/{goal['id']}/state",
        {"state": state},
        ["goal", goal["id"]],
        [["State", row["state"], state]],
        back=["POST", f"/api/goals/{goal['id']}/state", {"state": other}] if other else None,
    )
    if state == "stopped":
        d.why, d.undo = "A goal that was stopped does not start again.", "What it has done by then stays."
    d.title = d.label = {"paused": "Pause", "running": "Go on with", "stopped": "Stop"}[
        state
    ] + f" the goal “{goal['title']}”"
