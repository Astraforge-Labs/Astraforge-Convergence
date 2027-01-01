# SPDX-License-Identifier: AGPL-3.0-only
"""Pages that the AI opens with the right filter. The model names a page and its filters, and the address is put together here.

A filter counts only when it is in this table and its value has the right form. So an address can lead only to a page of
AstraForge, and the page asks the server again for what this person may see.
"""

from __future__ import annotations

import re
from typing import NamedTuple
from urllib.parse import parse_qsl, urlencode

from . import access
from .errors import AppError, NotFound

LEVELS = {"critical": "4", "high": "3", "medium": "2", "low": "1"}
TYPES = ("epic", "feature", "story", "task", "bug", "finding")
WORDS, YES = "words", "true"
HEX = re.compile(r"[0-9a-f]{32}")


class Page(NamedTuple):
    title: str
    right: str
    place: str  # with {project} the id of a project is put in
    filters: dict  # name: WORDS for free text, YES for a switch, or the allowed values
    look: str = ""  # the look that counts how much is shown
    kind: str = ""  # an item that can be open on this page, see places.py


PAGES = {
    "issues": Page(
        "Issues",
        "scan.read",
        "cops/issues",
        {
            "state": ("open", "accepted", "fixed", "wrong"),
            "severity": tuple(LEVELS),
            "late": YES,
            "text": WORDS,
            "repository": WORDS,
            "owner": WORDS,
        },
        "issues",
        "issue",
    ),
    "board": Page(
        "Board",
        "work.read",
        "orchestrator/{project}/board",
        {"text": WORDS, "owner": WORDS, "type": TYPES, "late": YES, "running_sprint": YES},
        "tickets",
    ),
    "sprints": Page("Sprints", "work.read", "orchestrator/{project}/plan", {}),
    "tests": Page("Tests", "work.read", "orchestrator/{project}/tests", {}),
    "findings": Page("Findings", "scan.read", "cops/findings", {"text": WORDS, "severity": tuple(LEVELS)}),
    "compare branches": Page("Compare branches", "scan.read", "cops/compare", {}),
    "exceptions": Page(
        "Exceptions", "scan.read", "cops/exceptions", {"state": ("asked", "approved", "refused", "ended")}
    ),
    "releases": Page(
        "Releases",
        "pipeline.read",
        "deploy/releases",
        {"text": WORDS, "state": ("asked", "approved", "running", "done", "failed", "refused", "stopped")},
        "releases",
        "release",
    ),
    "changes": Page(
        "Changes",
        "work.read",
        "deploy/changes",
        {"text": WORDS, "state": ("asked", "approved", "refused", "replaced")},
        "changes",
        "change",
    ),
    "pipelines": Page("Pipelines", "pipeline.read", "deploy/pipelines", {}),
    "infrastructure": Page("Infrastructure", "pipeline.read", "deploy/infrastructure", {}),
    "runs": Page("Runs", "pipeline.read", "deploy/runs", {}),
    "code": Page("Code", "code.read", "workbench", {}),
    "applications": Page(
        "Applications", "application.read", "applications/all", {"text": WORDS}, "applications", "application"
    ),
    "connections": Page("Connections", "connection.read", "connections", {}),
    "models": Page("AI models", "model.read", "models", {}),
    "teams": Page("Teams and people", "team.read", "teams", {}),
    "documents": Page("Made with you", "app.use", "made", {}, "", "made"),
    "my files": Page("My files", "app.use", "files", {"text": WORDS}, "", "upload"),
    "bin": Page("Bin", "app.use", "settings/bin", {}),
    "calendar": Page("Calendar", "app.use", "home", {}),
    "home": Page("Home", "app.use", "home", {}),
}


class Focus:
    def __init__(self, app):
        self.app, self.pages = app, dict(PAGES)  # a module may add its own page in `start`

    def _filters(self, page: Page, given: dict) -> dict[str, str]:
        found = {}
        for name, form in page.filters.items():
            value = given.get(name)
            if value in (None, "", False, []):
                continue
            if form == YES:
                found[name] = "1"
            elif form == WORDS:
                found[name] = " ".join(str(value).split())[:100]
            else:
                value = str(value).lower()
                if value not in form:
                    raise AppError(f"{name} is one of: {', '.join(form)}.")
                found[name] = LEVELS.get(value, value) if form == tuple(LEVELS) else value
        return found

    def project(self, given: dict, known: dict) -> str:
        """By the number of an item, or by its name or short name. Without one, the only project that there is."""
        wanted = given.get("project")
        if str(wanted).isdigit() and int(wanted) in known:
            kind, record = known[int(wanted)][:2]
            if kind == "project":
                return self.app.places.open(kind, record)["id"]
        rows = self.app.projects.list()
        words = str(wanted or "").strip().lower()
        codes = {r["id"]: r["code"].lower() for r in self.app.db.rows("SELECT id,code FROM projects")}
        found = [r for r in rows if words and words in (r["name"].lower(), codes.get(r["id"]))] or [
            r for r in rows if words in r["name"].lower()
        ]
        if len(found) != 1:
            raise AppError(
                "Name the project. There are: "
                + (", ".join(r["name"] for r in found[:20] or rows[:20]) or "none")
                + "."
            )
        return found[0]["id"]

    def place(self, given: dict, known: dict | None = None, count: bool = True) -> dict:
        """The address for a page with its filters, and a line that says what it shows."""
        if "setup" in given:
            return self._secure_setup(given)
        page = self.pages.get(str(given.get("tab") or "").lower())
        if not page or not access.current().can(page.right):
            raise NotFound("That page does not exist, or this person may not open it.")
        filters, place, where = self._filters(page, given), page.place, ""
        if "{project}" in place:
            project = self.project(given, known or {})
            where, place = self.app.places.open("project", project)["label"], place.replace("{project}", project)
        note = ", ".join(filter(None, [where, *(self._word(n, v) for n, v in filters.items())])) or "Everything"
        if count and page.look and filters:
            look, words = self.app.looks[page.look], {n: v for n, v in given.items() if n in page.filters}
            found = look.find(self.app, {**words, **({"project": where} if where else {})})[1]
            note += f". {found} found"
        return {
            "place": place + ("?" + urlencode({**filters, "by": "ai"}) if filters else ""),
            "title": page.title,
            "note": note,
        }

    def _secure_setup(self, given: dict) -> dict:
        """Offer a human-operated form, never a write or model-supplied credential."""
        from .connector import catalog, named_in

        tab = given.get("tab")
        if tab not in ("connections", "models") or set(given) - {"tab", "setup", "open"}:
            raise AppError(
                "A setup needs only a service or provider name. Enter credentials in the secure form, not the chat."
            )
        me = access.current()
        if tab == "models":
            from .providers import BY_ID

            if not me.can("model.read") or not me.can("model.manage"):
                raise NotFound("You may not add models. Ask someone who manages models.")
            provider = BY_ID.get(str(given["setup"]).lower())
            if not provider or self.app.db.shared and provider["kind"] == "chatgpt":
                raise AppError("Choose an available AI provider from Models.")
            return {
                "place": "models",
                "setup": provider["id"],
                "title": "Add " + provider["name"],
                "note": "Open the secure form. No model has been created.",
            }
        if not me.can("connection.read") or not (me.can("connection.manage") or me.can("connection.own")):
            raise NotFound("You may not add a connection. Ask someone who manages connections.")
        named = named_in(str(given["setup"]))
        info = catalog().get(str(given["setup"]).lower()) or (named[0] if len(named) == 1 else None)
        if not info:
            raise AppError("Choose a supported service from Connections.")
        return {
            "place": "connections",
            "setup": info["id"],
            "title": "Connect " + info["name"],
            "note": "Open the secure form. No connection has been created.",
        }

    @staticmethod
    def _word(name: str, value: str) -> str:
        level = {v: k for k, v in LEVELS.items()}.get(value, value) if name == "severity" else value
        return {"late": "late", "running_sprint": "in the running sprint"}.get(name) or (
            f"{level} and higher"
            if name == "severity" and value != "4"
            else level
            if name in ("severity", "state", "type")
            else f"{name} {value}"
        )

    def describe(self, place: str) -> tuple[str, list | None]:
        """What someone looks at while they ask, from the address of the page. Anything unknown says nothing."""
        path, _, query = str(place or "")[:1000].partition("?")
        parts = path.split("/")
        if parts[0] == "event" and len(parts) == 2 and HEX.fullmatch(parts[1]):
            row = self.app.db.one("SELECT title FROM events WHERE id=? AND person_id=?", parts[1], access.current().id)
            return (
                (
                    f"The person writes about the meeting “{row['title']}” that just ended. Turn what they write into short notes, and prepare tasks when there are any.",
                    None,
                )
                if row
                else ("", None)
            )
        opened, page = None, None
        if parts[0] == "orchestrator" and len(parts) >= 3 and HEX.fullmatch(parts[1]):
            opened = ["ticket", parts[3]] if parts[2] == "ticket" and len(parts) > 3 else ["project", parts[1]]
            page = next(
                (p for p in self.pages.values() if p.place == "orchestrator/{project}/" + parts[2]), self.pages["board"]
            )
        else:
            page = next((p for p in self.pages.values() if p.place == "/".join(parts[:2])), None) or next(
                (p for p in self.pages.values() if p.place == parts[0]), None
            )
            if page and page.kind and HEX.fullmatch(parts[-1]):
                opened = [page.kind, parts[-1]]
        if not page or not access.current().can(page.right):
            return "", None
        try:
            asked = dict(parse_qsl(query))
            names = {v: k for k, v in LEVELS.items()}
            filters = self._filters(page, {k: names.get(v, v) if k == "severity" else v for k, v in asked.items()})
        except AppError:
            filters = {}
        said = ", ".join(self._word(n, v) for n, v in filters.items())
        return f"The person looks at the page {page.title}{' with the filter: ' + said if said else ''}.", opened
