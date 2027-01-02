# AstraForge Convergence 1.0.0rc1

A release candidate for evaluation and feedback. Do not use it for production or confidential data yet.

Version 0.1 was for one person on one Windows PC. This version also runs on a server for teams.

## Highlights

- **AI chat that does the work.** Describe what you need. It plans, creates, moves, closes, imports and assigns, with an Undo beside each change. It asks for confirmation before anything that reaches other people or systems, or cannot be undone.
- **Teams.** 24 predefined roles, guests, single sign-on, SCIM provisioning and team isolation.
- **Planning.** Your own states, fields, sprints and rules, project import from Excel and CSV, and two-way sync with Jira and Azure Boards.
- **Security.** One record per issue across scanners, remediation deadlines, time-limited exceptions, and verification that a fix worked.
- **Releases.** Infrastructure change review, approvals bound to one exact commit, freezes and signed evidence.
- **Governance.** Separation of duties, access reviews, legal hold, investigations with two people, data loss checks and an audit log export.
- **Collaboration.** Direct messages, team files, service requests, recurring duties and audits.
- **Operations.** Installation with containers, on Linux, on Windows Server and in Azure, zero-downtime updates, backup and restore.
- **A visual assistant.** A small robot on the home page and beside the chat shows what the AI is doing. It can be hidden.

The [changelog](../../CHANGELOG.md) lists every change.

## Fixed since 0.1

- A finding that was suppressed with a comment on the same line was reported as fixed.
- Behind a proxy, an internal network address could be entered in numeric form.

## Upgrade from 0.1

Create a backup with `python -m astraforge backup FILE`. Then replace the program folder and start the application. Your data is migrated at the first start, and 0.1 cannot open it afterwards.

## How it was tested

| Test | Scope | Result |
| --- | --- | --- |
| Automated tests | More than 1,300 tests on SQLite, and the server tests on PostgreSQL. External services are simulated | Pass |
| Installation tests | Containers, Linux and Windows Server: install, update, back up and restore on GitHub | Pass |
| End-to-end simulation, 2 January 2027 | Twelve weeks of a simulated organization with 23 people, through the real pages of the server edition in Docker on Windows | 155 of 157 scenarios completed |
| AI in that simulation | 13 questions to a live OpenAI model | Answered. The other model answers in the automated tests are simulated |

Of the two scenarios that did not complete, one needs an optional part that was switched off. In the other, the question to the AI was ambiguous. GitLab was simulated.

## Known limitations

- No independent security review and no penetration test.
- Almost no connection was tested with a live account.
- The files of this release are not signed.

Start with a test project, and read [the full list](KNOWN_GAPS.md).
