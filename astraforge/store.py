# SPDX-License-Identifier: AGPL-3.0-only
"""Where the content of files lies: in the database, in a folder, in a bucket that speaks S3, or in Azure Blob Storage.

The place gets a random name and sealed bytes, and never learns whose file it is or what is in it. What a file is called, who may open it and its checksum
stay in the database. So a link to the place itself is never given out, and content that was changed there is not given out either.

ASTRAFORGE_FILES names the place:

    (nothing)                                              in the database, which needs no setup and is part of each backup
    folder:/var/lib/astraforge/files
    s3:https://BUCKET.s3.eu-central-1.amazonaws.com        with AWS_REGION, and a role or AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY
    azure:https://ACCOUNT.blob.core.windows.net/CONTAINER  with the managed identity of this server

In the server edition the content is encrypted before it goes to a folder, S3 or Azure, each file with an own key, and the master
key protects these keys. ASTRAFORGE_FILES_SEALED=no turns this off, for a company whose bucket scans what lies in it.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import re
import socket
import struct
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

from . import access, net
from .azure import AzureIdentity
from .db import Database, new_id
from .errors import AppError, ServiceError

MOST = 20 * 1024 * 1024  # bytes of one file
KEY = re.compile(r"[0-9a-f]{32}")
LEFT = 86400  # seconds after which content that belongs to nothing is removed
AWAY = "The place where files are kept does not answer. Try again in a moment, or ask your administrator."


class Inside:
    """The content stands in the table itself."""

    name = "database"


class Folder:
    name = "folder"

    def __init__(self, address: str, env):
        self.root = Path(address)
        if not self.root.is_absolute():
            raise SystemExit(
                "ASTRAFORGE_FILES needs the full path of the folder, such as folder:/var/lib/astraforge/files"
            )
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    def _place(self, key: str) -> Path:
        if not KEY.fullmatch(key):  # only our own random names, so nothing can lead out of the folder
            raise AppError("That file does not exist.")
        return self.root / key[:2] / key

    def put(self, key: str, data: bytes) -> None:
        place = self._place(key)
        place.parent.mkdir(exist_ok=True, mode=0o700)
        part = place.with_suffix(".part")
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(part, place)

    def get(self, key: str) -> bytes:
        return self._place(key).read_bytes()

    def drop(self, key: str) -> None:
        self._place(key).unlink(missing_ok=True)


class Service:
    """A place that is reached over the network."""

    def __init__(self, address: str, env):
        parts = urlsplit(address)
        own = parts.hostname in ("localhost", "127.0.0.1")
        if (
            parts.scheme != "https"
            and not (own and parts.scheme == "http")
            or not parts.hostname
            or parts.query
            or parts.fragment
            or parts.username
        ):
            raise SystemExit("ASTRAFORGE_FILES needs a full address that starts with https://")
        self.base, self.env = address.rstrip("/"), env

    def ask(self, method: str, key: str, body: bytes = b"", good: tuple = (200,)) -> bytes:
        if not KEY.fullmatch(key):
            raise AppError("That file does not exist.")
        address = f"{self.base}/{key}"
        for again in (True, False):
            headers = {
                "Accept": "*/*",
                **({"Content-Type": "application/octet-stream"} if method == "PUT" else {}),
                **self.headers(method, address, body),
            }
            with net.open_url(
                address,
                method=method,
                headers=headers,
                body=body or (b"" if method == "PUT" else None),
                timeout=60,
                allow_private=True,
            ) as reply:
                if reply.status in good:
                    return net.read_limited(reply, MOST + 1024) if method == "GET" else b""
                said = reply.read(2000)
            if reply.status in (401, 403) and again:
                self.forget()
                continue
            raise ServiceError(f"The place for files answered {reply.status}: {_reason(said)}", reply.status)
        raise ServiceError(AWAY)

    def forget(self) -> None:
        """The sign-in may be out of date."""

    def get(self, key: str) -> bytes:
        return self.ask("GET", key)


def _reason(said: bytes) -> str:
    found = re.search(rb"<Code>([\w.-]{1,80})</Code>", said)
    return found[1].decode() if found else "no reason"


class Bucket(Service):
    """Amazon S3 and what speaks like it, such as MinIO, Ceph or Cloudflare R2. Each request is signed as Amazon describes it (Signature Version 4)."""

    name = "s3"

    def __init__(self, address: str, env):
        super().__init__(address, env)
        self.region, self.keys, self.ends, self.lock = (
            env.get("AWS_REGION") or env.get("AWS_DEFAULT_REGION") or "us-east-1",
            None,
            0.0,
            threading.Lock(),
        )

    def _keys(self) -> dict:
        """From the environment, or from the role of the container, which changes them every few hours."""
        env = self.env
        if env.get("AWS_ACCESS_KEY_ID"):
            return {
                "id": env["AWS_ACCESS_KEY_ID"],
                "secret": env.get("AWS_SECRET_ACCESS_KEY", ""),
                "token": env.get("AWS_SESSION_TOKEN", ""),
            }
        with self.lock:
            if not self.keys or self.ends < time.time() + 300:
                given = self._role()
                self.keys, self.ends = (
                    {"id": given["AccessKeyId"], "secret": given["SecretAccessKey"], "token": given.get("Token", "")},
                    time.time() + 3600,
                )
                try:
                    import datetime

                    self.ends = datetime.datetime.fromisoformat(
                        str(given["Expiration"]).replace("Z", "+00:00")
                    ).timestamp()
                except (KeyError, ValueError):
                    pass
            return self.keys

    def _role(self) -> dict:
        full, short = (
            self.env.get("AWS_CONTAINER_CREDENTIALS_FULL_URI"),
            self.env.get("AWS_CONTAINER_CREDENTIALS_RELATIVE_URI"),
        )
        parts = urlsplit(full or "http://169.254.170.2" + (short or ""))
        if (
            not (full or short)
            or parts.scheme != "http"
            or parts.hostname not in ("169.254.170.2", "169.254.170.23", "127.0.0.1", "localhost")
        ):
            raise ServiceError(
                "This server has no key and no role for the bucket. Set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY, or give the container a role."
            )
        file, headers = self.env.get("AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE"), {}
        if (
            token := Path(file).read_text(encoding="utf-8").strip()
            if file
            else self.env.get("AWS_CONTAINER_AUTHORIZATION_TOKEN", "")
        ):
            headers["Authorization"] = token
        link = http.client.HTTPConnection(
            parts.hostname, parts.port or 80, timeout=5
        )  # only these addresses, which `net` refuses for everything else
        try:
            link.request("GET", (parts.path or "/") + ("?" + parts.query if parts.query else ""), headers=headers)
            reply = link.getresponse()
            body = reply.read(100_000)
            if reply.status != 200:
                raise ServiceError("The role of this container was not given out.")
            return json.loads(body)
        except (OSError, http.client.HTTPException, ValueError):
            raise ServiceError("The service that gives out the role of this container did not answer.") from None
        finally:
            link.close()

    def forget(self) -> None:
        self.ends = 0

    def headers(self, method: str, address: str, body: bytes) -> dict:
        keys, parts, now = self._keys(), urlsplit(address), time.gmtime()
        moment, day, content = (
            time.strftime("%Y%m%dT%H%M%SZ", now),
            time.strftime("%Y%m%d", now),
            hashlib.sha256(body).hexdigest(),
        )
        signed = {
            "host": parts.netloc,
            "x-amz-content-sha256": content,
            "x-amz-date": moment,
            **({"x-amz-security-token": keys["token"]} if keys["token"] else {}),
        }
        names, scope = ";".join(sorted(signed)), f"{day}/{self.region}/s3/aws4_request"
        request = "\n".join(
            [
                method,
                quote(parts.path or "/", safe="/-_.~%"),
                "",
                *(f"{k}:{signed[k]}" for k in sorted(signed)),
                "",
                names,
                content,
            ]
        )
        text, key = (
            "\n".join(["AWS4-HMAC-SHA256", moment, scope, hashlib.sha256(request.encode()).hexdigest()]),
            ("AWS4" + keys["secret"]).encode(),
        )
        for step in (day, self.region, "s3", "aws4_request"):
            key = hmac.new(key, step.encode(), hashlib.sha256).digest()
        signature = hmac.new(key, text.encode(), hashlib.sha256).hexdigest()
        return {
            **{k: v for k, v in signed.items() if k != "host"},
            "Authorization": f"AWS4-HMAC-SHA256 Credential={keys['id']}/{scope}, SignedHeaders={names}, Signature={signature}",
        }

    def put(self, key: str, data: bytes) -> None:
        self.ask("PUT", key, data)

    def drop(self, key: str) -> None:
        self.ask("DELETE", key, good=(200, 204, 404))


class StorageIdentity(AzureIdentity):
    RESOURCE = "https://storage.azure.com"


class Blob(Service):
    name = "azure"

    def __init__(self, address: str, env):
        super().__init__(address, env)
        self.identity = StorageIdentity(env)

    def forget(self) -> None:
        self.identity.ends = 0

    def headers(self, method: str, address: str, body: bytes) -> dict:
        return {
            **self.identity.header(),
            "x-ms-version": "2023-11-03",
            "x-ms-date": time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime()),
            **({"x-ms-blob-type": "BlockBlob"} if method == "PUT" else {}),
        }

    def put(self, key: str, data: bytes) -> None:
        self.ask("PUT", key, data, good=(201,))

    def drop(self, key: str) -> None:
        self.ask("DELETE", key, good=(202, 404))


PLACES = {"folder": Folder, "s3": Bucket, "azure": Blob}


def open_place(address: str, env=os.environ):
    if not address or address == "database":
        return Inside()
    kind, _, rest = address.partition(":")
    if kind not in PLACES or not rest:
        raise SystemExit(
            "ASTRAFORGE_FILES starts with folder: or s3: or azure:. Leave it empty to keep files in the database."
        )
    return PLACES[kind](rest, env)


# ---- a scanner for malware -----------------------------------------------------------------------
class Scanner:
    """ClamAV, through its own simple protocol. ASTRAFORGE_SCANNER is clamd:HOST:PORT or clamd:/path/to/its.socket.

    When it does not answer, no file is taken. A check that is skipped in silence would be worse than none."""

    def __init__(self, address: str):
        kind, _, rest = address.partition(":")
        host, _, port = rest.rpartition(":")
        if kind != "clamd" or not rest or not rest.startswith("/") and not (host and port.isdigit()):
            raise SystemExit("ASTRAFORGE_SCANNER needs clamd:HOST:PORT or clamd:/path/to/clamd.sock")
        self.path, self.target = (rest, None) if rest.startswith("/") else ("", (host, int(port)))

    def check(self, data: bytes) -> None:
        try:
            with socket.create_connection(self.target, 10) if self.target else socket.socket(socket.AF_UNIX) as link:
                link.settimeout(60)
                if self.path:
                    link.connect(self.path)
                link.sendall(b"zINSTREAM\0")
                for at in range(0, len(data), 65536):
                    piece = data[at : at + 65536]
                    link.sendall(struct.pack(">I", len(piece)) + piece)
                link.sendall(struct.pack(">I", 0))
                reply = b""
                while not reply.endswith(b"\0") and len(reply) < 4096 and (more := link.recv(4096)):
                    reply += more
        except OSError:
            raise ServiceError(
                "The scanner for malware does not answer, so no file is taken now. Tell your administrator."
            ) from None
        text = reply.rstrip(b"\0\n").decode("utf-8", "replace")
        if text.endswith(" FOUND"):
            raise AppError(
                "This file was refused. The scanner found malware in it: "
                + re.sub(r"[^\w .:/-]", "", text.removeprefix("stream: ").removesuffix(" FOUND"))[:100]
            )
        if text != "stream: OK":
            raise ServiceError("The scanner for malware could not check this file, so it was not taken.")


# ---- the service ---------------------------------------------------------------------------------
class Store:
    """Puts content away and brings it back. Whoever asks has checked before that this person may have the file."""

    def __init__(self, db: Database, jobs=None, env=os.environ, seals=None):
        self.seals = (
            seals
            if hasattr(seals, "seal_file")
            and env.get("ASTRAFORGE_FILES_SEALED", "").lower() not in ("no", "0", "false", "off")
            else None
        )
        self.opens = seals if hasattr(seals, "open_file") else None
        self.db, self.place = db, open_place(env.get("ASTRAFORGE_FILES", ""), env)
        before = open_place(env.get("ASTRAFORGE_FILES_BEFORE", ""), env)
        if before.name == self.place.name != "database":
            raise SystemExit(
                "ASTRAFORGE_FILES and ASTRAFORGE_FILES_BEFORE name two places of the same kind. Move the files into the database first, and then on."
            )
        self.places = {before.name: before, "database": Inside(), self.place.name: self.place}
        self.scanner = Scanner(env["ASTRAFORGE_SCANNER"]) if env.get("ASTRAFORGE_SCANNER") else None
        if jobs:
            jobs.every("files.clean", 86400, lambda payload, job: self.clean())

    @property
    def outside(self) -> bool:
        return self.place.name != "database"

    def check(self, data: bytes) -> None:
        """The size, and the scanner when there is one."""
        if len(data) > MOST:
            raise AppError(f"A file can have up to {MOST // 1024 // 1024} MB.")
        if not data:
            raise AppError("This file is empty.")
        if self.scanner:
            self.scanner.check(data)

    def put(self, data: bytes) -> str:
        """The row comes first. When something fails after it, the daily job finds what belongs to nothing and removes it."""
        key = new_id()
        with access.acting_as(access.SYSTEM):
            header = self._key(key)
            with self.db.write() as db:
                db.execute(
                    "INSERT INTO stored(id,place,size,sha256,data,created,sealed) VALUES(?,?,?,?,?,?,?)",
                    (
                        key,
                        self.place.name,
                        len(data),
                        hashlib.sha256(data).hexdigest(),
                        None if self.outside else data,
                        time.time(),
                        header,
                    ),
                )
            if self.outside:
                self._reach(lambda: self.place.put(key, self._shut(key, header, data)))
        return key

    def _key(self, key: str) -> str:
        return self.seals.file_key("file:" + key) if self.seals and self.outside else ""

    def _shut(self, key: str, header: str, data: bytes) -> bytes:
        return self.opens.seal_file("file:" + key, header.lstrip("?"), data) if header else data

    @staticmethod
    def _reach(work):
        try:
            return work()
        except ServiceError as exc:
            print(f"Files: {exc}", flush=True)  # the reason is for the administrator
            raise ServiceError(AWAY) from None
        except OSError as exc:
            print(f"Files: {type(exc).__name__} {exc.errno}", flush=True)
            raise ServiceError(AWAY) from None

    def _row(self, key: str) -> dict:
        with access.acting_as(access.SYSTEM):
            row = self.db.one("SELECT * FROM stored WHERE id=?", key)
        if not row:
            raise AppError("The content of this file is gone.")
        return row

    def bring(self, db, key: str, data: bytes, created: float) -> None:
        """Content that keeps its name, when a personal edition moves in. The caller holds the write and works as the system."""
        header = self._key(key)
        db.execute(
            "INSERT INTO stored(id,place,size,sha256,data,created,sealed) VALUES(?,?,?,?,?,?,?)",
            (
                key,
                self.place.name,
                len(data),
                hashlib.sha256(data).hexdigest(),
                None if self.outside else data,
                created,
                header,
            ),
        )
        if self.outside:
            self._reach(lambda: self.place.put(key, self._shut(key, header, data)))

    def get(self, key: str) -> bytes:
        row = self._row(key)
        if row["place"] == "database":
            data = bytes(row["data"] or b"")
        elif row["place"] not in self.places:
            raise ServiceError("This file lies in a place that is not set up any more. Ask your administrator.")
        else:
            data = self._reach(lambda: self.places[row["place"]].get(key))
        whole = lambda found: (
            len(found) == row["size"] and hmac.compare_digest(hashlib.sha256(found).hexdigest(), row["sha256"])
        )
        if row["sealed"] and not (
            row["sealed"].startswith("?") and whole(data)
        ):  # with the mark, the open content may still lie there
            if not self.opens:
                raise ServiceError(
                    "This file is encrypted, and this server has no master key for it. Ask your administrator."
                )
            try:
                data = self.opens.open_file("file:" + key, row["sealed"].lstrip("?"), data)
            except Exception as exc:
                print(f"Files: {key}: {type(exc).__name__}: {exc}", flush=True)  # our own words, see keys.py
                raise AppError(
                    "This file was changed outside of AstraForge, or its key is missing, so it is not given out."
                ) from None
        if not whole(data):
            raise AppError("This file was changed outside of AstraForge, so it is not given out.")
        return data

    def drop(self, keys) -> int:
        """For good. What cannot be reached now is tried again by the daily job."""
        gone = 0
        with access.acting_as(access.SYSTEM):
            for key in keys:
                row = self.db.one(
                    "SELECT place FROM stored s WHERE id=? AND NOT EXISTS(SELECT 1 FROM held_copies h WHERE h.stored_id=s.id)",
                    key,
                )  # a legal hold keeps it
                if not row:
                    continue
                try:
                    if row["place"] != "database":
                        self.places[row["place"]].drop(key)
                except (AppError, OSError, KeyError) as exc:
                    print(f"Files: {key} stays for now: {type(exc).__name__}", flush=True)
                    continue
                with self.db.write() as db:
                    gone += db.execute("DELETE FROM stored WHERE id=?", (key,)).rowcount
        return gone

    def clean(self, now: float | None = None) -> dict:
        """Removes content that belongs to no file, no ticket and nothing in the bin."""
        with access.acting_as(access.SYSTEM):
            rows = self.db.rows(
                "SELECT s.id FROM stored s WHERE s.created<? AND NOT EXISTS(SELECT 1 FROM held_copies h WHERE h.stored_id=s.id) AND NOT EXISTS(SELECT 1 FROM talk_files t WHERE t.stored_id=s.id) AND NOT EXISTS(SELECT 1 FROM shelf_items i WHERE i.stored_id=s.id) AND NOT EXISTS(SELECT 1 FROM shelf_versions v WHERE v.stored_id=s.id) AND NOT EXISTS(SELECT 1 FROM files f WHERE f.stored_id=s.id) AND NOT EXISTS(SELECT 1 FROM attachments a WHERE a.stored_id=s.id) AND NOT EXISTS(SELECT 1 FROM bin b WHERE b.data LIKE '%' || s.id || '%')",
                (now or time.time()) - LEFT,
            )
        return {"removed": self.drop([r["id"] for r in rows])}

    def move(self, say=print) -> int:
        """Brings everything that lies elsewhere to the place that is set now. It can be stopped and started again."""
        moved = 0
        with access.acting_as(access.SYSTEM):
            again = self.seals is not None and self.outside  # what lies here without a seal gets one
            for row in self.db.rows(
                "SELECT id,place,sealed FROM stored WHERE place<>? OR ?=1 AND (sealed='' OR substr(sealed,1,1)='?') ORDER BY created",
                self.place.name,
                int(again),
            ):
                key, header = row["id"], row["sealed"]
                data = self.get(key)
                if row["place"] != self.place.name:
                    header = self._key(key)
                    if self.outside:
                        self._reach(
                            lambda key=key, header=header, data=data: self.place.put(key, self._shut(key, header, data))
                        )
                    with self.db.write() as db:
                        db.execute(
                            "UPDATE stored SET place=?,data=?,sealed=? WHERE id=?",
                            (self.place.name, None if self.outside else data, header, key),
                        )
                    if row["place"] != "database":
                        self.places[row["place"]].drop(key)
                else:  # the mark comes first, so that a stop in the middle leaves a file that can be read
                    header = header or "?" + self._key(key)
                    with self.db.write() as db:
                        db.execute("UPDATE stored SET sealed=? WHERE id=?", (header, key))
                    self._reach(
                        lambda key=key, header=header, data=data: self.place.put(key, self._shut(key, header, data))
                    )
                    with self.db.write() as db:
                        db.execute("UPDATE stored SET sealed=? WHERE id=?", (header.lstrip("?"), key))
                moved += 1
                if not moved % 100:
                    say(f"{moved} files moved.")
        return moved
