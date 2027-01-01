# SPDX-License-Identifier: AGPL-3.0-only
"""Evidence for auditors: the full record of a release as a signed package, and reviews of access. It only reads the work of the core."""

from __future__ import annotations

from ...routing import Routes
from ...rowrules import TEAM, rule
from .. import Change, Module, Page
from .record import Evidence

routes = Routes()
# "IF NOT EXISTS" and "IF EXISTS", because early copies made these tables in the core.
TABLES = Change(
    """
CREATE TABLE IF NOT EXISTS access_reviews(id TEXT PRIMARY KEY, team_id TEXT NOT NULL, name TEXT NOT NULL, person TEXT NOT NULL, decisions TEXT NOT NULL, created REAL NOT NULL, finished REAL);
""",
    "DROP POLICY IF EXISTS own ON access_reviews;" + rule("access_reviews", TEAM),
)


def card(add, person) -> None:
    """On the first page of auditors and managers."""
    if person.can("evidence.read") and (not person.can("work.edit") or person.can("report.read")):
        add(
            "evidence",
            "Latest releases for evidence",
            "evidence.read",
            "r.team_id",
            "SELECT r.id,r.version,r.state,e.name FROM releases r JOIN environments e ON e.id=r.environment_id WHERE {where} AND r.state IN ('done','failed') ORDER BY r.finished DESC LIMIT 50",
            lambda r: {
                "text": f"{r['version']} to {r['name']}",
                "note": "Released" if r["state"] == "done" else "Failed",
                "to": f"evidence/release/{r['id']}",
            },
            "There are no finished releases yet.",
            to="evidence",
        )


def start(app) -> Evidence:
    app.home_cards.append(card)
    evidence = Evidence(app.db, app.people, app.proofs.signer, app.history)
    evidence.tell = app.tell
    return evidence


@routes("GET", "/api/evidence", "evidence.read")
def list_evidence(app, q):
    return app.part("evidence").list()


@routes("GET", "/api/evidence/<id>", "evidence.read")
def evidence_of(app, q, id):
    return app.part("evidence").show(id)


@routes("POST", "/api/evidence/<id>/export", "evidence.export")
def export_evidence(app, q, id):
    return app.part("evidence").package(id)


@routes("POST", "/api/teams/<id>/access-reviews", "access.review")
def start_access_review(app, q, id):
    return app.part("evidence").start_review(id)


@routes("POST", "/api/access-reviews/<id>/finish", "access.review")
def finish_access_review(app, q, id):
    return app.part("evidence").finish_review(id, q.get("decisions"))


module = Module(
    id="evidence",
    name="Evidence",
    about="The record of each release for auditors, and reviews of access.",
    start=start,
    routes=routes,
    changes=(TABLES,),
    events={
        "evidence.exported": "Exported evidence",
        "access.review_finished": "Finished an access review",
        "access.review_started": "Started an access review",
    },
    page=Page("Evidence", "file-text", "evidence.read", after="applications"),
)
