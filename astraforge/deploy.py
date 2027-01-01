# SPDX-License-Identifier: AGPL-3.0-only
"""Astra Deploy: builds pipeline files from a small typed model."""

from __future__ import annotations

import re
from pathlib import Path

from .errors import AppError

STARTERS = Path(__file__).parent / "starters"
# Full commit hashes, so a moved tag cannot change what runs.
ACTIONS = {
    "checkout": "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
    "python": "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0",
    "node": "actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce # v7.2.0",
    "dotnet": "actions/setup-dotnet@0f4a354dd5547a28c70b7853dbd95d5b67886e73 # v6.1.0",
    "upload": "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2",
    "download": "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2",
}
STAGES = ("build", "test", "scan", "approve", "deploy")
STACKS = {
    "python": {
        "name": "Python",
        "version": "3.13",
        "output": "dist",
        "build": ["python -m pip install build", "python -m build"],
        "test": ["python -m pip install pytest -r requirements.txt", "python -m pytest"],
        "scan": ["python -m pip install pip-audit", "python -m pip_audit -r requirements.txt"],
    },
    "node": {
        "name": "Node.js",
        "version": "24",
        "output": "dist",
        "build": ["npm ci", "npm run build"],
        "test": ["npm ci", "npm test"],
        "scan": ["npm audit --audit-level=high"],
    },
    "dotnet": {
        "name": ".NET",
        "version": "10.0.x",
        "output": "publish",
        "build": ["dotnet publish --configuration Release --output publish"],
        "test": ["dotnet test"],
        "scan": [
            "dotnet restore -p:NuGetAudit=true -p:NuGetAuditMode=all -p:NuGetAuditLevel=high -warnaserror:NU1903 -warnaserror:NU1904"
        ],
    },
}


def _quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _command(value: str) -> str:
    value = (value or "").strip()
    if not value or len(value) > 500 or "\n" in value or "${{" in value:
        raise AppError("Enter one deploy command on a single line, such as ./deploy.ps1")
    return value


def build(target: str, stack: str, stages: list[str], branch: str, deploy_command: str) -> dict:
    if target not in ("github", "azure") or stack not in STACKS or any(s not in STAGES for s in stages):
        raise AppError("Choose a pipeline type, a project type and at least one stage.")
    chosen = [s for s in STAGES if s in stages]
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,200}", branch or ""):
        raise AppError("Enter the branch that starts this pipeline.")
    if not [s for s in chosen if s != "approve"]:
        raise AppError("Turn on at least one stage.")
    if "deploy" in chosen and "build" not in chosen:
        raise AppError("Deploy needs the Build stage, so it can ship the package that was built and tested.")
    if "approve" in chosen and "deploy" not in chosen:
        raise AppError("Approve only works together with Deploy.")
    command = _command(deploy_command) if "deploy" in chosen else ""
    lines = (_github if target == "github" else _azure)(STACKS[stack], stack, chosen, branch, command)
    return {
        "path": ".github/workflows/release.yml" if target == "github" else "azure-pipelines.yml",
        "lines": [{"text": text, "stage": stage} for text, stage in lines],
        "text": "\n".join(text for text, _ in lines) + "\n",
        "notes": (
            [
                "Approval is not active until you add reviewers to the production environment in "
                + (
                    "GitHub: Settings, Environments."
                    if target == "github"
                    else "Azure DevOps: Pipelines, Environments."
                )
            ]
            if "approve" in chosen
            else []
        ),
    }


def _github(stack: dict, key: str, stages: list[str], branch: str, command: str) -> list[tuple[str, str]]:
    out = [
        ("name: Release", ""),
        ("on:", ""),
        ("  push:", ""),
        (f"    branches: [{_quote(branch)}]", ""),
        ("  workflow_dispatch:", ""),
        ("permissions:", ""),
        ("  contents: read", ""),
        ("jobs:", ""),
    ]
    previous = ""
    for stage in stages:
        if stage == "approve":
            continue
        add = lambda text, owner=stage: out.append((text, owner))
        add(f"  {stage}:")
        if previous:
            add(f"    needs: {previous}")
        add("    runs-on: windows-latest")
        if stage == "deploy":
            add("    environment: production", "approve" if "approve" in stages else stage)
        add("    steps:")
        add(f"      - uses: {ACTIONS['checkout']}")
        add("        with:")
        add("          persist-credentials: false")
        if stage == "deploy":
            add(f"      - uses: {ACTIONS['download']}")
            add("        with:")
            add("          name: package")
            add(f"          path: {stack['output']}")
            add(f"      - run: {_quote(command)}")
        else:
            add(f"      - uses: {ACTIONS[key]}")
            add("        with:")
            add(f"          {key}-version: {_quote(stack['version'])}")
            for step in stack[stage]:
                add(f"      - run: {step}")
            if stage == "build":
                add(f"      - uses: {ACTIONS['upload']}")
                add("        with:")
                add("          name: package")
                add(f"          path: {stack['output']}")
                add("          if-no-files-found: error")
        previous = stage
    return out


def _azure(stack: dict, key: str, stages: list[str], branch: str, command: str) -> list[tuple[str, str]]:
    setup = {
        "python": ("UsePythonVersion@0", "versionSpec"),
        "node": ("UseNode@1", "version"),
        "dotnet": ("UseDotNet@2", "version"),
    }[key]
    out = [
        ("trigger:", ""),
        ("  branches:", ""),
        (f"    include: [{_quote(branch)}]", ""),
        ("pool:", ""),
        ("  vmImage: windows-latest", ""),
        ("stages:", ""),
    ]
    for stage in stages:
        if stage == "approve":
            continue
        add = lambda text, owner=stage: out.append((text, owner))
        add(f"  - stage: {stage}")
        add("    jobs:")
        if stage == "deploy":
            add("      - deployment: deploy")
            add("        environment: production", "approve" if "approve" in stages else stage)
            for text in (
                "        strategy:",
                "          runOnce:",
                "            deploy:",
                "              steps:",
                "                - checkout: self",
                "                - download: current",
                "                  artifact: package",
                f"                - pwsh: {_quote(command)}",
            ):
                add(text)
            continue
        add(f"      - job: {stage}")
        add("        steps:")
        add(f"          - task: {setup[0]}")
        add("            inputs:")
        add(f"              {setup[1]}: {_quote(stack['version'])}")
        for step in stack[stage]:
            add(f"          - pwsh: {step}")
        if stage == "build":
            add(f"          - publish: {stack['output']}")
            add("            artifact: package")
    return out


def starters() -> list[dict]:
    result = []
    for path in sorted(STARTERS.rglob("*")):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            group = path.relative_to(STARTERS).parts[0]
            result.append(
                {
                    "id": path.relative_to(STARTERS).as_posix(),
                    "group": group,
                    "name": path.name,
                    "text": text,
                    "about": next(
                        (l.lstrip("#/ ").strip() for l in text.splitlines() if l.startswith(("#", "//"))), ""
                    ),
                }
            )
    return result
