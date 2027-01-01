# SPDX-License-Identifier: AGPL-3.0-only
"""Builds a release folder: the package, the source, the pinned server packages and a parts list.

    python tools/build_release.py FOLDER
    ASTRAFORGE_RELEASE_PRIVATE_KEY=... python -m astraforge release sign FOLDER

It publishes nothing. Two builds from the same commit give the same files.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def parts() -> dict:
    """CycloneDX 1.6: our own work, what it includes, and every package of the server edition with its hashes."""
    from astraforge import __version__

    text = (ROOT / "requirements-server.txt").read_text(encoding="utf-8")
    components = []
    for name, version, rest in re.findall(
        r"^([A-Za-z0-9._-]+)(?:\[[\w,]+\])?==([\w.+!-]+)([^\n]*(?:\n[ \t]+--hash=[^\n]*)*)", text, re.M
    ):
        name = re.sub(r"[-_.]+", "-", name).lower()
        components.append(
            {
                "type": "library",
                "name": name,
                "version": version,
                "purl": f"pkg:pypi/{name}@{version}",
                "scope": "optional",
                "hashes": [{"alg": "SHA-256", "content": h} for h in re.findall(r"sha256:([0-9a-f]{64})", rest)],
            }
        )
    for name, licence in re.findall(
        r"^\| ([^|]+?) \| [^|]+ \| ([^|,]+)", (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8"), re.M
    ):
        if name not in ("Work", "---"):
            components.append(
                {
                    "type": "library",
                    "name": name,
                    "licenses": [{"license": {"name": licence.strip().rstrip(".")}}],
                    "scope": "required",
                }
            )
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "version": 1,
        "metadata": {
            "component": {
                "type": "application",
                "name": "astraforge",
                "version": __version__,
                "licenses": [{"license": {"id": "AGPL-3.0-only"}}],
            }
        },
        "components": components,
    }


def build(folder: Path) -> None:
    from astraforge import __version__
    from astraforge.server import source_zip

    folder.mkdir(parents=True)
    commit = lambda what: subprocess.run(
        ["git", "-C", str(ROOT), "log", "-1", "--format=" + what], capture_output=True, text=True, check=True
    ).stdout.strip()
    subprocess.run(
        [sys.executable, "-m", "pip", "wheel", str(ROOT), "--no-deps", "--quiet", "--wheel-dir", str(folder)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**os.environ, "SOURCE_DATE_EPOCH": commit("%ct")},
    )
    (folder / f"astraforge-{__version__}-source.zip").write_bytes(source_zip())
    (folder / "requirements-server.txt").write_bytes((ROOT / "requirements-server.txt").read_bytes())
    (folder / "parts.cdx.json").write_text(json.dumps(parts(), indent=1) + "\n", encoding="utf-8")
    (folder / "release.json").write_text(
        json.dumps(
            {"version": __version__, "commit": commit("%H"), "security": False, "deadline": "", "notes": ""}, indent=1
        ),
        encoding="utf-8",
    )
    for file in sorted(folder.iterdir()):
        print(hashlib.sha256(file.read_bytes()).hexdigest(), file.name)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    build(Path(sys.argv[1]))
