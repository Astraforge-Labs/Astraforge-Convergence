# SPDX-License-Identifier: AGPL-3.0-only
"""What the shared tests need to know about each module. Every module has a folder here with a `facts` in its `__init__.py`.

The facts are written by hand and not read from the module, so that a mistake there is noticed.
"""

import unittest
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path

from astraforge import modules

HERE = Path(__file__).parent


@dataclass
class Facts:
    routes: dict = field(default_factory=dict)  # each route with its permissions
    no_event: set = field(default_factory=set)  # routes that change nothing that is kept
    elsewhere: set = field(default_factory=set)  # routes whose event is checked in the tests of the module
    ids: dict = field(default_factory=dict)  # for the isolation tests: part of the address and the name of a sample
    tables: tuple = ()  # tables that have rows for one team, person or project
    sample: Callable = lambda case: {}  # makes one record in each table, as the red team. Returns the ids by name
    changes: Callable = lambda do: None  # sends each changing request once


def facts() -> list[Facts]:
    """Of the modules that are active. A module without a folder here fails the tests."""
    return [import_module(f"tests.modules.{m.id}").facts for m in modules.active()]


def need(name: str) -> None:
    """The first line of a module's tests. They are left out together with the module."""
    if name not in {m.id for m in modules.active()}:
        raise unittest.SkipTest(f"the module {name} is not here")
