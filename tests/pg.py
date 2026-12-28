# SPDX-License-Identifier: AGPL-3.0-only
"""Gives each test its own PostgreSQL database, with an owner and a limited app account."""
from __future__ import annotations

import atexit
import os
import uuid

import psycopg
from psycopg.conninfo import make_conninfo

OWNER, APP, PASSWORD = "af_test_owner", "af_test_app", "test-only"
_made: list[str] = []


def _admin(statement: str) -> None:
    with psycopg.connect(os.environ["ASTRAFORGE_TEST_PG"], autocommit=True) as db:
        db.execute(statement)


def _prepare() -> None:
    for name in (OWNER, APP):
        _admin(f"DO $$ BEGIN CREATE ROLE {name} LOGIN PASSWORD '{PASSWORD}'; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
    atexit.register(lambda: [_admin(f"DROP DATABASE IF EXISTS {n} WITH (FORCE)") for n in _made])


def new_database() -> tuple[str, str]:
    if not _made:
        _prepare()
    name = "af_test_" + uuid.uuid4().hex[:12]
    _admin(f"CREATE DATABASE {name} OWNER {OWNER}")
    _made.append(name)
    return tuple(make_conninfo(os.environ["ASTRAFORGE_TEST_PG"], user=user, password=PASSWORD, dbname=name) for user in (OWNER, APP))
