# AI first

**The goal:** one free place where people in technology and business say in plain words what they need, and it gets done across tickets, code, security, releases and the tools that a company already has. The AI is the way in. The tabs are where people look, compare, check and prove.

**The test for everything new:** can it be done with one sentence, does it reach over at least two areas, and is the result proven? If not, it waits.

**The first milestone** is this request, from start to finish: *"Find our critical vulnerabilities, give them to the owners, prove the fixes, and tell me when we can release."*

Marks: `[ ]` to do, `[x]` done and tested here, `[L]` built with stand-ins and still needs a real account or model.

## Three ways to see something

The AI does not draw a new screen for every question. That would be slow, cost a model call each time, look different each day, and nobody could rely on it. It takes the first of these that fits:

| | What it is | When | Cost of opening it again |
| --- | --- | --- | --- |
| **1. Tab** | A fixed page, such as the board or the issues | Always there, also without AI. The same for everyone, so people can talk about it and check it | No model call |
| **2. Tab in focus** | The same page, opened by the AI with the right filter, order and item | "Show me the late critical issues of Payments". **The normal case** | No model call. The address holds the filter and can be shared |
| **3. Built view** | A page made of ready blocks: number, list, table, chart, timeline, board | When no tab answers it, mostly over several areas: "each team, its open issues and its deadline" | No model call. The recipe is kept and reads the numbers fresh |

A short answer stays in the chat and needs no page.

**Rules for views**

1. The AI chooses blocks and filters from a fixed list. It never writes HTML, code or a query.
2. Every number and row comes from AstraForge, not from the model, and leads to its item.
3. A view shows each person only what they may see. A shared view can look different for two people, and says so.
4. "Show me" opens the page. In any other case the AI offers a link. It never takes someone away from unsaved work, and Back returns to the same place.
5. A page always says which filter is on, and one button removes it.
6. A view can be pinned. Pinned views stand in the menu under "My views". A view that nobody pinned is gone with its conversation.
7. The number of tabs does not grow by itself. A new tab needs a reason: many people need it often, or work is done on it that a view cannot do. First it is a ready-made view, then a tab.

**Which pages stay fixed**

| Group | Tabs | Why a fixed page |
| --- | --- | --- |
| Home | Chat and what needs you today | The way in |
| Astra Orchestrator | Board, Sprints, Tests | People move and order things by hand, together |
| Astra Workbench | Code, Applications | Reading and comparing files needs room |
| Astra Cops | Issues, Findings, Compare branches, Exceptions | Decisions that someone must be able to check later |
| Astra Deploy | Releases, Changes, Pipelines, Infrastructure, Runs | Approvals, and what stands in the way |
| Insights | Reports, Evidence, **My views** (new) | Totals that everyone reads the same way |
| Set up | Connections, AI models, Teams and people | Rights and keys are never set by a sentence alone |

The four sections keep their Astra names. An administrator can change them in Settings.

Calendar and patching begin as ready-made views, under rule 7 for views.

## Rules for every task

1. **Links.** A link is a kind and the id of a record that AstraForge looked up. The app builds the address. A model never writes one, and an address that it writes stays plain text. The right to see the item is checked again each time a link is opened. A wrong link, a removed item and one that belongs to someone else get the same answer.
2. **Confirmation.** Small changes that can be taken back start at once. Fixed rules in `abilities/plans.py` decide what waits for a yes, and never the model. A yes counts for exactly the changes that were shown: the items, the old and new values, and the version of each item. Before it runs, every item is read again. One that changed in the meantime is not touched, and is shown as a conflict. A yes works once, for one person, for a short time.
3. **Undo.** Each action says whether it can be undone, see the table below. An item that someone changed since is left alone, and only the person can overwrite that. Deleted tickets, to-dos, events and documents stay in the bin for 30 days.
4. **Patching.** AstraForge does not promise a "safe" version. It shows a recommended compatible version, the advisories behind it with their source and date, and what is still uncertain.
5. **Rights.** The AI never sees or does more than the person who asks, and a team's work goes only to models that this team may use.
6. **No sample data in the app.** Whoever installs AstraForge gets an empty workspace, as with any product for companies. Invented names and work belong in `docs/demo` and `tests`. A test checks this.
7. **Nothing gets lost.** The AI is a new way to the same features. No feature, permission, check or module goes away for the new look. A list of all requests is compared with the version before, and a request that disappears needs a reason in the changelog.
8. **Review.** Each part is a separate change that can be reviewed alone, with its test results and known gaps. Large steps are split into several.

| Action | Undo |
| --- | --- |
| Create, change, move, assign or link a ticket in AstraForge | Yes, unless someone changed the item since. That item is shown and left alone |
| Delete a ticket, a to-do, an own event, a document or a view | Yes, for 30 days, with everything that hung on it |
| Delete a project, close a sprint, empty the bin | No. It asks first and says what is lost |
| A comment in AstraForge | Yes, it is removed. People who were told have already read the message |
| A comment or change in Jira, GitHub or another service | Not promised. AstraForge can send a correction |
| A calendar invitation | No. It can be cancelled, and the guests get a second mail |
| A merged pull request | No. AstraForge can prepare a pull request that takes it back |
| A started pipeline or release | No. It can be stopped or replaced by another release |

## Step 1: AI home page, done

- [x] The chat as the first page, with what needs you today. Links to the exact item. A menu in groups. It works without a model
- [L] The AI reads tickets, epics, issues, changes, releases, tests, applications and the history

## Step 1b: A home page that knows your day

The first page is one day of one person. A line across the top shows meetings, releases and deadlines, and a star marks now. Under it stands one sentence that fits this moment, and the question box. On the left: what you did and made. On the right: your own list.

- [x] 1a. **The sentence.** AstraForge chooses it by fixed rules from facts, in this order: something just ended (a meeting, a release), something starts soon, a decision waits for you, an unfinished chat, the end of the day, or nothing special. No model writes it, so it costs nothing, is there at once, works without AI and cannot invent anything. It can be turned off
- [x] 1b. **After a meeting** it asks how it went, once. It knows the title, the time and what you had open for it, not what was said. Notes and tasks come from what you write or paste
- [x] 1c. **Your list.** Own items that stay until they are done. Tickets, decisions and dates can stand in it too: a tick on a ticket asks whether the ticket itself is done
- [x] 1d. **Suggestions** from comments that name you, reviews, tickets and invitations, each with its reason. Nothing gets into the list before you add it. One that you refuse does not come back
- [x] 1e. **Made with you:** documents, reports and views from your chats, with the newest first and those that you pin. They are private until you share them
- [x] 1f. **What the AI remembers** about you is a page where you read, change and delete each line, or turn it off
- [x] 1g. **The day line.** Before a calendar is connected (task 28) it shows releases, sprints, freezes and dates from AstraForge

*Tests:* the sentence for each moment and time zone, also at midnight and with two things at once. Nothing private reaches another person, an administrator, a report, the history or a shared view. Two devices of one person. A removed person. An empty first day shows nothing invented.
*Parts for review:* 1b-i list and suggestions, 1b-ii sentence and day line, 1b-iii documents and pins, 1b-iv memory.

### What is yours, and what belongs to the team

| Only you | The team, by role | Private until you share it |
| --- | --- | --- |
| Chats | Projects, boards, sprints, tickets, comments | Documents and reports from a chat |
| Your list and the suggestions | Repositories, scans, issues, releases | Views and pins |
| Your calendar. Others see at most "busy" | Applications, tests, evidence | Notes of a meeting |
| What the AI remembers about you | Team reports and dates | Goals |
| Settings, notifications, drafts | Connections and models of the team | |

- Private means that the app and the row rules of the database keep it from colleagues, managers and administrators. Chats work like this today, and a test proves it. Someone with full access to the server and its keys can still read the data. The guide has to say this openly.
- Sharing gives the link, never more rights: a reader sees only the parts that their role allows.
- The history records that something was made or shared, not its text.
- When someone leaves, their private things are deleted after a time that the organization sets. Team work stays.

## Step 2: The AI takes you there

- [x] 1. Each tab keeps its filter, order and chosen item in its address. Today most filters are lost when the page changes
- [x] 2. The AI opens a tab in focus. AstraForge builds the address from checked values, as with links to items
- [x] 3. A bar on the page says what is shown and why, with "Show everything"
- [x] 4. A side chat on every tab. It knows the page, the filter and the open item, and the conversation goes on from page to page
- [x] 5. "Show me" opens, everything else offers. Unsaved work is never left

*Tests:* every filter of every tab survives a reload, Back and sharing. A changed address shows a normal page or a clear message, never an error or more than allowed. 40 requests lead to the expected tab and filter. "Assign this" means the open item only.
*Parts for review:* 2a filters in the address, 2b opening in focus, 2c side chat.

## Step 3: Abilities, with a yes before each change

- [x] 6. One form for an ability: name, what it needs, what it changes, whether it can be undone. A module can add its own
- [x] 7. Planning by asking: create and change projects, epics, sprints and tickets, assign, move, comment and link, and make a plan with tickets from a goal
- [x] 8. The plan before the yes, under rule 2, and conflicts
- [x] 9. Many items at once, in the background, with a message at the end: "Close all tickets of this epic"
- [x] 10. Undo under rule 3, and a record of who asked, what the AI did and what changed
- [x] 11. Security and release: scan, give an issue to its owner, set a deadline, compare branches, ask for a release. The AI never approves

*Tests:* nothing changes before the yes. A yes that is used twice, too late, by someone else, or after an item changed. A large epic, blocked tickets and a stop halfway. Hidden instructions in a ticket, a file or a service start nothing.
*Parts for review:* 3a the form and the yes, 3b tickets, 3c many items, 3d undo, 3e security and release.

**Try it for real.** The owner decided on 2026-12-29 to build all steps first. The trial with a real model and a test repository comes right after them, and what goes wrong there is fixed before anything new.

## Step 4: The tools that a company already has

- [L] 12. The AI may use the 45 connectors, first only to read. They hold 87 ready requests today, 9 of them change something
- [L] 13. It picks the tool of the company when one is connected, and the part of AstraForge when not
- [L] 14. Changes in another tool, one kind at a time, each with a yes and its own limit for undo
- [L] 15. Other assistants can use the abilities of AstraForge, with the same rights and the same yes

*Tests:* stand-ins for each kind of service. An answer of a service that is too large, wrong or gives orders. A key that may do less. No data of one team in a connection of another.

## Step 5: Goals that go on

- [x] 16. A goal with steps, an owner and an end. It follows fixed rules and asks no model, so it needs no budget
- [x] 17. It goes on after a restart, waits for scans and people, and asks when it needs a decision
- [x] 18. A page of the goal: what is done, what is next, what waits for whom. This is a tab in focus or a built view, not a new kind of page
- [x] 19. Pause, change and stop
- [L] 20. **The first milestone**, with proof of each fix

*Tests:* a stop at each step and a new start. A goal whose owner loses a right stops. Nothing is done twice. The budget ends it. A fix that was only silenced does not count.

## Step 6: Built views

- [x] 21. The blocks, their sources and the recipe
- [x] 22. The AI builds a view, and changes it by asking: "only the last month", "as a table"
- [x] 23. Pin, name, share and remove. "My views" in the menu
- [x] 24. Ready-made views for each team: throughput, velocity, cycle time, and a burndown that stands beside the deadline, with a forecast of the day when the work ends and what changed it (work added, people away). It says when there is too little data. Also the risk of each application
- [x] 25. A written report from a view, for managers

*Tests:* the numbers equal examples counted by hand and the same number in the tabs. Two people with different rights. 20 blocks on one page stay fast. No model call when a view is opened again.

**Notes.** `views.py` holds the blocks, `web/js/views.js` and `chart.js` draw them, and the module `reports` adds its measures. A recipe keeps only names from tables, so it cannot name a query or an address. Views can also be put together by hand, so nobody needs a model for them. The burndown plays the coming days 400 times with the working days of the last four weeks and names the middle and the late end. The people who are away count from step 7 on, when there is a calendar. One change of a view can be taken back. A report is a document with the numbers of that moment, and the AI can then rewrite it. No view counts what a single person has finished.

## Step 7: More abilities

- [L] 26. Developers: questions about the code, and a plan and code for a new feature
- [L] 27. Patching, in this order:
  - what is old: libraries of each application, operating systems, databases, and **AstraForge itself**
  - where, how and when to update: a recommended compatible version under rule 4, the steps, and a time that fits the sprint and the freezes
  - alerts from the list of CISA of vulnerabilities that are used in attacks
  - a pull request with the update of a library, after a yes
  - a small job on each Linux and Windows machine or server that reports missing updates on a schedule. It only reports
  - AstraForge finds its own signed release, shows what changes, makes a backup and updates after a yes. The check of the signature exists today
- [L] 28. Calendar: a view with sprints, releases, freezes and deadlines, then Outlook, Google and other calendars as connections. Plan a meeting with a yes, a message before it starts, no second invitation
- [?] 29. Look at how often the ready-made views for patching and calendar are used, and decide whether they become tabs

**Notes.** Code: `coding.py`, with looks for files and lines, and drafts that wait for a yes. Patching: the module `patching` reads deps.dev, osv.dev, endoflife.date and the list of CISA. Libraries with a second file that only their own tool can write get a ticket with the exact command and no edit. The scripts for machines only read. AstraForge loads its own signed release after a yes and checks it, and a person runs the update, because a program that replaces itself while it runs is hard to stop and to take back. Calendar: Outlook, Google and others come in through their private address, which needs no approval by an administrator, and AstraForge only reads them. Invitations go out by mail, or as a file when there is no mail server. Task 29: both became pages, because people work on them and do not only look (rule 7). Real use has to show whether that was right.

## Step 8: Ready to share

- [x] 30. Guided first setup, and a Users entry in Settings
- [x] 31. "Start here", with a separate folder, guide and test for each kit: `deploy/linux`, `deploy/windows`, `deploy/container`, `deploy/azure`. The app is the same in all of them
- [L] 32. A deployment pipeline for people who copy the repository: development, test and production as separate environments, each with its own values, secrets and approval. Placeholders are marked, and the pipeline stops with a clear message when one is left
- [x] 33. One command in `docs/demo` that starts the server edition with invented teams
- [x] 34. Try to make the AI give away data or act without a yes
- [x] 35. Everything again: both databases, without each module, an update from the version before, guides and pictures

**Notes.** Settings has "First setup" and "Users". [START_HERE.md](../START_HERE.md) leads to one folder for each way to install. The pipeline template was checked as a file and has never run. `docs/demo/teams.py` was started against a real PostgreSQL, and all six people could sign in. In `tests/test_attacks.py` the model works for the attacker, so the tests ask what AstraForge allows and not whether a model is clever. No request of the version before is gone, apart from the one for sample data, which moved to `docs/demo` as asked.

## Where each wish of the owner stands

| Wish | Task |
| --- | --- |
| The AI finds, answers with exact links, and works in every tab | Step 1 done, 1 to 5 |
| Create and update plans and tickets, close all tickets of an epic, get a message | 6 to 11 |
| The tools that a company already has | 12 to 15 |
| Work that goes on for days | 16 to 20 |
| Overall picture, dashboards and reports for managers, burndown beside the deadline | 21 to 25 |
| Developers ask about code and new features | 26 |
| Known and new vulnerabilities, whether a team has updated its app, long open tasks | 11, 20, 24, 27 |
| Patch management for libraries, databases, operating systems and AstraForge | 27 |
| Calendar with Outlook and others, reminders | 28 |
| A home page that changes with the day, own list, suggestions, chat history, things made in a chat | 1a to 1g |
| Personal things stay personal, team work follows the roles | Table in step 1b. Built for chats, drafts, approvals and notifications |
| First setup, Linux and Windows apart, own pipeline with placeholders | 30 to 33 |
| Users and roles | Built in the server edition. A way to it from Settings: 30 |
| Leave out or replace parts | Built, see [MODULES.md](../MODULES.md) |

## What could go wrong

| Risk | What we do |
| --- | --- |
| The AI picks the wrong tab or filter | The bar shows what it chose, and one button removes it. The 40 requests are run again with each model that someone tries |
| Two places show different numbers | Tabs, views and answers use the same queries |
| Built views pile up | Only pinned ones stay. One that was not opened for 90 days is offered for removal |
| Model cost | Opening again needs no model. Goals have a budget |
| Too many abilities confuse a model | It first sees areas, and then the abilities of one area |
| Nobody needs it | After the first milestone, five people from security or DevOps try it. Their problems decide what comes next |

## Review notes

### Part 1a: ask and links

- **Built:** `places.py` holds the only table of what a link can open. `ask.py` holds what a model may look up, with fixed queries. `chat.py` runs at most four rounds of looking for one answer. The first page is the chat, with what waits for the person under it.
- **How it looks things up:** the model writes one line with the name of a look and its filters. This works with every model and needs no special support by a provider.
- **Results:** see [PROGRESS.md](PROGRESS.md).
- **Known gaps:** No real model has answered yet, so nobody knows how often one picks the wrong look. Small local models will do this worse. A number leads to the right item, but the sentence around it is still written by the model and can be wrong. A test run has no page of its own and gets no link. Someone who may read the history sees its lines in answers without links. The AI reads no code and no reports yet.

### Part 1b: menu in groups

- **Built:** Home, six groups that open and close (the one in use is open) and Settings. The menu shrinks to icons. It remembers both. A person sees only the places that they may use, and an empty group is not shown. A module can choose its group.
- **Known gaps:** On windows up to 1240 pixels wide the menu is one row of places as before, without groups. The pages keep their names, such as Astra Cops under Secure.

### Steps 1b, 2 and 3: the day, pages in focus, and changes with a yes

- **Built:** `day.py` (own list, suggestions, sentence, line, documents, memory), `focus.py` (the only table of pages and filters that an address may hold), `abilities/` (what the AI can change, plans, the yes, undo). In the browser `home.js`, `made.js`, `agree.js`, and `chat.js`, which now also stands beside every page.
- **How a change works:** the model writes one line, such as `DO {"do": "ticket.move", "items": [7], "to": "Done"}`. AstraForge turns the numbers into items, builds the exact requests and shows them. The yes runs the same requests as a click, through the same check of rights, and each item must still have the version that was shown.
- **Tests:** nothing changes before the yes for each ability; a yes twice, too late, by someone else, by a token, by four clicks at once; an item that changed; 62 tickets of one epic in the background; a stop halfway; a server that is switched off in the middle; undo with tickets that people have changed; orders hidden in a ticket; changed addresses; other time zones and midnight; that colleagues and administrators see nothing private, also in the database itself.
- **Known gaps:** no real model has chosen an ability yet. When AstraForge is switched off in the middle of a change, that one change is reported as uncertain and not repeated. Turning on a type for a board is not taken back by undo. The own calendar is filled by hand until step 7.

### Steps 4 and 5: the tools of the company, and goals

- **Built:** `outside.py` (two looks and one ability for the 45 connectors), five new requests that change something in GitHub, GitLab and Jira, the module `assistants` (the Model Context Protocol, at `/api/mcp` on a server and with `astraforge mcp` on a PC), and the module `goals` with nine kinds of steps.
- **How a goal works:** each step looks at what is true now and says done, wait, or a person has to decide. It can look a hundred times and does nothing twice. A change is a plan with a yes, as in a chat. A new scan is the only thing that it starts by itself, because reading the code changes nothing.
- **Tests:** the first milestone from the question to the approval, with a fix that was only silenced and went back to its owner; a new start of the app; a deleted ticket; a no; a person who left; sharing; another assistant that tries to say yes; answers of a tool that are too large or hold orders; addresses such as `javascript:` in an answer.
- **Found on the way:** an import in which a warning was only switched off counted as the same scan and was ignored. It is a new scan now.
- **Known gaps:** no real tool, no real scanner run and no real assistant was tried. The nine changes follow the public documentation of the services.
