# SPDX-License-Identifier: AGPL-3.0-only
"""Reads the text out of PDF, Word, Excel and PowerPoint files.

A file can be broken or made to do harm, so it is never read inside the app. `read` starts this file as a process of its own. That
process gets the bytes and nothing else: no settings, no keys, no database. It has a limit for time and memory, and it runs nothing
that stands in the file. It uses only what comes with Python.
"""

import base64
import io
import json
import os
import re
import struct
import subprocess
import sys
import time
import unicodedata
import zipfile
import zlib
from pathlib import Path
from threading import BoundedSemaphore

LONGEST = 2_000_000  # characters that are kept of one file
SECONDS, MEMORY = 40, 1024 * 1024 * 1024
UNPACKED, PART, PARTS = (
    300_000_000,
    40_000_000,
    10_000,
)  # bytes of all parts that are read, of one part that is read at once, and the number of parts
AT_ONCE = BoundedSemaphore(4)
SLOW = "This file took too long to read, so AstraForge knows only its name."
BROKEN = "This file is damaged or not complete, so its text could not be read."


class Unreadable(Exception):
    """A reason in our own words."""


# ---- in the app ------------------------------------------------------------------------------
def read(kind: str, data: bytes) -> dict:
    """`text`, `pages` and a `note` for the person when something is missing. It never fails: a file that cannot be read has an empty text."""
    nothing = {"text": "", "pages": 0}
    with AT_ONCE:
        try:
            quiet = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
            env = {
                k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "LD_LIBRARY_PATH")
            }  # Python itself needs these to start
            done = subprocess.run(
                [sys.executable, "-I", str(Path(__file__).resolve()), kind],
                input=data,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=SECONDS + 10,
                env=env,
                **quiet,
            )
        except subprocess.TimeoutExpired:
            return {**nothing, "note": SLOW}
        except OSError:
            return {**nothing, "note": "The part of AstraForge that reads files could not start."}
    try:
        found = json.loads(done.stdout)
        return {"text": str(found["text"])[:LONGEST], "pages": int(found["pages"]), "note": str(found["note"])[:300]}
    except (ValueError, KeyError, TypeError):
        return {**nothing, "note": SLOW if done.returncode < 0 else BROKEN}


# ---- in the own process ----------------------------------------------------------------------
class Clock:
    def __init__(self, seconds: float):
        self.ends = time.monotonic() + seconds

    @property
    def over(self) -> bool:
        return time.monotonic() > self.ends


class Package:
    """An Office file: a zip with XML inside. The sizes that it claims are not believed."""

    def __init__(self, data: bytes):
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
        except (zipfile.BadZipFile, ValueError, OSError):
            raise Unreadable(BROKEN) from None
        self.names, self.left = {i.filename.lstrip("/").lower(): i for i in self.zip.infolist()}, UNPACKED
        if len(self.names) > PARTS:
            raise Unreadable("This file has too many parts, so it was not read.")
        if "encryptedpackage" in self.names:
            raise Unreadable("This file is protected with a password, so its text could not be read.")

    def has(self, name: str) -> bool:
        return name.lower() in self.names

    def open(self, name: str, most: int = PART):
        """The bytes of one part, with a hard end."""
        info = self.names.get(name.lower())
        if not info:
            raise Unreadable(BROKEN)
        if info.flag_bits & 1:
            raise Unreadable("This file is protected with a password, so its text could not be read.")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise Unreadable(BROKEN)
        return Limited(self, self.zip.open(info), min(most, self.left))

    def xml(self, name: str):
        """The tree of one part, or None when it is not there."""
        import xml.etree.ElementTree as tree

        if not self.has(name):
            return None
        with self.open(name) as part:
            return tree.parse(Careful(part)).getroot()

    def walk(self, name: str, most: int = UNPACKED):
        """Element by element, for sheets that would not fit into memory."""
        import xml.etree.ElementTree as tree

        with self.open(name, most) as part:
            yield from tree.iterparse(Careful(part), ("start", "end"))


class Limited:
    def __init__(self, package: Package, source, most: int):
        self.package, self.source, self.most = package, source, most

    def read(self, size: int = -1) -> bytes:
        data = self.source.read(min(size, 1 << 20) if size and size > 0 else self.most + 1)
        self.most -= len(data)
        self.package.left -= len(data)
        if self.most < 0:
            raise Unreadable("This file is far larger inside than it looks, so it was not read.")
        return data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.source.close()


class Careful:
    """Looks at the beginning of a part before the parser gets it. A file with its own definitions is refused, because these can grow
    without end or ask for other files. They can only stand before the first element."""

    def __init__(self, source: Limited):
        from xml.parsers import expat

        self.source, self.first, begun = source, b"", []
        look = expat.ParserCreate()
        look.StartDoctypeDeclHandler = self._refuse
        look.StartElementHandler = lambda *_: begun.append(1)
        while not begun:
            piece = source.read(4096)
            if not piece or len(self.first) > 1 << 20:
                raise Unreadable(BROKEN)
            try:
                look.Parse(piece, False)
            except expat.ExpatError:
                raise Unreadable(BROKEN) from None
            self.first += piece

    @staticmethod
    def _refuse(*_):
        raise Unreadable("This file holds definitions that a document does not need, so it was not read.")

    def read(self, size: int = -1) -> bytes:
        given, self.first = self.first, b""
        return given or self.source.read(size)


def _tag(element) -> str:
    return element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else ""


def _get(element, name: str, default: str = "") -> str:
    return next((v for k, v in element.attrib.items() if k.rsplit("}", 1)[-1] == name), default)


def _related(package: Package, part: str) -> dict[str, str]:
    """The other parts that a part names, with their place in the package."""
    folder, name = part.rsplit("/", 1) if "/" in part else ("", part)
    root, found = package.xml(f"{folder}/_rels/{name}.rels"), {}
    for r in root if root is not None else ():
        if _get(r, "TargetMode") == "External":
            continue
        target, steps = _get(r, "Target"), []
        for step in (target if target.startswith("/") else f"{folder}/{target}").split("/"):
            steps = steps[:-1] if step == ".." else steps + [step] if step not in ("", ".") else steps
        found[_get(r, "Id")] = "/".join(steps)
    return found


class Out:
    """Collects text until the limit."""

    def __init__(self):
        self.parts, self.size = [], 0

    def add(self, text: str) -> None:
        self.parts.append(text)
        self.size += len(text) + 1

    @property
    def full(self) -> bool:
        return self.size > LONGEST

    def text(self) -> str:
        return re.sub(r"\n{3,}", "\n\n", "\n".join(self.parts)).strip()


# ---- Word --------------------------------------------------------------------------------------
class Word:
    def __init__(self, package: Package):
        self.package, self.hidden, self.heads = package, False, {}
        styles = package.xml("word/styles.xml")
        for s in styles if styles is not None else ():
            if _tag(s) == "style":
                name = next((_get(c, "val").lower() for c in s if _tag(c) == "name"), "")
                level = re.fullmatch(r"heading ([1-6])", name)
                if level or name == "title":
                    self.heads[_get(s, "styleId")] = int(level[1]) if level else 1

    def run(self, element) -> str:
        """The visible text of a piece. Text that was deleted with tracked changes is not visible."""
        out = []
        for e in element:
            tag = _tag(e)
            if tag == "t":
                out.append(e.text or "")
            elif tag in ("tab", "ptab"):
                out.append("\t")
            elif tag in ("br", "cr"):
                out.append("\n")
            elif tag == "noBreakHyphen":
                out.append("-")
            elif tag == "r":
                look = next((c for c in e if _tag(c) == "rPr"), ())
                if any(_tag(c) == "vanish" and _get(c, "val", "1") not in ("0", "false") for c in look):
                    self.hidden = True
                else:
                    out.append(self.run(e))
            elif tag == "AlternateContent":  # the same picture twice, for new and old versions of Word
                out.append(self.run(e[0]) if len(e) else "")
            elif tag not in ("del", "moveFrom", "pPr", "rPr", "tbl", "p", "instrText", "delText"):
                out.append(self.run(e))
            elif tag == "p":  # a text box
                out.append(self.run(e) + "\n")
        return "".join(out)

    def blocks(self, element, out: Out, clock: Clock) -> None:
        for e in element:
            if out.full or clock.over:
                return
            tag = _tag(e)
            if tag == "p":
                text, look = self.run(e).strip(), next((c for c in e if _tag(c) == "pPr"), ())
                style = next((_get(c, "val") for c in look if _tag(c) == "pStyle"), "")
                level = next(
                    (
                        int(_get(c, "val", "9")) + 1
                        for c in look
                        if _tag(c) == "outlineLvl" and _get(c, "val", "9").isdigit()
                    ),
                    self.heads.get(style, 0),
                )
                if text and 0 < level < 7:
                    out.add("\n" + "#" * level + " " + " ".join(text.split()) + "\n")
                elif text and any(_tag(c) == "numPr" for c in look):
                    depth = next(
                        (
                            int(_get(g, "val", "0") or 0)
                            for c in look
                            if _tag(c) == "numPr"
                            for g in c
                            if _tag(g) == "ilvl" and _get(g, "val", "0").isdigit()
                        ),
                        0,
                    )
                    out.add("  " * min(depth, 8) + "- " + text)
                elif text:
                    out.add(text + "\n")
            elif tag == "tbl":
                self.table(e, out, clock)
            elif tag in ("sdt", "sdtContent", "ins", "moveTo", "customXml", "smartTag"):
                self.blocks(e, out, clock)

    def table(self, element, out: Out, clock: Clock) -> None:
        out.add("")
        for n, row in enumerate(r for r in element.iter() if _tag(r) == "tr"):
            if out.full or clock.over:
                return
            cells = []
            for cell in (c for c in row if _tag(c) == "tc"):
                inner = Out()
                self.blocks(cell, inner, clock)
                cells.append(" ".join(inner.text().split()).replace("|", "/"))
            out.add("| " + " | ".join(cells) + " |")
            if not n:
                out.add("|" + " --- |" * len(cells))
        out.add("")


def _word(data: bytes, clock: Clock) -> dict:
    package, out = Package(data), Out()
    root = package.xml("word/document.xml")
    if root is None:
        raise Unreadable(BROKEN)
    word = Word(package)
    for body in root:
        word.blocks(body, out, clock)
    others = _related(package, "word/document.xml").values()
    for title, part in (
        ("Notes at the foot of the page", "footnotes"),
        ("Notes at the end", "endnotes"),
        ("Comments", "comments"),
        ("Head of the page", "header"),
        ("Foot of the page", "footer"),
    ):
        lines = []
        for name in sorted(n for n in set(others) if re.fullmatch(rf"word/{part}\d*\.xml", n)):
            found = package.xml(name)
            for e in found if found is not None else ():
                inner = Out()
                word.blocks([e] if _tag(e) == "p" else e, inner, clock)
                if inner.text():
                    lines.append(
                        (f"{_get(e, 'author')}: " if part == "comments" else "") + " ".join(inner.text().split())
                    )
        if lines:
            out.add(f"\n{title}:\n" + "\n".join("- " + line for line in dict.fromkeys(lines)))
    return {"text": out.text(), "pages": 0, "note": "Hidden text in this file was left out." if word.hidden else ""}


# ---- Excel ---------------------------------------------------------------------------------------
def _column(reference: str) -> int:
    """A is 0."""
    number = 0
    for c in reference:
        if not "A" <= c <= "Z":
            break
        number = number * 26 + ord(c) - 64
    return number - 1


def _dates(package: Package) -> set[int]:
    """The looks of cells whose number is a day."""
    root, own, found = package.xml("xl/styles.xml"), {}, set()
    for part in root if root is not None else ():
        if _tag(part) == "numFmts":
            own = {_get(f, "numFmtId"): _get(f, "formatCode") for f in part}
        elif _tag(part) == "cellXfs":
            for n, look in enumerate(part):
                kind = _get(look, "numFmtId", "0")
                plain = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", own.get(kind, "")).lower()
                if kind in {*map(str, range(14, 23)), "45", "46", "47"} or re.search(r"[yd]|h+:|:m", plain):
                    found.add(n)
    return found


def _day(value: str, old_mac: bool) -> str:
    import datetime

    try:
        moment = datetime.datetime(1904, 1, 1) if old_mac else datetime.datetime(1899, 12, 30)
        moment += datetime.timedelta(days=float(value))
    except (ValueError, OverflowError):
        return value
    moment += datetime.timedelta(microseconds=500)
    if float(value) < 1:
        return f"{moment:%H:%M:%S}"
    return f"{moment:%Y-%m-%d}" if not float(value) % 1 else f"{moment:%Y-%m-%d %H:%M}"


def _excel(data: bytes, clock: Clock) -> dict:
    package, out, strings, note = Package(data), Out(), [], ""
    book = package.xml("xl/workbook.xml")
    if book is None:
        raise Unreadable(BROKEN)
    if package.has("xl/sharedStrings.xml"):
        text, plain = [], True
        for event, e in package.walk("xl/sharedStrings.xml"):
            tag = _tag(e)
            if tag == "rPh":  # how a Japanese word is spoken
                plain = event == "end"
            elif event == "end" and tag == "t" and plain:
                text.append(e.text or "")
            elif event == "end" and tag == "si":
                strings.append("".join(text))
                text = []
                e.clear()
                if clock.over or len(strings) > 3_000_000:
                    raise Unreadable(SLOW)
    dates, related = _dates(package), _related(package, "xl/workbook.xml")
    old_mac = any(_tag(e) == "workbookPr" and _get(e, "date1904") in ("1", "true") for e in book)
    sheets = [s for part in book if _tag(part) == "sheets" for s in part]
    for sheet in sheets:
        place = related.get(next((v for k, v in sheet.attrib.items() if k.endswith("}id")), ""), "")
        if not package.has(place) or "/worksheets/" not in f"/{place}":
            continue
        out.add(
            f"\n## Sheet: {_get(sheet, 'name')}{' (hidden)' if _get(sheet, 'state') in ('hidden', 'veryHidden') else ''}\n"
        )
        cells: dict[int, str] = {}
        row = 0
        for event, e in package.walk(place):
            tag = _tag(e)
            if event != "end":
                continue
            if tag == "c":
                kind, value, formula = _get(e, "t"), "", ""
                for part in e:
                    if _tag(part) == "v":
                        value = part.text or ""
                    elif _tag(part) == "f":
                        formula = part.text or ""
                    elif _tag(part) == "is":
                        value = "".join(t.text or "" for t in part.iter() if _tag(t) == "t")
                if kind == "s":
                    value = strings[int(value)] if value.isdigit() and int(value) < len(strings) else ""
                elif kind == "b":
                    value = "TRUE" if value == "1" else "FALSE"
                elif not kind or kind == "n":
                    look = _get(e, "s", "0")
                    value = _day(value, old_mac) if value and look.isdigit() and int(look) in dates else _number(value)
                at = _column(_get(e, "r")) if _get(e, "r") else max(cells, default=-1) + 1
                if 0 <= at < 300 and (value or formula):
                    cells[at] = " ".join((value or "=" + formula).split()).replace("|", "/")
            elif tag == "row":
                row = int(_get(e, "r")) if _get(e, "r").isdigit() else row + 1
                if cells:
                    out.add(f"{row}: " + " | ".join(cells.get(n, "") for n in range(max(cells) + 1)))
                cells = {}
                e.clear()
                if out.full or clock.over:
                    note = f"This file is long. AstraForge read it up to row {row} of the sheet {_get(sheet, 'name')}."
                    break
        if note:
            break
    return {"text": out.text(), "pages": len(sheets), "note": note}


def _number(value: str) -> str:
    """0.1 + 0.2 stands as 0.30000000000000004 in the file, and nobody sees it like that."""
    try:
        number = float(value)
    except ValueError:
        return value
    return (
        str(int(number))
        if number == int(number) and abs(number) < 1e15
        else repr(round(number, 10))
        if number == number and abs(number) != float("inf")
        else value
    )


# ---- PowerPoint -------------------------------------------------------------------------------------
def _slides(data: bytes, clock: Clock) -> dict:
    package, out = Package(data), Out()
    show = package.xml("ppt/presentation.xml")
    if show is None:
        raise Unreadable(BROKEN)

    def lines(root):
        for e in root.iter():
            if _tag(e) == "p":
                text = "".join((t.text or "") if _tag(t) == "t" else "\n" if _tag(t) == "br" else "" for t in e.iter())
                if text.strip():
                    yield text.strip()

    related, n = _related(package, "ppt/presentation.xml"), 0
    for entry in (s for part in show if _tag(part) == "sldIdLst" for s in part):
        place = related.get(next((v for k, v in entry.attrib.items() if k.endswith("}id")), ""), "")
        root = package.xml(place)
        if root is None:
            continue
        n += 1
        out.add(f"\n[Slide {n}{', hidden' if _get(root, 'show') == '0' else ''}]\n" + "\n".join(lines(root)))
        for other in _related(package, place).values():
            if "/notesslides/" in f"/{other.lower()}" and (notes := package.xml(other)) is not None:
                said = [t for t in lines(notes) if not t.isdigit()]
                if said:
                    out.add("Notes: " + "\n".join(said))
        if out.full or clock.over:
            return {"text": out.text(), "pages": n, "note": f"This file is long. AstraForge read the first {n} slides."}
    return {"text": out.text(), "pages": n, "note": ""}


# ---- PDF ------------------------------------------------------------------------------------------------
class Ref(int):
    """The number of another object."""


class Name(str):
    """A name, such as /Page, without the line."""


SPACE = b" \t\r\n\f\0"
TOKEN = re.compile(
    rb"[\s\0]*(?:%[^\r\n]*(?:[\r\n][\s\0]*|\Z))*(?:(<<)|(>>)|(\[)|(\])|(\()|<([0-9A-Fa-f\s]*)>|/([^\s\0()<>\[\]{}/%]*)|([+-]?(?:\d+\.?\d*|\.\d+))(?=[\s\0()<>\[\]{}/%]|$)|([^\s\0()<>\[\]{}/%]+)|([{})>]))"
)
REFERENCE = re.compile(rb"[\s\0]+(\d+)[\s\0]+R(?=[\s\0()<>\[\]{}/%]|$)")
ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}


class Reader:
    """Reads values from a piece of a PDF."""

    def __init__(self, data: bytes, at: int = 0):
        self.data, self.at, self.word = data, at, b""

    def text(self) -> bytes:
        """What stands in round brackets. They can be nested."""
        out, depth, data, at = [], 1, self.data, self.at
        while at < len(data):
            found = re.compile(rb"[()\\]").search(data, at)
            if not found:
                break
            out.append(data[at : found.start()])
            at, c = found.end(), found[0]
            if c == b"\\":
                octal = re.compile(rb"[0-7]{1,3}").match(data, at)
                if octal:
                    out.append(bytes([int(octal[0], 8) & 255]))
                    at = octal.end()
                    continue
                after = data[at : at + 1]
                at += 2 if data[at : at + 2] == b"\r\n" else 1
                out.append(b"" if after in (b"\r", b"\n") else ESCAPES.get(after, after))
                continue
            depth += 1 if c == b"(" else -1
            if not depth:
                break
            out.append(c)
        self.at = at
        return b"".join(out)

    def next(self, depth: int = 0):
        """The next value. A word that is no value, such as an operator, stands in `word`."""
        found = TOKEN.match(self.data, self.at)
        if not found:
            self.at = len(self.data)
            raise EOFError
        self.at, self.word = found.end(), b""
        kind = found.lastindex
        if depth > 60:
            raise Unreadable(BROKEN)
        if kind == 1:
            made = {}
            while True:
                key = self.next(depth + 1)
                if self.word == b">>":
                    self.word = b""
                    return made
                value = self.next(depth + 1)
                if self.word == b">>":
                    self.word = b""
                    return made
                if isinstance(key, Name):
                    made[str(key)] = value
        if kind == 3:
            made = []
            while True:
                value = self.next(depth + 1)
                if self.word == b"]":
                    self.word = b""
                    return made
                if not self.word:
                    made.append(value)
        if kind == 5:
            return self.text()
        if kind == 6:
            digits = re.sub(rb"\s", b"", found[6])
            return bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode())
        if kind == 7:
            return Name(re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), found[7]).decode("latin-1"))
        if kind == 8:
            number = found[8]
            if number.isdigit():
                other = REFERENCE.match(self.data, self.at)
                if other:
                    self.at = other.end()
                    return Ref(int(number))
                return int(number)
            return float(number)
        if kind == 9 and found[9] in (b"true", b"false", b"null"):
            return {b"true": True, b"false": False}.get(found[9])
        self.word = found[0].strip(SPACE).rsplit(b"\n", 1)[-1] if kind != 9 else found[9]
        return None


GLYPHS = {
    "space": " ",
    "exclam": "!",
    "quotedbl": '"',
    "numbersign": "#",
    "dollar": "$",
    "percent": "%",
    "ampersand": "&",
    "quotesingle": "'",
    "quoteright": "’",
    "quoteleft": "‘",
    "parenleft": "(",
    "parenright": ")",
    "asterisk": "*",
    "plus": "+",
    "comma": ",",
    "hyphen": "-",
    "minus": "-",
    "period": ".",
    "slash": "/",
    "zero": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "colon": ":",
    "semicolon": ";",
    "less": "<",
    "equal": "=",
    "greater": ">",
    "question": "?",
    "at": "@",
    "bracketleft": "[",
    "backslash": "\\",
    "bracketright": "]",
    "asciicircum": "^",
    "underscore": "_",
    "grave": "`",
    "braceleft": "{",
    "bar": "|",
    "braceright": "}",
    "asciitilde": "~",
    "bullet": "•",
    "endash": "–",
    "emdash": "—",
    "quotedblleft": "“",
    "quotedblright": "”",
    "quotesinglbase": "‚",
    "quotedblbase": "„",
    "ellipsis": "…",
    "fi": "fi",
    "fl": "fl",
    "ff": "ff",
    "ffi": "ffi",
    "ffl": "ffl",
    "germandbls": "ß",
    "ae": "æ",
    "AE": "Æ",
    "oe": "œ",
    "OE": "Œ",
    "oslash": "ø",
    "Oslash": "Ø",
    "dotlessi": "ı",
    "Euro": "€",
    "sterling": "£",
    "yen": "¥",
    "cent": "¢",
    "copyright": "©",
    "registered": "®",
    "trademark": "™",
    "degree": "°",
    "plusminus": "±",
    "multiply": "×",
    "divide": "÷",
    "section": "§",
    "paragraph": "¶",
    "periodcentered": "·",
    "mu": "µ",
    "guillemotleft": "«",
    "guillemotright": "»",
    "exclamdown": "¡",
    "questiondown": "¿",
    "onehalf": "½",
    "onequarter": "¼",
    "threequarters": "¾",
    "nbspace": " ",
    "lessequal": "≤",
    "greaterequal": "≥",
    "notequal": "≠",
    "arrowright": "→",
    "infinity": "∞",
}
ACCENTS = {
    "acute": "\u0301",
    "grave": "\u0300",
    "circumflex": "\u0302",
    "dieresis": "\u0308",
    "tilde": "\u0303",
    "ring": "\u030a",
    "cedilla": "\u0327",
    "caron": "\u030c",
    "macron": "\u0304",
    "breve": "\u0306",
    "ogonek": "\u0328",
    "dotaccent": "\u0307",
    "hungarumlaut": "\u030b",
}


def _glyph(name: str) -> str:
    if len(name) == 1:
        return name
    if name in GLYPHS:
        return GLYPHS[name]
    code = re.fullmatch(r"(?:uni|u)([0-9A-Fa-f]{4,6})", name)
    if code and int(code[1], 16) < 0x110000:
        return chr(int(code[1], 16))
    if name[1:] in ACCENTS:
        return unicodedata.normalize("NFC", name[0] + ACCENTS[name[1:]])
    return GLYPHS.get(name.split(".")[0], "")


class Font:
    def __init__(self, pdf: "Pdf", data: dict):
        self.wide, self.codes, self.widths, self.unknown = data.get("Subtype") == "Type0", {}, {}, False
        self.default, self.bytes = 500.0, 2 if self.wide else 1
        inner = pdf.of((pdf.of(data.get("DescendantFonts")) or [{}])[0]) if self.wide else data
        inner = inner if isinstance(inner, dict) else {}
        if self.wide:
            self.default = _real(pdf.of(inner.get("DW")), 1000.0)
            self._wide_widths(pdf, pdf.of(inner.get("W")))
        else:
            first = pdf.of(data.get("FirstChar"))
            for n, w in enumerate(pdf.of(data.get("Widths")) or []):
                self.widths[(first if isinstance(first, int) else 0) + n] = _real(pdf.of(w), 0.0)
            self._names(pdf, pdf.of(data.get("Encoding")))
        table = pdf.of(data.get("ToUnicode"))
        if isinstance(table, Stream):
            self._table(pdf.content(table))
        elif self.wide:
            self.unknown = True  # the font numbers its signs as it likes, and does not say what they are

    def _wide_widths(self, pdf, given) -> None:
        given, at = given if isinstance(given, list) else [], 0
        while at + 1 < len(given) and len(self.widths) < 70_000:
            first, second = pdf.of(given[at]), pdf.of(given[at + 1])
            if not isinstance(first, int):
                return
            if isinstance(second, list):
                self.widths.update({first + n: _real(pdf.of(w), self.default) for n, w in enumerate(second)})
                at += 2
            else:
                if at + 2 >= len(given) or not isinstance(second, int):
                    return
                self.widths.update(
                    dict.fromkeys(
                        range(first, min(second, first + 70_000) + 1), _real(pdf.of(given[at + 2]), self.default)
                    )
                )
                at += 3

    def _names(self, pdf, encoding) -> None:
        base = (
            encoding
            if isinstance(encoding, str)
            else str(pdf.of(encoding.get("BaseEncoding")) or "")
            if isinstance(encoding, dict)
            else ""
        )
        table = "mac_roman" if base == "MacRomanEncoding" else "cp1252"
        self.codes = {n: bytes([n]).decode(table, "ignore") for n in range(32, 256)}
        if isinstance(encoding, dict):
            at = 0
            for item in pdf.of(encoding.get("Differences")) or []:
                if isinstance(item, Name):
                    self.codes[at] = _glyph(item)
                    at += 1
                elif isinstance(item, int):
                    at = item

    def _table(self, data: bytes) -> None:
        """What each number stands for, as the file says it."""
        sizes = {
            len(m[1].replace(b" ", b"")) // 2
            for part in re.findall(rb"begincodespacerange(.*?)endcodespacerange", data, re.S)
            for m in re.finditer(rb"<([0-9A-Fa-f ]+)>\s*<[0-9A-Fa-f ]+>", part)
        }
        if sizes and self.wide:
            self.bytes = max(1, min(max(sizes), 4))
        sign = lambda raw: raw.decode("utf-16-be", "ignore")
        for part in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
            for code, to in re.findall(rb"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]*)>", part):
                self.codes[int(re.sub(rb"\s", b"", code), 16)] = sign(_hex(to))
        for part in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
            for low, high, to, many in re.findall(
                rb"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]+)>\s*(?:<([0-9A-Fa-f\s]*)>|\[(.*?)\])", part, re.S
            ):
                low, high = int(re.sub(rb"\s", b"", low), 16), int(re.sub(rb"\s", b"", high), 16)
                if many:
                    for n, one in enumerate(re.findall(rb"<([0-9A-Fa-f\s]*)>", many)[:70_000]):
                        self.codes[low + n] = sign(_hex(one))
                elif to and len(self.codes) < 200_000:
                    start = _hex(to)
                    last = int.from_bytes(start[-2:], "big")
                    for n in range(min(high - low, 65_535) + 1):
                        self.codes[low + n] = sign(start[:-2] + ((last + n) & 0xFFFF).to_bytes(2, "big"))

    def read(self, raw: bytes) -> tuple[str, float, int]:
        """The text, its width in thousandths, and how many spaces are in it."""
        step, out, width, spaces = self.bytes, [], 0.0, 0
        for at in range(0, len(raw), step):
            code = int.from_bytes(raw[at : at + step], "big")
            out.append(self.codes.get(code, ""))
            width += self.widths.get(code, self.default)
            spaces += step == 1 and code == 32
        return "".join(out), width, spaces


def _hex(text: bytes) -> bytes:
    digits = re.sub(rb"\s", b"", text)
    return bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode())


def _real(value, default: float = 0.0) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, Ref) else default


class Stream:
    def __init__(self, about: dict, raw: bytes):
        self.about, self.raw = about, raw


def _times(a, b):
    return (
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
        a[4] * b[0] + a[5] * b[2] + b[4],
        a[4] * b[1] + a[5] * b[3] + b[5],
    )


class Pdf:
    OBJECT = re.compile(rb"(?<!\d)(\d{1,9})[\s\0]+\d{1,5}[\s\0]+obj\b")
    STREAM = re.compile(rb"[\s\0]*stream(?:\r\n|\n|\r)")

    def __init__(self, data: bytes, clock: Clock):
        self.data, self.clock, self.objects, self.fonts, self.left = data, clock, {}, {}, UNPACKED
        self.top: dict = {}
        self._collect()

    def _collect(self) -> None:
        """Every object in the order of the file, so that a newer one replaces an older one. The table of places in the file is not believed."""
        at, packed = 0, []
        while found := self.OBJECT.search(self.data, at):
            if self.clock.over:
                raise Unreadable(SLOW)
            reader, at = Reader(self.data, found.end()), found.end()
            try:
                value = reader.next()
            except (EOFError, ValueError, RecursionError):
                continue
            at = max(at, reader.at)
            begins = self.STREAM.match(self.data, at) if isinstance(value, dict) else None
            if begins:
                size, start = value.get("Length"), begins.end()
                end = (
                    start + size
                    if isinstance(size, int)
                    and not isinstance(size, Ref)
                    and re.compile(rb"[\s\0]*endstream").match(self.data, start + size)
                    else self.data.find(b"endstream", start)
                )
                end = end if end >= start else len(self.data)
                value, at = Stream(value, self.data[start:end]), end
                if value.about.get("Type") == "XRef":
                    self.top.update({k: v for k, v in value.about.items() if k in ("Root", "Encrypt")})
                if value.about.get("Type") == "ObjStm":
                    packed.append(value)
            self.objects[int(found[1])] = value
            if len(self.objects) > 2_000_000:
                raise Unreadable(SLOW)
        for found in re.finditer(rb"trailer[\s\0]*(?=<<)", self.data):
            try:
                about = Reader(self.data, found.end()).next()
            except (EOFError, ValueError, RecursionError):
                continue
            if isinstance(about, dict):
                self.top.update({k: v for k, v in about.items() if k in ("Root", "Encrypt")})
        if self.top.get("Encrypt") is not None:
            raise Unreadable(
                "This PDF is protected, so its text could not be read. Save it again without protection, for example by printing it to a new PDF."
            )
        for stream in packed:
            self._unpack(stream)

    def _unpack(self, stream: Stream) -> None:
        data, first = self.content(stream), self.of(stream.about.get("First"))
        if not isinstance(first, int):
            return
        numbers = [int(n) for n in re.findall(rb"\d+", data[:first])]
        for number, place in zip(numbers[::2], numbers[1::2]):
            if self.clock.over:
                raise Unreadable(SLOW)
            try:
                value = Reader(data, first + place).next()
            except (EOFError, ValueError, RecursionError):
                continue
            if not isinstance(self.objects.get(number), Stream):
                self.objects[number] = value

    def of(self, value):
        """Follows a number to its object."""
        for _ in range(20):
            if not isinstance(value, Ref):
                return value
            value = self.objects.get(int(value))
        return None

    # -- filters --------------------------------------------------------------------------------
    def content(self, stream: Stream) -> bytes:
        names, options = self.of(stream.about.get("Filter")), self.of(stream.about.get("DecodeParms"))
        names = [self.of(n) for n in names] if isinstance(names, list) else [names] if names else []
        options = [self.of(o) for o in options] if isinstance(options, list) else [options] * len(names)
        data = stream.raw
        for n, name in enumerate(names[:8]):
            about = options[n] if n < len(options) and isinstance(options[n], dict) else {}
            if name in ("FlateDecode", "Fl"):
                data = self._predict(self._inflate(data), about)
            elif name in ("LZWDecode", "LZW"):
                data = self._predict(self._lzw(data, self.of(about.get("EarlyChange"))), about)
            elif name in ("ASCII85Decode", "A85"):
                body = re.sub(rb"[\s\0]", b"", data).split(b"~>")[0].removeprefix(b"<~")
                try:
                    data = base64.a85decode(body)
                except ValueError:
                    return b""
            elif name in ("ASCIIHexDecode", "AHx"):
                data = _hex(re.sub(rb"[^0-9A-Fa-f]", b"", data.split(b">")[0]))
            elif name in ("RunLengthDecode", "RL"):
                data = self._runs(data)
            else:
                return b""  # a picture
        return data

    def _count(self, size: int) -> None:
        self.left -= size
        if self.left < 0:
            raise Unreadable("This file is far larger inside than it looks, so it was not read.")

    def _inflate(self, data: bytes) -> bytes:
        for skip in (0, 1):  # some files have a line break too much
            work, out = zlib.decompressobj(), b""
            try:
                out = work.decompress(data[skip:], min(PART, self.left) + 1)
            except zlib.error:
                try:  # a damaged end: take what there is
                    work, pieces = zlib.decompressobj(), []
                    for at in range(skip, len(data), 512):
                        pieces.append(work.decompress(data[at : at + 512], PART))
                        self._count(len(pieces[-1]))
                except zlib.error:
                    out = b"".join(pieces)
                if not out:
                    continue
                return out
            if len(out) > PART:
                raise Unreadable("This file is far larger inside than it looks, so it was not read.")
            self._count(len(out))
            return out
        return b""

    def _lzw(self, data: bytes, early) -> bytes:
        early = 0 if early == 0 else 1
        out, size, table, width, last, bits, count = [], 0, None, 9, b"", 0, 0
        for byte in data:
            bits, count = bits << 8 | byte, count + 8
            if count < width:
                continue
            count -= width
            code, bits = bits >> count, bits & (1 << count) - 1
            if code == 256 or table is None:
                table, width, last = [bytes([n]) for n in range(256)] + [b"", b""], 9, b""
                if code == 256:
                    continue
            if code == 257:
                break
            word = table[code] if code < len(table) else last + last[:1]
            out.append(word)
            size += len(word)
            if size > PART:
                raise Unreadable("This file is far larger inside than it looks, so it was not read.")
            if last and len(table) < 4096:
                table.append(last + word[:1])
            last = word
            width = (
                9
                if len(table) + early < 512
                else 10
                if len(table) + early < 1024
                else 11
                if len(table) + early < 2048
                else 12
            )
        self._count(size)
        return b"".join(out)

    @staticmethod
    def _runs(data: bytes) -> bytes:
        out, at = [], 0
        while at < len(data) and data[at] != 128:
            n = data[at]
            out.append(data[at + 1 : at + 2 + n] if n < 128 else data[at + 1 : at + 2] * (257 - n))
            at += 2 + n if n < 128 else 2
        return b"".join(out)

    def _predict(self, data: bytes, about: dict) -> bytes:
        kind = _real(self.of(about.get("Predictor")), 1)
        if kind < 10:
            return data
        colors, bits, columns = (
            int(_real(self.of(about.get(k)), d)) for k, d in (("Colors", 1), ("BitsPerComponent", 8), ("Columns", 1))
        )
        step, wide = max(1, colors * bits // 8), max(1, (colors * bits * columns + 7) // 8)
        if wide > PART:
            return b""
        out, before = bytearray(), bytearray(wide)
        for at in range(0, len(data), wide + 1):
            how, row = data[at], bytearray(data[at + 1 : at + 1 + wide].ljust(wide, b"\0"))
            for i in range(wide):
                left, up, corner = row[i - step] if i >= step else 0, before[i], before[i - step] if i >= step else 0
                if how == 1:
                    row[i] = row[i] + left & 255
                elif how == 2:
                    row[i] = row[i] + up & 255
                elif how == 3:
                    row[i] = row[i] + (left + up) // 2 & 255
                elif how == 4:
                    guess = left + up - corner
                    a, b, c = abs(guess - left), abs(guess - up), abs(guess - corner)
                    row[i] = row[i] + (left if a <= b and a <= c else up if b <= c else corner) & 255
            out += row
            before = row
        return bytes(out)

    # -- pages -----------------------------------------------------------------------------------
    def pages(self) -> list[tuple[dict, dict]]:
        """Each page with the resources that it may have from above."""
        root = self.of(self.top.get("Root"))
        if not isinstance(root, dict) or not self.of(root.get("Pages")):
            root = next((o for o in self.objects.values() if isinstance(o, dict) and o.get("Type") == "Catalog"), {})
        found, seen, stack = [], set(), [(root.get("Pages"), {})]
        while stack and len(found) < 20_000:
            node, resources = stack.pop()
            if isinstance(node, Ref):
                if int(node) in seen:
                    continue
                seen.add(int(node))
            node = self.of(node)
            if not isinstance(node, dict):
                continue
            own = self.of(node.get("Resources"))
            resources = own if isinstance(own, dict) else resources
            kids = self.of(node.get("Kids"))
            if isinstance(kids, list):
                stack += [(k, resources) for k in reversed(kids)]
            else:
                found.append((node, resources))
        return found or [
            (o, self.of(o.get("Resources")) or {})
            for _, o in sorted(self.objects.items())
            if isinstance(o, dict) and o.get("Type") == "Page"
        ]

    def font(self, resources: dict, name: str) -> Font | None:
        fonts = self.of(resources.get("Font"))
        given = fonts.get(name) if isinstance(fonts, dict) else None
        key = int(given) if isinstance(given, Ref) else id(given)
        if key not in self.fonts:
            about = self.of(given)
            self.fonts[key] = Font(self, about) if isinstance(about, dict) else None
        return self.fonts[key]

    def page(self, node: dict, resources: dict) -> tuple[str, bool]:
        """The text of a page, and whether some of it has signs without a meaning."""
        given = self.of(node.get("Contents"))
        parts = [self.of(p) for p in given] if isinstance(given, list) else [given]
        ink = Ink()
        self._draw(
            b"\n".join(self.content(p) for p in parts if isinstance(p, Stream)), resources, ink, (1, 0, 0, 1, 0, 0), 0
        )
        return ink.text(), ink.unknown

    def _draw(self, data: bytes, resources: dict, ink: "Ink", place: tuple, depth: int) -> None:
        reader, given, saved = Reader(data), [], []
        font, size, line, at, lead, chars, words, scale, rise = (
            None,
            1.0,
            place,
            (1, 0, 0, 1, 0, 0),
            0.0,
            0.0,
            0.0,
            1.0,
            0.0,
        )
        start = at
        steps = 0

        def write(raw: bytes) -> None:
            nonlocal at
            if not font or not isinstance(raw, bytes):
                return
            text, width, spaces = font.read(raw)
            ink.unknown |= font.unknown and bool(raw)
            count = len(raw) // font.bytes
            wide = (width / 1000 * size + chars * count + words * spaces) * scale
            here = _times((1, 0, 0, 1, 0, rise), _times(at, line))
            tall = abs(size) * (here[2] ** 2 + here[3] ** 2) ** 0.5
            ink.add(text, here[4], here[5], wide * (here[0] ** 2 + here[1] ** 2) ** 0.5, tall)
            at = _times((1, 0, 0, 1, wide, 0), at)

        while True:
            steps += 1
            if not steps % 2000 and self.clock.over or ink.size > LONGEST:
                return
            try:
                value = reader.next()
            except (EOFError, ValueError, RecursionError):
                return
            word = reader.word
            if not word:
                given.append(value)
                if len(given) > 500:
                    del given[:-20]
                continue
            numbers = [_real(v) for v in given if isinstance(v, (int, float))]
            if word == b"Tj" and given:
                write(given[-1])
            elif word == b"TJ" and given and isinstance(given[-1], list):
                for part in given[-1]:
                    if isinstance(part, bytes):
                        write(part)
                    else:
                        at = _times((1, 0, 0, 1, -_real(part) / 1000 * size * scale, 0), at)
            elif word == b"Tf" and len(given) > 1 and isinstance(given[-2], Name):
                font, size = self.font(resources, given[-2]), _real(given[-1], 1.0)
            elif word in (b"Td", b"TD") and len(numbers) > 1:
                start = at = _times((1, 0, 0, 1, numbers[-2], numbers[-1]), start)
                lead = -numbers[-1] if word == b"TD" else lead
            elif word == b"Tm" and len(numbers) > 5:
                start = at = tuple(numbers[-6:])
            elif word in (b"T*", b"'", b'"'):
                start = at = _times((1, 0, 0, 1, 0, -lead), start)
                if word == b'"' and len(numbers) > 1:
                    words, chars = numbers[-2], numbers[-1]
                if word != b"T*" and given:
                    write(given[-1])
            elif word == b"BT":
                start = at = (1, 0, 0, 1, 0, 0)
            elif word == b"TL" and numbers:
                lead = numbers[-1]
            elif word == b"Tc" and numbers:
                chars = numbers[-1]
            elif word == b"Tw" and numbers:
                words = numbers[-1]
            elif word == b"Tz" and numbers:
                scale = numbers[-1] / 100
            elif word == b"Ts" and numbers:
                rise = numbers[-1]
            elif word == b"q" and len(saved) < 200:
                saved.append((line, font, size, lead, chars, words, scale, rise))
            elif word == b"Q" and saved:
                line, font, size, lead, chars, words, scale, rise = saved.pop()
            elif word == b"cm" and len(numbers) > 5:
                line = _times(tuple(numbers[-6:]), line)
            elif word == b"Do" and given and depth < 8:
                things = self.of(resources.get("XObject"))
                thing = self.of(things.get(str(given[-1]))) if isinstance(things, dict) else None
                if isinstance(thing, Stream) and thing.about.get("Subtype") == "Form":
                    shift, own = self.of(thing.about.get("Matrix")), self.of(thing.about.get("Resources"))
                    shift = (
                        tuple(_real(self.of(v)) for v in shift)
                        if isinstance(shift, list) and len(shift) == 6
                        else (1, 0, 0, 1, 0, 0)
                    )
                    ink.forms += 1
                    if ink.forms < 5000:
                        self._draw(
                            self.content(thing),
                            own if isinstance(own, dict) else resources,
                            ink,
                            _times(shift, line),
                            depth + 1,
                        )
            elif word == b"BI":  # a small picture in the middle of the page
                end = re.compile(rb"[\s\0]EI(?=[\s\0]|$)").search(data, reader.at)
                reader.at = end.end() if end else len(data)
            given.clear()


class Ink:
    """Text with its place on the page. The places say where a line or a word ends, and put a line in order that was drawn in pieces."""

    def __init__(self):
        self.done, self.line, self.size, self.unknown, self.forms = [], [], 0, False, 0

    def add(self, text: str, x: float, y: float, wide: float, tall: float) -> None:
        if not text:
            return
        if self.line:
            high = max(tall, self.line[-1][3], 0.1)
            down = abs(self.line[-1][4] - y)
            if down > high * 0.45:
                self._end()
                self.done.append("\n\n" if down > high * 1.9 else "\n")
        self.line.append((x, x + wide, text, tall, y))
        self.size += len(text)

    def _end(self) -> None:
        if any(b[0] < a[1] - max(a[3], 0.1) / 2 for a, b in zip(self.line, self.line[1:])):
            self.line.sort(key=lambda p: p[0])
        before = None
        for p in self.line:
            if before:
                gap, high = p[0] - before[1], max(p[3], before[3], 0.1)
                self.done.append(
                    "\t"
                    if gap > high * 1.8
                    else " "
                    if gap > high * 0.15 and not p[2][:1].isspace() and not before[2][-1:].isspace()
                    else ""
                )
            self.done.append(p[2])
            before = p
        self.line = []

    def text(self) -> str:
        self._end()
        lines = [re.sub(r"[ \xa0]+", " ", line).strip() for line in "".join(self.done).replace("\0", "").split("\n")]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _pdf(data: bytes, clock: Clock) -> dict:
    pdf, out, unknown, empty, n = Pdf(data, clock), Out(), 0, 0, 0
    pages = pdf.pages()
    for n, (node, resources) in enumerate(pages, 1):
        text, strange = pdf.page(node, resources)
        unknown += strange and len(text) < 20
        empty += not text
        if text:
            out.add(f"\n[Page {n}]\n{text}")
        if (out.full or clock.over) and n < len(pages):
            return {
                "text": out.text(),
                "pages": len(pages),
                "note": f"This file is long. AstraForge read {n} of its {len(pages)} pages.",
            }
    note = ""
    if pages and empty + unknown >= len(pages):
        note = "This PDF holds no readable text. It is probably a scan or a picture."
    elif empty > 0 or unknown:
        note = f"{empty + unknown} of {len(pages)} pages hold no readable text. They are probably pictures."
    elif not pages:
        raise Unreadable(BROKEN)
    return {"text": out.text(), "pages": len(pages), "note": note}


KINDS = {"docx": _word, "xlsx": _excel, "pptx": _slides, "pdf": _pdf}


def work(kind: str, data: bytes, seconds: float = SECONDS) -> dict:
    """What the own process does. A problem becomes a sentence for the person."""
    import xml.etree.ElementTree as tree

    try:
        found = KINDS[kind](data, Clock(seconds))
    except Unreadable as exc:
        return {"text": "", "pages": 0, "note": str(exc)}
    except (
        tree.ParseError,
        zipfile.BadZipFile,
        zlib.error,
        struct.error,
        EOFError,
        OSError,
        ValueError,
        LookupError,
        TypeError,
        AttributeError,
        RecursionError,
        OverflowError,
        ArithmeticError,
        NotImplementedError,
        UnicodeError,
    ):
        return {"text": "", "pages": 0, "note": BROKEN}
    except MemoryError:
        return {"text": "", "pages": 0, "note": "This file is too large to read."}
    text = found["text"].replace("\0", "")
    if len(text) > LONGEST:
        found["note"] = found["note"] or "This file is long, so only its beginning was read."
    return {**found, "text": text[:LONGEST].encode("utf-8", "ignore").decode()}


def _limit() -> None:
    try:
        import resource
    except ImportError:  # Windows. There the app ends the process when it takes too long
        return
    for what, most in (
        (resource.RLIMIT_AS, MEMORY),
        (resource.RLIMIT_CPU, SECONDS + 5),
        (resource.RLIMIT_FSIZE, 0),
        (resource.RLIMIT_CORE, 0),
    ):
        try:
            hard = resource.getrlimit(what)[1]
            resource.setrlimit(what, (most if hard == resource.RLIM_INFINITY else min(most, hard), hard))
        except (ValueError, OSError):  # macOS does not know the limit for memory
            pass


if __name__ == "__main__":
    _limit()
    sys.setrecursionlimit(3000)
    sys.stdout.buffer.write(json.dumps(work(sys.argv[1], sys.stdin.buffer.read())).encode())
