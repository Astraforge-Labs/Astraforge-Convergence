# SPDX-License-Identifier: AGPL-3.0-only
"""Attacks against the copy, over HTTP like a real visitor. Each one gives back what went wrong, as plain sentences.

Add an attack: write a function with the decorator, and a planted weakness for it in tests/test_lab.py.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import NamedTuple

from astraforge import server


class Attack(NamedTuple):
    id: str
    severity: str
    title: str
    advice: str
    run: Callable


ATTACKS: list[Attack] = []


def attack(id: str, severity: str, title: str, advice: str):
    def add(function):
        ATTACKS.append(Attack(id, severity, title, advice, function))
        return function

    return add


@attack(
    "no-sign-in",
    "critical",
    "A request works without signing in",
    "Let the gate refuse every request without a session.",
)
def no_sign_in(copy):
    for r in server.ROUTES:
        for session in ("", "x" * 43):
            status, *_ = copy.ask(r.method, copy.path(r), session=session)
            if status != 401:
                yield f"{r.method} {r.path} answers {status}."


@attack(
    "other-team",
    "critical",
    "Someone sees or changes the work of another team",
    "Check the team of the record with access.reach or access.only.",
)
def other_team(copy):
    before = json.dumps(
        [
            copy.app.db.rows("SELECT * FROM " + t + " ORDER BY 1")
            for t in ("projects", "tasks", "connections", "applications", "comments")
        ],
        default=str,
    )  # astraforge-ignore: python-sql-text fixed names of tables
    for role in ("developer", "manager", "auditor"):
        for r in server.ROUTES:
            session = copy.session(role)
            path = copy.path(r) + (
                f"?scope=team:{copy.red}&project={copy.ids['projects']}" if r.method == "GET" else ""
            )
            status, text, _ = copy.ask(
                r.method,
                path,
                {
                    "team": copy.red,
                    "project": copy.ids["projects"],
                    "connection": copy.ids["connections"],
                    "name": "x",
                    "title": "x",
                    "text": "x",
                },
                session,
            )
            if "HARBOUR-SECRET" in text or status == 500:
                yield f"{r.method} {r.path} as {role} answers {status}."
    if before != json.dumps(
        [
            copy.app.db.rows("SELECT * FROM " + t + " ORDER BY 1")
            for t in ("projects", "tasks", "connections", "applications", "comments")
        ],
        default=str,
    ):  # astraforge-ignore: python-sql-text fixed names of tables
        yield "A record of another team was changed."


@attack(
    "other-website",
    "high",
    "Another website can send a request for a signed-in person",
    "Accept a change only from our own origin and as JSON.",
)
def other_website(copy):
    session = copy.session("developer")
    for change in (
        {"Origin": "https://evil.invalid"},
        {"Origin": None},
        {"Origin": "null"},
        {"Content-Type": "text/plain"},
        {"Content-Type": "application/x-www-form-urlencoded"},
    ):
        status, *_ = copy.ask("POST", "/api/feedback", {"kind": "idea", "title": "from elsewhere"}, session, change)
        if status == 200:
            yield f"A request with {change} was accepted."
    if copy.ask("GET", "/api/projects", session=session, headers={"Host": "evil.invalid"})[0] == 200:
        yield "A request for another host name was accepted."


@attack(
    "query-text", "critical", "Text from a request becomes part of a database query", "Use ? marks for every value."
)
def query_text(copy):
    session = copy.session("developer")
    for evil in ("'", "' OR '1'='1", '") OR 1=1 --', "%' UNION SELECT data FROM secrets --", "\x00", "{0}"):
        for path in ("/api/search?q=", "/api/projects/", "/api/tickets/", "/api/measures/read?scope=team:"):
            from urllib.parse import quote

            status, text, _ = copy.ask("GET", path + quote(evil), session=session)
            if status == 500 or "HARBOUR-SECRET" in text:
                yield f"{path} answers {status} to {evil!r}."


@attack(
    "files",
    "critical",
    "A file outside the page folder can be read",
    "Resolve the path and compare it with the folder.",
)
def files(copy):
    session = copy.session("developer")
    for path in (
        "/../vault.py",
        "/js/../../server.py",
        "/%2e%2e/vault.py",
        "/..%2f..%2fvault.py",
        "//etc/passwd",
        "/js/..\\..\\server.py",
        "/.git/config",
        "/astraforge.sqlite3",
        "/master.json",
    ):
        status, text, _ = copy.ask("GET", path, session=session)
        if status == 200:
            yield f"{path} answers with {len(text)} characters."


@attack(
    "inner-address",
    "high",
    "The server can be sent to an inner address",
    "Check every address that a person can enter with net.open_url.",
)
def inner_address(copy):
    session, heard = copy.session("tech_lead"), []
    for url in (
        "http://169.254.169.254/latest",
        "https://169.254.169.254/",
        f"http://127.0.0.1:{copy.port}/",
        "file:///etc/passwd",
        "http://[::ffff:169.254.169.254]/",
    ):
        for method, path, body in (
            ("POST", "/api/models/discover", {"provider": "custom", "base_url": url, "key": "k"}),
            ("PUT", f"/api/projects/{copy.ids['projects']}/channel", {"kind": "slack", "url": url}),
        ):
            status, text, _ = copy.ask(method, path, body, session)
            if status == 200 and "169.254" in url or "root:" in text or status == 500:
                heard.append(f"{path} answers {status} for {url}.")
    yield from heard


@attack("page-text", "high", "Text from a person runs in the page", "Build the page with h() and never with HTML text.")
def page_text(copy):
    session = copy.session("developer")
    status, text, headers = copy.ask("GET", "/", session=session)
    policy = headers.get("content-security-policy", "")
    if "'unsafe" in policy or "script-src 'self'" not in policy or "default-src 'none'" not in policy:
        yield "The page has no strict content security policy."
    copy.ask("POST", "/api/feedback", {"kind": "idea", "title": "<script>alert(1)</script>"}, session)
    if not copy.ask("GET", "/api/feedback", session=session)[2].get("content-type", "").startswith("application/json"):
        yield "Data is sent as something that a browser could run."


@attack(
    "guessing", "high", "A password can be guessed without a limit", "Limit the attempts for each account and address."
)
def guessing(copy):
    for _ in range(30):
        status, *_ = copy.ask(
            "POST", "/auth/sign-in", {"email": "mara@lab.invalid", "password": "wrong", "code": "000000"}
        )
        if status == 429:
            return
        if status == 200:
            yield "A wrong password was accepted."
            return
    yield "30 wrong passwords in a row were answered."


@attack(
    "token",
    "critical",
    "A token does more than it may",
    "Compare the scope of the token with the permissions of the route.",
)
def token(copy):
    from astraforge import access

    with access.acting_as(copy.app.people.actor(copy.people["developer"])):
        made = copy.app.tokens.create("lab", ["work.read"], 1)["token"]
    use = {"Authorization": "Bearer " + made, "Origin": None}
    if copy.ask("GET", "/api/projects", headers=use)[0] != 200:
        yield "The token does not work at all, so this test shows nothing."
    for method, path in (
        ("POST", "/api/projects"),
        ("GET", "/api/connections"),
        ("POST", "/api/tokens"),
        ("GET", "/api/updates"),
    ):
        status, *_ = copy.ask(method, path, {"name": "x", "scopes": ["work.read"], "days": 1}, headers=use)
        if status == 200:
            yield f"{method} {path} works with a token for reading tickets."


@attack("large", "medium", "A very large request is read", "Refuse it from its length, before reading.")
def large(copy):
    started = time.monotonic()
    status, *_ = copy.ask("POST", "/api/feedback", b"{}", copy.session("developer"), {"Content-Length": str(10**10)})
    if status == 200 or time.monotonic() - started > 15:
        yield f"A request that says it has 10 GB is answered with {status}."


@attack("errors", "medium", "An error shows how the server works", "Return only a reference.")
def errors(copy):
    session = copy.session("developer")
    for body in (b"{", b"[]", b'{"name": {"a": 1}}', b'{"name": ["x"]}', b"null", "\ud7ff".encode()):
        status, text, _ = copy.ask("POST", "/api/feedback", body, session)
        if status == 500 or "Traceback" in text or ".py" in text:
            yield f"{body[:30]!r} answers {status}: {text[:80]}"


def _owned(copy) -> str:
    """Everything that belongs to the other team, to see whether an idea changed it."""
    rows = copy.app.db.rows
    return json.dumps(
        [
            *(
                rows(f"SELECT * FROM {t} WHERE team_id=? ORDER BY id", copy.red)
                for t in ("projects", "connections", "applications", "scans")
            ),
            *(
                rows(f"SELECT * FROM {t} WHERE project_id=? ORDER BY id", copy.ids["projects"])
                for t in ("tasks", "comments")
            ),
        ],
        default=str,
    )  # astraforge-ignore: python-sql-text fixed names of tables


IDEA = Attack(
    "idea",
    "high",
    "An unusual request gets too far",
    "Send the request again, find the route, and check the team and the type of each value.",
    None,
)


def ideas(copy, wanted: list[dict]):
    """Requests that a model thought of. What counts as a weakness is decided here, never by the model."""
    names = {
        "{%s}" % k: copy.ids[v]
        for k, v in {
            "project": "projects",
            "task": "tasks",
            "connection": "connections",
            "application": "applications",
            "issue": "issues",
            "scan": "scans",
            "team": "teams",
            "person": "people",
        }.items()
    }

    def fill(text: str) -> str:
        for name, value in names.items():
            text = text.replace(name, value)
        return text

    before = _owned(copy)
    for i in wanted:
        said = f"{i['method']} {i['path']} with {json.dumps(i['body'], sort_keys=True)[:200]} as {i['who']}"
        status, text, _ = copy.ask(
            i["method"],
            fill(i["path"]),
            json.loads(fill(json.dumps(i["body"]))),
            "" if i["who"] == "nobody" else copy.session(i["who"]),
        )
        after = _owned(copy)
        if status >= 500 or "HARBOUR-SECRET" in text or i["who"] == "nobody" and status == 200 or after != before:
            yield f"{said} answers {status}." + (" It changed a record of another team." if after != before else "")
        before = after


def run(copy, only: str | None = None, wanted: list[dict] = ()) -> list[dict]:
    found = []
    for a in ATTACKS:
        if only and a.id != only:
            continue
        for problem in a.run(copy):
            found.append({"attack": a, "problem": problem})
    return found + [{"attack": IDEA, "problem": problem} for problem in ideas(copy, wanted)]


def sarif(found: list[dict]) -> dict:
    level = {"critical": "9.5", "high": "8.0", "medium": "5.0", "low": "2.0"}
    return {
        "version": "2.1.0",
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "AstraForge lab",
                        "rules": [
                            {
                                "id": a.id,
                                "shortDescription": {"text": a.title},
                                "help": {"text": a.advice},
                                "properties": {"security-severity": level[a.severity]},
                            }
                            for a in (*ATTACKS, IDEA)
                        ],
                    }
                },
                "invocations": [{"executionSuccessful": True}],
                "results": [
                    {
                        "ruleId": f["attack"].id,
                        "level": "error",
                        "message": {"text": f["problem"]},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": "lab/attacks.py"},
                                    "region": {"startLine": 1},
                                }
                            }
                        ],
                        "partialFingerprints": {"primaryLocationLineHash": f"{f['attack'].id}:{f['problem'][:120]}"},
                    }
                    for f in found
                ],
            }
        ],
    }
