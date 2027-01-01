# SPDX-License-Identifier: AGPL-3.0-only
"""Folders of a team, with files and documents that everyone in it can read. Who may change tickets may change them too.

Nothing is lost by a mistake: each change keeps the version before it, and what is deleted can come back for 30 days.
"""

from __future__ import annotations

import time

from ... import access, press
from ...ask import Item, Look
from ...db import new_id
from ...errors import AppError, Conflict, NotFound
from ...files import answer, clean_name, decoded, look_of, passages, plain, read, search_words
from ...history import log
from ...routing import Routes
from .. import Module, Page

routes = Routes()
SPACE, VERSIONS, BACK, MOST = 5 * 1024**3, 20, 30 * 86400, 5000
GONE = "That does not exist any more, or it belongs to a team that you are not in."
SHOWN = "i.id,i.shelf_id,i.team_id,i.name,i.type,i.size,i.note,i.pages,i.version,i.author,i.created,i.updated,i.removed,i.removed_by"


class Shelves:
    def __init__(self, app):
        self.app, self.db, self.store = app, app.db, app.store
        app.jobs.every("shelves.clean", 86400, lambda payload, job: self.clean())
        if app.db.shared:
            app.looks["team_files"] = Look("Files of teams", "work.read", "text or name", look, inside=True)

    # -- folders ------------------------------------------------------------------------
    def page(self) -> dict:
        where, teams = access.only("work.read", "s.team_id")
        rows = self.db.rows(
            f"""SELECT s.id,s.team_id AS team,s.name,s.created,t.name AS team_name,(SELECT count(*) FROM shelf_items i WHERE i.shelf_id=s.id AND i.removed IS NULL) AS items
            FROM shelves s JOIN teams t ON t.id=s.team_id WHERE {where} ORDER BY lower(t.name),lower(s.name)""",
            *teams,
        )
        me = access.current()
        return {"shelves": [{**r, "may": me.can("work.edit", r["team"])} for r in rows]}

    def _shelf(self, shelf: str) -> dict:
        row = self.db.one("SELECT * FROM shelves WHERE id=?", shelf)
        access.reach(row and row["team_id"], "work.read", ("work",), GONE)
        return row

    @staticmethod
    def _title(value) -> str:
        name = " ".join(str(value or "").split())[:80]
        if not name:
            raise AppError("Enter a name.")
        return name

    def add(self, team, name) -> dict:
        me, team, name, shelf = (
            access.current(),
            access.team_for_new("work.edit", str(team or "") or None),
            self._title(name),
            new_id(),
        )
        if not self.db.one("SELECT 1 AS ok FROM teams WHERE id=?", team):
            raise NotFound("That team does not exist, or you cannot do this there.")
        if self.db.one("SELECT count(*) AS n FROM shelves WHERE team_id=?", team)["n"] >= 200:
            raise AppError("A team can have up to 200 folders.")
        with self.db.write() as db:
            db.execute("INSERT INTO shelves VALUES(?,?,?,?,?,?)", (shelf, team, name, me.id, me.name, time.time()))
            log(db, "shelf.added", name, team=team, item=shelf)
        return {"id": shelf}

    def rename(self, shelf: str, name) -> None:
        row, name = self._shelf(shelf), self._title(name)
        with self.db.write() as db:
            db.execute("UPDATE shelves SET name=? WHERE id=?", (name, shelf))
            log(
                db,
                "shelf.changed",
                name,
                team=row["team_id"],
                item=shelf,
                before={"name": row["name"]},
                after={"name": name},
            )

    def remove(self, shelf: str) -> None:
        """Only an empty one goes, so that nobody deletes the work of a team with one click."""
        row = self._shelf(shelf)
        with self.db.write() as db:
            if db.execute("SELECT 1 AS ok FROM shelf_items WHERE shelf_id=? LIMIT 1", (shelf,)).fetchone():
                raise Conflict(
                    "This folder is not empty. Delete what is in it first. What was deleted stays here for 30 days."
                )
            db.execute("DELETE FROM shelves WHERE id=?", (shelf,))
            log(db, "shelf.removed", row["name"], team=row["team_id"], item=shelf)

    # -- what is in them ----------------------------------------------------------------------
    @staticmethod
    def _shape(r: dict) -> dict:
        return {
            **{k: v for k, v in r.items() if k not in ("shelf_id", "team_id", "text")},
            "shelf": r["shelf_id"],
            "team": r["team_id"],
            "look": look_of(r["type"]),
        }

    def open(self, shelf: str, text: str = "") -> dict:
        row, given, values = self._shelf(shelf), "", []
        for w in search_words(text):
            given += " AND (lower(i.name) LIKE ? ESCAPE '\\' OR lower(i.text) LIKE ? ESCAPE '\\')"
            values += [w, w]
        rows = self.db.rows(
            f"SELECT {SHOWN} FROM shelf_items i WHERE i.shelf_id=?{given} ORDER BY lower(i.name) LIMIT {MOST}",  # astraforge-ignore: python-sql-text our own text with ? marks
            shelf,
            *values,
        )
        used = self.db.one("SELECT coalesce(sum(size),0) AS n FROM shelf_items WHERE team_id=?", row["team_id"])["n"]
        return {
            "id": shelf,
            "name": row["name"],
            "team": row["team_id"],
            "may": access.current().can("work.edit", row["team_id"]),
            "space": {"used": int(used), "limit": SPACE},
            "items": [self._shape(r) for r in rows if not r["removed"]],
            "removed": [self._shape(r) for r in rows if r["removed"]],
        }

    def _item(self, item: str, gone: bool = False) -> dict:
        row = self.db.one("SELECT i.* FROM shelf_items i WHERE i.id=?", item)
        access.reach(row and row["team_id"], "work.read", ("work",), GONE)
        if row["removed"] and not gone:
            raise NotFound("This was deleted. Someone who may change this folder can bring it back.")
        return row

    def item(self, item: str) -> dict:
        row = self._item(item)
        versions = self.db.rows(
            "SELECT version,name,size,author,created FROM shelf_versions WHERE item_id=? ORDER BY version DESC", item
        )
        return {
            **self._shape(row),
            "text": row["text"][:200_000],
            "longer": len(row["text"]) > 200_000,
            "versions": versions,
            "may": access.current().can("work.edit", row["team_id"]),
            "shelf_name": self.db.one("SELECT name FROM shelves WHERE id=?", row["shelf_id"])["name"],
            "writable": row["type"] == "text/plain",
        }

    def download(self, item: str, version: str = ""):
        row = self._item(item)
        if version:
            row = self.db.one(
                "SELECT name,type,stored_id FROM shelf_versions WHERE item_id=? AND version=?",
                item,
                int(version) if version.isdigit() and len(version) < 9 else -1,
            )
            if not row:
                raise NotFound("That version does not exist any more.")
        return answer(row["name"], row["type"], self.store.get(row["stored_id"]))

    def _given(self, q: dict) -> tuple[str, bytes]:
        """A new file, one of the own files, an own document as a file, or a text that was written here."""
        if q.get("file"):
            return self.app.files.get(str(q["file"]))["name"], self.app.files.content(str(q["file"]))
        if q.get("document"):
            found = self.app.day.open(str(q["document"]))
            if found["kind"] == "view":
                raise AppError("A view shows different numbers to each person. Make a report of it first.")
            if found["kind"] == "sheet":
                return found["title"][:140] + ".xlsx", press.make("xlsx", found["title"], found["content"]).body
            return found["title"][:140] + ".md", found["content"]["text"].encode()
        if isinstance(q.get("text"), str):
            name = clean_name(q.get("name"))
            return name if name.lower().endswith((".md", ".txt")) else name + ".md", q["text"].encode()
        return clean_name(q.get("name")), decoded(q)

    def _take(self, team: str, name: str, data: bytes, sure: bool, old: int = 0) -> tuple[str, dict]:
        """Everything that is checked before content becomes part of a team."""
        self.store.check(data)
        kind, found = read(name, data)
        self.app.careful.share(f"{name}\n{found['text']}", team, sure)
        if (
            self.db.one("SELECT coalesce(sum(size),0) AS n FROM shelf_items WHERE team_id=?", team)["n"]
            + len(data)
            - old
            > SPACE
        ):
            raise AppError("The space of this team is full: 5 GB. Delete something first.")
        return kind, found

    def put(self, shelf: str, q: dict) -> dict:
        row, me = self._shelf(shelf), access.current()
        name, data = self._given(q)
        name = clean_name(name)
        if self.db.one("SELECT count(*) AS n FROM shelf_items WHERE shelf_id=?", shelf)["n"] >= MOST:
            raise AppError(f"A folder can have up to {MOST:,} files.")
        kind, found = self._take(row["team_id"], name, data, q.get("sure") is True)
        key, item, now = self.store.put(data), new_id(), time.time()
        try:
            with self.db.write() as db:
                db.execute(
                    "INSERT INTO shelf_items(id,shelf_id,team_id,name,type,size,stored_id,text,note,pages,person_id,author,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        item,
                        shelf,
                        row["team_id"],
                        name,
                        kind,
                        len(data),
                        key,
                        found["text"],
                        found["note"],
                        found["pages"],
                        me.id,
                        me.name,
                        now,
                        now,
                    ),
                )
                log(db, "shelf.file_added", name, f"in {row['name']}", row["team_id"], item)
        except BaseException:
            self.store.drop([key])
            raise
        return {"id": item, "name": name}

    def change(self, item: str, q: dict) -> dict:
        """A new name, another folder, or new content. New content keeps the one before it."""
        row, me, now = self._item(item), access.current(), time.time()
        name = clean_name(q["name"]) if q.get("name") else row["name"]
        shelf = str(q.get("shelf") or row["shelf_id"])
        if shelf != row["shelf_id"] and self._shelf(shelf)["team_id"] != row["team_id"]:
            raise AppError("Another team has its own files. Add a copy there.")
        if not any(k in q for k in ("text", "data", "file", "document")):
            with self.db.write() as db:
                db.execute("UPDATE shelf_items SET name=?,shelf_id=? WHERE id=?", (name, shelf, item))
                log(
                    db,
                    "shelf.file_changed",
                    name,
                    "another name" if name != row["name"] else "another folder",
                    row["team_id"],
                    item,
                )
            return {"version": row["version"]}
        if q.get("version") != row["version"]:
            raise Conflict(
                "Someone else changed this meanwhile. Reload to see the latest version. What you wrote is still here."
            )
        given, data = self._given({**q, "name": name})
        kind, found = self._take(row["team_id"], given, data, q.get("sure") is True, row["size"])
        if kind != row["type"]:
            raise AppError("The new version has to be the same kind of file. Add it as a new file.")
        key, old = self.store.put(data), []
        try:
            with self.db.write() as db:
                if not db.execute(
                    "UPDATE shelf_items SET name=?,shelf_id=?,size=?,stored_id=?,text=?,note=?,pages=?,version=version+1,person_id=?,author=?,updated=? WHERE id=? AND version=? AND removed IS NULL",
                    (
                        name,
                        shelf,
                        len(data),
                        key,
                        found["text"],
                        found["note"],
                        found["pages"],
                        me.id,
                        me.name,
                        now,
                        item,
                        row["version"],
                    ),
                ).rowcount:
                    raise Conflict(
                        "Someone else changed this meanwhile. Reload to see the latest version. What you wrote is still here."
                    )
                db.execute(
                    "INSERT INTO shelf_versions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        new_id(),
                        item,
                        row["team_id"],
                        row["version"],
                        row["name"],
                        row["type"],
                        row["size"],
                        row["stored_id"],
                        row["person_id"],
                        row["author"],
                        row["updated"],
                    ),
                )
                old = [
                    r["stored_id"]
                    for r in db.execute(
                        "DELETE FROM shelf_versions WHERE item_id=? AND version<=? RETURNING stored_id",
                        (item, row["version"] - VERSIONS),
                    ).fetchall()
                ]
                log(db, "shelf.file_changed", name, f"version {row['version'] + 1}", row["team_id"], item)
        except BaseException:
            self.store.drop([key])
            raise
        self.store.drop(old)
        return {"version": row["version"] + 1}

    def discard(self, item: str) -> None:
        row = self._item(item)
        with self.db.write() as db:
            db.execute(
                "UPDATE shelf_items SET removed=?,removed_by=? WHERE id=?", (time.time(), access.current().name, item)
            )
            log(db, "shelf.file_removed", row["name"], "it can come back for 30 days", row["team_id"], item)

    def restore(self, item: str) -> None:
        row = self._item(item, gone=True)
        with self.db.write() as db:
            db.execute("UPDATE shelf_items SET removed=NULL,removed_by='' WHERE id=?", (item,))
            log(db, "shelf.file_restored", row["name"], team=row["team_id"], item=item)

    def own(self, item: str) -> dict:
        """A copy among the own files, so that it can go into a chat."""
        row = self._item(item)
        return self.app.files.add(row["name"], self.store.get(row["stored_id"]))

    def clean(self, now: float | None = None) -> dict:
        with access.acting_as(access.SYSTEM):
            with self.db.write() as db:
                late = [
                    r["id"]
                    for r in db.execute(
                        "SELECT id FROM shelf_items WHERE removed<?", ((now or time.time()) - BACK,)
                    ).fetchall()
                ]
                keys = []
                for item in late:
                    keys += [
                        r["stored_id"]
                        for r in db.execute(
                            "SELECT stored_id FROM shelf_versions WHERE item_id=? UNION ALL SELECT stored_id FROM shelf_items WHERE id=?",
                            (item, item),
                        ).fetchall()
                    ]
                    db.execute("DELETE FROM shelf_versions WHERE item_id=?", (item,))
                    db.execute("DELETE FROM shelf_items WHERE id=?", (item,))
            self.store.drop(keys)
        return {"removed": len(late)}

    def find(self, text: str, name: bool = False) -> list[dict]:
        where, values = access.only("work.read", "i.team_id")
        given = ""
        for w in search_words(text):
            given += (
                " AND lower(i.name) LIKE ? ESCAPE '\\'"
                if name
                else " AND (lower(i.name) LIKE ? ESCAPE '\\' OR lower(i.text) LIKE ? ESCAPE '\\')"
            )
            values = [*values, w] if name else [*values, w, w]
        return self.db.rows(
            f"SELECT i.id,i.name,i.type,i.text,i.updated,i.author,s.name AS shelf FROM shelf_items i JOIN shelves s ON s.id=i.shelf_id WHERE {where} AND i.removed IS NULL{given} ORDER BY i.updated DESC LIMIT 40",  # astraforge-ignore: python-sql-text our own text with ? marks
            *values,
        )


def look(app, q: dict):
    """What fits to some words, or the text of the one file that is named."""
    service, words = app.part("shelves"), str(q.get("text") or "")[:200]
    if q.get("name"):
        found, room = (
            service.find(str(q["name"])[:200], name=True),
            max(600, min(30_000, int(q.get("room") or 6000)) - 300),
        )
        if len(found) != 1:
            raise AppError(
                "No file of a team has that name."
                if not found
                else "Several files fit: " + ", ".join(f["name"] for f in found[:8]) + ". Use more of the name."
            )
        text = plain(found[0]["text"], found[0]["type"])
        said = "\n[...]\n".join(p.strip() for _, p in passages(text, words, room)) if words else ""
        return [
            Item(
                f"{found[0]['name']} in {found[0]['shelf']}\n{said or text[:room] or 'It has no text to read.'}",
                raw=True,
            )
        ], 1
    rows = service.find(words)
    return [
        Item(
            f"{r['name']} in the folder {r['shelf']}, by {r['author']}, changed {time.strftime('%Y-%m-%d', time.gmtime(r['updated']))}",
            raw=True,
        )
        for r in rows
    ], len(rows)


@routes("GET", "/api/shelves", "work.read")
def page(app, q):
    return app.part("shelves").page()


@routes("POST", "/api/shelves", "work.edit")
def add(app, q):
    return app.part("shelves").add(q.get("team"), q.get("name"))


@routes("GET", "/api/shelves/<id>", "work.read")
def shelf(app, q, id):
    return app.part("shelves").open(id, str(q.get("text") or "")[:200])


@routes("PUT", "/api/shelves/<id>", "work.edit")
def rename(app, q, id):
    app.part("shelves").rename(id, q.get("name"))
    return {}


@routes("DELETE", "/api/shelves/<id>", "work.edit")
def remove(app, q, id):
    app.part("shelves").remove(id)
    return {}


@routes("POST", "/api/shelves/<id>/items", "work.edit")
def put(app, q, id):
    return app.part("shelves").put(id, q)


@routes("GET", "/api/shelf-items/<id>", "work.read")
def item(app, q, id):
    return app.part("shelves").item(id)


@routes("GET", "/api/shelf-items/<id>/content", "work.read")
def content(app, q, id):
    return app.part("shelves").download(id, str(q.get("version") or ""))


@routes("PUT", "/api/shelf-items/<id>", "work.edit")
def change(app, q, id):
    return app.part("shelves").change(id, q)


@routes("DELETE", "/api/shelf-items/<id>", "work.edit")
def discard(app, q, id):
    app.part("shelves").discard(id)
    return {}


@routes("POST", "/api/shelf-items/<id>/restore", "work.edit")
def restore(app, q, id):
    app.part("shelves").restore(id)
    return {}


@routes("POST", "/api/shelf-items/<id>/own", "work.read")
def own(app, q, id):
    return app.part("shelves").own(id)


module = Module(
    id="shelves",
    name="Team files",
    about="Folders with files and documents that a team shares, with their earlier versions.",
    start=Shelves,
    routes=routes,
    events={
        "shelf.added": "Added a team folder",
        "shelf.changed": "Renamed a team folder",
        "shelf.removed": "Deleted a team folder",
        "shelf.file_added": "Added a team file",
        "shelf.file_changed": "Changed a team file",
        "shelf.file_removed": "Deleted a team file",
        "shelf.file_restored": "Brought back a team file",
    },
    page=Page("Team files", "folder", "work.read", after="files", group="insights", style="page.css", server=True),
)
