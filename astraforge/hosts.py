# SPDX-License-Identifier: AGPL-3.0-only
"""GitLab and Azure Repos with the same methods as the GitHub code, so that Workbench, Cops and Deploy work with all three."""

from __future__ import annotations

import base64
import datetime
import re
from urllib.parse import quote, urlencode

from . import net
from .errors import AppError, NotFound, ServiceError

ZERO = "0" * 40
BIG = 100 * 1024 * 1024
RESULT = {
    "success": "success",
    "succeeded": "success",
    "failed": "failure",
    "partiallysucceeded": "failure",
    "canceled": "cancelled",
    "skipped": "skipped",
    "manual": "waiting",
    "waiting_for_resource": "waiting",
}


def moment(text: str | None) -> float:
    """Seconds since 1970 from the forms of ISO 8601 that the services use."""
    if not text:
        return 0.0
    text = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", text.replace("Z", "+00:00"))
    text = re.sub(r"\.(\d+)", lambda m: "." + (m[1] + "000000")[:6], text)
    return datetime.datetime.fromisoformat(text).timestamp()


def utc(at: float) -> str:
    return datetime.datetime.fromtimestamp(at, datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _result(value) -> str:
    return RESULT.get(str(value or "").lower(), str(value or "in_progress").lower())


def _text(data: bytes) -> str:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise AppError("This is not a text file.") from None
    if "\x00" in text:
        raise AppError("This is not a text file.")
    return text


def _missing(call):
    """None instead of an error when the service says that there is no such file."""
    try:
        return call()
    except ServiceError as exc:
        if exc.upstream_status == 404:
            return None
        raise


class Host:
    checks_path = r"^\.gitlab-ci\.yml$"  # files that change what a pipeline does
    label = ""

    def __init__(self, headers: dict, base: str, private: bool = False):
        self.headers, self.base, self.private = headers, base, private

    def call(self, path: str, data=None, method: str | None = None, **query):
        url = self.base + path + (("&" if "?" in path else "?") + urlencode(query, doseq=True) if query else "")
        return net.request_json(
            url,
            data=data,
            method=method or ("GET" if data is None else "POST"),
            headers=self.headers,
            allow_private=self.private,
        )

    def raw(self, where: str, limit: int, accept: str = "*/*", /, **query) -> bytes:
        url = self.base + where + ("?" + urlencode(query) if query else "")
        with net.open_url(
            url, headers={**self.headers, "Accept": accept}, timeout=120, allow_private=self.private
        ) as reply:
            if reply.status != 200:
                raise ServiceError(net.explain(reply.status, self.label), reply.status)
            return net.read_limited(reply, limit)


class GitLab(Host):
    label = "GitLab"

    def __init__(self, url: str, token: str):
        super().__init__({"PRIVATE-TOKEN": token}, url.rstrip("/") + "/api/v4", True)

    @staticmethod
    def _p(repo: str) -> str:
        return f"/projects/{quote(repo, safe='')}"

    def _pages(self, path: str, limit: int, **query):
        found = []
        for page in range(1, limit + 1):
            part = self.call(path, per_page=100, page=page, **query)
            found += part
            if len(part) < 100:
                return found, False
        return found, True

    def branches(self, repo: str) -> dict:
        info, names = self.call(self._p(repo)), self._pages(self._p(repo) + "/repository/branches", 10)[0]
        rights = info.get("permissions") or {}
        level = max((rights.get(k) or {}).get("access_level") or 0 for k in ("project_access", "group_access"))
        return {"default": info["default_branch"], "branches": [b["name"] for b in names], "can_write": level >= 30}

    def commit(self, repo: str, ref: str) -> dict:
        return {"sha": self.call(f"{self._p(repo)}/repository/commits/{quote(ref, safe='')}")["id"], "tree": ""}

    def tree(self, repo: str, sha: str) -> dict:
        found, more = self._pages(self._p(repo) + "/repository/tree", 200, recursive="true", ref=sha)
        return {
            "files": [{"path": t["path"], "size": 0} for t in found if t["type"] == "blob" and t["mode"] != "120000"],
            "incomplete": more,
        }

    def content(self, repo: str, path: str, ref: str, limit: int) -> str | None:
        found = _missing(lambda: self.call(f"{self._p(repo)}/repository/files/{quote(path, safe='')}", ref=ref))
        if found is None:
            return None
        if found.get("size", 0) > limit or found.get("encoding") != "base64":
            raise AppError(f"Only text files up to {limit // 1000} KB can be opened.")
        return _text(base64.b64decode(found["content"]))

    def publish(self, repo: str, p: dict) -> dict:
        actions = [
            {
                "action": "create" if self.content(repo, f["path"], p["head"], 10**9) is None else "update",
                "file_path": f["path"],
                "content": f["content"],
            }
            for f in p["files"]
        ]
        self.call(
            self._p(repo) + "/repository/commits",
            {"branch": p["branch"], "start_sha": p["head"], "commit_message": p["title"], "actions": actions},
        )
        try:
            made = self.call(
                self._p(repo) + "/merge_requests",
                {
                    "source_branch": p["branch"],
                    "target_branch": p["base"],
                    "title": "Draft: " + p["title"],
                    "description": p["body"],
                },
            )
        except ServiceError:
            raise ServiceError(
                f"The branch {p['branch']} was created, but the merge request was not. Open it on GitLab."
            ) from None
        return {"number": made["iid"], "url": made["web_url"], "what": "Draft merge request"}

    def checks(self, repo: str, sha: str) -> list[dict]:
        found = [
            {
                "name": s["name"],
                "result": _result(s["status"]),
                "url": s.get("target_url") or "",
                "detail": s.get("description") or "",
            }
            for s in self.call(f"{self._p(repo)}/repository/commits/{sha}/statuses", per_page=100)
        ]
        for line in self.call(self._p(repo) + "/pipelines", sha=sha, per_page=5):
            for job in self.call(f"{self._p(repo)}/pipelines/{line['id']}/jobs", per_page=100):
                if not any(f["name"] == job["name"] for f in found):
                    found.append(
                        {
                            "name": job["name"],
                            "result": _result(job["status"]),
                            "url": job.get("web_url") or "",
                            "detail": job.get("failure_reason") or "",
                        }
                    )
        return found

    def runs(self, repo: str) -> list[dict]:
        return [
            {
                "name": f"Pipeline {r.get('iid') or r['id']}",
                "branch": r["ref"],
                "result": _result(r["status"]),
                "url": r["web_url"],
                "time": r["created_at"],
                "text": r["ref"],
                "changed": r.get("updated_at"),
            }
            for r in self.call(self._p(repo) + "/pipelines", per_page=30)
        ]

    def workflows(self, repo: str) -> list[dict]:
        here = _missing(
            lambda: self.call(
                f"{self._p(repo)}/repository/files/{quote('.gitlab-ci.yml', safe='')}",
                ref=self.call(self._p(repo))["default_branch"],
            )
        )
        return [{"id": 1, "name": "Pipeline of this project", "path": ".gitlab-ci.yml"}] if here else []

    def dispatch(self, repo: str, workflow: int, branch: str) -> str:
        return self.call(self._p(repo) + "/pipeline", {"ref": branch}).get("web_url", "")

    def archive(self, repo: str, sha: str) -> bytes:
        return self.raw(self._p(repo) + "/repository/archive.zip", BIG, sha=sha)

    def branch_url(self, repo: str, branch: str) -> str:
        return f"{self.base.removesuffix('/api/v4')}/{quote(repo)}/-/tree/{quote(branch)}"

    def pulls(self, repo: str, since: float) -> list[dict]:
        rows = self._pages(
            self._p(repo) + "/merge_requests",
            10,
            state="all",
            order_by="updated_at",
            sort="desc",
            updated_after=utc(since),
        )[0]
        return [
            {
                "number": m["iid"],
                "title": m["title"],
                "branch": m["source_branch"],
                "text": f"{m['title']} {(m.get('description') or '')[:3000]}",
                "url": m["web_url"],
                "at": moment(m["updated_at"]),
                "state": "merged"
                if m["state"] == "merged"
                else "closed"
                if m["state"] == "closed"
                else "draft"
                if m.get("draft")
                else "open",
            }
            for m in rows
        ]

    def pull_commits(self, repo: str, number: int) -> list[str]:
        return [
            c["message"][:500] for c in self.call(f"{self._p(repo)}/merge_requests/{int(number)}/commits", per_page=100)
        ]

    def commits_since(self, repo: str, branch: str, since: float) -> list[dict]:
        rows = self._pages(self._p(repo) + "/repository/commits", 10, ref_name=branch, since=utc(since))[0]
        return [
            {"sha": c["id"], "text": c["message"] or c["id"], "url": c["web_url"], "at": moment(c["committed_date"])}
            for c in rows
        ]


class AzureRepos(Host):
    label, checks_path = "Azure DevOps", r"(^|/)azure-pipelines[^/]*\.ya?ml$"

    def __init__(self, organization: str, token: str):
        super().__init__(
            {"Authorization": "Basic " + base64.b64encode(f":{token}".encode()).decode()},
            f"https://dev.azure.com/{quote(organization)}",
        )

    def call(self, path: str, data=None, method: str | None = None, **query):
        return super().call(path, data, method, **{"api-version": "7.1", **query})

    @staticmethod
    def _split(repo: str) -> tuple[str, str]:
        project, _, name = repo.partition("/")
        if not name or "/" in name:
            raise AppError("Choose a repository as project/name.")
        return project, name

    def _p(self, repo: str) -> str:
        project, name = self._split(repo)
        return f"/{quote(project)}/_apis/git/repositories/{quote(name)}"

    def branches(self, repo: str) -> dict:
        info = self.call(self._p(repo))
        names = [
            r["name"].removeprefix("refs/heads/")
            for r in self.call(self._p(repo) + "/refs", filter="heads/", **{"$top": "1000"})["value"]
        ]
        return {
            "default": (info.get("defaultBranch") or "refs/heads/main").removeprefix("refs/heads/"),
            "branches": names,
            "can_write": not info.get("isDisabled"),
        }

    def commit(self, repo: str, ref: str) -> dict:
        if re.fullmatch(r"[0-9a-f]{40}", ref):
            return {"sha": self.call(f"{self._p(repo)}/commits/{ref}")["commitId"], "tree": ""}
        for kind in ("heads", "tags"):
            for row in self.call(self._p(repo) + "/refs", filter=f"{kind}/{ref}", peelTags="true")["value"]:
                if row["name"] == f"refs/{kind}/{ref}":
                    return {"sha": row.get("peeledObjectId") or row["objectId"], "tree": ""}
        raise NotFound(f"There is no branch or tag called {ref}.")

    @staticmethod
    def _at(sha: str) -> dict:
        return {"versionDescriptor.version": sha, "versionDescriptor.versionType": "commit"}

    def tree(self, repo: str, sha: str) -> dict:
        found = self.call(self._p(repo) + "/items", recursionLevel="Full", **self._at(sha))["value"]
        return {
            "files": [
                {"path": t["path"].lstrip("/"), "size": 0}
                for t in found
                if t.get("gitObjectType") == "blob" and not t.get("isSymLink")
            ],
            "incomplete": False,
        }

    def content(self, repo: str, path: str, ref: str, limit: int) -> str | None:
        data = _missing(
            lambda: self.raw(
                self._p(repo) + "/items",
                limit + 1,
                "application/octet-stream",
                path="/" + path,
                **{"api-version": "7.1"},
                **self._at(ref),
            )
        )
        return None if data is None else _text(data)

    def publish(self, repo: str, p: dict) -> dict:
        changes = [
            {
                "changeType": "add" if self.content(repo, f["path"], p["head"], BIG) is None else "edit",
                "item": {"path": "/" + f["path"]},
                "newContent": {"content": f["content"], "contentType": "rawtext"},
            }
            for f in p["files"]
        ]
        # A new branch starts from the reviewed commit, so the change cannot land on anything else.
        self.call(
            self._p(repo) + "/refs",
            [{"name": "refs/heads/" + p["branch"], "oldObjectId": ZERO, "newObjectId": p["head"]}],
        )
        self.call(
            self._p(repo) + "/pushes",
            {
                "refUpdates": [{"name": "refs/heads/" + p["branch"], "oldObjectId": p["head"]}],
                "commits": [{"comment": p["title"], "changes": changes}],
            },
        )
        try:
            made = self.call(
                self._p(repo) + "/pullrequests",
                {
                    "sourceRefName": "refs/heads/" + p["branch"],
                    "targetRefName": "refs/heads/" + p["base"],
                    "title": p["title"],
                    "description": p["body"][:4000],
                    "isDraft": True,
                },
            )
        except ServiceError:
            raise ServiceError(
                f"The branch {p['branch']} was created, but the pull request was not. Open it in Azure DevOps."
            ) from None
        project, name = self._split(repo)
        return {
            "number": made["pullRequestId"],
            "url": f"{self.base}/{quote(project)}/_git/{quote(name)}/pullrequest/{made['pullRequestId']}",
            "what": "Draft pull request",
        }

    def _builds(self, repo: str, **query) -> list[dict]:
        info = self.call(self._p(repo))
        return self.call(
            f"/{quote(self._split(repo)[0])}/_apis/build/builds",
            repositoryId=info["id"],
            repositoryType="TfsGit",
            **{"$top": "50"},
            **query,
        )["value"]

    def checks(self, repo: str, sha: str) -> list[dict]:
        found = [
            {
                "name": (s.get("context") or {}).get("name") or "Status",
                "result": _result(s.get("state")),
                "url": s.get("targetUrl") or "",
                "detail": s.get("description") or "",
            }
            for s in self.call(f"{self._p(repo)}/commits/{sha}/statuses")["value"]
        ]
        return found + [
            {
                "name": b["definition"]["name"],
                "result": _result(b.get("result") or b["status"]),
                "url": b["_links"]["web"]["href"],
                "detail": "",
            }
            for b in self._builds(repo)
            if b.get("sourceVersion") == sha
        ]

    def runs(self, repo: str) -> list[dict]:
        return [
            {
                "name": b["definition"]["name"],
                "branch": b["sourceBranch"].removeprefix("refs/heads/"),
                "result": _result(b.get("result") or b["status"]),
                "url": b["_links"]["web"]["href"],
                "time": b.get("queueTime") or b.get("startTime"),
                "text": f"{b['sourceBranch']} {(b.get('triggerInfo') or {}).get('ci.message', '')}",
                "changed": b.get("finishTime"),
            }
            for b in self._builds(repo)[:30]
        ]

    def workflows(self, repo: str) -> list[dict]:
        project, info = self._split(repo)[0], self.call(self._p(repo))
        found = self.call(
            f"/{quote(project)}/_apis/build/definitions",
            repositoryId=info["id"],
            repositoryType="TfsGit",
            includeAllProperties="true",
        )["value"]
        return [
            {
                "id": d["id"],
                "name": d["name"],
                "path": (d.get("process") or {}).get("yamlFilename") or d.get("path") or "",
            }
            for d in found
            if d.get("queueStatus", "enabled") == "enabled"
        ]

    def dispatch(self, repo: str, workflow: int, branch: str) -> str:
        made = self.call(
            f"/{quote(self._split(repo)[0])}/_apis/pipelines/{int(workflow)}/runs",
            {"resources": {"repositories": {"self": {"refName": "refs/heads/" + branch}}}},
        )
        return ((made.get("_links") or {}).get("web") or {}).get("href", "")

    def archive(self, repo: str, sha: str) -> bytes:
        return self.raw(
            self._p(repo) + "/items",
            BIG,
            "application/zip",
            scopePath="/",
            **{"api-version": "7.1", "$format": "zip", "recursionLevel": "Full"},
            **self._at(sha),
        )

    def _web(self, repo: str) -> str:
        project, name = self._split(repo)
        return f"{self.base}/{quote(project)}/_git/{quote(name)}"

    def branch_url(self, repo: str, branch: str) -> str:
        return f"{self._web(repo)}?version=GB{quote(branch, safe='')}"

    def pulls(self, repo: str, since: float) -> list[dict]:
        """Azure does not say when an open pull request changed, so all open ones are read, and those that ended since then."""
        rows = []
        for q in (
            {"searchCriteria.status": "active"},
            {
                "searchCriteria.status": "all",
                "searchCriteria.queryTimeRangeType": "closed",
                "searchCriteria.minTime": utc(since),
            },
        ):
            for skip in range(0, 1000, 100):
                part = self.call(self._p(repo) + "/pullrequests", **q, **{"$top": "100", "$skip": str(skip)})["value"]
                rows += part
                if len(part) < 100:
                    break
        return [
            {
                "number": p["pullRequestId"],
                "title": p["title"],
                "branch": p["sourceRefName"].removeprefix("refs/heads/"),
                "text": f"{p['title']} {(p.get('description') or '')[:3000]}",
                "url": f"{self._web(repo)}/pullrequest/{p['pullRequestId']}",
                "at": moment(p.get("closedDate") or p["creationDate"]),
                "state": {"completed": "merged", "abandoned": "closed"}.get(p["status"])
                or ("draft" if p.get("isDraft") else "open"),
            }
            for p in rows
        ]

    def pull_commits(self, repo: str, number: int) -> list[str]:
        return [
            (c.get("comment") or "")[:500]
            for c in self.call(f"{self._p(repo)}/pullRequests/{int(number)}/commits", **{"$top": "100"})["value"]
        ]

    def commits_since(self, repo: str, branch: str, since: float) -> list[dict]:
        found = []
        for skip in range(0, 1000, 100):
            part = self.call(
                self._p(repo) + "/commits",
                **{
                    "searchCriteria.itemVersion.version": branch,
                    "searchCriteria.itemVersion.versionType": "branch",
                    "searchCriteria.fromDate": utc(since),
                    "searchCriteria.$top": "100",
                    "searchCriteria.$skip": str(skip),
                },
            )["value"]
            found += [
                {
                    "sha": c["commitId"],
                    "text": c.get("comment") or c["commitId"],
                    "url": f"{self._web(repo)}/commit/{c['commitId']}",
                    "at": moment(c["committer"]["date"]),
                }
                for c in part
            ]
            if len(part) < 100:
                break
        return found
