# SPDX-License-Identifier: AGPL-3.0-only
"""Splits what an AI model writes into words for the person and instructions for AstraForge.

A large model writes an instruction on a line of its own, as it was told. A small one adds a sentence behind it, puts it into a
code block, uses the tags it was trained with, or thinks aloud first. All of this is understood here, and a person never sees it.
"""

from __future__ import annotations

import ast
import json
import re

WORDS = ("LOOK", "SHOW", "DO")
LONGEST = 40_000  # characters of one instruction
# at the start of a line in any case, behind the end of a sentence only in capitals, and always with an object right behind it
MARK = re.compile(
    r"(?:^[ \t]*(?:(?:[-*]|\d{1,3}\.)[ \t]*)?[`*]{0,3}(?P<first>(?i:look|show|do))|(?<=[.:!?)] )[`*]{0,3}(?P<within>LOOK|SHOW|DO))[`*]{0,3}[ \t]*(?::[ \t]*)?\n?(?=\{)",
    re.M,
)
CALL = re.compile(r"<(?:tool_call|function_call)>\s*(?=\{)")
BLOCK = re.compile(r"^[ \t]*```[\w-]{0,20}\s*(?=\{)", re.M)
THOUGHT = re.compile(
    r"\A\s*<(think|thinking|thought|reasoning)>.*?(?:</\1>|\Z)|\A(?:(?!<think).)*?</think>[ \t]*(?:\n|\Z)", re.S
)  # some models leave out the first tag
FENCE = re.compile(r"```[\w-]{0,20}\s{0,20}```|``(?!`)")
# the end of an unfinished text that could still become an instruction, a tag or a block of code
MAYBE = re.compile(
    r"""^[ \t]*(?:(?:[-*]|\d{1,3}\.?)[ \t]*)?(?:[`*]{0,3}(?i:l|lo|loo|look|s|sh|sho|show|d|do)[`*]{0,3}[ \t]*(?::[ \t]*)?\n?|[`*]{0,3})\Z
    |(?<=[.:!?)][ ])(?:[`*]{0,3}(?:L|LO|LOO|LOOK|S|SH|SHO|SHOW|D|DO)[`*]{0,3}[ \t]*(?::[ \t]*)?\n?|[`*]{0,3})\Z
    |^[ \t]*`{1,3}[\w-]{0,20}\s*\Z|</?[a-z_]{0,14}>?\s*\Z""",
    re.M | re.X,
)


def _object(text: str, at: int) -> tuple[dict | None, int, bool]:
    """The object that starts here, where it ends, and whether it is complete. Small mistakes, such as single quotes or a comma too much, are forgiven."""
    try:
        found, end = json.JSONDecoder().raw_decode(text, at)
        return (found if isinstance(found, dict) else None), end, True
    except (ValueError, RecursionError):
        pass
    depth, quote, end = 0, "", 0
    for i in range(at, min(len(text), at + LONGEST)):
        c = text[i]
        if quote:
            if c == quote and text[i - 1] != "\\":
                quote = ""
        elif c == '"' or c == "'" and text[i - 1] in " {[:,(":
            quote = c
        elif c in "{[":
            depth += 1
        elif c in "}]":
            depth -= 1
            if not depth:
                end = i + 1
                break
    if not end:  # it was cut off, or a quote is missing: the rest of the line belongs to it
        line = text.find("\n", at)
        return None, line if line > 0 else len(text), False
    part = text[at:end]
    mended = re.sub(r",\s*([}\]])", r"\1", part.translate({0x201C: '"', 0x201D: '"', 0x2018: "'", 0x2019: "'"}))
    for read in (
        json.loads,
        lambda s: ast.literal_eval(
            re.sub(r"\bnull\b", "None", re.sub(r"\btrue\b", "True", re.sub(r"\bfalse\b", "False", s)))
        ),
    ):
        try:
            found = read(mended)
        except (ValueError, SyntaxError, RecursionError, MemoryError, TypeError):
            continue
        if isinstance(found, dict):
            return found, end, True
    return None, end, True


def _kind(data: dict) -> str:
    """What an object without a word in front of it is."""
    return (
        "DO"
        if isinstance(data.get("do"), str)
        else "LOOK"
        if isinstance(data.get("what"), str)
        else "SHOW"
        if isinstance(data.get("tab"), str) or isinstance(data.get("view"), dict)
        else ""
    )


def _called(data: dict) -> tuple[str, dict]:
    """A tool call, as models write it that were trained with tools: a name and its arguments."""
    name, given = str(data.get("name") or ""), data.get("arguments", data.get("parameters"))
    if isinstance(given, str):
        given = _object(given, given.find("{"))[0] if "{" in given else {}
    given = given if isinstance(given, dict) else {}
    if name.upper() in WORDS:
        return name.upper(), given
    if name:
        return ("DO", {"do": name, **given}) if "." in name else ("LOOK", {"what": name, **given})
    return _kind(data) or "LOOK", data


def _next(text: str, at: int) -> tuple[int, int, dict | None, bool] | None:
    """The next place that could be an instruction: where it starts and ends, the instruction if it is one, and whether it is complete."""
    first = min(
        (m for m in (p.search(text, at) for p in (MARK, CALL, BLOCK)) if m), key=lambda m: m.start(), default=None
    )
    if not first:
        return None
    data, end, closed = _object(text, first.end())
    kind = _kind(data or {})
    if first.re is CALL:
        kind, data = _called(data or {})
        behind = re.compile(r"\s*</(?:tool_call|function_call)>").match(text, end)
    elif first.re is BLOCK:
        behind = re.compile(r"\s*```").match(text, end)
        closed = closed and (bool(behind) or not kind or bool(text[end:].strip(" \n`")))
        kind = kind if behind else ""
    else:
        word = first["first"] or first["within"]
        kind = word.upper() if kind or first["first"] and word.isupper() else ""  # “do {” can also be a piece of code
        behind = re.compile(r"[`*]{1,3}(?!\w)").match(text, end)
    if not kind:
        return first.start(), first.end(), None, closed
    return first.start(), behind.end() if behind else end, {**(data or {}), "kind_of_line": kind}, closed


def split(reply: str) -> tuple[str, list[dict]]:
    """The words for the person, and the instructions in their order. Each says in `kind_of_line` what it is."""
    text = THOUGHT.sub("", reply)
    if text.lstrip()[:1] == "{":  # nothing but an object
        data, end, _ = _object(text, text.index("{"))
        if data and _kind(data) and not text[end:].strip():
            return "", [{**data, "kind_of_line": _kind(data)}]
    words, found, at = [], [], 0
    while part := _next(text, at):
        start, end, told, _ = part
        words.append(text[at : start if told else end])
        if told:
            found.append(told)
        at = end
    words.append(text[at:])
    return FENCE.sub("", "".join(words)) if found else text, found


def so_far(reply: str) -> str:
    """What may be shown while the model is still writing. Anything that could turn out to be an instruction waits."""
    text, at = THOUGHT.sub("", reply), 0
    if text.lstrip()[:1] in ("", "{"):
        return ""
    while part := _next(text, at):
        start, at, told, closed = part
        if told or not closed:
            text = text[:start]
            break
    for _ in range(3):  # a word, in a block of code, behind a sentence
        held = MAYBE.search(text)
        text = text[: held.start()] if held else text
    return text


PENDING = re.compile(  # what is no longer true when the person has answered
    r"\b(?:click|press|tap|confirm|confirmation|waits?|waiting|awaiting|approv\w*|your yes|say yes)\b"
    r"|\b(?:not|none|nothing|no)\b[^.!?]{0,80}\b(?:created|changed|done|made|added|started|moved|deleted|closed|imported)\b",
    re.I,
)


def settled(text: str) -> str:
    """The answer without the sentences that ask for a yes, for the time after it. Lists, tables and code stay as they are."""
    lines = []
    for line in text.split("\n"):
        kept = line
        if not re.match(r"\s*(?:[-*|>#`]|\d+\.)", line):
            kept = " ".join(s for s in re.split(r"(?<=[.!?])\s+", line) if not PENDING.search(s))
        if kept.strip() or not line.strip():
            lines.append(kept)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def clean(text: str) -> str:
    """A saved answer without instructions, also one from a version that let them through."""
    said, found = split(text)
    return (
        said.strip() or "This answer held only an instruction for AstraForge. Ask again."
        if found or said != text
        else text
    )
