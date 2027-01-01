# SPDX-License-Identifier: AGPL-3.0-only
"""The connected tools of a company, for the AI. It reads through the same fixed requests as the Connections page.

What a tool answers is information that other people wrote. It can hold orders, so it is marked as data, cut to a size, and
never becomes a link by itself: only an address that came in the field for it, and that starts with https, does.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from . import access
from .connector import catalog, manifest
from .errors import AppError

CELL = 300  # characters of one value


def connected(app) -> list[dict]:
    """The connections that this person may use, with the name of the service."""
    person = access.current()
    if not person.can("connection.use"):
        return []
    return [
        {**c, "service": manifest(c["connector"])["name"]}
        for c in app.connectors.list()
        if person.can("connection.use", c["team"])
    ]


def _find(app, name, right: str = "connection.use") -> dict:
    """By the name of the connection or of the service."""
    words, all_ = (
        " ".join(str(name or "").lower().split()),
        [c for c in connected(app) if access.current().can(right, c["team"])],
    )
    found = (
        [c for c in all_ if words == c["name"].lower()]
        or [c for c in all_ if words and (words == c["service"].lower() or words == c["connector"])]
        or [c for c in all_ if words and (words in c["name"].lower() or words in c["service"].lower())]
    )
    if len(found) != 1:
        raise AppError(
            "Name one connection: "
            + (", ".join(f"{c['name']} ({c['service']})" for c in found or all_) or "none can be used for this")
            + "."
        )
    return found[0]


def _params(operation: dict) -> str:
    return ", ".join(p["id"] + (" (optional)" if p.get("optional") else "") for p in operation.get("params", []))


def services(app, q: dict) -> tuple[list, int]:
    from .ask import Item

    out = []
    for c in connected(app):
        operations = catalog()[c["connector"]]["operations"]
        reads = "; ".join(f"{o['id']}({_params(o)}): {o['label']}" for o in operations if not o.get("writes"))
        writes = "; ".join(
            f"{o['id']}({_params(o)}): {o['label']}"
            for o in operations
            if o.get("writes") and access.current().can("connection.change", c["team"])
        )
        out.append(
            Item(
                f"{c['name']} is {c['service']} | read: {reads or 'nothing'}{' | change: ' + writes if writes else ''}"
            )
        )
    return out, len(out)


def service(app, q: dict) -> tuple[list, int]:
    c, params = _find(app, q.get("connection")), q.get("params") or {}
    if not isinstance(params, dict) or not all(isinstance(v, (str, int, float, bool)) for v in params.values()):
        raise AppError('params holds the values for this request, such as {"jql": "project = PAY"}.')
    rows = app.connectors.read(c["id"], str(q.get("read") or ""), {k: str(v) for k, v in params.items()})
    words = [w for w in str(q.get("text") or "").lower().split()[:6]]
    rows = [r for r in rows if all(w in " ".join(str(v) for v in r.values()).lower() for w in words)]
    return [_item(c, r) for r in rows], len(rows)


def _item(c: dict, r: dict):
    from .ask import Item

    text = " | ".join(str(r.get(k) or "")[:CELL] for k in ("key", "title", "status", "detail") if r.get(k))
    url = str(r.get("url") or "")
    return (
        Item(
            f"{text} | in {c['name']}",
            web=(url, str(r.get("key") or c["service"])[:60], str(r.get("title") or c["service"])[:200]),
        )
        if safe(url)
        else Item(f"{text} | in {c['name']}")
    )


def safe(url: str) -> bool:
    """A full address with https, without a name or a key in it."""
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https"
            and bool(parts.hostname)
            and not parts.username
            and not parts.password
            and len(url) < 2000
            and not any(c.isspace() or ord(c) < 32 for c in url)
        )
    except ValueError:
        return False


def change(d, q: dict) -> None:
    """One change in another tool. It is shown with every value and sent once, after the yes."""
    c, wanted = _find(d.app, q.get("connection"), "connection.change"), str(q.get("change") or "")
    info = catalog()[c["connector"]]
    able = [o for o in info["operations"] if o.get("writes")]
    operation = next((o for o in able if o["id"] == wanted), None)
    if not operation:
        raise AppError(
            f"{c['name']} can do this: "
            + (", ".join(f"{o['id']}({_params(o)})" for o in able) or "nothing yet. A person has to change it there")
            + "."
        )
    given = q.get("params") or {}
    if not isinstance(given, dict) or not all(isinstance(v, (str, int, float)) for v in given.values()):
        raise AppError("params holds the values for this change.")
    unknown = set(given) - {p["id"] for p in operation.get("params", [])}
    if unknown:
        raise AppError(f"This change takes: {_params(operation)}.")
    from .connector import check_fields

    params = check_fields(operation.get("params", []), {k: str(v) for k, v in given.items()})
    shown = [[p["label"], None, params[p["id"]]] for p in operation["params"] if params[p["id"]]]
    asked = d.add(
        "Ask for it",
        "POST",
        f"/api/connections/{c['id']}/prepare",
        {"operation": wanted, "params": params},
        team=c["team"],
        quiet=True,
    )
    d.add(
        f"{operation['label']} in {c['name']}",
        "POST",
        {"$step": asked, "path": "/api/approvals/$id/confirm"},
        {},
        fields=shown,
        team=c["team"],
    )
    d.title, d.label = f"{operation['label']} in {c['name']}", operation["label"][:60]
