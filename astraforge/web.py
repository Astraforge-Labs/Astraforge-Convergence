# SPDX-License-Identifier: AGPL-3.0-only
"""One path for every web request, whichever server received it.

A gate decides who is asking. `respond` does the rest: page files, the API, limits, headers and errors.
"""

from __future__ import annotations

import json
import re
import secrets
import sys
import threading
import traceback
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qsl, quote

from . import access, modules, monitor
from .errors import AppError, Forbidden, NotFound
from .guard import TooFast

WEB = Path(__file__).resolve().parent / "web"
MAX_BODY = 30 * 1024 * 1024
HTML, JSON = "text/html; charset=utf-8", "application/json"
TYPES = {
    ".html": HTML,
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".json": JSON,
    ".txt": "text/plain; charset=utf-8",
}
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
}


@dataclass
class Request:
    method: str
    path: str
    query_text: str
    headers: Mapping[str, str]  # names in lower case
    read: Callable[[int], bytes]
    client: str
    token: bool = False  # True when a token, and no cookie, says who is asking

    @property
    def query(self) -> dict[str, str]:
        return dict(parse_qsl(self.query_text, keep_blank_values=True))

    def json(self) -> dict:
        try:
            size = int(self.headers.get("content-length") or 0)
        except ValueError:
            size = -1
        if not 0 <= size <= MAX_BODY:
            raise AppError("That is too large.")
        try:
            value = json.loads(self.read(size) or b"{}")
        except (ValueError, RecursionError):  # also text that is nested thousands of levels deep
            raise AppError("The request could not be read.") from None
        if not isinstance(value, dict):
            raise AppError("The request could not be read.")
        return value


@dataclass
class Response:
    status: int
    body: bytes | Iterator[bytes] = b""
    kind: str = HTML
    headers: dict[str, str] = field(default_factory=dict)

    def all_headers(self) -> dict[str, str]:
        size = {"Content-Length": str(len(self.body))} if isinstance(self.body, bytes) else {}
        return {"Content-Type": self.kind, **size, **HEADERS, **self.headers}


def json_response(status: int, value) -> Response:
    return Response(status, json.dumps(value, ensure_ascii=False).encode(), JSON)


def page(status: int, title: str, text: str) -> Response:
    """A plain page. Both texts must be our own words, not something a person typed."""
    return Response(
        status,
        (
            '<!doctype html><html lang="en" data-theme="dark"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>AstraForge Convergence</title><link rel="stylesheet" href="/astraforge.css"><link rel="stylesheet" href="/app.css">'
            '<body class="signin"><main class="signin-card stack"><div class="signin-brand"><span class="signin-mark">'
            '<img src="/mark.svg" alt="" width="28" height="28"></span>AstraForge Convergence</div>'
            f"<h1>{title}</h1><p>{text}</p></main>"
        ).encode(),
    )


def carry_on(query: dict) -> Response:
    """The way back from another service. Strict cookies do not travel with it, so a page of our own goes on from here."""
    state = str(query.get("state") or "")[:200]
    page = (
        state.partition("~")[0] if re.fullmatch(r"[a-z]{1,20}~[\w-]+", state) else "connections"
    )  # our own word, and never an address
    place = (
        f"/#{page}/signed-in/"
        + quote(state, safe="")
        + "/"
        + quote(str(query.get("code") or query.get("error") or "")[:4000], safe="")
        + ("" if query.get("code") else "/refused")
    )
    return Response(
        200,
        f'<!doctype html><html lang="en"><meta charset="utf-8"><title>AstraForge Convergence</title><meta http-equiv="refresh" content="0;url={place}"><p>Going back to AstraForge.</p>'.encode(),
    )


class Gate(Protocol):
    origins: tuple[str, ...]  # the addresses where our own pages run

    def before(self, request: Request) -> Response | None:
        """Refuses the request, or answers it when it belongs to signing in."""

    def person(self, request: Request) -> access.Actor | None:
        """Who is asking, or None when nobody has signed in."""

    def closed(self, request: Request) -> Response:
        """The answer for a page when nobody has signed in."""


def respond(app, gate: Gate, request: Request) -> Response:
    try:
        return _respond(app, gate, request)
    except AppError as exc:
        answer = json_response(exc.status, {"error": str(exc), **getattr(exc, "more", {})})
        if isinstance(exc, TooFast):
            answer.headers["Retry-After"] = str(exc.wait)
        return answer
    except (KeyError, TypeError, ValueError) as exc:
        monitor.event("bad_request", "warning", error=type(exc).__name__) if monitor.on else print(
            f"Bad request to {request.path!r}: {type(exc).__name__}", file=sys.stderr
        )
        return json_response(400, {"error": "Something in that request was missing or not valid."})
    except Exception as exc:
        reference = secrets.token_hex(4)
        # The message itself can contain a key or a person's text, so only the kind and the place are printed.
        place = traceback.extract_tb(exc.__traceback__)[-1]
        where = f"{Path(place.filename).name}:{place.lineno}"
        monitor.measures.add("astraforge_errors_total", "Unexpected errors", place=where)
        monitor.event(
            "error", "error", error=type(exc).__name__, place=where, reference=reference
        ) if monitor.on else print(f"[{reference}] {request.path!r}: {type(exc).__name__} at {where}", file=sys.stderr)
        return json_response(500, {"error": f"Something went wrong. Reference {reference}."})


def _respond(app, gate: Gate, request: Request) -> Response:
    from .server import source_zip

    early = gate.before(request)
    if early:
        return early
    person = gate.person(request)
    api = request.path.startswith("/api/")
    if person is None:
        return json_response(401, {"error": "Sign in again to continue."}) if api else gate.closed(request)
    if not api:
        if request.method != "GET":
            raise NotFound("Not found.")
        if request.path == "/source.zip":
            return Response(
                200,
                source_zip(),
                "application/zip",
                {"Content-Disposition": "attachment; filename=astraforge-source.zip"},
            )
        return static(request.path)
    if request.method == "GET":
        body = request.query
    else:
        body = own_body(gate, request)
    path = request.path.replace("/api/v1/", "/api/", 1)
    if app.guard:
        app.guard.pass_(
            ("token:" if request.token else "") + person.id
        )  # a script that runs wild does not stop its person
    try:
        return _run(app, request, person, path, body)
    except (Forbidden, NotFound) as exc:
        if app.guard:
            app.guard.refused(
                person,
                f"{request.method} {monitor.route() or '/'.join(path.split('/')[:3])}"[:200],
                isinstance(exc, NotFound),
            )
        raise


def _run(app, request: Request, person, path: str, body: dict) -> Response:
    from .server import dispatch

    if request.token:
        with access.using_token():
            result = dispatch(app, person, request.method, path, body, request.headers.get("astraforge-team") or None)
            if hasattr(result, "__next__"):
                raise AppError("This answer arrives in pieces and is only for the app itself.")
            return result if isinstance(result, Response) else json_response(200, result)
    result = dispatch(app, person, request.method, path, body, request.headers.get("astraforge-team") or None)
    if isinstance(result, Response):
        return result  # a file
    if not hasattr(result, "__next__"):
        return json_response(200, result)
    first = next(result)  # errors before the first event become normal error replies
    return Response(200, lines(first, result), "application/x-ndjson")


def own_body(gate: Gate, request: Request) -> dict:
    """The body of a request that changes something. Other websites cannot send one."""
    if request.token and request.headers.get("content-type", "").split(";")[0] == JSON:
        return request.json()  # a browser never adds a token by itself, so there is nothing to forge
    if request.headers.get("origin") not in gate.origins or request.headers.get("content-type") != JSON:
        raise Forbidden("This request did not come from AstraForge.")
    return request.json()


def static(path: str) -> Response:
    extra = modules.file(path)
    if extra and extra.suffix in TYPES:
        return Response(200, extra.read_bytes(), TYPES[extra.suffix])
    file = (WEB / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
    if not file.is_relative_to(WEB) or not file.is_file() or file.suffix not in TYPES:
        raise NotFound("Not found.")
    kept = {"Cache-Control": "private, max-age=31536000, immutable"} if file.parent == WEB / "vendor" else {}
    return Response(200, file.read_bytes(), TYPES[file.suffix], kept)  # the name of such a file holds its version


def lines(first: dict, events) -> Iterator[bytes]:
    encode = lambda value: json.dumps(value, ensure_ascii=False).encode() + b"\n"
    try:
        yield encode(first)
        for event in events:
            yield encode(event)
    except AppError as exc:
        yield encode({"type": "error", "error": str(exc)})
    finally:
        events.close()


class Busy:
    """Counts requests in progress, so that a stop can wait for them."""

    def __init__(self):
        self.count, self.stopping, self.changed = 0, False, threading.Condition()

    def enter(self) -> bool:
        with self.changed:
            if self.stopping:
                return False
            self.count += 1
            return True

    def leave(self) -> None:
        with self.changed:
            self.count -= 1
            self.changed.notify_all()

    def stop(self, seconds: float) -> bool:
        """Refuses new requests and waits for the open ones. True when all have finished."""
        with self.changed:
            self.stopping = True
            return self.changed.wait_for(lambda: self.count == 0, seconds)
