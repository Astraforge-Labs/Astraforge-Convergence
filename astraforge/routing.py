# SPDX-License-Identifier: AGPL-3.0-only
"""API requests: a method, a path, the permissions it needs, and the function that answers."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import NamedTuple


class Route(NamedTuple):
    method: str
    path: str
    permissions: tuple[str, ...]
    function: Callable

    def match(self, method: str, path: str) -> dict | None:
        found = re.fullmatch(re.sub(r"<(\w+)>", r"(?P<\1>[^/]+)", self.path), path) if method == self.method else None
        return found.groupdict() if found else None


class Routes(list):
    """A list of routes. Used as a decorator, it adds one."""

    def __call__(self, method: str, path: str, *permissions: str):
        """Every permission named here is needed. Checks for one team belong in the service, which knows the record."""

        def add(function):
            self.append(Route(method, path, permissions, function))
            return function

        return add
