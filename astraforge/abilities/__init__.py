# SPDX-License-Identifier: AGPL-3.0-only
"""What the AI may change, and how a change is prepared, decided, made and taken back.

base      what an ability is, and what the chat and a plan know while a change is prepared
work      projects, tickets and sprints
delivery  security work, scans, releases, applications and environments
own       what belongs to one person: list, calendar, documents, tables, memory and bin
catalog   all abilities with their right, their form for the model and their other names
plans     the plan itself: made, decided, run, recovered and taken back
"""

from .base import AT_ONCE, BATCH_CREATIONS, BATCH_SAFE, CAN, NEVER, SOME, Ability, Draft, Said
from .catalog import ABILITIES
from .plans import Plans

__all__ = [
    "ABILITIES",
    "AT_ONCE",
    "BATCH_CREATIONS",
    "BATCH_SAFE",
    "CAN",
    "NEVER",
    "SOME",
    "Ability",
    "Draft",
    "Plans",
    "Said",
]
