# SPDX-License-Identifier: AGPL-3.0-only
"""Writes Word, Excel and PDF files, with nothing but what comes with Python.

A document is written in Markdown. Links are written out as text, so that nobody clicks on an address that a model made up. A file
holds no macros, no links to other files and nothing about the person who made it.
"""

from __future__ import annotations

import csv
import io
import re
import time
import zipfile
import zlib
from typing import NamedTuple
from xml.sax.saxutils import escape

from . import sheets
from .errors import AppError
from .web import Response

KINDS = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "md": "text/markdown",
    "csv": "text/csv",
}


# ---- Markdown -----------------------------------------------------------------------------------
class Run(NamedTuple):
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False


class Block(NamedTuple):
    kind: str  # head, text, item, code, quote, table, line
    runs: list = []  # of Run. For a table: rows of cells, each a list of Run
    level: int = 0
    mark: str = ""  # the number of an item in an ordered list


INLINE = re.compile(
    r"(`{1,9})([\s\S]{1,1000}?)\1|\*\*([^*\n]{1,1000})\*\*|(?<![\w*])\*([^*\s][^*\n]{0,1000})\*(?!\w)|\[([^\]\n]{1,300})\]\((https?://[^\s)]{1,2000})\)"
)
ITEM = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$")
RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")


def inline(text: str, bold: bool = False, italic: bool = False) -> list[Run]:
    out, last = [], 0
    for m in INLINE.finditer(text):
        if m.start() > last:
            out.append(Run(text[last : m.start()], bold, italic))
        if m[1]:
            out.append(Run(m[2].strip(), bold, italic, True))
        elif m[3]:
            out += inline(m[3], True, italic)
        elif m[4]:
            out += inline(m[4], bold, True)
        else:
            out.append(Run(m[5] if m[5] == m[6] else f"{m[5]} ({m[6]})", bold, italic))
        last = m.end()
    if last < len(text):
        out.append(Run(text[last:], bold, italic))
    return out


def _cells(line: str) -> list[str]:
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", re.sub(r"^\||\|$", "", line.strip()))]


def read(text: str) -> list[Block]:
    """The same parts of Markdown that the page shows."""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text.replace("\r\n", "\n"))
    lines, out, i = text.split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        fence, title, item = re.match(r"\s*(`{3,}|~{3,})", line), re.match(r"(#{1,6})\s+(.*)$", line), ITEM.match(line)
        if not line.strip():
            i += 1
        elif fence:
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(fence[1]):
                code.append(lines[i])
                i += 1
            i += 1
            out.append(Block("code", [Run("\n".join(code), code=True)]))
        elif title:
            out.append(Block("head", inline(title[2]), len(title[1])))
            i += 1
        elif re.match(r"\s*([-*_])(\s*\1){2,}\s*$", line):
            out.append(Block("line"))
            i += 1
        elif "|" in line and i + 1 < len(lines) and "|" in lines[i + 1] and RULE.match(lines[i + 1]):
            rows, wide = [_cells(line)], len(_cells(line))
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1
            out.append(Block("table", [[inline(c) for c in (r + [""] * wide)[:wide]] for r in rows]))
        elif item:
            words = [item[3]]
            i += 1
            while i < len(lines) and re.match(r"\s{2,}\S", lines[i]) and not ITEM.match(lines[i]):
                words.append(lines[i].strip())
                i += 1
            out.append(
                Block(
                    "item",
                    inline(" ".join(words)),
                    min(5, len(item[1].expandtabs(4)) // 2),
                    item[2] if item[2][0].isdigit() else "",
                )
            )
        elif line.startswith(">"):
            quote = []
            while i < len(lines) and lines[i].startswith(">"):
                quote.append(re.sub(r"^>\s?", "", lines[i]))
                i += 1
            out.append(Block("quote", inline(" ".join(quote))))
        else:
            words = [line]
            i += 1
            while (
                i < len(lines)
                and lines[i].strip()
                and not re.match(r"\s*(`{3,}|~{3,}|#{1,6}\s|>)", lines[i])
                and not ITEM.match(lines[i])
            ):
                words.append(lines[i])
                i += 1
            out.append(Block("text", inline("\n".join(words))))
    return out


def share(wants: list[float], whole: float) -> list[float]:
    """The widths of the columns of a table. A narrow one gets what it needs, and the wide ones share the rest."""
    wide, left, others = [0.0] * len(wants), whole, set(range(len(wants)))
    while small := [c for c in others if wants[c] <= left / len(others)]:
        for c in small:
            wide[c] = wants[c]
        left -= sum(wants[c] for c in small)
        others -= set(small)
    for c in others:
        wide[c] = left / 2 / len(others) + left / 2 * wants[c] / sum(wants[o] for o in others)
    return [w * whole / sum(wide) for w in wide]


# ---- Office files: a zip with XML ------------------------------------------------------------------
def _zip(parts: dict[str, str]) -> bytes:
    """The same content gives the same file. The time of the parts is fixed."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + text)
    return out.getvalue()


def _x(text: str) -> str:
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]", "", text), {'"': "&quot;"})


TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
RELATED = "http://schemas.openxmlformats.org/package/2006/relationships"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _package(main: str, kind: str, title: str, parts: dict[str, tuple[str, str, str]]) -> bytes:
    """`parts` by name: the kind of content, the kind of relation to the main part, and the text."""
    folder = main.split("/")[0]
    base = "application/vnd.openxmlformats-officedocument."
    files = {
        "[Content_Types].xml": f'<Types xmlns="{TYPES}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        + "".join(f'<Override PartName="/{name}" ContentType="{base}{k}+xml"/>' for name, (k, _, _) in parts.items())
        + '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{RELATED}"><Relationship Id="r1" Type="{OFFICE}/officeDocument" Target="{main}"/><Relationship Id="r2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>',
        "docProps/core.xml": '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{_x(title)}</dc:title><dc:creator>AstraForge</dc:creator></cp:coreProperties>",
        f"{folder}/_rels/{main.split('/')[1]}.rels": f'<Relationships xmlns="{RELATED}">'
        + "".join(
            f'<Relationship Id="p{n}" Type="{OFFICE}/{r}" Target="{name.removeprefix(folder + "/")}"/>'
            for n, (name, (_, r, _)) in enumerate(parts.items())
            if r
        )
        + "</Relationships>",
        **{name: text for name, (_, _, text) in parts.items()},
    }
    return _zip(files)


# ---- Word -------------------------------------------------------------------------------------------
WORD = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
HEADS = {
    1: (32, 360),
    2: (26, 300),
    3: (23, 240),
    4: (22, 200),
    5: (22, 160),
    6: (22, 160),
}  # half points, and the space before


def _word_style(
    id_: str, name: str, look: str = "", run: str = "", base: str = "Normal", kind: str = "paragraph"
) -> str:
    return f'<w:style w:type="{kind}" w:styleId="{id_}"{" w:default=%s1%s" % (chr(34), chr(34)) if id_ == "Normal" else ""}><w:name w:val="{name}"/>{"<w:basedOn w:val=%s/>" % (chr(34) + base + chr(34)) if id_ != "Normal" and base else ""}<w:qFormat/>{f"<w:pPr>{look}</w:pPr>" if look else ""}{f"<w:rPr>{run}</w:rPr>" if run else ""}</w:style>'


def _word_styles() -> str:
    font = '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri" w:eastAsia="Calibri"/>'
    heads = "".join(
        _word_style(
            f"Heading{n}",
            f"heading {n}",
            f'<w:keepNext/><w:spacing w:before="{before}" w:after="80"/><w:outlineLvl w:val="{n - 1}"/>',
            f'<w:b/><w:color w:val="1F2A44"/><w:sz w:val="{size}"/>',
        )
        for n, (size, before) in HEADS.items()
    )
    lines = "".join(
        f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="BFC5D2"/>'
        for side in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    return (
        f'<w:styles {WORD}><w:docDefaults><w:rPrDefault><w:rPr>{font}<w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="140" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
        + _word_style("Normal", "Normal")
        + _word_style(
            "Title",
            "Title",
            '<w:spacing w:before="0" w:after="240"/>',
            '<w:b/><w:color w:val="1F2A44"/><w:sz w:val="44"/>',
        )
        + heads
        + _word_style("ListParagraph", "List Paragraph", '<w:spacing w:after="60"/>')
        + _word_style(
            "Quote",
            "Quote",
            '<w:pBdr><w:left w:val="single" w:sz="18" w:space="10" w:color="BFC5D2"/></w:pBdr><w:ind w:left="360"/>',
            "<w:i/>",
        )
        + _word_style(
            "Code",
            "Code",
            '<w:shd w:val="clear" w:color="auto" w:fill="F3F4F7"/><w:spacing w:after="140" w:line="240" w:lineRule="auto"/>',
            '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/><w:sz w:val="19"/>',
        )
        + f'<w:style w:type="table" w:styleId="Grid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>{lines}</w:tblBorders><w:tblCellMar><w:top w:w="60" w:type="dxa"/><w:left w:w="110" w:type="dxa"/><w:bottom w:w="60" w:type="dxa"/><w:right w:w="110" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style></w:styles>'
    )


def _word_runs(runs: list[Run], bold: bool = False) -> str:
    out = []
    for r in runs:
        look = (
            ('<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/>' if r.code else "")
            + ("<w:b/>" if r.bold or bold else "")
            + ("<w:i/>" if r.italic else "")
            + ('<w:sz w:val="20"/>' if r.code else "")
        )
        text = "<w:br/>".join(f'<w:t xml:space="preserve">{_x(part)}</w:t>' for part in r.text.split("\n"))
        out.append(f"<w:r>{f'<w:rPr>{look}</w:rPr>' if look else ''}{text}</w:r>")
    return "".join(out)


def docx(title: str, text: str) -> bytes:
    blocks, body, lists, ordered = (
        read(text),
        [f'<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr>{_word_runs([Run(title)])}</w:p>'],
        0,
        None,
    )
    if (
        blocks
        and blocks[0].kind == "head"
        and "".join(r.text for r in blocks[0].runs).strip().lower() == title.strip().lower()
    ):
        blocks = blocks[1:]  # the title stands there already
    for b in blocks:
        paragraph = lambda style, more="", runs=b.runs: (
            f'<w:p><w:pPr><w:pStyle w:val="{style}"/>{more}</w:pPr>{_word_runs(runs)}</w:p>'
        )
        if b.kind != "item":
            ordered = None
        if b.kind == "head":
            body.append(paragraph(f"Heading{b.level}"))
        elif b.kind == "item":
            if b.mark and ordered is None:
                lists += 1
                ordered = lists
            body.append(
                paragraph(
                    "ListParagraph",
                    f'<w:numPr><w:ilvl w:val="{b.level}"/><w:numId w:val="{1 + ordered if b.mark else 1}"/></w:numPr>',
                )
            )
        elif b.kind == "line":
            body.append(
                '<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="BFC5D2"/></w:pBdr></w:pPr></w:p>'
            )
        elif b.kind == "table":
            wide = [
                int(w)
                for w in share(
                    [
                        max(sum(len(r.text) for r in row[c]) for row in b.runs[:400]) * 105 + 260
                        for c in range(len(b.runs[0]))
                    ],
                    9070,
                )
            ]
            rows = "".join(
                f"<w:tr>{'<w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>' if not n else '<w:trPr><w:cantSplit/></w:trPr>'}"
                + "".join(
                    f'<w:tc><w:tcPr><w:tcW w:w="{wide[c]}" w:type="dxa"/>{"<w:shd w:val=%sclear%s w:color=%sauto%s w:fill=%sEEF0F5%s/>" % ((chr(34),) * 6) if not n else ""}</w:tcPr><w:p><w:pPr><w:spacing w:after="0"/></w:pPr>{_word_runs(cell, not n)}</w:p></w:tc>'
                    for c, cell in enumerate(row)
                )
                + "</w:tr>"
                for n, row in enumerate(b.runs)
            )
            body.append(
                f'<w:tbl><w:tblPr><w:tblStyle w:val="Grid"/><w:tblW w:w="5000" w:type="pct"/></w:tblPr><w:tblGrid>{"".join(f"<w:gridCol w:w=%s{w}%s/>" % (chr(34), chr(34)) for w in wide)}</w:tblGrid>{rows}</w:tbl><w:p><w:pPr><w:spacing w:after="60"/></w:pPr></w:p>'
            )
        else:
            body.append(paragraph({"code": "Code", "quote": "Quote"}.get(b.kind, "Normal")))
    levels = lambda number: "".join(
        f'<w:lvl w:ilvl="{n}"><w:start w:val="1"/><w:numFmt w:val="{"decimal" if number else "bullet"}"/><w:lvlText w:val="{f"%{n + 1}." if number else ("•", "–", "•", "–", "•", "–")[n]}"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="{(n + 1) * 360}" w:hanging="360"/></w:pPr></w:lvl>'
        for n in range(6)
    )
    numbers = (
        f'<w:numbering {WORD}><w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>{levels(False)}</w:abstractNum><w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/>{levels(True)}</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
        + "".join(
            f'<w:num w:numId="{1 + n}"><w:abstractNumId w:val="1"/>'
            + "".join(f'<w:lvlOverride w:ilvl="{i}"><w:startOverride w:val="1"/></w:lvlOverride>' for i in range(6))
            + "</w:num>"
            for n in range(1, lists + 1)
        )
        + "</w:numbering>"
    )
    page = '<w:sectPr><w:footerReference w:type="default" r:id="p3"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1418" w:right="1418" w:bottom="1304" w:left="1418" w:header="709" w:footer="624" w:gutter="0"/></w:sectPr>'
    footer = f'<w:ftr {WORD}><w:p><w:pPr><w:jc w:val="right"/></w:pPr><w:r><w:rPr><w:sz w:val="18"/></w:rPr><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:rPr><w:sz w:val="18"/></w:rPr><w:instrText>PAGE</w:instrText></w:r><w:r><w:rPr><w:sz w:val="18"/></w:rPr><w:fldChar w:fldCharType="end"/></w:r></w:p></w:ftr>'
    base = "wordprocessingml."
    return _package(
        "word/document.xml",
        "docx",
        title,
        {
            "word/document.xml": (
                base + "document.main",
                "",
                f'<w:document {WORD} xmlns:r="{OFFICE}"><w:body>{"".join(body)}{page}</w:body></w:document>',
            ),
            "word/styles.xml": (base + "styles", "styles", _word_styles()),
            "word/numbering.xml": (base + "numbering", "numbering", numbers),
            "word/footer1.xml": (base + "footer", "footer", footer),
        },
    )


# ---- Excel -------------------------------------------------------------------------------------------
def xlsx(title: str, content: dict) -> bytes:
    """Numbers as numbers, texts as texts, and formulas with their result. A text never becomes a formula, also when it starts with =."""
    main, parts, names = "http://schemas.openxmlformats.org/spreadsheetml/2006/main", {}, []
    results = sheets.values(content)
    for n, (sheet, shown) in enumerate(zip(content["sheets"], results), 1):
        rows, wide = [], {}
        head = (
            len(sheet["rows"]) > 1
            and all(isinstance(c, str) and not sheets.is_formula(c) for c in sheet["rows"][0] if c is not None)
            and any(sheet["rows"][0])
        )
        for r, (raw, seen) in enumerate(zip(sheet["rows"], shown["rows"]), 1):
            cells = []
            for c, (given, value) in enumerate(zip(raw, seen)):
                place, look = f"{sheets.letters(c)}{r}", ' s="1"' if head and r == 1 else ""
                wide[c] = max(wide.get(c, 0), min(60, max(len(line) for line in sheets.show(value).split("\n"))))
                formula = f"<f>{_x(given[1:])}</f>" if sheets.is_formula(given) else ""
                if given is None:
                    continue
                if isinstance(value, bool):
                    cells.append(f'<c r="{place}"{look} t="b">{formula}<v>{int(value)}</v></c>')
                elif isinstance(value, (int, float)):
                    cells.append(f'<c r="{place}"{look}>{formula}<v>{value!r}</v></c>')
                elif formula:
                    error = isinstance(value, str) and value in ("#DIV/0!", "#VALUE!", "#NUM!", "#REF!")
                    cells.append(
                        f'<c r="{place}"{look} t="{"e" if error else "str"}">{formula}<v>{_x(sheets.show(value))}</v></c>'
                    )
                else:
                    text = value[1:] if value.startswith("'=") else value
                    look = look or (
                        ' s="3"' if text[:1] in ("=", "+", "-", "@") else ' s="2"' if "\n" in text else ""
                    )  # 3 says that it is a text, also after someone has edited the cell
                    cells.append(
                        f'<c r="{place}"{look} t="inlineStr"><is><t xml:space="preserve">{_x(text)}</t></is></c>'
                    )
            rows.append(f'<row r="{r}">{"".join(cells)}</row>')
        columns = "".join(
            f'<col min="{c + 1}" max="{c + 1}" width="{w + 3}" customWidth="1"/>' for c, w in sorted(wide.items())
        )
        frozen = (
            '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
            if head
            else ""
        )
        parts[f"xl/worksheets/sheet{n}.xml"] = (
            "spreadsheetml.worksheet",
            "worksheet",
            f'<worksheet xmlns="{main}">{frozen}{f"<cols>{columns}</cols>" if columns else ""}<sheetData>{"".join(rows)}</sheetData></worksheet>',
        )
        names.append(f'<sheet name="{_x(sheet["name"])}" sheetId="{n}" r:id="p{n}"/>')
    styles = (
        f'<styleSheet xmlns="{main}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFEEF0F5"/></patternFill></fill></fills>'
        '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="4"><xf xfId="0"/><xf xfId="0" fontId="1" fillId="2" applyFont="1" applyFill="1"/><xf xfId="0" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf><xf xfId="0" quotePrefix="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'
    )
    book = f'<workbook xmlns="{main}" xmlns:r="{OFFICE}"><sheets>{"".join(names)}</sheets><calcPr calcId="0" fullCalcOnLoad="1"/></workbook>'
    return _package(
        "xl/workbook.xml",
        "xlsx",
        title,
        {
            "xl/workbook.xml": ("spreadsheetml.sheet.main", "", book),
            **parts,
            "xl/styles.xml": ("spreadsheetml.styles", "styles", styles),
        },
    )


def as_csv(content: dict) -> bytes:
    """The first sheet. A text that a program could take for a formula gets an apostrophe in front."""
    out = io.StringIO()
    write = csv.writer(out)
    for row in sheets.values(content)[0]["rows"]:
        write.writerow(
            [
                ("'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v) if isinstance(v, str) else sheets.show(v)
                for v in row
            ]
        )
    return ("\ufeff" + out.getvalue()).encode()


# ---- PDF -------------------------------------------------------------------------------------------------
# The widths of the signs 32 to 255 of the two fonts that every reader has, in thousandths of the size
def _widths(text: str) -> list[int]:
    return [int(part.split("x")[0]) for part in text.split() for _ in range(int(part.partition("x")[2] or 1))]


PLAIN = _widths(
    "278x2 355 556x2 889 667 191 333x2 389 584 278 333 278x2 556x10 278x2 584x3 556 1015 667x2 722x2 667 611 778 722 278 500 667 556 833 722 778 667 778 722 667 611 722 667 944 667x2 611 278x3 469 556 333 556x2 500 556x2 278 556x2 222x2 500 222 833 556x4 333 500 278 556 500 722 500x3 334 260 334 584 350 556 350 222 556 333 1000 556x2 333 1000 667 333 1000 350 611 350x2 222x2 333x2 350 556 1000 333 1000 500 333 944 350 500 667 278 333 556x4 260 556 333 737 370 556 584 333 737 333 400 584 333x3 556 537 278 333x2 365 556 834x3 611 667x6 1000 722 667x4 278x4 722x2 778x5 584 778 722x4 667x2 611 556x6 889 500 556x4 278x4 556x7 584 611 556x4 500 556 500"
)
BOLD = _widths(
    "278 333 474 556x2 889 722 238 333x2 389 584 278 333 278x2 556x10 333x2 584x3 611 975 722x4 667 611 778 722 278 556 722 611 833 722 778 667 778 722 667 611 722 667 944 667x2 611 333 278 333 584 556 333 556 611 556 611 556 333 611x2 278x2 556 278 889 611x4 389 556 333 611 556 778 556x2 500 389 280 389 584 350 556 350 278 556 500 1000 556x2 333 1000 667 333 1000 350 611 350x2 278x2 500x2 350 556 1000 333 1000 556 333 944 350 500 667 278 333 556x4 280 556 333 737 370 556 584 333 737 333 400 584 333x3 611 556 278 333x2 365 556 834x3 611 722x6 1000 722 667x4 278x4 722x2 778x5 584 778 722x4 667x2 611 556x6 889 556x5 278x4 611x7 584 611x5 556 611 556"
)
FONTS = {
    (False, False): ("F1", "Helvetica", PLAIN),
    (True, False): ("F2", "Helvetica-Bold", BOLD),
    (False, True): ("F3", "Helvetica-Oblique", PLAIN),
    (True, True): ("F4", "Helvetica-BoldOblique", BOLD),
}
CODE = ("F5", "Courier", [600] * 224)
SWAP = str.maketrans(
    {
        "₹": "Rs ",
        "→": "->",
        "←": "<-",
        "⇒": "=>",
        "≤": "<=",
        "≥": ">=",
        "≠": "!=",
        "≈": "~",
        "−": "-",
        "✓": "yes",
        "✔": "yes",
        "✅": "yes",
        "✗": "no",
        "✘": "no",
        "❌": "no",
        "\u202f": " ",
        "\u2009": " ",
        "\u2011": "-",
        "\u2010": "-",
        "●": "•",
        "▪": "•",
        "☐": "[ ]",
        "☑": "[x]",
        "\ufe0f": None,
        "\u200b": None,
        "\u200d": None,
    }
)
PAGE, EDGE = (595.28, 841.89), 62.0


class Sheet:
    """Lines on pages. The place goes from the top to the bottom, and a new page begins when it is full."""

    def __init__(self):
        self.pages, self.y, self.strange = [[]], PAGE[1] - EDGE, set()

    def room(self, height: float) -> bool:
        """Goes to a new page when this much does not fit. The answer is whether it did."""
        if self.y - height >= EDGE or not self.pages[-1]:
            return False
        self.pages.append([])
        self.y = PAGE[1] - EDGE
        return True

    def raw(self, text: str) -> bytes:
        out = []
        for c in text.translate(SWAP).expandtabs(4):
            try:
                out.append(c.encode("cp1252"))
            except UnicodeEncodeError:
                self.strange.add(c)
        return b"".join(out)

    @staticmethod
    def font(run: Run) -> tuple:
        return CODE if run.code else FONTS[(run.bold, run.italic)]

    def wide(self, run: Run, size: float) -> float:
        widths = self.font(run)[2]
        return sum(widths[c - 32] for c in self.raw(run.text) if c >= 32) * size / 1000

    def lines(self, runs: list[Run], size: float, width: float) -> list[list[tuple[Run, float]]]:
        """Breaks between words, and within a word that is wider than the line."""
        out, line, used = [], [], 0.0
        for run in runs:
            for n, piece in enumerate(run.text.split("\n")):
                if n:
                    out.append(line)
                    line, used = [], 0.0
                for word in re.findall(r" +|[^ ]{1,200}", piece):
                    part = run._replace(text=word)
                    w = self.wide(part, size)
                    if used + w > width and word.strip():
                        if line:
                            out.append(line)
                            line, used = [], 0.0
                        while w > width and len(word) > 1:
                            fit, sofar = 0, 0.0
                            for c in word:
                                sofar += self.wide(run._replace(text=c), size)
                                if sofar > width and fit:
                                    break
                                fit += 1
                            out.append([(run._replace(text=word[:fit]), 0.0)])
                            word = word[fit:]
                            part = run._replace(text=word)
                            w = self.wide(part, size)
                    if word.strip() or line or run.code:
                        line.append((part, w))
                        used += w
        return [*out, line]

    def write(self, line: list, x: float, y: float, size: float, ink: str = "0.12 0.14 0.2") -> None:
        if not line:
            return
        merged = []
        for run, _ in line:
            if merged and merged[-1][1:] == run[1:]:
                merged[-1] = run._replace(text=merged[-1].text + run.text)
            else:
                merged.append(run)
        draw = [f"BT {ink} rg {x:.2f} {y:.2f} Td"]
        for run in merged:
            text = self.raw(run.text).replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
            draw.append(f"/{self.font(run)[0]} {size:g} Tf ({text.decode('latin-1')}) Tj")
        self.pages[-1].append(" ".join(draw) + " ET")

    def box(self, x: float, y: float, w: float, h: float, ink: str) -> None:
        self.pages[-1].append(f"{ink} rg {x:.2f} {y:.2f} {w:.2f} {h:.2f} re f")

    def paragraph(
        self,
        runs: list[Run],
        size: float,
        left: float = 0.0,
        before: float = 0.0,
        after: float = 7.0,
        mark: str = "",
        ink: str = "0.12 0.14 0.2",
        side: bool = False,
    ) -> None:
        step = size * 1.42
        self.y -= before if self.pages[-1] else 0
        for n, line in enumerate(self.lines(runs, size, PAGE[0] - 2 * EDGE - left)):
            self.room(step)
            if side:
                self.box(EDGE + left - 11, self.y - step + 2, 2, step, "0.75 0.77 0.82")
            if mark and not n:
                self.write([(Run(mark), 0)], EDGE + left - (13 if mark in "•–" else 20), self.y - size, size)
            self.write(line, EDGE + left, self.y - size, size, ink)
            self.y -= step
        self.y -= after

    def code(self, text: str) -> None:
        size, step = 8.6, 11.6
        lines = [
            line
            for one in text.split("\n")
            for line in self.lines([Run(one, code=True)], size, PAGE[0] - 2 * EDGE - 16)
        ]
        for line in lines:
            self.room(step)
            self.box(EDGE, self.y - step, PAGE[0] - 2 * EDGE, step + 0.4, "0.95 0.955 0.97")
            self.write(line, EDGE + 8, self.y - size - 0.6, size)
            self.y -= step
        self.y -= 8

    def table(self, rows: list, size: float = 9.2) -> None:
        count, whole, step = len(rows[0]), PAGE[0] - 2 * EDGE, size * 1.35
        rows = [[[r._replace(bold=True) for r in c] if not n else c for c in row] for n, row in enumerate(rows)]
        wants = [max(sum(self.wide(r, size) for r in row[c]) for row in rows[:400]) + 12 for c in range(count)]
        wide = share(wants, whole)

        def draw(row, head: bool) -> None:
            cells = [self.lines(c, size, wide[n] - 10) for n, c in enumerate(row)]
            for part in range(
                0, max(len(c) for c in cells), 50
            ):  # a cell that is higher than a page goes on on the next one
                now = [c[part : part + 50] for c in cells]
                high = max(1, *(len(c) for c in now)) * step + 8
                if self.room(high) and not head:
                    draw(rows[0], True)
                x = EDGE
                if head:
                    self.box(EDGE, self.y - high, whole, high, "0.93 0.94 0.96")
                for n, c in enumerate(now):
                    for k, line in enumerate(c):
                        self.write(line, x + 5, self.y - 4 - size - k * step, size)
                    x += wide[n]
                self.y -= high
                self.box(EDGE, self.y, whole, 0.6, "0.78 0.8 0.85")

        for n, row in enumerate(rows):
            draw(row, not n)
        self.y -= 12


def pdf(title: str, text: str) -> bytes:
    if len(text) > 1_500_000:
        raise AppError("This is too long for a PDF. Save it as Word.")
    sheet, blocks = Sheet(), read(text)
    if (
        blocks
        and blocks[0].kind == "head"
        and "".join(r.text for r in blocks[0].runs).strip().lower() == title.strip().lower()
    ):
        blocks = blocks[1:]
    sheet.paragraph([Run(title, bold=True)], 21, after=12)
    for b in blocks:
        if b.kind == "head":
            size = (16, 13.5, 12, 11, 11, 11)[b.level - 1]
            sheet.room(size * 4)  # a heading does not stand alone at the end of a page
            sheet.paragraph(
                [r._replace(bold=True) for r in b.runs], size, before=(12, 9, 7, 5, 5, 5)[b.level - 1], after=5
            )
        elif b.kind == "item":
            sheet.paragraph(b.runs, 10.5, left=20 + 18 * b.level, after=3, mark=b.mark or "•–"[b.level % 2])
        elif b.kind == "table":
            sheet.y -= 5
            sheet.table(b.runs)
        elif b.kind == "code":
            sheet.code(b.runs[0].text)
        elif b.kind == "line":
            sheet.room(16)
            sheet.box(EDGE, sheet.y - 6, PAGE[0] - 2 * EDGE, 0.8, "0.75 0.77 0.82")
            sheet.y -= 16
        else:
            sheet.paragraph(b.runs, 10.5, left=16 if b.kind == "quote" else 0, side=b.kind == "quote")
    if sheet.strange:
        shown = " ".join(sorted(sheet.strange)[:6])
        raise AppError(
            f"This text has signs that a simple PDF cannot show, such as {shown}. Download it as Word, or press Print and choose “Save as PDF”."
        )
    return _pdf_file(title, sheet)


def _pdf_file(title: str, sheet: Sheet) -> bytes:
    fonts = [*FONTS.values(), CODE]
    first = 4 + len(fonts)
    count, named = len(sheet.pages), (b"\xfe\xff" + title.encode("utf-16-be")).hex()
    objects = [
        "<< /Type /Catalog /Pages 2 0 R /Lang (en) >>",
        f"<< /Type /Pages /Count {count} /Kids [{' '.join(f'{first + 2 * n} 0 R' for n in range(count))}] >>",
        f"<< /Title <{named}> /Producer (AstraForge) /CreationDate (D:{time.strftime('%Y%m%d%H%M%SZ', time.gmtime())}) >>",
        *(f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>" for _, name, _ in fonts),
    ]
    resources = "<< /Font << " + " ".join(f"/{key} {4 + n} 0 R" for n, (key, _, _) in enumerate(fonts)) + " >> >>"
    for n, page in enumerate(sheet.pages, 1):
        number = Run(f"{n} / {count}")
        foot = (
            f"BT 0.4 0.43 0.5 rg {PAGE[0] - EDGE - sheet.wide(number, 8.5):.2f} 34 Td /F1 8.5 Tf ({number.text}) Tj ET"
        )
        body = zlib.compress("\n".join([*page, foot]).encode("latin-1"))
        objects += [
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE[0]} {PAGE[1]}] /Resources {resources} /Contents {first + 2 * n - 1} 0 R >>",
            (len(body), body),
        ]
    out, places = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n"), []
    for n, o in enumerate(objects, 1):
        places.append(len(out))
        out += (
            f"{n} 0 obj\n".encode()
            + (
                o.encode("latin-1")
                if isinstance(o, str)
                else f"<< /Length {o[0]} /Filter /FlateDecode >>\nstream\n".encode() + o[1] + b"\nendstream"
            )
            + b"\nendobj\n"
        )
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode() + b"".join(
        f"{p:010d} 00000 n \n".encode() for p in places
    )
    return bytes(
        out + f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 3 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()
    )


# ---- answers -------------------------------------------------------------------------------------------------
def tables_of(text: str) -> dict | None:
    """The tables of a text as sheets of their own, named after the heading above them."""
    found, head = [], ""
    for b in read(text):
        if b.kind == "head":
            head = "".join(r.text for r in b.runs)
        elif b.kind == "table":
            found.append(
                {
                    "name": head or f"Table {len(found) + 1}",
                    "rows": [["".join(r.text for r in c) for c in row] for row in b.runs],
                }
            )
    if not found:
        return None
    for s in found:
        for row in s["rows"]:
            for n, c in enumerate(row):
                if c[:1] == "=":
                    row[n] = "'" + c  # in a text it was never a formula
    return sheets.check({"sheets": found[: sheets.SHEETS]})


def make(kind: str, title: str, content: dict) -> Response:
    """A file from a document (`text`) or a table (`sheets`)."""
    from urllib.parse import quote

    if kind not in KINDS:
        raise AppError("Choose Word, Excel, PDF, Markdown or CSV.")
    text, table = content.get("text"), content if content.get("sheets") else None
    if kind in ("xlsx", "csv"):
        table = table or tables_of(text or "")
        if not table:
            raise AppError("There is no table in this text, so an Excel file would be empty.")
        data = xlsx(title, table) if kind == "xlsx" else as_csv(table)
    else:
        if text is None:
            text = as_text(table)
        data = (
            docx(title, text)
            if kind == "docx"
            else pdf(title, text)
            if kind == "pdf"
            else f"# {title}\n\n{text}\n".encode()
        )
    name = (" ".join(re.sub(r"[^\w .,()+-]+", " ", title).split()).strip(" .")[:80] or "Document") + "." + kind
    return Response(
        200,
        data,
        KINDS[kind],
        {
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}",
        },
    )


def as_text(content: dict) -> str:
    """A table in Markdown, for Word and PDF."""
    out = []
    for s in sheets.values(content):
        wide = max((len(r) for r in s["rows"]), default=0)
        if not wide:
            continue
        rows = [
            [sheets.show(v).replace("|", "\\|").replace("\n", " ") for v in r] + [""] * (wide - len(r))
            for r in s["rows"]
        ]
        out += [
            *([f"## {s['name']}"] if len(content["sheets"]) > 1 else []),
            "| " + " | ".join(rows[0]) + " |",
            "|" + " --- |" * wide,
            *("| " + " | ".join(r) + " |" for r in rows[1:]),
            "",
        ]
    return "\n".join(out)
