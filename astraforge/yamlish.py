# SPDX-License-Identifier: AGPL-3.0-only
"""Reads the plain part of YAML that catalogue files use: maps, lists, text, quoted text and block text.

Anchors, tags, merge keys and nested one-line maps are refused, because a wrong guess would be worse than an error.
"""

from __future__ import annotations

import json
import re

from .errors import AppError

KEY = re.compile(
    r"""("(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^\s#&*!|>%@`"'\[\]{},?:-][^#]*?|[-?:][^\s#][^#]*?)\s*:(?:\s+(.*))?$"""
)
ITEM = r""""(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^\s,\[\]{}"'&*!:#][^,\[\]{}"':#]*"""
FLOW = re.compile(rf"\[\s*(?:{ITEM})(?:\s*,\s*(?:{ITEM}))*\s*,?\s*\]")
MAX_LINES, MAX_DEPTH = 20000, 20


class NotReadable(AppError):
    pass


def documents(text: str) -> list:
    """Every document in the file, without empty ones."""
    lines: list[tuple[int, str]] = []
    result = []
    source = text.replace("\r\n", "\n").split("\n")
    if len(source) > MAX_LINES:
        raise NotReadable("This file is too long.")
    for number, line in enumerate([*source, "---"], 1):
        if re.match(r"(---|\.\.\.)(\s|$)", line):
            reader = Reader(lines)
            if reader.more():
                result.append(reader.block(reader.indent(), 0))
                if reader.more():
                    reader.fail("is indented in a way that does not fit")
            lines = []
            if line[3:].strip() and not line[3:].strip().startswith("#"):
                raise NotReadable(f"Line {number}: put the content on its own line.")
        else:
            lines.append((number, line))
    return result


class Reader:
    def __init__(self, lines: list[tuple[int, str]]):
        self.lines, self.at = lines, 0

    def fail(self, why: str):
        number = self.lines[min(self.at, len(self.lines) - 1)][0]
        raise NotReadable(f"Line {number} {why}.")

    def more(self) -> bool:
        while self.at < len(self.lines) and (not (text := self.lines[self.at][1].strip()) or text.startswith("#")):
            self.at += 1
        if self.at < len(self.lines) and "\t" in re.match(r"\s*", self.lines[self.at][1])[0]:
            self.fail("starts with a tab, which YAML does not allow")
        return self.at < len(self.lines)

    def indent(self) -> int:
        line = self.lines[self.at][1]
        return len(line) - len(line.lstrip(" "))

    def block(self, indent: int, depth: int):
        if depth > MAX_DEPTH:
            self.fail("is nested too deeply")
        text = self.lines[self.at][1].strip()
        if text == "-" or text.startswith("- "):
            return self.list(indent, depth)
        if KEY.match(text):
            return self.map(indent, depth)
        self.at += 1
        return self.value(text)

    def list(self, indent: int, depth: int) -> list:
        found = []
        while self.more() and self.indent() == indent and re.match(r"-(\s|$)", self.lines[self.at][1].strip()):
            number, line = self.lines[self.at]
            rest = line.strip()[1:]
            inner = rest.strip()
            if not inner or inner.startswith("#"):
                self.at += 1
                found.append(self.block(self.indent(), depth + 1) if self.more() and self.indent() > indent else None)
            elif KEY.match(inner) and inner[0] not in "\"'[" or re.match(r"-\s", inner):
                deeper = indent + 1 + len(rest) - len(rest.lstrip())
                self.lines[self.at] = (number, " " * deeper + inner)  # a map that starts on the line of its dash
                found.append(self.block(deeper, depth + 1))
            else:
                self.at += 1
                found.append(self.scalar(inner, indent))
        return found

    def map(self, indent: int, depth: int) -> dict:
        found: dict = {}
        while self.more() and self.indent() == indent:
            match = KEY.match(self.lines[self.at][1].strip())
            if not match:
                self.fail("is not a name with a value")
            key, rest = self.value(match[1], True), (match[2] or "").strip()
            if key in found or key == "<<":
                self.fail(f"repeats {key}" if key in found else "uses a merge, which is not supported")
            self.at += 1
            if rest and not rest.startswith("#"):
                found[key] = self.scalar(rest, indent)
            elif self.more() and (
                self.indent() > indent
                or self.indent() == indent
                and re.match(r"-(\s|$)", self.lines[self.at][1].strip())
            ):
                found[key] = self.block(self.indent(), depth + 1)
            else:
                found[key] = None
        if self.more() and self.indent() > indent:
            self.fail("is indented in a way that does not fit")
        return found

    def scalar(self, text: str, indent: int):
        if style := re.fullmatch(r"([|>])([+-]?)\s*(?:#.*)?", text):
            taken = []
            while self.at < len(self.lines) and (not self.lines[self.at][1].strip() or self.indent() > indent):
                taken.append(self.lines[self.at][1])
                self.at += 1
            depth = min((len(t) - len(t.lstrip()) for t in taken if t.strip()), default=0)
            body = "\n".join(t[depth:].rstrip() for t in taken).strip("\n")
            return re.sub(r"(?<!\n)\n(?!\n)", " ", body) if style[1] == ">" else body
        value = self.value(text)
        if isinstance(value, str) and text[0] not in "\"'":
            while (
                self.at < len(self.lines)
                and self.lines[self.at][1].strip()
                and self.indent() > indent
                and not self.lines[self.at][1].strip().startswith("#")
            ):
                if KEY.match(self.lines[self.at][1].strip()):
                    self.fail("is indented in a way that does not fit")
                value += (
                    " " + re.split(r"\s#", self.lines[self.at][1].strip())[0]
                )  # plain text that goes on in the next line
                self.at += 1
        return value

    def value(self, text: str, key: bool = False):
        if text[:1] == '"':
            match = re.fullmatch(r'("(?:[^"\\]|\\.)*")\s*(?:#.*)?', text)
            try:
                return json.loads(match[1]) if match else self.fail("has an open quote")
            except ValueError:
                self.fail("has an unknown escape")
        if text[:1] == "'":
            match = re.fullmatch(r"'((?:[^']|'')*)'\s*(?:#.*)?", text)
            return match[1].replace("''", "'") if match else self.fail("has an open quote")
        text = re.split(r"\s+#", text)[0].strip()
        if text in ("[]", "{}"):
            return [] if text == "[]" else {}
        if FLOW.fullmatch(text):
            return [self.value(part) for part in re.findall(ITEM, text[1:-1])]
        if text[:1] in ("&", "*", "!", "%", "@", "`", "[", "{", "|", ">"):
            self.fail("uses a part of YAML that is not supported here")
        if key:
            return text
        if text.lower() in ("", "~", "null"):
            return None
        return {"true": True, "false": False}.get(
            text.lower(), text
        )  # numbers stay text, because versions and codes look like numbers
