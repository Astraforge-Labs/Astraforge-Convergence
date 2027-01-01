# SPDX-License-Identifier: AGPL-3.0-only
"""How to read Outlook, Gmail, Teams and Slack. Each has a small right for the list, and a larger one that also shows the text."""

from __future__ import annotations

import base64
import datetime
import html
import re
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import quote, urlencode

from ... import net
from ...errors import AppError, ServiceError

GRAPH, GMAIL, SLACK = (
    "https://graph.microsoft.com/v1.0",
    "https://gmail.googleapis.com/gmail/v1/users/me",
    "https://slack.com/api",
)
FEW = 60
# The rights that the person is asked for. `full` also shows the text of a mail
SERVICES = {
    "outlook": {
        "name": "Outlook (Microsoft 365)",
        "authorize": "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize",
        "token": "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        "json": False,
        "basic": {"scope": "offline_access User.Read Mail.ReadBasic"},
        "full": {"scope": "offline_access User.Read Mail.Read"},
    },
    "teams": {
        "name": "Microsoft Teams chats",
        "authorize": "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize",
        "token": "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        "json": False,
        "basic": {"scope": "offline_access User.Read Chat.Read"},
        "full": {"scope": "offline_access User.Read Chat.Read"},
    },
    "gmail": {
        "name": "Gmail",
        "authorize": "https://accounts.google.com/o/oauth2/v2/auth",
        "token": "https://oauth2.googleapis.com/token",
        "json": False,
        "basic": {
            "scope": "https://www.googleapis.com/auth/gmail.metadata",
            "access_type": "offline",
            "prompt": "consent",
        },
        "full": {
            "scope": "https://www.googleapis.com/auth/gmail.readonly",
            "access_type": "offline",
            "prompt": "consent",
        },
    },
    "slack": {
        "name": "Slack",
        "authorize": "https://slack.com/oauth/v2/authorize",
        "token": "https://slack.com/api/oauth.v2.access",
        "json": False,
        "person": True,
        "basic": {"user_scope": "search:read"},
        "full": {"user_scope": "search:read"},
    },
}
CHATS = ("teams", "slack")


def service(kind: str, tenant: str, level: str) -> dict:
    s = SERVICES[kind]
    return {
        **s,
        "authorize": s["authorize"].replace("{tenant}", tenant),
        "token": s["token"].replace("{tenant}", tenant),
        "ask": s[level],
    }


def _when(text: str) -> float:
    try:
        return datetime.datetime.fromisoformat(
            re.sub(r"(\.\d{6})\d+", r"\1", str(text)).replace("Z", "+00:00")
        ).timestamp()
    except ValueError:
        return 0.0


def _line(text, most: int = 200) -> str:
    return " ".join(str(text or "").split())[:most]


class Words(HTMLParser):
    """The text of an HTML mail. Nothing in it is loaded or run."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head", "title"):
            self.skip += 1
        elif tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head", "title"):
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def plain(text: str) -> str:
    words = Words()
    words.feed(text[:2_000_000])
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", re.sub(r"[ \t\xa0]+", " ", "".join(words.out))).strip()


class Outlook:
    def __init__(self, token: str):
        self.headers = {"Authorization": "Bearer " + token}

    def _get(self, path: str, query: dict | None = None, **headers) -> dict:
        return net.request_json(
            GRAPH + path + ("?" + urlencode(query) if query else ""), headers={**self.headers, **headers}, timeout=15
        )

    def me(self) -> str:
        found = self._get("/me", {"$select": "id,mail,userPrincipalName"})
        return str(found.get("mail") or found.get("userPrincipalName") or "")

    @staticmethod
    def _who(entry) -> tuple[str, str]:
        found = (entry or {}).get("emailAddress") or {}
        return _line(found.get("name") or found.get("address"), 100), str(found.get("address") or "").lower()

    def list(self, address: str) -> list[dict]:
        fields = "id,conversationId,subject,from,toRecipients,ccRecipients,receivedDateTime,isRead,importance,flag,inferenceClassification,webLink"
        rows = (
            self._get(
                "/me/mailFolders/inbox/messages", {"$top": FEW, "$orderby": "receivedDateTime desc", "$select": fields}
            ).get("value")
            or []
        )
        sent: dict[str, float] = {}
        for m in (
            self._get(
                "/me/mailFolders/sentitems/messages",
                {"$top": FEW, "$orderby": "sentDateTime desc", "$select": "conversationId,sentDateTime"},
            ).get("value")
            or []
        ):
            sent[m.get("conversationId")] = max(sent.get(m.get("conversationId"), 0), _when(m.get("sentDateTime")))
        out = []
        for m in rows:
            name, sender = self._who(m.get("from"))
            moment = _when(m.get("receivedDateTime"))
            out.append(
                {
                    "key": str(m["id"]),
                    "thread": str(m.get("conversationId") or m["id"]),
                    "title": _line(m.get("subject")) or "Without a subject",
                    "from": name,
                    "address": sender,
                    "time": moment,
                    "unread": not m.get("isRead"),
                    "to": [self._who(r)[1] for r in m.get("toRecipients") or []],
                    "cc": [self._who(r)[1] for r in m.get("ccRecipients") or []],
                    "important": m.get("importance") == "high",
                    "flagged": (m.get("flag") or {}).get("flagStatus") == "flagged",
                    "other": m.get("inferenceClassification") == "other",
                    "answered": sent.get(m.get("conversationId"), 0) > moment,
                    "url": str(m.get("webLink") or ""),
                }
            )
        return out

    def text(self, key: str) -> str:
        found = self._get(
            "/me/messages/" + quote(key, safe=""), {"$select": "body"}, Prefer='outlook.body-content-type="text"'
        )
        body = found.get("body") or {}
        return (
            plain(body.get("content") or "")
            if body.get("contentType") == "html"
            else str(body.get("content") or "").strip()
        )


class Teams(Outlook):
    """Chats whose last message someone else wrote after this person last read them. Mentions in channels are not there, because Microsoft offers no small right for them."""

    def list(self, address: str) -> list[dict]:
        me = str(self._get("/me", {"$select": "id"}).get("id") or "")
        rows, out = (
            self._get(
                "/me/chats",
                {"$expand": "lastMessagePreview", "$top": 50, "$orderby": "lastMessagePreview/createdDateTime desc"},
            ).get("value")
            or [],
            [],
        )
        for c in rows:
            last = c.get("lastMessagePreview") or {}
            who = (last.get("from") or {}).get("user") or {}
            if not last or last.get("isDeleted") or not who.get("id") or who["id"] == me:
                continue
            moment, read = (
                _when(last.get("createdDateTime")),
                _when((c.get("viewpoint") or {}).get("lastMessageReadDateTime")),
            )
            body = last.get("body") or {}
            words = _line(
                plain(body.get("content") or "") if body.get("contentType") == "html" else body.get("content"), 160
            )
            named = c.get("chatType") == "oneOnOne" or "<at" in str(body.get("content"))
            out.append(
                {
                    "key": str(c["id"]),
                    "thread": str(c["id"]),
                    "title": words or "A message without text",
                    "from": _line(who.get("displayName"), 100)
                    + (f" in {_line(c['topic'], 60)}" if c.get("topic") else ""),
                    "address": "",
                    "time": moment,
                    "unread": moment > read,
                    "direct": named and moment > read,
                    "answered": moment <= read,
                    "url": str(c.get("webUrl") or ""),
                }
            )
        return out

    def text(self, key: str) -> str:
        rows = self._get(f"/me/chats/{quote(key, safe='')}/messages", {"$top": 20}).get("value") or []
        return "\n\n".join(
            f"{((m.get('from') or {}).get('user') or {}).get('displayName') or 'Someone'}: {plain((m.get('body') or {}).get('content') or '')}"
            for m in reversed(rows)
        )


class Gmail:
    def __init__(self, token: str):
        self.headers = {"Authorization": "Bearer " + token}

    def _get(self, path: str, query=None) -> dict:
        return net.request_json(
            GMAIL + path + ("?" + urlencode(query, doseq=True) if query else ""), headers=self.headers, timeout=15
        )

    def me(self) -> str:
        return str(self._get("/profile").get("emailAddress") or "")

    def list(self, address: str) -> list[dict]:
        rows = self._get("/messages", {"labelIds": "INBOX", "maxResults": 40}).get("messages") or []
        sent: dict[str, int] = {}
        for m in (
            self._get("/messages", {"labelIds": "SENT", "maxResults": 100}).get("messages") or []
        ):  # a later message has a larger number
            sent[m["threadId"]] = max(sent.get(m["threadId"], 0), int(m["id"], 16))
        out = []
        for row in rows:
            m = self._get(
                "/messages/" + quote(row["id"], safe=""),
                {
                    "format": "metadata",
                    "metadataHeaders": [
                        "Subject",
                        "From",
                        "To",
                        "Cc",
                        "Date",
                        "List-Unsubscribe",
                        "Auto-Submitted",
                        "Importance",
                    ],
                },
            )
            head = {h["name"].lower(): h["value"] for h in (m.get("payload") or {}).get("headers") or []}
            labels, (name, sender) = (
                set(m.get("labelIds") or ()),
                (getaddresses([head.get("from", "")]) or [("", "")])[0],
            )
            try:
                moment = (
                    int(m.get("internalDate") or 0) / 1000 or parsedate_to_datetime(head.get("date", "")).timestamp()
                )
            except (TypeError, ValueError):
                moment = 0.0
            out.append(
                {
                    "key": row["id"],
                    "thread": row["threadId"],
                    "title": _line(head.get("subject")) or "Without a subject",
                    "from": _line(name or sender, 100),
                    "address": sender.lower(),
                    "time": moment,
                    "unread": "UNREAD" in labels,
                    "to": [a.lower() for _, a in getaddresses([head.get("to", "")])],
                    "cc": [a.lower() for _, a in getaddresses([head.get("cc", "")])],
                    "important": "IMPORTANT" in labels and head.get("importance", "").lower() == "high",
                    "flagged": "STARRED" in labels,
                    "bulk": "list-unsubscribe" in head or head.get("auto-submitted", "no").lower() != "no",
                    "other": bool(labels & {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS"}),
                    "answered": sent.get(row["threadId"], 0) > int(row["id"], 16),
                    "url": f"https://mail.google.com/mail/?authuser={quote(address, safe='')}#all/{quote(row['threadId'], safe='')}",
                }
            )
        return out

    def text(self, key: str) -> str:
        found: dict[str, str] = {}

        def walk(part: dict, depth: int = 0) -> None:
            kind, data = str(part.get("mimeType") or ""), (part.get("body") or {}).get("data")
            if data and kind in ("text/plain", "text/html") and not part.get("filename"):
                found.setdefault(
                    kind, base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
                )
            for p in part.get("parts") or [] if depth < 10 else []:
                walk(p, depth + 1)

        walk(self._get("/messages/" + quote(key, safe=""), {"format": "full"}).get("payload") or {})
        return found.get("text/plain", "").strip() or plain(found.get("text/html", ""))


class Slack:
    """Direct messages, and messages that name this person. Slack finds both with its search, as the person."""

    def __init__(self, token: str):
        self.headers = {"Authorization": "Bearer " + token}

    def _get(self, method: str, query: dict | None = None) -> dict:
        found = net.request_json(
            f"{SLACK}/{method}" + ("?" + urlencode(query) if query else ""), headers=self.headers, timeout=15
        )
        if found.get("ok") is not True:
            raise ServiceError(f"Slack answered: {re.sub(r'[^a-z_]', '', str(found.get('error')))[:60] or 'no'}", 400)
        return found

    def me(self) -> str:
        found = self._get("auth.test")
        return f"{found.get('user')} in {found.get('team')}"

    def list(self, address: str) -> list[dict]:
        me, seen, out = str(self._get("auth.test").get("user_id") or ""), set(), []
        for query, direct in (("to:me", True), (f"<@{me}>", True)):
            for m in (
                (
                    self._get("search.messages", {"query": query, "sort": "timestamp", "count": 30}).get("messages")
                    or {}
                ).get("matches")
            ) or []:
                place, key = m.get("channel") or {}, f"{(m.get('channel') or {}).get('id')}:{m.get('ts')}"
                if m.get("user") == me or key in seen:
                    continue
                seen.add(key)
                out.append(
                    {
                        "key": key,
                        "thread": str(place.get("id")),
                        "title": _line(html.unescape(re.sub(r"<@\w+>", "", str(m.get("text") or ""))), 160)
                        or "A message without text",
                        "from": _line(m.get("username") or "Someone", 100)
                        + ("" if place.get("is_im") else f" in #{_line(place.get('name'), 60)}"),
                        "address": "",
                        "time": float(m.get("ts") or 0),
                        "unread": False,
                        "direct": direct,
                        "url": str(m.get("permalink") or ""),
                    }
                )
        return out

    def text(self, key: str) -> str:
        raise AppError("Open it in Slack to read more.")


READERS = {"outlook": Outlook, "gmail": Gmail, "teams": Teams, "slack": Slack}
