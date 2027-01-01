# SPDX-License-Identifier: AGPL-3.0-only
"""How the app looks for everyone who has not chosen something else."""

import json

BRAND, OLD_BRAND = "#ff9a3c", "#0e6170"
STYLE = 2  # goes up when the standard look changes


def saved(db) -> dict:
    """The saved look. Someone who never chose a colour or a theme gets the new standard, and every choice stays."""
    look = json.loads(db.setting("appearance", "{}"))
    if look and look.pop("style", 1) < STYLE:
        if look.get("brand") == OLD_BRAND:
            look["brand"] = BRAND
        if look.get("mode") == "system":
            look["mode"] = "dark"
    return look
