#!/bin/sh
# The version before must keep working on the tables of this version, because both run during a blue-green update.
# Runs the tests of the version in deploy/previous-version on a database that this version has prepared.
# That file names a commit of main. A commit that only a feature branch holds is gone when the branch is deleted.
set -eux
cd "$(dirname -- "$0")/.."
: "${ASTRAFORGE_TEST_PG:?the address of a PostgreSQL administrator}"
previous=$(cat deploy/previous-version)
work=$(mktemp -d)
git worktree add --detach "$work/old" "$previous"
trap 'git worktree remove --force "$work/old"' EXIT
python3 - <<'PY'
import os
import psycopg
from psycopg.conninfo import make_conninfo
from astraforge.postgres import migrate
from tests import pg
admin = os.environ["ASTRAFORGE_TEST_PG"]
pg._prepare()
with psycopg.connect(admin, autocommit=True) as db:
    db.execute(f"ALTER DATABASE template1 OWNER TO {pg.OWNER}")  # every new test database starts as a copy of template1
migrate(make_conninfo(admin, user=pg.OWNER, password=pg.PASSWORD, dbname="template1"), pg.APP)
PY
cd "$work/old"
python3 -m unittest tests.test_work tests.test_people tests.test_jobs tests.test_accounts tests.test_history tests.test_catalog tests.test_scim tests.test_sso tests.test_ai
