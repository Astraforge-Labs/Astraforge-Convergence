# SPDX-License-Identifier: AGPL-3.0-only
"""Questions about code, and changes to it, in the repositories that a team has connected.

The AI reads a file only when it asks for it, and lines that look like a stored secret are left out. A change becomes a draft
of the person after a yes, the same draft as in Workbench, and a pull request after another yes. Nothing is written to a branch
that others use.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time

from . import access, github
from .cops import scan_text, zip_files
from .errors import AppError, NotFound

HOSTS = ("github", "gitlab", "azure-devops")
MATCHES, LINES, KEEP = 40, 400, 600
HIDDEN = "(this line looks like a stored secret and is left out)"
SKIP = re.compile(
    r"(^|/)(node_modules|vendor|dist|build|\.git|target|bin|obj)/|\.(min\.js|map|lock|svg|png|jpg|pdf|zip)$|(^|/)package-lock\.json$"
)


def hosts(app, right: str) -> list[dict]:
    return [c for c in app.connectors.list() if c["connector"] in HOSTS and access.current().can(right, c["team"])]


def where(app, q: dict, right: str = "code.read") -> tuple[dict, str, str]:
    """The connection, the repository and the branch that someone means."""
    repo, named = str(q.get("repository") or "").strip(), str(q.get("connection") or "").lower()
    if not repo:
        raise AppError("Name the repository like owner/name. The look repositories lists the known ones.")
    github.check_any_repo(repo)
    found = [c for c in hosts(app, right) if not named or named in c["name"].lower()]
    if len(found) > 1:  # the one that has been used for this repository before
        used = {
            r["connection_id"]
            for r in app.db.rows(
                "SELECT connection_id FROM drafts WHERE lower(repo)=lower(?) AND person_id=?", repo, access.current().id
            )
        }
        found = [c for c in found if c["id"] in used] or found
    if len(found) != 1:
        raise AppError(
            "Name the connection for the code: "
            + (", ".join(c["name"] for c in found or hosts(app, right)) or "none is connected")
            + "."
        )
    branch = str(q.get("branch") or "").strip()
    return (
        found[0],
        repo,
        github.check_branch(branch) if branch else app.github.branches(found[0]["id"], repo)["default"],
    )


def level(app, connection: dict, repo: str) -> str:
    return app.applications.repo_sensitivity(connection["team"], repo)


def without_secrets(path: str, text: str) -> str:
    found = {f["line"] for f in scan_text(path, text) if f["type"] == "Secret"}
    return "\n".join(HIDDEN if n in found else line for n, line in enumerate(text.split("\n"), 1)) if found else text


class Copies:
    """The last downloads, for a few minutes, so that three questions about one commit need one download."""

    def __init__(self):
        self.lock, self.kept = threading.Lock(), {}

    def of(self, app, connection: str, repo: str, branch: str, everything: bool = False) -> dict[str, str]:
        """The text files of a branch. `everything` also gives the lists of libraries that a person does not read."""
        sha = app.github.commit(connection, repo, branch)["sha"]  # asked each time, so a lost right counts at once
        key = (connection, repo.lower(), sha, everything)
        with self.lock:
            self.kept = {k: v for k, v in self.kept.items() if time.monotonic() - v[0] < KEEP}
            if key in self.kept:
                return self.kept[key][1]
        found = {}
        for path, data in zip_files(app.github.archive(connection, repo, sha)):
            if (
                data is None
                or b"\0" in data[:4000]
                or not (everything and path.endswith("package-lock.json"))
                and (len(data) > github.MAX_FILE or SKIP.search(path))
            ):
                continue
            found[path] = data.decode("utf-8", "replace")
        with self.lock:
            self.kept = dict([*list(self.kept.items())[-1:], (key, (time.monotonic(), found))])
        return found


COPIES = Copies()


# -- looks ---------------------------------------------------------------------------------
def repositories(app, q: dict):
    from .ask import Item, _words

    words, values = _words(q.get("text"), "r.repo", "a.name")
    limit, teams = access.only("application.read", "r.team_id")
    rows = (
        app.db.rows(
            f"SELECT r.repo,a.id,a.name,a.owner FROM application_repos r JOIN applications a ON a.id=r.application_id WHERE {limit}{words} ORDER BY lower(r.repo) LIMIT 100",  # astraforge-ignore: python-sql-text the added parts are our own text with ? marks
            *teams,
            *values,
        )
        if access.current().can("application.read")
        else []
    )
    limit, teams = access.only("scan.read", "s.team_id")
    seen = {r["repo"].lower() for r in rows}
    more = (
        app.db.rows(
            f"SELECT DISTINCT s.repo FROM scans s WHERE {limit} ORDER BY s.repo LIMIT 100",  # astraforge-ignore: python-sql-text the added part is our own text with ? marks
            *teams,
        )
        if access.current().can("scan.read")
        else []
    )
    asked = str(q.get("text") or "").lower()
    items = [
        Item(f"{r['repo']} | application {r['name']} | owner {r['owner'] or 'nobody'}", "application", r["id"])
        for r in rows
    ] + [
        Item(f"{r['repo']} | no application")
        for r in more
        if r["repo"].lower() not in seen and asked in r["repo"].lower()
    ]
    return items, len(items)


def code(app, q: dict):
    """File names, or the lines that hold a text."""
    from .ask import Item

    connection, repo, branch = where(app, q)
    part, wanted, rank = (
        str(q.get("path") or "").lower()[:200],
        str(q.get("find") or "")[:200],
        level(app, connection, repo),
    )
    if not wanted.strip():
        found = [
            f["path"] for f in app.github.tree(connection["id"], repo, branch)["files"] if part in f["path"].lower()
        ]
        return [
            Item(
                "Files in "
                + repo
                + ", branch "
                + branch
                + ":\n"
                + "\n".join(found[:400])
                + ("" if len(found) <= 400 else f"\n{len(found) - 400} more. Name a part of the path."),
                raw=True,
                level=rank,
            )
        ] if found else [], len(found)
    exact, hits = wanted.lower(), []
    for path, text in COPIES.of(app, connection["id"], repo, branch).items():
        if part in path.lower() and exact in text.lower():
            hits += [
                (path, n, line.strip()[:240])
                for n, line in enumerate(without_secrets(path, text).split("\n"), 1)
                if exact in line.lower()
            ]
    return [Item(f"{path}:{n}: {line}", raw=True, level=rank) for path, n, line in hits[:MATCHES]], len(hits)


def file(app, q: dict):
    from .ask import Item

    connection, repo, branch = where(app, q)
    found = app.github.open_file(connection["id"], repo, branch, str(q.get("path") or ""))
    if found["original"] is None and not found["draft"]:
        raise NotFound(f"There is no file {str(q.get('path'))[:200]} in {repo}, branch {branch}.")
    lines = without_secrets(found["path"], found["content"]).split("\n")
    try:
        first = max(1, int(q.get("from") or 1))
        count = max(1, min(2000, int(q.get("lines") or LINES)))
    except (TypeError, ValueError):
        raise AppError("from and lines are numbers.") from None
    part = lines[first - 1 : first - 1 + count]
    return [
        Item(
            f"{found['path']} in {repo}, branch {branch}{', with your draft' if found['draft'] else ''}, lines {first} to {first + len(part) - 1} of {len(lines)}:\n"
            + "\n".join(part),
            raw=True,
            level=level(app, connection, repo),
        )
    ], 1


# -- changes -----------------------------------------------------------------------------------
def mark(content: str | None) -> str:
    return "" if content is None else hashlib.sha256(content.encode()).hexdigest()


def draft_mark(app, place: list) -> dict:
    """What a draft of this person looks like now, for the check before a change."""
    row = app.db.one(
        "SELECT content FROM drafts WHERE person_id=? AND connection_id=? AND repo=? AND branch=? AND path=?",
        access.current().id,
        *place,
    )
    return {"text": mark(row and row["content"])}


def drafts_mark(app, connection: str, repo: str, branch: str) -> str:
    rows = app.db.rows(
        "SELECT path,content FROM drafts WHERE person_id=? AND connection_id=? AND repo=? AND branch=? ORDER BY path",
        access.current().id,
        connection,
        repo,
        branch,
    )
    return mark(json.dumps([[r["path"], r["content"]] for r in rows]))


def count(lines: list[dict]) -> str:
    return f"{sum(x['kind'] == '+' for x in lines)} lines added, {sum(x['kind'] == '-' for x in lines)} removed"


def change(d, q: dict) -> None:
    connection, repo, branch = where(d.app, q, "code.edit")
    files = q.get("files") if isinstance(q.get("files"), list) else [q]
    if not files or len(files) > 20:
        raise AppError("Change one to 20 files at once.")
    if len({str(f.get("path")) for f in files if isinstance(f, dict)}) < len(files):
        raise AppError("Put all edits of one file together.")
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("edits"), list):
            raise AppError(
                'Each file needs a path and edits: a list of {"find": text that is in the file exactly once, "replace": the new text}. For a new file, find is empty.'
            )
        found = d.app.github.open_file(connection["id"], repo, branch, str(f.get("path") or ""))
        if any(HIDDEN in str(e.get("replace")) for e in f["edits"] if isinstance(e, dict)):
            raise AppError(
                "A line with a secret was left out of what you saw. Do not write it. A person has to change that line."
            )
        try:
            after = github.apply_edits(found["content"], json.dumps(f["edits"]))
        except AppError:
            raise AppError(
                f"The edits do not fit {found['path']}. Each find must be in the file exactly once, with the same spaces. Look at the file again."
            ) from None
        if after == found["content"]:
            raise AppError(f"This does not change {found['path']}.")
        lines, place = github.diff(found["content"], after), [connection["id"], repo, branch, found["path"]]
        body = dict(zip(("connection", "repo", "branch", "path"), place))
        back = (
            [
                "POST",
                "/api/code/save",
                {**body, "content": found["content"], "original": found["original"], "commit": found["commit"]},
            ]
            if found["draft"]
            else ["POST", "/api/code/discard", body]
        )
        at = d.add(
            f"{'Write' if found['original'] is None else 'Change'} {found['path']}",
            "POST",
            "/api/code/save",
            {**body, "content": after, "original": found["original"], "commit": found["commit"]},
            fields=[["Lines", None, count(lines)]],
            check={"kind": "draft", "id": place, "text": mark(found["content"]) if found["draft"] else ""},
            back=back,
            team=connection["team"],
        )
        d.steps[at]["diff"] = lines[:400]
    names = f"{len(d.steps)} files" if len(d.steps) > 1 else d.steps[0]["request"][2]["path"]
    d.title, d.label = f"Change {names} in {repo}", "Keep as my draft"


def publish(d, q: dict) -> None:
    connection, repo, branch = where(d.app, q, "code.publish")
    files = d.app.github.review(connection["id"], repo, branch)
    if not files:
        raise AppError("There are no drafts for this branch. Prepare a code change first, and wait for the yes.")
    title = " ".join(str(q.get("title") or "").split())[:200]
    if not title:
        raise AppError(
            "Give the pull request a title. Start with the key of the ticket when there is one, such as PAY-12."
        )
    asked = d.add(
        "Ask for it",
        "POST",
        "/api/code/publish",
        {
            "connection": connection["id"],
            "repo": repo,
            "branch": branch,
            "title": title,
            "body": str(q.get("text") or "")[:20000],
            "expect": drafts_mark(d.app, connection["id"], repo, branch),
        },
        team=connection["team"],
        quiet=True,
    )
    at = d.add(
        f"Draft pull request in {repo}: {title}",
        "POST",
        {"$step": asked, "path": "/api/approvals/$id/confirm"},
        {},
        fields=[["Into", None, branch], *([f["path"], None, count(f["lines"])] for f in files[:30])],
        team=connection["team"],
    )
    d.steps[at]["diff"] = [line for f in files for line in ({"kind": "@", "number": "", "text": ""}, *f["lines"])][:400]
    d.title, d.label = (
        f"Open a draft pull request in {repo} with {len(files)} {'file' if len(files) == 1 else 'files'}",
        "Open the pull request",
    )
