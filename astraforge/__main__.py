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
    parser.add_argument(
        "--config",
        type=Path,
        metavar="FOLDER",
        default=os.environ.get("ASTRAFORGE_CONFIG"),
        help="server edition: the folder with astraforge.env",
    )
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
    backup.add_argument(
        "--through",
        default="",
        metavar="COMMAND",
        help='server edition: a program that encrypts it, such as "age -r KEY"',
    )
    keys = commands.add_parser("keys", help="server edition: manage the master key file")
    keys.add_argument("action", choices=["create", "rotate", "prune"])
    keys.add_argument("file", type=Path, nargs="?", help="for create")
    history = commands.add_parser("history", help="look for changed or removed events in the history")
    history.add_argument("action", choices=["check"])
    restore = commands.add_parser("restore", help="put a copy back, only where no data is yet")
    restore.add_argument("file", type=Path)
    restore.add_argument(
        "--through", default="", metavar="COMMAND", help='the program that opens it again, such as "age -d -i FILE"'
    )
    server = commands.add_parser(
        "server", help="server edition: set up, check or update, or move files to the place that is set now"
    )
    server.add_argument("action", choices=["init", "check", "update", "activate", "rescue", "files"])
    server.add_argument(
        "release",
        nargs="?",
        help="for activate: the release that runs the jobs from now on. For rescue: the address of someone who then becomes administrator",
    )
    server.add_argument("--url", default="", help="for init: the address people will open")
    server.add_argument("--listen", default="127.0.0.1:8080", help="for init: address and port for the proxy")
    server.add_argument("--proxies", default="127.0.0.1", help="for init: addresses of the TLS proxy")
    server.add_argument("--database", default="astraforge", help="for init: name of the new database")
    server.add_argument(
        "--key-service", default="", help="for init: a key vault instead of a key file, see docs/SERVER.md"
    )
    move = commands.add_parser("move", help="server edition: copy the work of a personal edition into a team")
    move.add_argument("folder", type=Path)
    move.add_argument("--team", required=True)
    move.add_argument("--person", required=True, help="email address of the person who gets the chats and drafts")
    login = commands.add_parser("login", help="sign in to an AstraForge server from the command line")
    login.add_argument("address")
    login.add_argument("--no-browser", action="store_true")
    commands.add_parser("logout", help="forget the sign-in on this computer")
    api = commands.add_parser("api", help="send one request to the server, for example: api GET projects")
    api.add_argument("method", choices=["GET", "POST", "PUT", "DELETE"], type=str.upper)
    api.add_argument("path")
    api.add_argument("body", nargs="?", help="JSON, or - to read it from the input")
    api.add_argument("--team", help="the id of the team that this is about")
    signed = commands.add_parser("release", help="sign a release, or check one before you install it")
    signed.add_argument("action", choices=["key", "sign", "check"])
    signed.add_argument("folder", type=Path)
    commands.add_parser("modules", help="list the parts of this copy that can be left out")
    given = sys.argv[1:] if argv is None else list(argv)
    if (
        given and not given[0].startswith("-") and given[0] not in commands.choices
    ):  # only then, because the settings of a server are read later
        from .modules import active

        for m in active():
            for c in m.commands:
                own = commands.add_parser(c.name, help=c.help)
                own.set_defaults(run=c.run, names=c.arguments)
                for name in c.arguments:
                    own.add_argument(name, type=Path)
    args = parser.parse_args(given)
    if hasattr(args, "run"):
        return args.run(*(getattr(args, name) for name in args.names))

    if args.command == "release":
        from .errors import AppError
        from .updates import command

        try:
            return command(args.action, args.folder)
        except AppError as exc:
            print(exc, file=sys.stderr)
            return 1

    if args.command in ("login", "logout", "api"):
        from . import client
        from .errors import AppError

        try:
            return (
                client.login(args.address, browser=not args.no_browser)
                if args.command == "login"
                else client.logout()
                if args.command == "logout"
                else client.api(args.method, args.path, args.body, args.team)
            )
        except AppError as exc:
            print(exc, file=sys.stderr)
            return 1

    if args.command == "server" and args.action == "init":
        admin = os.environ.get("ASTRAFORGE_POSTGRES_ADMIN")
        if not args.config or not args.url or not admin:
            parser.error(
                "server init needs --config FOLDER, --url ADDRESS and the setting ASTRAFORGE_POSTGRES_ADMIN with the address of a PostgreSQL administrator."
            )
        from .install import init

        return init(Path(args.config), args.url, admin, args.listen, args.proxies, args.database, args.key_service)
    if args.config:
        from .install import load

        load(
            Path(args.config),
            owner=args.command in ("backup", "restore") or args.command == "server" and args.action == "update",
        )
    if args.command == "modules":  # after the settings file, which may leave some out
        from .modules import command as list_modules

        return list_modules()
    if args.command == "restore" and not os.environ.get("ASTRAFORGE_DATABASE"):
        from .db import Database, default_folder

        if args.through:
            parser.error("--through is for the server edition. Decrypt the file first.")
        print(f"Restored to {Database.restore(args.file, default_folder())}. Start AstraForge as usual.")
        return 0
    if args.command in ("server", "restore", "move"):
        from . import install

        if args.command == "restore":
            return install.restore(args.file, args.through)
        if args.command == "move":
            return install.move_in(args.folder, args.team, args.person)
        if args.action == "activate":
            if not args.release:
                parser.error("server activate needs the name of a release.")
            return install.switch(args.release)
        if args.action == "rescue":
            if not args.release:
                parser.error("server rescue needs the email address of someone who signs in with a password.")
            return install.rescue(args.release)
        if args.action == "files":
            return install.move_files()
        return install.check() if args.action == "check" else install.update_tables()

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
    if args.command == "backup" and os.environ.get("ASTRAFORGE_DATABASE"):
        from .install import backup as save

        return save(args.file, args.through)
    if args.command == "backup":
        if args.through:
            parser.error(
                "--through is for the server edition. Encrypt the file of the personal edition after you made it."
            )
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
