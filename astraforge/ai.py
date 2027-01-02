# SPDX-License-Identifier: AGPL-3.0-only
"""Rules for the use of AI: which model may see which data, who may use it, how much it may cost, and a record of use."""

from __future__ import annotations

import datetime
import json
import re
import time

from . import access
from .catalog import SENSITIVITY
from .db import Database, new_id
from .errors import AppError, Forbidden, NotFound
from .history import log

LEVEL = {name: i for i, name in enumerate(SENSITIVITY)}  # unknown is lowest here, and the policy says what it counts as
STOPPED = "An administrator has stopped all AI work. The rest of AstraForge works as usual."
START = {
    "own_models": True,
    "unknown_as": "internal",
    "stopped": False,
}
LEVELS = (
    "look",
    "ask",
    "normal",
    "auto",
)  # how far the AI may go by itself, from the strictest. See abilities/rules.py


def is_local(address: str) -> bool:
    return bool(re.match(r"https?://(127\.|localhost[:/]|localhost$|\[::1\])", address))


def month() -> float:
    today = datetime.datetime.now(datetime.UTC)
    return today.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()


class AiControl:
    def __init__(self, db: Database):
        self.db = db

    def policy(self) -> dict:
        """`level` is the most that anyone may allow the AI here. In a team nobody works without questions until an administrator says so."""
        kept = json.loads(self.db.setting("ai_policy", "{}"))
        if kept.pop("ask_all", False):  # a switch until version 1.0
            kept["level"] = "ask"
        return {**START, "level": "normal" if self.db.shared else "auto", **kept}

    def set_policy(self, data: dict) -> None:
        old = self.policy()
        new = {
            "own_models": bool(data.get("own_models")),
            "unknown_as": data.get("unknown_as"),
            "level": data.get("level", old["level"]),
            "stopped": old["stopped"],
        }
        if new["unknown_as"] not in SENSITIVITY[1:] or new["level"] not in LEVELS:
            raise AppError("Choose a value from the list.")
        self.db.set_setting("ai_policy", json.dumps(new))
        with self.db.write() as db:
            log(db, "ai.policy", "AI rules", before=old, after=new)

    def stopped(self) -> bool:
        return self.policy()["stopped"]

    def stop(self, on: bool) -> None:
        """For an emergency: no question to a model, no change by the chat and no step of a goal, for everyone, from the next request on."""
        self.db.set_setting("ai_policy", json.dumps({**self.policy(), "stopped": bool(on)}))
        with self.db.write() as db:
            log(db, "ai.stopped", "All AI work", "stopped" if on else "goes on")

    def set_limit(self, team: str, tokens, cost, person_tokens=None) -> None:
        try:
            tokens, cost, each = int(tokens or 0) or None, float(cost or 0) or None, int(person_tokens or 0) or None
        except (TypeError, ValueError):
            raise AppError("Enter numbers for the limits.") from None
        if (tokens or 0) < 0 or (cost or 0) < 0 or (each or 0) < 0:
            raise AppError("A limit cannot be below zero.")
        row = self.db.one("SELECT name FROM teams WHERE id=?", team)
        if not row and team != access.PERSONAL_TEAM:
            raise NotFound("That team does not exist.")
        with self.db.write() as db:
            old = db.execute("SELECT tokens,cost,person_tokens FROM ai_limits WHERE team_id=?", (team,)).fetchone()
            db.execute(
                "INSERT INTO ai_limits(team_id,tokens,cost,person_tokens) VALUES(?,?,?,?) ON CONFLICT(team_id) DO UPDATE SET tokens=excluded.tokens,cost=excluded.cost,person_tokens=excluded.person_tokens",
                (team, tokens, cost, each),
            )
            log(
                db,
                "ai.limit",
                row["name"] if row else "This PC",
                team=team,
                before={
                    "tokens": old and old["tokens"],
                    "cost": old and old["cost"],
                    "each person": old and old["person_tokens"],
                },
                after={"tokens": tokens, "cost": cost, "each person": each},
            )

    # -- one place that every request to a model passes --------------------------------
    def team_for(self, model: dict, team: str | None = None) -> str:
        """The team that uses the model, and that its use counts for."""
        if model["team_id"] != access.EVERYWHERE:
            return model["team_id"]
        return team or self._own_team(json.loads(model["teams"] or "[]"))

    def _own_team(self, allowed: list[str]) -> str:
        """For somebody who looks at all of their teams. A question must never fail only because nobody chose one of them."""
        mine = access.current().teams("model.use")
        if not mine:
            raise Forbidden(access.REFUSED)
        if access.EVERYWHERE in mine:
            return allowed[0] if allowed else access.EVERYWHERE
        teams = sorted((mine & set(allowed) if allowed else mine) - {access.OWN}) or sorted(mine)
        return next((t for t in teams if not self._used_up(t)), teams[0])

    def allow(self, model: dict, team: str, sensitivity: str) -> None:
        if self.stopped():
            raise Forbidden(STOPPED)
        if model["team_id"] == access.EVERYWHERE:
            allowed = json.loads(model["teams"] or "[]")
            if allowed and team not in allowed:
                raise Forbidden("Your team may not use this model.")
        elif team != access.PERSONAL_TEAM and not self.policy()["own_models"]:
            raise Forbidden("Your organization allows only the models that it provides.")
        level = self.policy()["unknown_as"] if sensitivity == "unknown" else sensitivity
        if LEVEL[level] > LEVEL[model["max_sensitivity"]]:
            said = (
                f"{level} data"
                if sensitivity != "unknown"
                else f"data without a set sensitivity, which counts as {level}"
            )
            raise Forbidden(
                f"{model['name']} may only see {model['max_sensitivity']} data, and this is {said}. Choose another model."
            )
        if used_up := self._used_up(team):
            raise Forbidden(used_up)

    def _used_up(self, team: str) -> str:
        """Why this team, or this person in it, may not ask any more this month. Empty while they may."""
        limit = self.db.one("SELECT tokens,cost,person_tokens FROM ai_limits WHERE team_id=?", team)
        if not limit:
            return ""
        used = self.db.one(
            "SELECT coalesce(sum(tokens_in+tokens_out),0) AS tokens,coalesce(sum(cost),0) AS cost FROM ai_usage WHERE team_id=? AND time>=?",
            team,
            month(),
        )
        if limit["tokens"] and used["tokens"] >= limit["tokens"] or limit["cost"] and used["cost"] >= limit["cost"]:
            return "Your team has reached its AI limit for this month. An administrator can raise it."
        mine = self.db.one(
            "SELECT coalesce(sum(tokens_in+tokens_out),0) AS n FROM ai_usage WHERE team_id=? AND person_id=? AND time>=?",
            team,
            access.current().id,
            month(),
        )
        if limit["person_tokens"] and mine["n"] >= limit["person_tokens"]:
            return "You have reached your own AI limit for this month. An administrator can raise it."
        return ""

    def may_see(self, model: dict, sensitivity: str) -> bool:
        return (
            LEVEL[self.policy()["unknown_as"] if sensitivity == "unknown" else sensitivity]
            <= LEVEL[model["max_sensitivity"]]
        )

    def record(self, model: dict, team: str, purpose: str, tokens_in: int, tokens_out: int) -> None:
        """Size and cost only, never the text."""
        cost = (tokens_in * (model["price_in"] or 0) + tokens_out * (model["price_out"] or 0)) / 1_000_000
        with self.db.write() as db:
            db.execute(
                "INSERT INTO ai_usage VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    new_id(),
                    time.time(),
                    team,
                    access.current().id,
                    model["id"],
                    model["name"],
                    purpose,
                    tokens_in,
                    tokens_out,
                    cost,
                ),
            )

    def usage(self) -> dict:
        """Totals of this month. Nobody sees what a single colleague used."""
        right = "app.ai" if access.current().can("app.ai") else "report.read"
        where, teams = access.only(right, "u.team_id")
        rows = self.db.rows(
            f"SELECT u.team_id AS team,u.model_name AS model,u.purpose,count(*) AS uses,sum(u.tokens_in) AS tokens_in,sum(u.tokens_out) AS tokens_out,sum(u.cost) AS cost FROM ai_usage u WHERE {where} AND u.time>=? GROUP BY u.team_id,u.model_name,u.purpose ORDER BY sum(u.tokens_in+u.tokens_out) DESC",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
            month(),
        )
        where, teams = access.only(right, "l.team_id")
        limits = self.db.rows(
            f"SELECT l.team_id AS team,l.tokens,l.cost,l.person_tokens FROM ai_limits l WHERE {where}",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        names = {t["id"]: t["name"] for t in self.db.rows("SELECT id,name FROM teams")}
        names |= {access.EVERYWHERE: "The whole organization", access.OWN: "People without a team"}
        return {
            "since": month(),
            "rows": [
                {
                    **r,
                    "tokens_in": int(r["tokens_in"]),
                    "tokens_out": int(r["tokens_out"]),
                    "team_name": names.get(r["team"], "This PC"),
                }
                for r in rows
            ],
            "limits": {
                r["team"]: {"tokens": r["tokens"], "cost": r["cost"], "person_tokens": r["person_tokens"]}
                for r in limits
            },
        }
