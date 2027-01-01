# SPDX-License-Identifier: AGPL-3.0-only
"""Several servers on one database: who is running, and which release does the background work.

During a blue-green update the new release starts beside the old one. Both answer requests, but only the active one
runs jobs, so that a new version cannot touch data in the background before someone has switched to it.
"""

from __future__ import annotations

import json
import os
import re
import time

from . import __version__, access
from .db import MIGRATIONS, Database, new_id
from .errors import AppError
from .history import log

ALIVE = 180


class Release:
    def __init__(self, db: Database, name: str | None = None):
        self.db, self.id, self.started = db, new_id(), time.time()
        self.name = name or os.environ.get("ASTRAFORGE_RELEASE") or __version__
        self.kept, self.asked = True, 0.0

    def active(self) -> bool:
        """Whether this server may run jobs. With no choice made, every server may."""
        if self.asked < time.time() - 5:
            with access.acting_as(access.SYSTEM):
                chosen = self.db.setting("active_release")
            self.kept, self.asked = chosen in ("", self.name), time.time()
        return self.kept

    def beat(self) -> None:
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute(
                "INSERT INTO servers VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET seen=excluded.seen",
                (self.id, self.name, __version__, self.started, time.time()),
            )
            db.execute("DELETE FROM servers WHERE seen<?", (time.time() - 86400,))

    def servers(self) -> list[dict]:
        return self.db.rows(
            "SELECT name AS release,version,started,seen FROM servers WHERE seen>? ORDER BY name,started",
            time.time() - ALIVE,
        )


def activate(db: Database, name: str) -> None:
    if not re.fullmatch(r"[\w.-]{1,60}", name):
        raise AppError("The name of a release has letters, digits, dots and dashes.")
    with access.acting_as(access.SYSTEM):
        old = db.setting("active_release")
        db.set_setting("active_release", name)
        with db.write() as open_db:
            log(open_db, "release.activated", name, before={"release": old}, after={"release": name})


def system(app) -> dict:
    """The administrator's page: what runs, what waits and what fails. No content and no names of people."""
    db, now = app.db, time.time()
    with access.acting_as(access.SYSTEM):
        waiting = db.one("SELECT count(*) AS n,min(run_after) AS oldest FROM jobs WHERE status='waiting'")
        last = {
            r["kind"]: r["at"]
            for r in db.rows("SELECT kind,max(finished) AS at FROM jobs WHERE status='done' GROUP BY kind")
        }
        found = {
            "version": __version__,
            "tables": len(MIGRATIONS),
            "release": app.release.name,
            "active": db.setting("active_release"),
            "servers": app.release.servers(),
            "waiting": waiting["n"],
            "waiting_since": waiting["oldest"] if waiting["oldest"] and waiting["oldest"] < now else None,
            "running": db.one("SELECT count(*) AS n FROM jobs WHERE status='running'")["n"],
            "dead": app.jobs.dead(),
            "schedules": [
                {
                    "kind": k,
                    "every": s,
                    "last": last.get(k),
                    "late": app.release.started < now - 2 * s - 120 and (last.get(k) or 0) < now - 2 * s - 120,
                }
                for k, s in sorted(app.jobs.schedules.items())
            ],
            "failing_connections": db.one("SELECT count(*) AS n FROM connections WHERE status='failing'")["n"],
            "paused_provisioning": db.one("SELECT count(*) AS n FROM scim_clients WHERE paused IS NOT NULL")["n"],
            "unsealed": db.one(
                "SELECT count(*) AS n FROM activity a WHERE a.time<? AND NOT EXISTS(SELECT 1 FROM seals s WHERE s.activity_id=a.id)",
                now - 900,
            )["n"],
        }
    found["backup"] = json.loads(db.setting("last_backup", "null"))
    problem = getattr(getattr(app.vault.protector, "master", None), "problem", None)
    problems = []
    if app.release.started < now - 86400 and (not found["backup"] or found["backup"]["time"] < now - 8 * 86400):
        problems.append(
            "There was no backup with AstraForge for more than a week. Make one with: astraforge --config FOLDER backup FILE"
        )
    if problem:
        problems.append("The key service failed: " + problem[1])
    for text, count in (
        (" jobs failed for good. See the list below.", len(found["dead"])),
        (" connections do not work. Their teams can test them.", found["failing_connections"]),
        (" provisioning tools are paused. See Teams, Company sign-in.", found["paused_provisioning"]),
        (" events of the history are not sealed.", found["unsealed"]),
    ):
        if count:
            problems.append(f"{count}{text}")
    known = app.updates.known()
    if known and known["late"]:
        problems.append(
            f"Version {known['version']} fixes a security problem and should have been installed before {known['deadline']}."
        )
    if getattr(app.db, "open_link", False):
        problems.append(
            "The connection to the database can be read or replaced by someone in the network between. Add sslmode=verify-full to ASTRAFORGE_DATABASE."
        )
    problems += [f"The schedule {s['kind']} is late." for s in found["schedules"] if s["late"]]
    if found["waiting_since"] and found["waiting_since"] < now - 600:
        problems.append("Jobs wait for more than 10 minutes. Check that a server of the active release runs.")
    if found["active"] and found["active"] not in {s["release"] for s in found["servers"]}:
        problems.append(f"No server of the active release {found['active']} runs, so no jobs run.")
    return {**found, "problems": problems}
