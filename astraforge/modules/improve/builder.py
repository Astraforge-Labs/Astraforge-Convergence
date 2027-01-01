# SPDX-License-Identifier: AGPL-3.0-only
"""Tests a proposed change on a computer that holds nothing else: python -m astraforge improve CHANGE.json RESULT.json

It copies the source, puts the change in, and runs all tests without a network and without keys.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from ... import sandbox
from ...errors import AppError
from .engine import ROOT, open_to_change

PARTS = ("astraforge", "tests", "docs", "deploy", "tools", "lab", "editors", ".github")


def check(work: dict, root: Path = ROOT, command: list[str] | None = None) -> dict:
    try:
        files = [(str(f["path"]), str(f["base"]), str(f["text"])) for f in work["files"]]
        if work["kind"] != "astraforge-change" or not files:
            raise KeyError
    except (KeyError, TypeError):
        raise AppError("That is not a file from the improvement page.") from None
    for path, base, _ in files:
        if not open_to_change(path) or not (root / path).is_file():
            raise AppError(f"{path} may not be changed this way.")
        if hashlib.sha256((root / path).read_bytes().decode("utf-8").encode()).hexdigest() != base:
            raise AppError(
                f"{path} is not the version that the change was made for. Use the same version of the source."
            )
    with tempfile.TemporaryDirectory(prefix="astraforge-change-") as folder:
        copy = Path(folder)
        for part in PARTS:
            if (root / part).is_dir():
                shutil.copytree(
                    root / part,
                    copy / part,
                    ignore=shutil.ignore_patterns("__pycache__", "node_modules"),
                    symlinks=True,
                )
        for file in root.iterdir():
            if (
                file.is_file()
                and not file.name.startswith(".")
                and file.suffix in (".md", ".toml", ".txt", ".in", ".cmd", "")
            ):
                shutil.copy2(file, copy / file.name)
        for path, _, text in files:
            (copy / path).write_text(text, encoding="utf-8", newline="")
        code, text = sandbox.run(
            command or [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], copy
        )
    count = re.findall(r"^Ran (\d+) tests?", text, re.M)
    return {
        "change": work.get("change"),
        "passed": code == 0 and bool(count) and int(count[-1]) > 0,
        "tests": int(count[-1]) if count else 0,
        "text": text[-6000:],
    }


def command(work: Path, result: Path) -> int:
    try:
        found = check(json.loads(work.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(f"{work} cannot be read: {type(exc).__name__}", file=sys.stderr)
        return 2
    except (AppError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 2
    result.write_text(json.dumps(found, indent=1), encoding="utf-8")
    print(f"{found['tests']} tests, {'passed' if found['passed'] else 'FAILED'}. The result is in {result}.")
    return 0 if found["passed"] else 1
