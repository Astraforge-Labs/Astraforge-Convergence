# SPDX-License-Identifier: AGPL-3.0-only
"""The application catalogue: what each team owns, who answers for it, and which repositories belong to it."""

from __future__ import annotations

import json
import re
import time

from . import access
from .db import Database, new_id
from .errors import AppError, Conflict
from .history import changes, log
from .yamlish import documents

IMPORTANCE = ("", "Low", "Normal", "High", "Critical")
SENSITIVITY = ("unknown", "public", "internal", "confidential", "restricted")
STAGES = ("", "experimental", "production", "deprecated")
MISSING = "That application does not exist."


def _text(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _names(value, limit: int, what: str) -> list[str]:
    """A list, or text with one item per line or comma."""
    parts = value if isinstance(value, list) else re.split(r"[,\n]", str(value or ""))
    names = list(dict.fromkeys(filter(None, (_text(p, 200) for p in parts))))
    if len(names) > limit:
        raise AppError(f"Use at most {limit} {what}.")
    return names


def _repo(value: str) -> str:
    """The name that scans use: owner/name without the address of the service."""
    text = re.sub(r"^(https?://[^/]+/|git@[^:]+:)", "", value.strip()).removesuffix(".git").strip("/")
    if not re.fullmatch(r"[\w.-]+(/[\w. -]+){1,5}", text):
        raise AppError(f"{value[:80]} is not a repository name such as owner/name.")
    return text


class Catalog:
    def __init__(self, db: Database):
        self.db = db

    def _fields(self, data: dict) -> dict:
        name = _text(data.get("name"), 120)
        if not name:
            raise AppError("Enter a name for the application.")
        importance, sensitivity, stage = (
            data.get("importance", 2),
            data.get("sensitivity") or "unknown",
            data.get("stage") or "",
        )
        if str(importance) not in ("1", "2", "3", "4") or sensitivity not in SENSITIVITY or stage not in STAGES:
            raise AppError("Choose a value from the list.")
        links = []
        for link in (data.get("links") or [])[:20]:
            address = str(link.get("url") or "").strip()
            if not re.match(r"https?://[^\s]+$", address) or len(address) > 2000:
                raise AppError("Each link needs a full address, starting with https://")
            links.append({"title": _text(link.get("title"), 80) or address[:80], "url": address})
        return {
            "name": name,
            "description": str(data.get("description") or "").strip()[:4000],
            "owner": _text(data.get("owner"), 120),
            "importance": int(importance),
            "sensitivity": sensitivity,
            "stage": stage,
            "environments": _names(data.get("environments"), 20, "environments"),
            "reviewers": _names(data.get("reviewers"), 30, "reviewers"),
            "links": links,
        }

    def _repos(self, data: dict) -> list[str]:
        return list(dict.fromkeys(_repo(r) for r in _names(data.get("repositories"), 100, "repositories")))

    # -- reading --------------------------------------------------------------
    def list(self) -> dict:
        """Applications, and scanned repositories that belong to none of them."""
        where, teams = access.only("application.read", "a.team_id")
        apps = self.db.rows(
            f"SELECT a.* FROM applications a WHERE {where} ORDER BY lower(a.name), a.id",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        repos: dict[str, list[str]] = {}
        for row in self.db.rows(
            f"SELECT r.application_id,r.repo FROM application_repos r JOIN applications a ON a.id=r.application_id WHERE {where} ORDER BY r.repo",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        ):
            repos.setdefault(row["application_id"], []).append(row["repo"])
        where, teams = access.only("scan.read", "s.team_id")
        orphans = self.db.rows(
            f"SELECT s.team_id AS team,s.repo,max(s.created) AS scanned FROM scans s WHERE s.application_id IS NULL AND {where} GROUP BY s.team_id,s.repo ORDER BY s.repo",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        return {"applications": [self._shape(a, repos.get(a["id"], [])) for a in apps], "without_application": orphans}

    @staticmethod
    def _shape(row: dict, repos: list[str]) -> dict:
        return {
            **{
                k: row[k]
                for k in ("id", "name", "description", "owner", "importance", "sensitivity", "stage", "created")
            },
            "team": row["team_id"],
            "environments": json.loads(row["environments"]),
            "reviewers": json.loads(row["reviewers"]),
            "links": json.loads(row["links"]),
            "repositories": repos,
        }

    def _row(self, application: str) -> dict:
        row = self.db.one("SELECT * FROM applications WHERE id=?", application)
        access.reach(row and row["team_id"], "application.read", ("application",), MISSING)
        return row

    def get(self, application: str) -> dict:
        row = self._row(application)
        repos = [
            r["repo"]
            for r in self.db.rows(
                "SELECT repo FROM application_repos WHERE application_id=? ORDER BY repo", application
            )
        ]
        found = self._shape(row, repos)
        person = access.current()
        found["scans"] = (
            self.db.rows(
                """SELECT s.id,s.repo,s.branch,s.created,(SELECT count(*) FROM findings f WHERE f.scan_id=s.id AND f.suppressed=0) AS findings
                                         FROM scans s WHERE s.application_id=? ORDER BY s.created DESC LIMIT 20""",
                application,
            )
            if person.can("scan.read", row["team_id"])
            else []
        )
        found["projects"] = (
            self.db.rows("SELECT id,name FROM projects WHERE application_id=? ORDER BY lower(name)", application)
            if person.can("work.read", row["team_id"])
            else []
        )
        found["pulls"] = (
            self.db.rows(
                "SELECT repo,number,title,url,created FROM pull_requests WHERE application_id=? ORDER BY created DESC LIMIT 20",
                application,
            )
            if person.can("code.read", row["team_id"])
            else []
        )
        return found

    def resolve(self, team: str, repo: str) -> dict | None:
        """Who answers for a repository. Used by scans, pull requests and reviews of this team."""
        with access.acting_as(
            access.SYSTEM
        ):  # it counts for everyone who works with the code, also without a right to open the catalogue
            row = self.db.one(
                "SELECT a.id,a.name,a.owner,a.importance,a.sensitivity,a.reviewers FROM applications a JOIN application_repos r ON r.application_id=a.id WHERE r.team_id=? AND lower(r.repo)=lower(?)",
                team,
                repo,
            )
        return row and {**row, "reviewers": json.loads(row["reviewers"])}

    def sensitivity(self, application: str | None) -> str:
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT sensitivity FROM applications WHERE id=?", application) if application else None
        return row["sensitivity"] if row else "unknown"

    def repo_sensitivity(self, team: str | None, repo: str) -> str:
        found = self.resolve(team, repo) if team else None
        return found["sensitivity"] if found else "unknown"

    # -- changing ---------------------------------------------------------------
    def save(self, data: dict, application: str | None = None) -> dict:
        values, repos = self._fields(data), self._repos(data)
        team = (
            self._row(application)["team_id"]
            if application
            else access.team_for_new("application.manage", data.get("team"))
        )
        with self.db.write() as db:
            application, new = self._write(db, team, values, repos, application)
        return {"id": application}

    def _write(
        self, db, team: str, values: dict, repos: list[str], application: str | None, quiet: bool = False
    ) -> tuple[str, bool]:
        stored = {k: json.dumps(v) if isinstance(v, list) else v for k, v in values.items()}
        taken = db.execute(
            "SELECT id FROM applications WHERE team_id=? AND lower(name)=lower(?)", (team, values["name"])
        ).fetchone()
        if taken and taken["id"] != application:
            raise Conflict("Your team already has an application with this name.")
        new = application is None
        if new:
            application = new_id()
            db.execute(
                "INSERT INTO applications(id,team_id,name,description,owner,importance,sensitivity,stage,environments,reviewers,links,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (application, team, *stored.values(), time.time()),
            )
            old, before = None, []
        else:
            old = db.execute("SELECT * FROM applications WHERE id=?", (application,)).fetchone()
            before = [
                r["repo"]
                for r in db.execute(
                    "SELECT repo FROM application_repos WHERE application_id=? ORDER BY repo", (application,)
                ).fetchall()
            ]
            db.execute(
                "UPDATE applications SET name=?,description=?,owner=?,importance=?,sensitivity=?,stage=?,environments=?,reviewers=?,links=? WHERE id=?",
                (*stored.values(), application),
            )
        for repo in repos:
            other = db.execute(
                "SELECT a.name FROM application_repos r JOIN applications a ON a.id=r.application_id WHERE r.team_id=? AND lower(r.repo)=lower(?) AND r.application_id<>?",
                (team, repo, application),
            ).fetchone()
            if other:
                raise Conflict(f"{repo} already belongs to {other['name']}.")
        db.execute("DELETE FROM application_repos WHERE application_id=?", (application,))
        db.executemany("INSERT INTO application_repos VALUES(?,?,?)", [(application, team, r) for r in repos])
        for table in ("scans", "pull_requests"):  # what was stored before the repository had an owner
            db.execute(f"UPDATE {table} SET application_id=NULL WHERE application_id=?", (application,))
            db.executemany(
                f"UPDATE {table} SET application_id=? WHERE team_id=? AND lower(repo)=lower(?)",
                [(application, team, r) for r in repos],
            )
        if not quiet:
            shown = {**values, "repositories": repos, "links": [k["url"] for k in values["links"]]}
            if new:
                log(db, "application.added", values["name"], team=team, item=application, after=shown)
            else:
                past = {k: json.loads(old[k]) if isinstance(values.get(k), list) else old[k] for k in values}
                past |= {"repositories": before, "links": [k["url"] for k in past["links"]]}
                log(db, "application.changed", values["name"], team=team, item=application, **changes(past, shown))
        return application, new

    def remove(self, application: str) -> None:
        row = self._row(application)
        with self.db.write() as db:
            for table in ("scans", "pull_requests", "projects"):
                db.execute(f"UPDATE {table} SET application_id=NULL WHERE application_id=?", (application,))
            db.execute("DELETE FROM applications WHERE id=?", (application,))
            log(db, "application.removed", row["name"], team=row["team_id"], item=application)

    def import_backstage(self, text: str, team: str | None) -> dict:
        """Adds or updates applications from a Backstage catalog-info.yaml. Values that the file does not have are kept."""
        team = access.team_for_new("application.manage", team)
        if len(text) > 1_000_000:
            raise AppError("This file is too large.")
        found, skipped = [], []
        for entry in documents(text):
            if not isinstance(entry, dict) or not str(entry.get("apiVersion", "")).startswith("backstage.io/"):
                raise AppError("This is not a Backstage catalogue file. It needs apiVersion: backstage.io/v1alpha1.")
            meta, spec = entry.get("metadata") or {}, entry.get("spec") or {}
            if not isinstance(meta, dict) or not isinstance(spec, dict) or not meta.get("name"):
                raise AppError("An entry in this file has no name.")
            if str(entry.get("kind")).lower() != "component":
                skipped.append(f"{entry.get('kind')} {meta['name']}")
                continue
            found.append((meta, spec))
        if not found:
            raise AppError("This file has no components, so there is nothing to import.")
        added = updated = 0
        with self.db.write() as db:
            for meta, spec in found:
                values, repos = self._from_backstage(meta, spec)
                row = db.execute(
                    "SELECT * FROM applications WHERE team_id=? AND lower(name)=lower(?)", (team, values["name"])
                ).fetchone()
                if row:
                    kept = [
                        r["repo"]
                        for r in db.execute(
                            "SELECT repo FROM application_repos WHERE application_id=?", (row["id"],)
                        ).fetchall()
                    ]
                    old = self._shape(row, kept)
                    values = {
                        **{
                            k: old[k]
                            for k in (
                                "name",
                                "description",
                                "owner",
                                "importance",
                                "sensitivity",
                                "stage",
                                "environments",
                                "reviewers",
                                "links",
                            )
                        },
                        **{k: v for k, v in values.items() if v},
                    }
                    repos = list(dict.fromkeys([*kept, *repos]))
                self._write(db, team, self._fields(values), repos, row and row["id"], quiet=True)
                added, updated = added + (not row), updated + bool(row)
            log(db, "application.imported", f"{added} added, {updated} updated", team=team)
        return {"added": added, "updated": updated, "skipped": skipped[:50]}

    @staticmethod
    def _from_backstage(meta: dict, spec: dict) -> tuple[dict, list[str]]:
        notes = meta.get("annotations") if isinstance(meta.get("annotations"), dict) else {}
        slug = (
            notes.get("github.com/project-slug")
            or notes.get("gitlab.com/project-slug")
            or notes.get("dev.azure.com/project-repo")
        )
        source = re.match(
            r"(?:url:)?https?://[^/]+/([\w.-]+/[\w.-]+)", str(notes.get("backstage.io/source-location") or "")
        )
        links = [
            {"title": k.get("title"), "url": k.get("url")}
            for k in meta.get("links") or []
            if isinstance(k, dict) and str(k.get("url", "")).startswith(("https://", "http://"))
        ]
        stage = str(spec.get("lifecycle") or "").lower()
        owner = re.sub(r"^(group|user):(default/)?", "", str(spec.get("owner") or ""), flags=re.I)
        return (
            {
                "name": str(meta.get("title") or meta["name"]),
                "description": str(meta.get("description") or ""),
                "owner": "" if owner.lower() in ("unknown", "none") else owner,
                "stage": stage if stage in STAGES else "",
                "links": links,
            },
            [_repo(slug)] if slug else [_repo(source[1])] if source else [],
        )
