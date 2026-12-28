# SPDX-License-Identifier: AGPL-3.0-only
"""Keeps a project and Jira or Azure Boards the same, in both directions.

For each item the engine remembers what both sides last agreed on. A side that differs from that has changed. When only
one side changed, the other one follows. When both changed the same field, the owner of the field wins, or a person decides.
Its own changes come back equal to what was agreed, so there is no loop, and the order of messages does not matter.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time

from . import access, board
from .db import Database, new_id
from .errors import AppError, Conflict, ServiceError
from .history import log
from .tickets import FILE_LIMIT
from .trackers import FIELDS, TRACKERS

OWNERS = ("both", "here", "there", "off")
OVERLAP, EVERY, TRIES = 300, 120, 6
UNKNOWN = "\0unknown"  # nobody knows what both sides agreed on, so a difference is a conflict
GONE = "That sync does not exist any more."


class Syncs:
    def __init__(self, db: Database, connectors, people, jobs, projects, tickets, vault):
        self.db, self.connectors, self.people, self.jobs, self.projects, self.tickets, self.vault = db, connectors, people, jobs, projects, tickets, vault
        self.trackers = TRACKERS  # tests put their own here
        jobs.every("sync.plan", EVERY, lambda payload, job: self.plan())
        jobs.handlers["sync"] = lambda payload, job: self.run(**payload)

    # -- settings ------------------------------------------------------------------------
    def _row(self, sync: str) -> dict:
        row = self.db.one("SELECT s.*,p.team_id,p.design FROM syncs s JOIN projects p ON p.id=s.project_id WHERE s.id=?", sync)
        access.reach(row and row["team_id"], "work.read", ("work", "connection"), GONE)
        return {**row, "settings": json.loads(row["settings"])}

    def of(self, project: str) -> dict:
        row = self.db.one("SELECT team_id FROM projects WHERE id=?", project)
        access.reach(row and row["team_id"], "work.read", ("work",), "That project no longer exists.")
        found = self.db.one("SELECT s.id,s.connection_id,s.kind,s.settings,s.active,s.ran,s.error,s.owner,c.name FROM syncs s LEFT JOIN connections c ON c.id=s.connection_id WHERE s.project_id=?", project)
        if not found:
            return {"sync": None, "problems": []}
        rows = self.db.rows("SELECT i.id,i.key,i.url,i.state,i.detail,i.conflict,t.id AS task,t.number,t.title FROM sync_items i LEFT JOIN tasks t ON t.id=i.task_id WHERE i.sync_id=? AND i.state<>'ok' ORDER BY i.checked DESC LIMIT 200", found["id"])
        total = self.db.one("SELECT count(*) AS n FROM sync_items WHERE sync_id=?", found["id"])["n"]
        return {"sync": {**found, "settings": json.loads(found["settings"]), "active": bool(found["active"]), "items": total}, "problems": [{**r, "conflict": json.loads(r["conflict"] or "{}")} for r in rows]}

    def look(self, connection: str, project: str) -> dict:
        row = self.connectors.get(connection)
        if row["connector"] not in self.trackers:
            raise AppError("Choose a Jira or Azure DevOps connection.")
        return self.trackers[row["connector"]](self.connectors, row, {"project": self._name(project)}).look()

    @staticmethod
    def _name(value) -> str:
        name = str(value or "").strip()
        if not name or len(name) > 100 or any(c in name for c in "\"'\\/?#%\n"):
            raise AppError("Enter the project there, such as its key.")
        return name

    def save(self, project: str, data: dict) -> dict:
        """Whoever saves it becomes the owner. The sync never does more than its owner may do in this project."""
        row = self.db.one("SELECT team_id,design FROM projects WHERE id=?", project)
        access.reach(row and row["team_id"], "work.read", ("work", "connection"), "That project no longer exists.")
        self.switch.need("sync", row["team_id"])
        connection = self.connectors.get(data.get("connection"))
        if connection["connector"] not in self.trackers or connection["team_id"] != row["team_id"]:
            raise AppError("Choose a Jira or Azure DevOps connection of this team.")
        design = board.read(row["design"])
        states = {s["id"] for s in design["states"]}
        maps = {str(k)[:100]: v for k, v in (data.get("states") or {}).items() if v in states}
        types = {str(k)[:100]: v for k, v in (data.get("types") or {}).items() if v in board.TYPES}
        if not maps or not types:
            raise AppError("Match at least one state and one type.")
        owners = {f: (data.get("owners") or {}).get(f, "both") for f in FIELDS}
        if any(o not in OWNERS for o in owners.values()):
            raise AppError("Choose who wins for each field.")
        people = {str(k)[:120]: str(v)[:200] for k, v in list((data.get("people") or {}).items())[:500]}
        points = str(data.get("points_field") or "")[:80]
        settings = {"project": self._name(data.get("project")), "states": maps, "types": types, "owners": owners, "people": people, "comments": bool(data.get("comments")), "files": bool(data.get("files")), "send_new": bool(data.get("send_new")), "points_field": points}
        person, now = access.current(), time.time()
        with self.db.write() as db:
            old = db.execute("SELECT id,connection_id,settings,secret FROM syncs WHERE project_id=?", (project,)).fetchone()
            if old and (old["connection_id"] != connection["id"] or json.loads(old["settings"])["project"] != settings["project"]) and db.execute("SELECT 1 AS ok FROM sync_items WHERE sync_id=? LIMIT 1", (old["id"],)).fetchone():
                raise Conflict("Remove this sync first if you want to connect another project.")
            sync = old["id"] if old else new_id()
            if old:
                db.execute("UPDATE syncs SET connection_id=?,kind=?,settings=?,active=?,cursor=0,error='',owner_id=?,owner=? WHERE id=?", (connection["id"], connection["connector"], json.dumps(settings), int(data.get("active", True) is not False), person.id, person.name, sync))
            else:
                db.execute("INSERT INTO syncs(id,project_id,connection_id,kind,settings,active,cursor,owner_id,owner,secret,created) VALUES(?,?,?,?,?,?,0,?,?,?,?)", (sync, project, connection["id"], connection["connector"], json.dumps(settings), 1, person.id, person.name, "", now))
            log(db, "sync.saved", settings["project"], "on" if data.get("active", True) is not False else "off", row["team_id"], project)
        return {"id": sync}

    def remove(self, sync: str) -> None:
        """Both sides keep their items. Only the connection between them ends."""
        row = self._row(sync)
        with self.db.write() as db:
            db.execute("DELETE FROM syncs WHERE id=?", (sync,))
            log(db, "sync.removed", row["settings"]["project"], team=row["team_id"], item=row["project_id"])

    # -- webhooks ---------------------------------------------------------------------------
    def hook(self, sync: str) -> dict:
        """A new secret for the sender. It is shown once."""
        row, secret = self._row(sync), secrets.token_urlsafe(32)
        kept = "vault:" + self.vault.put({"secret": secret}) if row["kind"] == "jira" else hashlib.sha256(secret.encode()).hexdigest()  # Jira signs with it, so it has to be readable
        with self.db.write() as db:
            db.execute("UPDATE syncs SET secret=? WHERE id=?", (kept, sync))
            log(db, "sync.hook", row["settings"]["project"], team=row["team_id"], item=row["project_id"])
        return {"secret": secret, "path": f"/hooks/sync/{sync}"}

    def rung(self, sync: str, body: bytes, headers: dict) -> bool:
        """A message from outside is only a reason to look. Nothing in it is believed, so order and repeats do not matter."""
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT kind,secret,active FROM syncs WHERE id=?", sync)
            if not row or not row["secret"]:
                return False
            if row["secret"].startswith("vault:"):  # Jira signs the body
                key = self.vault.get(row["secret"][6:]).get("secret", "")
                good = hmac.compare_digest("sha256=" + hmac.new(key.encode(), body, hashlib.sha256).hexdigest(), headers.get("x-hub-signature", ""))
            else:  # Azure DevOps sends a header of our choice
                good = hmac.compare_digest(hashlib.sha256(headers.get("x-astraforge-secret", "").encode()).hexdigest(), row["secret"])
            if good and row["active"]:
                self.jobs.add("sync", {"sync": sync}, once=f"sync:{sync}:hook:{int(time.time() // 10)}", delay=2)
            return good

    # -- running ----------------------------------------------------------------------------
    def plan(self) -> dict:
        rows = self.db.rows("SELECT id FROM syncs WHERE active=1")
        for row in rows:
            self.jobs.add("sync", {"sync": row["id"]}, once=f"sync:{row['id']}:{int(time.time() // EVERY)}")
        return {"syncs": len(rows)}

    def ask(self, sync: str) -> dict:
        self._row(sync)
        with access.acting_as(access.SYSTEM):
            return {"job": self.jobs.add("sync", {"sync": sync}, once=f"sync:{sync}:ask:{int(time.time() // 5)}")}

    def _actor(self, row: dict) -> access.Actor:
        owner = access.LOCAL_PERSON if row["owner_id"] == access.LOCAL_PERSON.id and not self.db.shared else self.people.actor(row["owner_id"])
        if not owner or not owner.can("work.edit", row["team_id"]) or not owner.can("connection.use", row["team_id"]):
            raise AppError(f"{row['owner']} may not use this project or connection any more. Someone else has to save the sync.")
        rights = owner.within(row["team_id"]).rights[row["team_id"]] & {"work.read", "work.edit", "connection.read", "connection.use"}
        return access.Actor(f"sync:{row['id']}", f"Sync: {row['settings']['project']}", {row["team_id"]: frozenset(rights)})

    def run(self, sync: str) -> dict:
        with access.acting_as(access.SYSTEM):
            with self.db.write() as db:
                until = db.execute("UPDATE syncs SET held=? WHERE id=? AND active=1 AND held<? RETURNING id", (time.time() + 600, sync, time.time())).fetchone()
            if not until:
                return {"skipped": True}  # off, removed, or running somewhere else
            row = self.db.one("SELECT s.*,p.team_id,p.design FROM syncs s JOIN projects p ON p.id=s.project_id WHERE s.id=?", sync)
        row["settings"], error, count = json.loads(row["settings"]), "", {}
        try:
            self.switch.need("sync", row["team_id"])
            me = self._actor(row)
            with access.acting_as(me, ("work.edit", "connection.use")):
                count = _Run(self, row).all()
        except AppError as exc:
            error = str(exc)
            if isinstance(exc, ServiceError):
                raise
        except Exception:
            error = "Something unexpected stopped this sync. It starts again."
            raise
        finally:
            with access.acting_as(access.SYSTEM), self.db.write() as db:
                db.execute("UPDATE syncs SET held=0,ran=?,error=? WHERE id=?", (time.time(), error, sync))
        return count

    def settle(self, item: str, choice: dict) -> None:
        """A person decides a conflict, field by field: here or there."""
        found = row = self.db.one("SELECT i.*,p.team_id FROM sync_items i JOIN projects p ON p.id=i.project_id WHERE i.id=?", item)
        access.reach(row and row["team_id"], "work.read", ("work",), "That conflict does not exist any more.")
        conflict, base = json.loads(found["conflict"] or "{}"), json.loads(found["base"])
        if not conflict or set(choice) != set(conflict) or any(v not in ("here", "there") for v in choice.values()):
            raise AppError("Choose a side for each field.")
        for field, side in choice.items():
            base[field] = conflict[field]["there" if side == "here" else "here"]  # so that only the chosen side counts as changed
        with self.db.write() as db:
            db.execute("UPDATE sync_items SET base=?,conflict='',state='ok',detail='',version='' WHERE id=?", (json.dumps(base), item))
            log(db, "sync.settled", found["key"], team=row["team_id"], item=found["task_id"] or "")
        with access.acting_as(access.SYSTEM):
            self.jobs.add("sync", {"sync": found["sync_id"]})


class _Run:
    """One pass over a project, as the actor of the sync."""

    def __init__(self, syncs: Syncs, row: dict):
        self.s, self.row, self.set, self.db = syncs, row, row["settings"], syncs.db
        self.design = board.read(row["design"])
        self.tracker = syncs.trackers[row["kind"]](syncs.connectors, syncs.connectors.get(row["connection_id"]), self.set)
        self.count = {"new_here": 0, "new_there": 0, "here": 0, "there": 0, "conflicts": 0, "errors": 0}
        self.team = {p["name"].lower(): p["name"] for p in syncs.people.who_can("work.read", row["team_id"])}
        self.there = {v.lower(): k for k, v in self.set["people"].items()}  # name there: name here

    # -- the two forms of a value ---------------------------------------------------------
    def _here(self, task: dict) -> dict:
        state = board.state_of(self.design, task["state"], task["stage"])
        return {**{f: task[f] for f in ("title", "description", "type", "priority", "due", "points")}, "owner": task["owner"], "state": state["id"]}

    def _read(self, item: dict) -> dict:
        """An item from outside in our own words. A state or type that nobody matched stays out."""
        found = {f: item[f] for f in ("title", "description", "priority", "due", "points")}
        found["title"], found["description"] = " ".join(found["title"].split())[:240] or item["key"], found["description"].strip()[:20000]
        found["state"], found["type"] = self.set["states"].get(item["state"]), self.set["types"].get(item["type"])
        name = item["owner"]
        found["owner"] = self.there.get(name.lower()) or self.there.get(item.get("owner_id", "").lower()) or name
        return found

    def _send(self, values: dict, item: dict | None) -> dict:
        """Our values in the words of the other side."""
        found = {}
        for f, v in values.items():
            if f == "state":
                names = [k for k, s in self.set["states"].items() if s == v]
                if names and not (item and item["state"] in names):
                    found[f] = names[0]
            elif f == "type":
                names = [k for k, t in self.set["types"].items() if t == v]
                if names and not (item and item["type"] in names):
                    found[f] = names[0]
            elif f == "owner":
                who = self.set["people"].get(v)
                if who or not v:
                    found[f] = who or ""
            else:
                found[f] = v
        return found

    def _fields(self) -> list[str]:
        return [f for f in FIELDS if self.set["owners"].get(f) != "off" and (f != "points" or self.set.get("points_field") or self.row["kind"] != "jira")]  # Jira has no common field for points

    # -- the pass -----------------------------------------------------------------------------
    def all(self) -> dict:
        now, since = time.time(), self.row["cursor"]
        seen: set[str] = set()
        for page in self.tracker.changed(max(0, since - OVERLAP) if since else 0, now):
            for item in page:
                if item["id"] not in seen:
                    seen.add(item["id"])
                    self._one(item)
            self._alive()
        for row in self._changed_here(seen):
            item = self.tracker.get(row["remote_id"])
            self._one(item, row) if item else self._note(row["id"], "gone", "This item does not exist there any more.")
        if self.set["send_new"]:
            self._send_new()
        if self.set["comments"]:
            self._comments_out()
        with self.db.write() as db:  # only now, so that a pass which stopped half way starts at the same place again
            db.execute("UPDATE syncs SET cursor=? WHERE id=?", (now, self.row["id"]))
        return self.count

    def _alive(self) -> None:
        with self.db.write() as db:
            db.execute("UPDATE syncs SET held=? WHERE id=?", (time.time() + 600, self.row["id"]))

    def _changed_here(self, seen: set[str]) -> list[dict]:
        rows = self.db.rows("SELECT i.*,t.version AS now FROM sync_items i JOIN tasks t ON t.id=i.task_id WHERE i.sync_id=? AND (i.version='' OR i.local<>t.version OR i.state='error' AND i.tries<?) AND i.state NOT IN ('gone','conflict')", self.row["id"], TRIES)
        return [r for r in rows if r["remote_id"] not in seen]

    def _task(self, task_id: str | None) -> dict | None:
        return self.db.one("SELECT * FROM tasks WHERE id=?", task_id) if task_id else None

    def _one(self, item: dict, row: dict | None = None) -> None:
        row = row or self.db.one("SELECT * FROM sync_items WHERE sync_id=? AND remote_id=?", self.row["id"], item["id"])
        try:
            if row and not row["task_id"]:  # it could not be taken over last time
                with self.db.write() as db:
                    db.execute("DELETE FROM sync_items WHERE id=?", (row["id"],))
                row = None
            if row is None:
                self._new_here(item)
                return
            task = self._task(row["task_id"])
            if not task:  # deleted here: it stays there, and does not come back
                if row["state"] != "gone":
                    self._note(row["id"], "gone", "The ticket was deleted here.")
                return
            self._merge(item, row, task)
        except ServiceError as exc:
            if exc.upstream_status is None or exc.upstream_status >= 500 or exc.upstream_status in (401, 403, 429):
                raise  # the service itself has a problem, so the whole pass stops and is repeated
            self._error(row, item, exc)
        except AppError as exc:
            self._error(row, item, exc)

    def _error(self, row: dict | None, item: dict, exc: AppError) -> None:
        self.count["errors"] += 1
        if row:
            with self.db.write() as db:
                db.execute("UPDATE sync_items SET state='error',detail=?,tries=tries+1,checked=? WHERE id=?", (str(exc)[:500], time.time(), row["id"]))
        else:
            with self.db.write() as db:
                db.execute("INSERT INTO sync_items(id,sync_id,project_id,remote_id,key,url,state,detail,base,version,local,checked) VALUES(?,?,?,?,?,?,'error',?,'{}','',0,?) ON CONFLICT DO NOTHING", (new_id(), self.row["id"], self.row["project_id"], item["id"], item["key"], item["url"], str(exc)[:500], time.time()))

    def _note(self, item: str, state: str, detail: str) -> None:
        with self.db.write() as db:
            db.execute("UPDATE sync_items SET state=?,detail=?,checked=? WHERE id=?", (state, detail, time.time(), item))

    def _merge(self, item: dict, row: dict, task: dict) -> None:
        here, there, base = self._here(task), self._read(item), json.loads(row["base"])
        take, send, conflict = {}, {}, {}
        for f in self._fields():
            a, b, was = here[f], there[f], base.get(f)
            if b is None and f in ("state", "type") or a == b:
                continue
            if f == "owner" and a and a not in self.set["people"] and b == was:
                continue  # nobody matched this person, so the other side cannot know them
            owner = self.set["owners"][f]
            changed_here, changed_there = a != was, b != was
            if owner == "here" or owner == "both" and changed_here and not changed_there:
                send[f] = a
            elif owner == "there" or changed_there and not changed_here:
                take[f] = b
            else:
                conflict[f] = {"here": a, "there": b}
        if take:
            self._take(task, take)
            self.count["here"] += 1
        if send:
            words = self._send(send, item)
            if words:
                self.tracker.update(item["id"], words, item["version"])
                item = self.tracker.get(item["id"]) or item
                self.count["there"] += 1
        task = self._task(task["id"])
        here, there = self._here(task), self._read(item)
        agreed = {f: base.get(f) if f in conflict else here[f] if here[f] == there[f] else there[f] if there[f] is not None else here[f] for f in FIELDS}
        self.count["conflicts"] += bool(conflict)
        with self.db.write() as db:
            db.execute("UPDATE sync_items SET base=?,version=?,local=?,key=?,url=?,state=?,detail=?,conflict=?,tries=0,checked=? WHERE id=?",
                       (json.dumps(agreed), item["version"], task["version"], item["key"], item["url"], "conflict" if conflict else "ok", "Both sides changed the same field." if conflict else "", json.dumps(conflict) if conflict else "", time.time(), row["id"]))
        if self.set["comments"]:
            self._comments_in(item["id"], row["id"], task["id"])

    def _take(self, task: dict, values: dict) -> None:
        values = dict(values)
        state = values.pop("state", None)
        if values:
            kept = {k: task[k] for k in ("title", "description", "owner", "priority", "points", "due", "type", "version", "parent_id")}
            if values.get("type") and values["type"] != task["type"]:
                kept["parent_id"] = None
            self.s.projects.update_task(task["id"], {**kept, **values})
        if state:
            self.s.projects.move_task(task["id"], None, None, state)

    # -- new items ----------------------------------------------------------------------------
    def _new_here(self, item: dict) -> None:
        if item["type"] not in self.set["types"]:
            return
        values = self._read(item)
        if values["state"] is None:
            raise AppError(f"The state {item['state']} is not matched to a state here.")
        ours = self.db.one("SELECT t.* FROM sync_sending k JOIN tasks t ON t.id=k.task_id WHERE k.sync_id=? AND k.task_id=?", self.row["id"], item.get("mark") or "")
        known = ours or self.db.one("SELECT * FROM tasks WHERE project_id=? AND source_url=?", self.row["project_id"], item["url"])
        if known and self.db.one("SELECT 1 AS ok FROM sync_items WHERE sync_id=? AND task_id=?", self.row["id"], known["id"]):
            return  # a copy that someone made there, with our mark on it
        base = values
        if known:  # we made it and the answer got lost, or it was imported before the sync began
            here = self._here(known)
            base = {f: v if v == here[f] or f == "owner" else UNKNOWN if ours else here[f] for f, v in values.items()}
        task = known["id"] if known else self.s.projects.add_task(self.row["project_id"], {**values, "source_url": item["url"]})["id"]
        now, link = self._task(task), new_id()
        with self.db.write() as db:
            if not db.execute("INSERT INTO sync_items(id,sync_id,project_id,task_id,remote_id,key,url,state,detail,base,version,local,checked) VALUES(?,?,?,?,?,?,?,'ok','',?,?,?,?) ON CONFLICT DO NOTHING",
                              (link, self.row["id"], self.row["project_id"], task, item["id"], item["key"], item["url"], json.dumps(base), "" if known else item["version"], now["version"], time.time())).rowcount:
                return
        if not known:
            self.count["new_here"] += 1
            self._history(item, task)
        if self.set["comments"]:
            self._comments_in(item["id"], link, task)

    def _history(self, item: dict, task: str) -> None:
        past = self.tracker.past(item["id"])
        stages = {s["id"]: s for s in self.design["states"]}
        with self.db.write() as db:
            for m in past["moves"]:
                a, b = (stages.get(self.set["states"].get(m[k])) for k in ("from", "to"))
                if b and m["time"]:
                    db.execute("INSERT INTO task_moves VALUES(?,?,?,?,?,?,?,?,?,?)", (new_id(), self.row["project_id"], task, m["time"], access.current().id, a and a["name"], b["name"], a and a["category"], b["category"], item["points"]))
        if self.set["files"]:
            for file in past["files"][:50]:
                if file["size"] <= FILE_LIMIT:
                    try:
                        self.s.tickets.attach(task, file["name"], self.tracker.file(file, FILE_LIMIT))
                    except AppError:
                        continue  # a type that is not allowed here

    def _send_new(self) -> None:
        rows = self.db.rows("SELECT t.* FROM tasks t WHERE t.project_id=? AND NOT EXISTS(SELECT 1 FROM sync_items i WHERE i.sync_id=? AND i.task_id=t.id) ORDER BY t.number LIMIT 500", self.row["project_id"], self.row["id"])
        for task in rows:
            values = self._here(task)
            words = self._send({f: values[f] for f in self._fields()}, None)
            if "type" not in words:
                continue
            # Written down first. If the answer gets lost, the mark on the item finds it again.
            with self.db.write() as db:
                again = not db.execute("INSERT INTO sync_sending(sync_id,project_id,task_id,created) VALUES(?,?,?,?) ON CONFLICT DO NOTHING", (self.row["id"], self.row["project_id"], task["id"], time.time())).rowcount
            made = self.tracker.find_mark(task["id"]) if again else None
            item = made or self.tracker.get(self.tracker.create(words, task["id"]))
            if not item:
                raise ServiceError("The new item could not be read back.")
            with self.db.write() as db:
                db.execute("UPDATE sync_sending SET remote_id=? WHERE sync_id=? AND task_id=?", (item["id"], self.row["id"], task["id"]))
                db.execute("INSERT INTO sync_items(id,sync_id,project_id,task_id,remote_id,key,url,state,detail,base,version,local,checked) VALUES(?,?,?,?,?,?,?,'ok','',?,?,?,?) ON CONFLICT DO NOTHING",
                           (new_id(), self.row["id"], self.row["project_id"], task["id"], item["id"], item["key"], item["url"], json.dumps({**values, **{k: v for k, v in self._read(item).items() if v is not None}}), item["version"], task["version"], time.time()))
                db.execute("UPDATE tasks SET source_url=? WHERE id=? AND source_url IS NULL", (item["url"], task["id"]))
            self.count["new_there"] += 1

    # -- comments --------------------------------------------------------------------------------
    def _comments_in(self, remote: str, link: str, task: str) -> None:
        known = {r["remote_id"] for r in self.db.rows("SELECT remote_id FROM sync_comments WHERE item_id=?", link)}
        for c in self.tracker.comments(remote):
            if c["id"] in known or not c["text"].strip():
                continue
            ours = re.search(r"\[([0-9a-f]{12})\]\s*$", c["text"])
            sent = ours and self.db.one("SELECT id FROM comments WHERE task_id=? AND id LIKE ?", task, ours[1] + "%")
            comment = sent["id"] if sent else new_id()
            with self.db.write() as db:
                if db.execute("INSERT INTO sync_comments VALUES(?,?,?,?) ON CONFLICT DO NOTHING", (link, self.row["project_id"], c["id"], comment)).rowcount and not sent:
                    db.execute("INSERT INTO comments(id,task_id,project_id,person_id,author,text,created) VALUES(?,?,?,?,?,?,?)", (comment, task, self.row["project_id"], access.current().id, c["author"][:120], c["text"][:20000], c["time"]))

    def _comments_out(self) -> None:
        rows = self.db.rows("""SELECT c.id,c.text,c.author,i.id AS item,i.remote_id FROM comments c JOIN sync_items i ON i.task_id=c.task_id AND i.sync_id=?
            WHERE c.person_id<>? AND i.state<>'gone' AND NOT EXISTS(SELECT 1 FROM sync_comments k WHERE k.comment_id=c.id) ORDER BY c.created LIMIT 500""", self.row["id"], access.current().id)
        for c in rows:
            text = f"{c['author']}: {c['text']}\n[{c['id'][:12]}]"  # the last line finds it again if the answer gets lost
            sent = next((x["id"] for x in self.tracker.comments(c["remote_id"]) if f"[{c['id'][:12]}]" in x["text"]), None) or self.tracker.comment(c["remote_id"], text)
            with self.db.write() as db:
                db.execute("INSERT INTO sync_comments VALUES(?,?,?,?) ON CONFLICT DO NOTHING", (c["item"], self.row["project_id"], sent, c["id"]))


