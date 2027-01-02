# SPDX-License-Identifier: AGPL-3.0-only
"""Who is asking, and what they may do. Without a person, everything is refused."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from .errors import AppError, Forbidden, NotFound

PERMISSIONS = {
    "app.use": "Open the app",
    "app.manage": "Change the name, the colour and what everyone sees",
    "app.system": "See the system page, updates, failed jobs and the mail server",
    "app.ai": "Set the rules, limits and the stop switch for AI",
    "case.manage": "Put data on legal hold, and read private data in an investigation, always with a second person",
    "org.manage": "Manage divisions, teams and people, and give any role",
    "org.roles": "Make and change roles",
    "org.signin": "Set up company sign-in, provisioning and service accounts",
    "team.read": "See a team and its members",
    "team.manage": "Add and remove members of a team",
    "access.review": "Review who has access to a team",
    "report.read": "See totals of the work of a team",
    "report.security": "See security totals of a team, without the issues",
    "report.release": "See release totals of a team, without the releases",
    "history.read": "Read the activity history",
    "history.export": "Save the activity history as a file",
    "evidence.read": "See the evidence of a release",
    "evidence.export": "Save signed evidence for auditors",
    "model.read": "See which AI models are available",
    "model.use": "Ask an AI model",
    "ai.change": "Let the chat prepare and make changes",
    "goal.run": "Give the AI goals that go on for days",
    "model.manage": "Add, change and remove AI models and their keys",
    "application.read": "See the application catalogue",
    "application.manage": "Add, change and remove applications",
    "work.read": "See projects and tickets",
    "work.comment": "Comment on tickets",
    "work.edit": "Add, change and move tickets",
    "work.delete": "Delete tickets",
    "work.plan": "Plan, start and close sprints",
    "work.manage": "Create projects, and change their board, rules and channel",
    "work.remove": "Delete whole projects",
    "connection.read": "See which services are connected",
    "connection.use": "Read data from a connected service",
    "connection.change": "Prepare and approve a change in a connected service",
    "connection.own": "Connect an own account that nobody else can use",
    "connection.identity": "Use and set up connections to identity tools, such as Entra ID, Okta or CyberArk",
    "connection.manage": "Add and remove connections, their limits and their keys",
    "code.read": "See repositories, files and test results",
    "code.edit": "Edit files as drafts",
    "code.publish": "Create draft pull requests",
    "scan.read": "See scans and security issues",
    "scan.run": "Run and import scans",
    "risk.approve": "Decide about exceptions for security issues",
    "pipeline.read": "See pipelines, runs and releases",
    "pipeline.run": "Start a pipeline and an approved release",
    "change.review": "Decide about infrastructure, pipeline and access changes",
    "release.ask": "Ask for a release",
    "release.approve": "Approve releases",
    "release.manage": "Set up environments, locks and freezes",
    "release.emergency": "Release alone in an emergency, where the environment allows it",
}
# How the list is shown when someone makes a role
AREAS = (
    ("Everyone", ("app.use",)),
    ("Planning", ("work.",)),
    ("Security", ("scan.", "risk.")),
    ("Code", ("code.",)),
    ("Delivery", ("pipeline.", "change.", "release.")),
    ("AI", ("model.read", "model.use", "ai.", "goal.")),
    ("Reports and evidence", ("report.", "history.", "evidence.")),
    ("Applications and connections", ("application.", "connection.", "model.manage")),
    ("Teams", ("team.", "access.")),
    ("The whole organization", ("org.", "app.manage", "app.system", "app.ai")),
)
# A right that does nothing without another one
WITH = {
    "work.comment": "work.read",
    "work.edit": "work.read",
    "work.delete": "work.read",
    "work.plan": "work.read",
    "work.manage": "work.read",
    "work.remove": "work.manage",
    "scan.run": "scan.read",
    "risk.approve": "scan.read",
    "code.edit": "code.read",
    "code.publish": "code.edit",
    "pipeline.run": "pipeline.read",
    "change.review": "work.read",
    "release.ask": "pipeline.read",
    "release.approve": "pipeline.read",
    "release.manage": "pipeline.read",
    "release.emergency": "release.ask",
    "model.use": "model.read",
    "ai.change": "model.use",
    "goal.run": "ai.change",
    "model.manage": "model.read",
    "connection.use": "connection.read",
    "connection.change": "connection.use",
    "connection.own": "connection.use",
    "connection.identity": "connection.use",
    "connection.manage": "connection.read",
    "application.manage": "application.read",
    "team.manage": "team.read",
    "access.review": "team.read",
    "history.export": "history.read",
    "evidence.export": "evidence.read",
    "evidence.read": "team.read",
    "org.manage": "team.manage",
    "org.roles": "team.read",
    "org.signin": "team.read",
}
APPROVAL_RIGHTS = {
    "connector": "connection.change",
    "pull_request": "code.publish",
    "workflow": "pipeline.run",
    "release": "pipeline.run",
}
EVERYWHERE = "*"
PERSONAL_TEAM = "personal"
OWN = "own"  # no team at all: somebody who has only their own chats, to-dos, calendar and files
NO_TEAM = ("", PERSONAL_TEAM, OWN, EVERYWHERE)  # stands where a team could stand, and is none
REFUSED = "You do not have access to do this."

# What a role for one project can give. Whoever has one is not in the team and sees nothing else of it
LEVELS = {
    "see": ("Read tickets", frozenset({"app.use", "work.read"})),
    "comment": ("Read and comment", frozenset({"app.use", "work.read", "work.comment"})),
    "work": ("Add and change tickets", frozenset({"app.use", "work.read", "work.comment", "work.edit"})),
    "lead": ("Also plan sprints", frozenset({"app.use", "work.read", "work.comment", "work.edit", "work.plan"})),
}

# Two rights that one person should not hold in the same team. Nobody can decide about their own request in any case, so this warns
# and does not refuse: a small team may have no other choice, and an auditor will ask about it.
CONFLICTS = (
    ("release.ask", "release.approve", "asks for releases and approves them"),
    ("code.publish", "change.review", "publishes code and decides about changes"),
    ("connection.manage", "risk.approve", "sets up connections and agrees that they may write"),
    ("connection.identity", "risk.approve", "manages identity tools and decides about exceptions"),
    ("org.roles", "case.manage", "makes roles and opens investigations"),
    ("org.manage", "release.approve", "gives roles and approves releases"),
)
DECIDES = {"risk.approve", "change.review", "release.approve"}  # the word of a person. A token never has these
ORGANIZATION = {
    "org.manage",
    "org.roles",
    "org.signin",
    "app.manage",
    "app.system",
    "app.ai",
    "case.manage",
}  # these change something for every team
STRONG = (
    DECIDES | ORGANIZATION | {"release.emergency", "connection.identity"}
)  # an administrator gives these only with a second one


@dataclass(frozen=True)
class Actor:
    """A person or service account, with the permissions they hold in each team."""

    id: str
    name: str
    rights: Mapping[str, frozenset[str]]
    guest: Mapping[str, frozenset[str]] = field(
        default_factory=dict
    )  # teams where they only have a role for single projects. The database shows which

    def can(self, permission: str, team: str | None = None) -> bool:
        """With a team: may they do this there? Without one: may they do it in any team?

        Rights over the whole organization never come from a role in one team.
        """
        if permission not in PERMISSIONS:
            raise ValueError(f"Unknown permission: {permission}")
        teams = (
            (EVERYWHERE,)
            if permission in ORGANIZATION and team is None
            else self.rights
            if team is None
            else (team, EVERYWHERE)
        )
        return any(permission in self.rights.get(t, ()) for t in teams) or permission in (
            self.guest.get(team, ()) if team else frozenset().union(*self.guest.values())
        )

    def within(self, team: str) -> Actor:
        """The same person, limited to one team. Rights that count everywhere count there too."""
        return Actor(
            self.id,
            self.name,
            {team: self.rights.get(team, frozenset()) | self.rights.get(EVERYWHERE, frozenset())}
            if team not in self.guest
            else {},
            {team: self.guest[team]} if team in self.guest else {},
        )

    def teams(self, permission: str) -> set[str]:
        """The teams where they hold this permission. EVERYWHERE is included as such."""
        return {t for t in self.rights if permission in self.rights[t]}


# The personal edition has one person, who uses the same checks as everyone else.
SYSTEM = Actor("system", "AstraForge", {})  # housekeeping only: it holds no permission
SETUP = Actor(
    "setup", "Setup", {EVERYWHERE: frozenset({"org.manage", "team.read", "team.manage"})}
)  # makes the first administrator
LOCAL_PERSON = Actor("local", "You", {EVERYWHERE: frozenset(PERMISSIONS)})

_actor: ContextVar[Actor | None] = ContextVar("astraforge_actor", default=None)
_needed: ContextVar[tuple[str, ...]] = ContextVar("astraforge_needed", default=())  # what the current request declared


@contextmanager
def acting_as(person: Actor, needed: tuple[str, ...] = ()) -> Iterator[Actor]:
    """`needed` holds the permissions of the request. `reach` checks them again for the team of each record."""
    tokens = _actor.set(person), _needed.set(tuple(needed))
    try:
        yield person
    finally:
        _actor.reset(tokens[0])
        _needed.reset(tokens[1])


def nobody_or_current() -> Actor:
    """For the history and the database session, which also work before sign-in."""
    return _actor.get() or Actor("", "", {})


def complete(permissions) -> set[str]:
    """The permissions with everything that they need, so that no role holds a right that does nothing."""
    found = set(permissions) | {"app.use"}
    while more := {WITH[p] for p in found if p in WITH} - found:
        found |= more
    return found


def needed() -> tuple[str, ...]:
    return _needed.get()


_token: ContextVar[bool] = ContextVar("astraforge_token", default=False)


@contextmanager
def using_token() -> Iterator[None]:
    """Marks a request that brought a token and not a session."""
    mark = _token.set(True)
    try:
        yield
    finally:
        _token.reset(mark)


def through_token() -> bool:
    return _token.get()


_through: ContextVar[str] = ContextVar("astraforge_through", default="")


@contextmanager
def through(what: str) -> Iterator[None]:
    """Marks what a person does with the help of something, such as a plan of the AI. The history says so."""
    mark = _through.set(what)
    try:
        yield
    finally:
        _through.reset(mark)


def helped_by() -> str:
    return _through.get()


def current() -> Actor:
    person = _actor.get()
    if person is None:
        raise Forbidden("Sign in first.")
    return person


def require(permission: str, team: str | None = None) -> Actor:
    person = current()
    if not person.can(permission, team):
        raise Forbidden(
            f"{REFUSED} It needs the right “{PERMISSIONS[permission]}”. Someone who manages your team, or an administrator, can give it."
        )
    return person


def reach(team: str | None, read: str, areas: tuple[str, ...], missing: str) -> None:
    """The check for one record. Call it with the team of the record, or None when there is no such record.

    Someone who may not see it gets the same answer as for a record that does not exist. Someone who may see it
    also needs, in that team, every permission the request declared in these areas.
    """
    person = current()
    if team is None or not person.can(read, team):
        raise NotFound(missing)
    for permission in needed():
        if permission.split(".")[0] in areas and not person.can(permission, team):
            raise Forbidden(REFUSED)


def only(permission: str, column: str = "team_id") -> tuple[str, list[str]]:
    """A condition for a list, so that it holds only records of teams where the person has this permission."""
    person = current()
    teams = sorted(person.teams(permission) | {t for t, rights in person.guest.items() if permission in rights})
    if EVERYWHERE in teams:
        return "1=1", []
    return (f"{column} IN ({','.join('?' * len(teams))})", teams) if teams else ("1=0", [])


def team_for_new(permission: str, wanted: str | None) -> str:
    """The team that will own a new record."""
    teams = current().teams(permission)
    if EVERYWHERE in teams:
        if not wanted and current().id != LOCAL_PERSON.id:
            raise AppError("Choose a team first, at the top of the window.")
        return wanted or PERSONAL_TEAM
    if wanted:
        if wanted not in teams:
            raise NotFound("That team does not exist, or you cannot do this there.")
        return wanted
    if len(teams) != 1:
        raise AppError("Choose a team first, at the top of the window.")
    return next(iter(teams))
