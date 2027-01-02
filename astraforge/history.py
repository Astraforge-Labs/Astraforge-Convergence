# SPDX-License-Identifier: AGPL-3.0-only
"""The history: who changed what, when, and from what to what.

Each event is written in the same transaction as its change. A sealer then adds a number and a keyed hash that
includes the hash before it, so a changed or removed event is found later. The key is in the vault, so someone who
can only change the database cannot make new hashes.
"""

from __future__ import annotations

import csv
import datetime
import hashlib
import hmac
import io
import json
import os
import secrets
import time
from pathlib import Path

from . import access
from .db import Database
from .errors import AppError
from .vault import Vault

EVENTS = {
    "ai.limit": "Set an AI limit",
    "ai.policy": "Changed the AI rules",
    "careful.changed": "Changed the check for sensitive data",
    "careful.found": "Sent something after the check for sensitive data",
    "careful.stopped": "Stopped sensitive data",
    "careful.wrong": "Reported a wrong finding",
    "ai.stopped": "Stopped or started all AI work",
    "application.added": "Added application",
    "application.changed": "Changed application",
    "application.imported": "Imported applications",
    "application.removed": "Removed application",
    "account.connected": "Connected their company sign-in",
    "account.disconnected": "Disconnected their company sign-in",
    "account.password_off": "Turned off their password",
    "account.failed": "Sign-in refused",
    "account.joined": "Joined",
    "account.password": "Changed their password",
    "account.reset": "Reset their sign-in",
    "account.reset_link": "Made a sign-in reset link",
    "account.setup": "Set up the first account",
    "account.signed_in": "Signed in",
    "account.signed_out": "Signed out",
    "account.signed_out_everywhere": "Signed out everywhere",
    "approval.asked": "Asked for approval",
    "approval.confirmed": "Approved change",
    "chatgpt.signed_in": "Signed in to ChatGPT",
    "chatgpt.signed_out": "Signed out of ChatGPT",
    "connection.added": "Added connection",
    "connection.removed": "Removed connection",
    "conversation.created": "Started a conversation",
    "conversation.deleted": "Deleted a conversation",
    "conversation.renamed": "Renamed a conversation",
    "data.moved": "Moved work in",
    "plan.agreed": "Said yes to a plan of the AI",
    "plan.asked": "Asked the AI for a change",
    "plan.finished": "Finished a plan of the AI",
    "plan.undone": "Took back a plan of the AI",
    "made.shared": "Shared something they made",
    "device.allowed": "Allowed a device",
    "division.created": "Added division",
    "draft.discarded": "Discarded a draft",
    "draft.saved": "Saved a draft",
    "board.designed": "Changed the board design",
    "view.removed": "Removed a board view",
    "view.saved": "Saved a board view",
    "channel.removed": "Removed the team channel",
    "channel.saved": "Saved the team channel",
    "comment.added": "Added a comment",
    "comment.changed": "Changed a comment",
    "comment.removed": "Removed a comment",
    "folder.added": "Added an own folder",
    "folder.changed": "Changed an own folder",
    "folder.removed": "Removed an own folder",
    "library.added": "Added an own file",
    "library.changed": "Renamed an own file",
    "library.removed": "Deleted an own file",
    "file.added": "Added a file",
    "file.removed": "Removed a file",
    "mail.saved": "Saved the mail server",
    "work.linked": "Linked work",
    "project.shared": "Changed what other teams see",
    "sprint.added": "Added a sprint",
    "sprint.changed": "Changed a sprint",
    "sprint.closed": "Closed a sprint",
    "sprint.removed": "Removed a sprint",
    "sprint.started": "Started a sprint",
    "task.planned": "Planned a task",
    "task.waits": "Set a task to wait",
    "task.waits_not": "Ended the wait of a task",
    "change.asked": "Asked for a change review",
    "change.decided": "Decided about a change",
    "deadlines.saved": "Saved the deadlines for issues",
    "environment.added": "Added an environment",
    "environment.changed": "Changed an environment",
    "environment.locked": "Locked or opened an environment",
    "environment.removed": "Removed an environment",
    "exception.asked": "Asked for an exception",
    "exception.decided": "Decided about an exception",
    "exception.ended": "Ended an exception",
    "freeze.added": "Added a freeze",
    "freeze.ended": "Ended a freeze",
    "issue.marked": "Marked an issue",
    "issue.split": "Split an issue",
    "issues.branch": "Chose the branch for issues",
    "proof.kept": "Kept a signed result",
    "release.asked": "Asked for a release",
    "account.rescued": "Became administrator by a command on the server",
    "access.refused": "Was refused",
    "keep.changed": "Changed how long data stays",
    "keep.cleaned": "Deleted old data",
    "item.closed": "Changed who can see a confidential item",
    "person.handed_over": "Handed over the work of someone who leaves",
    "release.expired": "An approval ended",
    "release.went": "Let a pipeline go on",
    "release.stopped": "Stopped a pipeline",
    "second.asked": "Asked a second person",
    "second.decided": "Answered as the second person",
    "second.nobody": "Changed something alone that needs two people",
    "connection.changed": "Changed a connection",
    "connection.access": "Changed who may use a connection",
    "client.renewed": "Renewed a service account",
    "release.decided": "Decided about a release",
    "release.finished": "Finished a release",
    "release.reviewed": "Reviewed an emergency release",
    "release.started": "Started a release",
    "tests.added": "Added test results",
    "connection.signed_in": "Signed in to a connection again",
    "job.retried": "Started a failed job again",
    "look.changed": "Changed the look for everyone",
    "membership.given": "Gave role",
    "membership.kept": "Kept the last administrator",
    "membership.removed": "Removed role",
    "model.added": "Added model",
    "model.asked": "Used a model",
    "model.changed": "Changed model",
    "model.removed": "Removed model",
    "group.added": "Added group",
    "group.changed": "Changed group",
    "group.removed": "Removed group",
    "person.added": "Added person",
    "person.changed": "Changed person",
    "person.disabled": "Disabled person",
    "person.enabled": "Enabled person",
    "person.invited": "Invited",
    "person.uninvited": "Withdrew an invitation",
    "project.changed": "Changed project",
    "project.created": "Created project",
    "project.deleted": "Deleted project",
    "provisioning.added": "Added provisioning",
    "provisioning.paused": "Paused provisioning",
    "provisioning.removed": "Removed provisioning",
    "provisioning.resumed": "Resumed provisioning",
    "newcomers.changed": "Changed what new people start with",
    "provider.removed": "Removed company sign-in",
    "provider.saved": "Saved company sign-in",
    "provider.switched": "Turned a company sign-in on or off",
    "provider.tested": "Tested a company sign-in",
    "signin.only": "Changed whether passwords count",
    "feedback.added": "Sent feedback",
    "feedback.reviewed": "Answered feedback",
    "feedback.removed": "Removed feedback",
    "feature.switched": "Switched a feature",
    "update.group": "Chose an update group",
    "update.known": "Read a signed release list",
    "release.activated": "Switched the release",
    "role.updated": "Changed a built-in role",
    "role.removed": "Removed role from the list",
    "role.saved": "Saved role",
    "scan.saved": "Scanned",
    "task.added": "Added task",
    "task.changed": "Changed task",
    "task.deleted": "Deleted task",
    "task.restored": "Brought back task",
    "task.gone": "Deleted task for good",
    "task.imported": "Imported tasks",
    "task.linked": "Linked task",
    "task.moved": "Moved task",
    "guest.added": "Role for one project given",
    "guest.removed": "Role for one project removed",
    "team.changed": "Team changed",
    "team.created": "Added team",
    "token.created": "Made a token",
    "token.revoked": "Revoked a token",
}
PRIVATE = {
    "description",
    "content",
    "text",
    "body",
    "key",
    "password",
    "token",
    "secret",
    "config",
    "secret_ref",
    "client_secret",
}  # only the fact of a change is kept
SEALED = (
    "id",
    "time",
    "event",
    "action",
    "target",
    "result",
    "team_id",
    "person_id",
    "person",
    "item",
    "old_values",
    "new_values",
)
LATE = 900  # an event should be sealed within this time


def _safe(values: dict | None) -> str | None:
    if not values:
        return None
    return json.dumps(
        {k: "(not shown)" if k in PRIVATE and v else v[:300] if isinstance(v, str) else v for k, v in values.items()},
        sort_keys=True,
        ensure_ascii=False,
    )


def changes(old, new: dict) -> dict:
    """`before` and `after` for `log`, with only the fields that changed. `old` is a row or a dict."""
    names = [k for k in new if old[k] != new[k]]
    return {"before": {k: old[k] for k in names}, "after": {k: new[k] for k in names}}


def log(
    db,
    event: str,
    target: str,
    result: str = "done",
    team: str = "",
    item: str = "",
    before: dict | None = None,
    after: dict | None = None,
) -> None:
    """Record what happened. Never pass keys, prompts or file contents here."""
    person = access.nobody_or_current()
    db.execute(
        "INSERT INTO activity(time,event,action,target,result,team_id,person_id,person,item,old_values,new_values) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            time.time(),
            event,
            EVENTS[event],
            target[:300],
            (f"{result[:200]}. {access.helped_by()}" if access.helped_by() else result)[:300],
            team,
            person.id,
            person.name,
            item,
            _safe(before),
            _safe(after),
        ),
    )


class History:
    def __init__(self, db: Database, vault: Vault, copy_to: str | None = None):
        self.db, self.vault = db, vault
        self.folder = Path(copy_to) if copy_to else None

    # -- reading ------------------------------------------------------------------
    def _where(self, q: dict) -> tuple[str, list]:
        where, values = access.only("history.read")
        where, values = f"({where} OR person_id=?)", [*values, access.current().id]
        for word in str(q.get("search") or "").lower().split()[:5]:
            pattern = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where += " AND (lower(action) LIKE ? ESCAPE '\\' OR lower(target) LIKE ? ESCAPE '\\' OR lower(person) LIKE ? ESCAPE '\\')"
            values += [pattern] * 3
        for name in ("team_id", "event", "item"):
            if q.get(name):
                where += f" AND {name}=?"
                values.append(str(q[name]))
        for name, sign in (("since", ">="), ("until", "<")):
            if q.get(name):
                try:
                    day = datetime.datetime.fromisoformat(str(q[name])).replace(tzinfo=datetime.UTC)
                except ValueError:
                    raise AppError("Enter a real date.") from None
                where += f" AND time{sign}?"
                values.append((day + datetime.timedelta(days=name == "until")).timestamp())
        return where, values

    def list(self, q: dict, limit: int = 100) -> list[dict]:
        where, values = self._where(q)
        if str(q.get("older") or "").isdigit():
            where += " AND id<?"
            values.append(int(q["older"]))
        rows = self.db.rows(
            f"SELECT id,time,event,action,target,result,team_id AS team,person,item,old_values AS before,new_values AS after FROM activity WHERE {where} ORDER BY id DESC LIMIT ?",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *values,
            limit,
        )
        return [{**r, "before": json.loads(r["before"] or "{}"), "after": json.loads(r["after"] or "{}")} for r in rows]

    def export(self, q: dict) -> dict:
        kind = q.get("format", "csv")
        if kind not in ("csv", "jsonl"):
            raise AppError("Choose CSV or JSON lines.")
        rows = self.list({k: v for k, v in q.items() if k != "older"}, 50000)
        for row in rows:
            row["time"] = datetime.datetime.fromtimestamp(row["time"], datetime.UTC).isoformat(timespec="seconds")
        if kind == "jsonl":
            text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        else:
            out = io.StringIO()
            sheet = csv.writer(out)
            names = ["time", "person", "event", "action", "target", "result", "team", "item", "before", "after"]
            sheet.writerow(names)
            for row in rows:
                cells = [
                    json.dumps(row[n], ensure_ascii=False) if isinstance(row[n], dict) else str(row[n]) for n in names
                ]
                sheet.writerow(
                    ["'" + c if c[:1] in ("=", "+", "-", "@", "\t", "\r") else c for c in cells]
                )  # so that Excel does not run it as a formula
            text = out.getvalue()
        return {"name": f"astraforge-history.{kind}", "text": text, "rows": len(rows)}

    # -- sealing --------------------------------------------------------------------
    def _key(self) -> bytes:
        found = self.vault.get("history-key")
        if not found:
            blob = self.vault.protector.seal("history-key", json.dumps({"key": secrets.token_hex(32)}).encode())
            with self.db.write() as db:  # when two servers start together, the first one wins
                if db.execute("SELECT 1 FROM seals LIMIT 1").fetchone():
                    raise AppError(
                        "The key of the history is missing. Restore it from a backup before new events can be sealed."
                    )
                db.execute("INSERT INTO secrets VALUES('history-key',?) ON CONFLICT(ref) DO NOTHING", (blob,))
            found = self.vault.get("history-key")
        return bytes.fromhex(found["key"])

    @staticmethod
    def _hash(key: bytes, previous: str, number: int, row) -> str:
        text = json.dumps([previous, number, *(row[n] for n in SEALED)], ensure_ascii=False)
        return hmac.new(key, text.encode(), hashlib.sha256).hexdigest()

    def seal(self) -> int:
        """Numbers every new event. Events commit in any order, so the number is given here and not when they are written."""
        with access.acting_as(access.SYSTEM):
            key, total = self._key(), 0
            while True:
                with self.db.write() as db:
                    self.db.lock(db, "locks", "history")
                    last = db.execute("SELECT number,hash FROM seals ORDER BY number DESC LIMIT 1").fetchone()
                    number, previous = (last["number"], last["hash"]) if last else (0, "")
                    rows = db.execute(
                        f"SELECT {','.join('a.' + n for n in SEALED)} FROM activity a WHERE NOT EXISTS(SELECT 1 FROM seals s WHERE s.activity_id=a.id) ORDER BY a.id LIMIT 1000"
                    ).fetchall()
                    lines = []
                    for row in rows:
                        number += 1
                        previous = self._hash(key, previous, number, row)
                        db.execute("INSERT INTO seals VALUES(?,?,?)", (number, row["id"], previous))
                        lines.append(
                            json.dumps(
                                {"number": number, "hash": previous, **{n: row[n] for n in SEALED}}, ensure_ascii=False
                            )
                        )
                    if lines and self.folder:
                        self._copy(
                            lines
                        )  # before the commit: a line may appear twice after a crash, but is never missing
                total += len(rows)
                if len(rows) < 1000:
                    return total

    def _copy(self, lines: list[str]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        name = datetime.datetime.now(datetime.UTC).strftime("history-%Y-%m.jsonl")
        with open(self.folder / name, "a", encoding="utf-8", newline="\n") as file:
            file.write("\n".join(lines) + "\n")
            file.flush()
            os.fsync(file.fileno())

    def check(self) -> dict:
        """Looks for changed, removed and unsealed events, and compares with the outside copy when there is one."""
        problems, previous, expected = [], "", 0
        with access.acting_as(access.SYSTEM):
            key, after, seen = self._key(), 0, {}
            while True:
                rows = self.db.rows(
                    f"SELECT s.number,s.hash,s.activity_id,{','.join('a.' + n for n in SEALED)} FROM seals s LEFT JOIN activity a ON a.id=s.activity_id WHERE s.number>? ORDER BY s.number LIMIT 2000",
                    after,
                )
                for row in rows:
                    expected += 1
                    if row["number"] != expected:
                        problems.append(f"Events {expected} to {row['number'] - 1} are missing.")
                        expected = row["number"]
                    elif row["id"] is None:
                        problems.append(f"Event {expected} was removed.")
                    elif not hmac.compare_digest(self._hash(key, previous, expected, row), row["hash"]):
                        problems.append(f"Event {expected} was changed.")
                    previous = row["hash"]
                    if self.folder:
                        seen[expected] = previous
                if not rows:
                    break
                after = rows[-1]["number"]
            late = self.db.one(
                "SELECT count(*) AS n FROM activity a WHERE a.time<? AND NOT EXISTS(SELECT 1 FROM seals s WHERE s.activity_id=a.id)",
                time.time() - LATE,
            )["n"]
        if late:
            problems.append(f"{late} older events were never sealed.")
        copied = self._compare(seen, problems) if self.folder else None
        return {"events": expected, "copied": copied, "problems": problems[:100]}

    def _compare(self, seen: dict[int, str], problems: list[str]) -> int:
        found: dict[int, str] = {}
        for file in sorted(self.folder.glob("history-*.jsonl")):
            for line in file.read_text(encoding="utf-8").splitlines():
                try:
                    entry = json.loads(line)
                    number, value = entry["number"], entry["hash"]
                except (ValueError, KeyError, TypeError):
                    problems.append(f"A line in {file.name} is damaged.")
                    continue
                if seen.get(number) != value:
                    problems.append(f"Event {number} is in the outside copy, but not the same in the database.")
                found[number] = value
        missing = sum(1 for n in seen if found and n >= min(found) and n not in found)
        if missing or seen and not found:
            problems.append(f"{missing or len(seen)} events are missing from the outside copy.")
        return len(found)


def check_command(db: Database, vault: Vault) -> int:
    """astraforge history check"""
    history = History(db, vault, os.environ.get("ASTRAFORGE_HISTORY_COPY"))
    history.seal() if not history.folder else None
    found = history.check()
    print(
        f"{found['events']} events checked."
        + (f" {found['copied']} in the outside copy." if found["copied"] is not None else "")
    )
    for problem in found["problems"]:
        print(problem)
    print(
        "Problems found. Keep the database as it is and look into them."
        if found["problems"]
        else "Nothing was changed or removed."
    )
    return 1 if found["problems"] else 0
