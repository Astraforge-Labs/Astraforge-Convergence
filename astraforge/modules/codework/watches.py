# SPDX-License-Identifier: AGPL-3.0-only
"""Watches repositories, so that work done elsewhere finds its ticket.

It looks every five minutes, or at once when the code host calls. Branches, pull requests, commits and pipeline runs
that name a ticket, such as PAY-12, are linked to it, and a pull request keeps its real state: draft, open, merged or closed.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from ... import access
from ...db import Database, new_id
from ...errors import AppError, Conflict, ServiceError
from ...github import check_any_repo
from ...history import log
from ...tickets import TICKET

HOSTS = ("github", "gitlab", "azure-devops")
EVERY, OVERLAP, FIRST, PULLS = 300, 600, 30 * 86400, 50
GONE = "This repository is not watched any more."


class Watches:
    def __init__(self, db: Database, github, people, jobs, tickets, vault):
        self.db, self.github, self.connectors, self.people, self.jobs, self.tickets, self.vault = (
            db,
            github,
            github.connectors,
            people,
            jobs,
            tickets,
            vault,
        )
        jobs.every("code.plan", EVERY, lambda payload, job: self.plan())
        jobs.handlers["code"] = lambda payload, job: self.run(**payload)

    # -- settings --------------------------------------------------------------------------
    def _row(self, watch: str) -> dict:
        row = self.db.one("SELECT * FROM code_watches WHERE id=?", watch)
        access.reach(row and row["team_id"], "connection.read", ("connection", "work"), GONE)
        return row

    def of(self, connection: str) -> list[dict]:
        row = self.connectors.get(connection)
        return [
            {**r, "hook": bool(r["hook"])}
            for r in self.db.rows(
                "SELECT id,repo,owner,ran,error,found,CASE WHEN secret='' THEN 0 ELSE 1 END AS hook FROM code_watches WHERE connection_id=? AND team_id=? ORDER BY lower(repo)",
                connection,
                row["team_id"],
            )
        ]

    def add(self, connection: str, repo: str) -> dict:
        """Whoever adds it lends it their rights: it stops when this person may no longer edit work in the team."""
        row = self.connectors.shared(self.connectors.get(connection))
        repo = check_any_repo(str(repo or "").strip())
        if row["connector"] not in HOSTS:
            raise AppError("Choose a GitHub, GitLab or Azure DevOps connection.")
        access.require("work.edit", row["team_id"])
        self.github.branches(connection, repo)  # it has to exist and be readable
        me, watch = access.current(), new_id()
        with self.db.write() as db:
            if (
                db.execute("SELECT count(*) AS n FROM code_watches WHERE team_id=?", (row["team_id"],)).fetchone()["n"]
                >= 200
            ):
                raise AppError("A team can watch 200 repositories.")
            if not db.execute(
                "INSERT INTO code_watches(id,team_id,connection_id,repo,owner_id,owner,secret,created) VALUES(?,?,?,?,?,?,'',?) ON CONFLICT DO NOTHING",
                (watch, row["team_id"], connection, repo, me.id, me.name, time.time()),
            ).rowcount:
                raise Conflict("Your team watches this repository already.")
            log(db, "code.watched", repo, "on", row["team_id"], connection)
        self._soon(watch, "new")
        return {"id": watch}

    def remove(self, watch: str) -> None:
        row = self._row(watch)
        with self.db.write() as db:
            db.execute("DELETE FROM code_watches WHERE id=?", (watch,))
            log(db, "code.watched", row["repo"], "off", row["team_id"], row["connection_id"])

    def ask(self, watch: str) -> dict:
        self._row(watch)
        return {"job": self._soon(watch, f"ask:{int(time.time() // 5)}")}

    def _soon(self, watch: str, why: str, delay: int = 0) -> str:
        with access.acting_as(access.SYSTEM):
            return self.jobs.add("code", {"watch": watch}, once=f"code:{watch}:{why}", delay=delay)

    # -- webhooks --------------------------------------------------------------------------
    def hook(self, watch: str) -> dict:
        row, secret = self._row(watch), secrets.token_urlsafe(32)
        kind = self.connectors.get(row["connection_id"])["connector"]
        kept = (
            "vault:" + self.vault.put({"secret": secret})
            if kind == "github"
            else hashlib.sha256(secret.encode()).hexdigest()
        )  # GitHub signs with it, so it has to be readable
        with self.db.write() as db:
            db.execute("UPDATE code_watches SET secret=? WHERE id=?", (kept, watch))
            log(db, "code.hook", row["repo"], team=row["team_id"], item=row["connection_id"])
        return {"secret": secret, "path": f"/hooks/code/{watch}", "kind": kind}

    def rung(self, watch: str, body: bytes, headers: dict) -> bool:
        """A call is only a reason to look. Nothing in it is believed."""
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT secret FROM code_watches WHERE id=?", watch)
            if not row or not row["secret"]:
                return False
            if row["secret"].startswith("vault:"):
                key = self.vault.get(row["secret"][6:]).get("secret", "")
                good = hmac.compare_digest(
                    "sha256=" + hmac.new(key.encode(), body, hashlib.sha256).hexdigest(),
                    headers.get("x-hub-signature-256", ""),
                )
            else:  # GitLab has its own header, and Azure DevOps sends one of our choice
                given = headers.get("x-gitlab-token") or headers.get("x-astraforge-secret") or ""
                good = hmac.compare_digest(hashlib.sha256(given.encode()).hexdigest(), row["secret"])
        if good:
            self._soon(watch, f"hook:{int(time.time() // 10)}", 2)
        return good

    # -- looking ------------------------------------------------------------------------------
    def plan(self) -> dict:
        rows = self.db.rows("SELECT id FROM code_watches")
        for row in rows:
            self._soon(row["id"], str(int(time.time() // EVERY)))
        return {"repositories": len(rows)}

    def _actor(self, row: dict) -> access.Actor:
        owner = (
            access.LOCAL_PERSON
            if row["owner_id"] == access.LOCAL_PERSON.id and not self.db.shared
            else self.people.actor(row["owner_id"])
        )
        if not owner or not owner.can("work.edit", row["team_id"]) or not owner.can("connection.use", row["team_id"]):
            raise AppError(
                f"{row['owner']} may not use this connection or edit work any more. Someone else has to watch the repository."
            )
        rights = owner.within(row["team_id"]).rights[row["team_id"]] & {
            "work.read",
            "work.edit",
            "connection.read",
            "connection.use",
            "code.read",
            "pipeline.read",
        }
        return access.Actor(f"code:{row['id']}", f"Repository: {row['repo']}"[:80], {row["team_id"]: frozenset(rights)})

    def run(self, watch: str) -> dict:
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            row = db.execute(
                "UPDATE code_watches SET held=? WHERE id=? AND held<? RETURNING *",
                (time.time() + 600, watch, time.time()),
            ).fetchone()
        if not row:
            return {"skipped": True}  # removed, or running somewhere else
        row, now, error, found = dict(row), time.time(), "", None
        try:
            with access.acting_as(self._actor(row), ("connection.use", "work.edit")):
                found = self._look(row, row["cursor"] - OVERLAP if row["cursor"] else now - FIRST)
        except AppError as exc:
            error = str(exc)
            if isinstance(exc, ServiceError):
                raise
        except Exception:
            error = "Something unexpected stopped this. It starts again."
            raise
        finally:
            with access.acting_as(access.SYSTEM), self.db.write() as db:  # the time moves on only after a complete look
                db.execute(
                    "UPDATE code_watches SET held=0,ran=?,error=?,cursor=CASE WHEN ?=1 THEN ? ELSE cursor END,found=found+? WHERE id=?",
                    (time.time(), error, int(found is not None), now, found or 0, watch),
                )
        return {"links": found or 0}

    def _look(self, row: dict, since: float) -> int:
        team, repo, connection, found = row["team_id"], row["repo"], row["connection_id"], 0
        info = self.github.branches(connection, repo)
        for name in info["branches"]:
            if TICKET.search(name.upper()):
                found += self.tickets.record(
                    team, name, "branch", self.github.branch_url(connection, repo, name), name, "", 1.0, fresh=True
                )  # no time, because a branch does not say when it was made
        for n, pull in enumerate(self.github.pulls(connection, repo, since)):
            text = f"{pull['branch']} {pull['text']}"
            if n < PULLS:
                text += " " + " ".join(self.github.pull_commits(connection, repo, pull["number"]))
            found += self.tickets.record(
                team,
                text,
                "pull",
                pull["url"],
                f"{repo} #{pull['number']} {pull['title']}",
                pull["state"],
                pull["at"],
                fresh=True,
            )
        for commit in self.github.commits_since(connection, repo, info["default"], since):
            if TICKET.search(commit["text"].upper()):
                found += self.tickets.record(
                    team,
                    commit["text"],
                    "commit",
                    commit["url"],
                    f"{commit['sha'][:8]} {commit['text'].splitlines()[0]}",
                    "",
                    commit["at"],
                    fresh=True,
                )
        try:
            self.github.runs(connection, repo)  # links each run by itself
        except ServiceError as exc:
            if exc.upstream_status not in (403, 404):  # a key without the right to read pipelines still links the rest
                raise
        return found
