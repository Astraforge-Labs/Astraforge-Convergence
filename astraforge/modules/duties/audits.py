# SPDX-License-Identifier: AGPL-3.0-only
"""An audit has a time, a sample, and questions with answers. Everything goes into one package that can be checked without AstraForge."""

from __future__ import annotations

import base64
import datetime
import hashlib
import io
import json
import random
import time
import zipfile
from html import escape

from ... import __version__, access
from ...db import new_id
from ...errors import AppError, Conflict, NotFound
from ...history import log
from ...web import Response
from .duties import day

GONE, MOST = "That audit does not exist any more.", 500
# what a sample can be taken from: words, and a query for the place and the time
SAMPLES = {
    "releases": (
        "Finished releases",
        "SELECT r.id,r.version AS a,r.repo AS b,'evidence/release/'||r.id AS place FROM releases r WHERE {where} AND r.state IN ('done','failed') AND r.finished>=? AND r.finished<?",
        "r.team_id",
    ),
    "exceptions": (
        "Decided exceptions",
        "SELECT x.id,CASE WHEN i.closed=1 THEN 'A confidential issue' ELSE i.title END AS a,x.state AS b,'cops/exceptions' AS place FROM exceptions x JOIN issues i ON i.id=x.issue_id WHERE {where} AND x.state<>'asked' AND x.created>=? AND x.created<?",
        "x.team_id",
    ),
    "changes": (
        "Reviewed changes",
        "SELECT c.id,c.title AS a,c.repo AS b,'deploy/changes/'||c.id AS place FROM changes c WHERE {where} AND c.state IN ('approved','refused') AND c.created>=? AND c.created<?",
        "c.team_id",
    ),
}
README = """{title}
Made by AstraForge Convergence {version} on {when}

  audit.json       the time, the sample, the questions, answers and results, duties and access reviews
  report.html      the same to read or print
  SHA256SUMS       the check file{signed}

Check that nothing was changed
  Linux or macOS:  sha256sum -c SHA256SUMS
  Windows:         Get-FileHash audit.json     (compare the result with SHA256SUMS)
{check}
This package shows what was recorded. It does not say that a standard is met. The auditor decides that.
"""


def _time(value) -> str:
    return datetime.datetime.fromtimestamp(value, datetime.UTC).isoformat(timespec="seconds") if value else ""


class Audits:
    def __init__(self, app):
        self.app, self.db, self.people, self.notices = app, app.db, app.people, app.notices

    def _row(self, audit: str, change: bool = False) -> dict:
        row, me = self.db.one("SELECT * FROM audits WHERE id=?", audit), access.current()
        if not row or not me.can("evidence.read", row["team_id"]):
            raise NotFound(GONE)
        if change:
            access.require("evidence.export", row["team_id"])
            if row["finished"]:
                raise Conflict("This audit is finished. What stands in it stays as it is.")
        return row

    @staticmethod
    def _team(row) -> str:
        return "" if row["team_id"] == access.EVERYWHERE else row["team_id"]

    def page(self) -> dict:
        where, teams = access.only("evidence.read")
        rows = self.db.rows(
            f"""SELECT a.id,a.team_id AS team,a.title,a.starts,a.ends,a.person,a.created,a.finished,(SELECT count(*) FROM audit_items i WHERE i.audit_id=a.id AND i.kind='question') AS questions,
                                (SELECT count(*) FROM audit_items i WHERE i.audit_id=a.id AND i.kind='question' AND i.answered IS NULL) AS open,(SELECT count(*) FROM audit_items i WHERE i.audit_id=a.id AND i.result='finding') AS findings
                                FROM audits a WHERE {where} ORDER BY a.created DESC LIMIT 100""",
            *teams,
        )
        return {"audits": rows, "samples": [[k, v[0]] for k, v in SAMPLES.items()]}

    def add(self, data: dict) -> dict:
        title, scope, starts, ends = (
            " ".join(str(data.get("title") or "").split())[:160],
            str(data.get("scope") or "").strip()[:3000],
            day(data.get("starts")),
            day(data.get("ends")),
        )
        if not title or ends < starts:
            raise AppError("Enter a title, and a time that ends after it starts.")
        if data.get("team") == access.EVERYWHERE:
            access.require("evidence.export", access.EVERYWHERE)
            team = access.EVERYWHERE
        else:
            team = access.team_for_new("evidence.export", data.get("team"))
        me, audit = access.current(), new_id()
        with self.db.write() as db:
            db.execute(
                "INSERT INTO audits VALUES(?,?,?,?,?,?,?,?,?,NULL)",
                (audit, team, title, scope, starts, ends, me.id, me.name, time.time()),
            )
            log(db, "audit.added", title, f"{starts} to {ends}", "" if team == access.EVERYWHERE else team, audit)
        return {"id": audit}

    def _items(self, audit: str) -> list[dict]:
        rows = self.db.rows("SELECT * FROM audit_items WHERE audit_id=? ORDER BY created,title", audit)
        return [
            {
                k: r[k]
                for k in (
                    "id",
                    "kind",
                    "title",
                    "place",
                    "owner",
                    "asked_by",
                    "answer",
                    "answered_by",
                    "answered",
                    "result",
                    "note",
                    "created",
                )
            }
            for r in rows
        ]

    def show(self, audit: str) -> dict:
        row = self._row(audit)
        return {
            **{k: row[k] for k in ("id", "title", "scope", "starts", "ends", "person", "created", "finished")},
            "team": row["team_id"],
            "items": self._items(audit),
            "duties": self._recorded(row).get("duties", []),
            "may": access.current().can("evidence.export", row["team_id"]) and not row["finished"],
            "samples": [[k, v[0]] for k, v in SAMPLES.items()],
        }

    def _recorded(self, row: dict) -> dict:
        """What modules know about this place and time. The access check was made before."""
        with access.acting_as(access.SYSTEM):
            return {name: find(row["team_id"], row["starts"], row["ends"]) for name, find in self.app.records.items()}

    def _insert(self, db, row: dict, kind: str, title: str, place: str = "", owner: tuple[str, str] = ("", "")) -> str:
        if db.execute("SELECT count(*) AS n FROM audit_items WHERE audit_id=?", (row["id"],)).fetchone()["n"] >= MOST:
            raise AppError(f"An audit holds at most {MOST} entries.")
        item, me = new_id(), access.current()
        db.execute(
            "INSERT INTO audit_items(id,audit_id,team_id,kind,title,audit,place,owner_id,owner,asked_id,asked_by,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (item, row["id"], row["team_id"], kind, title, row["title"], place, *owner, me.id, me.name, time.time()),
        )
        return item

    def ask(self, audit: str, data: dict) -> dict:
        row, text = self._row(audit, change=True), str(data.get("text") or "").strip()[:2000]
        if not text:
            raise AppError("Write the question.")
        places = (
            [row["team_id"]]
            if row["team_id"] != access.EVERYWHERE
            else [t["id"] for t in self.db.rows("SELECT id FROM teams")]
        )
        owner = next(
            (p for t in places for p in self.people.who_can("app.use", t) if p["id"] == data.get("person")), None
        )
        if not owner:
            raise NotFound("That person does not work there.")
        with self.db.write() as db:
            item = self._insert(db, row, "question", text, owner=(owner["id"], owner["name"]))
            log(db, "audit.asked", row["title"], owner["name"], self._team(row), audit)
            self.notices.own(db, {owner["id"]}, "duty", f"A question of the audit {row['title']}", "duties", text[:200])
        return {"id": item}

    def sample(self, audit: str, data: dict) -> dict:
        """Chosen by chance on the server, so that nobody picks the good ones."""
        row, kind = self._row(audit, change=True), str(data.get("from") or "")
        try:
            most = int(data.get("most") or 5)
        except (TypeError, ValueError):
            most = 0
        if kind not in SAMPLES or not 1 <= most <= 60:
            raise AppError("Choose what to look at, and 1 to 60 of them.")
        words, query, column = SAMPLES[kind]
        where, teams = access.only("evidence.read", column)
        if row["team_id"] != access.EVERYWHERE:
            where, teams = f"{where} AND {column}=?", [*teams, row["team_id"]]
        from_, until = (datetime.datetime.fromisoformat(d).timestamp() for d in (row["starts"], row["ends"]))
        with access.acting_as(
            access.SYSTEM
        ):  # the teams were chosen before. An auditor may not hold a right to exceptions, and a sample has to be complete
            found = self.db.rows(query.format(where=where), *teams, from_, until + 86400)
            there = {i["title"] for i in self._items(audit)}
        named = [(f"{f['a']}, {f['b']}", f["place"]) for f in found]
        rest = [n for n in named if n[0] not in there]
        taken = random.SystemRandom().sample(rest, min(most, len(rest)))
        with self.db.write() as db:
            for title, place in taken:
                self._insert(db, row, "sample", title[:300], place)
            log(
                db,
                "audit.sampled",
                row["title"],
                f"{len(taken)} of {len(found)} {words.lower()}",
                self._team(row),
                audit,
            )
        return {"taken": len(taken), "of": len(found)}

    def _item(self, item: str) -> dict:
        row, me = self.db.one("SELECT * FROM audit_items WHERE id=?", item), access.current()
        if not row or row["owner_id"] != me.id and not me.can("evidence.read", row["team_id"]):
            raise NotFound("That question does not exist any more.")
        return row

    def answer(self, item: str, text) -> None:
        row, text, me = self._item(item), str(text or "").strip()[:10000], access.current()
        if row["kind"] != "question" or row["owner_id"] != me.id:
            raise NotFound("That question does not exist any more.")
        if not text:
            raise AppError("Write the answer.")
        with self.db.write() as db, self.db.everything(db):  # whoever answers does not see the audit itself
            if db.execute(
                "SELECT 1 AS ok FROM audits WHERE id=? AND finished IS NOT NULL", (row["audit_id"],)
            ).fetchone():
                raise Conflict("This audit is finished. Tell the auditor in another way.")
            db.execute(
                "UPDATE audit_items SET answer=?,answered_by=?,answered=? WHERE id=?",
                (text, me.name, time.time(), item),
            )
            log(db, "audit.answered", row["audit"], "", self._team(row), row["audit_id"])
            self.notices.own(
                db,
                {row["asked_id"]},
                "request",
                f"{row['audit']}: {row['title'][:200]}",
                f"duties/audit/{row['audit_id']}",
            )

    def result(self, item: str, data: dict) -> None:
        row = self._item(item)
        audit = self._row(row["audit_id"], change=True)
        if data.get("result") not in ("", "fine", "finding"):
            raise AppError("The result is fine, a finding or open.")
        with self.db.write() as db:
            db.execute(
                "UPDATE audit_items SET result=?,note=? WHERE id=?",
                (data["result"], str(data.get("note") or "").strip()[:3000], item),
            )
            log(db, "audit.result", audit["title"], data["result"] or "open", self._team(audit), audit["id"])

    def finish(self, audit: str) -> None:
        row = self._row(audit, change=True)
        with self.db.write() as db:
            db.execute("UPDATE audits SET finished=? WHERE id=?", (time.time(), audit))
            log(db, "audit.finished", row["title"], team=self._team(row), item=audit)

    # -- the package -----------------------------------------------------------------------------
    def package(self, audit: str) -> Response:
        row = self._row(audit)
        where, values = ("1=1", ()) if row["team_id"] == access.EVERYWHERE else ("team_id=?", (row["team_id"],))
        record = {
            "about": {
                "title": row["title"],
                "scope": row["scope"],
                "from": row["starts"],
                "until": row["ends"],
                "auditor": row["person"],
                "made": _time(time.time()),
                "finished": _time(row["finished"]) or "not yet",
                "app": __version__,
            },
            "sample": [
                {"what": i["title"], "result": i["result"] or "open", "note": i["note"]}
                for i in self._items(audit)
                if i["kind"] == "sample"
            ],
            "questions": [
                {
                    "question": i["title"],
                    "asked_by": i["asked_by"],
                    "asked": _time(i["created"]),
                    "to": i["owner"],
                    "answer": i["answer"] or "none yet",
                    "answered_by": i["answered_by"],
                    "answered": _time(i["answered"]),
                    "result": i["result"] or "open",
                    "note": i["note"],
                }
                for i in self._items(audit)
                if i["kind"] == "question"
            ],
            **self._recorded(row),
        }
        with access.acting_as(access.SYSTEM):
            if "access_reviews" not in record and self.db.one(
                "SELECT 1 AS ok FROM module_versions WHERE module='evidence'"
            ):
                record["access_reviews"] = [
                    {
                        "name": r["name"],
                        "by": r["person"],
                        "started": _time(r["created"]),
                        "finished": _time(r["finished"]) or "not yet",
                        "decisions": json.loads(r["decisions"]),
                    }
                    for r in self.db.rows(
                        f"SELECT * FROM access_reviews WHERE {where} AND created>=? AND created<? ORDER BY created",  # astraforge-ignore: python-sql-text our own text with ? marks
                        *values,
                        *(
                            datetime.datetime.fromisoformat(d).timestamp() + more
                            for d, more in ((row["starts"], 0), (row["ends"], 86400))
                        ),
                    )
                ]
        signer = self.app.proofs.signer
        key = signer.public_key()
        files = {
            "audit.json": json.dumps(record, indent=1, ensure_ascii=False).encode(),
            "report.html": self._html(record).encode(),
        }
        files["README.txt"] = README.format(
            title=row["title"],
            version=__version__,
            when=record["about"]["made"],
            signed="\n  SHA256SUMS.sig   the signature of the check file, with public-key.pem" if key else "",
            check="  Signature:       openssl pkeyutl -verify -pubin -inkey public-key.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig\n"
            if key
            else "",
        ).encode()
        sums = files["SHA256SUMS"] = "".join(
            f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
        ).encode()
        if key:
            files["SHA256SUMS.sig"], files["public-key.pem"] = (
                base64.b64decode(signer.sign(sums).partition(":")[2]),
                key.encode(),
            )
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        with self.db.write() as db:
            log(db, "audit.exported", row["title"], hashlib.sha256(sums).hexdigest(), self._team(row), audit)
        return Response(
            200, out.getvalue(), "application/zip", {"Content-Disposition": "attachment; filename=audit.zip"}
        )

    @staticmethod
    def _html(record: dict) -> str:
        def show(value) -> str:
            if isinstance(value, dict):
                return (
                    "<dl>"
                    + "".join(
                        f"<dt>{escape(str(k).replace('_', ' '))}</dt><dd>{show(v)}</dd>"
                        for k, v in value.items()
                        if v not in (None, "", [], {})
                    )
                    + "</dl>"
                )
            if isinstance(value, list):
                return "<ol>" + "".join(f"<li>{show(v)}</li>" for v in value) + "</ol>" if value else "None"
            return escape(str(value)).replace("\n", "<br>")

        parts = "".join(
            f"<section><h2>{escape(k.replace('_', ' ').capitalize())}</h2>{show(v) or 'None'}</section>"
            for k, v in record.items()
        )
        return (
            '<!doctype html><html lang="en"><meta charset="utf-8"><title>Audit</title><style>body{font:14px/1.5 system-ui;max-width:900px;margin:32px auto;padding:0 16px}dt{color:#555}dd{margin:0 0 6px 16px}li{margin-bottom:8px}</style>'
            f"<h1>{escape(record['about']['title'])}</h1>{parts}</html>"
        )
