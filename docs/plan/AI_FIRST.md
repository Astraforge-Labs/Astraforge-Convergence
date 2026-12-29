# AI first

AstraForge changes from an app with many tabs into an AI workspace. You say what you need. The AI finds it across tickets, code, security, releases and reports, answers with links to the exact items, and does the work after you confirm. The tabs stay as the place to look, check and prove what happened. Setup gets easier, and patching and a calendar are added.

Marks: `[ ]` to do, `[x]` done and tested here, `[L]` built with stand-ins and still needs a real account or model.

## Rules for every task

1. **Links.** A link is a kind and the id of a record that AstraForge looked up. The app builds the address. A model never writes one, and an address that it writes stays plain text. The right to see the item is checked again each time a link is opened. A wrong link, a removed item and one that belongs to someone else get the same answer.
2. **Confirmation.** A yes counts for exactly the changes that were shown: the items, the old and new values, and the version of each item. Before it runs, every item is read again. One that changed in the meantime is not touched, and is shown as a conflict. A yes works once, for one person, for a short time.
3. **Undo.** Each action says before the confirmation whether it can be undone, see the table below.
4. **Patching.** AstraForge does not promise a "safe" version. It shows a recommended compatible version, the advisories behind it with their source and date, and what is still uncertain.
5. **Rights.** The AI never sees or does more than the person who asks, and a team's work goes only to models that this team may use.
6. **Review.** Each part is a separate change that can be reviewed alone, with its test results and known gaps. Step 3 is split into several.

| Action | Undo |
| --- | --- |
| Create, change, move, assign or link a ticket in AstraForge | Yes, unless someone changed the item since. That item is shown and left alone |
| A comment in AstraForge | Yes, it is removed. People who were told have already read the message |
| A comment or change in Jira, GitHub or another service | Not promised. AstraForge can send a correction |
| A calendar invitation | No. It can be cancelled, and the guests get a second mail |
| A merged pull request | No. AstraForge can prepare a pull request that takes it back |
| A started pipeline or release | No. It can be stopped or replaced by another release |

## Step 1: AI home page

- [x] 1. The chat is the home page
- [L] 2. The AI reads tickets, epics, findings, releases, tests and the history. *Reports follow with task 24.*
- [x] 3. Links to the exact item
- [x] 4. Answers as tables and lists
- [x] 5. What needs you today, before you type
- [x] 6. A menu in groups that opens, closes and shrinks to icons
- [x] 7. The tabs, the first page and the search work without a model

*Tests:* every kind of link opens the right item. The AI never shows what this person cannot see. An invented link stays text. Fixed questions for developers, security people and managers. Small screens and dark mode.

## Step 2: Setup and installation

- [ ] 8. Guided first setup: model, connections, team, first project
- [ ] 9. Separate, documented kits for Linux, Windows, containers and Azure, with one "Start here" page
- [ ] 10. A deployment pipeline for people who copy the repository, with marked placeholders
- [ ] 11. One command that starts the server edition with example people
- [ ] 12. A Users entry in Settings

*Tests:* install, update and remove on clean Linux and Windows machines. The pipeline stops with a clear message when a value is missing. No secret in files or logs.

## Step 3: Doing the work

- [ ] 13. Create, change, assign, move and comment by asking
- [ ] 14. Work on many items, such as closing every ticket of an epic
- [ ] 15. The full plan and one confirmation, under rule 2
- [ ] 16. Run in the background and tell the person, with a link
- [ ] 17. Undo, under rule 3
- [ ] 18. A record of who asked, what the AI did and what changed

*Parts for review:* 3a plan and confirmation, 3b single changes, 3c many items in the background, 3d undo.
*Tests:* nothing changes before the yes. An item that changes between the plan and the yes. A yes that is used twice, too late or by someone else. A large epic, blocked tickets and a stop halfway. Undo leaves alone what others changed. A hidden instruction in a ticket or file starts nothing.

## Step 4: Chat inside the tabs

- [ ] 19. A side chat on every page
- [ ] 20. It knows which item is open
- [ ] 21. The same conversation goes on from page to page

*Tests:* "assign this" means the open item only. Going back keeps the place.

## Step 5: Help for each role

- [ ] 22. Developers: questions about the code, and a plan and code for new features
- [ ] 23. Security: what is fixed, what is overdue, and whether an app was updated
- [ ] 24. Managers: throughput, velocity, cycle time and burndown of each team
- [ ] 25. A forecast against the deadline
- [ ] 26. Dashboards made by asking
- [ ] 27. Written status reports

*Tests:* numbers equal examples that were counted by hand. Reopened tickets, holidays and teams without points. The forecast says when there is too little data.

## Step 6: Patching

- [ ] 28. A page for libraries, operating systems and databases
- [ ] 29. More kinds of library lists, and a recommended compatible version under rule 4
- [ ] 30. Alerts from the list of CISA of vulnerabilities that are being used in attacks
- [ ] 31. A pull request with the update
- [ ] 32. A job on Linux and Windows machines that reports missing updates
- [ ] 33. The version of a database and the steps to update it

*Tests:* known samples are found. A recommendation names its sources and says what is unknown. The job on a machine can only report. A false or repeated report is refused.

## Step 7: Calendar

- [ ] 34. A page with sprints, releases and deadlines
- [ ] 35. Outlook
- [ ] 36. Google Calendar
- [ ] 37. Plan a meeting by asking, with a confirmation before anything is sent
- [ ] 38. Reminders before a meeting

*Tests:* time zones, repeated and cancelled meetings, no second invitation, and private meetings stay private.

## Step 8: Final check

- [ ] 39. README, guides and pictures
- [ ] 40. Try to make the AI give away data or act without a yes
- [ ] 41. Everything again: both databases, without each module, and an update from the version before

## Review notes

### Part 1a: ask and links (tasks 1 to 5 and 7)

- **Built:** `places.py` holds the only table of what a link can open. `ask.py` holds what a model may look up, with fixed queries. `chat.py` runs at most four rounds of looking for one answer. The first page is the chat, with what waits for the person under it.
- **How it looks things up:** the model writes one line with the name of a look and its filters. This works with every model and needs no special support by a provider.
- **Results:** see [PROGRESS.md](PROGRESS.md).
- **Known gaps:** No real model has answered yet, so nobody knows how often one picks the wrong look. Small local models will do this worse. A number leads to the right item, but the sentence around it is still written by the model and can be wrong. A test run has no page of its own and gets no link. Someone who may read the history sees its lines in answers without links. The AI reads no code and no reports yet.

### Part 1b: menu in groups (task 6)

- **Built:** Home, six groups that open and close (the one in use is open; Plan, Build, Secure, Release, Insights, Set up) and Settings. The menu shrinks to icons. It remembers both. A person sees only the places that they may use, and an empty group is not shown. A module can choose its group.
- **Known gaps:** On windows up to 1240 pixels wide the menu is one row of places as before, without groups. The pages keep their names, such as Astra Cops under Secure.
