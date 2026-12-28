# SPDX-License-Identifier: AGPL-3.0-only
"""Who is asking, and what they may do. Without a person, everything is refused."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator, Mapping

from .errors import Forbidden

PERMISSIONS = {
    "app.use": "Open the app",
    "app.manage": "Change the look and settings for everyone",
    "history.read": "Read the activity history",
    "model.read": "See which AI models are available",
    "model.use": "Send text to an AI model",
    "model.manage": "Add, change and remove AI models and their keys",
    "work.read": "See projects and tasks",
    "work.edit": "Add, change, move and delete tasks",
    "work.manage": "Create, change and delete projects",
    "connection.read": "See which services are connected",
    "connection.use": "Read data from a connected service",
    "connection.change": "Prepare and approve a change in a connected service",
    "connection.manage": "Add and remove connections and their keys",
    "code.read": "See repositories, files and test results",
    "code.edit": "Edit files as drafts",
    "code.publish": "Create draft pull requests",
    "scan.read": "See scans and findings",
    "scan.run": "Run and import scans",
    "pipeline.read": "See pipelines, runs and starter files",
    "pipeline.run": "Start a pipeline",
}
APPROVAL_RIGHTS = {"connector": "connection.change", "pull_request": "code.publish", "workflow": "pipeline.run"}
EVERYWHERE = "*"


@dataclass(frozen=True)
class Actor:
    """A person or service account, with the permissions they hold in each team."""

    id: str
    name: str
    rights: Mapping[str, frozenset[str]]

    def can(self, permission: str, team: str | None = None) -> bool:
        """With a team: may they do this there? Without one: may they do it in any team?"""
        if permission not in PERMISSIONS:
            raise ValueError(f"Unknown permission: {permission}")
        teams = self.rights if team is None else (team, EVERYWHERE)
        return any(permission in self.rights.get(t, ()) for t in teams)

    def teams(self, permission: str) -> set[str]:
        """The teams where they hold this permission. EVERYWHERE is included as such."""
        return {t for t in self.rights if permission in self.rights[t]}


# The personal edition has one person, who uses the same checks as everyone else.
SYSTEM = Actor("system", "AstraForge", {})  # housekeeping only: it holds no permission
LOCAL_PERSON = Actor("local", "You", {EVERYWHERE: frozenset(PERMISSIONS)})

_actor: ContextVar[Actor | None] = ContextVar("astraforge_actor", default=None)


@contextmanager
def acting_as(person: Actor) -> Iterator[Actor]:
    token = _actor.set(person)
    try:
        yield person
    finally:
        _actor.reset(token)


def current() -> Actor:
    person = _actor.get()
    if person is None:
        raise Forbidden("Sign in first.")
    return person


def require(permission: str, team: str | None = None) -> Actor:
    person = current()
    if not person.can(permission, team):
        raise Forbidden("You do not have access to do this.")
    return person
