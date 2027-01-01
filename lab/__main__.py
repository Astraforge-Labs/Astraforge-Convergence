# SPDX-License-Identifier: AGPL-3.0-only
"""python -m lab OUT.sarif [IDEAS]  attacks an isolated copy of AstraForge and writes what it found. IDEAS is a file with more requests to try
python -m lab ideas IDEAS.json     gets the ideas that your server collected from a model
python -m lab send OUT.sarif        sends the file to your server, which makes issues from it"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from astraforge import sandbox

HERE = Path(__file__).resolve().parent.parent


def inside(out: str, more: str = "") -> int:
    """Runs only when the network is cut off. It checks this itself, also in a container."""
    why = sandbox.outside()
    if why:
        print("The lab does not start, because it could reach something outside. " + why, file=sys.stderr)
        return 2
    from . import attacks
    from .copy import Copy

    try:
        wanted = []
        if more:
            from astraforge.modules.improve.engine import clean_ideas

            wanted = clean_ideas(json.loads(Path(more).read_text(encoding="utf-8")))
    except ImportError:
        print(
            "Ideas belong to the module improve, and it is not in this copy. Start the lab without them.",
            file=sys.stderr,
        )
        return 2
    except (OSError, ValueError):
        print("The file with ideas cannot be read.", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copy = Copy(Path(folder))
        try:
            found = attacks.run(copy, wanted=wanted)
        finally:
            copy.close()
    Path(out).write_text(json.dumps(attacks.sarif(found), indent=1), encoding="utf-8")
    for f in found:
        print(f"{f['attack'].severity:9} {f['attack'].title}: {f['problem']}")
    print(f"{len(attacks.ATTACKS)} attacks, " + (f"{len(wanted)} ideas, " if more else "") + f"{len(found)} findings.")
    return 1 if found else 0


def main(arguments: list[str]) -> int:
    if len(arguments) in (2, 3) and arguments[0] == "--inside":
        return inside(*arguments[1:])
    if len(arguments) == 2 and arguments[0] == "ideas":
        from astraforge.client import call

        status, found = call("GET", "lab-ideas")
        if status != 200:
            print(found, file=sys.stderr)
            return 2
        Path(arguments[1]).write_text(json.dumps(found["ideas"], indent=1), encoding="utf-8")
        print(f"{len(found['ideas'])} ideas.")
        return 0
    if len(arguments) == 2 and arguments[0] == "send":
        from astraforge.client import api

        return api(
            "POST",
            "scans/import",
            json.dumps(
                {"repo": "astraforge/lab", "branch": "main", "text": Path(arguments[1]).read_text(encoding="utf-8")}
            ),
            None,
        )
    if len(arguments) not in (1, 2) or arguments[0].startswith("-"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        with tempfile.TemporaryDirectory() as folder:
            more = []
            if len(arguments) == 2:
                more = [folder + "/ideas.json"]
                Path(more[0]).write_bytes(Path(arguments[1]).read_bytes())
            code, text = sandbox.run(
                [sys.executable, "-m", "lab", "--inside", folder + "/found.sarif", *more],
                Path(folder),
                environment={"PYTHONPATH": str(HERE)},
                readable=(HERE,),
            )
            print(text, end="")
            if (Path(folder) / "found.sarif").is_file():
                Path(arguments[0]).write_bytes((Path(folder) / "found.sarif").read_bytes())
            return code
    except (RuntimeError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
