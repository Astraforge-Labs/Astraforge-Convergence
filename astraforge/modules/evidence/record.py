# SPDX-License-Identifier: AGPL-3.0-only
"""The full record of a release, as a package that can be checked without AstraForge, and reviews of access."""

from __future__ import annotations

import datetime
import hashlib
import io
import json
import time
import zipfile
from pathlib import Path

from ... import __version__, access
from ...db import Database, new_id
from ...errors import AppError, Conflict
from ...history import SEALED, log
from ...signing import Signer
from ...web import Response

CONTROLS = json.loads(Path(__file__).with_name("controls.json").read_text(encoding="utf-8"))
README = """Evidence for {title}
Made by AstraForge Convergence {version} on {when}

What is inside
  record.json      the release, reviews, tests, scans, exceptions, tickets, access reviews and history
  controls.json    which control themes this record supports, in our own words
  report.html      the same record to read or print
  SHA256SUMS       the check file
{signed}
Check that nothing was changed
  Linux or macOS:  sha256sum -c SHA256SUMS
  Windows:         Get-FileHash record.json     (compare the result with SHA256SUMS)
{check}
A check file shows that the files belong together. {trust}
This package shows what was recorded. It does not say that a standard is met. Your auditor decides that.
"""


def _html(record: dict, controls: list[dict]) -> str:
    from html import escape

    def show(value, level=0) -> str:
        if isinstance(value, dict):
            return (
                "<dl>"
                + "".join(
                    f"<dt>{escape(str(k).replace('_', ' '))}</dt><dd>{show(v, level + 1)}</dd>"
                    for k, v in value.items()
                    if v not in (None, "", [], {})
                )
                + "</dl>"
            )
        if isinstance(value, list):
            return (
                "<ul>" + "".join(f"<li>{show(v, level + 1)}</li>" for v in value[:500]) + "</ul>" if value else "None"
            )
        return escape(str(value))

    parts = "".join(
        f"<section><h2>{escape(k.replace('_', ' ').capitalize())}</h2>{show(v) or 'None'}</section>"
        for k, v in record.items()
    )
    rows = "".join(
        f"<tr><td>{c['id']}</td><td>{escape(c['title'])}<br><small>{escape(c['shows'])}</small></td><td>{'Found' if c['found'] else 'Missing'}</td><td>{escape(', '.join(c['see']))}</td></tr>"
        for c in controls
    )
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Evidence</title><style>body{font:14px/1.5 system-ui;max-width:900px;margin:32px auto;padding:0 16px}dt{color:#555}dd{margin:0 0 6px 16px}table{border-collapse:collapse}td,th{border-bottom:1px solid #ccc;padding:6px;text-align:left;vertical-align:top}</style>'
        f"<h1>Evidence for {escape(record['about']['title'])}</h1><h2>Controls</h2><table><tr><th>Number</th><th>Theme</th><th>Evidence</th><th>See also</th></tr>{rows}</table>{parts}</html>"
    )


def _time(value) -> str | None:
    return datetime.datetime.fromtimestamp(value, datetime.UTC).isoformat(timespec="seconds") if value else None


class Evidence:
    def __init__(self, db: Database, people, signer: Signer, history):
        self.db, self.people, self.signer, self.seals, self.tell = db, people, signer, history, None

    def record(self, release: str) -> dict:
        row = self.db.one(
            "SELECT r.*,e.name AS place,e.approvals AS needed FROM releases r LEFT JOIN environments e ON e.id=r.environment_id WHERE r.id=?",
            release,
        )
        access.reach(row and row["team_id"], "evidence.read", ("evidence",), "That release does not exist any more.")
        if not self.db.shared:  # the server seals every minute by itself
            self.seals.seal()
        me = access.current()
        with access.acting_as(
            access.SYSTEM
        ):  # a record has to be complete, also for an auditor without a right to tickets or scans
            return self._gather(row, release, me.name)

    def _gather(self, row: dict, release: str, by: str) -> dict:
        """The access check was made before. Confidential items are counted and never named."""
        team, repo, commit = row["team_id"], row["repo"], row["commit_id"]
        find = self.db.rows
        reviews = find(
            "SELECT id,kind,title,branch,state,plan,asked_name,decided_name,decision,created,decided FROM changes WHERE team_id=? AND lower(repo)=lower(?) AND commit_id=? ORDER BY created",
            team,
            repo,
            commit,
        )
        tests = find(
            "SELECT id,name,branch,passed,failed,skipped,created FROM test_runs WHERE team_id=? AND lower(repo)=lower(?) AND commit_id=? ORDER BY created",
            team,
            repo,
            commit,
        )
        scans = find(
            "SELECT s.id,s.branch,s.commit_id,s.checks,s.status,s.created,(SELECT count(*) FROM findings f WHERE f.scan_id=s.id AND f.suppressed=0) AS findings FROM scans s WHERE s.team_id=? AND lower(s.repo)=lower(?) AND s.commit_id=? ORDER BY s.created",
            team,
            repo,
            commit,
        )
        exceptions = find(
            "SELECT x.id,CASE WHEN i.closed=1 THEN 'A confidential issue' ELSE i.title END AS title,i.severity,CASE WHEN i.closed=1 THEN 'Confidential' ELSE x.reason END AS reason,x.until,x.state,x.asked_name,x.decided_name,CASE WHEN i.closed=1 THEN '' ELSE x.note END AS note,x.created,x.decided FROM exceptions x JOIN issues i ON i.id=x.issue_id WHERE x.team_id=? AND lower(i.repo)=lower(?) ORDER BY x.created",
            team,
            repo,
        )
        issues = find(
            "SELECT state,severity,count(*) AS n FROM issues WHERE team_id=? AND lower(repo)=lower(?) AND joined_to IS NULL GROUP BY state,severity ORDER BY severity DESC,state",
            team,
            repo,
        )
        targets = [
            f"deploy/releases/{release}",
            *(f"deploy/changes/{r['id']}" for r in reviews),
            *(f"orchestrator//tests/{t['id']}" for t in tests),
        ]
        tickets = find(
            f"SELECT DISTINCT t.id,p.code,t.number,t.title,t.type,t.owner,t.stage,t.closed+p.closed AS closed FROM linked_work w JOIN tasks t ON t.id=w.task_id JOIN projects p ON p.id=t.project_id WHERE p.team_id=? AND w.target IN ({','.join('?' * len(targets))}) ORDER BY t.number",  # astraforge-ignore: python-sql-text only ? marks are added
            team,
            *targets,
        )
        items = [
            release,
            *(r["id"] for r in reviews),
            *(t["id"] for t in tickets if not t["closed"]),
            *(t["id"] for t in tests),
        ][:400]
        history = (
            find(
                f"SELECT s.number,s.hash,{','.join('a.' + n for n in SEALED)} FROM activity a LEFT JOIN seals s ON s.activity_id=a.id WHERE a.team_id=? AND a.item IN ({','.join('?' * len(items))}) ORDER BY a.id LIMIT 5000",  # astraforge-ignore: python-sql-text only our own names and ? marks are added
                team,
                *items,
            )
            if not self.db.shared
            else self._history(team, items)
        )
        for r in reviews:
            plan = json.loads(r.pop("plan"))
            r |= {"warnings": plan["findings"], "items_changed": len(plan["items"])}
        dated = lambda rows: [{**r, **{k: _time(r[k]) for k in ("created", "decided", "time") if k in r}} for r in rows]
        return {
            "about": {
                "title": f"{row['version']} to {row['place'] or 'a removed environment'}",
                "made": _time(time.time()),
                "by": by,
                "app": __version__,
            },
            "release": {
                "version": row["version"],
                "environment": row["place"],
                "repository": repo,
                "commit": commit,
                "result": row["state"],
                "asked_by": row["asked_name"],
                "asked": _time(row["created"]),
                "started": _time(row["started"]),
                "finished": _time(row["finished"]),
                "approvals_needed": row["needed"],
                "approvals": [
                    {"name": a["name"], "time": _time(a["time"]), "commit": a["commit"]}
                    for a in json.loads(row["approved"])
                ],
                "problems_at_start": json.loads(row["problems"]),
                "emergency": bool(row["emergency"]),
                "reason": row["reason"],
                "review": row["review"],
                "reviewed_by": row["reviewed_name"],
            },
            "reviews": dated(reviews),
            "tests": dated(tests),
            "scans": dated(scans),
            "issues_now": issues,
            "exceptions": dated(exceptions),
            "tickets": [
                {
                    "ticket": f"{t['code']}-{t['number']}",
                    "title": "Confidential" if t["closed"] else t["title"],
                    "type": t["type"],
                    "owner": "" if t["closed"] else t["owner"],
                    "done": t["stage"] == 3,
                }
                for t in tickets
            ],
            "access_reviews": self._reviews(team, 5),
            "history": dated(history),
        }

    def _history(self, team: str, items: list[str]) -> list[dict]:
        """Seals can be read only by the system. The access check was made for the release before."""
        with access.acting_as(access.SYSTEM):
            return self.db.rows(
                f"SELECT s.number,s.hash,{','.join('a.' + n for n in SEALED)} FROM activity a LEFT JOIN seals s ON s.activity_id=a.id WHERE a.team_id=? AND a.item IN ({','.join('?' * len(items))}) ORDER BY a.id LIMIT 5000",  # astraforge-ignore: python-sql-text only our own names and ? marks are added
                team,
                *items,
            )

    @staticmethod
    def controls(record: dict) -> list[dict]:
        r = record["release"]
        has = {
            "ticket": bool(record["tickets"]),
            "review": any(x["state"] == "approved" for x in record["reviews"]),
            "tests": any(t["passed"] for t in record["tests"]),
            "release": len(r["approvals"]) >= max(1, r["approvals_needed"] or 0),
            "emergency": not r["emergency"] or bool(r["review"]),
            "scan": bool(record["scans"]),
            "exceptions": all(x["reason"] and x["until"] for x in record["exceptions"]),
            "access": bool(record["access_reviews"]),
            "history": any(h["hash"] for h in record["history"]),
        }
        return [
            {**{k: c[k] for k in ("id", "title", "shows", "see")}, "found": all(has[n] for n in c["needs"])}
            for c in CONTROLS["controls"]
        ]

    def show(self, release: str) -> dict:
        record = self.record(release)
        return {
            **record,
            "history": len(record["history"]),
            "controls": self.controls(record),
            "note": CONTROLS["about"],
        }

    def package(self, release: str) -> Response:
        record = self.record(release)
        controls, key = self.controls(record), self.signer.public_key()
        files = {
            "record.json": json.dumps(record, indent=1, ensure_ascii=False).encode(),
            "controls.json": json.dumps(
                {"about": CONTROLS["about"], "controls": controls}, indent=1, ensure_ascii=False
            ).encode(),
            "report.html": _html(record, controls).encode(),
        }
        signed = "  SHA256SUMS.sig   the signature of the check file, with public-key.pem\n" if key else ""
        check = (
            "  Signature:       openssl pkeyutl -verify -pubin -inkey public-key.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig\n"
            if key
            else ""
        )
        trust = (
            "The signature shows that this server made them. Compare public-key.pem with the key on its Evidence page."
            if key
            else "It does not prove who made them, because the personal edition has no public signing key."
        )
        files["README.txt"] = README.format(
            title=record["about"]["title"],
            version=__version__,
            when=record["about"]["made"],
            signed=signed,
            check=check,
            trust=trust,
        ).encode()
        sums = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())).encode()
        files["SHA256SUMS"] = sums
        if key:
            import base64

            files["SHA256SUMS.sig"], files["public-key.pem"] = (
                base64.b64decode(self.signer.sign(sums).partition(":")[2]),
                key.encode(),
            )
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        with self.db.write() as db:
            row = db.execute("SELECT team_id FROM releases WHERE id=?", (release,)).fetchone()
            log(
                db,
                "evidence.exported",
                record["about"]["title"],
                hashlib.sha256(sums).hexdigest(),
                row["team_id"],
                release,
            )
        return Response(
            200, out.getvalue(), "application/zip", {"Content-Disposition": "attachment; filename=evidence.zip"}
        )

    def list(self) -> dict:
        where, teams = access.only("evidence.read", "r.team_id")
        rows = self.db.rows(
            f"SELECT r.id,r.version,r.repo,r.state,r.emergency,r.created,r.finished,r.reviewed_name,e.name AS place FROM releases r LEFT JOIN environments e ON e.id=r.environment_id WHERE {where} ORDER BY r.created DESC LIMIT 300",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        return {
            "releases": rows,
            "key": self.signer.public_key(),
            "reviews": self._reviews(None, 50),
            "note": CONTROLS["about"],
        }

    # -- access reviews ------------------------------------------------------------------
    def _reviews(self, team: str | None, limit: int) -> list[dict]:
        where, teams = access.only("evidence.read") if team is None else ("team_id=?", [team])
        return [
            {
                **r,
                "created": _time(r["created"]),
                "finished": _time(r["finished"]),
                "decisions": json.loads(r["decisions"]),
            }
            for r in self.db.rows(
                f"SELECT id,team_id AS team,name,person,decisions,created,finished FROM access_reviews WHERE {where} ORDER BY created DESC LIMIT ?",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
                *teams,
                limit,
            )
        ]

    def start_review(self, team: str) -> dict:
        """Freezes the list of members, so that everyone on it gets a decision."""
        members = self.people.members(team)
        name = self.db.one("SELECT name FROM teams WHERE id=?", team)["name"]
        seen = {
            r["person_id"]: r["last"]
            for r in self.db.rows(
                "SELECT person_id,max(time) AS last FROM activity WHERE team_id=? GROUP BY person_id", team
            )
        }
        rows = [
            {
                "person": m["id"],
                "name": m["name"],
                "role": m["role"],
                "role_name": m["role_name"],
                "ends": _time(m["ends"]),
                "last_active": _time(seen.get(m["id"])),
                "keep": None,
                "note": "",
            }
            for m in members
        ]
        if not rows:
            raise AppError("This team has no members.")
        review = new_id()
        with self.db.write() as db:
            db.execute(
                "INSERT INTO access_reviews VALUES(?,?,?,?,?,?,NULL)",
                (review, team, f"Access review of {name}", access.current().name, json.dumps(rows), time.time()),
            )
            log(db, "access.review_started", name, f"{len(rows)} roles", team, review)
        return {"id": review}

    def finish_review(self, review: str, decisions: list) -> dict:
        row = self.db.one("SELECT * FROM access_reviews WHERE id=?", review)
        access.reach(row and row["team_id"], "team.read", ("team", "access"), "That review does not exist any more.")
        if row["finished"]:
            raise Conflict("This review is finished. Start a new one.")
        rows, said = json.loads(row["decisions"]), {(d.get("person"), d.get("role")): d for d in decisions or []}
        for r in rows:
            d = said.get((r["person"], r["role"])) or {}
            if d.get("keep") not in (True, False):
                raise AppError(f"Decide about {r['name']}, {r['role_name']}.")
            if r["person"] == access.current().id and access.current().id != access.LOCAL_PERSON.id and d["keep"]:
                d = {**d, "note": f"Own access. {d.get('note') or ''}".strip()}
            r |= {"keep": d["keep"], "note": str(d.get("note") or "")[:500]}
        now = {(m["id"], m["role"]) for m in self.people.members(row["team_id"])}
        for r in rows:
            if not r["keep"] and (r["person"], r["role"]) in now:
                self.people.take(r["person"], r["role"], row["team_id"])
        with self.db.write() as db:
            db.execute(
                "UPDATE access_reviews SET decisions=?,finished=? WHERE id=?", (json.dumps(rows), time.time(), review)
            )
            log(
                db,
                "access.review_finished",
                row["name"],
                f"{sum(not r['keep'] for r in rows)} of {len(rows)} removed",
                row["team_id"],
                review,
            )
        if self.tell:
            self.tell("access.reviewed", team=row["team_id"])
        return {"removed": sum(not r["keep"] for r in rows)}
