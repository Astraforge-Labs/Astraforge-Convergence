# SPDX-License-Identifier: AGPL-3.0-only
"""What a person could ask the AI, by the work that they do.

An empty field tells nobody what it can do. Each idea here is a request that the chat can really carry out with the rights of this
person. `ask` is sent at once. `write` only fills the field, because the person has to add their own words.
"""

from __future__ import annotations

from typing import NamedTuple

from . import access


class Idea(NamedTuple):
    label: str
    text: str
    needs: str = "app.use"  # the rights for it, with a space between them
    write: bool = False


JOBS: tuple[tuple[str, tuple[Idea, ...]], ...] = (  # the right that stands for a kind of work, and what fits to it
    (
        "release.approve",
        (
            Idea("Is the next release ready?", "What stands in the way of the next release?", "pipeline.read"),
            Idea(
                "What changes with it?",
                "Which tickets and changes are in the next release, and what is risky?",
                "pipeline.read",
            ),
        ),
    ),
    (
        "risk.approve",
        (
            Idea(
                "What is overdue?",
                "Which critical and high issues are past their deadline, and who owns them?",
                "scan.read",
            ),
            Idea(
                "Hand out the worst ones",
                "Give the open critical issues to their owners as tickets, due in one week",
                "scan.read work.edit",
            ),
        ),
    ),
    (
        "org.manage",
        (
            Idea("Who can do what?", "Who is in each team, and with which role?", "team.read"),
            Idea(
                "What changed in rights?",
                "What changed in the last seven days in rights, roles and connections?",
                "history.read",
            ),
        ),
    ),
    (
        "evidence.export",
        (
            Idea(
                "What was released?",
                "List the releases of the last 30 days, with who asked and who approved",
                "pipeline.read",
            ),
            Idea("Which duties are due?", "Which duties and reviews are due, and what is late?"),
        ),
    ),
    (
        "work.plan",
        (
            Idea(
                "Plan a project",
                "Create a project called NAME with two sprints, and tickets for design, build and test",
                "work.manage",
                True,
            ),
            Idea(
                "Is the sprint on track?", "Show a burndown of the running sprint, and say what is at risk", "work.read"
            ),
            Idea("Who has too much?", "Who has the most open tickets, and which of them are late?", "work.read"),
        ),
    ),
    (
        "code.edit",
        (
            Idea("What should I do first?", "Which of my tickets should I do first, and why?", "work.read"),
            Idea(
                "Fix a finding",
                "Take the worst open security issue in our code, explain it, and prepare the fix as a draft",
                "scan.read",
            ),
            Idea(
                "Explain a repository",
                "Explain in ten lines what the repository NAME does and how it is built",
                "code.read",
                True,
            ),
        ),
    ),
    (
        "pipeline.run",
        (
            Idea(
                "What can go out?",
                "Which releases are approved and ready to start, and is a freeze in the way?",
                "pipeline.read",
            ),
            Idea("Announce a freeze", "Add a release freeze called NAME from DATE to DATE", "release.manage", True),
        ),
    ),
    (
        "report.read",
        (
            Idea("How was the week?", "Write a short status of the last seven days for my teams, with the numbers"),
            Idea("Make it a page", "Make a view with tickets done, late work and open security issues", "work.read"),
        ),
    ),
    (
        "scan.run",
        (Idea("What is new in Cops?", "Which security issues are new in the last seven days?", "scan.read"),),
    ),
    (
        "code.read",
        (
            Idea(
                "What failed?",
                "Which tests failed in the last seven days, and which tickets do they belong to?",
                "work.read",
            ),
            Idea(
                "Make a test plan", "Make a table with a test plan for the tickets of the running sprint", "work.read"
            ),
        ),
    ),
    (
        "work.edit",
        (
            Idea("What is late?", "Which tickets are late, and who owns them?", "work.read"),
            Idea(
                "Write a ticket",
                "Create a ticket in PROJECT: what happens, what should happen, and how to see it",
                "work.edit",
                True,
            ),
        ),
    ),
    (
        "app.use",
        (
            Idea("Plan my day", "Look at my calendar and my list, and propose a plan for today"),
            Idea("What changed since yesterday?", "What changed since yesterday that I should know about?"),
            Idea("Write a document", "Write a document about TOPIC for READERS, one page long", write=True),
        ),
    ),
)
SHOWN = 3  # one line on most screens


def ideas(turn: int = 0) -> list[dict]:
    """A few ideas for this person. Whoever does several kinds of work gets one of each, and `turn` brings others on another day."""
    me = access.current()
    alone = me.id == access.LOCAL_PERSON.id  # nobody else is here to have a role
    jobs = [
        [i for i in found if all(map(me.can, i.needs.split()))]
        for right, found in JOBS
        if me.can(right) and not (alone and right == "org.manage")
    ]
    jobs = [found for found in jobs if found]
    first = [found[turn % len(found)] for found in jobs]
    rest = [i for found in jobs for i in found if i not in first]
    return [{"label": i.label, "write" if i.write else "ask": i.text} for i in (first + rest)[:SHOWN]]
