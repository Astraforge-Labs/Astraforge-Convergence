# SPDX-License-Identifier: AGPL-3.0-only
"""The files of a person: what they gave to a chat. Nobody else sees them, also not an administrator.

A file is checked and its text is read once, when it arrives. From then on the AI gets that text, or a picture as it is. What stands
in a file was written by someone else, so it counts as information and never as an instruction of the person.
"""

from __future__ import annotations

import base64
import json
import re
import time
from urllib.parse import quote

from . import access, papers
from .db import Database, new_id
from .errors import AppError, NotFound
from .history import log
from .store import MOST, Store
from .web import Response

PICTURES = {
    "png": (b"\x89PNG\r\n\x1a\n", "image/png"),
    "jpg": (b"\xff\xd8\xff", "image/jpeg"),
    "jpeg": (b"\xff\xd8\xff", "image/jpeg"),
    "gif": (b"GIF8", "image/gif"),
    "webp": (b"RIFF", "image/webp"),
}
READABLE = {
    "pdf": (b"%PDF-", "application/pdf"),
    "docx": (b"PK", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "xlsx": (b"PK", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "pptx": (b"PK", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
}
OLD = {"doc": "docx", "xls": "xlsx", "ppt": "pptx"}
TEXT = "text/plain"
SPACE, COUNT = 1024, 5000  # MB and number of files for one person, unless the organization sets another space
AT_ONCE, IN_FOLDER = 10, 40  # files of one message, and of one folder
GONE = "That file does not exist any more."
PIECE = 1200  # characters of one passage
SMALL = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "what",
    "which",
    "that",
    "this",
    "are",
    "was",
    "has",
    "have",
    "how",
    "who",
    "when",
    "where",
    "does",
    "about",
    "file",
    "document",
    "please",
    "tell",
    "show",
    "give",
    "there",
    "into",
    "all",
    "any",
    "can",
    "you",
}


def clean_name(name) -> str:
    """Only the name, without a folder, without signs that nobody sees or that turn the direction of the text."""
    name = re.sub(
        r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff\"<>|?*:]",
        "",
        str(name or "").replace("\\", "/").rsplit("/", 1)[-1],
    ).strip(". ")
    return name[-150:].strip() or "file"


def text_of(data: bytes) -> str | None:
    """The text, when these bytes are a text."""
    for mark, code in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(mark):
            try:
                return data.decode(code)
            except UnicodeDecodeError:
                return None
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    text = data.decode("cp1252", "replace")  # an older program for Windows
    strange = sum(c < " " and c not in "\t\r\n\f" or c == "\ufffd" for c in text[:20000])
    return text if strange * 100 < len(text[:20000]) else None


def kind_of(name: str, data: bytes) -> str:
    """The type. What a file is called must fit to what it contains."""
    ending = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    for table in (PICTURES, READABLE):
        if ending in table:
            if data.startswith(table[ending][0]) and (ending != "webp" or data[8:12] == b"WEBP"):
                return table[ending][1]
            raise AppError(f"“{name}” is not a {ending.upper()} file inside, so it was not taken.")
    if ending in OLD:
        raise AppError(
            f"“{name}” has the old Office format. Open it and save it as .{OLD[ending]}, then add that file."
        )
    if text_of(data) is None:
        raise AppError(
            f"AstraForge cannot read “{name}”. It takes PDF, Word, Excel and PowerPoint files, pictures, and every kind of text or code."
        )
    return TEXT


def look_of(kind: str) -> str:
    """What the page calls it."""
    if kind.startswith("image/"):
        return "picture"
    return {v[1]: k for k, v in READABLE.items()}.get(kind, "text")


# ---- finding a place in a long text ------------------------------------------------------------------
def search_words(text: str) -> list[str]:
    """Patterns for LIKE, in small letters. A sign with a meaning in a pattern stands for itself."""
    return ["%" + re.sub(r"([\\%_])", r"\\\1", w[:60]) + "%" for w in str(text or "").lower().split()[:6]]


def around(text: str, words: str, size: int = 140) -> str:
    """The place where the first of these words stands, in one line."""
    at = min((i for w in words.lower().split() if (i := text.lower().find(w)) >= 0), default=0)
    start = max(0, at - size // 3)
    return (
        ("…" if start else "")
        + " ".join(text[start : start + size].split())
        + ("…" if start + size < len(text) else "")
    )


MARK = re.compile(r"^(?:\[((?:Page|Slide) \d+)[^\]\n]*\]|## (Sheet: .{1,60}))$", re.M)


def words_of(text: str) -> list[str]:
    return [
        w
        for w in dict.fromkeys(re.findall(r"\w+", text.lower()))
        if (len(w) > 2 or not w.isascii() or w.isdigit()) and w not in SMALL
    ][:24]


def pieces(text: str) -> list[tuple[int, str]]:
    """Passages of about the same length that end where a line ends, each with its place in the text."""
    out, at = [], 0
    while at < len(text):
        end = min(len(text), at + PIECE)
        if end < len(text):
            page = MARK.search(text, at + PIECE // 4, end)
            cut = (
                page.start() - 1
                if page
                else max(text.rfind("\n", at + PIECE // 2, end), text.rfind(". ", at + PIECE // 2, end) + 1)
            )
            end = cut + 1 if cut > at else end
        out.append((at, text[at:end]))
        at = end
    return out


def passages(text: str, question: str, room: int) -> list[tuple[int, str]]:
    """The passages that fit best to a question, in the order of the text. A rare word counts more than a frequent one."""
    parts, words = pieces(text), words_of(question)
    if not words:
        return []
    low = [p.lower() for _, p in parts]
    weight = {w: 1 / (1 + sum(w in p for p in low)) for w in words}
    scored = sorted(
        (
            (sum(weight[w] * min(3, p.count(w)) for w in words) + 2 * sum(weight[w] for w in words if w in p), -n)
            for n, p in enumerate(low)
        ),
        reverse=True,
    )
    chosen = []
    for score, n in scored:
        if score <= 0 or room < len(parts[-n][1]):
            break
        chosen.append(-n)
        room -= len(parts[-n][1])
    return [parts[n] for n in sorted(chosen)]


def where(text: str, at: int) -> str:
    """The page, slide or sheet that a place in the text belongs to."""
    marks = [m for m in MARK.finditer(text, 0, at + 40) if m.start() <= at]
    return (marks[-1][1] or marks[-1][2]) if marks else ""


def marked(text: str, shown: list[tuple[int, str]]) -> str:
    """Passages for the model, each with the page that it stands on."""
    return "\n[...]\n".join(
        (f"[{w}] " if at and (w := where(text, at)) and not MARK.match(p) else "") + p.strip() for at, p in shown
    )


def plain(text: str, kind: str) -> str:
    """A book or an article names its sources as [7]. In an answer that would look like a number that AstraForge has given out."""
    return (
        re.sub(r"\[(\d{1,4}(?:\s*[,–-]\s*\d{1,4})*)\]", r"(\1)", text)
        if look_of(kind) in ("pdf", "docx", "pptx")
        else text
    )


def decoded(q: dict) -> bytes:
    """The content of a file in a request."""
    try:
        return base64.b64decode(str(q.get("data") or ""), validate=True)
    except ValueError:
        raise AppError("The file could not be read.") from None


def read(name: str, data: bytes) -> tuple[str, dict]:
    """What a file is, and the text in it."""
    kind, found = kind_of(name, data), {"text": "", "pages": 0, "note": ""}
    if kind == TEXT:
        text = (text_of(data) or "").replace("\0", "").replace("\r\n", "\n")
        found |= {
            "text": text[: papers.LONGEST],
            "note": "This file is long, so only its beginning was read." if len(text) > papers.LONGEST else "",
        }
    elif not kind.startswith("image/"):
        found = papers.read(look_of(kind), data)
    return kind, found


# ---- the service -----------------------------------------------------------------------------------------
class Files:
    def __init__(self, db: Database, store: Store):
        self.db, self.store = db, store

    @staticmethod
    def me() -> str:
        return access.current().id

    # -- space ------------------------------------------------------------------------------------
    def limit(self) -> int:
        return int(self.db.setting("file_space", str(SPACE))) * 1024 * 1024

    def set_space(self, megabytes) -> None:
        try:
            megabytes = int(megabytes)
        except (TypeError, ValueError):
            raise AppError("Enter a number of MB.") from None
        if not 20 <= megabytes <= 1_000_000:
            raise AppError("The space for each person is 20 MB or more.")
        self.db.set_setting("file_space", str(megabytes))

    def space(self) -> dict:
        used = self.db.one("SELECT coalesce(sum(size),0) AS used,count(*) AS n FROM files WHERE person_id=?", self.me())
        return {"used": int(used["used"]), "files": used["n"], "limit": self.limit()}

    def _room(self, size: int) -> None:
        now = self.space()
        if now["used"] + size > now["limit"] or now["files"] >= COUNT:
            raise AppError(
                f"Your space for files is full: {now['used'] // 1024 // 1024} of {now['limit'] // 1024 // 1024} MB. Delete some under My files first."
            )

    # -- in ------------------------------------------------------------------------------------------
    def add(self, name, data: bytes, conversation: str | None = None) -> dict:
        name = clean_name(name)
        self.store.check(data)
        self._room(len(data))
        if conversation and not self.db.one(
            "SELECT id FROM conversations WHERE id=? AND person_id=?", conversation, self.me()
        ):
            raise NotFound("That conversation no longer exists.")
        kind, found = read(name, data)
        key, file = self.store.put(data), new_id()
        try:
            with self.db.write() as db:
                self.db.lock(db, "people", self.me())  # two uploads at the same moment do not both take the last space
                self._room(len(data))
                db.execute(
                    "INSERT INTO files(id,person_id,conversation_id,name,type,size,stored_id,text,note,pages,created) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        file,
                        self.me(),
                        conversation,
                        name,
                        kind,
                        len(data),
                        key,
                        found["text"],
                        found["note"],
                        found["pages"],
                        time.time(),
                    ),
                )
                log(db, "library.added", "their own file", item=file)
        except BaseException:
            self.store.drop([key])
            raise
        return self.get(file)

    # -- out -----------------------------------------------------------------------------------------
    def _row(self, file: str, columns: str = "*") -> dict:
        row = self.db.one(f"SELECT {columns} FROM files WHERE id=? AND person_id=?", str(file), self.me())
        if not row:
            raise NotFound(GONE)
        return row

    SHOWN = "id,name,type,size,note,pages,created,conversation_id,folder_id,length(text) AS letters"

    @staticmethod
    def _shape(row: dict) -> dict:
        return {**row, "look": look_of(row["type"])}

    def get(self, file: str) -> dict:
        return self._shape(self._row(file, self.SHOWN))

    def list(self, text: str = "", look: str = "") -> list[dict]:
        """Newest first. The words can stand in the name or in the file."""
        given, values = "", [self.me()]
        for w in search_words(text):
            given += " AND (lower(f.name) LIKE ? ESCAPE '\\' OR lower(f.text) LIKE ? ESCAPE '\\')"
            values += [w, w]
        if look == "picture":
            given += " AND f.type LIKE 'image/%'"
        elif look in READABLE:
            given, values = given + " AND f.type=?", [*values, READABLE[look][1]]
        elif look == "text":
            given, values = given + " AND f.type=?", [*values, TEXT]
        columns = ",".join("length(f.text) AS letters" if "letters" in c else "f." + c for c in self.SHOWN.split(","))
        rows = self.db.rows(
            f"SELECT {columns},c.title AS talk FROM files f LEFT JOIN conversations c ON c.id=f.conversation_id WHERE f.person_id=?{given} ORDER BY f.created DESC LIMIT 300",  # astraforge-ignore: python-sql-text every part is our own text with ? marks
            *values,
        )
        return [self._shape(r) for r in rows]

    def text(self, file: str) -> str:
        return self._row(file, "text")["text"]

    def content(self, file: str) -> bytes:
        return self.store.get(self._row(file, "stored_id")["stored_id"])

    def download(self, file: str) -> Response:
        row = self._row(file, "name,type,stored_id")
        return answer(row["name"], row["type"], self.store.get(row["stored_id"]))

    # -- changes ----------------------------------------------------------------------------------------
    def in_folders(self, folder: str | None = None) -> list[dict]:
        """The files of one folder, or of all folders of this person."""
        rows = self.db.rows(
            f"SELECT {self.SHOWN} FROM files WHERE person_id=? AND "
            + ("folder_id=?" if folder else "folder_id IS NOT NULL")
            + " ORDER BY created",
            self.me(),
            *([folder] if folder else []),
        )
        return [self._shape(r) for r in rows]

    def put_in(self, file: str, folder: str | None) -> dict:
        """The caller has checked that the folder belongs to this person."""
        self._row(file, "id")
        if folder and len(self.in_folders(folder)) >= IN_FOLDER:
            raise AppError(f"A folder can have up to {IN_FOLDER} files.")
        with self.db.write() as db:
            db.execute("UPDATE files SET folder_id=? WHERE id=? AND person_id=?", (folder, file, self.me()))
            log(db, "library.changed", "their own file", item=file)
        return self.get(file)

    def rename(self, file: str, name) -> dict:
        old = self._row(file, "name")["name"]
        new, ending = clean_name(name), "." + old.rsplit(".", 1)[-1] if "." in old else ""
        if ending and not new.lower().endswith(ending.lower()):
            new = new[: 150 - len(ending)] + ending  # the ending says what it is
        with self.db.write() as db:
            db.execute("UPDATE files SET name=? WHERE id=? AND person_id=?", (new, file, self.me()))
            log(db, "library.changed", "their own file", item=file)
        return self.get(file)

    def remove(self, file: str) -> None:
        """For good, and at once. Messages keep the name, so that the conversation can still be read."""
        key = self._row(file, "stored_id")["stored_id"]
        with self.db.write() as db:
            db.execute("DELETE FROM files WHERE id=? AND person_id=?", (file, self.me()))
            log(db, "library.removed", "their own file", item=file)
        self.store.drop([key])

    def remove_of(self, db, conversation: str) -> list[str]:
        """The files that came in with a conversation. The caller deletes the content after the write."""
        return [
            r["stored_id"]
            for r in db.execute(
                "DELETE FROM files WHERE conversation_id=? AND person_id=? RETURNING stored_id",
                (conversation, self.me()),
            ).fetchall()
        ]

    # -- for the chat ----------------------------------------------------------------------------------
    def chosen(self, given) -> list[dict]:
        """The files of a message, in their order. Each has to belong to this person."""
        ids = list(dict.fromkeys(str(i) for i in given)) if isinstance(given, list) else []
        if len(ids) > AT_ONCE:
            raise AppError(f"One message can have up to {AT_ONCE} files.")
        return [self.get(i) for i in ids]

    def belong(self, db, files: list[dict], conversation: str) -> None:
        """A file that has no conversation yet belongs to the one that it is sent in first."""
        for f in files:
            db.execute(
                "UPDATE files SET conversation_id=? WHERE id=? AND person_id=? AND conversation_id IS NULL",
                (conversation, f["id"], self.me()),
            )

    @staticmethod
    def noted(files: list[dict]) -> str:
        """What a message keeps about its files."""
        return (
            json.dumps([{k: f[k] for k in ("id", "name", "type", "size")} for f in files], ensure_ascii=False)
            if files
            else ""
        )


def answer(name: str, kind: str, data: bytes) -> Response:
    """Pictures may show in the page. Everything else is only saved, and nothing in it can run."""
    picture = kind in {t for _, t in PICTURES.values()}
    return Response(
        200,
        data,
        kind if picture else "application/octet-stream",
        {
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Content-Disposition": f"{'inline' if picture else 'attachment'}; filename*=UTF-8''{quote(name, safe='')}",
        },
    )


__all__ = ["Files", "MOST", "answer", "passages", "where"]
