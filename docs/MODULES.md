# Leave out, replace or add a part

AstraForge is one program with a core and modules. The core holds what everything needs: people and rights, tickets, connections, code, scans, releases, jobs and the history. A module is a folder that can go away.

| Module | What it does |
| --- | --- |
| `assistants` | Lets AI assistants outside of AstraForge look things up and prepare changes |
| `calendar` | Own events with those of Outlook and Google, sprints, deadlines, freezes, releases, who is away, and invitations |
| `cases` | Legal hold, and investigations by two people inside limits |
| `codework` | Watched repositories: work on GitHub, GitLab and Azure Repos finds its ticket |
| `duties` | Duties that come back, steps for joiners and leavers, and audits with their questions and answers. It needs `requests` |
| `evidence` | The record of each release for auditors, and reviews of access |
| `feed` | Sends the history to Microsoft Sentinel, Splunk, a syslog server or an own address |
| `goals` | Work that goes on for days, step by step, until it is proven |
| `improve` | From feedback to a reviewed change with an AI model. Off unless `ASTRAFORGE_IMPROVE=on` |
| `localtests` | Tests of a project from a folder on this computer, on a copy and without a network. Only in the personal edition |
| `mailbox` | What in the own Outlook, Gmail, Teams and Slack needs an answer |
| `patching` | What is old in repositories and on machines, what attackers use now, and when an update fits |
| `purview` | Asks Microsoft Purview about questions and answers of the AI |
| `reports` | Dashboards with totals for teams and projects |
| `requests` | Ask another team for something, such as IT support, and follow only the own request |
| `rules` | Small steps that run when something happens to a ticket |
| `servicenow` | Change requests that hold back a release, and incidents |
| `shelves` | Folders with files and documents that a team shares, with earlier versions |
| `sync` | Keeps projects and Jira or Azure Boards the same |
| `talk` | Astra Talk: messages between people, in groups and beside a ticket. Off until the company turns it on |

`python -m astraforge modules` lists the modules of your copy. More parts of the core will become modules, see [the list below](#not-a-module-yet).

## Leave a part out

- **Delete it.** Remove `astraforge/modules/<name>` and `tests/modules/<name>`. The menu, the requests, the jobs and the tests of that part are gone. Everything else works, and the tests prove it.
- **Switch it off for this start.** Set `ASTRAFORGE_WITHOUT=reports,sync` and start again. On the server, put it into the settings file.
- **Switch it off for some teams.** On the server, use **Administration, Updates**. This needs no restart.

The data of the part stays in the database. When the part comes back, so does its data. The server edition then needs `astraforge --config FOLDER server update` once.

What is left behind stays safe:

- An environment that requires a check from a missing part, such as ServiceNow, lets **no** release through. A person who may manage releases can add the part again, or take the check away.
- Without `codework`, calls from a code host to its webhook address are refused; when it is back, it goes on from its last look. Without `rules`, tickets change as before and no rule runs, also not later for those changes.
- Work that was still waiting ends with the reason "not in this copy". Under **Administration, System** it can be started again when the part is back.

## Replace a part

Leave it out, and add your own module with another name. For example, delete `reports` and add a module whose page opens your own reporting tool. A tracker other than Jira or Azure Boards needs no new module: add a class to `astraforge/modules/sync/trackers.py` and its connector file.

## Add a part

This is a whole module: a page where each team keeps notes. The tests of AstraForge run exactly this text.

`astraforge/modules/notes/__init__.py`

```python
"""Notes: short texts that a team shares."""

import time

from ... import access
from ...db import new_id
from ...errors import AppError
from ...history import log
from ...routing import Routes
from ...rowrules import TEAM, rule
from .. import Change, Module, Page

routes = Routes()


class Notes:
    def __init__(self, db):
        self.db = db

    def list(self):
        where, teams = access.only("work.read")  # only the teams where this person may read work
        return self.db.rows(
            f"SELECT id,text,person,created FROM notes WHERE {where} ORDER BY created DESC LIMIT 100", *teams
        )

    def add(self, data):
        text = str(data.get("text") or "").strip()[:2000]
        if not text:
            raise AppError("Write something first.")
        team, note = access.team_for_new("work.edit", data.get("team")), new_id()
        with self.db.write() as db:
            db.execute("INSERT INTO notes VALUES(?,?,?,?,?)", (note, team, text, access.current().name, time.time()))
            log(db, "note.added", "A note", team=team, item=note)
        return {"id": note}


@routes("GET", "/api/notes", "work.read")
def list_notes(app, q):
    return app.part("notes").list()


@routes("POST", "/api/notes", "work.edit")
def add_note(app, q):
    return app.part("notes").add(q)


module = Module(
    id="notes",
    name="Notes",
    about="Short texts that a team shares.",
    start=lambda app: Notes(app.db),
    routes=routes,
    changes=(
        Change(
            "CREATE TABLE notes(id TEXT PRIMARY KEY, team_id TEXT NOT NULL, text TEXT NOT NULL, person TEXT NOT NULL, created REAL NOT NULL);",
            rule("notes", TEAM),
        ),
    ),
    events={"note.added": "Added a note"},
    page=Page("Notes", "file-text", "work.read", after="orchestrator"),
)
```

`astraforge/modules/notes/web/page.js`

```js
import {button, field, get, h, head, input, layout, post, scroll} from "/js/ui.js";

export async function open() {
  const notes = await get("/notes"), text = input({maxlength: 2000});
  const add = button("Add", async () => { await post("/notes", {text: text.value}); await open(); }, {kind: "primary"});
  layout({main: [head("Notes", "", [], {plain: true}), scroll("Notes", h("div", {class: "pad stack"}, field("New note", text), h("div", {class: "btn-row"}, add), notes.map(n => h("p", {}, n.text, " ", h("span", {class: "muted small"}, n.person)))))]});
}
```

Then:

1. Add `tests/modules/notes/__init__.py` with the `facts` of your module, as `tests/modules/reports` does. The shared tests then try each of your requests as every role from another team. A module without facts fails the tests on purpose.
2. Run `python -m tests.test_tokens` to write your requests into `docs/openapi.json`.
3. Run the tests.

## What a module can use

| Place | How |
| --- | --- |
| A page in the menu | `page=Page(...)`, and a script with `open(...parts of the address)`. `group="orchestrator"` puts it into another group of the menu |
| A tab in each project | `tab=Tab("Sync", "orchestrator", after="rules,tests")`: it stands after the first of these tabs that is there. The script has `tab({project, people, types, openTask, again})` |
| A tab in Settings | `tab=Tab("Improve", "settings", after="updates", permission="app.manage")`, and a script with `tab({again})` |
| Something that holds back a release | A class from `releases.Check` with `problems`, and `app.releases.checks["its id"] = it` in `start`. An environment can then require it. `modules/servicenow` is an example |
| A button for each release | `release="release.js"`, and a script with `release(r, again)` that returns a button or null |
| A part of the page of a connection | `connection="connection.js"`, and a script with `connection(c, again)` that returns an element, null or a promise of one. `modules/codework` is an example |
| A card on the first page | `app.home_cards.append(function)` in `start`, see `modules/evidence` |
| A change that a person confirms first | `app.approvals.accept("its name", "the permission", function)`, then `app.approvals.ask(...)` |
| A command in the terminal | `commands=(Command("name", "What it does", ("file",), function),)` |
| Hide it until something is set | `ready=function` that returns True or False |
| Requests | `routes`, each with its permissions |
| Tables | `changes`. Never edit a released step, add another one |
| Regular work | `app.jobs.every("notes.clean", 86400, function)` in `start` |
| Messages from other services | `app.hooks["notes"] = function(id, body, headers)` answers `/hooks/notes/<id>` on the server. Check the secret yourself and return True or False |
| Something that happened to a ticket | `app.projects.listeners.append(function)`. It is called as `(db, task, event, more)` inside the write, for `added`, `moved`, `changed`, `commented` and `linked`. An error there undoes the change, so do long work in a job. `modules/rules` is an example |
| Something else that happened in the core | `app.listen("name", function)`, and `app.tell("name", ...)` at the place where it happens. The core sends `plan.finished` with the plan and its state |
| Services of the core | `app.projects`, `app.tickets`, `app.connectors`, `app.models` and the others in `astraforge/server.py` |
| Something that the AI can look up | `app.looks["notes"] = Look(title, permission, filters, function)` from `ask.py`. The function gets the app and the filters, and returns items and how many there are. It must ask `access.only` for the teams, as every list does |
| A link to an item of the module | `app.places.kinds["note"] = Kind(permission, query, place, label, title)` from `places.py` |
| Something that the AI can prepare | `app.plans.abilities["note.add"] = Ability(title, permission, form, function, undo)` from `astraforge.abilities`. The function gets a draft and the values, and adds requests with `draft.add(...)`. They run with the rights of the person. `asks=` gives the reason when it always has to wait for a yes, and `own=True` says that only the person sees the result. `undo` tells whether it can be taken back, which decides what runs without a yes |
| A page that the AI can open with a filter | `app.focus.pages["notes"] = Page(title, permission, place, filters)` from `focus.py`. The script reads the filters with `asked()` |
| A block for views | `app.views.blocks["notes"] = Block(title, form, permission, check, read, parts)` from `views.py`. `check` returns only what may be kept, and `read` runs with the rights of the person who looks. `app.views.ready` holds the ready-made views |
| Something that runs for a person, on the first page | `app.day.running.append(function)`, and `app.day.lines.append(function)` for marks on the line of the day |
| Another module | Name it in `needs`, then `app.part("its name")` |
| A switch for some teams | `switch=("id", "Name", "Meaning")`. Your service asks `app.updates.need("id", team)` |

Rules that the tests check:

- The core never names a module.
- A module uses the core and the modules in `needs`, nothing else.
- Each table with records of a team, project or person has a row rule.
- Each request that changes something writes one event in the history.

## Security

A module is code with the same rights as the rest of AstraForge. It can read every team's data. There is no sandbox. Read a module before you add it, as you would read any change to the program.

## Not a module yet

These parts still belong to the core and can only be hidden by taking away their permissions: Chat, Workbench, Cops and Deploy.
