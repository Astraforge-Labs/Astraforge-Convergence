# SPDX-License-Identifier: AGPL-3.0-only
"""Reads results of other scanners: SARIF, CycloneDX, Trivy, Checkov, Gitleaks and DefectDojo's generic format.

The format is recognised from the content. Secrets that a scanner found are never kept, only where they are.
"""

from __future__ import annotations

import json
import re

from .cops import _finding, read_sarif
from .errors import AppError
from .rules import CRITICAL, HIGH, LOW, MEDIUM

LEVEL = {"critical": CRITICAL, "high": HIGH, "error": HIGH, "medium": MEDIUM, "moderate": MEDIUM, "warning": MEDIUM}
LIMIT = 50_000
NAMES = "SARIF, CycloneDX, Trivy, Checkov, Gitleaks or DefectDojo"


def _level(value) -> int:
    return LEVEL.get(str(value or "").lower(), LOW)


def _text(value, limit: int = 500) -> str:
    return " ".join(str(value or "").split())[:limit]


def _add(
    found: list,
    seen: dict,
    rule: str,
    kind: str,
    severity: int,
    title: str,
    advice: str,
    path: str,
    line,
    identity: str,
) -> None:
    path = _text(path, 400).removeprefix("file://").lstrip("/") or "unknown"
    key = (rule, path, identity)
    seen[key] = count = seen.get(key, 0) + 1
    found.append(
        _finding(
            _text(rule, 200),
            kind,
            severity,
            _text(title, 200) or rule,
            _text(advice),
            path,
            int(line or 0),
            "",
            f"{identity}#{count}",
        )
    )


def _cyclonedx(data: dict) -> tuple[list, list, str]:
    parts = {c.get("bom-ref"): c for c in data.get("components") or []}
    found, seen = [], {}
    for v in data.get("vulnerabilities") or []:
        state = (v.get("analysis") or {}).get("state") or ""
        if state in ("not_affected", "false_positive", "resolved"):
            continue
        rated = [_level(r.get("severity")) for r in v.get("ratings") or []]
        for place in v.get("affects") or [{}]:
            part = parts.get(place.get("ref")) or {}
            name = f"{part.get('name') or place.get('ref') or 'package'} {part.get('version') or ''}".strip()
            _add(
                found,
                seen,
                f"CycloneDX:{v.get('id') or 'unknown'}",
                "Dependency",
                max(rated, default=MEDIUM),
                f"{v.get('id')} in {name}",
                v.get("recommendation") or v.get("description"),
                "bom",
                0,
                f"{v.get('id')} {part.get('name') or place.get('ref')}",
            )
    return found, [], "CycloneDX"


def _trivy(data: dict) -> tuple[list, list, str]:
    found, seen, paths = [], {}, []
    for result in data.get("Results") or []:
        target = result.get("Target") or "unknown"
        paths.append(target)
        for v in result.get("Vulnerabilities") or []:
            fix = f"Update to {v['FixedVersion']}." if v.get("FixedVersion") else "No fixed version is known yet."
            _add(
                found,
                seen,
                f"Trivy:{v['VulnerabilityID']}",
                "Dependency",
                _level(v.get("Severity")),
                f"{v['VulnerabilityID']} in {v.get('PkgName')} {v.get('InstalledVersion') or ''}",
                f"{v.get('Title') or ''} {fix}",
                target,
                0,
                f"{v['VulnerabilityID']} {v.get('PkgName')}",
            )
        for m in result.get("Misconfigurations") or []:
            if m.get("Status", "FAIL") == "FAIL":
                line = (m.get("CauseMetadata") or {}).get("StartLine")
                _add(
                    found,
                    seen,
                    f"Trivy:{m['ID']}",
                    "Infrastructure",
                    _level(m.get("Severity")),
                    m.get("Title"),
                    m.get("Resolution") or m.get("Message"),
                    target,
                    line,
                    f"{m['ID']} {(m.get('CauseMetadata') or {}).get('Resource') or m.get('Message') or ''}",
                )
        for s in result.get("Secrets") or []:
            _add(
                found,
                seen,
                f"Trivy:{s['RuleID']}",
                "Secret",
                _level(s.get("Severity")),
                s.get("Title"),
                "Replace this secret, then remove it from the code.",
                target,
                s.get("StartLine"),
                str(s["RuleID"]),
            )
    return found, paths, "Trivy"


def _checkov(data) -> tuple[list, list, str]:
    found, seen, paths = [], {}, []
    for part in data if isinstance(data, list) else [data]:
        results = part.get("results") or {}
        for c in [*(results.get("failed_checks") or []), *(results.get("passed_checks") or [])]:
            paths.append(str(c.get("file_path") or "").lstrip("/"))
        for c in results.get("failed_checks") or []:
            _add(
                found,
                seen,
                f"Checkov:{c['check_id']}",
                "Infrastructure",
                _level(c.get("severity") or "medium"),
                c.get("check_name"),
                f"See {c['guideline']}" if c.get("guideline") else c.get("check_name"),
                c.get("file_path"),
                (c.get("file_line_range") or [0])[0],
                f"{c['check_id']} {c.get('resource')}",
            )
    return found, paths, "Checkov"


def _gitleaks(data: list) -> tuple[list, list, str]:
    found, seen = [], {}
    for s in data:
        rule = s.get("RuleID") or s["ruleID"]
        _add(
            found,
            seen,
            f"Gitleaks:{rule}",
            "Secret",
            CRITICAL,
            s.get("Description") or "Stored secret",
            "Replace this secret. It stays in the Git history after you remove it.",
            s.get("File"),
            s.get("StartLine"),
            str(s.get("Fingerprint") or rule),
        )
    return found, [], "Gitleaks"


def _dojo(data: dict) -> tuple[list, list, str]:
    found, seen = [], {}
    for f in data["findings"]:
        if f.get("active") is False or f.get("false_p"):
            continue
        refs = " ".join(
            filter(
                None, [str(f.get("cve") or f.get("vuln_id_from_tool") or ""), f"CWE-{f['cwe']}" if f.get("cwe") else ""]
            )
        )
        _add(
            found,
            seen,
            f"{_text(data.get('name') or 'DefectDojo', 60)}:{refs or _text(f['title'], 80)}",
            "Imported",
            _level(f.get("severity")),
            f["title"],
            f.get("mitigation") or f.get("description"),
            f.get("file_path") or f.get("component_name"),
            f.get("line"),
            str(f.get("unique_id_from_tool") or f["title"]),
        )
    return found, [], _text(data.get("name") or "DefectDojo", 60)


def read(text: str) -> dict:
    """`paths` says what was looked at. Most formats do not, and then a missing file proves nothing."""
    try:
        data = json.loads(text)
    except ValueError:
        raise AppError(f"This is not a JSON file from a scanner. Use {NAMES}.") from None
    try:
        first = data[0] if isinstance(data, list) and data else {}
        if isinstance(data, dict) and "runs" in data:
            return read_sarif(text)
        if isinstance(data, dict) and str(data.get("bomFormat", "")).lower() == "cyclonedx":
            found, paths, tool = _cyclonedx(data)
        elif isinstance(data, dict) and "Results" in data and "SchemaVersion" in data:
            found, paths, tool = _trivy(data)
        elif isinstance(data, dict) and "check_type" in data or isinstance(first, dict) and "check_type" in first:
            found, paths, tool = _checkov(data)
        elif isinstance(data, list) and ("RuleID" in first or "ruleID" in first):
            found, paths, tool = _gitleaks(data)
        elif isinstance(data, dict) and isinstance(data.get("findings"), list):
            found, paths, tool = _dojo(data)
        else:
            raise AppError(f"This format is not known. Use {NAMES}.")
    except (KeyError, TypeError, AttributeError, ValueError):
        raise AppError("This file is not complete, so nothing was imported.") from None
    if len(found) > LIMIT:
        raise AppError("This file has too many results.")
    return {
        "findings": found,
        "problems": [],
        "paths": sorted({*filter(None, paths), *(f["path"] for f in found)}),
        "checks": "sarif:" + tool,
        "some_paths": bool(paths),
    }


def known(finding: dict) -> tuple[set[str], str]:
    """Public numbers of the problem, and the package, to notice the same problem in two tools."""
    text = f"{finding['rule']} {finding['title']} {finding['advice']}"
    numbers = {n.upper() for n in re.findall(r"\b(?:CVE-\d{4}-\d{4,}|GHSA(?:-\w{4}){3})\b", text, re.I)}
    package = re.search(r"\bin (?:package )?([\w@./-]+)", finding["title"])
    return numbers, package[1].lower() if package else ""
