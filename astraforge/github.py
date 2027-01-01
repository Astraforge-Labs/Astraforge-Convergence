# SPDX-License-Identifier: AGPL-3.0-only
"""Repository work through the GitHub API: files, branches, checks and draft pull requests."""

from __future__ import annotations

import base64
import datetime
import difflib
import json
import re
import secrets
import time
from urllib.parse import quote

from . import access, net
from .approvals import Approvals
from .careful import HIDDEN
from .connector import Connectors
from .db import Database, new_id
from .errors import AppError, Conflict, NotFound, ServiceError
from .history import log
from .hosts import AzureRepos, GitLab, moment, utc
from .tickets import TICKET

API = "https://api.github.com"
MAX_FILE = 400_000
SENSITIVE = re.compile(r"(^|/)(\.env[^/]*|.*\.(pem|key|pfx|p12)|id_rsa[^/]*|credentials(\.json)?)$", re.I)


def check_any_repo(repo: str) -> str:
    """owner/name, a GitLab group with subgroups, or an Azure project with a space in its name."""
    if (
        not re.fullmatch(r"[\w-][\w. -]{0,99}(/[\w-][\w. -]{0,99}){1,9}", repo or "", re.A)
        or ".." in repo
        or re.search(r"[. ](/|$)", repo)
    ):
        raise AppError("Choose a repository as owner/name.")
    return repo


def check_repo(repo: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}", repo or "") or repo.endswith(("/.", "/..")):
        raise AppError("Choose a repository as owner/name.")
    return repo


def check_path(path: str) -> str:
    parts = (path or "").split("/")
    if (
        not path
        or len(path) > 400
        or "\\" in path
        or any(p in ("", ".", "..", ".git") for p in parts)
        or any(ord(c) < 32 for c in path)
    ):
        raise AppError("That file path is not valid.")
    if SENSITIVE.search(path):
        raise AppError("Files that usually hold passwords or keys cannot be opened here.")
    return path


def check_branch(name: str) -> str:
    if (
        not re.fullmatch(r"[A-Za-z0-9._/-]{1,200}", name or "")
        or ".." in name
        or "//" in name
        or name.startswith(("/", "-", "."))
        or name.endswith(("/", ".", ".lock"))
    ):
        raise AppError("Branch names can use letters, numbers, dots, dashes and slashes.")
    return name


class GitHub:
    def __init__(self, db: Database, connectors: Connectors, approvals: Approvals, applications, tickets):
        self.db, self.connectors = db, connectors
        self.applications, self.tickets = applications, tickets
        self.approvals = approvals
        self.guards = lambda repo, workflow: ""  # set by the app: the environment that a pipeline belongs to
        approvals.handlers["pull_request"] = self._publish
        approvals.handlers["workflow"] = self._dispatch

    def _call(self, connection_id: str, path: str, data=None, method: str | None = None):
        row = self.connectors.get(connection_id)
        if row["connector"] != "github":
            raise AppError("Choose a GitHub, GitLab or Azure DevOps connection.")
        return net.request_json(
            API + path,
            data=data,
            method=method or ("GET" if data is None else "POST"),
            headers=self._headers(self.connectors.token(row)),
        )

    def _host(self, connection_id: str, repo: str):
        """GitLab or Azure Repos, or None for GitHub. Every request about a repository comes past here, so its limits are checked here."""
        row = self.connectors.get(connection_id)
        self.connectors.within(row, repo)
        if row["connector"] == "gitlab":
            check_any_repo(repo)
            return GitLab(row["config"].get("url") or "https://gitlab.com", self.connectors.token(row))
        if row["connector"] == "azure-devops":
            check_any_repo(repo)
            return AzureRepos(row["config"]["organization"], self.connectors.token(row))
        check_repo(repo)
        return None

    @staticmethod
    def _headers(token: str) -> dict:
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def branches(self, connection: str, repo: str) -> dict:
        if host := self._host(connection, repo):
            return host.branches(repo)
        repo = check_repo(repo)
        info = self._call(connection, f"/repos/{repo}")
        names = [b["name"] for b in self._call(connection, f"/repos/{repo}/branches?per_page=100")]
        return {
            "default": info["default_branch"],
            "branches": names,
            "can_write": bool(info.get("permissions", {}).get("push")),
        }

    def commit(self, connection: str, repo: str, branch: str) -> dict:
        if host := self._host(connection, repo):
            return host.commit(repo, check_branch(branch))
        found = self._call(connection, f"/repos/{check_repo(repo)}/commits/{quote(check_branch(branch), safe='')}")
        return {"sha": found["sha"], "tree": found["commit"]["tree"]["sha"]}

    def tree(self, connection: str, repo: str, branch: str) -> dict:
        commit = self.commit(connection, repo, branch)
        if host := self._host(connection, repo):
            found = host.tree(repo, commit["sha"])
            return {
                "commit": commit["sha"],
                "files": found["files"][:20000],
                "incomplete": found["incomplete"] or len(found["files"]) > 20000,
            }
        reply = self._call(connection, f"/repos/{repo}/git/trees/{commit['tree']}?recursive=1")
        files = [
            {"path": t["path"], "size": t.get("size", 0)}
            for t in reply.get("tree", [])
            if t["type"] == "blob" and t["mode"] != "120000"
        ]
        return {
            "commit": commit["sha"],
            "files": files[:20000],
            "incomplete": bool(reply.get("truncated")) or len(files) > 20000,
        }

    def _content(self, connection: str, repo: str, path: str, ref: str) -> str | None:
        if host := self._host(connection, repo):
            return host.content(repo, path, ref, MAX_FILE)
        try:
            found = self._call(connection, f"/repos/{repo}/contents/{quote(path)}?ref={quote(ref, safe='')}")
        except ServiceError as exc:
            if exc.upstream_status == 404:
                return None
            raise
        if (
            not isinstance(found, dict)
            or found.get("type") != "file"
            or found.get("size", 0) > MAX_FILE
            or found.get("encoding") != "base64"
        ):
            raise AppError(f"Only text files up to {MAX_FILE // 1000} KB can be opened.")
        try:
            text = base64.b64decode(found["content"]).decode("utf-8")
        except UnicodeDecodeError:
            raise AppError("This is not a text file.") from None
        if "\x00" in text:
            raise AppError("This is not a text file.")
        return text

    # -- drafts ---------------------------------------------------------------
    def drafts(self, connection: str, repo: str, branch: str) -> list[dict]:
        return self.db.rows(
            "SELECT path,updated,original IS NULL AS is_new,content=original AS same FROM drafts "
            "WHERE person_id=? AND connection_id=? AND repo=? AND branch=? ORDER BY path",
            access.current().id,
            connection,
            repo,
            branch,
        )

    def open_file(self, connection: str, repo: str, branch: str, path: str) -> dict:
        repo, branch, path = check_any_repo(repo), check_branch(branch), check_path(path)
        draft = self.db.one(
            "SELECT * FROM drafts WHERE person_id=? AND connection_id=? AND repo=? AND branch=? AND path=?",
            access.current().id,
            connection,
            repo,
            branch,
            path,
        )
        if draft:
            return {
                "path": path,
                "content": draft["content"],
                "original": draft["original"],
                "commit": draft["base_commit"],
                "draft": True,
            }
        commit = self.commit(connection, repo, branch)["sha"]
        content = self._content(connection, repo, path, commit)
        return {"path": path, "content": content or "", "original": content, "commit": commit, "draft": False}

    def save_draft(
        self, connection: str, repo: str, branch: str, path: str, content: str, original: str | None, commit: str
    ) -> None:
        repo, branch, path = check_any_repo(repo), check_branch(branch), check_path(path)
        if len(content.encode()) > MAX_FILE:
            raise AppError(f"Files can be up to {MAX_FILE // 1000} KB.")
        if not re.fullmatch(r"[0-9a-f]{40}", commit or ""):
            raise AppError("Open the file from the repository first.")
        team = self.connectors.get(connection)["team_id"]
        with self.db.write() as db:
            log(
                db, "draft.discarded" if content == original else "draft.saved", f"{path} in {repo} {branch}", team=team
            )
            if content == original:
                db.execute(
                    "DELETE FROM drafts WHERE person_id=? AND connection_id=? AND repo=? AND branch=? AND path=?",
                    (access.current().id, connection, repo, branch, path),
                )
                return
            db.execute(
                """INSERT INTO drafts(id,person_id,connection_id,repo,branch,path,base_commit,original,content,updated) VALUES(?,?,?,?,?,?,?,?,?,?)
                          ON CONFLICT(person_id,connection_id,repo,branch,path)
                          DO UPDATE SET content=excluded.content, updated=excluded.updated""",
                (new_id(), access.current().id, connection, repo, branch, path, commit, original, content, time.time()),
            )

    def discard(self, connection: str, repo: str, branch: str, path: str) -> None:
        team = self.connectors.get(connection)["team_id"]
        with self.db.write() as db:
            log(db, "draft.discarded", f"{path} in {repo} {branch}", team=team)
            db.execute(
                "DELETE FROM drafts WHERE person_id=? AND connection_id=? AND repo=? AND branch=? AND path=?",
                (access.current().id, connection, repo, branch, path),
            )

    def review(self, connection: str, repo: str, branch: str) -> list[dict]:
        rows = self.db.rows(
            "SELECT * FROM drafts WHERE person_id=? AND connection_id=? AND repo=? AND branch=? ORDER BY path",
            access.current().id,
            connection,
            repo,
            branch,
        )
        return [
            {"path": r["path"], "new": r["original"] is None, "lines": diff(r["original"] or "", r["content"])}
            for r in rows
        ]

    # -- publishing -----------------------------------------------------------
    def prepare(self, connection: str, repo: str, branch: str, title: str, body: str) -> dict:
        repo, branch = check_any_repo(repo), check_branch(branch)
        self.connectors.writes(self.connectors.get(connection))
        title = " ".join((title or "").split())[:200]
        if not title:
            raise AppError("Enter a title for the pull request.")
        rows = self.db.rows(
            "SELECT * FROM drafts WHERE person_id=? AND connection_id=? AND repo=? AND branch=? ORDER BY path",
            access.current().id,
            connection,
            repo,
            branch,
        )
        if not rows:
            raise AppError("There are no changes to publish. Edit a file first.")
        head = self.commit(connection, repo, branch)["sha"]
        files = []
        for row in rows:
            check_path(row["path"])
            if row["base_commit"] != head and self._content(connection, repo, row["path"], head) != row["original"]:
                raise Conflict(
                    f"{row['path']} changed on {branch} after you opened it. Copy your edit, discard the draft and open it again."
                )
            files.append({"path": row["path"], "content": row["content"]})
        host = self._host(connection, repo)
        workflows = [
            f["path"]
            for f in files
            if (re.search(host.checks_path, f["path"]) if host else f["path"].startswith(".github/workflows/"))
        ]
        new_branch = (
            f"astraforge/{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:40] or 'change'}-{secrets.token_hex(3)}"
        )
        ticket = self.approvals.ask(
            "pull_request",
            f"Create a draft pull request in {repo}",
            {
                "connection": connection,
                "repo": repo,
                "base": branch,
                "head": head,
                "branch": new_branch,
                "title": title,
                "body": body[:20000],
                "files": files,
            },
            self.connectors.get(connection)["team_id"],
        )
        return {
            **ticket,
            "branch": new_branch,
            "base": branch,
            "title": title,
            "files": [f["path"] for f in files],
            "workflows": workflows,
            "application": self.applications.resolve(self.connectors.get(connection)["team_id"], repo),
        }

    def _publish(self, p: dict) -> dict:
        connection, repo = p["connection"], p["repo"]
        self.connectors.writes(self.connectors.get(connection))
        current = self.commit(connection, repo, p["base"])
        if current["sha"] != p["head"]:
            raise Conflict(f"{p['base']} moved while you were reviewing. Review the change again.")
        host = self._host(connection, repo)
        made = host.publish(repo, p) if host else self._publish_here(connection, repo, p, current)
        team = self.connectors.get(connection)["team_id"]
        owner = self.applications.resolve(team, repo)
        with self.db.write() as db:
            db.execute(
                "INSERT INTO pull_requests VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    new_id(),
                    team,
                    owner and owner["id"],
                    access.current().id,
                    repo,
                    made["number"],
                    p["title"][:300],
                    p["branch"],
                    p["base"],
                    made["url"],
                    time.time(),
                ),
            )
            for f in p["files"]:
                db.execute(
                    "DELETE FROM drafts WHERE person_id=? AND connection_id=? AND repo=? AND branch=? AND path=? AND content=?",
                    (access.current().id, connection, repo, p["base"], f["path"], f["content"]),
                )
        self.tickets.record(
            team,
            f"{p['title']} {p['branch']} {p['body'][:3000]}",
            "pull",
            made["url"],
            f"{repo} #{made['number']}",
            "open",
        )
        return {"message": f"{made['what']} #{made['number']} created", "url": made["url"], "branch": p["branch"]}

    def _publish_here(self, connection: str, repo: str, p: dict, current: dict) -> dict:
        entries = [{"path": f["path"], "mode": "100644", "type": "blob", "content": f["content"]} for f in p["files"]]
        tree = self._call(connection, f"/repos/{repo}/git/trees", {"base_tree": current["tree"], "tree": entries})
        commit = self._call(
            connection,
            f"/repos/{repo}/git/commits",
            {"message": p["title"], "tree": tree["sha"], "parents": [current["sha"]]},
        )
        self._call(connection, f"/repos/{repo}/git/refs", {"ref": f"refs/heads/{p['branch']}", "sha": commit["sha"]})
        try:
            pull = self._call(
                connection,
                f"/repos/{repo}/pulls",
                {"title": p["title"], "body": p["body"], "head": p["branch"], "base": p["base"], "draft": True},
            )
        except ServiceError:
            raise ServiceError(
                f"The branch {p['branch']} was created, but the pull request was not. Open it on GitHub."
            ) from None
        return {"number": pull["number"], "url": pull["html_url"], "what": "Draft pull request"}

    # -- work that was done elsewhere -------------------------------------------------
    def branch_url(self, connection: str, repo: str, branch: str) -> str:
        host = self._host(connection, repo)
        return host.branch_url(repo, branch) if host else f"https://github.com/{repo}/tree/{quote(branch)}"

    def pulls(self, connection: str, repo: str, since: float) -> list[dict]:
        """Pull requests that changed since then, newest first: number, title, branch, text, url, state, at."""
        if host := self._host(connection, repo):
            return host.pulls(repo, since)
        found = []
        for page in range(1, 11):
            rows = self._call(
                connection, f"/repos/{repo}/pulls?state=all&sort=updated&direction=desc&per_page=100&page={page}"
            )
            for p in rows:
                if moment(p["updated_at"]) < since:
                    return found
                found.append(
                    {
                        "number": p["number"],
                        "title": p["title"],
                        "branch": p["head"]["ref"],
                        "text": f"{p['title']} {(p.get('body') or '')[:3000]}",
                        "url": p["html_url"],
                        "at": moment(p["updated_at"]),
                        "state": "merged"
                        if p.get("merged_at")
                        else "closed"
                        if p["state"] == "closed"
                        else "draft"
                        if p.get("draft")
                        else "open",
                    }
                )
            if len(rows) < 100:
                break
        return found

    def pull_commits(self, connection: str, repo: str, number: int) -> list[str]:
        if host := self._host(connection, repo):
            return host.pull_commits(repo, number)
        return [
            c["commit"]["message"][:500]
            for c in self._call(connection, f"/repos/{repo}/pulls/{number}/commits?per_page=100")
        ]

    def commits_since(self, connection: str, repo: str, branch: str, since: float) -> list[dict]:
        if host := self._host(connection, repo):
            return host.commits_since(repo, branch, since)
        found, when = [], quote(utc(since))
        for page in range(1, 11):
            rows = self._call(
                connection, f"/repos/{repo}/commits?sha={quote(branch, safe='')}&since={when}&per_page=100&page={page}"
            )
            found += [
                {
                    "sha": c["sha"],
                    "text": c["commit"]["message"] or c["sha"],
                    "url": c["html_url"],
                    "at": moment(c["commit"]["committer"]["date"]),
                }
                for c in rows
            ]
            if len(rows) < 100:
                break
        return found

    # -- checks, runs, code -------------------------------------------------------
    def checks(self, connection: str, repo: str, branch: str) -> list[dict]:
        sha = self.commit(connection, repo, branch)["sha"]
        if host := self._host(connection, repo):
            return host.checks(repo, sha)
        # Fine-grained tokens cannot read the Checks API, so results come from Actions and commit statuses.
        found, problems = [], []
        try:
            runs = self._call(connection, f"/repos/{repo}/actions/runs?head_sha={sha}&per_page=20").get(
                "workflow_runs", []
            )
            for run in runs[:10]:
                for job in self._call(connection, f"/repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100").get(
                    "jobs", []
                ):
                    failed = next((s["name"] for s in job.get("steps") or [] if s.get("conclusion") == "failure"), "")
                    found.append(
                        {
                            "name": f"{run.get('name') or 'Workflow'}: {job['name']}",
                            "result": job.get("conclusion") or job["status"],
                            "url": job.get("html_url") or run["html_url"],
                            "detail": f"Failed at: {failed}" if failed else "",
                        }
                    )
        except AppError as error:
            problems.append(error)
        try:
            for status in self._call(connection, f"/repos/{repo}/commits/{sha}/status?per_page=100").get(
                "statuses", []
            ):
                found.append(
                    {
                        "name": status["context"],
                        "result": {"error": "failure"}.get(status["state"], status["state"]),
                        "url": status.get("target_url") or f"https://github.com/{repo}/commit/{sha}",
                        "detail": status.get("description") or "",
                    }
                )
        except AppError as error:
            problems.append(error)
        if len(problems) == 2:
            raise problems[0]
        if problems:
            found.append(
                {
                    "name": "Some results are missing",
                    "result": "neutral",
                    "url": "https://github.com/settings/personal-access-tokens",
                    "detail": "The GitHub key needs read access to Actions and Commit statuses.",
                }
            )
        return found

    def runs(self, connection: str, repo: str) -> list[dict]:
        host, team, found = self._host(connection, repo), self.connectors.get(connection)["team_id"], []
        for run in host.runs(repo) if host else self._runs_here(connection, repo):
            text, changed = run.pop("text"), run.pop("changed")
            if TICKET.search(text.upper()):
                at = datetime.datetime.fromisoformat(
                    re.sub(r"\.\d+", "", changed or run["time"]).replace("Z", "+00:00")
                ).timestamp()
                self.tickets.record(
                    team, text, "run", run["url"], f"{run['name']} on {run['branch']}", run["result"], at
                )
            found.append(run)
        return found

    def _runs_here(self, connection: str, repo: str) -> list[dict]:
        return [
            {
                "name": r.get("name") or "",
                "branch": r.get("head_branch") or "",
                "result": r.get("conclusion") or r["status"],
                "url": r["html_url"],
                "time": r["created_at"],
                "changed": r.get("updated_at"),
                "text": f"{r.get('head_branch') or ''} {r.get('display_title') or ''} {(r.get('head_commit') or {}).get('message') or ''}",
            }
            for r in self._call(connection, f"/repos/{repo}/actions/runs?per_page=30").get("workflow_runs", [])
        ]

    def workflows(self, connection: str, repo: str) -> list[dict]:
        if host := self._host(connection, repo):
            return host.workflows(repo)
        reply = self._call(connection, f"/repos/{check_repo(repo)}/actions/workflows?per_page=100")
        return [
            {"id": w["id"], "name": w["name"], "path": w["path"]}
            for w in reply.get("workflows", [])
            if w["state"] == "active"
        ]

    def prepare_run(self, connection: str, repo: str, workflow: int, branch: str) -> dict:
        repo, branch = check_any_repo(repo), check_branch(branch)
        self.connectors.writes(self.connectors.get(connection))
        if place := self.guards(repo, workflow):
            raise Conflict(
                f"This pipeline releases to {place}. Ask for a release there, and start it from the release."
            )
        found = next((w for w in self.workflows(connection, repo) if w["id"] == workflow), None)
        if not found:
            raise NotFound("That workflow is not available.")
        ticket = self.approvals.ask(
            "workflow",
            f"Run {found['name']} on {branch} in {repo}",
            {"connection": connection, "repo": repo, "workflow": workflow, "branch": branch},
            self.connectors.get(connection)["team_id"],
        )
        return {
            **ticket,
            "details": [{"label": "Workflow", "value": found["path"]}, {"label": "Branch", "value": branch}],
        }

    def _dispatch(self, p: dict) -> dict:
        self.connectors.writes(self.connectors.get(p["connection"]))
        if host := self._host(p["connection"], p["repo"]):
            return {"message": "Run requested", "url": host.dispatch(p["repo"], p["workflow"], p["branch"])}
        self._call(
            p["connection"], f"/repos/{p['repo']}/actions/workflows/{p['workflow']}/dispatches", {"ref": p["branch"]}
        )
        return {"message": "Run requested", "url": f"https://github.com/{p['repo']}/actions"}

    def archive(self, connection: str, repo: str, sha: str) -> bytes:
        if host := self._host(connection, repo):
            return host.archive(repo, sha)
        row = self.connectors.get(connection)
        token = self.connectors.token(row)
        with net.open_url(
            f"{API}/repos/{check_repo(repo)}/zipball/{sha}",
            headers=self._headers(token),
            timeout=120,
            redirect_hosts=("codeload.github.com",),
        ) as reply:
            if reply.status != 200:
                raise ServiceError(net.explain(reply.status, "GitHub"), reply.status)
            return net.read_limited(reply, 100 * 1024 * 1024)


def diff(before: str, after: str) -> list[dict]:
    """Unified diff as rows: kind is ' ', '+', '-' or '@' for a gap."""
    rows, old, new = [], 0, 0
    for line in list(difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=3))[2:]:
        if line.startswith("@@"):
            old, new = (int(n) for n in re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", line).groups())
            rows.append({"kind": "@", "number": "", "text": ""})
        elif line.startswith("-"):
            rows.append({"kind": "-", "number": old, "text": line[1:]})
            old += 1
        else:
            rows.append({"kind": line[0], "number": new, "text": line[1:]})
            new += 1
            if line[0] == " ":
                old += 1
    return rows


def apply_edits(content: str, reply: str) -> str:
    """Applies exact find-and-replace edits proposed by a model. Any doubt is an error."""
    match = re.search(r"\[.*\]", reply, re.S)
    try:
        edits = json.loads(match[0]) if match else None
    except ValueError:
        edits = None
    if not isinstance(edits, list) or not edits or len(edits) > 50:
        raise ServiceError("The model did not return a usable change. Try again or describe it differently.")
    for edit in edits:
        if (
            not isinstance(edit, dict)
            or not isinstance(edit.get("find"), str)
            or not isinstance(edit.get("replace"), str)
        ):
            raise ServiceError("The model did not return a usable change. Try again.")
        if any(mark not in content for mark in HIDDEN.findall(edit["replace"])):
            raise ServiceError(
                "A value was hidden from the model, and its change would remove it. Change that line yourself."
            )
        if not edit["find"]:
            if content:
                raise ServiceError("The model did not say where the change goes. Try again.")
            content = edit["replace"]
            continue
        if content.count(edit["find"]) != 1:
            raise ServiceError("The proposed change does not match the file exactly, so it was not used. Try again.")
        content = content.replace(edit["find"], edit["replace"])
    return content
