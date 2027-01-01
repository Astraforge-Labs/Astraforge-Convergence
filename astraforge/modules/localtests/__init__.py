# SPDX-License-Identifier: AGPL-3.0-only
"""Runs the tests of a project from a folder on this computer, cut off from the network and from everything else, and keeps the results.

It works on a copy. Only the personal edition has it: on a server it would run the code of one person on the computer of all.
"""

from __future__ import annotations

import os
from pathlib import Path

from ...routing import Routes
from ...rowrules import PROJECT, rule
from .. import Change, Command, Module, Tab
from .service import LocalTests, run_folder

routes = Routes()
TABLES = Change(
    """
CREATE TABLE local_tests(
  project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE, folder TEXT NOT NULL, command TEXT NOT NULL, image TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'new', text TEXT NOT NULL DEFAULT '', run_id TEXT NOT NULL DEFAULT '', updated REAL NOT NULL);
""",
    rule("local_tests", PROJECT),
)


@routes("GET", "/api/local-tests/<id>", "work.read")
def show(app, q, id):
    return app.part("localtests").show(id)


@routes("PUT", "/api/local-tests/<id>", "work.edit")
def save(app, q, id):
    return app.part("localtests").save(id, q)


@routes("POST", "/api/local-tests/<id>/run", "work.edit")
def run(app, q, id):
    return app.part("localtests").start(id)


def test(folder: Path) -> int:
    return run_folder(folder)


module = Module(
    id="localtests",
    name="Local tests",
    about="Runs the tests of a project from a folder on this computer, without a network, and keeps the results. Only in the personal edition.",
    start=LocalTests,
    routes=routes,
    changes=(TABLES,),
    ready=lambda: not os.environ.get("ASTRAFORGE_DATABASE"),
    events={"localtests.saved": "Chose a folder for local tests", "localtests.started": "Started local tests"},
    tab=Tab("Local tests", "orchestrator", after="tests", permission="work.edit"),
    commands=(Command("test", "run the tests of a folder without a network, on a copy", ("folder",), test),),
)
