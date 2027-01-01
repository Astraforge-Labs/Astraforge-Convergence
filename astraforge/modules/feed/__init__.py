# SPDX-License-Identifier: AGPL-3.0-only
"""Sends the history to a tool that watches for attacks: Microsoft Sentinel, Splunk, any tool with syslog over TLS, or an own address.

Each event is sent in the order of its seal, and the number of the last one that arrived is kept. When the tool is away, the events
wait here and follow later. It may get one twice, and never misses one. What goes out is what the history holds: no chat, no key.
"""

from __future__ import annotations

import datetime
import json
import re
import socket
import ssl
import time
from contextlib import suppress
from urllib.parse import urlencode, urlsplit

from ... import __version__, access, net
from ...errors import AppError, ServiceError
from ...history import log
from ...routing import Routes
from .. import Module, Tab

routes = Routes()
KINDS = {
    "sentinel": "Microsoft Sentinel (logs ingestion)",
    "splunk": "Splunk (HTTP event collector)",
    "syslog": "Syslog over TLS",
    "https": "An own HTTPS address",
}
ID, STREAM, RULE = (
    re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"),
    re.compile(r"Custom-[A-Za-z0-9_]{1,60}"),
    re.compile(r"dcr-[0-9a-f]{32}"),
)
BATCH, LATE = 200, 6 * 3600
FIELDS = "s.number,a.time,a.event,a.action,a.target,a.result,a.team_id,a.person_id,a.person,a.item,EXISTS(SELECT 1 FROM named n WHERE n.item_id=a.item) AS closed"


def _iso(moment: float) -> str:
    return (
        datetime.datetime.fromtimestamp(moment, datetime.UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    )


class Feed:
    def __init__(self, app):
        self.app, self.db, self.bearer = app, app.db, ("", 0.0)
        app.second.handle("feed", ("app.system",), lambda item, p: self._store(p))
        if app.db.shared:  # only there the history is sealed, and a single person needs no such tool
            app.jobs.every("feed.send", 60, lambda payload, job: {"sent": self.send()})

    # -- settings ---------------------------------------------------------------------------
    def settings(self) -> dict:
        return {
            "on": False,
            "kind": "syslog",
            "address": "",
            "tenant": "",
            "client": "",
            "rule": "",
            "stream": "",
            "secret": "",
            **json.loads(self.db.setting("feed", "{}")),
        }

    def _state(self) -> dict:
        return {"number": 0, "time": 0, "since": 0, "error": "", **json.loads(self.db.setting("feed_state", "{}"))}

    def show(self) -> dict:
        s, state = self.settings(), self._state()
        with access.acting_as(access.SYSTEM):
            waiting = (
                self.db.one("SELECT count(*) AS n FROM seals WHERE number>?", state["number"])["n"] if s["on"] else 0
            )
        return {
            **{k: s[k] for k in ("on", "kind", "address", "tenant", "client", "rule", "stream")},
            "secret": bool(s["secret"]),
            "kinds": KINDS,
            "waiting": waiting,
            "last": state["time"] or None,
            "error": state["error"],
        }

    def _checked(self, data: dict) -> dict:
        old = self.settings()
        new = {
            **old,
            "on": data.get("on") is True,
            **{
                k: str(data.get(k, old[k]) or "").strip()
                for k in ("kind", "address", "tenant", "client", "rule", "stream")
            },
        }
        if new["kind"] not in KINDS:
            raise AppError("Choose a value from the list.")
        try:
            parts = urlsplit(new["address"])
            port = parts.port
        except ValueError:
            raise AppError("That address is not valid.") from None
        wanted = "tls" if new["kind"] == "syslog" else "https"
        if new["on"] or new["address"]:
            if (
                parts.scheme != wanted
                or not parts.hostname
                or parts.username
                or parts.password
                or parts.fragment
                or wanted == "tls"
                and (not port or parts.path or parts.query)
            ):
                raise AppError(
                    "Enter an address such as tls://logs.example.com:6514."
                    if wanted == "tls"
                    else "Enter an address that starts with https://."
                )
        if new["kind"] == "sentinel" and new["on"]:
            if (
                not ID.fullmatch(new["tenant"].lower())
                or not ID.fullmatch(new["client"].lower())
                or not RULE.fullmatch(new["rule"])
                or not STREAM.fullmatch(new["stream"])
                or parts.path.strip("/")
                or parts.query
            ):
                raise AppError(
                    "Sentinel needs the address of the data collection endpoint, the directory ID, the application ID, the immutable ID of the rule (dcr-…) and the stream (Custom-…)."
                )
        if secret := str(data.get("secret") or "").strip():
            new["secret"] = self.app.vault.put({"secret": secret}, old["secret"] or None)
        elif urlsplit(old["address"]).netloc != parts.netloc and old["secret"]:
            raise AppError("Enter the secret again. A stored one is never sent to another address.")
        if new["on"] and new["kind"] in ("sentinel", "splunk") and not new["secret"]:
            raise AppError("Enter the secret.")
        return new

    def save(self, data: dict) -> dict:
        old, new = self.settings(), self._checked(data)
        if old["on"] and (
            not new["on"] or any(old[k] != new[k] for k in ("kind", "address", "tenant", "client", "rule", "stream"))
        ):  # whoever hides something begins here
            if waits := self.app.second.need(
                "feed",
                access.EVERYWHERE,
                "feed",
                "The feed for security tools",
                ["It stops" if not new["on"] else f"It goes to {new['address']} from now on"],
                new,
            ):
                return waits
        return self._store(new)

    def _store(self, new: dict) -> dict:
        old = self.settings()
        if (
            new["on"] and not old["on"] and self.db.shared
        ):  # it starts with this change. What was before is in the history and its copy
            self.app.history.seal()
            with access.acting_as(access.SYSTEM):
                last = self.db.one("SELECT coalesce(max(number),0) AS n FROM seals")["n"]
            self.db.set_setting("feed_state", json.dumps({**self._state(), "number": last, "since": 0, "error": ""}))
        self.db.set_setting("feed", json.dumps(new))
        self.bearer = ("", 0.0)
        with self.db.write() as db:
            log(
                db,
                "feed.changed",
                "The feed for security tools",
                before={"on": old["on"], "to": old["address"]},
                after={"on": new["on"], "to": new["address"]},
            )
        return self.show()

    # -- sending ------------------------------------------------------------------------------
    def _events(self, after: int) -> list[dict]:
        with access.acting_as(access.SYSTEM):
            rows = self.db.rows(
                f"SELECT {FIELDS} FROM seals s JOIN activity a ON a.id=s.activity_id WHERE s.number>? ORDER BY s.number LIMIT {BATCH}",  # astraforge-ignore: python-sql-text our own columns
                after,
            )
        return [
            {
                "number": r["number"],
                "time": _iso(r["time"]),
                "event": r["event"],
                "action": r["action"],
                "target": "Something confidential" if r["closed"] else r["target"],
                "result": r["result"],
                "team": r["team_id"],
                "person_id": r["person_id"],
                "person": r["person"],
                "item": r["item"],
                "app": "AstraForge Convergence",
                "version": __version__,
            }
            for r in rows
        ]

    def send(self) -> int:
        """Everything that waits. A mistake keeps the place, so the next minute goes on from there."""
        s, sent = self.settings(), 0
        if not s["on"]:
            return 0
        while events := self._events((state := self._state())["number"]):
            try:
                getattr(self, "_" + s["kind"])(s, events)
            except (AppError, OSError, KeyError) as exc:
                since = state["since"] or time.time()
                error = str(exc) if isinstance(exc, AppError) else f"The tool did not answer ({type(exc).__name__})."
                self.db.set_setting("feed_state", json.dumps({**state, "since": since, "error": error[:300]}))
                if time.time() - since > LATE:
                    with access.acting_as(access.SYSTEM), self.db.write() as db:
                        self.app.notices.say(
                            db,
                            access.EVERYWHERE,
                            {p["id"] for p in self.app.people.who_can("app.system", access.EVERYWHERE)},
                            "waiting",
                            "The security tool has not taken the history for hours. Nothing is lost, but nobody watches it",
                            "admin/feed",
                            right="app.system",
                            once=f"feed:{int(since)}:{int(time.time() // 86400)}",
                        )
                break
            sent += len(events)
            self.db.set_setting(
                "feed_state", json.dumps({"number": events[-1]["number"], "time": time.time(), "since": 0, "error": ""})
            )
            if len(events) < BATCH:
                break
        return sent

    def test(self) -> dict:
        """One event that says it is a test."""
        s = self.settings()
        if not s["address"]:
            raise AppError("Save the settings first.")
        event = {
            "number": 0,
            "time": _iso(time.time()),
            "event": "feed.test",
            "action": "A test",
            "target": "The feed for security tools",
            "result": "done",
            "team": "",
            "person_id": access.current().id,
            "person": access.current().name,
            "item": "",
            "app": "AstraForge Convergence",
            "version": __version__,
        }
        try:
            getattr(self, "_" + s["kind"])(s, [event])
        except OSError as exc:
            raise ServiceError(f"The tool did not answer ({type(exc).__name__}).") from None
        return {}

    def _secret(self, s: dict) -> str:
        return self.app.vault.get(s["secret"])["secret"] if s["secret"] else ""

    @staticmethod
    def _post(address: str, body: bytes, headers: dict) -> None:
        with net.open_url(
            address,
            method="POST",
            headers={"Content-Type": "application/json", **headers},
            body=body,
            timeout=20,
            allow_private=True,
        ) as reply:
            net.read_limited(reply, 1_000_000)
            if not 200 <= reply.status < 300:
                raise ServiceError(net.explain(reply.status, urlsplit(address).hostname), reply.status)

    def _https(self, s: dict, events: list[dict]) -> None:
        secret = self._secret(s)
        self._post(s["address"], json.dumps(events).encode(), {"Authorization": "Bearer " + secret} if secret else {})

    def _splunk(self, s: dict, events: list[dict]) -> None:
        place = s["address"].rstrip("/")
        body = "".join(
            json.dumps(
                {
                    "time": datetime.datetime.fromisoformat(e["time"].replace("Z", "+00:00")).timestamp(),
                    "source": "astraforge",
                    "sourcetype": "_json",
                    "event": e,
                }
            )
            for e in events
        )
        self._post(
            place if "/services/collector" in place else place + "/services/collector/event",
            body.encode(),
            {"Authorization": "Splunk " + self._secret(s)},
        )

    def _sentinel(self, s: dict, events: list[dict]) -> None:
        token, ends = self.bearer
        if ends < time.time() + 120:
            form = {
                "grant_type": "client_credentials",
                "client_id": s["client"],
                "client_secret": self._secret(s),
                "scope": "https://monitor.azure.com/.default",
            }
            reply = net.request_json(
                f"https://login.microsoftonline.com/{s['tenant']}/oauth2/v2.0/token", form=urlencode(form), timeout=10
            )
            self.bearer = token, _ = reply["access_token"], time.time() + float(reply.get("expires_in") or 3600)
        rows = [
            {"TimeGenerated": e["time"], **{k[0].upper() + k[1:]: v for k, v in e.items() if k != "time"}}
            for e in events
        ]
        self._post(
            f"{s['address'].rstrip('/')}/dataCollectionRules/{s['rule']}/streams/{s['stream']}?api-version=2023-01-01",
            json.dumps(rows).encode(),
            {"Authorization": "Bearer " + token},
        )

    def _syslog(self, s: dict, events: list[dict]) -> None:
        """RFC 5424 messages, each with its length in front as RFC 5425 wants it. The other side has to show a valid certificate."""
        parts = urlsplit(s["address"])
        address, _ = net._resolve(parts.hostname, parts.port, True)
        with socket.create_connection((address, parts.port), 15) as raw, self._safe(raw, parts.hostname) as link:
            for e in events:
                line = f"<110>1 {e['time']} {self._host()} astraforge - {re.sub(r'[^!-~]', '', e['event'])[:32] or '-'} - {json.dumps(e)}".encode()  # facility 13 (audit), severity 6
                link.sendall(str(len(line)).encode() + b" " + line)
            with suppress(
                OSError
            ):  # many receivers close without a word. This protocol cannot say that everything was read, HTTPS can
                link.unwrap()

    @staticmethod
    def _safe(raw, name: str):
        return ssl.create_default_context().wrap_socket(raw, server_hostname=name)

    @staticmethod
    def _host() -> str:
        return re.sub(r"[^!-~]", "", socket.gethostname())[:255] or "-"


@routes("GET", "/api/feed", "app.system")
def show(app, q):
    return app.part("feed").show()


@routes("PUT", "/api/feed", "app.system")
def save(app, q):
    return app.part("feed").save(q)


@routes("POST", "/api/feed/test", "app.system")
def test(app, q):
    return app.part("feed").test()


module = Module(
    id="feed",
    name="Feed for security tools",
    about="Sends the history to Microsoft Sentinel, Splunk or another tool that watches for attacks.",
    start=Feed,
    routes=routes,
    events={"feed.changed": "Changed the feed for security tools"},
    tab=Tab("Security tools", "settings", after="mail,updates", permission="app.system", server=True),
)
