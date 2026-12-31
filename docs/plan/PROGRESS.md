# Progress

Newest first. Each run adds: date, item, what was built, how it was tested (simulated or live), what is open, and what the next run should know.

## 2026-12-31, Phoenix objective-loop priority

- **Built:** migration 40, private objective ledger tied to persisted plan steps; bounded follow-up, usage-limit preservation/reset, active-page continuation after human approval, secure known-service setup fallback. Three exact owner requests get small-model hints with current/previous spreadsheet; tolerant date parser with ambiguity notices.
- **Tested:** simulated model stops after one area, false completion, bounded idle, usage limit after real plan mutation, persisted progress after Chat restart, exact request replay rejection, approval status from database, cross-person objective denial, three 8K prompts and date formats. No real provider/secret used.
- **Open:** native function tools, semantic per-item checklist and objective decomposition, unattended restart continuation, changed-request deduplication, full UI/browser/PostgreSQL and live model verification. Prioritize these ahead of broad feature work.

## 2026-12-31, Phoenix project monitoring and protected setup

- **Built:** Read-only project-completion goal and optional inclusion in checklist import; confirmed application and protected environment setup; opt-in context hint and secure connection picker after detected secret removal.
- **Tested:** Actual checklist through deterministic plan API and SQLite: 99 completed steps, zero failed (88 tickets, 2 sprints, 6 reminders, 1 project, 1 to-do, 1 goal). Isolated tests for protected environment creation and duplicate prevention, actual goal completion and deleted work; JavaScript syntax check and clean offline scan.
- **Open:** Live models, browser and PostgreSQL verification of new changes, remaining planned tasks and AI coverage, complete goal undo, general deployment plan execution.

## 2026-12-31, Phoenix connection cards and duplicate imports

- **Built:** Typed secure setup cards for catalog connections and models (user presses and existing API checks), durable per-person/team identical-checklist detection (migration 39), CI action inventory gate for all 302 mutation routes.
- **Tested:** SQLite simulated model setup, permission denial, duplicate pending plans, undo and synthetic unclassified route. All 12 CI jobs on the previous Phoenix head passed. Browser launch blocked by missing Chromium executable; new PostgreSQL CI pending.
- **Open:** Changed-row reconciliation, live connection/use continuation, other secure forms, real models, generalized orchestration and broader AI coverage.

## 2026-12-31, Phoenix checklist import

- **Built:** An explicit Excel/CSV checklist import capability; open rows become a project with optional planned sprints, weekday due dates, a personal review to-do and reminders. One human confirmation; failed project creation blocks dependent personal follow-ups. Source references preserved; no third-party packages added.
- **Tested:** Actual 88-row workbook through two isolated SQLite runs with simulated model replies (8K/32K contexts): 98 changes each, zero failed. Focused regression suite and scanner; see Phoenix plan for limitations.
- **Open:** Real-model runs, goals, broader project-plan parsers, secure connection forms, registry coverage, retry/reconciliation, independent PostgreSQL and release gates.


## 2026-12-31, Phoenix increment 1

- **Built:** Initial B01/B02/B08 work, plus a bounded creation-batch path for B03/B04/B05/B07. Existing plan persistence, execution, and undo are reused. New project tickets may reference planned sprints by name. See [Phoenix](phoenix/README.md).
- **Tested:** Simulated-model and SQLite focused tests; full baseline run showed eight sandbox-dependent failures/errors in this cloud environment. No test skipped to make a build pass.
- **Open:** Full dependency engine, secure forms, deterministic file ingestion, live small/strong model runs, complete action coverage, PostgreSQL/browser and release gates.
- **For next run:** Work only on feature/phoenix as requested by the maintainer. Preserve main; review risks and test each slice. Commit through the authorized maintainer GitHub connection.


## 2026-12-31, Astra Talk and the open points, on `feature/convergence-closure`

- **Built:** T70 to T73 as the module `talk`, with a row rule that knows who is in a conversation, and triggers for the legal hold. T75 as the table `guests` and a second part of the rights of a person (`Actor.guest`). The session of the database never names the team of a guest, so every row outside the project stays hidden by itself. T76 as an index on parts of words and a function that looks only at chats of the person in the session. T77 as the module `localtests`. T78 in `connector.py`.
- **Tested:** Both databases, every role with every request, and a browser with two people who write to each other, a guest, a phone and both looks. Docker was a stand-in that notes how it is called, because there is none on this machine.
- **Open:** T74 waits for the owner. A guest has no AI, no Astra Talk and no reports. Someone who has a role in the team cannot have a stronger one for a single project. Local tests have not been tried with a real Docker or on Windows.
- **For the next run:** `people.who_can(..., project=...)` also finds guests. Give the project whenever someone is to hear about one. A new actor that is made from the rights of another one leaves the guest part out, on purpose.

## 2026-12-31, live updates and mail, on `feature/convergence-closure`

- **Built:** T66 as `live.py` and the last part of `app.js`: a short question every three seconds, compared with the rights of that moment. T67 to T69 as the module `mailbox`: sorting by fixed rules (`sort.py`), four readers (`services.py`), and a list that lies only in memory.
- **Tested:** Both databases and a browser with two people. 500 open pages were simulated on two cores. The four services were stand-ins with answers as their makers describe them. No real mailbox, Teams or Slack has been used, so T67 to T69 are marked `[L]`.
- **Open:** Mentions in channels of Teams are missing, because Microsoft offers no small right for them. Slack does not say whether someone has answered, so such a message stays until *Done*.
- **For the next run:** A module adds to `app.live_sources` for live updates of its own. `app.grants.begin` and `taken` sign a person in to another service and come back to the page that is named. A card on Home with `later` is filled after the page.

## 2026-12-31, data protection, on `feature/convergence-closure`

- **Built:** T57 to T65. `careful.py` in front of every model and every share. Legal hold as triggers in PostgreSQL (`rowrules.py`, `HOLDS`), with modules `cases`, `purview`, `feed` and `shelves`. `keep.py` with rules for a team or a level and one question for the job and the preview. Sealed files in `store.py` and `keys.py`. Migrations 33 to 36. The right `case.manage` and the role *Legal and investigations*.
- **Tested:** Both databases, each role with each request, and a browser with four people. Purview, Sentinel, Splunk and syslog were tested against stand-ins with the forms that their makers describe. No real one has been used.
- **Open:** Purview does not get what the AI looks up, only questions and answers. Syslog cannot say that something arrived, so a break in that moment can lose events; HTTPS cannot. The check for sensitive data does not read pictures. A hold exists only on PostgreSQL.
- **For the next run:** `second.need(strict=True)` never lets anyone go alone, and `not_for` in the payload hides a request from someone. A new table with private or team content needs the trigger `held` (see `SHELVES`). `app.models.gates` is where another outside check can stand.

## 2026-12-31, what a day in a company showed, on `feature/convergence-closure`

- **Built:** T79 to T87. Two modules: `requests` (a desk of a team, the request, and a short talk) and `duties` (duties, steps for joiners and leavers, audits). `reports/summary.py`. Migration 32 for strict environments and for the place of an idea. Four roles.
- **Tested:** Both databases, every role with every new request, and a browser with seven people in light and dark, wide and narrow. Simulated: no real directory, no mail server and no AI model.
- **Open:** The day for a duty is a day of the server and not of the person. A step that waits for another team is done when its ticket is done.
- **For the next run:** `notices.own` tells someone about something of their own without a right of a team. `app.records` collects what an audit has to hold. `app.feedback.takers` is where a module offers a place for ideas.

## 2026-12-31, files, documents and folders, on `feature/convergence-pilot-v2`

- **Built:** One store for the content of files: the database, a folder, S3 or Azure Blob. PDF, Word, Excel, PowerPoint and pictures in the chat, read in a process of its own. My files. Documents and tables with formulas that the AI makes and changes, Word, Excel and PDF files without packages, earlier versions. Search in chats and files, folders with instructions and files, changing a question, asking again, and a shared copy.
- **Tested:** Both databases, without packages, without modules, and a real browser in light and dark, wide and narrow. The PDF reader was compared with pdftotext on 35 files, and about 7,800 damaged files were given to all readers. The files that AstraForge makes were opened with LibreOffice, openpyxl, python-docx, pypdf and qpdf. S3 and Azure Blob were local stand-ins.
- **Open:** Real S3 storage was tried only with Garage on one machine. No bucket at Amazon, no container at Azure, no ClamAV and no AI model that sees pictures has been used. Real Word and Excel have not opened the files yet.
- **For the next run:** `store.py` knows the content and `files.py` the person. A new kind of file needs a reader in `papers.py`, which may import nothing from the app. Everything that others wrote has to set `strange` in the chat.

## 2026-12-30, rights and protection for a trial in a company, on `feature/convergence-pilot`

- **Built:** The findings of an attack on approvals, tokens and roles are closed. 49 rights and 17 roles, Administration as its own place, a second person for what weakens a protection. Confidential items, areas in the row rules, roles for divisions, own connections, handing over, refused attempts, request limits, retention and encrypted backups.
- **Tested:** Both databases. A test looks for one word of a confidential item in every answer that each role can get. Every request was tried by every role inside its own team too. Every page was opened as each of the 17 roles in a real browser. 5,000 tickets, 20,000 issues and 100,000 events on PostgreSQL. The other services were stand-ins.
- **Open:** Nobody else has attacked it yet. No live GitHub, Azure DevOps, Jira or Entra ID account has been used. Files still lie in the database, up to 10 MB each. A guest who sees only one project does not exist yet.
- **For the next run:** Records for files, and a place for them outside the database. A new table needs an area in its row rule. A new list that a system job makes for people has to leave out confidential items, because the system sees everything.

## 2026-12-30, small changes at once and a bin, on `feature/ai-first-2-abilities`

- **Built:** Rules in code that decide what the AI does at once and what waits for a yes, new abilities to change and delete, a bin for 30 days, undo in the chat with conflicts, and changed or cancelled invitations.
- **Tested:** Both databases and a real browser in light and dark, with hidden orders in titles, tickets and attached files. The AI model and the mail server were stand-ins.
- **Open:** No real model and no real mail program has been tried. After a list of titles, the check of what the person asked for knows English words only. In another language the AI asks more often.
- **For the next run:** A list from Excel in the chat, and connections that are set up from the chat.

## 2026-12-30, setup, kits and attacks, on `feature/ai-first-2-abilities`

- **Built:** Step 8 of [AI_FIRST.md](AI_FIRST.md): first setup and users in Settings, a guide for each way to install, a pipeline template, the demonstration with teams, and attacks against the AI.
- **Tested:** Both databases, a real browser, and the demonstration with a real PostgreSQL. The pipeline template has never run on GitHub.
- **Open:** One real AI model, one real repository, one real calendar and one real Windows machine. See [KNOWN_GAPS.md](../launch/KNOWN_GAPS.md).
- **For the next run:** Fix what real use shows, before anything new.

## 2026-12-30, code, patching and calendar, on `feature/ai-first-2-abilities`

- **Built:** Step 7 of [AI_FIRST.md](AI_FIRST.md): questions about code and changes to it, the module `patching` with scripts for Linux and Windows, and the module `calendar`.
- **Tested:** Both databases and a real browser. The script for Linux ran on a real Linux machine. deps.dev, osv.dev, endoflife.date, CISA, the code host and all calendars were stand-ins.
- **Open:** The script for Windows has not run on Windows yet. No real calendar has been read.
- **For the next run:** Step 8, setup, kits, attacks and the last full check.

## 2026-12-30, views and reports, on `feature/ai-first-2-abilities`

- **Built:** Step 6 of [AI_FIRST.md](AI_FIRST.md): views put together by the AI or by hand, five ready-made ones, a burndown with a forecast, reports, and pinned items in the menu.
- **Tested:** Both databases, with numbers counted by hand, and a real browser in light, dark and at 390 pixels. The AI model was a stand-in.
- **Open:** The forecast has only seen invented work.
- **For the next run:** Step 7, code questions, patching and the calendar.

## 2026-12-30, connected tools and goals, on `feature/ai-first-2-abilities`

- **Built:** Steps 4 and 5 of [AI_FIRST.md](AI_FIRST.md): the AI reads from the connected tools and prepares changes there, other assistants can use AstraForge, and goals that go on for days up to the approval of a release.
- **Tested:** Both databases and a real browser. All services, scans and assistants were stand-ins.
- **Open:** Nothing here was tried with a real account.
- **For the next run:** Step 6, views and reports.

## 2026-12-30, the day, pages in focus and changes with a yes, on `feature/ai-first-2-abilities`

- **Built:** Steps 1b, 2 and 3 of [AI_FIRST.md](AI_FIRST.md): the home page that knows the day, private lists, documents and memory, filters in the address of each page, the chat beside every page, and 17 abilities that wait for a yes and can be undone.
- **Tested:** Both databases, the personal edition without packages, and a real browser. The AI model was a stand-in that writes fixed lines.
- **Open:** No real model has been tried.
- **For the next run:** Step 4, the tools that a company already has.

## 2026-12-29, plan for the home page, on `feature/ai-first-2-abilities`

- **Built:** Nothing but step 1b of [AI_FIRST.md](AI_FIRST.md): the day line, the sentence that fits the moment, an own list with suggestions, and what is private.
- **For the next run:** 1b-i, the own list, then the sentence and the day line. After that step 2a.

## 2026-12-29, Astra names and a clean app, on `feature/ai-first-2-abilities`

- **Built:** The four sections have their Astra names in the menu and can be renamed in Settings. The example shop left the app and is a separate demonstration in `docs/demo`. The plan names each wish of the owner and its task.
- **Tested:** A new workspace is empty, no invented name is in the app, and the demonstration never opens the own workspace. All 184 requests of the modular version were compared: only the two for the example are gone.
- **For the next run:** Step 2a, filters in the address of each tab.

## 2026-12-29, the plan for AI first is new, on `feature/ai-first-2-abilities`

- **Built:** Nothing but the plan in [AI_FIRST.md](AI_FIRST.md). The AI is the way in, the tabs stay, and the AI opens them with the right filter. Pages are built from ready blocks only when no tab fits. The task numbers are new: "Tasks 1 to 7" in the entries below mean the old list, which is step 1 now.
- **For the next run:** Step 2a, filters in the address of each tab.

## 2026-12-29, AI first, part 1b, on `feature/ai-first`

- **Built:** Task 6, the menu in groups. Step 1 is complete.
- **Tested:** Each place in the menu opened in a real browser, with the keyboard, in light and dark, at 390, 900, 1240 and 1440 pixels. This found an older fault: a ticket that was opened after the Tests tab showed a wrong message. It is fixed.
- **Open:** Windows up to 1240 pixels wide have no groups.
- **For the next run:** Step 2, setup and installation. It starts with the "Start here" page and the pipeline template.

## 2026-12-29, AI first, part 1a, on `feature/ai-first`

- **Built:** Tasks 1 to 5 and 7 of [AI_FIRST.md](AI_FIRST.md): the chat as the first page, lookups that only read, and links that cannot be changed into something else.
- **Tested:** Both databases. 30 lookups with their expected items, 27 changed links such as `../../etc/passwd` that never reach the database, each kind of link opened in a real browser, work of another team, a model of another team, sensitive data, a ticket with hidden orders, and 20,000 tickets. The model was a stand-in.
- **Open:** No real model has been tried.
- **For the next run:** Task 6, the menu in groups.

## 2026-12-29, rules and watched repositories, on `feature/modular`

- **Built:** `rules` and `codework` as modules. New places for a module: what happens to a ticket, told inside the same write, and a part of the page of a connection.
- **Tested:** Both databases, the whole suite without any module, and data from the commit before. Simulated code hosts.
- **Open:** Rules do not run for changes made while their module was missing. No real repository was watched yet.
- **For the next run:** The owner tries the app on his own PC. The larger sections, Cops, Deploy, Workbench and Chat, only after that.

## 2026-12-29, three more modules, on `feature/modular`

- **Built:** `improve`, `servicenow` and `evidence` as modules. New places for a module: a check that holds back a release, a button for each release, a tab in Settings, a card on the first page, an approval, a command.
- **Tested:** Both databases, the whole suite without any module, the app without each single module, and data from the commit before. A required check whose module is missing blocks the release. Queued work and approvals of a missing module end with a reason; before, a queued job would have crashed.
- **Open:** API clients that read `outside` or `needs_change` of a release or environment now read `links` and `checks`. Sending `needs_change` still works.
- **For the next run:** Watched repositories and rules. Then Cops, Deploy and Workbench, which share the most.

## 2026-12-29, first modules, on `feature/modular`

- **Built:** `astraforge/modules` with a manifest for each module, their own table steps, menu pages, project tabs, webhooks and a way for the core to tell what happened. `reports` and `sync` moved there.
- **Tested:** Both databases, the whole suite on a copy without any module folder, and the example in the guide. Data from the commit before opens with nothing lost.
- **Open:** Most sections are still in the core. A module is trusted code; there is no sandbox for it.
- **For the next run:** Improvement pipeline, ServiceNow and evidence as modules. Evidence and ServiceNow need a way for a module to add a check to a release.

## 2026-12-29, depth pass after the 56 items

- **Built:** `codework.py` watches repositories. The sync moves parents, sprints, own fields and files from Azure. `measures.py` counts all days at once. Screens for watched repositories, main branches, own fields in the sync, and the schedule of the improvement pipeline. Incidents in ServiceNow. Ideas from a model for the security lab.
- **Tested:** Both databases, stand-ins for every service, and 228 random histories of a sync with outages, in which both sides ended the same. This found three faults with parents, which are fixed. The first year of 500,000 tickets was counted in 39 seconds. Simulated services.
- **Open:** Nothing here was tried with a real account. See `docs/launch/KNOWN_GAPS.md`.
- **For the next run:** Split the parts into modules that can be left out, then write the guide for changing it.

## 2026-12-28, T56 Release candidate

- **Built:** Version 1.0.0rc1, checklist, known gaps, draft release notes and draft post in docs/launch/.
- **Tested:** All checks, data made by the real 0.1 program opens with every record, the built package installs and starts.
- **Open:** Nothing is published. The open boxes in docs/RELEASE_CHECKLIST.md need the owner.
- **For the next run:** Next: split the app into parts that can be left out, then decide about the licence.

## 2026-12-28, T55 First experience

- **Built:** An example workspace that can be removed in one step, first steps by role, README for both editions, a guide by role, new screenshots.
- **Tested:** A script followed the README on a clean copy with a bare Python: first result after 2.4 seconds of computer time, no console error, nothing left after removal. Making the example showed that a finding silenced on its own line was called fixed. That is corrected.
- **Open:** No person who has never seen it has followed the README yet.
- **For the next run:** demo.py holds the example.

## 2026-12-28, T54 AI improvement pipeline

- **Built:** Off by default: sorting, specification, approval, build, tests on another computer, two reviews, spending limit.
- **Tested:** Planted orders never reach the build step, other files are refused, the tested code finds no keys and no network, one person cannot accept twice.
- **Open:** Only tried with a stand-in for a model.
- **For the next run:** Improve.PROTECTED lists files that only people change.

## 2026-12-28, T53 Security lab

- **Built:** An isolated copy with invented data, 11 attacks over HTTP, SARIF output that becomes issues and tickets, and a schedule example.
- **Tested:** Ten planted weaknesses are all found. From inside, a server on the same computer, the internet and names cannot be reached.
- **Open:** The container way was not run here.
- **For the next run:** attacks.py, one function for each attack.

## 2026-12-28, T52 Security review

- **Built:** Threat model, a list of all 253 level 1 and 2 points of ASVS 5.0, 23 new tests for it, weekly checks for vulnerable packages, equal builds with a parts list.
- **Tested:** A test proves that the list is complete and that every named test exists. It found three problems, now fixed: lists and objects in requests broke queries, a packed file was read before its size was checked, and common passwords were accepted.
- **Open:** 10 gaps are listed. A second reviewer and a penetration test are missing. The online check for vulnerable packages could not run here, only on GitHub.
- **For the next run:** Add a line to docs/security/ASVS.md with each new control.

## 2026-12-28, T51 Update groups

- **Built:** Three groups, feature switches, a stop when errors rise, signed releases, deadline for security fixes.
- **Tested:** Eight kinds of a changed package are refused. The first version had its own signature code, against rule 6 of AGENTS.md. It now uses the cryptography package.
- **Open:** Errors are not tied to one feature. There is no automatic installation.
- **For the next run:** updates.FEATURES lists what can be switched.

## 2026-12-28, T50 Exception monitor

- **Built:** Groups of type, place, version, side and role with a count, for 30 days.
- **Tested:** Planted keys and names never appear, also from the browser.
- **Open:** Nothing.
- **For the next run:** App.errors.add

## 2026-12-28, T49 Feedback

- **Built:** Form, votes, states, answers, hiding, and a prepared text for the project.
- **Tested:** HTML stays text, nothing is sent, names are not in the prepared text.
- **Open:** Nothing.
- **For the next run:** Feedback is the input of T54.

## 2026-12-28, T48 Dashboards

- **Built:** Five standard dashboards, own ones, filters, sharing, charts with a table and arrow keys.
- **Tested:** Rights by role, 100 teams in under two seconds, screen checks for all five.
- **Open:** Nothing.
- **For the next run:** A shared dashboard holds only the choice of measures.

## 2026-12-28, T47 Measures

- **Built:** 15 measures with written definitions, daily totals by project and team, sums by division and organization.
- **Tested:** tests/test_measures.py compares every measure by day, week and month with a second calculation from the raw data. Small teams are hidden and left out of larger sums.
- **Open:** Nothing.
- **For the next run:** Add a measure in MEASURES and one query in Measures._day.

## 2026-12-28, T46 VS Code extension

- **Built:** Issues in the code, your tickets, a fix check and device sign-in, in plain JavaScript.
- **Tested:** Its own tests with a stand-in for VS Code, and a package is built in the checks.
- **Open:** Not opened in a real VS Code yet, and not published.
- **For the next run:** It uses only the public API.

## 2026-12-28, T45 More code hosts

- **Built:** GitLab and Azure Repos in Workbench, Cops and Deploy.
- **Tested:** tests/test_hosts.py runs the same tests as for GitHub against both.
- **Open:** Never tried with real accounts.
- **For the next run:** A new host needs the methods of Host in hosts.py.

## 2026-12-28, T44 ServiceNow

- **Built:** Link or create a change request for a release, and wait for its approval.
- **Tested:** The approval is read again right before the start.
- **Open:** Never tried with a real instance. Incidents can be linked and imported, not changed.
- **For the next run:** Outside.problems tells a release what is missing.

## 2026-12-28, T43 Azure Boards two-way

- **Built:** Items, states, comments, state history, and a version check on each write.
- **Tested:** The engine tests with Azure message formats.
- **Open:** Never tried with a real Azure DevOps. Files are not read.
- **For the next run:** HTML is turned into plain text and back.

## 2026-12-28, T42 Jira two-way

- **Built:** Items, states through allowed transitions, comments, files, state history.
- **Tested:** The engine tests with Jira message formats.
- **Open:** Never tried with a real Jira.
- **For the next run:** Uses version 2 of the API, because it takes plain text.

## 2026-12-28, T41 Sync engine

- **Built:** Three-way comparison with what both sides last agreed on, owner for each field, conflicts for a person, signed webhooks.
- **Tested:** tests/test_sync.py: 56 random runs with outages before, during and after writes, repeats and mixed order. Nothing was lost or doubled.
- **Open:** Nothing.
- **For the next run:** A new tracker needs only the methods of Tracker in trackers.py.

## 2026-12-28, T40 Connection sign-in

- **Built:** Authorization code with PKCE for Jira and Slack, GitHub Apps with a prepared form, token refresh, connections that belong to a person or a team.
- **Tested:** 24 requests at once refresh a token once, also between servers. A removed person's connection stops.
- **Open:** Never tried with a real Atlassian, Slack or GitHub app.
- **For the next run:** Connectors.token gives the key, whatever kind it is.

## 2026-12-28, T39 Evidence

- **Built:** Full record of a release, export with a check file and signature, nine control themes in our own words, access reviews.
- **Tested:** The test checks the export with SHA-256 and OpenSSL, without AstraForge.
- **Open:** The list of themes is short, and an auditor has not looked at it.
- **For the next run:** Controls are in controls.json.

## 2026-12-28, T38 Tests and requirements

- **Built:** JUnit import, link by ticket number, list of untested items, reading from TestRail and Azure DevOps.
- **Tested:** A failed or missing test stands in the way of a release. Dangerous XML is refused.
- **Open:** TestRail and Azure DevOps are stand-ins in the tests; at most 200 tests of a run are read.
- **For the next run:** Quality.missing answers for one commit.

## 2026-12-28, T37 Release control

- **Built:** Environments, approvals, freezes, locks, start of a GitHub pipeline, and an emergency path with a review.
- **Tested:** Only the approved commit starts, also when the branch moved in between.
- **Open:** Not tried with a real pipeline.
- **For the next run:** A pipeline reports the end to /api/releases/<id>/finish.

## 2026-12-28, T36 Change review

- **Built:** Queue for infrastructure, pipeline and access changes with policies, reviewers from the catalogue and a decision for one commit.
- **Tested:** A new commit ends an approval, and a plan older than a day cannot be approved.
- **Open:** Plans in the tests were written by hand after the documented formats.
- **For the next run:** Reviews.open_for tells a release what is missing.

## 2026-12-28, T35 Exceptions

- **Built:** Request, decision, end date, reminder a week before, and reopening.
- **Tested:** Nobody approves their own, and an ended exception opens the issue again.
- **Open:** Nothing.
- **For the next run:** not_own in issues.py is the four-eyes check for all decisions.

## 2026-12-28, T34 Fix verification

- **Built:** Comparison by scanner and version, renamed files, partial scans, and a signed result.
- **Tested:** All cases in tests/test_work.py and tests/test_security.py. A new scanner version never makes something fixed by itself.
- **Open:** Nothing.
- **For the next run:** Signer signs with Ed25519 on the server and a keyed hash on a PC.

## 2026-12-28, T33 Findings from other scanners

- **Built:** SARIF, CycloneDX, Trivy, Checkov, Gitleaks and DefectDojo. One issue for a problem, deadlines, owner from the catalogue.
- **Tested:** A second import changes nothing, joined issues show the reason and can be split, and secrets are never kept.
- **Open:** Files were made after the documented formats, not taken from real scanner runs.
- **For the next run:** Issues follow the main branch only.

## 2026-12-28, T32 Home pages

- **Built:** One page that shows only what waits for this person, by their permissions. Each line opens the place where the work is done.
- **Tested:** tests/test_security.py checks the main card of each of the 13 roles, and that a manager sees numbers only.
- **Open:** Nothing.
- **For the next run:** Add a card in home.py when something new can wait for a person.

## 2026-12-28, T31 Planning

- **Built:** Backlog in order, sprints with capacity by person, start and end reports that never change, and tickets that wait for other tickets.
- **Tested:** Another team's ticket shows nothing, only its progress, or its title and date, as that team chose. Circles are refused. An older sprint keeps its tickets.
- **Open:** Nothing.
- **For the next run:** Sprint reports and task_moves are the source for measures in T47.

## 2026-12-28, T30 Rules

- **Built:** Six starts, conditions, five actions, a list of what the rules did. A rule acts under its own name with the rights its owner has at that moment, only for tickets of one team.
- **Tested:** tests/test_planning.py: a loop stops and names the rule, a chain ends after five rules, one ticket gets at most 60 runs an hour, and a rule stops when its owner loses the right.
- **Open:** Nothing.
- **For the next run:** Call rules.happened inside the write that made the change.

## 2026-12-28, T29 Notifications and search

- **Built:** In-app list, one email with everything new, Slack and Teams channel, quiet hours, due reminders, search.
- **Tested:** Rights are checked when a message is written and again when it is sent. The mail server and both channels are stand-ins in the tests.
- **Open:** Not tried with a real mail server, Slack or Teams.
- **For the next run:** Kinds of messages are in notices.KINDS.

## 2026-12-28, T28 Linked work

- **Built:** Short project names and ticket numbers. Pull requests, runs and scans link themselves; pipelines can send a link to /api/links.
- **Tested:** Repeated and late messages keep one link; another team's ticket is never touched.
- **Open:** Test results and releases link when T37 and T38 exist.
- **For the next run:** Call tickets.record with the text that holds the number.

## 2026-12-28, T27 Ticket page

- **Built:** Comments, mentions, watchers, files with type and size checks, history of one ticket.
- **Tested:** tests/test_tickets.py: a mention gives no access; a file is only saved and cannot run.
- **Open:** Files are not scanned for malware. Files live in the database.
- **For the next run:** Notices.tell is the one way to write to a person.

## 2026-12-28, T26 Fields and board design

- **Built:** Own fields, required fields by state, allowed moves, work limits, swimlanes, card fields, saved views.
- **Tested:** Limits hold with ten people at once. Browser checks for mouse, keyboard and accessibility.
- **Open:** Row rules for the two new tables had the wrong number in the first push; corrected in the next one, with a test that every table with an owner has a rule.
- **For the next run:** Row rules use the number of the migration.

## 2026-12-28, T25 Item types and states

- **Built:** Six item types on four levels, parents, own states in four fixed categories, a log of moves for reports.
- **Tested:** tests/test_board.py on both databases: old tickets keep their place, reports stay the same after a state is edited, the previous version can still move tickets.
- **Open:** Nothing.
- **For the next run:** task_moves is the source for reports.

## 2026-12-28, T24 Sizing and support policy

- **Built:** `tools/load.py`, measured sizes in `docs/SERVER.md`, and `docs/SUPPORT.md` with supported versions and updates.
- **Tested:** 100 teams, 2,000 people and 500,000 tickets on a machine with 2 processors: 400 active people with 95% of requests under 0.17 seconds. The test showed that more than 500 connections waited, which is fixed.
- **Open:** Larger sizes are estimates. AI answers and scans were not part of the load.
- **For the next run:** Run the tool again after changes to boards and dashboards.

## 2026-12-28, T22 Blue-green

- **Built:** `bluegreen.sh` for containers and `release.sh` for Azure: start, check, switch, return. `astraforge server activate` decides which release runs jobs. A written rule for table changes.
- **Tested:** On GitHub, containers update from one version to another, back and forward again while a client asks five times a second, and it never sees an error. The tests of the version before pass on the new tables.
- **Open:** The Azure script was not run against Azure.
- **For the next run:** Set `deploy/previous-version` to the last released commit with each release.

## 2026-12-28, T21 Azure install

- **Built:** `deploy/azure`: Bicep for Container Apps, PostgreSQL, Key Vault, storage, private network, Front Door with a firewall, logs and alerts, one settings file each for dev, test and production, administration jobs, and `docs/AZURE.md`.
- **Tested:** GitHub builds all files without a warning, looks for keys, and checks that database, vault and storage have no public address.
- **Open:** Never deployed to a real subscription. The approval of the private link and the domain are manual steps. The owner must try it in a trial subscription.
- **For the next run:** The job `azure-files` runs `deploy/azure/test.sh`.

## 2026-12-28, T23 Monitoring

- **Built:** `monitor.py`: one JSON line for each request, job and error, with a trace that goes on into jobs, a fixed list of allowed fields, and measures at `/metrics` behind a token. A System page with servers, failed jobs, schedules and problems.
- **Tested:** Tests follow a request into its job and plant names, keys and addresses that must not appear in log or measures.
- **Open:** Traces are lines in the log. Spans are not sent to a collector directly.
- **For the next run:** New log fields go into `monitor.ALLOWED` after a look at what they can hold.

## 2026-12-28, T20 AI control

- **Built:** `ai.py` and `Models.talk`, the only way to a model: teams of a shared model, own models on or off, data sensitivity from the application catalogue, monthly limits, and usage without text. Screens for usage and rules, and a notice before code leaves.
- **Tested:** 10 tests on both databases that try every request that reaches a model, plus browser checks in both editions.
- **Open:** What a person types or attaches in Chat is their choice and has no sensitivity check. Words written are estimated when the provider gives no number.
- **For the next run:** New uses of a model call `app.models.ask(model, system, prompt, purpose, sensitivity)`.

## 2026-12-28, T17 SAML broker

- **Built:** `deploy/saml`: Keycloak beside AstraForge, a ready realm, and a guide. The person is matched by employee number.
- **Tested:** GitHub starts a real Keycloak, lets one realm play the company, and signs a person in with SAML. It reaches the person that SCIM created, and someone without a mapped group stays out. The test found that addresses such as ::1 were refused, which also affected local AI models.
- **Open:** Not tried with a company's own SAML provider.
- **For the next run:** The job `saml` in the workflow.

## 2026-12-28, T19 Vault keys

- **Built:** `keyservice.py` for Azure Key Vault and HashiCorp Vault: wrap and unwrap in the vault, managed identity, workload identity, AppRole and Kubernetes sign-in, five minutes of memory, one retry, move from a key file, rotation.
- **Tested:** 14 tests with stand-ins that use real RSA and AES keys: rotation, moved secrets, outage and recovery, ended tokens, move from a file. No real vault was used.
- **Open:** The last problem of the key service is kept for the administrator's page in T23.
- **For the next run:** `envelope.master.problem` holds the time and text of the last failure.

## 2026-12-28, T18 Access for other tools

- **Built:** Personal tokens with an end date, service accounts with OAuth client credentials, device sign-in, `astraforge login` and `astraforge api`, `/api/v1` and an OpenAPI file made from the routes. Screens under Settings and Teams.
- **Tested:** 11 tests on both databases and 10 browser checks. A token has only the rights that its owner has now and that were chosen for it. Only hashes are stored.
- **Open:** Request and answer bodies are not described field by field in the OpenAPI file yet. A token cannot approve changes, make tokens or manage people, on purpose.
- **For the next run:** After adding a route, run `python -m tests.test_tokens`. Use `access.through_token()` where a person must decide.

## 2026-12-28, T16 SailPoint guide

- **Built:** `docs/PROVISIONING.md` for Entra ID, Okta and SailPoint: fields, correlation, entitlement names, access profiles, certification and leavers, with seven requests to try.
- **Tested:** A test reads the requests out of the guide and runs them in order: token, accounts, entitlement, new account, access given, access removed, leaver disabled.
- **Open:** The steps in SailPoint come from its public documentation. Someone with a SailPoint tenant must confirm them.
- **For the next run:** Keep the requests in the guide runnable. The test expects seven.

## 2026-12-28, T15 SCIM

- **Built:** `scim.py`: users, groups, schemas, resource types, filters, paging, PATCH in three styles, versions, tokens and OAuth client credentials. Governance tools see everything, other tools only what they added. More than 10 people and more than a quarter of all within a day pauses the tool. Screen under Company sign-in.
- **Tested:** 17 tests on both databases with the message styles that Entra ID, Okta and SailPoint document. Disabling ends a session at once. Checked over HTTP and in Chrome. No real tenant sent these messages.
- **Open:** Lists are filtered in memory, which is fine for some thousand people. T24 measures it. Bulk requests and sorting are not offered, and the server says so.
- **For the next run:** The pair groups have the id `team.role` or `everywhere.role`.

## 2026-12-28, T14 OIDC

- **Built:** `sso.py`: code flow with PKCE, state tied to one browser, nonce, several providers, key rotation, groups and app roles mapped to roles in teams, sign-out at the provider, and a screen under Teams.
- **Tested:** 16 tests on both databases with a stand-in provider that sends wrong issuers, audiences, nonces, times, algorithms, keys and states. The whole way was also checked in Chrome. No real Entra ID or Okta tenant was used.
- **Open:** Back-channel sign-out is not there yet, so a session at the provider that ends early is noticed after at most 8 hours, or 30 minutes without use. A real tenant is needed to confirm each provider.
- **For the next run:** `Directory.apply(person, provider, values)` gives and takes roles, so SCIM should use it. Provisioned people have `external_id` as `provider:value`, which sign-in matches with the claim in `match_claim`.

## 2026-12-28, T13 Isolation review

- **Built:** `tests/test_isolation.py`: someone of each of the 13 roles tries every request, through the real server gate with a real session, with the records of another team and with records that do not exist. Status, text and the number of database requests must be the same, and the other team's data must not change.
- **Tested:** About 2,200 pairs of requests on both databases. The review found one real gap and it is fixed: a platform administrator of a single team could change people, roles and teams of the whole organization.
- **Open:** The amount of work is compared by counting database requests, because real time differs too much between runs. A review by a second person is still needed before real use.
- **For the next run:** New routes are included by themselves. A new kind of record needs a line in `KIND` and in `body`.

## 2026-12-28, T12 Install on one server

- **Built:** `astraforge server init|check|update`, `backup`, `restore` and `move`, containers with PostgreSQL and Caddy, a Linux script with a locked-down systemd service, a Windows Server script with a startup task, and `docs/SERVER.md`. The running app never gets the database owner.
- **Tested:** Real installations in GitHub's workflow on Ubuntu with containers, Ubuntu with systemd and Windows Server 2025: clean install, update, backup, restore into an empty database, start. Tests found and fixed two problems: a restore with newer PostgreSQL tools, and a damaged backup that was half stored.
- **Open:** Not tried with a public certificate, IIS or a domain-joined server. A stop on Windows ends open requests at once.
- **For the next run:** Settings come from the folder in `--config`. The GitHub jobs `containers`, `linux-server` and `windows-server` must stay green.

## 2026-12-28, T11 Team screens

- **Built:** Screens for teams, members, invitations, people, own roles and the access check. A team switcher sends the chosen team with each request, and the server limits the person to it. Theme and density belong to each person in the server edition. Sections and buttons follow the person's rights.
- **Tested:** New separation test for the switcher on both databases. 71 browser checks of the server edition: an administrator, a developer and a QA engineer, light and dark, 390 pixels, axe.
- **Open:** Keyboard use was checked through axe and native controls, not with a person using a screen reader.
- **For the next run:** New records take the chosen team from the header `AstraForge-Team`. Use `may('…') &&` before a button and `place()` in text about where data is.

## 2026-12-28, T10 Application catalogue

- **Built:** `catalog.py` with applications, repositories, owner, reviewers, environments, importance, sensitivity and links. Scans, projects and pull requests point to an application. A list shows what is missing. Backstage import with an own reader for plain YAML, because no YAML package is allowed.
- **Tested:** 8 new tests on both databases, the separation tests cover applications, 20 new browser checks. Simulated services.
- **Open:** A repository belongs to one application, so several applications in one repository cannot be told apart yet. The owner is text until people can be chosen from the directory.
- **For the next run:** `app.applications.resolve(team, repo)` gives owner and reviewers. Pull requests made in Workbench are in `pull_requests`.

## 2026-12-28, T09 History

- **Built:** `history.py` with 46 named events, before and after values, search, export to CSV and JSON lines, sealing with a keyed hash, a check command and an optional copy outside the database. A history screen in Settings.
- **Tested:** One test runs every route that changes something and expects exactly one event without private text. Changed, removed and cut-off histories are found on both databases, also when protection was switched off first. Browser checks in both editions.
- **Open:** Without the outside copy, removal of the newest events cannot be noticed, and the screen says so. Sending events to a monitoring service comes with the integrations.
- **For the next run:** Call `log(db, 'thing.changed', name, team=…, item=id, **changes(old, new))` inside the same write. New event names go into `history.EVENTS`, new routes into `tests/test_history.py`.

## 2026-12-28, T08 Local sign-in

- **Built:** `accounts.py` with Argon2id passwords, authenticator codes, recovery codes, sessions, limits on attempts, one-time setup, invitations and reset links, plus the sign-in page and an account tab. The app hides sections a person may not use.
- **Tested:** 17 new tests on both databases, 28 browser checks of the server edition in light and dark and at 390 pixels. No real authenticator app was used.
- **Open:** Someone with many network addresses can keep one local account locked for 15 minutes at a time. Company sign-in (T14) is not affected by that. Links for invitations and resets get their screens in T11.
- **For the next run:** Use `may(permission)` in the interface to hide what would be refused. Links are `/#join=…` and `/#reset=…`.

## 2026-12-28, T07 Roles

- **Built:** The 13 roles as data, own roles, roles with an end date, and a list that explains why a person has a permission. Rights are read for each request. The last platform administrator cannot be removed.
- **Tested:** Each of the 13 roles against all 24 permissions, rights removed during a session, giving more rights than one has, both databases.
- **Open:** report.read is defined but unused until T47.
- **For the next run:** `People.actor` returns today's rights or None. T08 calls it from `TeamGate.person`.

## 2026-12-28, T06 Organization structure

- **Built:** Divisions, teams, people, memberships and invitations in `people.py`. Every record belongs to a team or a person. `access.reach` checks the declared permissions of a route again for the team of each record, and PostgreSQL row rules repeat the check.
- **Tested:** Two teams with every right in their own team tried each other's records on every route that takes one, and got the same answer as for a missing record. On PostgreSQL, reads, deletes and inserts without a team filter found nothing. All on both databases.
- **Open:** Names of teams, people and roles have no row rules, because the app needs them to work out rights. T13 looks at this again. No screens until T11.
- **For the next run:** Use `reach`, `only` and `team_for_new`. A new table with a team or person needs a row rule in `postgres.ROW_RULES` under its migration number.

## 2026-12-28, T05 Key encryption

- **Built:** `keys.py` seals each secret with its own AES-256-GCM data key, bound to its place, under a master key from a protected file. Commands create, rotate and prune master keys. The running app notices a changed file. Old unencrypted values are sealed at start.
- **Tested:** 11 tests on both databases: changed, moved and foreign data, rotation beside a running server, a value saved during rotation, file rights, and every GET route checked for a planted key.
- **Open:** Servers on several machines need the same key file until T19 adds vaults.
- **For the next run:** T19 needs a class with `active`, `wrap` and `unwrap` for `Envelope`. `App` refuses to run with a shared database and no protector.

## 2026-12-28, T04 Background worker

- **Built:** `jobs.py` with a jobs table, workers that hold and renew a job, growing waits, a list of dead jobs, retry, and schedules that add one job for each time slot. Scans run there in the server edition.
- **Tested:** 10 tests on both databases: 30 jobs with 6 workers, a dead worker, a late result, a job that always stops its worker, schedules asked twice. Simulated services.
- **Open:** The list of dead jobs has routes but no screen yet. That belongs to T23.
- **For the next run:** Register a handler in `App.jobs.handlers` or with `jobs.every`. Handlers get the payload and the job id, so use the id to avoid storing twice. T07 must give `Jobs` a function that loads a person's current rights.

## 2026-12-28, T03 Server web edition

- **Built:** `web.py` handles every request for both editions, and a gate decides who is asking. `teamserver.py` runs it under waitress with size and time limits, a list of trusted proxies, health pages, and a stop that lets open requests finish.
- **Tested:** The same 9 promises run against both servers, plus proxy, settings, drain and a real start and stop of the process with PostgreSQL. Simulated services.
- **Open:** `TeamGate` lets nobody in until T08 adds sign-in.
- **For the next run:** Put sign-in into `TeamGate.before` and `TeamGate.person`. Keep AI streams short enough for the 25 second stop, or raise DRAIN_SECONDS with the proxy.

## 2026-12-28, T02 PostgreSQL

- **Built:** `postgres.py` runs the same services and SQL on PostgreSQL, with an owner account for tables and a limited app account that cannot change tables or history. Numbered migrations run once, also when several servers start together. Approvals, moves and imports lock their record.
- **Tested:** Every existing test and 14 new ones on SQLite and PostgreSQL 16, including eight requests at the same moment. The GitHub workflow has a PostgreSQL job.
- **Open:** Server backups use pg_dump and get a command in T12.
- **For the next run:** Services get their database from `App`. Use `db.lock` before reading rows that decide a write. SQL must run on both databases: no COLLATE NOCASE, no LIMIT -1, no NOT on a number.

## 2026-12-28, T01 Route permissions

- **Built:** `access.py` with 20 named permissions, a person with rights for each team, and the built-in person for the personal edition. All 58 routes declare their permissions, and `dispatch` checks them for any web server. Approving a change needs the right for that kind of change.
- **Tested:** 96 unit tests on Python 3.13, 165 browser checks in Chrome, own scan clean. All simulated.
- **Open:** routes check whether a person holds a right in any team. The check for the team of one record comes with T06, when records carry a team.
- **For the next run:** call `access.require(permission, team)` in the service that loads the record. Outside a request, use `access.acting_as`. The reviewed route list is in `tests/test_access.py`, so a new route needs a line there.

## 2026-12-28, plan

The branch, the rules and the backlog were created. Version 0.1 is the starting point: 81 tests pass on Windows and Linux. No product code has changed yet.
