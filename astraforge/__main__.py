# SPDX-License-Identifier: AGPL-3.0-only
"""Command line entry point: python -m astraforge"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="astraforge", description="AstraForge Convergence")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command")
    serve = commands.add_parser("serve", help="start the app (default)")
    serve.add_argument("--port", type=int, default=7320)
    serve.add_argument("--no-browser", action="store_true")
    scan = commands.add_parser("scan", help="check a folder with the built-in rules")
    scan.add_argument("folder", type=Path)
    scan.add_argument("--fail-on", choices=["low", "medium", "high", "critical"], default="high")
    scan.add_argument("--offline", action="store_true", help="skip the online dependency check")
    backup = commands.add_parser("backup", help="copy your data to a new file")
    backup.add_argument("file", type=Path)
    keys = commands.add_parser("keys", help="server edition: manage the master key file")
    keys.add_argument("action", choices=["create", "rotate", "prune"])
    keys.add_argument("file", type=Path, nargs="?", help="for create")
    history = commands.add_parser("history", help="look for changed or removed events in the history")
    history.add_argument("action", choices=["check"])
    args = parser.parse_args(argv)

    if args.command == "scan":
        from .cops import scan_folder_command
        return scan_folder_command(args.folder, args.fail_on, not args.offline)
    if args.command == "keys":
        if (args.action == "create") != bool(args.file):
            parser.error("keys create needs a file name. The other actions use ASTRAFORGE_KEY_FILE.")
        from .teamserver import key_command
        return key_command(args.action, args.file)
    if args.command == "history":
        from .db import Database
        from .history import check_command
        from .vault import Vault
        protector = None
        if os.environ.get("ASTRAFORGE_DATABASE"):
            from .teamserver import protector as from_key_file
            protector = from_key_file()
        db = Database.open_default()
        try:
            return check_command(db, Vault(db, protector))
        finally:
            db.close()
    if args.command == "backup":
        from .db import Database
        Database.open_default().backup(args.file)
        print(f"Saved a copy to {args.file}. Saved keys are not readable on another Windows account.")
        return 0
    if os.environ.get("ASTRAFORGE_DATABASE"):
        from .teamserver import serve as team
        return team()
    from .server import serve as run
    return run(getattr(args, "port", 7320), not getattr(args, "no_browser", False))


if __name__ == "__main__":
    sys.exit(main())
