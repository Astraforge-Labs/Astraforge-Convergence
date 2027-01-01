# SPDX-License-Identifier: AGPL-3.0-only
"""The server edition: the same requests as the personal edition, under waitress and behind a TLS proxy."""

from __future__ import annotations

import base64
import hmac
import html
import ipaddress
import json
import os
import signal
import threading
import time
from dataclasses import dataclass
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import parse_qsl, unquote_plus, urlsplit

import waitress

from . import __version__, access, monitor, web
from .accounts import SignInPages, look
from .db import Database
from .errors import AppError, Forbidden, NotFound
from .jobs import Worker
from .keys import Envelope, FileKeys, KeyProblem
from .keyservice import open_service
from .vault import Vault

DRAIN_SECONDS = 25


@dataclass(frozen=True)
class Settings:
    url: str
    host: str = "127.0.0.1"
    port: int = 8080
    proxies: tuple = ()
    names: tuple = ()  # other names that a front door may use for this server

    @classmethod
    def from_environment(cls, env=os.environ) -> Settings:
        url = env.get("ASTRAFORGE_URL", "").rstrip("/")
        parts = urlsplit(url)
        local = parts.hostname in ("127.0.0.1", "localhost", "::1")
        if (
            not parts.hostname
            or parts.path
            or parts.query
            or parts.username
            or parts.scheme != "https"
            and not (local and parts.scheme == "http")
        ):
            raise SystemExit(
                "Set ASTRAFORGE_URL to the address people will open, for example https://astraforge.example.com"
            )
        host, _, port = env.get("ASTRAFORGE_LISTEN", "127.0.0.1:8080").rpartition(":")
        try:
            proxies = tuple(
                ipaddress.ip_network(p.strip(), strict=False)
                for p in env.get("ASTRAFORGE_TRUSTED_PROXIES", "").split(",")
                if p.strip()
            )
            return cls(
                url,
                host.strip("[]"),
                int(port),
                proxies,
                tuple(n.strip().lower() for n in env.get("ASTRAFORGE_OTHER_NAMES", "").split(",") if n.strip()),
            )
        except ValueError:
            raise SystemExit(
                "ASTRAFORGE_LISTEN needs an address and port, and ASTRAFORGE_TRUSTED_PROXIES a list of addresses or networks."
            ) from None


def client_address(peer: str, forwarded: str, trusted: tuple) -> str:
    """The nearest address that is not one of our own proxies. Anything a visitor added further left is ignored."""

    def known(text: str) -> bool:
        try:
            return any(ipaddress.ip_address(text) in network for network in trusted)
        except ValueError:
            return False

    address = peer
    for candidate in reversed([p.strip() for p in forwarded.split(",") if p.strip()]):
        if not known(address):
            break
        try:
            address = str(ipaddress.ip_address(candidate))
        except ValueError:
            break
    return address


class TeamGate:
    """Refuses wrong addresses, answers the sign-in requests, and turns a session into a person."""

    PUBLIC = {
        "/astraforge.css",
        "/app.css",
        "/theme.js",
        "/mark.svg",
        "/icons.svg",
        "/js/ui.js",
        "/js/picker.js",
        "/icons/calendar.svg",
        "/icons/clock.svg",
        "/icons/chevron-down.svg",
        "/icons/check.svg",
        "/js/signin.js",
        "/fonts/mona-sans.woff2",
        "/fonts/jetbrains-mono.woff2",
    }

    def __init__(self, app, settings: Settings):
        self.app, self.settings, self.origins = app, settings, (settings.url,)
        self.host = urlsplit(settings.url).netloc.lower()
        secure = settings.url.startswith("https:")
        self.cookie = "__Host-astraforge" if secure else "astraforge_team"
        self.pages = SignInPages(app.accounts, app.sso, self.cookie, secure)
        self.trip = (
            "__Host-" if secure else ""
        ) + "astraforge-trip"  # Lax, because the provider sends the person back from another site
        self.trip_set = f"{self.trip}={{}}; HttpOnly; SameSite=Lax; Path=/; Max-Age={{}}" + (
            "; Secure" if secure else ""
        )

    def session(self, request: web.Request, name: str | None = None) -> str | None:
        name = name or self.cookie
        try:
            jar = SimpleCookie(request.headers.get("cookie", ""))
        except CookieError:
            return None
        return jar[name].value if name in jar else None

    def before(self, request: web.Request) -> web.Response | None:
        if request.headers.get("host", "").lower() not in (self.host, *self.settings.names):
            return web.json_response(421, {"error": "This address is not allowed."})
        if request.path in ("/oauth/token", "/oauth/device") and request.method == "POST":
            return self.grant(request)
        if request.path.startswith("/api/") and request.headers.get("authorization"):
            request.token = True  # from here on the cookie is ignored
        if request.path == "/scim" or request.path.startswith("/scim/"):
            return self.provision(request)
        hook = request.path.split("/")
        if len(hook) == 4 and hook[1] == "hooks" and hook[2] in self.app.hooks and request.method == "POST":
            size = request.headers.get("content-length") or "0"
            if not size.isdigit() or int(size) > 5_000_000:
                raise AppError("That is too large.")
            rung = self.app.hooks[hook[2]](hook[3], request.read(int(size)), request.headers)
            return web.json_response(
                200 if rung else 401, {} if rung else {"error": "The signature is missing or wrong."}
            )
        if request.path == "/auth/connect" and request.method == "GET":
            return web.carry_on(request.query)
        if not request.path.startswith("/auth/"):
            return None
        if request.path == "/auth/look" and request.method == "GET":
            return web.json_response(200, {**look(self.app.db), "providers": self.app.sso.public()})
        if request.path == "/auth/sso/callback" and request.method == "GET":
            return self.back(request)
        if request.method != "POST":
            raise NotFound("Not found.")
        if request.path == "/auth/sso/start":
            asked = web.own_body(self, request)
            given = lambda key: str(asked.get(key) or "")
            connect = (
                self.app.accounts.confirm(self.session(request), given("password"), given("code"), request.client)
                if asked.get("connect")
                else ""
            )
            tester = self.app.accounts.who(self.session(request)) if asked.get("test") else None
            if asked.get("test") and not (tester and tester.can("org.signin")):
                raise Forbidden("Only an administrator can test a company sign-in.")
            address, browser = self.app.sso.start(
                given("provider"), connect, given("invitation"), tester.id if tester else ""
            )
            answer = web.json_response(200, {"url": address})
            answer.headers["Set-Cookie"] = self.trip_set.format(browser, 600)
            return answer
        reply, cookie = self.pages.answer(
            request.path, web.own_body(self, request), request.client, self.session(request)
        )
        answer = web.json_response(200, reply)
        if cookie:
            answer.headers["Set-Cookie"] = cookie
        if request.path == "/auth/sign-out":
            answer.headers["Clear-Site-Data"] = '"cache"'
        return answer

    @staticmethod
    def _form(request: web.Request) -> tuple[dict, tuple[str, str] | None]:
        """A form as OAuth sends it, and the name and secret when they are in the header."""
        form, basic, header = (
            dict(
                parse_qsl(
                    request.read(min(int(request.headers.get("content-length") or 0), 10000)).decode("utf-8", "replace")
                )
            ),
            None,
            request.headers.get("authorization", ""),
        )
        if header[:6].lower() == "basic ":
            try:
                name, _, secret = base64.b64decode(header[6:], validate=True).decode().partition(":")
                basic = unquote_plus(name), unquote_plus(secret)
            except ValueError:
                basic = "", ""
        return form, basic

    def grant(self, request: web.Request) -> web.Response:
        form, basic = self._form(request)
        if self.app.guard:
            self.app.guard.pass_("from:" + request.client)
        if request.path == "/oauth/device":
            return web.json_response(
                200, self.app.tokens.begin_device(form.get("client_name", ""), form.get("scope", ""))
            )
        return web.json_response(*self.app.tokens.grant(form, basic))

    def provision(self, request: web.Request) -> web.Response:
        """SCIM requests bring their own token. The session cookie is never read here, so another website cannot use it."""
        header = request.headers.get("authorization", "")
        if request.path == "/scim/token" and request.method == "POST":
            form, basic = self._form(request)
            try:
                return web.json_response(200, self.app.scim.token(form, basic))
            except AppError:
                return web.json_response(401, {"error": "invalid_client"})
        if not request.path.startswith("/scim/v2/"):
            raise NotFound("Not found.")
        body = request.json() if request.method in ("POST", "PUT", "PATCH") else {}
        status, reply = self.app.scim.answer(
            request.method,
            request.path[len("/scim/v2/") :],
            request.query,
            body,
            header,
            request.headers.get("if-match", ""),
        )
        answer = web.Response(
            status,
            b"" if reply is None else json.dumps(reply, ensure_ascii=False).encode(),
            "application/scim+json; charset=utf-8",
        )
        if reply and "meta" in reply:
            answer.headers |= {"ETag": reply["meta"].get("version", ""), "Location": reply["meta"]["location"]}
        if status == 401:
            answer.headers["WWW-Authenticate"] = "Bearer"
        return answer

    def back(self, request: web.Request) -> web.Response:
        """The person comes back from their company's sign-in page."""
        try:
            found = self.app.sso.finish(request.query, self.session(request, self.trip), self.session(request))
        except AppError as exc:
            answer = web.page(
                exc.status, "You are not signed in", html.escape(str(exc)) + ' <a href="/">Go to the sign-in page</a>'
            )
            answer.headers["Set-Cookie"] = self.trip_set.format("", 0)
            return answer
        if not isinstance(found, str):
            lines = "</p><p>".join(html.escape(line) for line in found.lines)
            answer = web.page(
                200,
                "The sign-in works",
                f"{lines}</p><p>Nobody was signed in. Close this window, and go on in AstraForge.",
            )
            answer.headers["Set-Cookie"] = self.trip_set.format("", 0)
            return answer
        # The page loads the app by itself. A plain redirect would still count as coming from the other site, and the strict cookie would stay out.
        answer = web.page(200, "You are signed in", '<a href="/">Open AstraForge</a>')
        answer.body = answer.body.replace(b"<title>", b'<meta http-equiv="refresh" content="0;url=/"><title>', 1)
        answer.headers["Set-Cookie"] = self.pages.set.format(found)
        return answer

    def person(self, request: web.Request) -> access.Actor | None:
        if request.token:
            return self.app.tokens.who(request.headers["authorization"])
        return self.app.accounts.who(
            self.session(request),
            request.headers.get("user-agent", ""),
            touch="astraforge-background" not in request.headers,
        )

    def closed(self, request: web.Request) -> web.Response:
        if request.method != "GET":
            raise NotFound("Not found.")
        if request.path in self.PUBLIC:
            return web.static(request.path)
        if request.path == "/":
            return web.static("/signin.html")
        return web.page(401, "Sign in", "Open the start page to sign in.")


class Application:
    """The WSGI entry point."""

    def __init__(self, app, gate, settings: Settings):
        self.app, self.gate, self.settings, self.busy = app, gate, settings, web.Busy()
        self.extra = {"Strict-Transport-Security": "max-age=31536000"} if settings.url.startswith("https:") else {}

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "/").encode("latin-1").decode("utf-8", "replace")
        if path == "/health/live":
            return self.send(start_response, web.json_response(200, {"status": "ok"}))
        if path == "/health/ready":
            return self.send(start_response, self.ready())
        if path == "/metrics":
            return self.send(start_response, self.metrics(environ.get("HTTP_AUTHORIZATION", "")))
        state = monitor.begin(environ.get("HTTP_TRACEPARENT", ""))
        if not self.busy.enter():
            answer = web.json_response(503, {"error": "AstraForge is restarting. Try again in a moment."})
            answer.headers["Retry-After"] = "5"
            return self.send(start_response, answer)
        headers = {k[5:].replace("_", "-").lower(): v for k, v in environ.items() if k.startswith("HTTP_")}
        headers["content-type"], headers["content-length"] = (
            environ.get("CONTENT_TYPE", ""),
            environ.get("CONTENT_LENGTH", ""),
        )
        request = web.Request(
            environ["REQUEST_METHOD"],
            path,
            environ.get("QUERY_STRING", ""),
            headers,
            environ["wsgi.input"].read,
            client_address(environ.get("REMOTE_ADDR", ""), headers.get("x-forwarded-for", ""), self.settings.proxies),
        )
        try:
            answer = web.respond(self.app, self.gate, request)
        except BaseException:
            self.busy.leave()
            raise
        return Body(
            self.send(start_response, answer), self.busy, lambda: self.note(state, request.method, path, answer.status)
        )

    def send(self, start_response, answer: web.Response):
        headers = {**answer.all_headers(), **self.extra}
        start_response(f"{answer.status} {HTTPStatus(answer.status).phrase}", list(headers.items()))
        return [answer.body] if isinstance(answer.body, bytes) else answer.body

    @staticmethod
    def note(state: dict, method: str, path: str, status: int) -> None:
        """One line for each request. Paths can hold identifiers, so other addresses are named by their first part."""
        route = state["route"] or next((p for p in ("/auth/", "/scim/", "/oauth/", "/api/") if path.startswith(p)), "/")
        if route == "/api/live" and status == 200:
            return  # every open page asks this every few seconds
        seconds = time.monotonic() - state["started"]
        monitor.measures.took(
            "astraforge_request_seconds", "Time that requests took", seconds, route=route, method=method, status=status
        )
        monitor.event(
            "request",
            "info" if status < 500 else "error",
            route=route,
            method=method,
            status=status,
            seconds=round(seconds, 4),
        )

    def metrics(self, header: str) -> web.Response:
        """Only for a collector that knows ASTRAFORGE_METRICS_TOKEN."""
        token = os.environ.get("ASTRAFORGE_METRICS_TOKEN", "")
        if len(token) < 16 or not hmac.compare_digest(header, "Bearer " + token):
            return web.json_response(404, {"error": "Not found."})
        with access.acting_as(access.SYSTEM):
            jobs = {
                r["status"]: r["n"] for r in self.app.db.rows("SELECT status,count(*) AS n FROM jobs GROUP BY status")
            }
        gauges = {
            f"astraforge_jobs_{s}": (f"Jobs that are {s}", jobs.get(s, 0)) for s in ("waiting", "running", "dead")
        } | {
            "astraforge_open_requests": ("Requests that are being answered", self.busy.count),
            "astraforge_active": ("1 when this server may run jobs", float(self.app.release.active())),
        }
        return web.Response(200, monitor.measures.text(gauges).encode(), "text/plain; version=0.0.4; charset=utf-8")

    def ready(self) -> web.Response:
        try:
            if not self.busy.stopping:
                self.app.db.one("SELECT 1 AS ok")
                return web.json_response(200, {"status": "ok"})
        except Exception:
            pass  # the reason is for the log of the database, not for a public page
        return web.json_response(503, {"status": "not ready"})


class Body:
    """Passes the reply on and reports when it was sent or the visitor left."""

    def __init__(self, parts, busy: web.Busy, done=lambda: None):
        self.parts, self.busy, self.done, self.open = parts, busy, done, True

    def __iter__(self):
        return iter(self.parts)

    def close(self) -> None:
        if self.open:
            self.open = False
            try:
                getattr(self.parts, "close", lambda: None)()
            finally:
                self.busy.leave()
                self.done()


def protector() -> Envelope:
    path, service = os.environ.get("ASTRAFORGE_KEY_FILE"), os.environ.get("ASTRAFORGE_KEY_SERVICE")
    if not path and not service:
        raise SystemExit(
            "Set ASTRAFORGE_KEY_FILE to the master key file, or ASTRAFORGE_KEY_SERVICE to a key vault. Make a file with: astraforge keys create <file>"
        )
    try:
        older = FileKeys(Path(path)) if path else None
        return Envelope(open_service(service, older) if service else older)
    except KeyProblem as exc:
        raise SystemExit(str(exc)) from None


def key_command(action: str, file: Path | None) -> int:
    """astraforge keys create|rotate|prune"""
    try:
        if action == "create":
            FileKeys.create(file)
            print(f"Made {file}. Back it up now, apart from the database backup. Without it, saved keys are lost.")
            return 0
        envelope = protector()
        db = Database.open_default()
        try:
            vault = Vault(db, envelope)
            if action == "rotate":
                envelope.master.add()
                print(
                    "New master key added. Back up the key file again."
                    if isinstance(envelope.master, FileKeys)
                    else "The key service made a new version of the key."
                )
                print(f"{vault.rewrap()} saved keys now use it. Old master keys stay until: astraforge keys prune")
            else:
                gone = envelope.master.forget(vault.masters_in_use())
                print(
                    f"{len(gone)} unused master keys removed. Older database backups need an older copy of the key file."
                )
        finally:
            db.close()
        return 0
    except KeyProblem as exc:
        print(exc)
        return 1


def create(application: Application):
    s = application.settings
    # clear_untrusted_proxy_headers stays off because the list above decides which header to believe.
    return waitress.create_server(
        application,
        host=s.host,
        port=s.port,
        threads=16,
        connection_limit=2000,
        asyncore_use_poll=True,
        channel_timeout=60,
        ident=None,
        max_request_body_size=web.MAX_BODY,
        max_request_header_size=32768,
        clear_untrusted_proxy_headers=False,
    )


def serve() -> int:
    from .server import App, check_routes

    settings = Settings.from_environment()
    check_routes()
    app = App(protector=protector())
    app.vault.rewrap()  # also seals anything that was saved before encryption
    application = Application(app, TeamGate(app, settings), settings)
    server = create(application)

    monitor.on = True
    worker = Worker(
        app.jobs, allowed=app.release.active, beat=lambda: (app.release.beat(), app.guard and app.guard.write())
    )
    worker.start()
    app.live.start()

    def drain() -> None:
        end = time.monotonic() + DRAIN_SECONDS
        app.live.stop()
        application.busy.stop(DRAIN_SECONDS)
        worker.stop(max(1, end - time.monotonic()))
        time.sleep(0.3)  # let the last bytes leave
        signal.raise_signal(signal.SIGINT)

    def stop(number, frame) -> None:
        if application.busy.stopping:
            raise KeyboardInterrupt
        application.busy.stopping = True
        threading.Thread(target=drain, daemon=True).start()

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)
    print(
        f"AstraForge Convergence {__version__} for teams\nListening on {settings.host}:{settings.port} for {settings.url}",
        flush=True,
    )
    code = app.accounts.setup_code()
    if code:
        print(f"Nobody can sign in yet. Open {settings.url}/#setup and use this code once:\n{code}", flush=True)
    try:
        server.run()
    finally:
        server.close()
        if app.guard:
            app.guard.write()
        app.db.close()
        print("AstraForge stopped.", flush=True)
    return 0
