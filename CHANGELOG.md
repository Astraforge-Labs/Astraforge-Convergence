# Changelog

## 1.0.0rc1, not released

- Every request now runs as a person with named permissions. The personal edition has one built-in person, so nothing changes there yet.
- The server edition can store data in PostgreSQL. Set `ASTRAFORGE_DATABASE` to turn it on.
- The server edition has its own web server, health pages and a clean stop.
- The server edition runs scans in the background. A job continues on another worker if one stops, and failed jobs are listed.
- The server edition encrypts every saved key with AES-256-GCM and a master key file kept outside the database. `astraforge keys create`, `rotate` and `prune` manage it.
- ChatGPT plan sign-in is offered only in the personal edition.
- Divisions, teams, people, 13 built-in roles, own roles, roles with an end date, and invitations.
- Every record belongs to a team or a person. The app checks this, and PostgreSQL row rules check it again.
- Sign-in for the server edition with a password and an authenticator code, recovery codes, one-time setup, invitations and reset links. The app shows only the sections a person may use.
- The history names every change, with the person and the values before and after. It can be searched and exported. Events are sealed with a keyed hash, and `astraforge history check` finds changed or removed ones. `ASTRAFORGE_HISTORY_COPY` names a folder for a copy outside the database.
- Applications: a catalogue with owner, reviewers, repositories, environments, importance and data sensitivity. Scans, projects and pull requests lead to their application, and gaps are listed. Backstage `catalog-info.yaml` files can be imported.
- Team screens: divisions, teams, members, invitations, people, roles and a check that explains why someone has a right. A switcher limits the view to one team, and new work goes to that team. Buttons appear only for people who may use them.
- Installation on one server with containers, Linux and systemd, or Windows Server, with commands for setup, checks, updates, backup and restore. `astraforge move` copies the work of a personal edition into a team. See `docs/SERVER.md`.
- Rights over the whole organization no longer come from an administrator role in a single team.
- Company sign-in with OpenID Connect for Entra ID, Okta, Ping, Keycloak and others. Groups or app roles give roles in teams, and people without a match get no access.
- Provisioning with SCIM 2.0. Entra ID and Okta can add and disable people and push groups. A governance tool such as SailPoint sees every account, and one group for each role in each team. A tool that takes access from unusually many people is paused.
- A guide for Entra ID, Okta and SailPoint in `docs/PROVISIONING.md`.
- SAML through Keycloak, with a ready realm in `deploy/saml`.
- Tokens for scripts, service accounts, and sign-in from the command line with `astraforge login`. The API has a versioned address, `/api/v1`, and a description in `docs/openapi.json`.
- Fixed: a local AI model at `localhost` could be refused when the PC used IPv6.
- The master key can stay in Azure Key Vault or HashiCorp Vault, with a managed identity where there is one.
- Rules for AI: models for the whole organization or for named teams, the most sensitive data each may see, monthly limits by tokens or cost, and a record of size and cost without the text. Workbench says where a file goes before it leaves.
- Updates without a pause: two versions side by side, a check, a switch and a way back. Only the active version runs background jobs.
- Monitoring: JSON log lines that follow a request into its jobs, measures for Prometheus and OpenTelemetry, and a System page for administrators.
- Azure files for Container Apps, PostgreSQL, Key Vault and Front Door, with settings for dev, test and production. See `docs/AZURE.md`.
- Measured sizes, a load test tool and a support policy. More than 500 open connections no longer wait.
- Unexpected errors are printed with their kind and place only, because a message can contain private text.
- Boards have item types with parents, own states, work limits, allowed moves, own fields, swimlanes and saved views.
- Each ticket has a page with comments, mentions, watchers, files, linked work and history.
- Projects have a short name. A ticket number such as PAY-12 in a branch, commit or pull request links runs, scans and releases to that ticket.
- Notifications in the app, by email and to a Slack or Microsoft Teams channel, with personal choices and quiet hours.
- The search box also looks through tickets, comments, applications and findings that you may open.
- Rules do small steps when something happens to a ticket. They act with the rights of their owner, and a loop stops by itself.
- The plan has a backlog in order, sprints with capacity by person, and a report for each closed sprint. A sprint from an older version is kept as a running sprint with all its tickets.
- A ticket can wait for a ticket of another team. The other team decides what is shown.
- A home page with what waits for you, by what you may do.
- Imports results from SARIF, CycloneDX, Trivy, Checkov, Gitleaks and DefectDojo. The same problem stays one issue with a deadline and an owner, and problems that several scanners found are joined with the reason.
- An issue counts as fixed only when a complete scan with the same version of the scanner no longer finds it. The result of a comparison can be kept with a signature.
- Exceptions for issues, with a reason, a decision by someone else and an end date.
- Reviews for infrastructure, pipeline and access changes. Policies look at Terraform plans and Bicep what-if results. A decision counts for one commit.
- Releases with environments, approvals, locks, freezes and an emergency path that needs a review.
- Test results from JUnit files, TestRail and Azure DevOps, and which tickets they cover.
- Evidence for each release that can be checked without AstraForge, and access reviews.
- Two-way sync with Jira and Azure Boards, with a list of conflicts that a person decides.
- Sign-in to Jira and Slack, and GitHub Apps, instead of keys.
- Workbench, Cops and Deploy also work with GitLab and Azure Repos.
- Releases can wait for a change request in ServiceNow.
- An extension for Visual Studio Code in `editors/vscode`.
- Reports with a written definition for each number. Teams with fewer than four members are hidden.
- Feedback inside the app. Nothing is sent to the project by itself.
- A list of unexpected errors without any text or names.
- An example workspace and first steps on the home page.
- Fixed: a finding that was silenced with a comment on the same line was called fixed.
- Fixed: behind a proxy, an inner address could be entered as a number.
- A threat model, and a review of 253 points of OWASP ASVS 5.0 with the proof or the gap for each.
- An optional security lab that attacks an isolated copy of the server.
- An optional pipeline from feedback to a change that two people review.
- Release folders with a parts list. Two builds from the same source are equal.
- Features for some teams first, and signed releases that are checked before installation.
- Watch a repository on GitHub, GitLab or Azure Repos: branches, pull requests with their state, commits and runs find their ticket by themselves, every five minutes or at once with a webhook.
- The sync with Jira and Azure Boards also moves parents, the sprint of an item, and own fields. Azure Boards brings files.
- Fixed: a ticket that was synced before its parent stayed without it.
- Reports count all days in one pass. The first year of 500,000 tickets took 39 seconds on the test machine, before that about 4 to 9 seconds for each day.
- The main branch of each repository can be chosen on the Issues page.
- Tabs of features that are turned off are hidden.
- An emergency or a failed release can open an incident in ServiceNow.
- The improvement pipeline can sort, draft and collect ideas for the security lab on a schedule. The lab tries these ideas.
- On a wide window the menu has groups that open and close: Plan, Build, Secure, Release, Insights and Set up. It can shrink to icons.
- Fixed: opening a ticket after the Tests tab said that test results do not exist.
- The chat is the first page now, with what waits for you under it. It can look up tickets, epics, security issues, changes, releases, tests, applications and the history, and answers with links to the exact items. It sees only what you may see, sends a team's work only to models that this team may use, and cannot change anything. Links are built by AstraForge, never by the model, and are checked again when they are opened.
- Modules: reports, evidence, ticket rules, watched repositories, ServiceNow, the sync with Jira and Azure Boards, and the improvement pipeline are folders that you can delete, switch off with `ASTRAFORGE_WITHOUT`, or replace. Your own module can add a page, a tab, a part of a connection's page, a reaction to a change of a ticket, requests, tables, regular work, webhooks, commands, and a check that holds back releases. An environment that requires a check from a missing module lets no release through. See `docs/MODULES.md`.

## 0.1.0

First version of AstraForge Convergence: Chat, Astra Orchestrator, Astra Workbench, Astra Cops, Astra Deploy, 45 connections and 11 ways to add an AI model.
