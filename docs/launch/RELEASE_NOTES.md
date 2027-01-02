# AstraForge Convergence 1.0.0rc1

A release candidate, to try and to comment on. It is not meant for production yet.

Version 0.1 was for one person on one Windows PC. This one also runs on a server for teams.

## New

- **The chat does the work:** say what you need, and it plans, makes, moves, closes, imports and hands out, with an Undo. It asks before what reaches others or cannot be taken back.
- **Teams:** 24 roles, guests, company sign-in, provisioning, and work that other teams cannot see.
- **Planning:** your own states, fields, sprints and rules, and two-way sync with Jira and Azure Boards.
- **Security:** one entry for each issue from many scanners, deadlines, exceptions with an end, and proof that a fix worked.
- **Releases:** reviewed infrastructure plans, approvals for exactly one commit, freezes, and signed evidence.
- **Reports:** totals with a written definition, without numbers about single people.
- **Running it:** installation for containers, Linux, Windows Server and Azure, updates without a pause, backup and restore.
- **First steps:** an example to look around in, without a key or an account.

- **Protection of data:** legal hold, investigations by two people, a check for passwords and card numbers, and a feed for security tools.
- **Together:** messages between colleagues, team files, mail that needs you, requests to other teams, duties and audits.

## Fixed since 0.1

- A finding that was silenced with a comment on the same line was called fixed.
- Behind a proxy, an inner address could be entered as a number.

## Update from 0.1

Make a backup with `python -m astraforge backup FILE`. Then replace the program folder and start it. Your data is updated at the first start, and 0.1 cannot open it afterwards.

## Before you rely on it

- The automated tests run against stand-ins, on SQLite and PostgreSQL.
- On 2 January 2027 a script played twelve weeks of an invented company with 23 people through the real pages of the server edition, in Docker on a Windows PC. 155 of 157 scenes worked. One needs a part that was switched off, and in one the question to the AI had two meanings.
- In that play, a real model from OpenAI answered the questions in the chat. GitLab was a stand-in.
- Nobody from outside has tested the security, and almost no connection was tried with a real account. The files of this release are not signed.

Start with a test project, and read [the known gaps](KNOWN_GAPS.md).
