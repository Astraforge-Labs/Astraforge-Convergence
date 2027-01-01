# SPDX-License-Identifier: AGPL-3.0-only
"""Change review: infrastructure, pipeline and access changes wait for a decision that belongs to one exact commit."""

from __future__ import annotations

import datetime
import json
import re
import time

from . import access
from .db import Database, new_id
from .errors import AppError, Conflict
from .history import log
from .issues import not_own

KINDS = {"infrastructure": "Infrastructure", "pipeline": "Pipeline", "access": "Access"}
OLD = 86400  # a plan describes the world at one moment
GONE = "That change does not exist any more."
KEEPS_DATA = re.compile(
    r"(_db_|_database|sql|storage_account|s3_bucket|_bucket|cosmos|dynamodb|disk|volume|key_vault|kms_key|Microsoft\.(Storage|Sql|DBfor\w+|DocumentDB|KeyVault)/)",
    re.I,
)
WIDE = {"0.0.0.0/0", "::/0", "*", "Internet", "Any"}
OPEN = re.compile(
    r"(^|\.|\])(publicNetworkAccess|public_network_access_enabled|allowBlobPublicAccess|allow_nested_items_to_be_public|allow_blob_public_access|publicly_accessible|public_access)$"
)
PLAIN = re.compile(
    r"(^|\.|\])(encrypted|storage_encrypted|https_traffic_only_enabled|enable_https_traffic_only|supportsHttpsTrafficOnly|encryption_at_host_enabled)$"
)


def _walk(value, path: str = ""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _walk(v, f"{path}.{k}" if path else str(k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _walk(v, f"{path}[{i}]")
    else:
        yield path, value


def _checks(name: str, kind: str, actions: list[str], after) -> list[dict]:
    """Our policies. They name the setting, and never repeat a value that could be secret."""
    found = []

    def say(level: str, text: str) -> None:
        if {"level": level, "item": name, "text": text} not in found:
            found.append({"level": level, "item": name, "text": text})

    if "delete" in actions and KEEPS_DATA.search(kind):
        say(
            "stop",
            "This deletes or replaces something that keeps data."
            if "create" in actions
            else "This deletes something that keeps data.",
        )
    if actions == ["delete"] or not isinstance(after, dict):
        return found
    inbound = (
        str(
            after.get("type") or after.get("direction") or (after.get("properties") or {}).get("direction") or "ingress"
        ).lower()
        in ("ingress", "inbound")
        or "ingress" in after
    )
    for path, value in _walk(after):
        end = path.rsplit(".", 1)[-1]
        if (
            value in WIDE
            and inbound
            and re.search(r"cidr|source_address|sourceAddress|source_ranges|startIp", path, re.I)
            and "egress" not in path
        ):
            say("stop", f"This opens access from every address ({end}).")
        if OPEN.search(path) and str(value).lower() in ("true", "enabled"):
            say("stop", f"This makes it reachable from the internet ({end}).")
        if end == "acl" and str(value).startswith("public"):
            say("stop", "This makes a bucket public.")
        if PLAIN.search(path) and str(value).lower() == "false":
            say("stop", f"This turns off encryption ({end}).")
        if end in ("role_definition_name", "roleDefinitionName", "role") and str(value) in (
            "Owner",
            "Contributor",
            "User Access Administrator",
            "roles/owner",
            "roles/editor",
        ):
            say("ask", f"This gives the role {value}.")
        if (
            end in ("policy", "assume_role_policy")
            and isinstance(value, str)
            and re.search(r'"Action"\s*:\s*\[?\s*"\*"', value)
        ):
            say("stop", "This access policy allows every action.")
    return found


def read_plan(text: str) -> dict:
    """Terraform (`terraform show -json`) or Bicep (`az deployment group what-if --no-pretty-print`). Values are not kept."""
    try:
        data = json.loads(text)
        items, findings = [], []
        if "resource_changes" in data:
            source, made = "Terraform", data.get("timestamp")
            if not data.get("complete", True) or data.get("errored"):
                raise AppError("This plan did not finish. Make a new one.")
            for r in data["resource_changes"]:
                actions = r["change"]["actions"]
                if actions in (["no-op"], ["read"]):
                    continue
                items.append({"item": r["address"], "type": r["type"], "actions": actions})
                findings += _checks(r["address"], r["type"], actions, r["change"].get("after"))
        elif "changes" in data:
            source, made = "Bicep", None
            words = {"Create": ["create"], "Delete": ["delete"], "Modify": ["update"], "Deploy": ["update"]}
            for r in data["changes"]:
                if r["changeType"] in ("NoChange", "Ignore"):
                    continue
                parts = re.split(r"/providers/", r["resourceId"])[-1].split("/")
                kind, name = (
                    "/".join(parts[:1] + parts[1::2]),
                    "/".join(parts[2::2]) or r["resourceId"].rsplit("/", 1)[-1],
                )
                actions = words.get(r["changeType"])
                if not actions:  # Unsupported and anything new: Azure itself does not know what will happen
                    findings.append(
                        {"level": "ask", "item": name, "text": "Azure could not say what will change here."}
                    )
                items.append({"item": name, "type": kind, "actions": actions or ["unknown"]})
                findings += _checks(name, kind + "/", actions or [], r.get("after"))
                for d in r.get("delta") or []:
                    if d.get("propertyChangeType") == "Delete" and KEEPS_DATA.search(kind + "/"):
                        findings.append(
                            {"level": "ask", "item": name, "text": f"This removes the setting {d.get('path')}."}
                        )
        else:
            raise AppError("Use the JSON of a Terraform plan or of a Bicep what-if.")
        when = datetime.datetime.fromisoformat(made.replace("Z", "+00:00")).timestamp() if made else None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise AppError("This plan could not be read. Use the JSON of a Terraform plan or of a Bicep what-if.") from None
    return {"source": source, "items": items[:2000], "findings": findings[:500], "time": when}


def read_pipeline(text: str) -> dict:
    """Our own rules for workflow files."""
    from .cops import scan_text

    found = [
        {"level": "stop" if f["severity"] >= 3 else "ask", "item": f"line {f['line']}", "text": f["title"]}
        for f in scan_text(".github/workflows/change.yml", text)
        if not f["suppressed"]
    ]
    return {"source": "Pipeline file", "items": [], "findings": found[:200], "time": None}


class Reviews:
    def __init__(self, db: Database, applications, notices, tickets):
        self.db, self.applications, self.notices, self.tickets = db, applications, notices, tickets

    def ask(self, data: dict) -> dict:
        kind, repo, commit = (
            data.get("kind"),
            str(data.get("repo") or "").strip()[:200],
            str(data.get("commit") or "").strip().lower(),
        )
        title, note, ref = (
            str(data.get("title") or "").strip()[:200],
            str(data.get("note") or "").strip()[:5000],
            str(data.get("branch") or "main").strip()[:200],
        )
        if kind not in KINDS or not repo or not title or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
            raise AppError("A change needs a kind, a title, a repository and the full commit.")
        text = str(data.get("text") or "")
        if len(text) > 25_000_000:
            raise AppError("This file is too large.")
        plan = (
            read_plan(text)
            if kind == "infrastructure"
            else read_pipeline(text)
            if kind == "pipeline"
            else {"source": "Request", "items": [], "findings": [], "time": None}
        )
        if kind == "access" and not note:
            raise AppError("Say who gets which access, and why.")
        team, person, change = access.team_for_new("work.edit", data.get("team")), access.current(), new_id()
        owner = self.applications.resolve(team, repo)
        with self.db.write() as db:
            ended = [
                r["id"]
                for r in db.execute(
                    "UPDATE changes SET state='replaced' WHERE team_id=? AND repo=? AND branch=? AND kind=? AND state IN ('asked','approved') RETURNING id",
                    (team, repo, ref, kind),
                ).fetchall()
            ]
            db.execute(
                """INSERT INTO changes(id,team_id,kind,repo,branch,commit_id,title,note,plan,planned,state,reviewers,application_id,asked_by,asked_name,created)
                          VALUES(?,?,?,?,?,?,?,?,?,?,'asked',?,?,?,?,?)""",
                (
                    change,
                    team,
                    kind,
                    repo,
                    ref,
                    commit,
                    title,
                    note,
                    json.dumps(plan),
                    plan["time"] or time.time(),
                    json.dumps(owner["reviewers"] if owner else []),
                    owner and owner["id"],
                    person.id,
                    person.name,
                    time.time(),
                ),
            )
            log(
                db,
                "change.asked",
                title,
                f"{len(ended)} earlier request ended" if ended else "waiting",
                team,
                change,
                after={"kind": kind, "repo": repo, "commit": commit},
            )
            self.notices.wait(
                db,
                team,
                "change.review",
                f"Change to review: {title}",
                f"deploy/changes/{change}",
                owner["reviewers"] if owner else None,
            )
        self.tickets.record(
            team,
            f"{title} {ref} {note}",
            "review",
            f"deploy/changes/{change}",
            f"{KINDS[kind]} change: {title}",
            "waiting",
        )
        return {"id": change, "findings": plan["findings"]}

    def _shape(self, row: dict) -> dict:
        plan = json.loads(row["plan"])
        return {
            **{
                k: row[k]
                for k in (
                    "id",
                    "kind",
                    "repo",
                    "branch",
                    "title",
                    "note",
                    "state",
                    "asked_name",
                    "decided_name",
                    "decision",
                    "created",
                    "decided",
                )
            },
            "commit": row["commit_id"],
            "team": row["team_id"],
            "own": row["asked_by"] == access.current().id,
            "reviewers": json.loads(row["reviewers"]),
            "source": plan["source"],
            "items": plan["items"],
            "findings": plan["findings"],
            "planned": row["planned"],
            "old": row["kind"] == "infrastructure" and time.time() - row["planned"] > OLD,
        }

    def list(self) -> list[dict]:
        where, teams = access.only("work.read")
        rows = self.db.rows(
            f"SELECT * FROM changes WHERE {where} ORDER BY CASE state WHEN 'asked' THEN 0 ELSE 1 END,created DESC LIMIT 200",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        return [{k: v for k, v in self._shape(r).items() if k not in ("items", "note")} for r in rows]

    def get(self, change: str) -> dict:
        row = self.db.one("SELECT * FROM changes WHERE id=?", change)
        access.reach(row and row["team_id"], "work.read", ("work",), GONE)
        return self._shape(row)

    def decide(self, change: str, yes: bool, note) -> None:
        person, note = access.current(), str(note or "").strip()[:4000]
        with self.db.write() as db:
            row = db.execute("SELECT team_id FROM changes WHERE id=?", (change,)).fetchone()
            access.reach(row and row["team_id"], "work.read", ("work", "change"), GONE)
            self.db.lock(db, "changes", change)
            row = db.execute("SELECT * FROM changes WHERE id=?", (change,)).fetchone()
            if row["state"] != "asked":
                raise Conflict(
                    "A newer commit replaced this request."
                    if row["state"] == "replaced"
                    else "Someone has decided this already."
                )
            not_own(row["asked_by"], db)
            shape = self._shape(dict(row))
            names = [n.lower() for n in shape["reviewers"]]
            if names and person.name.lower() not in names and person.id != access.LOCAL_PERSON.id:
                raise AppError(
                    f"The catalogue names the reviewers of this application: {', '.join(shape['reviewers'])}."
                )
            if yes and shape["old"]:
                raise Conflict("This plan is more than a day old. Ask for a new one.")
            if yes and not note and any(f["level"] == "stop" for f in shape["findings"]):
                raise AppError("Say why this is fine although a policy warns about it.")
            db.execute(
                "UPDATE changes SET state=?,decided_by=?,decided_name=?,decision=?,decided=? WHERE id=?",
                ("approved" if yes else "refused", person.id, person.name, note, time.time(), change),
            )
            log(
                db,
                "change.decided",
                row["title"],
                "approved" if yes else "refused",
                row["team_id"],
                change,
                after={"commit": row["commit_id"]},
            )
            self.notices.say(
                db,
                row["team_id"],
                {row["asked_by"]},
                "decided",
                f"Change {'approved' if yes else 'refused'}: {row['title']}",
                f"deploy/changes/{change}",
            )
        self.tickets.record(
            row["team_id"],
            f"{row['title']} {row['branch']} {row['note']}",
            "review",
            f"deploy/changes/{change}",
            f"{KINDS[row['kind']]} change: {row['title']}",
            "approved" if yes else "refused",
        )

    def open_for(self, db, team: str, repo: str, commit: str) -> list[str]:
        """What still stands in the way of this commit. Only an approval of exactly this commit counts."""
        rows = db.execute(
            "SELECT kind,title,state,planned FROM changes WHERE team_id=? AND lower(repo)=lower(?) AND commit_id=? AND state<>'replaced' ORDER BY created",
            (team, repo, commit),
        ).fetchall()
        latest = {r["kind"]: r for r in rows}
        return [
            f"{r['title']} is {'waiting for review' if r['state'] == 'asked' else 'refused'}."
            for r in latest.values()
            if r["state"] != "approved"
        ]
