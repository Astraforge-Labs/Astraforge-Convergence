# SPDX-License-Identifier: AGPL-3.0-only
"""Every ability, with the right it needs, what the model is told, and the other names that models use for it."""

from __future__ import annotations

from .. import coding, outside
from . import delivery, own, work
from .base import NEVER, SOME, Ability

ABILITIES = {
    "application.create": Ability(
        "Register an application",
        "application.manage",
        "name, description, owner, repositories (owner/name list), importance, sensitivity, stage, reviewers, environments",
        delivery.new_application,
        NEVER,
        "This registers a shared application and may link existing records.",
    ),
    "environment.create": Ability(
        "Create protected environments",
        "release.manage",
        "repository (owner/name), names (list), approvals (1–5, default 1). No pipeline binding or deployment",
        delivery.new_environments,
        NEVER,
        "This creates shared release-policy records. Approvals and passing tests remain required.",
    ),
    "service.change": Ability(
        "Change something in a connected tool",
        "connection.change",
        "connection (its name), change (as listed by the look services), params. Only when the person wants it in that tool",
        outside.change,
        "AstraForge cannot take this back in the other tool. It can send a correction.",
        "This changes something in another tool.",
    ),
    "project.create": Ability(
        "Create a project",
        "work.manage",
        "name, code (short name such as PAY), sprints: [{name, starts, ends, goal}], tickets (as in ticket.create, with optional sprint name of a planned sprint)",
        work.new_project,
    ),
    "project.delete": Ability(
        "Delete a project",
        "work.remove",
        "project. Everything in it is lost for good",
        work.delete_project,
        NEVER,
        "This cannot be brought back.",
    ),
    "ticket.create": Ability(
        "Create tickets",
        "work.edit",
        'project, under (number or key of the parent), sprint (its name, "running" or "next"), tickets: a list of {"title", "description", "owner", "due", "priority", "points", "type" (epic, feature, story, task, bug), "tickets": the ones below it}',
        work.new_tickets,
    ),
    "ticket.change": Ability(
        "Change tickets",
        "work.edit",
        'items or where, set: {"owner", "due", "priority", "points", "title", "description", "type", "parent"}',
        work.change,
    ),
    "ticket.move": Ability(
        "Move tickets",
        "work.edit",
        'items or where, to (the name of a state, such as "In progress" or "Done")',
        work.move,
    ),
    "ticket.close": Ability(
        "Close tickets",
        "work.edit",
        'items or where. For all tickets of an epic: "where": {"under": "PAY-3"}',
        lambda d, q: work.move(d, q, "done"),
    ),
    "ticket.comment": Ability(
        "Comment on tickets", "work.comment", "items or where, text. @Name tells a person", work.comment, SOME
    ),
    "ticket.wait": Ability(
        "Link tickets that wait",
        "work.edit",
        "items or where, for (the ticket that has to be finished first)",
        work.wait,
    ),
    "ticket.free": Ability(
        "Take away links of tickets that wait",
        "work.edit",
        "items or where, for (the ticket that they waited for, or nothing for all)",
        work.free,
    ),
    "ticket.delete": Ability(
        "Delete tickets", "work.delete", "items or where. They stay in the bin for 30 days", work.delete
    ),
    "ticket.plan": Ability(
        "Plan tickets into a sprint",
        "work.edit",
        'items or where, sprint (its name, "running", "next" or "backlog")',
        work.plan,
    ),
    "sprint.create": Ability("Create a sprint", "work.plan", "project, name, starts, ends, goal", work.new_sprint),
    "sprint.change": Ability(
        "Change a sprint", "work.plan", "project, sprint, set: {name, goal, starts, ends}", work.change_sprint
    ),
    "sprint.remove": Ability(
        "Remove a sprint that has not started",
        "work.plan",
        "project, sprint",
        work.remove_sprint,
        NEVER,
        "This cannot be brought back.",
    ),
    "sprint.run": Ability(
        "Start or close a sprint",
        "work.plan",
        'project, sprint, action ("start" or "close")',
        work.run_sprint,
        NEVER,
        "The report of the sprint is fixed at this moment.",
    ),
    "issue.give": Ability(
        "Give security issues to their owners as tickets",
        "work.edit",
        "items or where (filters of issues), due, owner and project only when someone names them",
        delivery.give,
    ),
    "issue.exception": Ability(
        "Ask for an exception for an issue",
        "work.edit",
        "items, reason, until. Someone else decides",
        delivery.exception,
        NEVER,
        "Someone else is asked to decide.",
    ),
    "code.change": Ability(
        "Change code",
        "code.edit",
        'repository, branch, files: a list of {"path", "edits": a list of {"find": text that is in the file exactly once, "replace"}}. Look at each file first. For a new file, find is empty. It becomes a draft of the person',
        coding.change,
        "You can undo this. A file that you have changed since is left alone.",
        own=True,
    ),
    "code.publish": Ability(
        "Open a pull request",
        "code.publish",
        "repository, branch, title (starts with the key of the ticket, such as PAY-12), text. It holds all drafts of the person for this branch",
        coding.publish,
        "Close the pull request in your code tool to take it back.",
        "This changes something in another tool.",
    ),
    "scan.run": Ability(
        "Scan a branch", "scan.run", "repository, branch, connection", delivery.scan, NEVER, light=True
    ),
    "release.ask": Ability(
        "Ask for a release",
        "release.ask",
        "environment, version, commit (at least 7 characters), repository. A person approves and starts it",
        delivery.release,
        "You can stop the request in Releases.",
        "Other people are asked to approve it.",
    ),
    "project.change": Ability(
        "Change the name of a project", "work.manage", "project, name, code (short name)", work.change_project
    ),
    "board.change": Ability(
        "Change the columns of a board",
        "work.manage",
        'project, add: [{"name": "Testing", "after": "In progress"}], rename: {"Review": "Check"}, remove: ["Waiting"] (only an empty one)',
        work.change_board,
        asks="Everyone in the project sees this board.",
    ),
    "ticket.watch": Ability("Watch tickets", "work.read", "items or where, on (false to stop)", work.watch, own=True),
    "scan.import": Ability(
        "Import the result of another scanner",
        "scan.run",
        "file (the number of the attached SARIF file), repository (owner/name), branch",
        delivery.import_scan,
        NEVER,
        "The issues of the team change with it.",
    ),
    "freeze.add": Ability(
        "Add a release freeze",
        "release.manage",
        "name, starts, ends (2027-01-19 or 2027-01-19T14:00), environment (nothing for all)",
        delivery.add_freeze,
        asks="Nobody can release in this time.",
    ),
    "freeze.end": Ability(
        "End a release freeze",
        "release.manage",
        "name",
        delivery.end_freeze,
        NEVER,
        "Releases are possible again after this.",
    ),
    "environment.lock": Ability(
        "Lock an environment",
        "release.manage",
        "environment, reason. A person opens it again in Releases",
        delivery.lock_environment,
        asks="Nobody can release there until someone opens it.",
    ),
    "application.change": Ability(
        "Change an application",
        "application.manage",
        'application, set: {"name", "description", "owner", "importance" (1 to 4), "sensitivity", "stage"}',
        delivery.change_application,
    ),
    "made.share": Ability(
        "Share an own document, table or view",
        "app.use",
        "item (its number or title), team",
        own.share_made,
        "You can make it private again.",
        "The people of this team can open it then.",
    ),
    "day.change": Ability(
        "Change the own day and home page",
        "app.use",
        "from and to (hours, such as 9 and 17), suggestions, sentence (true or false), ask (true for a yes before every change)",
        own.day_settings,
        own=True,
    ),
    "feedback.send": Ability(
        "Send feedback about AstraForge",
        "app.use",
        "title, text, kind (idea, problem or praise). Only when the person wants to tell the people who run AstraForge something",
        own.feedback,
        "You can remove it in Feedback.",
        "Everyone who uses this AstraForge can read it.",
    ),
    "tests.import": Ability(
        "Add the results of a test run",
        "work.edit",
        "file (the number of the attached JUnit file), repository (owner/name), branch, commit (all of it)",
        delivery.add_tests,
        NEVER,
        "The tickets and releases of the team show these results.",
    ),
    "review.ask": Ability(
        "Ask for a review of an infrastructure, pipeline or access change",
        "work.edit",
        "kind (infrastructure, pipeline or access), title, note, repository, branch, commit (all of it), file (the number of the attached plan or pipeline file). Somebody else decides",
        delivery.ask_review,
        NEVER,
        "Other people are asked to look at it.",
    ),
    "connection.test": Ability(
        "Test a connection",
        "connection.read",
        "connection (its name)",
        delivery.check_connection,
        NEVER,
        own=True,
        light=True,
    ),
    "team.create": Ability(
        "Add a team",
        "org.manage",
        "name. People are invited in Teams and people",
        delivery.new_team,
        NEVER,
        "Everyone in the organization can see the new team.",
    ),
    "chat.name": Ability("Name this chat", "model.use", "name", own.name_chat, own=True, light=True),
    "chat.folder": Ability(
        "Put this chat into a folder",
        "model.use",
        "folder (its name). A new one is made",
        own.file_chat,
        own=True,
        light=True,
    ),
    "file.name": Ability(
        "Rename an own file", "app.use", "file (its name or number), name", own.name_file, own=True, light=True
    ),
    "file.remove": Ability(
        "Delete an own file",
        "app.use",
        "file (its name or number)",
        own.remove_file,
        NEVER,
        "A file does not go to the bin. It is gone for good.",
        own=True,
    ),
    "list.add": Ability(
        "Add to the own list",
        "app.use",
        'tasks: a list of {"text", "due"}. Only for the person who asks',
        own.todo,
        own=True,
    ),
    "list.change": Ability(
        "Change the own list",
        "app.use",
        'items (numbers of my_list), and what changes: "text", "due", "done" (true or false)',
        own.change_todo,
        own=True,
    ),
    "list.done": Ability(
        "Tick off tasks of the own list",
        "app.use",
        'items (numbers of my_list), or "all": true for every open one',
        lambda d, q: own.change_todo(
            d, {**{k: v for k, v in q.items() if k not in ("due", "set", "new_text")}, "done": True}
        ),
        own=True,
    ),
    "list.remove": Ability(
        "Delete from the own list",
        "app.use",
        'items (numbers of my_list), or "all": true for every open one, or "all": "done" for those that are done',
        own.remove_todo,
        own=True,
    ),
    "calendar.add": Ability(
        "Add to the own calendar",
        "app.use",
        "title, starts and ends (2027-01-19T14:00 in the time of the person), people, place. Nobody is invited",
        own.event,
        own=True,
    ),
    "calendar.change": Ability(
        "Move or change an event of the own calendar",
        "app.use",
        "item (its number in my_calendar), and what changes: starts, ends, title, place, people. With only starts it keeps its length",
        own.change_event,
        own=True,
    ),
    "calendar.remove": Ability(
        "Delete an event of the own calendar", "app.use", "items (numbers of my_calendar)", own.remove_event, own=True
    ),
    "document.make": Ability(
        "Write a document",
        "app.use",
        "title, text (all of it, in Markdown). The person can save it as Word or PDF",
        own.new_document,
        own=True,
    ),
    "document.change": Ability(
        "Change an own document",
        "app.use",
        'item (its number), edits: a list of {"find": text that is in it exactly once, "replace"}, or text (the whole new text)',
        own.change_document,
        own=True,
    ),
    "sheet.make": Ability(
        "Make a table",
        "app.use",
        'title, sheets: a list of {"name", "rows": a list of rows, each a list of cells}. A cell can hold a formula such as "=SUM(B2:B9)". The person can save it as Excel',
        own.new_sheet,
        own=True,
    ),
    "sheet.change": Ability(
        "Change an own table",
        "app.use",
        'item (its number), cells: {"B2": 5, "Costs!C3": "=B2*2"}, add_rows: a list of rows, sheet',
        own.change_sheet,
        own=True,
    ),
    "made.remove": Ability(
        "Delete own documents, tables and views", "app.use", "items (numbers of documents)", own.remove_made, own=True
    ),
    "memory.add": Ability(
        "Remember something about the person",
        "app.use",
        "text. Only when the person asks for it",
        own.remember,
        own=True,
    ),
    "memory.change": Ability(
        "Change what is remembered",
        "app.use",
        "text (some words of the line), to (the new line)",
        own.change_memory,
        own=True,
    ),
    "memory.remove": Ability(
        "Forget something about the person", "app.use", "text (some words of the line)", own.forget, own=True
    ),
    "bin.restore": Ability(
        "Bring something back from the bin",
        "app.use",
        "items (numbers of bin)",
        own.restore,
        "You can delete it again.",
    ),
    "bin.empty": Ability(
        "Delete for good what is in the bin",
        "app.use",
        'items (numbers of bin), or "all": true for everything of the person',
        own.empty,
        NEVER,
        "This cannot be brought back.",
    ),
}


SAYS = {
    "application.create": "register application create catalog",
    "environment.create": "create environment deploy configure",
    "project.create": "create add make new start set project plan",
    "ticket.create": "create add make new write open split break plan log raise ticket task bug story epic",
    "ticket.change": "change set update assign reassign give rename edit make priority owner due mark put move raise lower",
    "ticket.move": "move put close finish done complete start reopen mark resolve set progress review",
    "ticket.close": "close finish done complete mark resolve move set",
    "ticket.comment": "comment write note reply answer say tell add ask",
    "ticket.wait": "wait link block depend first before",
    "ticket.free": "wait link block depend unlink remove free",
    "ticket.delete": "delete remove clear bin trash clean drop erase",
    "ticket.plan": "plan sprint put move add backlog schedule",
    "sprint.create": "create add make new plan sprint start",
    "sprint.change": "change rename move extend shorten set update edit goal",
    "issue.give": "give assign ticket owner create make hand send distribute",
    "code.change": "change fix write add update edit refactor remove make implement create rename replace delete correct",
    "project.change": "rename change name call update project",
    "board.change": "column columns state board add rename remove change",
    "ticket.watch": "watch follow tell notify keep stop unwatch",
    "scan.import": "import scan upload sarif result load read add",
    "freeze.add": "freeze stop release releases holiday block no",
    "freeze.end": "freeze end stop lift open release",
    "environment.lock": "lock block stop close release",
    "application.change": "change set update owner rename application importance",
    "made.share": "share give show open send team",
    "day.change": "day start end begin work hours ask suggestions home set change turn",
    "feedback.send": "feedback idea problem praise tell report suggest send bug",
    "tests.import": "test result junit import add read upload load",
    "review.ask": "review ask check look approve change plan",
    "connection.test": "test check connection work connect",
    "team.create": "team add create new make",
    "chat.name": "rename name call chat conversation title",
    "chat.folder": "folder put move file sort chat conversation",
    "file.name": "rename name call file",
    "file.remove": "delete remove clear clean drop erase",
    "scan.run": "scan check test run look",
    "list.add": "add create make put remind remember list todo note need want",
    "list.change": "change move put set rename edit update due tomorrow later",
    "list.done": "done finish complete tick check did mark close",
    "list.remove": "delete remove clear bin trash clean drop erase",
    "calendar.add": "add put book schedule plan create make calendar meeting event remind block set",
    "calendar.change": "move change reschedule shift postpone push bring rename later earlier instead set update edit extend shorten delay",
    "calendar.remove": "delete remove cancel clear bin drop erase",
    "document.make": "write make create draft put turn save keep prepare generate give want need export document doc word pdf report file page letter summary summarize",
    "document.change": "change edit rewrite update add remove shorten extend fix correct replace write make translate improve put insert rename",
    "sheet.make": "make create put turn save keep prepare generate give want need export table sheet excel spreadsheet list csv xlsx",
    "sheet.change": "change edit update add remove fix correct replace put set insert calculate sum make rename",
    "made.remove": "delete remove clear bin trash clean drop",
    "memory.add": "remember note know keep save",
    "memory.change": "remember change update correct",
    "memory.remove": "forget delete remove",
    "bin.restore": "restore bring back undelete recover return undo",
}
ABILITIES = {name: a._replace(says=SAYS.get(name, "")) for name, a in ABILITIES.items()}


# what models call these when they do not remember the name
def _names(ability: str, *others: str) -> dict:
    return dict.fromkeys(others, ability)


THINGS = {
    "list": ("todo", "todos", "my_list", "to_do", "task_list"),
    "calendar": ("event", "events", "meeting", "my_calendar", "reminder", "appointment"),
    "ticket": ("tickets", "issue_ticket", "story"),
    "project": ("projects",),
    "sprint": ("sprints",),
    "memory": ("memories",),
    "made": ("document", "documents", "view"),
    "bin": ("trash",),
}
VERBS = {
    "add": ("create", "new"),
    "create": ("add", "new"),
    "change": ("update", "edit", "move", "reschedule", "modify", "set"),
    "remove": ("delete", "cancel", "clear"),
    "delete": ("remove", "cancel"),
    "done": ("complete", "close", "finish", "check", "tick"),
    "restore": ("bring_back", "undelete"),
    "empty": ("clear", "delete", "remove"),
    "close": ("complete", "finish", "done"),
}
ALSO = {
    **{
        f"{thing}.{verb}": name
        for name in ABILITIES
        for own, does in [name.split(".")]
        if own in THINGS
        for thing in (own, *THINGS[own])
        for verb in (does, *VERBS.get(does, ()))
        if f"{thing}.{verb}" not in ABILITIES
    },
    **_names("list.add", "task.add", "tasks.add"),
    **_names("calendar.add", "calendar.event", "calendar.reminder"),
    **_names("ticket.move", "tickets.move", "ticket.state"),
    **_names(
        "document.make",
        "document.create",
        "document.add",
        "document.new",
        "document.write",
        "document.save",
        "doc.make",
        "doc.create",
        "file.make",
        "file.create",
        "word.make",
        "pdf.make",
        "report.make",
    ),
    **_names("document.change", "document.update", "document.edit"),
    **_names(
        "sheet.make",
        "sheet.create",
        "sheet.add",
        "sheet.new",
        "table.make",
        "table.create",
        "excel.make",
        "excel.create",
        "spreadsheet.make",
        "spreadsheet.create",
        "csv.make",
    ),
    **_names("sheet.change", "sheet.update", "sheet.edit", "table.change", "table.update", "table.edit"),
    "memory.save": "memory.add",
    "ticket.archive": "ticket.delete",
}
