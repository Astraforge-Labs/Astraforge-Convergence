# SPDX-License-Identifier: AGPL-3.0-only
"""What is old, and what the public sources say about it. Only names and versions of public packages and products leave this server.

Sources: deps.dev for the versions of libraries, osv.dev for known weaknesses, endoflife.date for the end of support, and the
list of CISA of weaknesses that are used in attacks. Nothing here promises that a version is safe.
"""

from __future__ import annotations

import datetime
import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from ... import net
from ...errors import AppError, ServiceError

DEPS, OSV, ENDS = "https://api.deps.dev/v3", "https://api.osv.dev/v1", "https://endoflife.date/api/v1"
ATTACKS = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
REST = 3  # days that a new version waits, because a stolen package is often found in the first days
MOST = 400
SYSTEM = {"PyPI": "pypi", "npm": "npm", "Go": "go", "NuGet": "nuget", "Maven": "maven"}
PRODUCTS = {
    "ubuntu",
    "debian",
    "rhel",
    "centos-stream",
    "rocky-linux",
    "almalinux",
    "fedora",
    "opensuse",
    "sles",
    "amazon-linux",
    "alpine-linux",
    "oracle-linux",
    "windows",
    "windows-server",
    "postgresql",
    "mysql",
    "mariadb",
    "redis",
    "mongodb",
    "mssqlserver",
    "nginx",
    "apache-http-server",
    "nodejs",
    "python",
    "docker-engine",
}
CVE = re.compile(r"CVE-\d{4}-\d{4,7}")


def libraries(files: dict[str, str]) -> list[dict]:
    """The libraries that someone chose, with an exact version. What those bring along is left to the scan of Astra Cops."""
    out = []
    for path, text in files.items():
        name, folder = path.rsplit("/", 1)[-1], path[: len(path) - len(path.rsplit("/", 1)[-1])]
        found: list[tuple] = []
        try:
            if re.fullmatch(r"requirements[\w.-]*\.txt", name):
                found = [
                    ("PyPI", re.sub(r"[-_.]+", "-", m[1]).lower(), m[2])
                    for m in re.finditer(r"(?m)^\s*([A-Za-z0-9][\w.-]*)(?:\[[^\]\n]*\])?\s*==\s*([\w.!+-]+)", text)
                ]
            elif name == "package.json":
                data, lock = (
                    json.loads(text),
                    json.loads(files.get(folder + "package-lock.json") or "{}").get("packages", {}),
                )
                for part in ("dependencies", "devDependencies"):
                    for library, wanted in (data.get(part) or {}).items():
                        exact = (lock.get("node_modules/" + library) or {}).get("version") or (
                            str(wanted) if re.fullmatch(r"\d[\w.+-]*", str(wanted)) else ""
                        )
                        found += [("npm", library, exact)] if exact else []
            elif name == "go.mod":
                found = [
                    ("Go", m[1], m[2])
                    for m in re.finditer(
                        r"(?m)^\s*(?:require\s+)?([\w.-]+\.[a-z]{2,}/[\w./~-]+)\s+(v\d[\w.+-]*)\s*$", text
                    )
                ]
            elif name.endswith((".csproj", "Directory.Packages.props")):
                found = [
                    ("NuGet", m[1].lower(), m[2])
                    for m in re.finditer(
                        r'<Package(?:Reference|Version)\s+Include="([\w.-]+)"\s+Version="([\d][\w.+-]*)"', text
                    )
                ]
            elif name == "pom.xml":
                found = [
                    ("Maven", f"{m[1]}:{m[2]}", m[3])
                    for m in re.finditer(
                        r"<dependency>\s*<groupId>([\w.-]+)</groupId>\s*<artifactId>([\w.-]+)</artifactId>\s*<version>(\d[\w.+-]*)</version>",
                        text,
                    )
                ]
        except (ValueError, AttributeError, TypeError):
            continue  # a file that nobody can read has no libraries
        out += [{"path": path, "ecosystem": e, "name": n[:200], "version": v[:80]} for e, n, v in dict.fromkeys(found)]
    return out


def parts(version: str) -> tuple:
    """The numbers of a version. Letters after them mean that it is not finished."""
    found = re.match(r"v?(\d+(?:\.\d+)*)", version)
    return tuple(int(n) for n in found[1].split(".")[:5]) + (0,) * (5 - len(found[1].split(".")[:5])) if found else ()


def finished(version: str) -> bool:
    return bool(re.fullmatch(r"v?\d+(\.\d+)*([.-]?(final|ga|release|jre\d*|post\d+))?(\+[\w.]+)?", version, re.I))


def _line(version: str) -> tuple:
    """Versions with the same line should fit each other: the same first number, or the same first two below 1.0."""
    p = parts(version)
    return p[:2] if p and p[0] == 0 else p[:1]


def recommend(now: str, versions: list[dict], today: datetime.date) -> dict:
    """The newest version of the same line, and the newest one of all. Both are finished, not withdrawn and a few days old."""
    ready = []
    for v in versions:
        published = str(v.get("published") or "")[:10]
        if (
            parts(v["version"])
            and finished(v["version"])
            and not v.get("deprecated")
            and (not published or datetime.date.fromisoformat(published) <= today - datetime.timedelta(days=REST))
        ):
            ready.append((parts(v["version"]), v["version"], published))
    ready.sort()
    if not ready or not parts(now):
        return {"better": "", "better_date": "", "newest": "", "newest_date": ""}
    same = [r for r in ready if _line(r[1]) == _line(now) and r[0] > parts(now)]
    last = ready[-1] if ready[-1][0] > parts(now) else None
    return {
        "better": same[-1][1] if same else "",
        "better_date": same[-1][2] if same else "",
        "newest": last[1] if last else "",
        "newest_date": last[2] if last else "",
    }


def versions(ecosystem: str, name: str) -> list[dict]:
    reply = net.request_json(f"{DEPS}/systems/{SYSTEM[ecosystem]}/packages/{quote(name, safe='')}", timeout=30)
    return [
        {
            "version": str(v["versionKey"]["version"]),
            "published": v.get("publishedAt"),
            "deprecated": bool(v.get("isDeprecated")),
        }
        for v in reply.get("versions", [])
        if isinstance(v.get("versionKey"), dict)
    ]


def weaknesses(items: list[dict]) -> dict[tuple, list[dict]]:
    """Known weaknesses of these versions, each with its source, its date and the versions that end it."""
    found: dict[tuple, list[dict]] = {}
    known: dict[str, dict] = {}
    for start in range(0, len(items), 500):
        part = items[start : start + 500]
        reply = net.request_json(
            f"{OSV}/querybatch",
            data={
                "queries": [
                    {
                        "package": {"ecosystem": i["ecosystem"], "name": i["name"]},
                        "version": i["version"].lstrip("v") if i["ecosystem"] == "Go" else i["version"],
                    }
                    for i in part
                ]
            },
            timeout=60,
        )
        results = reply.get("results", [])
        if len(results) != len(part):
            raise ServiceError("osv.dev returned an incomplete answer.")
        for item, result in zip(part, results):
            for v in (result or {}).get("vulns", [])[:30]:
                known.setdefault(v["id"], {})
                found.setdefault((item["ecosystem"], item["name"], item["version"]), []).append({"id": v["id"]})
    if len(known) > 300:
        raise AppError("There are too many known weaknesses to read at once. Scan the repository in Astra Cops first.")
    with ThreadPoolExecutor(6) as pool:
        for key, detail in zip(
            known, pool.map(lambda i: net.request_json(f"{OSV}/vulns/{quote(i, safe='')}", timeout=30), known)
        ):
            known[key] = detail
    out: dict[tuple, list[dict]] = {}
    for key, each in found.items():
        for e in each:
            d = known[e["id"]]
            if d.get("withdrawn"):
                continue
            fixed = sorted(
                {
                    x["fixed"]
                    for a in d.get("affected", [])
                    if str(a.get("package", {}).get("name", "")).lower() == key[1].lower()
                    for r in a.get("ranges", [])
                    if r.get("type") != "GIT"
                    for x in r.get("events", [])
                    if "fixed" in x
                }
            )
            out.setdefault(key, []).append(
                {
                    "id": e["id"],
                    "cves": sorted(set(CVE.findall(" ".join([e["id"], *map(str, d.get("aliases", []))])))),
                    "text": str(d.get("summary") or e["id"])[:200],
                    "date": str(d.get("modified") or d.get("published") or "")[:10],
                    "fixed": fixed[:8],
                }
            )
    return out


def look(items: list[dict], today: datetime.date) -> tuple[list[dict], str]:
    """Fills in what is better for each library. What a source did not answer stays unknown, and the note says so."""
    unique = list({(i["ecosystem"], i["name"]): None for i in items})[:MOST]

    def ask(key):
        try:
            return versions(*key)
        except AppError as exc:
            return exc if getattr(exc, "upstream_status", 0) != 404 else []

    with ThreadPoolExecutor(6) as pool:
        found = dict(zip(unique, pool.map(ask, unique)))
    broken = [k for k, v in found.items() if isinstance(v, Exception)]
    if unique and len(broken) == len(unique):
        raise ServiceError("deps.dev did not answer. The next look tries again.")
    weak = weaknesses(items) if items else {}
    out = []
    for i in items:
        listed = found.get((i["ecosystem"], i["name"]))
        better = (
            recommend(i["version"], listed, today)
            if isinstance(listed, list)
            else {"better": "", "better_date": "", "newest": "", "newest_date": ""}
        )
        out.append(
            {
                **i,
                **better,
                "known": isinstance(listed, list) and bool(listed),
                "about": weak.get((i["ecosystem"], i["name"], i["version"]), []),
            }
        )
    note = f"{len(broken)} libraries could not be looked up." if broken else ""
    return out, note + (
        f" Only the first {MOST} were looked up." if len({(i["ecosystem"], i["name"]) for i in items}) > MOST else ""
    )


def support(product: str, version: str) -> dict:
    """Until when a product is supported, and the newest release of the same line. An unknown product or version says nothing."""
    if product not in PRODUCTS or not version:
        return {}
    releases = (net.request_json(f"{ENDS}/products/{product}/", timeout=30).get("result") or {}).get("releases") or []
    here = version.lower().strip()
    fits = [
        r
        for r in releases
        if here == str(r.get("name")).lower()
        or here.startswith(str(r.get("name")).lower() + ".")
        or here.startswith(str(r.get("name")).lower() + "-")
    ]
    if not fits:
        return {}
    release = max(fits, key=lambda r: len(str(r["name"])))
    latest = release.get("latest") if isinstance(release.get("latest"), dict) else {}
    newer = str(latest.get("name") or "")
    return {
        "ends": str(release.get("eolFrom") or "")[:10],
        "ended": bool(release.get("isEol")),
        "better": newer if parts(newer) > parts(here) and "." in here else "",
        "better_date": str(latest.get("date") or "")[:10],
        "line": str(release.get("name")),
    }


def attacks() -> list[dict]:
    """Weaknesses that attackers use now, from CISA."""
    listed = net.request_json(ATTACKS, timeout=60).get("vulnerabilities") or []
    out = [
        {
            "cve": v["cveID"],
            "name": str(v.get("vulnerabilityName") or "")[:200],
            "added": str(v.get("dateAdded") or "")[:10],
            "due": str(v.get("dueDate") or "")[:10],
            "ransom": v.get("knownRansomwareCampaignUse") == "Known",
        }
        for v in listed
        if CVE.fullmatch(str(v.get("cveID")))
    ]
    if len(out) < 100:
        raise ServiceError("The list of CISA was not complete, so the old one stays.")
    return out
