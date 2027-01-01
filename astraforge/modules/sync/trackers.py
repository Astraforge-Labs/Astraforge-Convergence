# SPDX-License-Identifier: AGPL-3.0-only
"""Jira and Azure Boards for the sync engine. Each one turns its own format into the same plain item, and back.

An item: id, key, mark, url, version, updated, title, description, state, type, priority (1 to 4), owner, due, points,
parent (its key), sprint (its name, dates and whether it is over) and custom (own fields by their id there).
"""

from __future__ import annotations

import datetime
import html
import re
from urllib.parse import quote, urlencode

from ... import net
from ...errors import AppError, ServiceError
from ...hosts import moment

FIELDS = ("title", "description", "state", "type", "priority", "owner", "due", "points", "parent", "sprint")
FIELD_KINDS = ("text", "number", "date", "choice")
MARK = "astraforge-"


def to_html(text: str) -> str:
    return (
        "<div>" + "</div><div>".join(html.escape(line) or "<br>" for line in text.split("\n")) + "</div>"
        if text
        else ""
    )


def from_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", "", text or "")
    text = re.sub(r"(?i)<div><br\s*/?></div>", "<div></div>", text)
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr)>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "- ", text)
    return "\n".join(
        line.rstrip() for line in html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\xa0", " ").split("\n")
    ).strip("\n")


class Tracker:
    def __init__(self, connectors, row: dict, settings: dict):
        self.connectors, self.row, self.settings = connectors, row, settings
        self.project = settings["project"]
        self._known: dict = {}  # answers that are the same for the whole pass

    def once(self, name: str, ask):
        if name not in self._known:
            self._known[name] = ask()
        return self._known[name]

    def custom(self) -> dict:
        return self.settings.get("fields") or {}

    def has_sprints(self) -> bool:
        return (self.settings.get("owners") or {}).get("sprint", "off") != "off"

    def sprints(self) -> dict:
        """Sprints that are not over, by name. A key that may not read them has none, and the rest goes on."""

        def ask():
            try:
                return self._sprints()
            except ServiceError as exc:
                if exc.upstream_status in (400, 401, 403, 404):
                    return {}
                raise

        return self.once("sprints", ask) if self.has_sprints() else {}


def _shown(value, kind: str):
    """An own field in our form: text, a number, a date, or an empty text."""
    if isinstance(value, dict):
        value = value.get("value", value.get("name"))
    if value is None or value == "" or isinstance(value, (list, dict)):
        return ""
    if kind == "number":
        return int(value) if float(value) == int(float(value)) else float(value)
    return str(value)[:10] if kind == "date" else str(value).strip()[:2000]


class Jira(Tracker):
    PRIORITY = {"highest": 4, "critical": 4, "high": 3, "medium": 2, "low": 1, "lowest": 1}
    NAMES = {4: "Highest", 3: "High", 2: "Medium", 1: "Low"}

    def _call(self, path: str, data=None, method: str | None = None, raw: int = 0, api: str = "/rest/api/2", **query):
        config = self.row["config"]
        if config.get("cloud"):
            base, headers = (
                f"https://api.atlassian.com/ex/jira/{config['cloud']}",
                {"Authorization": "Bearer " + self.connectors.grants.token(self.row)},
            )
        else:
            from ...connector import manifest

            base = f"https://{config['site']}.atlassian.net"
            headers = self.connectors._auth(
                self.row, manifest("jira"), {**config, **self.connectors.vault.get(self.row["secret_ref"])}
            )
        url = base + api + path + ("?" + urlencode(query) if query else "")
        if raw:
            with net.open_url(url, headers={**headers, "Accept": "*/*"}, timeout=60) as reply:
                if reply.status != 200:
                    raise ServiceError(net.explain(reply.status, "Jira"), reply.status)
                return net.read_limited(reply, raw)
        return net.request_json(url, data=data, method=method or ("GET" if data is None else "POST"), headers=headers)

    def _wanted(self) -> str:
        more = [self.settings.get("points_field"), self._sprint_field(), *self.custom()]
        return ",".join(
            [
                "summary,description,status,issuetype,priority,assignee,duedate,updated,labels,parent",
                *(m for m in more if m),
            ]
        )

    def _sprint_field(self) -> str:
        """Jira keeps the sprint in a field whose number differs from site to site."""
        if not self.has_sprints():
            return ""
        return self.once(
            "sprint_field",
            lambda: next(
                (
                    f["id"]
                    for f in self._call("/field")
                    if (f.get("schema") or {}).get("custom") == "com.pyxis.greenhopper.jira:gh-sprint"
                ),
                "",
            ),
        )

    def _sprints(self) -> dict:
        found = {}
        for board in self._call("/board", api="/rest/agile/1.0", projectKeyOrId=self.project, maxResults=50).get(
            "values", []
        ):
            if board.get("type") == "kanban":
                continue
            start = 0
            while True:
                reply = self._call(
                    f"/board/{board['id']}/sprint",
                    api="/rest/agile/1.0",
                    state="active,future",
                    startAt=start,
                    maxResults=50,
                )
                found.update({s["name"]: s["id"] for s in reply.get("values", [])})
                start += len(reply.get("values", []))
                if reply.get("isLast", True) or not reply.get("values"):
                    break
        return found

    def _sprint(self, fields: dict) -> dict | None:
        """An item can have been in several sprints. The one that is not over counts."""
        rows = fields.get(self._sprint_field() or "-") or []
        rows = [r for r in rows if isinstance(r, dict)]
        if not rows:
            return None
        now = next((r for r in reversed(rows) if r.get("state") != "closed"), rows[-1])
        return {
            "name": now["name"][:80],
            "over": now.get("state") == "closed",
            "starts": (now.get("startDate") or "")[:10] or None,
            "ends": (now.get("endDate") or "")[:10] or None,
            "goal": now.get("goal") or "",
        }

    def _item(self, i: dict) -> dict:
        f, site = (
            i["fields"],
            self.row["config"].get("site_url") or f"https://{self.row['config'].get('site')}.atlassian.net",
        )
        who = f.get("assignee") or {}
        return {
            "id": str(i["id"]),
            "key": i["key"],
            "url": f"{site}/browse/{i['key']}",
            "version": f.get("updated") or "",
            "updated": moment(f.get("updated")),
            "title": f.get("summary") or "",
            "description": (f.get("description") or "").replace("\r\n", "\n"),
            "state": f["status"]["name"],
            "type": f["issuetype"]["name"],
            "priority": self.PRIORITY.get(((f.get("priority") or {}).get("name") or "").lower(), 2),
            "owner": who.get("displayName") or "",
            "owner_id": who.get("accountId") or "",
            "due": f.get("duedate"),
            "points": int(f.get(self.settings.get("points_field") or "") or 0),
            "parent": (f.get("parent") or {}).get("key") or "",
            "sprint": self._sprint(f),
            "custom": {k: _shown(f.get(k), v["kind"]) for k, v in self.custom().items()},
            "mark": next((n[len(MARK) :] for n in f.get("labels") or [] if n.startswith(MARK)), ""),
        }

    def _search(self, jql: str):
        token = None
        while True:
            reply = self._call(
                "/search/jql",
                jql=jql,
                maxResults=100,
                fields=self._wanted(),
                **({"nextPageToken": token} if token else {}),
            )
            yield [self._item(i) for i in reply.get("issues", [])]
            token = reply.get("nextPageToken")
            if not token or reply.get("isLast"):
                return

    def changed(self, since: float, now: float):
        """Pages of items that changed. Minutes are counted back from now, because Jira reads dates in the time zone of the account."""
        when = f" AND updated >= -{int((now - since) / 60) + 2}m" if since else ""
        yield from self._search(f'project = "{self.project}"{when} ORDER BY updated ASC')

    def get(self, item: str) -> dict | None:
        try:
            return self._item(self._call(f"/issue/{quote(item)}", fields=self._wanted()))
        except ServiceError as exc:
            if exc.upstream_status == 404:
                return None
            raise

    def find_mark(self, mark: str) -> dict | None:
        for page in self._search(f'project = "{self.project}" AND labels = "{MARK}{mark}"'):
            return page[0] if page else None
        return None

    def _fields(self, values: dict) -> dict:
        found, points = {}, self.settings.get("points_field")
        for k, v in values.items():
            if k == "title":
                found["summary"] = v
            elif k == "description":
                found["description"] = v
            elif k == "type":
                found["issuetype"] = {"name": v}
            elif k == "priority":
                found["priority"] = {"name": self.NAMES[v]}
            elif k == "due":
                found["duedate"] = v
            elif k == "owner":
                found["assignee"] = {"accountId": v} if v else None
            elif k == "points" and points:
                found[points] = v
            elif k == "parent" and v:
                found["parent"] = {"key": v}
            elif k == "sprint" and self._sprint_field():
                found[self._sprint_field()] = self.sprints()[v] if v else None
            elif k == "custom":
                for name, value in v.items():
                    kind = self.custom()[name]["kind"]
                    found[name] = None if value == "" else {"value": value} if kind == "choice" else value
        return found

    def create(self, values: dict, mark: str) -> str:
        state = values.pop("state", None)
        made = self._call(
            "/issue", {"fields": {"project": {"key": self.project}, **self._fields(values), "labels": [MARK + mark]}}
        )
        if state:
            self._move(str(made["id"]), state)
        return str(made["id"])

    def update(self, item: str, values: dict, version: str) -> None:
        values = dict(values)
        state = values.pop("state", None)
        if values:
            body = {"fields": self._fields(values)}
            if values.get("parent") == "":
                body["update"] = {"parent": [{"set": {"none": True}}]}  # the only way to take a parent away
            self._call(f"/issue/{quote(item)}", body, "PUT")
        if state:
            self._move(item, state)

    def _move(self, item: str, state: str) -> None:
        if (self.get(item) or {}).get("state", "").lower() == state.lower():
            return
        ways = self._call(f"/issue/{quote(item)}/transitions")["transitions"]
        way = next((w for w in ways if w["to"]["name"].lower() == state.lower()), None)
        if not way:
            raise AppError(f"Jira does not allow a move to {state} from here.")
        self._call(f"/issue/{quote(item)}/transitions", {"transition": {"id": way["id"]}})

    def comments(self, item: str) -> list[dict]:
        found, start = [], 0
        while True:
            reply = self._call(f"/issue/{quote(item)}/comment", startAt=start, maxResults=100)
            found += [
                {
                    "id": str(c["id"]),
                    "author": (c.get("author") or {}).get("displayName") or "Jira",
                    "text": c["body"],
                    "time": moment(c["created"]),
                }
                for c in reply["comments"]
            ]
            start += len(reply["comments"])
            if start >= reply["total"] or not reply["comments"]:
                return found

    def comment(self, item: str, text: str) -> str:
        return str(self._call(f"/issue/{quote(item)}/comment", {"body": text})["id"])

    def past(self, item: str) -> dict:
        """State changes and files, for the first import."""
        moves, start = [], 0
        while start < 2000:
            reply = self._call(f"/issue/{quote(item)}/changelog", startAt=start, maxResults=100)
            moves += [
                {"time": moment(h["created"]), "from": c["fromString"], "to": c["toString"]}
                for h in reply["values"]
                for c in h["items"]
                if c["field"] == "status"
            ]
            start += len(reply["values"])
            if reply.get("isLast", True) or not reply["values"]:
                break
        files = self._call(f"/issue/{quote(item)}", fields="attachment")["fields"].get("attachment") or []
        return {
            "moves": moves,
            "files": [{"id": str(f["id"]), "name": f["filename"], "size": f["size"]} for f in files],
        }

    def file(self, file: dict, limit: int) -> bytes:
        return self._call(f"/attachment/content/{quote(file['id'])}", raw=limit, redirect="false")

    def look(self) -> dict:
        """States and types of the project, to fill in the form."""
        found = self._call(f"/project/{quote(self.project)}/statuses")
        kinds = {"string": "text", "number": "number", "date": "date", "option": "choice"}
        fields = [
            {"id": f["id"], "name": f["name"], "kind": kinds[f["schema"]["type"]]}
            for f in self._call("/field")
            if f.get("custom") and (f.get("schema") or {}).get("type") in kinds
        ]
        return {
            "types": [t["name"] for t in found],
            "states": list(dict.fromkeys(s["name"] for t in found for s in t["statuses"])),
            "fields": sorted(fields, key=lambda f: f["name"].lower()),
        }


class AzureBoards(Tracker):
    MAP = {
        "title": "System.Title",
        "description": "System.Description",
        "state": "System.State",
        "priority": "Microsoft.VSTS.Common.Priority",
        "owner": "System.AssignedTo",
        "due": "Microsoft.VSTS.Scheduling.DueDate",
        "points": "Microsoft.VSTS.Scheduling.StoryPoints",
    }

    def _call(
        self,
        path: str,
        data=None,
        method: str | None = None,
        kind: str = "",
        version: str = "7.1",
        raw: int = 0,
        **query,
    ):
        from ...connector import manifest

        config = self.row["config"]
        headers = self.connectors._auth(
            self.row, manifest("azure-devops"), {**config, **self.connectors.vault.get(self.row["secret_ref"])}
        )
        if kind:
            headers["Content-Type"] = kind
        url = f"https://dev.azure.com/{quote(config['organization'])}/{quote(self.project)}/_apis{path}?" + urlencode(
            {"api-version": version, **query}
        )
        if raw:
            with net.open_url(url, headers={**headers, "Accept": "application/octet-stream"}, timeout=60) as reply:
                if reply.status != 200:
                    raise ServiceError(net.explain(reply.status, "Azure DevOps"), reply.status)
                return net.read_limited(reply, raw)
        return net.request_json(url, data=data, method=method or ("GET" if data is None else "POST"), headers=headers)

    def _item(self, w: dict) -> dict:
        f, who = w["fields"], w["fields"].get("System.AssignedTo") or {}
        number, points = str(w["id"]), f.get(self.settings.get("points_field") or self.MAP["points"])
        return {
            "id": number,
            "key": "#" + number,
            "url": f"https://dev.azure.com/{quote(self.row['config']['organization'])}/{quote(self.project)}/_workitems/edit/{number}",
            "version": str(w["rev"]),
            "updated": moment(f.get("System.ChangedDate")),
            "title": f.get("System.Title") or "",
            "description": from_html(f.get("System.Description") or ""),
            "state": f["System.State"],
            "type": f["System.WorkItemType"],
            "priority": 5 - max(1, min(4, int(f.get(self.MAP["priority"]) or 3))),
            "owner": who.get("displayName") or "",
            "owner_id": who.get("uniqueName") or "",
            "due": (f.get(self.MAP["due"]) or "")[:10] or None,
            "points": int(points or 0),
            "parent": f"#{f['System.Parent']}" if f.get("System.Parent") else "",
            "sprint": self._sprint(f.get("System.IterationPath") or ""),
            "custom": {k: _shown(f.get(k), v["kind"]) for k, v in self.custom().items()},
            "mark": next(
                (t[len(MARK) :] for t in re.split(r";\s*", f.get("System.Tags") or "") if t.startswith(MARK)), ""
            ),
        }

    def _iterations(self) -> dict:
        """Every iteration by its path below the project, with its dates."""

        def ask():
            found = {}

            def walk(node: dict, path: str) -> None:
                for child in node.get("children") or []:
                    name, dates = f"{path}\\{child['name']}" if path else child["name"], child.get("attributes") or {}
                    found[name] = {
                        "starts": (dates.get("startDate") or "")[:10] or None,
                        "ends": (dates.get("finishDate") or "")[:10] or None,
                    }
                    walk(child, name)

            try:
                walk(self._call("/wit/classificationnodes/iterations", **{"$depth": "6"}), "")
            except ServiceError as exc:
                if exc.upstream_status not in (400, 401, 403, 404):
                    raise
            return found

        return self.once("iterations", ask)

    def _over(self, name: str) -> bool:
        ends = (self._iterations().get(name) or {}).get("ends")
        return bool(ends and ends < datetime.date.today().isoformat())

    def _sprints(self) -> dict:
        return {name: name for name in self._iterations() if not self._over(name)}

    def _sprint(self, path: str) -> dict | None:
        name = path.partition("\\")[2]
        if not name or not self.has_sprints():
            return None
        return {
            "name": name[:80],
            "over": self._over(name),
            "goal": "",
            **(self._iterations().get(name) or {"starts": None, "ends": None}),
        }

    def _parent_patch(self, item: str, parent: str) -> list[dict]:
        """The parent is a relation. An old one has to go first, by its place in the list."""
        old = (
            [
                i
                for i, r in enumerate(
                    self._call(f"/wit/workitems/{int(item)}", **{"$expand": "relations"}).get("relations") or []
                )
                if r["rel"] == "System.LinkTypes.Hierarchy-Reverse"
            ]
            if item
            else []
        )
        return [{"op": "remove", "path": f"/relations/{i}"} for i in reversed(old)] + (
            [
                {
                    "op": "add",
                    "path": "/relations/-",
                    "value": {
                        "rel": "System.LinkTypes.Hierarchy-Reverse",
                        "url": f"https://dev.azure.com/{quote(self.row['config']['organization'])}/_apis/wit/workItems/{int(parent.lstrip('#'))}",
                    },
                }
            ]
            if parent
            else []
        )

    def _many(self, ids: list[int]):
        for at in range(0, len(ids), 200):
            reply = self._call("/wit/workitems", ids=",".join(map(str, ids[at : at + 200])), errorPolicy="omit")
            yield [self._item(w) for w in reply["value"] if w]

    def _query(self, where: str) -> list[int]:
        text = f"SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = @project AND {where} ORDER BY [System.ChangedDate] ASC"  # astraforge-ignore: python-sql-text WIQL has no parameters; the added part is a time, and names with doubled quotes
        return [
            w["id"]
            for w in self._call("/wit/wiql", {"query": text}, timePrecision="true", **{"$top": "19999"})["workItems"]
        ]

    def changed(self, since: float, now: float):
        start = (
            datetime.datetime.fromtimestamp(since, datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            if since
            else "2000-01-01T00:00:00Z"
        )
        types = (
            " AND [System.WorkItemType] IN ("
            + ",".join("'" + t.replace("'", "''") + "'" for t in self.settings.get("types") or {})
            + ")"
            if self.settings.get("types")
            else ""
        )
        yield from self._many(self._query(f"[System.ChangedDate] >= '{start}'{types}"))

    def get(self, item: str) -> dict | None:
        try:
            return self._item(self._call(f"/wit/workitems/{int(item)}"))
        except ServiceError as exc:
            if exc.upstream_status == 404:
                return None
            raise

    def find_mark(self, mark: str) -> dict | None:
        found = self._query(f"[System.Tags] CONTAINS '{MARK}{mark}'")
        return self.get(str(found[0])) if found else None

    def _patch(self, values: dict) -> list[dict]:
        found = [
            {"op": "remove" if v == "" else "add", "path": "/fields/" + k, **({} if v == "" else {"value": v})}
            for k, v in (values.get("custom") or {}).items()
        ]
        if "sprint" in values:
            found.append(
                {
                    "op": "add",
                    "path": "/fields/System.IterationPath",
                    "value": self.project + ("\\" + values["sprint"] if values["sprint"] else ""),
                }
            )
        for k, v in values.items():
            field = self.settings.get("points_field") or self.MAP[k] if k == "points" else self.MAP.get(k)
            if not field:
                continue
            value = (
                to_html(v)
                if k == "description"
                else 5 - v
                if k == "priority"
                else f"{v}T00:00:00Z"
                if k == "due" and v
                else v
            )
            found.append(
                {"op": "remove", "path": "/fields/" + field}
                if value is None
                else {"op": "add", "path": "/fields/" + field, "value": value}
            )
        return found

    def create(self, values: dict, mark: str) -> str:
        values = dict(values)
        kind, state = values.pop("type"), values.pop("state", None)
        made = self._call(
            f"/wit/workitems/${quote(kind)}",
            [
                *self._patch({k: v for k, v in values.items() if v not in (None, "")}),
                *(self._parent_patch("", values["parent"]) if values.get("parent") else []),
                {"op": "add", "path": "/fields/System.Tags", "value": MARK + mark},
            ],
            kind="application/json-patch+json",
        )
        if state and made["fields"].get("System.State") != state:  # a new item always starts in the first state
            self.update(str(made["id"]), {"state": state}, str(made["rev"]))
        return str(made["id"])

    def update(self, item: str, values: dict, version: str) -> None:
        """`version` makes Azure refuse the change when someone was faster."""
        patch = self._patch({k: v for k, v in values.items() if k != "type"})
        if "parent" in values:
            patch += self._parent_patch(item, values["parent"])
        if "type" in values:
            patch.append({"op": "add", "path": "/fields/System.WorkItemType", "value": values["type"]})
        self._call(
            f"/wit/workitems/{int(item)}",
            [{"op": "test", "path": "/rev", "value": int(version)}, *patch],
            "PATCH",
            "application/json-patch+json",
        )

    def comments(self, item: str) -> list[dict]:
        found, token = [], None
        while True:
            reply = self._call(
                f"/wit/workItems/{int(item)}/comments",
                version="7.1-preview.4",
                **{"$top": "200", "order": "asc"},
                **({"continuationToken": token} if token else {}),
            )
            found += [
                {
                    "id": str(c["id"]),
                    "author": (c.get("createdBy") or {}).get("displayName") or "Azure DevOps",
                    "text": from_html(c["text"]),
                    "time": moment(c["createdDate"]),
                }
                for c in reply["comments"]
            ]
            token = reply.get("continuationToken")
            if not token:
                return found

    def comment(self, item: str, text: str) -> str:
        return str(
            self._call(f"/wit/workItems/{int(item)}/comments", {"text": to_html(text)}, version="7.1-preview.4")["id"]
        )

    def past(self, item: str) -> dict:
        moves = []
        for page in range(0, 2000, 200):
            rows = self._call(f"/wit/workItems/{int(item)}/updates", **{"$top": "200", "$skip": str(page)})["value"]
            for u in rows:
                f = u.get("fields") or {}
                if "System.State" in f:
                    moves.append(
                        {
                            "time": moment((f.get("System.ChangedDate") or {}).get("newValue") or u.get("revisedDate")),
                            "from": f["System.State"].get("oldValue"),
                            "to": f["System.State"].get("newValue"),
                        }
                    )
            if len(rows) < 200:
                break
        related = self._call(f"/wit/workitems/{int(item)}", **{"$expand": "relations"}).get("relations") or []
        files = [
            {
                "id": r["url"].rstrip("/").rsplit("/", 1)[-1].partition("?")[0],
                "name": (r.get("attributes") or {}).get("name") or "file",
                "size": int((r.get("attributes") or {}).get("resourceSize") or 0),
            }
            for r in related
            if r["rel"] == "AttachedFile"
        ]
        return {"moves": moves, "files": [f for f in files if re.fullmatch(r"[0-9a-fA-F-]{36}", f["id"])]}

    def file(self, file: dict, limit: int) -> bytes:
        return self._call(f"/wit/attachments/{file['id']}", raw=limit, fileName=file["name"], download="true")

    def look(self) -> dict:
        types = [t for t in self._call("/wit/workitemtypes")["value"] if not t.get("isDisabled")]
        kinds = {"string": "text", "integer": "number", "double": "number", "dateTime": "date"}
        fields = [
            {"id": f["referenceName"], "name": f["name"], "kind": kinds[f["type"]]}
            for f in self._call("/wit/fields")["value"]
            if not f.get("readOnly")
            and f.get("type") in kinds
            and not f["referenceName"].startswith("System.")
            and f["referenceName"] not in self.MAP.values()
        ]
        return {
            "types": [t["name"] for t in types],
            "states": list(dict.fromkeys(s["name"] for t in types for s in t.get("states") or [])),
            "fields": sorted(fields, key=lambda f: f["name"].lower()),
        }


TRACKERS = {"jira": Jira, "azure-devops": AzureBoards}
