# SPDX-License-Identifier: AGPL-3.0-only
"""Tables with formulas, as people know them from Excel: what may stand in a cell, and what comes out.

A formula can only calculate. It knows the functions below and other cells of the same document. Everything that could reach a file,
a program or the network, such as WEBSERVICE, HYPERLINK or a link to another workbook, is kept as plain text.
"""

from __future__ import annotations

import math
import re

from .errors import AppError

SHEETS, ROWS, COLUMNS, LONGEST = 20, 5000, 60, 8000
TOKEN = re.compile(
    r"""\s*(?:(?P<number>\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+)|"(?P<text>(?:[^"]|"")*)"
    |(?:(?:'(?P<quoted>(?:[^']|'')+)'|(?P<sheet>[A-Za-z_][\w.]*))!)?\$?(?P<column>[A-Za-z]{1,2})\$?(?P<row>[1-9]\d{0,4})(?![\w(])
    |(?P<name>[A-Za-z][A-Za-z0-9.]*)|(?P<sign><>|<=|>=|[-+*/^&=<>%(),:;]))""",
    re.X,
)


class Wrong(Exception):
    """An error value, such as #DIV/0!"""


def letters(column: int) -> str:
    """0 is A."""
    out = ""
    while column >= 0:
        out, column = chr(65 + column % 26) + out, column // 26 - 1
    return out


def column(name: str) -> int:
    number = 0
    for c in name.upper():
        number = number * 26 + ord(c) - 64
    return number - 1


def _number(value) -> float:
    if isinstance(value, bool):
        return float(value)
    if value in (None, ""):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "").strip().removesuffix("%")) / (
            100 if str(value).strip().endswith("%") else 1
        )
    except ValueError:
        raise Wrong("#VALUE!") from None


def _flat(values) -> list:
    return [x for v in values for x in (v if isinstance(v, list) else [v])]


def _numbers(values) -> list[float]:
    """In a range only numbers count. A value that stands in the formula itself has to be one."""
    out = []
    for v in values:
        out += (
            [float(x) for x in v if isinstance(x, (int, float)) and not isinstance(x, bool)]
            if isinstance(v, list)
            else [_number(v)]
        )
    return out


def _fits(value, rule) -> bool:
    """The condition of SUMIF and COUNTIF: a value, or a text such as >10."""
    found = re.match(r"\s*(<>|<=|>=|=|<|>)?\s*(.*)$", str(rule), re.S)
    sign, wanted = found[1] or "=", found[2]
    try:
        a, b = _number(value) if value not in (None, "") else None, float(wanted.replace(",", ""))
    except (Wrong, ValueError):
        a, b = str("" if value is None else value).lower(), wanted.lower()
        if "*" in b or "?" in b:
            same = re.fullmatch(".*".join(re.escape(p).replace(r"\?", ".") for p in b.split("*")), a) is not None
            return same if sign == "=" else not same if sign == "<>" else False
    if a is None:
        return sign == "<>"
    return {"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[sign]


def _some(values: list, work):
    if not values:
        raise Wrong("#DIV/0!")
    return work(values)


def _median(v: list) -> float:
    v = sorted(v)
    return v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2


def _round(value, digits=0) -> float:
    """Half goes away from zero, as in Excel."""
    number, step = _number(value), 10 ** max(-300, min(300, int(_number(digits))))
    return math.copysign(math.floor(abs(number) * step + 0.5 + 1e-9), number) / step


def _sum_if(cells, rule, amounts=None):
    given = _flat([cells])
    return sum(
        float(a)
        for v, a in zip(given, _flat([amounts]) if amounts is not None else given)
        if _fits(v, rule) and isinstance(a, (int, float)) and not isinstance(a, bool)
    )


FUNCTIONS = {
    "SUM": lambda *v: sum(_numbers(v)),
    "AVERAGE": lambda *v: _some(_numbers(v), lambda n: sum(n) / len(n)),
    "MIN": lambda *v: min(_numbers(v), default=0),
    "MAX": lambda *v: max(_numbers(v), default=0),
    "MEDIAN": lambda *v: _some(_numbers(v), _median),
    "COUNT": lambda *v: sum(isinstance(x, (int, float)) and not isinstance(x, bool) for x in _flat(v)),
    "COUNTA": lambda *v: sum(x not in (None, "") for x in _flat(v)),
    "PRODUCT": lambda *v: math.prod(_numbers(v)),
    "ROUND": _round,
    "ABS": lambda v: abs(_number(v)),
    "SQRT": lambda v: math.sqrt(_number(v)),
    "INT": lambda v: math.floor(_number(v)),
    "SUMIF": _sum_if,
    "COUNTIF": lambda cells, rule: sum(_fits(v, rule) for v in _flat([cells])),
    "AVERAGEIF": lambda cells, rule, amounts=None: (
        _sum_if(cells, rule, amounts) / _some([1] * sum(_fits(v, rule) for v in _flat([cells])), len)
    ),
    "AND": lambda *v: all(_number(x) for x in _flat(v)),
    "OR": lambda *v: any(_number(x) for x in _flat(v)),
    "NOT": lambda v: not _number(v),
    "CONCATENATE": lambda *v: "".join(show(x) for x in _flat(v)),
    "CONCAT": lambda *v: "".join(show(x) for x in _flat(v)),
    "LEN": lambda v: len(show(v)),
    "UPPER": lambda v: show(v).upper(),
    "LOWER": lambda v: show(v).lower(),
}
LAZY = ("IF", "IFERROR")


def show(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        return str(int(value)) if value == int(value) and abs(value) < 1e15 else repr(round(value, 10))
    return str(value)


def parse(text: str, names: dict[str, int], here: int):
    """The formula as a tree. ValueError when it is not one that is known here."""
    parts, at = [], 1
    while at < len(text.rstrip()):
        found = TOKEN.match(text, at)
        if not found:
            raise ValueError
        parts.append(found)
        at = found.end()
    place = 0

    def sign() -> str:
        return parts[place]["sign"] or "" if place < len(parts) else ""

    def take(*wanted: str) -> str:
        nonlocal place
        if sign() in wanted and sign():
            place += 1
            return parts[place - 1]["sign"]
        return ""

    def cell(p) -> tuple:
        name = (p["quoted"] or "").replace("''", "'") or p["sheet"]
        sheet = here if name is None else names.get(name.lower())
        if sheet is None:
            raise ValueError
        return sheet, int(p["row"]) - 1, column(p["column"])

    def value(depth: int):
        nonlocal place
        if place >= len(parts) or depth > 40:
            raise ValueError
        if take("-"):
            return ("-1", value(depth + 1))
        if take("+"):
            return value(depth + 1)
        p = parts[place]
        place += 1
        if p["number"]:
            out = ("is", float(p["number"]))
        elif p["text"] is not None:
            out = ("is", p["text"].replace('""', '"'))
        elif p["column"]:
            first = cell(p)
            if take(":"):
                if place >= len(parts) or not parts[place]["column"]:
                    raise ValueError
                last = (first[0], *cell(parts[place])[1:])
                place += 1
                out = (
                    "range",
                    first[0],
                    min(first[1], last[1]),
                    max(first[1], last[1]),
                    min(first[2], last[2]),
                    max(first[2], last[2]),
                )
            else:
                out = ("cell", *first)
        elif p["name"]:
            name = p["name"].upper()
            if name in ("TRUE", "FALSE") and sign() != "(":
                out = ("is", name == "TRUE")
            else:
                if name not in FUNCTIONS and name not in LAZY or not take("("):
                    raise ValueError
                given = []
                if not take(")"):
                    while True:
                        given.append(compare(depth + 1))
                        if take(")"):
                            break
                        if not take(",", ";"):
                            raise ValueError
                out = ("call", name, given)
        elif p["sign"] == "(":
            out = compare(depth + 1)
            if not take(")"):
                raise ValueError
        else:
            raise ValueError
        while take("%"):
            out = ("%", out)
        return out

    def chain(inner, *signs: str):
        def work(depth: int):
            left = inner(depth)
            while found := take(*signs):
                left = (found, left, inner(depth))
            return left

        return work

    compare = chain(chain(chain(chain(chain(value, "^"), "*", "/"), "+", "-"), "&"), "=", "<>", "<", ">", "<=", ">=")
    tree = compare(0)
    if place < len(parts):
        raise ValueError
    return tree


class Book:
    """Calculates the cells of one document. Each cell is worked out once."""

    def __init__(self, sheets: list[dict]):
        self.sheets, self.names, self.done, self.left = (
            sheets,
            {s["name"].lower(): n for n, s in enumerate(sheets)},
            {},
            400_000,
        )

    def raw(self, sheet: int, row: int, col: int):
        rows = self.sheets[sheet]["rows"]
        return rows[row][col] if row < len(rows) and col < len(rows[row]) else None

    def value(self, sheet: int, row: int, col: int, depth: int = 0):
        """The result of a cell. An error is a text that starts with #."""
        raw = self.raw(sheet, row, col)
        if not is_formula(raw):
            return raw
        key = (sheet, row, col)
        if key in self.done:
            if self.done[key] is None:
                raise Wrong("#CYCLE!")
            return self.done[key]
        self.done[key] = None
        try:
            if depth > 150:
                raise Wrong("#DEEP!")
            found = self.work(parse(raw, self.names, sheet), depth + 1)
            found = found[0] if isinstance(found, list) and len(found) == 1 else found
            if (
                isinstance(found, list)
                or isinstance(found, float)
                and not math.isfinite(found)
                or isinstance(found, str)
                and len(found) > LONGEST
            ):
                raise Wrong("#VALUE!")
        except Wrong as exc:
            found = str(exc)
        except (ValueError, TypeError, IndexError):
            found = "#VALUE!"
        except ZeroDivisionError:
            found = "#DIV/0!"
        except OverflowError:
            found = "#NUM!"
        self.done[key] = found
        return found

    def read(self, sheet: int, row: int, col: int, depth: int):
        self.left -= 1
        if self.left < 0:
            raise Wrong("#LONG!")
        found = self.value(sheet, row, col, depth)
        if isinstance(found, str) and found.startswith("#") and is_formula(self.raw(sheet, row, col)):
            raise Wrong(found)
        return found

    def work(self, tree, depth: int):
        kind = tree[0]
        if kind == "is":
            return tree[1]
        if kind == "cell":
            return self.read(*tree[1:], depth)
        if kind == "range":
            _, sheet, top, bottom, left, right = tree
            rows = self.sheets[sheet]["rows"]
            return [
                self.read(sheet, r, c, depth)
                for r in range(top, min(bottom + 1, len(rows)))
                for c in range(left, right + 1)
            ]
        if kind == "call":
            if tree[1] == "IF":
                given = tree[2]
                yes = self.work(given[0], depth)
                yes = bool(_number(yes)) if not isinstance(yes, bool) else yes
                return self.work(given[1], depth) if yes else self.work(given[2], depth) if len(given) > 2 else False
            if tree[1] == "IFERROR":
                try:
                    return self.work(tree[2][0], depth)
                except (Wrong, ZeroDivisionError, ValueError, OverflowError):
                    return self.work(tree[2][1], depth)
            return FUNCTIONS[tree[1]](*(self.work(t, depth) for t in tree[2]))
        one = [self.work(t, depth) for t in tree[1:]]
        one = [v[0] if isinstance(v, list) and len(v) == 1 else v for v in one]
        if any(isinstance(v, list) for v in one):
            raise Wrong("#VALUE!")
        if kind == "-1":
            return -_number(one[0])
        if kind == "%":
            return _number(one[0]) / 100
        a, b = one
        if kind == "&":
            return show(a) + show(b)
        if kind in ("+", "-", "*", "/", "^"):
            a, b = _number(a), _number(b)
            if kind == "^" and (abs(b) > 1000 or a < 0 and b != int(b)):
                raise Wrong("#NUM!")
            return (
                a + b
                if kind == "+"
                else a - b
                if kind == "-"
                else a * b
                if kind == "*"
                else a / b
                if kind == "/"
                else a**b
            )
        a, b = (v.lower() if isinstance(v, str) else v for v in (a, b))
        a, b = (("" if isinstance(o, str) else 0) if v is None else v for v, o in ((a, b), (b, a)))
        if isinstance(a, str) != isinstance(b, str):
            return kind == "<>" if kind in ("=", "<>") else (kind in ("<", "<=")) == isinstance(b, str)
        return {"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[kind]


def is_formula(value) -> bool:
    return isinstance(value, str) and len(value) > 1 and value[0] == "="


def _cell(value):
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) and abs(value) < 1e300 else str(value)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value)).replace("\r\n", "\n")[:LONGEST]
    plain = text.strip()
    if (
        re.fullmatch(r"-?(0|[1-9]\d{0,14})(\.\d{1,10})?", plain) and len(plain) < 17
    ):  # a number that came as text. 007 and long numbers of cards stay as they are
        return float(plain) if "." in plain else int(plain)
    return text or None


def check(content: dict) -> dict:
    """Keeps only what is known here. A formula that is not known becomes text: it starts with an apostrophe then, as in Excel."""
    given = content.get("sheets")
    if not isinstance(given, list):
        given = [{"name": content.get("name") or "Sheet 1", "rows": content.get("rows")}]
    if not 0 < len(given) <= SHEETS:
        raise AppError(f"A table has 1 to {SHEETS} sheets.")
    sheets, names = [], set()
    for n, s in enumerate(given, 1):
        s = s if isinstance(s, dict) else {"rows": s}
        rows = s.get("rows")
        if not isinstance(rows, list) or len(rows) > ROWS:
            raise AppError(f"A sheet is a list of up to {ROWS:,} rows, and each row a list of cells.")
        if rows and all(isinstance(r, dict) for r in rows):  # a list of records becomes a head and its rows
            heads = list(dict.fromkeys(str(k) for r in rows for k in r))
            rows = [heads, *([r.get(k) for k in heads] for r in rows)]
        if any(not isinstance(r, list) or len(r) > COLUMNS for r in rows):
            raise AppError(f"Each row is a list of up to {COLUMNS} cells.")
        name = (
            " ".join(re.sub(r"[\\/?*\[\]:\x00-\x1f]", " ", str(s.get("name") or f"Sheet {n}")).split())
            .strip("' ")[:31]
            .strip()
            or f"Sheet {n}"
        )
        while name.lower() in names:
            name = f"{name[:27]} {len(names) + 1}"
        names.add(name.lower())
        sheets.append({"name": name, "rows": [[_cell(c) for c in r] for r in rows]})
    places = {s["name"].lower(): n for n, s in enumerate(sheets)}
    for n, s in enumerate(sheets):
        for row in s["rows"]:
            for i, c in enumerate(row):
                if is_formula(c):
                    try:
                        parse(c, places, n)
                    except (ValueError, RecursionError):
                        row[i] = "'" + c
    return {"sheets": sheets}


def values(content: dict) -> list[dict]:
    """Every sheet with what its cells show."""
    book = Book(content["sheets"])
    return [
        {"name": s["name"], "rows": [[book.value(n, r, c) for c in range(len(row))] for r, row in enumerate(s["rows"])]}
        for n, s in enumerate(content["sheets"])
    ]


def change(content: dict, cells: dict) -> dict:
    """Puts values into cells that are named like B2 or Costs!B2."""
    sheets = [{"name": s["name"], "rows": [list(r) for r in s["rows"]]} for s in content["sheets"]]
    names = {s["name"].lower(): s for s in sheets}
    for place, value in list(cells.items())[:5000]:
        found = re.fullmatch(r"(?:'?(.+?)'?!)?\$?([A-Za-z]{1,2})\$?([1-9]\d{0,4})", str(place).strip())
        sheet = names.get(found[1].lower()) if found and found[1] else sheets[0] if found else None
        if not sheet or int(found[3]) > ROWS or column(found[2]) >= COLUMNS:
            raise AppError(f"There is no cell {str(place)[:60]}. Name cells like B2 or Costs!B2.")
        row, col = int(found[3]) - 1, column(found[2])
        sheet["rows"] += [[] for _ in range(row + 1 - len(sheet["rows"]))]
        sheet["rows"][row] += [None] * (col + 1 - len(sheet["rows"][row]))
        sheet["rows"][row][col] = value
    return check({"sheets": sheets})


def text(content: dict) -> str:
    """For the AI and for searching: each row with its number, and the formula behind a result."""
    out = []
    for raw, shown in zip(content["sheets"], values(content)):
        out.append(f"## Sheet: {raw['name']}")
        for n, (a, b) in enumerate(zip(raw["rows"], shown["rows"]), 1):
            out.append(
                f"{n}: "
                + " | ".join(" ".join(show(y).split()) + (f" ({x})" if is_formula(x) else "") for x, y in zip(a, b))
            )
    return "\n".join(out)
