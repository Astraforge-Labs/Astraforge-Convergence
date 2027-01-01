# SPDX-License-Identifier: AGPL-3.0-only
"""Astra Cops: scans, findings and before/after branch comparison."""

from __future__ import annotations

import hashlib
import io
import json
import re
import time
import zipfile
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import quote

from . import access, net
from .db import Database, new_id
from .errors import AppError
from .history import log
from .rules import CRITICAL, HIGH, IGNORE, LOW, MEDIUM, RULES, RULES_VERSION

MAX_FILES, MAX_FILE, MAX_LOCK, MAX_TOTAL = 20000, 1_000_000, 20_000_000, 300_000_000
SKIP_FOLDERS = {"node_modules", ".git", "dist", "build", "vendor", ".venv", "venv", "__pycache__", "bin", "obj"}
LEVELS = {"low": LOW, "medium": MEDIUM, "moderate": MEDIUM, "high": HIGH, "critical": CRITICAL}
OSV = "https://api.osv.dev/v1"


# -- finding problems ---------------------------------------------------------
COMMENT = re.compile(r"\s*(?:#|//|/\*|--|<!--|;)\s*astraforge-ignore:.*$")


def scan_text(path: str, text: str) -> list[dict]:
    found, counts = [], {}
    lines = text.splitlines()
    rules = [r for r in RULES if re.search(r.files, path)]
    for index, line in enumerate(lines):
        if len(line) > 5000:
            continue
        for rule in rules:
            if not rule.pattern.search(line) or rule.unless and rule.unless.search(line):
                continue
            context = " ".join(line.split())
            if rule.type == "Secret":  # nothing derived from the secret is stored
                context = " ".join(rule.pattern.sub("(hidden)", line).split())
            same = COMMENT.sub(
                "", context
            )  # a line with an ignore comment is still the same finding, and not a fixed one
            count = counts[(rule.id, same)] = counts.get((rule.id, same), 0) + 1
            notes = [IGNORE.search(line), IGNORE.search(lines[index - 1]) if index else None]
            found.append(
                _finding(
                    rule.id,
                    rule.type,
                    rule.severity,
                    rule.title,
                    rule.advice,
                    path,
                    index + 1,
                    context[:300],
                    f"{same}#{count}",
                    any(n and n[1] == rule.id for n in notes),
                )
            )
    return found


def _finding(rule, type, severity, title, advice, path, line, context, identity, suppressed=False) -> dict:
    mark = hashlib.sha256(f"{rule}\0{identity}".encode()).hexdigest()[:32]
    return {
        "rule": rule,
        "type": type,
        "severity": severity,
        "title": title,
        "advice": advice,
        "path": path,
        "line": line,
        "context": context,
        "fingerprint": mark,
        "suppressed": suppressed,
    }


def dependencies(path: str, text: str) -> list[tuple[str, str, str, int]]:
    name = path.rsplit("/", 1)[-1]
    if re.fullmatch(r"requirements[\w.-]*\.txt", name):
        found = []
        for number, line in enumerate(text.splitlines(), 1):
            match = re.match(r"\s*([A-Za-z0-9][\w.-]*)(?:\[[^\]]*\])?\s*==\s*([\w.!+-]+)", line)
            if match:
                found.append(("PyPI", re.sub(r"[-_.]+", "-", match[1]).lower(), match[2], number))
        return found
    if name == "package-lock.json":
        packages = json.loads(text).get("packages", {})
        return sorted(
            {
                ("npm", (v.get("name") or k.rsplit("node_modules/", 1)[-1]), v["version"], 1)
                for k, v in packages.items()
                if k and "version" in v and not v.get("link")
            }
        )
    return []


def _severity(record: dict) -> int:
    return LEVELS.get(str((record.get("database_specific") or {}).get("severity", "")).lower(), MEDIUM)


def check_dependencies(items: list[tuple[str, tuple[str, str, str, int]]]) -> list[dict]:
    """Sends package names and versions, and nothing else, to osv.dev."""
    found, records = [], {}
    for start in range(0, len(items), 500):
        part = items[start : start + 500]
        reply = net.request_json(
            f"{OSV}/querybatch",
            data={"queries": [{"package": {"ecosystem": e, "name": n}, "version": v} for _, (e, n, v, _) in part]},
            timeout=60,
        )
        results = reply.get("results", [])
        if len(results) != len(part) or any(r.get("next_page_token") for r in results if r):
            raise AppError("The dependency service returned an incomplete answer.")
        for (path, (ecosystem, name, version, line)), result in zip(part, results):
            for vuln in (result or {}).get("vulns", []):
                records.setdefault(vuln["id"], []).append((path, ecosystem, name, version, line))
    if len(records) > 300:
        raise AppError("There are too many vulnerable dependencies to check at once.")
    for vuln, places in records.items():
        detail = net.request_json(f"{OSV}/vulns/{vuln}", timeout=30)
        if detail.get("withdrawn"):
            continue
        for path, ecosystem, name, version, line in places:
            fixed = sorted(
                {
                    e["fixed"]
                    for a in detail.get("affected", [])
                    if a.get("package", {}).get("name", "").lower() == name
                    for r in a.get("ranges", [])
                    if r.get("type") != "GIT"
                    for e in r.get("events", [])
                    if "fixed" in e
                }
            )
            found.append(
                _finding(
                    vuln,
                    "Dependency",
                    _severity(detail),
                    f"{name} {version}: {(detail.get('summary') or vuln)[:160]}",
                    f"Fixed in {', '.join(fixed)}." if fixed else "No fixed version is listed yet.",
                    path,
                    line,
                    f"{name}=={version}",
                    f"{ecosystem}|{name}|{vuln}",
                )
            )
    return found


def scan_files(files: Iterable[tuple[str, bytes]], online: bool) -> dict:
    findings, problems, paths, packages, total = [], [], [], [], 0
    for path, data in files:
        if any(part in SKIP_FOLDERS for part in path.split("/")[:-1]):
            continue
        if data is None:
            problems.append(f"{path} is too large to check.")
            continue
        total += len(data)
        if len(paths) >= MAX_FILES or total > MAX_TOTAL:
            problems.append("The repository is larger than the scan limit.")
            break
        if b"\x00" in data[:4096]:
            continue
        paths.append(path)
        is_lock = path.endswith("package-lock.json")
        if len(data) > (MAX_LOCK if is_lock else MAX_FILE):
            problems.append(f"{path} is too large to check.")
            continue
        text = data.decode("utf-8", errors="replace")
        if not is_lock:
            findings += scan_text(path, text)
        try:
            packages += [(path, item) for item in dependencies(path, text)]
        except (ValueError, KeyError, AttributeError, TypeError):
            problems.append(f"{path} could not be read.")
    if packages and online:
        try:
            findings += check_dependencies(packages)
        except (AppError, KeyError, TypeError) as exc:
            problems.append(f"Dependencies were not checked. {exc if isinstance(exc, AppError) else ''}".strip())
    checks = f"astraforge-rules-{RULES_VERSION}" + ("+osv-" + time.strftime("%Y%m%d", time.gmtime()) if online else "")
    return {"findings": findings, "problems": problems, "paths": paths, "checks": checks}


def zip_files(data: bytes) -> Iterable[tuple[str, bytes | None]]:
    """Reads a GitHub archive in memory. Nothing is unpacked to disk or run."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise AppError("The repository download could not be read.") from None
    total = 0
    for info in archive.infolist():
        link = (info.external_attr >> 16) & 0o170000 == 0o120000
        if info.is_dir() or link:
            continue
        total += info.file_size
        if total > MAX_TOTAL * 2:
            raise AppError("The repository is larger than the scan limit.")
        # A packed file can be thousands of times larger than the download, so its size is checked before it is read.
        yield info.filename.split("/", 1)[-1], None if info.file_size > MAX_LOCK else archive.read(info)


def folder_files(folder: Path) -> Iterable[tuple[str, bytes]]:
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if path.is_symlink() or not path.is_file() or any(p in SKIP_FOLDERS for p in relative.parts[:-1]):
            continue
        yield relative.as_posix(), path.read_bytes()


def read_sarif(text: str) -> dict:
    try:
        runs = json.loads(text)["runs"]
        findings, tools, paths, problems = [], [], set(), []
        for run in runs:
            driver = run["tool"]["driver"]
            tools.append(f"{driver['name']} {driver.get('semanticVersion') or driver.get('version') or ''}".strip())
            rules = {r["id"]: r for r in driver.get("rules", [])}
            if any(i.get("executionSuccessful") is False for i in run.get("invocations", [])):
                problems.append(f"{driver['name']} reported that it did not finish.")
            seen: dict = {}
            for result in run.get("results", []):
                rule_id = result.get("ruleId") or (result.get("rule") or {}).get("id") or "unknown"
                rule = rules.get(rule_id, {})
                place = (result.get("locations") or [{}])[0].get("physicalLocation", {})
                path = place.get("artifactLocation", {}).get("uri", "").removeprefix("file://").lstrip("/") or "unknown"
                region = place.get("region", {})
                score = (rule.get("properties") or {}).get("security-severity")
                level = result.get("level") or rule.get("defaultConfiguration", {}).get("level", "warning")
                severity = {"error": HIGH, "warning": MEDIUM}.get(level, LOW)
                if score:
                    severity = (
                        CRITICAL
                        if float(score) >= 9
                        else HIGH
                        if float(score) >= 7
                        else MEDIUM
                        if float(score) >= 4
                        else LOW
                    )
                message = result.get("message", {}).get("text", rule_id)
                partial = result.get("partialFingerprints") or {}
                identity = (
                    json.dumps(partial, sort_keys=True)
                    if partial
                    else " ".join((region.get("snippet", {}).get("text") or message).split())
                )
                seen[(rule_id, path, identity)] = count = seen.get((rule_id, path, identity), 0) + 1
                paths.add(path)
                findings.append(
                    _finding(
                        f"{driver['name']}:{rule_id}",
                        "Imported",
                        severity,
                        (rule.get("shortDescription", {}).get("text") or message)[:200],
                        message[:500],
                        path[:400],
                        int(region.get("startLine", 0)),
                        "",
                        f"{identity}#{count}",
                        bool(result.get("suppressions")),
                    )
                )
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        raise AppError("This is not a SARIF 2.1.0 file.") from None
    return {
        "findings": findings,
        "problems": problems,
        "paths": sorted(paths),
        "checks": "sarif:" + ", ".join(sorted(tools)),
    }


# -- comparing ------------------------------------------------------------------
def tools_of(checks: str) -> dict[str, str]:
    """{scanner: version} of a scan."""
    if not checks.startswith("sarif:"):
        return {"AstraForge": checks}
    found = {}
    for part in filter(None, checks.removeprefix("sarif:").split(", ")):
        name, _, version = part.rpartition(" ")
        versioned = bool(name) and version[:1].isdigit()
        found[name if versioned else part] = version if versioned else ""
    return found


def compare(before: dict, after: dict) -> dict:
    """Classifies every finding. Anything uncertain is never called fixed."""
    old_tools, new_tools = tools_of(before["checks"]), tools_of(after["checks"])
    if set(old_tools) != set(new_tools):
        return {
            "complete": False,
            "reasons": ["The two scans used different checks. Scan both branches again."],
            "items": [],
            "totals": {},
        }
    reasons = [f"Before: {p}" for p in before["problems"]] + [f"After: {p}" for p in after["problems"]]
    reasons += [
        f"{n} changed from version {v or 'unknown'} to {new_tools[n] or 'unknown'}, so a missing finding may only be a changed check."
        for n, v in old_tools.items()
        if new_tools[n] != v
    ]
    imported = before["checks"].startswith("sarif:")
    after_paths = set(after["paths"])
    left = list(after["findings"])
    items = []

    def take(test):
        for position, candidate in enumerate(left):
            if test(candidate):
                return left.pop(position)
        return None

    pending = []
    for old in before["findings"]:
        match = take(lambda n: n["fingerprint"] == old["fingerprint"] and n["path"] == old["path"])
        (items.append(_pair(old, match)) if match else pending.append(old))
    for old in pending:
        gone = old["path"] not in after_paths
        # same code in a new place, after the old file disappeared: the file was moved
        moved = take(lambda n: n["fingerprint"] == old["fingerprint"] and gone)
        if moved:
            items.append(_pair(old, moved))
        elif old["suppressed"]:
            continue
        elif gone and imported:
            items.append({"result": "fixed" if not reasons else "unknown", "before": old, "after": None})
        elif gone:
            items.append({"result": "removed", "before": old, "after": None})
        else:
            items.append({"result": "unknown" if reasons else "fixed", "before": old, "after": None})
    items += [{"result": "new", "before": None, "after": n} for n in left if not n["suppressed"]]
    items = [i for i in items if i]
    order = {"fixed": 0, "removed": 1, "suppressed": 2, "unknown": 3, "open": 4, "new": 5}
    items.sort(key=lambda i: (order[i["result"]], -(i["before"] or i["after"])["severity"]))
    totals = {k: sum(1 for i in items if i["result"] == k) for k in order}
    return {"complete": not reasons, "reasons": reasons, "items": items, "totals": totals}


def _pair(old: dict, new: dict) -> dict | None:
    if old["suppressed"] and new["suppressed"]:
        return None
    if new["suppressed"]:
        return {"result": "suppressed", "before": old, "after": new}
    return {
        "result": "new" if old["suppressed"] else "open",
        "before": None if old["suppressed"] else old,
        "after": new,
    }


# -- stored scans -------------------------------------------------------------------
class Cops:
    def __init__(self, db: Database, github, applications, issues):
        self.db, self.github, self.applications, self.issues = db, github, applications, issues

    def _store(self, repo: str, branch: str, commit: str, result: dict, team: str, scan: str | None = None) -> str:
        scan, owner = scan or new_id(), self.applications.resolve(team, repo)
        with self.db.write() as db:
            if db.execute("SELECT 1 FROM scans WHERE id=?", (scan,)).fetchone():
                return scan  # a repeated job
            before: dict[str, str] = {}
            for row in db.execute(
                "SELECT checks FROM scans WHERE team_id=? AND repo=? AND branch=? ORDER BY created DESC LIMIT 10",
                (team, repo, branch),
            ).fetchall():
                before = {**tools_of(row["checks"]), **before}  # the newest version of each scanner wins
            db.execute(
                "INSERT INTO scans(id,repo,branch,commit_id,checks,status,problems,paths,created,team_id,application_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    scan,
                    repo,
                    branch,
                    commit,
                    result["checks"],
                    "incomplete" if result["problems"] else "complete",
                    json.dumps(result["problems"][:50]),
                    json.dumps(result["paths"]),
                    time.time(),
                    team,
                    owner and owner["id"],
                ),
            )
            db.executemany(
                """INSERT INTO findings(scan_id,fingerprint,rule,type,severity,title,advice,path,line,context,suppressed)
                              VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                [
                    (
                        scan,
                        f["fingerprint"],
                        f["rule"],
                        f["type"],
                        f["severity"],
                        f["title"],
                        f["advice"],
                        f["path"],
                        f["line"],
                        f["context"],
                        int(f["suppressed"]),
                    )
                    for f in result["findings"]
                ],
            )
            old = db.execute(
                "SELECT id FROM scans WHERE team_id=? AND repo=? AND branch=? ORDER BY created DESC LIMIT 1000000 OFFSET 10",
                (team, repo, branch),
            ).fetchall()
            db.executemany("DELETE FROM scans WHERE id=?", [(r["id"],) for r in old])
            self.issues.update(db, team, repo, branch, scan, result, owner, before)
            with self.db.everything(db):
                self.issues.notices.closed.cover(db, team, repo, scan)
            log(db, "scan.saved", f"{repo} {branch}", f"{len(result['findings'])} findings", team)
        self.github.tickets.record(
            team,
            branch,
            "scan",
            f"cops/findings/{quote(repo, safe='')}/{quote(branch, safe='')}",
            f"Scan of {branch}",
            f"{len(result['findings'])} findings",
        )
        return scan

    def scan(self, connection: str, repo: str, branch: str, scan: str | None = None) -> str:
        """With `scan` the result gets that id, so that a repeated job stores it once."""
        team = self.github.connectors.get(connection)["team_id"]
        commit = self.github.commit(connection, repo, branch)["sha"]
        return self._store(
            repo, branch, commit, scan_files(zip_files(self.github.archive(connection, repo, commit)), True), team, scan
        )

    def import_sarif(self, repo: str, branch: str, text: str, team: str | None = None, commit: str = "") -> str:
        from .readers import read

        repo, branch = repo.strip()[:200], branch.strip()[:200]
        if not repo or not branch:
            raise AppError("Enter a repository and a branch name for these results.")
        result, team = read(text), access.team_for_new("scan.run", team)
        last = self.db.one(
            "SELECT id,commit_id FROM scans WHERE team_id=? AND repo=? AND branch=? AND checks=? ORDER BY created DESC LIMIT 1",
            team,
            repo,
            branch,
            result["checks"],
        )
        if (
            last and commit in ("", last["commit_id"])
        ):  # the same file again changes nothing. A warning that was only switched off, or another commit, is something new
            kept = sorted(
                (r["fingerprint"], r["path"], bool(r["suppressed"]))
                for r in self.db.rows("SELECT fingerprint,path,suppressed FROM findings WHERE scan_id=?", last["id"])
            )
            if (
                kept == sorted((f["fingerprint"], f["path"], bool(f["suppressed"])) for f in result["findings"])
                and not result["problems"]
            ):
                return last["id"]
        return self._store(repo, branch, commit, result, team)

    def scans(self) -> list[dict]:
        where, teams = access.only("scan.read", "s.team_id")
        rows = self.db.rows(
            f"""SELECT s.id,s.team_id AS team,s.repo,s.branch,s.commit_id,s.checks,s.status,s.created,s.application_id AS application,
            (SELECT count(*) FROM findings f WHERE f.scan_id=s.id AND f.suppressed=0) AS findings
            FROM scans s WHERE {where} ORDER BY s.created DESC""",
            *teams,
        )
        return rows

    def load(self, scan_id: str) -> dict:
        row = self.db.one("SELECT * FROM scans WHERE id=?", scan_id)
        access.reach(row and row["team_id"], "scan.read", ("scan",), "That scan no longer exists. Scan again.")
        findings = self.db.rows("SELECT * FROM findings WHERE scan_id=? ORDER BY severity DESC, path, line", scan_id)
        for f in findings:
            f["suppressed"] = bool(f["suppressed"])
        return {**row, "problems": json.loads(row["problems"]), "paths": json.loads(row["paths"]), "findings": findings}

    def compare(self, before: str, after: str) -> dict:
        old, new = self.load(before), self.load(after)
        if (old["team_id"], old["repo"]) != (new["team_id"], new["repo"]):
            raise AppError("Choose two scans of the same repository.")
        result = compare(old, new)
        head = lambda s: {
            "id": s["id"],
            "branch": s["branch"],
            "commit": s["commit_id"],
            "files": len(s["paths"]),
            "created": s["created"],
        }
        return {
            **result,
            "before": head(old),
            "after": head(new),
            "repo": old["repo"],
            "checks": old["checks"],
            "checks_after": new["checks"],
            "team": old["team_id"],
        }


def scan_folder_command(folder: Path, fail_on: str, online: bool) -> int:
    if not folder.is_dir():
        print(f"{folder} is not a folder.")
        return 2
    result = scan_files(folder_files(folder), online)
    names = {v: k for k, v in LEVELS.items() if k != "moderate"}
    shown = [f for f in result["findings"] if not f["suppressed"]]
    for f in sorted(shown, key=lambda f: -f["severity"]):
        print(f"{names[f['severity']]:<9}{f['path']}:{f['line']}  {f['title']} [{f['rule']}]")
    print(f"{len(shown)} findings in {len(result['paths'])} files checked.")
    for problem in result["problems"]:
        print("Not complete:", problem)
    if any(f["severity"] >= LEVELS[fail_on] for f in shown):
        return 1
    return 2 if result["problems"] else 0
