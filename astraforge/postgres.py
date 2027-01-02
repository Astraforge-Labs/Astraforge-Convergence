# SPDX-License-Identifier: AGPL-3.0-only
"""PostgreSQL storage for the server edition. Same SQL and same methods as `Database`.

Two accounts are used. The owner creates and changes tables. The app account can only work with rows,
cannot skip row rules and cannot change the history.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

import psycopg
from psycopg import errors, sql
from psycopg.conninfo import conninfo_to_dict
from psycopg_pool import ConnectionPool, PoolTimeout

from . import access
from .db import MIGRATIONS, Database, checked, default_folder
from .errors import AppError, ServiceError
from .rowrules import (
    AREAS,
    CONNECTIONS,
    FUNCTIONS,
    GUESTS,
    HOLDS,
    PERSON,
    PROJECT,
    SEARCH,
    SHELVES,
    TALK,
    TEAM,
    area,
    places,
    renew,
    rule,
    shown,
)

MIGRATION_LOCK = 0x4173747261  # any fixed number, so that two starts wait for each other
TYPES = (
    ("INTEGER PRIMARY KEY", "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"),
    ("REAL", "DOUBLE PRECISION"),
    ("BLOB", "BYTEA"),
)
ADD_ONLY = ("activity", "seals")
HISTORY_RULE = """
CREATE FUNCTION {name}_is_add_only() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN RAISE EXCEPTION '{name} is append-only' USING ERRCODE='integrity_constraint_violation'; END $$;
CREATE TRIGGER {name}_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON {name} FOR EACH STATEMENT EXECUTE FUNCTION {name}_is_add_only();
"""

# Row rules, added after the migration with that number. Each transaction names its person and teams (see `_session`).
ROW_RULES = {
    42: CONNECTIONS + rule("connection_access", area("connection")),
    40: rule("objectives", PERSON),
    39: rule("checklist_imports", f"{PERSON} AND {area('work')}"),
    38: GUESTS + SEARCH,
    37: TALK,
    35: "".join(rule(t, area("work")) for t in ("shelves", "shelf_items", "shelf_versions")) + SHELVES,
    33: "".join(
        rule(t, "current_setting('app.person', true)='system'") for t in ("holds", "hold_people", "held_copies")
    )
    + HOLDS,
    31: rule("folders", PERSON),
    30: rule(
        "made_versions",
        "EXISTS(SELECT 1 FROM made m WHERE m.id=made_id AND (m.person_id=current_setting('app.person', true) OR current_setting('app.person', true)='system'))",
    ),
    29: rule("stored", "current_setting('app.person', true)='system'") + rule("files", PERSON),
    28: FUNCTIONS
    + rule("named", "may_open(kind, item_id)")
    + renew("projects", f"{area('work')} AND (closed=0 OR may_open('project', id))", area("work"))
    + renew("tasks", f"{PROJECT} AND (closed=0 OR may_open('ticket', id))", PROJECT)
    + "".join(
        renew(t, "EXISTS(SELECT 1 FROM tasks t WHERE t.id=task_id)")
        for t in ("task_links", "comments", "watchers", "attachments", "linked_work")
    )
    + renew("task_moves", f"({PROJECT} AND {shown('task_id')})")
    + renew(
        "bin",
        f"(person_id<>'' AND {PERSON} OR person_id='' AND {area('work')}) AND (closed=0 OR may_open('ticket', record))",
    )
    + renew("issues", f"{area('scan')} AND (closed=0 OR may_open('issue', id))", area("scan"))
    + renew("exceptions", f"{area('scan')} AND {shown('issue_id')}", area("scan"))
    + renew(
        "findings",
        "EXISTS(SELECT 1 FROM scans s WHERE s.id=scan_id) AND (closed='' OR may_open('issue', closed))",
        "EXISTS(SELECT 1 FROM scans s WHERE s.id=scan_id)",
    )
    + "".join(renew(t, area("scan")) for t in ("scans", "repo_branches", "issue_deadlines", "proofs"))
    + "".join(renew(t, area("pipeline")) for t in ("environments", "freezes", "releases"))
    + "".join(renew(t, area("application")) for t in ("applications", "application_repos"))
    + renew(
        "connections",
        f"{area('connection')} AND (personal=0 OR owner_id=current_setting('app.person', true) OR current_setting('app.person', true)='system')",
    )
    + renew("models", area("model"))
    + f"DROP POLICY own ON activity; CREATE POLICY own ON activity FOR SELECT USING ({area('history')} AND {shown('item')} OR {PERSON});",
    26: rule("seconds", f"({TEAM} OR asked_by = current_setting('app.person', true))"),
    25: rule("bin", f"(person_id<>'' AND {PERSON} OR person_id='' AND {TEAM})"),
    24: rule("plans", PERSON),
    23: "".join(rule(t, PERSON) for t in ("todos", "todo_refused", "memories", "person_settings", "events"))
    + rule("leavers", "current_setting('app.person', true)='system'")
    + f"ALTER TABLE made ENABLE ROW LEVEL SECURITY; CREATE POLICY own ON made USING ({PERSON}) WITH CHECK ({PERSON}); CREATE POLICY shared ON made FOR SELECT USING (shared=1 AND {TEAM});",
    3: "".join(
        [
            *(rule(t, TEAM) for t in ("projects", "models", "connections", "scans")),
            *(rule(t, PERSON) for t in ("conversations", "drafts", "approvals", "jobs")),
            rule(
                "tasks", "EXISTS(SELECT 1 FROM projects p WHERE p.id=project_id)"
            ),  # the parent's own rule applies inside
            rule("task_links", "EXISTS(SELECT 1 FROM tasks t WHERE t.id=task_id)"),
            rule("findings", "EXISTS(SELECT 1 FROM scans s WHERE s.id=scan_id)"),
            rule("messages", "EXISTS(SELECT 1 FROM conversations c WHERE c.id=conversation_id)"),
            f"ALTER TABLE activity ENABLE ROW LEVEL SECURITY; CREATE POLICY own ON activity FOR SELECT USING ({TEAM} OR {PERSON}); "
            "CREATE POLICY add ON activity FOR INSERT WITH CHECK (true);",
        ]
    ),
    4: "".join(
        [
            *(rule(t, PERSON) for t in ("credentials", "recovery_codes", "sessions")),
            *(rule(t, "current_setting('app.person', true)='system'") for t in ("attempts", "resets", "enrolments")),
        ]
    ),
    5: rule("seals", "current_setting('app.person', true)='system'"),
    6: "".join(rule(t, TEAM) for t in ("applications", "application_repos", "pull_requests")),
    7: rule("sso_attempts", "current_setting('app.person', true)='system'"),
    17: rule("app_errors", "current_setting('app.person', true)='system'")
    + "".join(
        rule(t, "current_setting('app.person', true)<>''") for t in ("feedback", "feedback_votes", "team_groups")
    ),
    16: rule("grant_attempts", PERSON),
    15: "".join(
        rule(t, TEAM)
        for t in (
            "repo_branches",
            "issues",
            "issue_deadlines",
            "exceptions",
            "proofs",
            "changes",
            "test_runs",
            "test_cases",
            "task_tests",
            "environments",
            "freezes",
            "releases",
        )
    ),
    14: "".join(rule(t, "EXISTS(SELECT 1 FROM projects p WHERE p.id=project_id)") for t in ("sprints",))
    + rule("task_needs", "EXISTS(SELECT 1 FROM projects p WHERE p.id IN (project_id, other_project))")
    + "CREATE POLICY from_a_change ON jobs FOR INSERT WITH CHECK (person_id='system' AND kind='channel');",  # a change by a person may start this
    13: "".join(
        rule(t, "EXISTS(SELECT 1 FROM projects p WHERE p.id=project_id)")
        for t in ("comments", "watchers", "attachments", "linked_work", "project_channels")
    )
    + rule("notice_settings", PERSON)
    + f"ALTER TABLE notifications ENABLE ROW LEVEL SECURITY; CREATE POLICY own ON notifications USING ({PERSON}); CREATE POLICY add ON notifications FOR INSERT WITH CHECK (true);",
    12: "".join(
        rule(t, "EXISTS(SELECT 1 FROM projects p WHERE p.id=project_id)") for t in ("task_moves", "project_views")
    ),
    10: rule("ai_usage", TEAM)
    + "CREATE POLICY shared ON models FOR SELECT USING (team_id='*' AND current_setting('app.teams', true)<>'');",
    9: rule("api_tokens", PERSON) + rule("device_codes", "current_setting('app.person', true)='system'"),
    8: rule("scim_tokens", "current_setting('app.person', true)='system'"),
}


def translate(script: str) -> str:
    """Turns a shared migration into PostgreSQL. SQLite triggers are replaced by HISTORY_RULE."""
    script = re.sub(r"CREATE TRIGGER (\w+)_no_(update|delete)\b.*?END;\n?", "", script, flags=re.S)
    for ours, theirs in TYPES:
        script = re.sub(rf"\b{ours}\b", theirs, script)
    return script


def placeholders(query: str) -> str:
    """`?` becomes `%s`, except inside quoted text."""
    parts = re.split(r"('(?:[^']|'')*')", query.replace("%", "%%"))
    return "".join(p if i % 2 else p.replace("?", "%s") for i, p in enumerate(parts))


class Row(tuple):
    """Reads by position or by column name, like sqlite3.Row."""

    names: dict[str, int]

    def __getitem__(self, key):
        return tuple.__getitem__(self, self.names[key] if isinstance(key, str) else key)

    def keys(self) -> list[str]:
        return list(self.names)


def _row_factory(cursor):
    names = {c.name: i for i, c in enumerate(cursor.description or ())}
    kind = type("Row", (Row,), {"names": names})
    return lambda values: kind(values)


class Session:
    """The part of a sqlite3 connection that the services use."""

    def __init__(self, connection: psycopg.Connection):
        self.connection = connection
        self.whole = 0  # how deep inside `everything`

    def execute(self, query: str, values=()):
        if not values:
            return self.connection.execute(query)
        return self.connection.execute(placeholders(query), checked(values))

    def executemany(self, query: str, rows) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(placeholders(query), [checked(r) for r in rows])


def open_link(host: str, mode: str) -> bool:
    """Whether someone in the network between could read what goes to the database, or answer in its place. On the same machine nobody can."""
    return not (not host or host.startswith("/") or host in ("localhost", "127.0.0.1", "::1")) and mode != "verify-full"


OPEN_LINK = "The connection to the database can be read or replaced by someone in the network between. Add sslmode=verify-full and sslrootcert to ASTRAFORGE_DATABASE."


class PostgresDatabase(Database):
    changed_history = (errors.InsufficientPrivilege, errors.IntegrityConstraintViolation)
    skip_locked = " FOR UPDATE SKIP LOCKED"
    shared = True

    def __init__(self, address: str, owner: str | None = None, folder: Path | None = None, size: int = 10):
        link = conninfo_to_dict(address)
        self.open_link = open_link(
            str(link.get("host") or ""), str(link.get("sslmode") or os.environ.get("PGSSLMODE") or "")
        )
        self.folder = folder or default_folder()
        self.folder.mkdir(parents=True, exist_ok=True)
        if owner:
            migrate(owner, conninfo_to_dict(address).get("user", ""))
        self.pool = ConnectionPool(
            address,
            min_size=1,
            max_size=size,
            timeout=10,
            open=False,
            kwargs={
                "row_factory": _row_factory,
                "options": "-c statement_timeout=30000 -c lock_timeout=10000 "
                "-c idle_in_transaction_session_timeout=60000 -c timezone=UTC",
            },
        )
        try:
            self.pool.open(wait=True, timeout=15)
        except PoolTimeout:
            self.pool.close()
            raise SystemExit("The PostgreSQL database did not answer. Check ASTRAFORGE_DATABASE.") from None
        try:
            self._check()
        except BaseException:
            self.pool.close()
            raise

    @classmethod
    def from_environment(cls) -> PostgresDatabase:
        return cls(os.environ["ASTRAFORGE_DATABASE"], os.environ.get("ASTRAFORGE_DATABASE_OWNER"))

    def _check(self) -> None:
        with self.read() as db:
            role = db.execute(
                "SELECT rolsuper OR rolbypassrls AS strong FROM pg_roles WHERE rolname=current_user"
            ).fetchone()
            owned = db.execute(
                "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname='public' AND c.relkind='r' AND pg_has_role(current_user, c.relowner, 'MEMBER')"
            ).fetchone()[0]
            if role["strong"] or owned:
                raise SystemExit(
                    "ASTRAFORGE_DATABASE must use an account that does not own the tables and cannot skip row rules. "
                    "Use the owner account only in ASTRAFORGE_DATABASE_OWNER."
                )
            exists = db.execute("SELECT to_regclass('public.schema_version') IS NOT NULL").fetchone()[0]
            version = db.execute("SELECT max(number) FROM schema_version").fetchone()[0] if exists else 0
            behind = version < len(MIGRATIONS) or self._module_steps(db)
        if behind:
            raise SystemExit("The database is older than this version. Run: astraforge --config FOLDER server update")

    @contextmanager
    def _session(self) -> Iterator[Session]:
        try:
            with self.pool.connection() as connection:
                person = access.nobody_or_current()
                self._name(connection, person)
                yield Session(connection)
        except PoolTimeout:
            raise ServiceError("The database is busy. Try again in a moment.") from None
        except (errors.DataError, errors.DatatypeMismatch, errors.UndefinedFunction, errors.IndeterminateDatatype):
            raise AppError(
                "Something in that request has the wrong form."
            ) from None  # a number where text belongs, for example
        except (errors.LockNotAvailable, errors.DeadlockDetected, errors.QueryCanceled):
            raise ServiceError("Someone else is changing this right now. Try again.") from None

    read = write = _session
    NAMES = "SELECT set_config('app.person',%s,true), set_config('app.teams',%s,true), " + ", ".join(
        f"set_config('app.{name}',%s,true)" for name in AREAS
    )

    def _name(self, connection, person) -> None:
        """Tells the row rules who asks, until the end of this transaction."""
        if person is access.SYSTEM:
            values = ["system", *["*"] * (len(AREAS) + 1)]
        else:
            values = [
                person.id,
                "*" if access.EVERYWHERE in person.rights else ",".join(person.rights),
                *places(person.rights, access.EVERYWHERE).values(),
            ]
        connection.execute(self.NAMES, values)

    @contextmanager
    def everything(self, db: Session) -> Iterator[None]:
        db.whole += 1  # one part can lie inside another
        self._name(db.connection, access.SYSTEM)
        try:
            yield
        except BaseException:
            db.whole -= 1
            with suppress(
                psycopg.Error
            ):  # after an error of the database the transaction is over, and with it what was set here
                self._name(db.connection, access.SYSTEM if db.whole else access.nobody_or_current())
            raise
        db.whole -= 1
        self._name(db.connection, access.SYSTEM if db.whole else access.nobody_or_current())

    def lock(self, db: Session, table: str, record: str) -> None:
        db.connection.execute(
            sql.SQL("SELECT 1 FROM {} WHERE id=%s FOR UPDATE").format(sql.Identifier(table)), (record,)
        )

    def backup(self, destination: Path) -> None:
        raise SystemExit("Use: astraforge --config FOLDER backup FILE")

    def close(self) -> None:
        self.pool.close()


def migrate(owner: str, app_user: str) -> None:
    """Brings the tables up to date. Safe to run from several servers at the same time."""
    with psycopg.connect(owner, autocommit=True, connect_timeout=10) as db:
        db.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_LOCK,))
        db.execute(
            "CREATE TABLE IF NOT EXISTS schema_version(number INTEGER PRIMARY KEY, applied DOUBLE PRECISION NOT NULL)"
        )
        done = db.execute("SELECT coalesce(max(number),0) FROM schema_version").fetchone()[0]
        for number, script in enumerate(MIGRATIONS[done:], done + 1):
            with db.transaction():
                db.execute(translate(script))
                for name in ADD_ONLY:
                    if re.search(rf"CREATE TABLE {name}\(", script):
                        db.execute(HISTORY_RULE.format(name=name))
                db.execute(ROW_RULES.get(number, "SELECT 1"))
                db.execute("INSERT INTO schema_version VALUES(%s,%s)", (number, time.time()))
        with db.cursor(row_factory=_row_factory) as rows:
            steps = Database._module_steps(rows)
        for name, number, change in steps:
            with db.transaction():
                db.execute(translate(change.script))
                db.execute(change.rules or "SELECT 1")
                db.execute("INSERT INTO module_versions VALUES(%s,%s,%s)", (name, number, time.time()))
        if app_user:
            user = sql.Identifier(app_user)
            with db.transaction():
                db.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(user))
                db.execute(
                    sql.SQL("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO {}").format(user)
                )
                db.execute(
                    sql.SQL("REVOKE INSERT,UPDATE,DELETE ON schema_version,module_versions FROM {}").format(user)
                )
                for name in ADD_ONLY:
                    db.execute(sql.SQL("REVOKE UPDATE,DELETE ON {} FROM {}").format(sql.Identifier(name), user))
        # Closing the connection releases the lock.
