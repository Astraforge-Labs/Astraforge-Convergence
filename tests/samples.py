# SPDX-License-Identifier: AGPL-3.0-only
"""Small Office and PDF files that are put together here, so that each test can break one thing in them."""

import io
import zipfile
import zlib

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cf50000003840183f2e6e4350000000049454e44ae426082"
)


def package(**parts) -> bytes:
    """A zip. The names stand with __ for a slash and _x at the end for .xml."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(
                name.replace("__", "/").replace("_rels/", "_rels/").removesuffix("_x")
                + (".xml" if name.endswith("_x") else ".rels" if "_rels" in name else ""),
                text,
            )
    return out.getvalue()


def related(**targets) -> str:
    return (
        "<Relationships>"
        + "".join(f'<Relationship Id="{k}" Target="{v}"/>' for k, v in targets.items())
        + "</Relationships>"
    )


def docx(body: str, **more) -> bytes:
    return package(word__document_x=f"<w:document {W}><w:body>{body}</w:body></w:document>", **more)


def paragraph(text: str, look: str = "", run: str = "") -> str:
    return f"<w:p>{f'<w:pPr>{look}</w:pPr>' if look else ''}<w:r>{f'<w:rPr>{run}</w:rPr>' if run else ''}<w:t>{text}</w:t></w:r></w:p>"


def xlsx(rows: str, strings: str = "", **more) -> bytes:
    return package(
        xl__workbook_x=f'<workbook {S}><sheets><sheet name="Costs" r:id="r1"/></sheets></workbook>',
        **{"xl___rels__workbook.xml": related(r1="worksheets/sheet1.xml")},
        xl__worksheets__sheet1_x=f"<worksheet {S}><sheetData>{rows}</sheetData></worksheet>",
        xl__sharedStrings_x=f"<sst {S}>{strings}</sst>",
        **more,
    )


def pptx(*slides: str) -> bytes:
    names = {f"r{n}": f"slides/slide{n}.xml" for n in range(1, len(slides) + 1)}
    return package(
        ppt__presentation_x=f"<p:presentation {P}><p:sldIdLst>{''.join('<p:sldId r:id=%r/>' % k for k in names)}</p:sldIdLst></p:presentation>",
        **{"ppt___rels__presentation.xml": related(**names)},
        **{
            f"ppt__slides__slide{n}_x": f"<p:sld {P}><a:p><a:r><a:t>{t}</a:t></a:r></a:p></p:sld>"
            for n, t in enumerate(slides, 1)
        },
    )


def pdf(*pages: str, top: str = "", packed: bool = False) -> bytes:
    """Pages with simple text, or with their own drawing orders when the text starts with BT."""
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(f'{4 + 2 * n} 0 R' for n in range(len(pages)))}] /Resources << /Font << /F1 3 0 R >> >> >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out = b"%PDF-1.7\n"
    for n, text in enumerate(pages):
        draw = (
            text
            if text.startswith("BT") or not text
            else "BT /F1 12 Tf 72 720 Td 14 TL "
            + " ".join(
                "(" + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj T*"
                for line in text.split("\n")
            )
            + " ET"
        )
        raw = draw.encode("cp1252")
        body = zlib.compress(raw) if packed else raw
        objects += [
            f"<< /Type /Page /Parent 2 0 R /Contents {5 + 2 * n} 0 R >>",
            (f"<< /Length {len(body)}{' /Filter /FlateDecode' if packed else ''} >>\nstream\n", body, "\nendstream"),
        ]
    for number, o in enumerate(objects, 1):
        inner = b"".join(
            p if isinstance(p, bytes) else p.encode("cp1252") for p in (o if isinstance(o, tuple) else (o,))
        )
        out += f"{number} 0 obj\n".encode() + inner + b"\nendobj\n"
    return out + f"trailer << /Root 1 0 R {top} >>\n%%EOF".encode()
