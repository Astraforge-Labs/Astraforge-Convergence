# SPDX-License-Identifier: AGPL-3.0-only
"""python -m lab OUT.sarif          attacks an isolated copy of AstraForge and writes what it found
python -m lab send OUT.sarif        sends the file to your server, which makes issues from it"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from astraforge import sandbox

HERE = Path(__file__).resolve().parent.parent


def inside(out: str) -> int:
    """Runs only when the network is cut off. It checks this itself, also in a container."""
    why = sandbox.outside()
    if why:
        print("The lab does not start, because it could reach something outside. " + why, file=sys.stderr)
        return 2
    from . import attacks
    from .copy import Copy
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copy = Copy(Path(folder))
        try:
            found = attacks.run(copy)
        finally:
            copy.close()
    Path(out).write_text(json.dumps(attacks.sarif(found), indent=1), encoding="utf-8")
    for f in found:
        print(f"{f['attack'].severity:9} {f['attack'].title}: {f['problem']}")
    print(f"{len(attacks.ATTACKS)} attacks, {len(found)} findings.")
    return 1 if found else 0


def main(arguments: list[str]) -> int:
    if len(arguments) == 2 and arguments[0] == "--inside":
        return inside(arguments[1])
    if len(arguments) == 2 and arguments[0] == "send":
        from astraforge.client import api
        return api("POST", "scans/import", json.dumps({"repo": "astraforge/lab", "branch": "main", "text": Path(arguments[1]).read_text(encoding="utf-8")}), None)
    if len(arguments) != 1 or arguments[0].startswith("-"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        with tempfile.TemporaryDirectory() as folder:
            code, text = sandbox.run([sys.executable, "-m", "lab", "--inside", folder + "/found.sarif"], Path(folder), environment={"PYTHONPATH": str(HERE)}, readable=(HERE,))
            print(text, end="")
            if (Path(folder) / "found.sarif").is_file():
                Path(arguments[0]).write_bytes((Path(folder) / "found.sarif").read_bytes())
            return code
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
