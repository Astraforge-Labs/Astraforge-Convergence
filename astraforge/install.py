# SPDX-License-Identifier: AGPL-3.0-only
"""Setting up and looking after a server: first setup, checks, updates of the tables, backup, restore, and moving in.

The configuration folder holds three files. `astraforge.env` and `keys.json` belong to the running app. `owner.env`
holds the database owner, which the running app never needs, so only the administrator should be able to read it.
"""
from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from . import access
from .db import MIGRATIONS, Database
from .errors import AppError
from .modules import active
from .history import History, log
from .keys import Envelope, FileKeys, KeyProblem
from .postgres import PostgresDatabase, migrate
from .vault import Vault


def load(folder: Path, owner: bool = False) -> None:
    """Reads the settings files. A value that is already in the environment wins."""
    for path in (folder / "astraforge.env", *([_owner_folder(folder) / "owner.env"] if owner else [])):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            raise SystemExit(f"{path} cannot be read. Use the account that owns it, or run: astraforge server init") from None
        for number, line in enumerate(text.splitlines(), 1):
            if line.strip() and not line.lstrip().startswith("#"):
                key, found, value = line.partition("=")
                if not found or not re.fullmatch(r"[A-Z_]+", key.strip()):
                    raise SystemExit(f"{path}, line {number}, is not a setting such as NAME=value.")
                os.environ.setdefault(key.strip(), value.strip())


def _owner_folder(folder: Path) -> Path:
    """Containers keep the owner's file in a volume of its own, which the running app does not get."""
    return Path(os.environ.get("ASTRAFORGE_OWNER_FOLDER") or folder)


def _private(path: Path, text: str) -> None:
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)


def init(folder: Path, url: str, admin: str, listen: str, proxies: str, database: str = "astraforge", key_service: str = "") -> int:
    """Makes the two database accounts, the database with its tables, the master key and the settings files."""
    from .teamserver import Settings
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", database):
        raise SystemExit("Use small letters, digits and _ for the database name.")
    Settings.from_environment({"ASTRAFORGE_URL": url, "ASTRAFORGE_LISTEN": listen, "ASTRAFORGE_TRUSTED_PROXIES": proxies})
    if key_service:
        from .keyservice import open_service
        try:
            open_service(key_service).active()  # a wrong address or a missing right is noticed before anything is made
        except KeyProblem as exc:
            raise SystemExit(str(exc)) from None
    names = {"env": folder / "astraforge.env", "owner": _owner_folder(folder) / "owner.env", "keys": folder / "keys.json"}
    present = [p for p in names.values() if p.exists()]
    if present:
        raise SystemExit(f"{present[0]} exists already, so this server is set up. Nothing was changed.")
    for made in (folder, _owner_folder(folder)):
        made.mkdir(parents=True, exist_ok=True)
    owner, user = f"{database}_owner", f"{database}_app"
    passwords = {name: secrets.token_urlsafe(32) for name in (owner, user)}
    try:
        with psycopg.connect(admin, autocommit=True, connect_timeout=10) as db:
            if db.info.server_version < 150000:
                raise SystemExit("AstraForge needs PostgreSQL 15 or newer.")
            taken = db.execute("SELECT rolname FROM pg_roles WHERE rolname=ANY(%s) UNION ALL SELECT datname FROM pg_database WHERE datname=%s", ([owner, user], database)).fetchall()
            if taken:
                raise SystemExit(f"{taken[0][0]} exists already in this PostgreSQL. Use another name with --database, or remove it first. Nothing was changed.")
            for name, password in passwords.items():
                db.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}").format(sql.Identifier(name), sql.Literal(password)))
            if not db.execute("SELECT rolsuper FROM pg_roles WHERE rolname=current_user").fetchone()[0]:
                db.execute(sql.SQL("GRANT {} TO CURRENT_USER").format(sql.Identifier(owner)))  # managed services need this to hand over the database
            db.execute(sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(database), sql.Identifier(owner)))
            db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database)))
            db.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(database), sql.Identifier(user)))
    except psycopg.OperationalError as exc:
        raise SystemExit(f"PostgreSQL did not accept the connection: {str(exc).splitlines()[0]}") from None
    address = {name: make_conninfo(admin, dbname=database, user=name, password=password) for name, password in passwords.items()}
    migrate(address[owner], user)
    if not key_service:
        FileKeys.create(names["keys"])
    keys = f"ASTRAFORGE_KEY_SERVICE={key_service}" if key_service else f"ASTRAFORGE_KEY_FILE={names['keys']}"
    _private(names["owner"], f"# Only for updates, backup and restore. The running app never reads this file.\nASTRAFORGE_DATABASE_OWNER={address[owner]}\n")
    _private(names["env"], f"ASTRAFORGE_URL={url}\nASTRAFORGE_LISTEN={listen}\nASTRAFORGE_TRUSTED_PROXIES={proxies}\nASTRAFORGE_DATABASE={address[user]}\n"
                           f"{keys}\n# A folder on another disk or share for a copy of the history:\n# ASTRAFORGE_HISTORY_COPY=\n")
    print(f"The server is set up. Settings are in {folder}." + ("" if key_service else f"\nBack up {names['keys']} now and keep it apart from the database backups. Without it, saved keys are lost."))
    return 0


def check() -> int:
    """Looks at everything a start needs, and says what to do about each problem."""
    from .teamserver import Settings, protector
    problems = 0

    def step(name: str, work) -> object:
        nonlocal problems
        try:
            found = work()
            print(f"OK       {name}")
            return found
        except (SystemExit, KeyProblem, AppError, psycopg.Error, OSError) as exc:
            problems += 1
            print(f"PROBLEM  {name}: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}")
            return None
    step("Python 3.11 or newer", lambda: None if sys.version_info >= (3, 11) else (_ for _ in ()).throw(SystemExit("Install a newer Python.")))
    step("Address and proxy settings", Settings.from_environment)
    keys = step("Master key file", protector)
    address = os.environ.get("ASTRAFORGE_DATABASE", "")
    db = step("Database, tables and limited account", lambda: PostgresDatabase(address, size=1) if address else (_ for _ in ()).throw(SystemExit("Set ASTRAFORGE_DATABASE.")))
    if db and keys:
        with access.acting_as(access.SYSTEM):
            row = db.one("SELECT ref,blob FROM secrets LIMIT 1")
            if row:
                step("Saved keys open with this master key", lambda: keys.open(row["ref"], bytes(row["blob"])))
    copy = os.environ.get("ASTRAFORGE_HISTORY_COPY")
    if copy:
        step("Folder for the copy of the history", lambda: Path(copy).is_dir() and os.access(copy, os.W_OK) or (_ for _ in ()).throw(SystemExit(f"{copy} cannot be written.")))
    else:
        print("NOTE     No outside copy of the history. Set ASTRAFORGE_HISTORY_COPY to a folder on another disk or share.")
    if not shutil.which("pg_dump"):
        print("NOTE     pg_dump was not found, so astraforge backup cannot run here. Install the PostgreSQL client tools.")
    if db:
        db.close()
    print("Ready to start." if not problems else f"{problems} {'problem' if problems == 1 else 'problems'} to solve.")
    return 1 if problems else 0


def _owner() -> str:
    owner = os.environ.get("ASTRAFORGE_DATABASE_OWNER")
    if not owner:
        raise SystemExit("This needs the database owner. Name the settings folder with --config, or set ASTRAFORGE_DATABASE_OWNER.")
    return owner


def update_tables() -> int:
    migrate(_owner(), conninfo_to_dict(os.environ.get("ASTRAFORGE_DATABASE", "")).get("user", ""))
    print(f"The tables are up to date (version {len(MIGRATIONS)}).")
    return 0


def switch(release: str) -> int:
    from .release import activate
    db = PostgresDatabase(os.environ["ASTRAFORGE_DATABASE"], size=1)
    try:
        activate(db, release)
    finally:
        db.close()
    print(f"{release} runs the jobs from now on. The others stop taking new ones within seconds.")
    return 0


def _program(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise SystemExit(f"{name} was not found. Install the PostgreSQL client tools, at least as new as the database.")
    return found


def _connection() -> tuple[str, dict]:
    """The password goes through the environment, so it is not in the list of processes."""
    parts = conninfo_to_dict(_owner())
    password = parts.pop("password", None)
    return make_conninfo("", **parts), {**os.environ, **({"PGPASSWORD": password} if password else {})}


def _failed(name: str, text: bytes) -> SystemExit:
    return SystemExit(f"{name} failed: {text.decode('utf-8', 'replace').strip()[:1000]}")


def _load(file: Path) -> None:
    """Runs the backup as one transaction, so that a problem leaves the database empty."""
    address, env = _connection()
    with tempfile.TemporaryFile() as notes:
        reader = subprocess.Popen([_program("pg_restore"), "--no-owner", "--no-privileges", "--file", "-", str(file)], stdout=subprocess.PIPE, stderr=notes)
        writer = subprocess.Popen([_program("psql"), "--no-psqlrc", "--quiet", "--set", "ON_ERROR_STOP=1", "--dbname", address], env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=notes)
        settings = True
        try:
            writer.stdin.write(b"BEGIN;\n")
            for line in reader.stdout:
                settings = settings and not line.startswith(b"CREATE ")
                if settings and line.startswith(b"SET transaction_timeout"):
                    continue  # written by version 17 and unknown to an older server
                writer.stdin.write(line)
            if reader.wait() == 0:
                writer.stdin.write(b"COMMIT;\n")  # without it, the end of the connection undoes everything
            writer.stdin.close()
        except OSError:
            pass  # psql stopped early and has said why
        reader.stdout.close()
        codes = reader.wait(), writer.wait()
        if any(codes):
            notes.seek(0)
            raise _failed("The restore", notes.read())


def backup(file: Path) -> int:
    file = Path(str(file).replace("{date}", time.strftime("%Y-%m-%d-%H%M")))
    if file.exists():
        raise SystemExit(f"{file} exists already. Choose a new name.")
    unfinished = file.with_name(file.name + ".part")
    os.close(os.open(unfinished, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
    try:
        address, env = _connection()
        done = subprocess.run([_program("pg_dump"), "--dbname", address, "--format=custom", "--no-owner", "--no-privileges", "--file", str(unfinished)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if done.returncode:
            raise _failed("pg_dump", done.stderr)
        os.replace(unfinished, file)
    finally:
        unfinished.unlink(missing_ok=True)
    print(f"Saved the database to {file}.\nIt does not contain the master key. Keep a copy of {os.environ.get('ASTRAFORGE_KEY_FILE', 'the key file')} somewhere else.")
    return 0


def restore(file: Path) -> int:
    """Only into a database without tables, so that a wrong command cannot replace live data."""
    from .teamserver import protector
    if not file.is_file():
        raise SystemExit(f"{file} was not found.")
    keys, owner = protector(), _owner()
    with psycopg.connect(owner, connect_timeout=10) as db:
        if db.execute("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind='r'").fetchone()[0]:
            raise SystemExit("This database already has tables. Restore only into an empty one. docs/SERVER.md explains how to make it.")
    _load(file)
    update_tables()
    db = PostgresDatabase(os.environ["ASTRAFORGE_DATABASE"], size=2)
    try:
        with access.acting_as(access.SYSTEM), db.write() as open_db:
            open_db.execute("DELETE FROM sessions")  # nobody stays signed in from the time of the backup
        with access.acting_as(access.SYSTEM):
            for row in db.rows("SELECT ref,blob FROM secrets"):
                keys.open(row["ref"], bytes(row["blob"]))
        found = History(db, Vault(db, keys)).check()
    except KeyProblem:
        print("The data is restored, but saved keys do not open with this master key. Put back the key file from the time of the backup.")
        return 1
    finally:
        db.close()
    print(f"Restored. {found['events']} events in the history" + (", with problems: " + " ".join(found["problems"][:5]) if found["problems"] else ", all in order."))
    return 1 if found["problems"] else 0


# What moves, in an order that respects the links between tables. Numbers that the database gives are left out.
MOVED = ("applications", "application_repos", "projects", "tasks", "task_links", "task_moves", "project_views", "comments", "watchers", "attachments", "linked_work", "project_channels", "sprints", "task_needs", "models", "connections", "scans", "findings", "repo_branches", "issues", "issue_deadlines", "exceptions", "changes", "test_runs", "test_cases", "task_tests", "environments", "freezes", "releases", "conversations", "messages", "todos", "todo_refused", "memories", "person_settings", "made", "events",
         "drafts", "pull_requests", "activity")


def move_in(folder: Path, team: str, email: str) -> int:
    """Copies the work of a personal edition into one team of the server. The personal edition is only read."""
    from .teamserver import protector
    if not (folder / "astraforge.sqlite3").is_file():
        raise SystemExit(f"There is no AstraForge data in {folder}.")
    old = Database(folder)
    db = PostgresDatabase(os.environ["ASTRAFORGE_DATABASE"], size=2)
    try:
        counts = _copy(old, db, Vault(old), protector(), team, email)
    except psycopg.errors.UniqueViolation:
        raise SystemExit("Some of this work is on the server already, so nothing was moved.") from None
    finally:
        db.close()
    print("Moved: " + ", ".join(f"{n} {t.replace('_', ' ')}" for t, n in counts.items() if n) + ".\nThe personal edition still has its copy. Check the server first, then stop using it.")
    return 0


def _copy(old: Database, db: Database, keys: Vault, seal: Envelope, team: str, email: str) -> dict[str, int]:
    with access.acting_as(access.SYSTEM):
        into = db.one("SELECT id,name FROM teams WHERE lower(name)=lower(?)", team)
        people = db.rows("SELECT p.id,p.name FROM people p WHERE lower(p.email)=lower(?) AND p.status='active'", email)
        if not into or len(people) != 1:
            raise SystemExit("The team does not exist." if not into else "Exactly one active person needs this email address.")
        who = people[0]
        if not db.one("SELECT 1 AS ok FROM memberships WHERE person_id=? AND team_id IN (?,'*')", who["id"], into["id"]):
            raise SystemExit(f"{who['name']} is not a member of {into['name']}.")
    counts = {}
    with access.acting_as(access.Actor(who["id"], who["name"], {into["id"]: frozenset(access.PERMISSIONS)})), db.write() as target:
        for table in (*MOVED, *(t for m in active() for t in m.moves)):
            rows = old.rows(f"SELECT * FROM {table}" + (" WHERE provider<>'chatgpt'" if table == "models" else " ORDER BY id" if table in ("messages", "activity") else ""))  # astraforge-ignore: python-sql-text table names come from MOVED and the modules
            for row in rows:
                if table in ("messages", "activity", "findings"):
                    row.pop("id", None)
                if "team_id" in row:
                    row["team_id"] = into["id"]
                if "person_id" in row:
                    row["person_id"] = who["id"]
                for name in ("asked_by", "decided_by", "reviewed_by"):
                    if row.get(name):
                        row[name] = who["id"]
                if row.get("owner_id"):  # of a task or a rule
                    row["owner_id"] = who["id"]
                if table == "projects" and db.one("SELECT 1 AS ok FROM projects WHERE team_id=? AND code=?", into["id"], row["code"]):
                    row["code"] = ""  # the next start gives it a free one
                if table == "activity":
                    row["person"], row["team_id"] = who["name"], into["id"]
                if row.get("secret_ref"):
                    plain = keys.protector.open(row["secret_ref"], bytes(old.one("SELECT blob FROM secrets WHERE ref=?", row["secret_ref"])["blob"]))
                    target.execute("INSERT INTO secrets VALUES(?,?)", (row["secret_ref"], seal.seal(row["secret_ref"], plain)))
                target.execute(f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))  # astraforge-ignore: python-sql-text column names come from our own tables
            counts[table] = len(rows)
        log(target, "data.moved", f"from a personal edition into {into['name']}", f"{sum(counts.values())} records", into["id"])
    return counts
