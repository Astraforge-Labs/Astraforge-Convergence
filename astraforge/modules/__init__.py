# SPDX-License-Identifier: AGPL-3.0-only
"""Parts that can be left out, replaced or added. Each one is a folder here with a `module` in its `__init__.py`.

To remove a part, delete its folder, or name it in ASTRAFORGE_WITHOUT to keep the files. Nothing outside may import from a module.
The other way round is fine: a module uses the core, and other modules that it names in `needs`. See docs/MODULES.md.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from importlib import import_module
from pathlib import Path

from ..routing import Routes

FOLDER = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Change:
    """One step for the tables of a module. A step that was released is never edited; add another one."""

    script: str
    rules: str = ""  # row rules, only for PostgreSQL. Every table with records of a team, project or person needs one


@dataclass(frozen=True)
class Page:
    """A page in the menu. The script exports `open(...parts of the address)`."""

    label: str
    icon: str  # a name from web/icons.svg
    permission: str  # with several, separated by a space, one of them is enough
    after: str  # the page that stands before it in the menu
    group: str = "insights"  # its place in the wide menu: orchestrator, workbench, cops, deploy, insights or setup
    script: str = "page.js"
    style: str = ""
    server: bool = False  # only where several people work


@dataclass(frozen=True)
class Tab:
    """A tab inside a page of the core. The script exports `tab(things that the page gives)` and returns what to show."""

    label: str
    place: str  # the page: "orchestrator" or "settings"
    after: str  # the tab that stands before it. With more names, "rules,tests", the first one that is there
    script: str = "tab.js"
    style: str = ""
    permission: str = ""
    server: bool = False  # only where several people work


@dataclass(frozen=True)
class Command:
    """A command for the terminal: `astraforge <name> <files>`. `run` gets one path for each argument and returns the exit code."""

    name: str
    help: str
    arguments: tuple[str, ...]
    run: Callable


@dataclass(frozen=True)
class Module:
    id: str
    name: str
    about: str
    start: Callable  # gets the app and returns the service
    routes: Routes = field(default_factory=Routes)
    needs: tuple[str, ...] = ()
    changes: tuple[Change, ...] = ()
    moves: tuple[str, ...] = ()  # tables that move with the work of a personal edition into a server
    events: dict[str, str] = field(default_factory=dict)  # names for the history
    switch: tuple[str, str, str] | None = None  # id, name and meaning of a switch in Settings, Updates
    page: Page | None = None
    tab: Tab | None = None
    release: str = ""  # a script for the list of releases. It exports `release(r, again)` and returns a button or null
    connection: str = ""  # a script for the page of a connection. It exports `connection(c, again)`, which returns a part of the page or null, also later
    commands: tuple[Command, ...] = ()
    ready: Callable[[], bool] = lambda: True  # False hides the page, the tab and the buttons


def names() -> list[str]:
    return sorted(p.parent.name for p in FOLDER.glob("*/__init__.py"))


def without() -> set[str]:
    return {n.strip() for n in os.environ.get("ASTRAFORGE_WITHOUT", "").split(",") if n.strip()}


@cache
def active() -> tuple[Module, ...]:
    """The modules of this copy, each one after those that it needs. A mistake stops the start with a clear message."""
    there, off = names(), without()
    if off - set(there):
        raise SystemExit(
            f"ASTRAFORGE_WITHOUT names an unknown module: {', '.join(sorted(off - set(there)))}. There are: {', '.join(there) or 'none'}."
        )
    waiting, ready = [import_module(f"{__name__}.{n}").module for n in there if n not in off], []
    for m, folder in zip(waiting, [n for n in there if n not in off]):
        if m.id != folder or not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", m.id):
            raise SystemExit(f"The module in the folder {folder} must have the id {folder}.")
        missing = set(m.needs) - {w.id for w in waiting}
        if missing:
            raise SystemExit(f"The module {m.id} needs {', '.join(sorted(missing))}. Add it, or leave out {m.id} too.")
    while waiting:
        able = [m for m in waiting if set(m.needs) <= {r.id for r in ready}]
        if not able:
            raise SystemExit(f"These modules need each other: {', '.join(m.id for m in waiting)}.")
        ready += able
        waiting = [m for m in waiting if m not in able]
    return tuple(ready)


def join(routes: Routes, events: dict[str, str], switches: dict[str, tuple[str, str]]) -> None:
    """Adds the lists of each module to those of the core. Two owners for one name would be a mistake."""
    for m in active():
        ours = {(r.method, re.sub(r"<\w+>", "<>", r.path)) for r in routes}
        double = (
            [f"{r.method} {r.path}" for r in m.routes if (r.method, re.sub(r"<\w+>", "<>", r.path)) in ours]
            + [e for e in m.events if e in events]
            + [s for s in (m.switch or ())[:1] if s in switches]
        )
        if double:
            raise SystemExit(f"The module {m.id} uses names that are taken: {', '.join(double)}.")
        routes.extend(m.routes)
        events.update(m.events)
        if m.switch:
            switches[m.switch[0]] = m.switch[1:]


def shown(m: Module) -> dict:
    """What the page in the browser has to know."""
    on = m.ready()
    return {
        "id": m.id,
        "name": m.name,
        "switch": m.switch and m.switch[0],
        "page": vars(m.page) if on and m.page else None,
        "tab": vars(m.tab) if on and m.tab else None,
        "release": m.release if on else "",
        "connection": m.connection if on else "",
    }


def file(path: str) -> Path | None:
    """The file for an address such as /modules/reports/page.js. Only files in the web folder of an active module."""
    found = re.fullmatch(r"/modules/([a-z][a-z0-9_]{1,30})/([\w-]+\.\w+)", path)
    if not found or found[1] not in {m.id for m in active()}:
        return None
    wanted = FOLDER / found[1] / "web" / found[2]
    return wanted if wanted.is_file() and not wanted.is_symlink() else None


def command() -> int:
    """`astraforge modules`"""
    here = {m.id: m for m in active()}
    for n in names():
        print(
            f"{n:<14}{'on ' if n in here else 'off'}  {here[n].about if n in here else 'Named in ASTRAFORGE_WITHOUT.'}"
        )
        for c in here[n].commands if n in here else ():
            print(f"{'':<19}astraforge {c.name} {' '.join(a.upper() for a in c.arguments)}: {c.help}")
    return 0
