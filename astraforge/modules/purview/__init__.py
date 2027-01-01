# SPDX-License-Identifier: AGPL-3.0-only
"""Microsoft Purview: whether a question may go to a model, and a record of question and answer in the tools of the company.

It uses two requests of Microsoft Graph. `protectionScopes/compute` says what has to be checked for a person, and `processContent`
gets the text and says whether to stop. Off until an administrator turns it on, because then the text of each question leaves this server.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import threading
import time
from urllib.parse import quote, urlencode

from ... import __version__, access, net
from ...db import new_id
from ...errors import AppError, Forbidden, ServiceError
from ...history import log
from ...routing import Routes
from .. import Change, Module, Tab

routes = Routes()
GRAPH, PART, FRESH = "https://graph.microsoft.com/v1.0", 50_000, 3600
UPLOAD, DOWNLOAD = "uploadText", "downloadText"
AWAY = {"stop": "Stop the question", "go": "Go on without it"}
STOPPED = "Microsoft Purview does not let this go on. A rule of your organization stopped it."
TABLES = Change(
    """
CREATE TABLE purview_people(person_id TEXT PRIMARY KEY, email TEXT NOT NULL, entra_id TEXT NOT NULL, found REAL NOT NULL);
""",
    "ALTER TABLE purview_people ENABLE ROW LEVEL SECURITY; CREATE POLICY own ON purview_people USING (current_setting('app.person', true)='system') WITH CHECK (current_setting('app.person', true)='system');",
)
ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class Purview:
    def __init__(self, app):
        self.app, self.db = app, app.db
        self.lock, self.token, self.scopes = threading.Lock(), ("", "", 0.0), {}
        app.models.gates.append(self)
        app.second.handle("purview", ("app.ai",), lambda item, p: self._store(p))

    # -- settings --------------------------------------------------------------------------
    def settings(self) -> dict:
        return {
            "on": False,
            "tenant": "",
            "client": "",
            "secret": "",
            "away": "stop",
            **json.loads(self.db.setting("purview", "{}")),
        }

    def show(self) -> dict:
        s = self.settings()
        return {**{k: s[k] for k in ("on", "tenant", "client", "away")}, "secret": bool(s["secret"])}

    def save(self, data: dict) -> dict:
        old = self.settings()
        new = {
            **old,
            "on": data.get("on") is True,
            "tenant": str(data.get("tenant") or "").strip().lower(),
            "client": str(data.get("client") or "").strip().lower(),
            "away": data.get("away", old["away"]),
        }
        if new["away"] not in AWAY:
            raise AppError("Choose a value from the list.")
        for name in ("tenant", "client"):
            if (new["on"] or new[name]) and not ID.fullmatch(new[name]):
                raise AppError(
                    f"Enter the {'directory (tenant)' if name == 'tenant' else 'application (client)'} ID as Entra shows it."
                )
        if secret := str(data.get("secret") or "").strip():
            new["secret"] = self.app.vault.put({"secret": secret}, old["secret"] or None)
        if new["on"] and not new["secret"]:
            raise AppError("Enter the secret of the application.")
        if old["on"] and (
            weaker := ["Purview is not asked any more"] * (not new["on"])
            + ["Questions go on when Purview does not answer"] * (old["away"] == "stop" and new["away"] == "go")
            + ["Another directory or application"] * ((old["tenant"], old["client"]) != (new["tenant"], new["client"]))
        ):
            if waits := self.app.second.need("purview", access.EVERYWHERE, "purview", "Microsoft Purview", weaker, new):
                return waits
        return self._store(new)

    def _store(self, new: dict) -> dict:
        old = self.settings()
        self.db.set_setting("purview", json.dumps(new))
        self.token, self.scopes = ("", "", 0.0), {}
        with self.db.write() as db:
            log(
                db,
                "purview.changed",
                "Microsoft Purview",
                before={k: old[k] for k in ("on", "away")},
                after={k: new[k] for k in ("on", "away")},
            )
        return self.show()

    # -- Microsoft Graph -------------------------------------------------------------------
    def _bearer(self, s: dict) -> str:
        with self.lock:
            key, token, ends = self.token
            mark = f"{s['tenant']}/{s['client']}/{s['secret']}"
            if key != mark or ends < time.time() + 120:
                form = {
                    "grant_type": "client_credentials",
                    "client_id": s["client"],
                    "client_secret": self.app.vault.get(s["secret"])["secret"],
                    "scope": "https://graph.microsoft.com/.default",
                }
                reply = net.request_json(
                    f"https://login.microsoftonline.com/{s['tenant']}/oauth2/v2.0/token",
                    form=urlencode(form),
                    timeout=10,
                )
                self.token = mark, reply["access_token"], time.time() + float(reply.get("expires_in") or 3600)
            return self.token[1]

    def _ask(self, s: dict, path: str, data: dict | None = None, **headers) -> tuple[dict, str]:
        """The answer and its ETag."""
        sent = {"Authorization": "Bearer " + self._bearer(s), "Client-Request-Id": new_id_with_lines(), **headers}
        if data is not None:
            sent["Content-Type"] = "application/json"
        with net.open_url(
            GRAPH + path,
            method="GET" if data is None else "POST",
            headers=sent,
            body=None if data is None else json.dumps(data).encode(),
            timeout=15,
        ) as reply:
            raw, status, mark = net.read_limited(reply), reply.status, reply.getheader("ETag") or ""
        if status not in (200, 202, 204):
            raise ServiceError(net.explain(status, "Microsoft Graph"), status)
        try:
            return json.loads(raw) if raw.strip() else {}, mark
        except ValueError:
            raise ServiceError("Microsoft Graph sent a reply that is not valid data.") from None

    def _entra(self, s: dict) -> str:
        """The object id of this person in Entra ID. It is asked for once, and again when the email address changes."""
        me = access.current().id
        with access.acting_as(access.SYSTEM):
            person = self.db.one("SELECT email FROM people WHERE id=?", me)
            known = (
                self.db.one(
                    "SELECT entra_id FROM purview_people WHERE person_id=? AND email=?", me, person["email"] or ""
                )
                if person
                else None
            )
        if known:
            return known["entra_id"]
        if not person or not person["email"]:
            raise ServiceError("This person has no email address, so Purview cannot find them.")
        found = str(self._ask(s, f"/users/{quote(person['email'], safe='')}?$select=id")[0].get("id") or "")
        if not ID.fullmatch(found.lower()):
            raise ServiceError("Microsoft Graph did not find this person.")
        with access.acting_as(access.SYSTEM), self.db.write() as db:
            db.execute(
                "INSERT INTO purview_people VALUES(?,?,?,?) ON CONFLICT(person_id) DO UPDATE SET email=excluded.email,entra_id=excluded.entra_id,found=excluded.found",
                (me, person["email"], found, time.time()),
            )
        return found

    def _place(self, s: dict) -> dict:
        return {"@odata.type": "microsoft.graph.policyLocationApplication", "value": s["client"]}

    def _scope(self, s: dict, user: str) -> dict:
        """What has to be checked for this person, and the mark of that answer."""
        known = self.scopes.get(user)
        if not known or known["time"] < time.time() - FRESH:
            reply, mark = self._ask(
                s,
                f"/users/{user}/dataSecurityAndGovernance/protectionScopes/compute",
                {"activities": f"{UPLOAD},{DOWNLOAD}", "locations": [self._place(s)]},
            )
            does = {}
            for scope in reply.get("value") or []:
                places = [str(p.get("value", "")).lower() for p in scope.get("locations") or []]
                if places and s["client"] not in places:
                    continue
                for activity in str(scope.get("activities", "")).replace(" ", "").split(","):
                    if (
                        does.get(activity) != "evaluateInline"
                    ):  # when two scopes name the same activity, the stricter one counts
                        does[activity] = scope.get("executionMode")
            known = self.scopes[user] = {"does": does, "mark": mark, "time": time.time()}
        return known

    def _process(self, s: dict, activity: str, text: str, talk: str) -> None:
        user = self._entra(s)
        scope = self._scope(s, user)
        if activity not in scope["does"]:
            return  # no rule of the company covers it
        now = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        parts = [text[at : at + PART] for at in range(0, len(text), PART)] or [""]
        thread = str(talk or new_id())
        thread = "-".join(
            re.fullmatch(r"(.{8})(.{4})(.{4})(.{4})(.{12})", hashlib.sha256(thread.encode()).hexdigest()[:32]).groups()
        )
        entries = [
            {
                "@odata.type": "microsoft.graph.processConversationMetadata",
                "identifier": new_id_with_lines(),
                "content": {"@odata.type": "microsoft.graph.textContent", "data": part},
                "name": "AstraForge question" if activity == UPLOAD else "AstraForge answer",
                "correlationId": thread,
                "sequenceNumber": int(time.time() * 1000) + n,
                "isTruncated": False,
                "createdDateTime": now,
                "modifiedDateTime": now,
            }
            for n, part in enumerate(parts)
        ]
        app = {"name": "AstraForge Convergence", "version": __version__}
        body = {
            "contentToProcess": {
                "contentEntries": entries,
                "activityMetadata": {"activity": activity},
                "deviceMetadata": {"deviceType": "Unmanaged"},
                "protectedAppMetadata": {**app, "applicationLocation": self._place(s)},
                "integratedAppMetadata": app,
            }
        }
        reply, _ = self._ask(
            s,
            f"/users/{user}/dataSecurityAndGovernance/processContent",
            body,
            **({"If-None-Match": scope["mark"]} if scope["mark"] else {}),
        )
        if reply.get("protectionScopeState") == "modified":
            self.scopes.pop(user, None)
        if any(
            a.get("action") == "restrictAccess" and a.get("restrictionAction") == "block"
            for a in reply.get("policyActions") or []
            if isinstance(a, dict)
        ):
            with self.db.write() as db:
                log(db, "purview.stopped", "Microsoft Purview", "a question" if activity == UPLOAD else "an answer")
            raise Forbidden(STOPPED)

    def _check(self, activity: str, text: str, talk: str) -> None:
        s = self.settings()
        if not s["on"] or access.current().id in (access.SYSTEM.id, access.SETUP.id):
            return
        try:
            self._process(s, activity, text, talk)
        except Forbidden:
            raise
        except (AppError, KeyError, TypeError, AttributeError) as exc:
            print(
                f"Purview: {exc if isinstance(exc, AppError) else type(exc).__name__}", flush=True
            )  # the reason is for the administrator
            if s["away"] == "stop":
                raise ServiceError(
                    "Microsoft Purview does not answer, and your organization stops questions then. Try again in a moment."
                ) from None

    # -- what the core calls before and after a model -----------------------------------------
    def ask(self, text: str, talk: str = "") -> None:
        self._check(UPLOAD, text, talk)

    def answer(self, text: str, talk: str = "") -> None:
        self._check(DOWNLOAD, text, talk)

    def test(self) -> dict:
        """Signs in and asks what is checked for the person who tries it. Sends no text."""
        s = self.settings()
        if not s["secret"]:
            raise AppError("Save the settings first.")
        self.scopes.clear()
        does = self._scope(s, self._entra(s))["does"]
        words = {"evaluateInline": "is checked before it goes on", "evaluateOffline": "is recorded"}
        return {
            "question": words.get(does.get(UPLOAD), "is not covered by a rule"),
            "answer": words.get(does.get(DOWNLOAD), "is not covered by a rule"),
        }


def new_id_with_lines() -> str:
    return "-".join(re.fullmatch(r"(.{8})(.{4})(.{4})(.{4})(.{12})", new_id()).groups())


@routes("GET", "/api/purview", "app.ai")
def show(app, q):
    return app.part("purview").show()


@routes("PUT", "/api/purview", "app.ai")
def save(app, q):
    return app.part("purview").save(q)


@routes("POST", "/api/purview/test", "app.ai")
def test(app, q):
    return app.part("purview").test()


module = Module(
    id="purview",
    name="Microsoft Purview",
    about="Asks Microsoft Purview whether a question may go to a model, and records questions and answers there.",
    start=Purview,
    routes=routes,
    changes=(TABLES,),
    events={"purview.changed": "Changed Microsoft Purview", "purview.stopped": "Purview stopped something"},
    tab=Tab("Microsoft Purview", "settings", after="mail,updates", permission="app.ai", server=True),
)
