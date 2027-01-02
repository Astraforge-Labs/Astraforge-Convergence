# Architecture

## Purpose

AstraForge Convergence proves that a change was requested, tested, secured, approved and released correctly, even when planning, code, security and release live in different tools.

It goes deep in four places: application catalogue, fix verification, change review and evidence. For everything else it offers a simple version and connects to the leading tools.

## Decisions

| Subject | Decision |
| --- | --- |
| Editions | One codebase. `personal`: one person, SQLite, no packages. `server`: many people, PostgreSQL, packages from the `server` extra |
| Choosing the edition | `ASTRAFORGE_DATABASE` holds a PostgreSQL address: server. Not set: personal. Server code is imported only in the server edition |
| Routes | One table of route functions for both editions. A route declares its permission. A route without one is an error at start |
| Web server | Personal: a small local server. Server: a WSGI adapter for the same routes under waitress, behind a TLS proxy |
| Database access | `Database` stays the only way to data. Plain SQL that runs on both. Differences live in one dialect class. Migrations are numbered and only go forward |
| Database changes | Must work with the running version and the one before it. Remove a column one release after its last use |
| Structure | organization, division, team, project. Projects, models, connections, scans and approvals carry `team_id`. Their parts, such as tasks and findings, follow their parent. Conversations, drafts, approvals and jobs belong to one person |
| Access | The app checks a named permission for the person and the team. PostgreSQL row rules check it again. The app's database account does not own the tables and cannot skip the rules. The rules know the team and the area, such as security or delivery (`AREAS` in `rowrules.py`) |
| Confidential items | `closed` on a ticket, project or issue, and a list of people in `named`. The row rules keep it, so that no query can forget it. Code that has to count everything, such as the check before a release, uses `db.everything` and answers without titles. The rule of a large table never asks another large table: one that did made the history 25 times slower |
| Divisions | A role in a division counts in each of its teams. `People.actor` resolves it, so no other code knows about divisions |
| Connections | They belong to a team, or to one person with `personal`. What works for the team while people are away refuses a personal one (`Connectors.shared`) |
| Outside access to a record | Return "not found", never "forbidden", so that names do not leak |
| Personal edition access | One built-in person with every permission, using the same code path |
| Roles | Sets of named permissions. The 24 built-in roles are data, and an organization can copy and change them. Nobody can give a right that they do not hold, except organization administrators |
| Own work | The author of a change cannot approve it, whatever roles they hold |
| Sign-in | OIDC with code flow and PKCE. SAML through Keycloak. Local accounts with Argon2id and a time-based code, for setup and emergencies |
| Sessions | Random token, only its SHA-256 stored. 8 hours, 30 minutes idle, new token after sign-in and after a change of rights |
| Linking a person | A fixed company identifier (`external_id`). Never the email address alone |
| Provisioning | SCIM 2.0. Each team and role pair is a group. Disabling ends sessions and tokens. Accounts are never fully deleted while history needs them |
| Keys | One AES-256-GCM data key for each secret, wrapped by a master key from a file, Azure Key Vault or HashiCorp Vault |
| Files | `files.py` knows whose a file is, `store.py` where its content lies, and `papers.py` reads it in a process of its own that imports nothing from the app. The content is asked for only after the row of the file was found with the rights of the person. `press.py` and `sheets.py` make files |
| Background work | A jobs table, claimed with `FOR UPDATE SKIP LOCKED`. Every job can run twice without harm. Only the active version runs jobs |
| History | Add-only events with person, time, team, action, before and after, linked by hash. Copied to outside storage when set |
| AI | A person sees only models that their team may use. Record model, person, team, size and purpose, and never the text unless the organization turns that on |
| ChatGPT plan sign-in | Personal edition only |
| Findings | Imported results are the main source. Built-in rules fill gaps |
| Changes through the AI | The model names an ability and what it should do. `abilities/plans.py` turns that into exact requests, `abilities/rules.py` decides whether they wait for a confirmation, and each one runs through the same route and permission check as a click |
| Time | Stored in UTC, shown in the person's time zone |
| Interface | Plain JavaScript modules, `h()`, theme variables and content security policy |

## Allowed packages, server edition only

| Package | For |
| --- | --- |
| waitress | Web server |
| psycopg (with binary and pool extras) | PostgreSQL |
| cryptography | Encryption and certificates |
| PyJWT | Reading and checking tokens |
| argon2-cffi | Local passwords |

Versions are pinned with hashes in `requirements-server.txt`. For tests only: PyYAML, Playwright, and axe-core kept outside the package.

## Built-in roles

Member, Executive, Manager, Product owner, Scrum master, Developer, QA engineer, DevOps engineer, Tech lead, App development lead, Security champion, AppSec lead, Cloud security reviewer, Auditor, Legal and investigations, Compliance, Intern, Support agent, Team owner without code, Partner from outside, Access administrator, IAM administrator, Integration owner, Platform administrator.

The table in `tests/test_people.py` lists what each may do. A right is added only when two roles differ in it, or when an attack needs it. `WITH` in `access.py` says which right needs another one.

A privileged permission (deciding, releasing alone, anything for the whole organization) is given with a second administrator, see `second.py`.

- New projects are private to their team. Managers see tickets of their teams. Executives see totals only, and not of teams with fewer than four people.
- Auditors and compliance read. An auditor's access has an end date.
- A platform administrator has no right to the work of the teams. Whoever gives it to them needs a second administrator.

## Fixed state categories

Proposed, In progress, Resolved, Completed. Every state belongs to one. Each move stores the category at that moment.
