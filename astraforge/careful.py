# SPDX-License-Identifier: AGPL-3.0-only
"""Looks for passwords, keys, card numbers and the like before text goes to an AI model or to a team.

It runs on this server and asks nobody. It finds what has a clear form, and with a check digit where there is one. It cannot see
what stands in a picture, and it does not understand meaning. The history gets the kind of a finding and never the value.
"""

from __future__ import annotations

import json
import re

from . import access
from .ai import LEVEL, SENSITIVITY
from .db import Database
from .errors import AppError, Forbidden, NotFound
from .history import log

OFF, WARN, HIDE, BLOCK = ACTIONS = ("off", "warn", "hide", "block")
MASK, MOST_MASKS, WILD = 60, 100, {"#": r"\d", "@": r"[A-Za-z]"}
HIDDEN = re.compile(r"\[[^\[\]\n]{1,80} hidden\]")  # what stands in the place of a value
NOTHING = re.compile(
    r"(?i)example|placeholder|changeme|your[_-]?|x{4,}|\*{3,}|\.{3,}|<[a-z_ -]+>|\$\{|\{\{|\[[a-z ]+ hidden\]"
)


def _luhn(text: str) -> bool:
    digits = [int(c) for c in text if c.isdigit()]
    if not 13 <= len(digits) <= 19 or len(set(digits)) < 2:
        return False
    first, size = "".join(map(str, digits[:6])), len(digits)
    known = (
        first[0] == "4"
        and size in (13, 16, 19)
        or size == 16
        and (
            "51" <= first[:2] <= "55"
            or "2221" <= first[:4] <= "2720"
            or first[:4] == "6011"
            or first[:2] in ("65", "35", "60", "81", "82")
        )
        or size == 15
        and first[:2] in ("34", "37")
        or size == 14
        and first[:2] in ("36", "38", "30")
    )
    return known and sum(d if i % 2 == 0 else d * 2 - 9 * (d > 4) for i, d in enumerate(reversed(digits))) % 10 == 0


def _iban(text: str) -> int:
    """How much of it is an account number. The words behind it may look like a part of it."""
    while text:
        bare = text.replace(" ", "")
        if 15 <= len(bare) <= 34 and int("".join(str(int(c, 36)) for c in bare[4:] + bare[:4])) % 97 == 1:
            return len(text)
        text = text[: text.rfind(" ")] if " " in text else ""
    return 0


# The check digit of the Indian Aadhaar number, by Verhoeff
_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def _verhoeff(text: str) -> bool:
    check = 0
    for i, c in enumerate(reversed([int(c) for c in text if c.isdigit()])):
        check = _D[check][_P[i % 8][c]]
    return check == 0


def _password(value: str) -> bool:
    """A value and not a word about one, and not a name or a call in a program."""
    bare = value.strip("\"'`,;")
    if (
        len(bare) < 6
        or NOTHING.search(bare)
        or re.match(r"[A-Za-z_][\w]*(\.[A-Za-z_]\w*)+(?:[(\[].*)?$|[A-Za-z_]\w*[(\[]", bare)
    ):
        return False
    return (
        any(c.isdigit() for c in bare)
        and any(c.isalpha() for c in bare)
        or value[:1] in "\"'"
        and not bare.isalpha()
        or any(not c.isalnum() and c not in "-_/." for c in bare)
    )


def _always(text: str) -> bool:
    return not NOTHING.search(text)


NAMES = {
    "key": "a private key",
    "token": "an access key or token",
    "password": "a password",
    "card": "a card number",
    "iban": "a bank account number",
    "person": "a national identity number",
}
# kind, pattern, the group that holds the value, and a check of that value
FORMS = (
    (
        "key",
        re.compile(
            r"-----BEGIN (?:[A-Z]{2,12} ){0,2}PRIVATE KEY-----(?:(?:[^-]|-(?!----)){0,20000}-----END (?:[A-Z]{2,12} ){0,2}PRIVATE KEY-----|(?:\s{1,4}[A-Za-z0-9+/=]{20,100}(?!\S)){0,200})"
        ),
        0,
        None,
    ),
    (
        "token",
        re.compile(
            r"\b(?:(?:AKIA|ASIA)[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{60,255}|xox[abprs]-[A-Za-z0-9-]{20,255}|AIza[0-9A-Za-z_-]{35}|glpat-[A-Za-z0-9_-]{20,64}|npm_[A-Za-z0-9]{36}"
            r"|sk-[A-Za-z0-9_-]{20,255}|[sr]k_live_[A-Za-z0-9]{20,255}|eyJ[A-Za-z0-9_-]{10,4000}\.eyJ[A-Za-z0-9_-]{10,8000}\.[A-Za-z0-9_-]{10,2000})"
        ),
        0,
        _always,
    ),
    (
        "token",
        re.compile(r"(?<![\w~.-])[A-Za-z0-9_~.-]{3}\dQ~[A-Za-z0-9_~.-]{31,34}(?![\w~-])"),
        0,
        None,
    ),  # a client secret of Entra ID
    ("token", re.compile(r"(?i)\b(?:AccountKey|SharedAccessKey|sig)=([A-Za-z0-9+/%]{40,120}={0,2})"), 1, None),
    ("password", re.compile(r"(?i)\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@]{1,80}:([^\s/@]{3,200})@"), 1, _always),
    (
        "password",
        re.compile(
            r"(?i)(?:password|passwd|passphrase|passcode|passwort|kennwort|\bpwd|client[_ -]?secret|secret[_ -]?key|api[_ -]?key|access[_ -]?token|\bsecret)[\"'`]?\s{0,3}(?:[:=]|\bis\b:?)\s{0,3}(\"[^\"\n]{6,200}\"|'[^'\n]{6,200}'|[^\s\"'<>]{6,200})"
        ),
        1,
        _password,
    ),
    ("card", re.compile(r"(?<![\w.-])\d(?:[ -]?\d){12,18}(?![\w-]|\.\d)"), 0, _luhn),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b"), 0, _iban),
    (
        "person",
        re.compile(r"(?<![\w-])(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?![\w-])"),
        0,
        None,
    ),  # United States
    ("person", re.compile(r"(?<![\w-])[2-9]\d{3}([ -])\d{4}\1\d{4}(?![\w-]|[ -]\d)"), 0, _verhoeff),  # India, Aadhaar
    ("person", re.compile(r"\b[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z]\b"), 0, None),  # India, PAN
    (
        "person",
        re.compile(r"\b(?!BG|GB|NK|KN|TN|NT|ZZ)[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z] ?\d{2} ?\d{2} ?\d{2} ?[A-D]\b"),
        0,
        None,
    ),  # United Kingdom
)
START = {
    "rules": {
        "key": {"action": HIDE},
        "token": {"action": HIDE},
        "password": {"action": HIDE},
        "card": {"action": WARN},
        "iban": {"action": WARN},
        "person": {"action": WARN},
    },
    "teams": {},
    "own": [],
    "fine": [],
}


class Sensitive(AppError):
    """The person has to look first. With their yes the same request goes on."""

    status = 409

    def __init__(self, message: str, kinds: list[dict]):
        super().__init__(message)
        self.more = {"careful": kinds}


def shape(value: str) -> str:
    """What someone may report without saying the value: each letter becomes @ and each digit #."""
    return re.sub(r"[^@#\s._/+:=-]", "@", re.sub(r"\d", "#", re.sub(r"[^\W\d_]", "@", value)))[:MASK]


def _mask(text) -> str:
    text = " ".join(str(text or "").split())
    if not 4 <= len(text) <= MASK or sum(c in WILD for c in text) < 3:
        raise AppError(
            "A pattern has 4 to 60 characters, and at least three of them are # for a digit or @ for a letter, such as EMP-######."
        )
    return text


def _compiled(mask: str) -> re.Pattern:
    return re.compile(r"(?<![A-Za-z0-9])" + "".join(WILD.get(c, re.escape(c)) for c in mask) + r"(?![A-Za-z0-9])")


def _names(kinds) -> str:
    kinds = list(dict.fromkeys(kinds))
    return kinds[0] if len(kinds) == 1 else ", ".join(kinds[:-1]) + " and " + kinds[-1]


class Careful:
    def __init__(self, db: Database, second=None):
        self.db, self.second = db, second
        if second:
            second.handle("careful", ("app.ai",), lambda item, payload: self.save(payload))

    # -- the rules ----------------------------------------------------------------------
    def rules(self) -> dict:
        saved = json.loads(self.db.setting("careful", "{}"))
        out = {**START, **saved, "rules": {**START["rules"], **saved.get("rules", {})}}
        out["rules"] = {
            k: {"action": r["action"], "upto": r.get("upto", SENSITIVITY[-1])} for k, r in out["rules"].items()
        }
        return out

    def show(self) -> dict:
        rules = self.rules()
        own = {f"own:{o['name']}": o["name"] for o in rules["own"]}
        return {
            "kinds": [
                {
                    "id": k,
                    "name": name[0].upper() + name[1:],
                    **rules["rules"].get(k, {"action": WARN, "upto": SENSITIVITY[-1]}),
                }
                for k, name in {**NAMES, **own}.items()
            ],
            "teams": rules["teams"],
            "own": rules["own"],
            "fine": rules["fine"],
            "levels": list(SENSITIVITY[1:]),
            "actions": list(ACTIONS),
        }

    def save(self, data: dict) -> dict:
        old, new = self.rules(), {"rules": {}, "teams": {}, "own": [], "fine": []}
        for row in _list(data.get("own", old["own"])):
            name = " ".join(str((row or {}).get("name") or "").split())[:60] if isinstance(row, dict) else ""
            if not name:
                raise AppError("Give each pattern of your own a name.")
            if any(o["name"].lower() == name.lower() for o in new["own"]):
                raise AppError(f"There are two patterns with the name {name}.")
            new["own"].append({"name": name, "mask": _mask(row.get("mask"))})
        new["fine"] = list(dict.fromkeys(_mask(m) for m in _list(data.get("fine", old["fine"]))))
        kinds, given = [*NAMES, *(f"own:{o['name']}" for o in new["own"])], data.get("rules", old["rules"])
        for kind in kinds:
            rule = (given.get(kind) if isinstance(given, dict) else None) or old["rules"].get(kind) or {"action": WARN}
            if (
                not isinstance(rule, dict)
                or rule.get("action") not in ACTIONS
                or rule.get("upto", SENSITIVITY[-1]) not in SENSITIVITY[1:]
            ):
                raise AppError("Choose a value from the list.")
            new["rules"][kind] = {"action": rule["action"], "upto": rule.get("upto", SENSITIVITY[-1])}
        teams = data.get("teams", old["teams"])
        known = {t["id"] for t in self.db.rows("SELECT id FROM teams")}
        for team, own in teams.items() if isinstance(teams, dict) else ():
            if team not in known:
                raise NotFound("That team does not exist.")
            if not isinstance(own, dict) or not all(a in ACTIONS for a in own.values()):
                raise AppError("Choose a value from the list.")
            if kept := {k: a for k, a in own.items() if k in kinds and a != OFF}:
                new["teams"][team] = kept
        if weaker := self._weaker(old, new):
            if self.second and (
                waits := self.second.need(
                    "careful", access.EVERYWHERE, "careful", "A weaker check for sensitive data", weaker, new
                )
            ):
                return waits
        self.db.set_setting("careful", json.dumps(new))
        with self.db.write() as db:
            log(
                db,
                "careful.changed",
                "The check for sensitive data",
                before={k: r["action"] for k, r in old["rules"].items()}
                | {"own": len(old["own"]), "allowed": len(old["fine"])},
                after={k: r["action"] for k, r in new["rules"].items()}
                | {"own": len(new["own"]), "allowed": len(new["fine"]), "teams": len(new["teams"])},
            )
        return self.show()

    @staticmethod
    def _weaker(old: dict, new: dict) -> list[str]:
        name = lambda kind: NAMES.get(kind, kind.removeprefix("own:"))
        out = [
            f"{name(k)}: {r['action']} becomes {new['rules'][k]['action'] if k in new['rules'] else 'removed'}"
            for k, r in old["rules"].items()
            if k not in new["rules"]
            and r["action"] != OFF
            or k in new["rules"]
            and ACTIONS.index(new["rules"][k]["action"]) < ACTIONS.index(r["action"])
        ]
        out += [
            f"{name(k)}: checked only for models up to {new['rules'][k]['upto']}"
            for k, r in old["rules"].items()
            if k in new["rules"] and LEVEL[new["rules"][k]["upto"]] < LEVEL[r["upto"]]
        ]
        out += [
            f"A pattern changes: {o['name']}"
            for o in old["own"]
            if any(n["name"] == o["name"] and n["mask"] != o["mask"] for n in new["own"])
        ]
        out += [f"Never a finding: {m}" for m in new["fine"] if m not in old["fine"]]
        return out + ["Rules of a team become weaker"] * any(
            ACTIONS.index(new["teams"].get(t, {}).get(k, OFF)) < ACTIONS.index(a)
            for t, own in old["teams"].items()
            for k, a in own.items()
        )

    def _action(self, rules: dict, kind: str, team: str, level: str | None) -> str:
        """The rule for everyone and the rule of the team. The stricter one counts. A rule for models up to a level leaves out better ones."""
        rule = rules["rules"].get(kind, {"action": WARN, "upto": SENSITIVITY[-1]})
        everyone = rule["action"] if level is None or LEVEL[level] <= LEVEL[rule["upto"]] else OFF
        teams = {team}
        if level is not None:  # text for a model can come from any team that this person looks at now
            mine = access.current().rights
            teams |= rules["teams"].keys() if access.EVERYWHERE in mine else mine.keys()
        return max([everyone, *(rules["teams"].get(t, {}).get(kind, OFF) for t in teams)], key=ACTIONS.index)

    # -- finding ------------------------------------------------------------------------
    def find(self, text: str, rules: dict | None = None) -> list[tuple[int, int, str]]:
        """Where something stands, and what it is. Places never overlap."""
        rules = rules or self.rules()
        fine, found = [_compiled(m) for m in rules["fine"]], []
        forms = [*FORMS, *((f"own:{o['name']}", _compiled(o["mask"]), 0, None) for o in rules["own"])]
        for kind, pattern, group, check in forms:
            for m in pattern.finditer(text):
                start, end = m.span(group)
                good = check(m[group]) if check else True
                if type(good) is int:  # only the first letters belong to it
                    end = start + good
                if (
                    not good
                    or any(f.fullmatch(text, start, end) for f in fine)
                    or any(start < b and a < end for a, b, _ in found)
                ):
                    continue
                found.append((start, end, kind))
        return sorted(found)

    def clean(
        self, text: str, team: str, level: str | None, without: tuple[str, ...] = (), rules: dict | None = None
    ) -> tuple[str, list[str]]:
        """The text without what a rule hides or stops, and the kinds that were hidden."""
        rules = rules or self.rules()
        found = [
            (a, b, k)
            for a, b, k in self.find(text, rules)
            if k not in without and self._action(rules, k, team, level) in (HIDE, BLOCK)
        ]
        for start, end, kind in reversed(found):
            name = NAMES.get(kind, kind.removeprefix("own:"))
            text = f"{text[:start]}[{re.sub(r'^an? ', '', name)} hidden]{text[end:]}"
        return text, list(dict.fromkeys(k for *_, k in found))

    def messages(self, messages: list[dict], team: str, level: str) -> list[dict]:
        """The last check before a model. What a rule hides or stops never gets through, wherever it came from."""
        rules = self.rules()
        return [
            {**m, "content": self.clean(m["content"], team, level, rules=rules)[0]}
            if isinstance(m.get("content"), str)
            else m
            for m in messages
        ]

    def look(self, text: str, team: str, level: str | None, sure: bool, place: str, to: str) -> list[str]:
        """Refuses what a rule stops, and asks the person about the rest. The answer names what was found and may go on."""
        rules, by = self.rules(), {}
        for start, end, kind in self.find(text, rules):
            by.setdefault(self._action(rules, kind, team, level), []).append(
                {"kind": kind, "name": NAMES.get(kind, kind.removeprefix("own:")), "shape": shape(text[start:end])}
            )
        if stopped := by.get(BLOCK):
            with self.db.write() as db:
                log(
                    db,
                    "careful.stopped",
                    place,
                    _names(k["name"] for k in stopped),
                    "" if team in access.NO_TEAM else team,
                )
            raise Forbidden(
                f"This holds {_names(k['name'] for k in stopped)}. A rule of your organization does not let that go to {to}. Take it out and try again."
            )
        if (asked := by.get(WARN)) and not sure:
            raise Sensitive(
                f"This holds {_names(k['name'] for k in asked)}. Look at it before it goes to {to}.", _once(asked)
            )
        return list(dict.fromkeys(k["name"] for action in (WARN, HIDE) for k in by.get(action, ())))

    def share(self, text: str, team: str, sure: bool) -> None:
        """Something of one person that a team will see. What would be hidden from a model has no place there."""
        rules = self.rules()
        never = [
            NAMES.get(k, k.removeprefix("own:"))
            for *_, k in self.find(text, rules)
            if self._action(rules, k, team, None) == HIDE
        ]
        if never:
            raise AppError(f"This holds {_names(never)}. Take it out before you share it.")
        self.look(text, team, None, sure, "Something to share", "your team")

    def wrong(self, kind, form) -> None:
        """Someone says that a finding is none. Only the form of the value is kept, so that the rules can be made better."""
        if kind not in NAMES and not any(kind == f"own:{o['name']}" for o in self.rules()["own"]):
            raise NotFound("That kind does not exist.")
        with self.db.write() as db:
            log(
                db,
                "careful.wrong",
                NAMES.get(kind, str(kind).removeprefix("own:")),
                shape(str(form or "")) or "without a form",
            )


def _list(value) -> list:
    if not isinstance(value, list) or len(value) > MOST_MASKS:
        raise AppError(f"Use up to {MOST_MASKS} patterns.")
    return value


def _once(kinds: list[dict]) -> list[dict]:
    return list({(k["kind"], k["shape"]): k for k in kinds}.values())[:20]
