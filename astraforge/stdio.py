# SPDX-License-Identifier: AGPL-3.0-only
"""One request in each line of the input, one answer in each line of the output. For a program on the same computer that starts AstraForge itself."""
from __future__ import annotations

import json
import os
import sys

from . import access, monitor


def talk(path: str) -> int:
    """Sends each JSON line to one address, as the person of the personal edition and with the limits of a token. The app does not have to run."""
    if os.environ.get("ASTRAFORGE_DATABASE"):
        print(f"On a server, use the address {path} with a token instead.", file=sys.stderr)
        return 1
    from .server import App, dispatch
    out, sys.stdout = sys.stdout, sys.stderr  # nothing else may write into the conversation
    app = App()
    fail = lambda number, code, text: {"jsonrpc": "2.0", "id": number, "error": {"code": code, "message": text}}  # noqa: E731
    try:
        for line in sys.stdin:
            if not line.strip():
                continue
            message: dict = {}
            try:
                message = json.loads(line)
                if not isinstance(message, dict):
                    raise ValueError
            except (ValueError, RecursionError):
                answer = fail(None, -32700, "This line is not JSON.")
            else:
                with access.using_token():
                    try:
                        answer = dispatch(app, access.LOCAL_PERSON, "POST", path, message)
                    except Exception as exc:
                        monitor.event("stdio", "error", error=type(exc).__name__)
                        answer = fail(message.get("id"), -32603, "Something went wrong.")
            if isinstance(answer, dict):
                out.write(json.dumps(answer, ensure_ascii=False) + "\n")
                out.flush()
    finally:
        sys.stdout = out
        app.db.close()
    return 0
