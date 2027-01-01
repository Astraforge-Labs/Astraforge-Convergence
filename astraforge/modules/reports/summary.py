# SPDX-License-Identifier: AGPL-3.0-only
"""A week or a month in a few lines, for those who lead. Only totals, with the time before, and what needs a decision."""

from __future__ import annotations

import datetime
import time

from ... import access
from ...errors import AppError, NotFound

SHOWN = (
    "done",
    "added",
    "open",
    "releases",
    "emergencies",
    "failed_releases",
    "issues_new",
    "issues_fixed",
    "issues_open",
    "issues_late",
)
WORDS = {
    "done": "tickets done",
    "added": "tickets added",
    "open": "open tickets",
    "releases": "releases",
    "emergencies": "emergency releases",
    "failed_releases": "% of releases failed",
    "issues_new": "security issues found",
    "issues_fixed": "security issues fixed",
    "issues_open": "open security issues",
    "issues_late": "issues past their deadline",
}


class Summary:
    def __init__(self, app, measures):
        self.app, self.db, self.measures = app, app.db, measures

    def read(self, days) -> dict:
        try:
            days = int(days or 7)
        except (TypeError, ValueError):
            days = 0
        if days not in (7, 30, 90):
            raise AppError("Choose 7, 30 or 90 days.")
        until, shown = datetime.datetime.now(datetime.UTC).date(), self.measures.open_to(SHOWN)
        since = until - datetime.timedelta(days=days - 1)
        before = since - datetime.timedelta(days=1)
        ask = lambda first, last: self.measures.read(
            {"measures": ",".join(shown), "since": first.isoformat(), "until": last.isoformat(), "by": "month"}
        )
        try:
            if not shown:
                raise NotFound("")
            now, old = ask(since, until), ask(before - datetime.timedelta(days=days - 1), before)
        except NotFound:
            return {
                "days": days,
                "since": since.isoformat(),
                "until": until.isoformat(),
                "lines": [],
                "hidden": 0,
                "small": self.measures.small,
                "waits": [],
            }
        was = {s["measure"]: s["total"] for s in old["series"]}
        lines = []
        for s in now["series"]:
            name, value, past = s["measure"], s["total"], was.get(s["measure"])
            if value is None and past is None:
                continue
            better = self.measures.better(name)
            change = round((value or 0) - (past or 0), 2)
            lines.append(
                {
                    "id": name,
                    "value": value or 0,
                    "before": past or 0,
                    "text": f"{value or 0:g}{'' if name == 'failed_releases' else ' '}{WORDS[name]}",
                    "note": "The same as before"
                    if not change
                    else f"{abs(change):g} {'more' if change > 0 else 'fewer'} than in the {days} days before",
                    "good": None if not change or not better else (change > 0) == (better == "up"),
                }
            )
        return {
            "days": days,
            "since": since.isoformat(),
            "until": until.isoformat(),
            "lines": lines,
            "hidden": now["hidden"],
            "small": self.measures.small,
            "waits": self._waits(),
        }

    def _waits(self) -> list[dict]:
        """What needs a decision of this person. The same cards as on Home."""
        from ...home import page

        return [
            {"title": c["title"], "count": c["count"], "to": c["to"]}
            for c in page(self.app, False)["cards"]
            if c["count"] and c["id"] in ("second", "exceptions", "changes", "releases", "duties", "requests")
        ]

    @staticmethod
    def leads(person) -> bool:
        return person.can("report.read") and not person.can("work.edit")

    def card(self, add, person) -> None:
        if self.leads(person):
            found = self.read(7)
            add.put(
                {
                    "id": "summary",
                    "title": "The last seven days",
                    "count": len(found["lines"]),
                    "items": [
                        {"text": x["text"], "note": x["note"], "to": "reports/summary"} for x in found["lines"][:6]
                    ],
                    "empty": "Nothing was counted in the last seven days.",
                    "to": "reports/summary",
                }
            )

    def look(self) -> int:
        """Every hour as the system. On Mondays everyone who leads gets one message, also by email when they want that."""
        now, told = datetime.datetime.now(datetime.UTC), 0
        if now.weekday() != 0 or now.hour < 5:
            return 0
        week = "{}-{}".format(*now.isocalendar()[:2])
        with access.acting_as(access.SYSTEM):
            people = [
                r["person_id"]
                for r in self.db.rows(
                    "SELECT DISTINCT person_id FROM memberships WHERE ends IS NULL OR ends>?", time.time()
                )
            ]
        for p in people:
            person = self.app.people.actor(p)
            if not person or not self.leads(person):
                continue
            with access.acting_as(person):
                lines = self.read(7)["lines"]
            if lines:
                with access.acting_as(access.SYSTEM), self.db.write() as db:
                    told += self.app.notices.own(
                        db,
                        {p},
                        "summary",
                        f"Your week until {now.date()}",
                        "reports/summary",
                        ". ".join(x["text"] for x in lines),
                        f"summary:{week}",
                    )
        return told
