# SPDX-License-Identifier: AGPL-3.0-only
"""Change requests and incidents in ServiceNow. A release can wait for the approval that was given there, and an emergency or a failed release can open an incident."""

from __future__ import annotations

import re
import time
from urllib.parse import quote, urlencode

from ... import access, net
from ...connector import manifest
from ...db import Database, new_id
from ...errors import AppError, Conflict, NotFound
from ...history import log
from ...releases import Check

FRESH = 600  # an approval is asked for again when it is older than this
TABLES = {"CHG": "change_request", "INC": "incident"}
STATES = {
    "1": "new",
    "2": "in progress",
    "3": "on hold",
    "6": "resolved",
    "7": "closed",
    "8": "canceled",
}  # what an incident has instead of an approval


class Outside(Check):
    id, title = "servicenow", "Needs an approved change request in ServiceNow"

    def __init__(self, db: Database, connectors, approvals):
        self.db, self.connectors, self.approvals = db, connectors, approvals
        approvals.accept("outside_change", "connection.change", self._create)

    def _call(self, row: dict, path: str, data=None, **query):
        if data is not None:
            self.connectors.writes(row)
        values = {**row["config"], **self.connectors.vault.get(row["secret_ref"])}
        headers = {"Accept": "application/json", **self.connectors._auth(row, manifest("servicenow"), values)}
        return net.request_json(
            f"https://{quote(row['config']['instance'])}.service-now.com/api/now/table/{path}"
            + ("?" + urlencode(query) if query else ""),
            data=data,
            headers=headers,
        )["result"]

    def _connection(self, connection: str, team: str) -> dict:
        row = self.connectors.get(connection)
        if row["connector"] != "servicenow" or row["team_id"] != team:
            raise NotFound("Choose a ServiceNow connection of this team.")
        return row

    def _release(self, release: str, incident: bool = False) -> dict:
        row = self.db.one(
            "SELECT r.id,r.team_id,r.version,r.state,r.repo,r.commit_id,r.reason,r.emergency,e.name AS place FROM releases r LEFT JOIN environments e ON e.id=r.environment_id WHERE r.id=?",
            release,
        )
        access.reach(
            row and row["team_id"],
            "pipeline.read",
            ("pipeline", "work", "connection"),
            "That release does not exist any more.",
        )
        if row["state"] not in ("asked", "approved") and not incident:
            raise Conflict("This release has started already, so only an incident can be added.")
        return row

    def _read(self, row: dict, number: str) -> dict:
        table = TABLES[number[:3]]
        found = self._call(
            row,
            table,
            sysparm_query=f"number={number}",
            sysparm_limit="1",
            sysparm_fields="sys_id,number,state,approval,short_description",
            sysparm_exclude_reference_link="true",
        )
        if not found:
            raise NotFound(f"ServiceNow has no {number}.")
        return self._shape(row, table, found[0])

    @staticmethod
    def _shape(row: dict, table: str, found: dict) -> dict:
        if table == "incident":
            found = {**found, "approval": STATES.get(str(found.get("state") or ""), "")}
        return {
            **found,
            "url": f"https://{row['config']['instance']}.service-now.com/nav_to.do?uri={table}.do?sys_id={found['sys_id']}",
        }

    def link(self, release: str, connection: str, number: str) -> dict:
        """Links a change request, or the incident behind an emergency."""
        number = str(number or "").strip().upper()
        if not re.fullmatch(r"(CHG|INC)\d{4,12}", number):
            raise AppError("Enter a number such as CHG0030001 or INC0010001.")
        target = self._release(release, number.startswith("INC"))
        found = self._read(self._connection(connection, target["team_id"]), number)
        return self._keep(target, connection, found)

    def _keep(self, target: dict, connection: str, found: dict) -> dict:
        with self.db.write() as db:
            db.execute(
                """INSERT INTO outside_changes(id,team_id,release_id,connection_id,number,title,url,approval,checked) VALUES(?,?,?,?,?,?,?,?,?)
                          ON CONFLICT(release_id,number) DO UPDATE SET approval=excluded.approval,title=excluded.title,checked=excluded.checked""",
                (
                    new_id(),
                    target["team_id"],
                    target["id"],
                    connection,
                    found["number"],
                    str(found.get("short_description") or "")[:300],
                    found["url"],
                    str(found.get("approval") or ""),
                    time.time(),
                ),
            )
            log(
                db,
                "release.linked",
                f"{found['number']} for {target['version']}",
                str(found.get("approval") or ""),
                target["team_id"],
                target["id"],
            )
        return {"number": found["number"], "approval": found.get("approval") or "", "url": found["url"]}

    def prepare(self, release: str, connection: str, incident: bool = False) -> dict:
        """Making something there is a change outside, so the person sees exactly what will be sent."""
        target = self._release(release, incident)
        row = self._connection(connection, target["team_id"])
        name, about = (
            f"elease {target['version']} to {target['place']}",
            f"Repository {target['repo']}\nCommit {target['commit_id']}\n{target['reason']}".strip(),
        )
        if incident:
            if not target["emergency"] and target["state"] != "failed":
                raise AppError("An incident belongs to an emergency or to a failed release.")
            if self.db.one("SELECT 1 AS ok FROM outside_changes WHERE release_id=? AND number LIKE 'INC%'", release):
                raise Conflict("This release has an incident already.")
            fields = {
                "short_description": f"R{name} failed" if target["state"] == "failed" else f"Emergency r{name}",
                "description": about,
                "urgency": "1" if target["emergency"] else "2",
                "correlation_id": release,
            }
        else:
            fields = {"short_description": f"R{name}", "description": about, "type": "normal"}
        ticket = self.approvals.ask(
            "outside_change",
            f"Create {'an incident' if incident else 'a change request'} in {row['name']}",
            {
                "release": release,
                "connection": connection,
                "fields": fields,
                "table": "incident" if incident else "change_request",
            },
            target["team_id"],
        )
        return {
            **ticket,
            "details": [{"label": k.replace("_", " ").capitalize(), "value": v} for k, v in fields.items()],
        }

    def _create(self, payload: dict) -> dict:
        table = payload.get("table") or "change_request"
        target = self._release(payload["release"], table == "incident")
        row = self._connection(payload["connection"], target["team_id"])
        made = self._call(
            row, table, payload["fields"], sysparm_fields="sys_id,number,state,approval,short_description"
        )
        kept = self._keep(target, payload["connection"], self._shape(row, table, made))
        return {"message": f"{kept['number']} was created", "url": kept["url"]}

    def refresh(self, release: str) -> None:
        """Asks ServiceNow for the current approval, right before a release starts."""
        for r in self.db.rows(
            "SELECT id,number,connection_id,team_id FROM outside_changes WHERE release_id=?", release
        ):
            found = self._read(self._connection(r["connection_id"], r["team_id"]), r["number"])
            with self.db.write() as db:
                db.execute(
                    "UPDATE outside_changes SET approval=?,checked=? WHERE id=?",
                    (str(found.get("approval") or ""), time.time(), r["id"]),
                )

    def links(self, where: str, teams: list) -> dict[str, list[dict]]:
        found: dict[str, list] = {}
        for r in self.db.rows(
            f"SELECT release_id,number,url,approval FROM outside_changes WHERE {where} ORDER BY number",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        ):
            found.setdefault(r["release_id"], []).append(
                {
                    "label": r["number"],
                    "url": r["url"],
                    "note": r["approval"] or ("no approval" if r["number"].startswith("CHG") else ""),
                }
            )
        return found

    def problems(self, db, release: str | None, required: bool) -> list[str]:
        rows = db.execute(
            "SELECT number,approval,checked FROM outside_changes WHERE release_id=?", (release or "",)
        ).fetchall()
        asked = [r for r in rows if r["number"].startswith("CHG")]
        found = [f"{r['number']} is not approved in ServiceNow." for r in asked if r["approval"] != "approved"]
        if release and not found and any(r["checked"] < time.time() - FRESH for r in asked):
            found.append("The approval in ServiceNow has to be read again.")
        return found or ["This environment needs a change request in ServiceNow."] if required and not asked else found
