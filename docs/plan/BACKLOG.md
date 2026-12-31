# Backlog

Built from top to bottom by a scheduled task, under the rules in [AGENTS.md](../../AGENTS.md). Owners may reorder, edit or remove items at any time.

## 0.2 Teams

- [x] **T01 Route permissions.** Every route declares a named permission, and an `Actor` (person, team rights) reaches every service. The personal edition uses a built-in person. *Accept:* the app refuses to start with an undeclared route; current behaviour is unchanged; a test lists all routes and their permission.
- [x] **T02 PostgreSQL.** One dialect class, numbered migrations for both databases, connection pool, two database accounts (owner for migrations, limited for the app). *Accept:* all existing tests run on both; an upgrade from a 0.1 file keeps every record; two starts at once migrate once. *Needs T01.*
- [x] **T03 Server web edition.** WSGI adapter, waitress, size and time limits, secure headers, proxy settings with a trusted proxy list, health pages. *Accept:* the same route tests pass through both servers; streaming works; false proxy headers are ignored; clean stop finishes open requests. *Needs T02.*
- [x] **T04 Background worker.** Jobs table, retry with growing delay, dead jobs list, scheduled jobs. Move scans to it in the server edition. *Accept:* a killed worker's job continues elsewhere; two workers never run one job together; every handler is safe to repeat. *Needs T03.*
- [x] **T05 Key encryption.** Data key per secret, master key from file, rotation command, move from old storage. *Accept:* a database copy alone reveals no key; rotation works while the app runs; changed data is refused; no route returns a key. *Needs T02.*
- [x] **T06 Organization structure.** Divisions, teams, membership, people, invitations. All records carry their team. *Accept:* two teams share nothing by default, for every record type; row rules block a query that forgets the team. *Needs T02.*
- [x] **T07 Roles.** The 13 roles as data, custom roles, permission check, "why does this person have access". *Accept:* a table test of every role against every permission; rights removed during a session stop at the next request. *Needs T06.*
- [x] **T08 Local sign-in.** First setup with a one-time code, Argon2id, time-based second factor, recovery codes, sessions, sign-out everywhere, limits on attempts. *Accept:* no hint whether an account exists; session changes at sign-in; a code works once. *Needs T07.*
- [x] **T09 History.** Named events with before and after, hash link, search, export, copy to outside storage. *Accept:* every change in the product creates one event; no key or message text in it; a removed or changed event is found by the check command. *Needs T08.*
- [x] **T10 Application catalogue.** Applications with owner team, repositories, environments, data sensitivity, importance and links. Import from a Backstage `catalog-info.yaml`. Scans, projects and pull requests point to an application. *Accept:* a repository resolves to its owner and reviewers; missing owners are listed. *Needs T07.*
- [x] **T11 Team screens.** Organization, teams, people, roles and access explanation, team switcher. *Accept:* each role sees only what it may use; keyboard and small screen work. *Needs T10.*
- [x] **T12 Install on one server.** Containers and a plain Windows Server path, TLS proxy example, setup command, backup and restore commands, move from the personal edition. *Accept:* a clean install, a backup and a restore into an empty database work in a script. *Needs T11.*
- [x] **T13 Isolation review.** An automatic test signs in as each role in two teams and tries every route with the other team's identifiers. *Accept:* no leak through data, count, error text, search or timing of "not found". *Needs T12.*

## 0.3 Identity

- [x] **T14 OIDC.** Code flow with PKCE, several providers, key rotation, group and app role mapping, sign-out. *Accept:* wrong issuer, audience, nonce, state, algorithm and expiry are refused; an unmapped person gets nothing. *Needs T13.*
- [x] **T15 SCIM.** Users, groups, schemas, resource types, filters, paging, partial updates, versions, client credentials and bearer tokens. *Accept:* recorded message styles of Entra ID, Okta and SailPoint pass; disabling ends access; a run that would remove too many people pauses. *Needs T14.*
- [x] **T16 SailPoint guide.** Setup for the SCIM 2.0 source, entitlement names, certification, removal. *Accept:* the guide's requests run against the app in a test. *Needs T15.*
- [x] **T17 SAML broker.** Optional Keycloak with a ready realm, identifier mapping and setup guide. *Accept:* a SAML sign-in against a local test identity provider reaches the right person, also when SCIM created that person. *Needs T15.*
- [x] **T18 Access for other tools.** App clients with scopes, device sign-in for the command line, personal tokens with an end date, versioned API with an OpenAPI file. *Accept:* a token never exceeds its owner's rights; only hashes are stored; the API file matches the routes. *Needs T14.*
- [x] **T19 Vault keys.** Master key in Azure Key Vault and HashiCorp Vault, managed identity, short cache, alert. *Accept:* rotation, outage and recovery work with stand-ins. *Needs T05.*
- [x] **T20 AI control.** Allowed models for each team, data sensitivity rules, spending limits, usage record, keys owned by the organization, clear notice before code leaves. *Accept:* a blocked model cannot be reached by any route; a limit stops the next request. *Needs T10.*

## 0.4 Operations

- [L] **T21 Azure install.** Bicep for Container Apps, PostgreSQL, Key Vault, storage, network and monitoring, with one settings file each for dev, test and production. *Accept:* it builds without warnings; no key in files; public access is off except the front door. *Needs T19.*
- [x] **T22 Blue-green.** Scripts to start, check, switch and return. Version rule for the database. *Accept:* the previous version passes its tests on the new database; only the active version runs jobs. *Needs T21.*
- [x] **T23 Monitoring.** Structured logs without personal data, OpenTelemetry-compatible measures, health of syncs and jobs, administrator page. *Accept:* a request can be followed through the worker; no key or content in logs. *Needs T04.*
- [x] **T24 Sizing and support policy.** Load test with 100 teams, 2,000 people and 500,000 tickets, prerequisites page, supported versions, upgrade guide. *Accept:* measured numbers, with the machine named. *Needs T22.*

## 0.5 Boards

- [x] **T25 Item types and states.** Epic, feature, story, task, bug, finding, parent items, custom states in fixed categories, allowed moves. *Accept:* old projects move without loss; reports do not change when a state is edited. *Needs T13.*
- [x] **T26 Fields and board design.** Custom fields, required fields by state, columns, swimlanes, work limits, card fields, saved views. *Accept:* drag and drop and keyboard respect rules and limits. *Needs T25.*
- [x] **T27 Ticket page.** Comments, mentions, watchers, history, attachments with size, type and access checks. *Accept:* a mention gives nobody access; a file cannot run in the page. *Needs T25.*
- [x] **T28 Linked work.** Branches, pull requests, pipeline runs, test results, scans, reports and deployments, linked by ticket number. *Accept:* repeated messages create one link; links to hidden work show nothing. *Needs T27.*
- [x] **T29 Notifications and search.** In-app, email, Slack and Teams messages, personal settings, time zones. Search across permitted work. *Accept:* messages contain no hidden content; search respects access. *Needs T27.*
- [x] **T30 Rules.** Trigger, conditions, actions, run history, own service account, chain limit. *Accept:* a loop stops and names the rule; a rule cannot do what its owner cannot. *Needs T28.*
- [x] **T31 Planning.** Backlog order, sprints with history, capacity by person, dependencies between teams, start and end reports. *Accept:* a dependency shows only what the other team allows. *Needs T26.*

## 0.6 Roles at work

- [x] **T32 Home pages.** One for each role, showing work that waits for that person. *Accept:* each role reaches its main task in two steps. *Needs T31.*
- [x] **T33 Findings from other scanners.** SARIF plus CycloneDX, Trivy, Checkov, Gitleaks and DefectDojo, one record for repeated results, deadlines by severity and importance, owner from the catalogue. *Accept:* a second import changes nothing; joined findings show the reason and can be split. *Needs T10.*
- [x] **T34 Fix verification.** Comparison by tool and version, across branches and releases, with a signed result. *Accept:* the full case list in `tests/test_work.py`, plus renamed files, changed tool versions and partial scans. *Needs T33.*
- [x] **T35 Exceptions.** Request, review, approval, end date, reminder, reopening. *Accept:* nobody approves their own; an ended exception reopens the finding. *Needs T33.*
- [x] **T36 Change review.** Queue for infrastructure, pipeline and access changes, with policies on Terraform plan and Bicep what-if output, reviewer from the catalogue, decision tied to the commit. *Accept:* a new commit ends an approval; an old plan is marked as old. *Needs T35.*
- [x] **T37 Release control.** Environments, approvals, freeze periods, locks, emergency path with a review afterwards. *Accept:* only an approved commit can be released; the emergency path is always visible. *Needs T36.*
- [x] **T38 Tests and requirements.** Import JUnit results, link them to items, show untested items, connect TestRail and Azure Test Plans for reading. *Accept:* a failed or missing test is shown before release. *Needs T28.*
- [x] **T39 Evidence.** The full record of a change, export with check file, control list with own wording, auditor view with an end date, access reviews. *Accept:* the export can be checked without AstraForge; no copyrighted standard text is included. *Needs T37.*

## 0.7 Integrations

- [L] **T40 Connection sign-in.** Authorization code with PKCE for Jira and Slack, guided GitHub App setup, token refresh, team-owned connections. *Accept:* a removed person's connection stops; tokens refresh once under load. *Needs T18.*
- [x] **T41 Sync engine.** Field owner, value and person mapping, loop control, retry, conflict list, polling with optional signed webhooks. *Accept:* outages, repeats, reordered messages and double edits lose nothing. *Needs T40.*
- [L] **T42 Jira two-way.** Items, states, comments by choice, attachments within limits, import with history. *Accept:* the sync engine tests with Jira message formats. *Needs T41.*
- [L] **T43 Azure Boards two-way.** Same as Jira. *Needs T41.*
- [L] **T44 ServiceNow changes and incidents.** Create, read and link, approval state for releases. *Needs T41.*
- [L] **T45 More code hosts.** Azure Repos and GitLab in Workbench, Cops and Deploy. *Accept:* the same tests as GitHub. *Needs T40.*
- [x] **T46 VS Code extension.** Findings, tasks and fix check beside the code, with device sign-in. *Accept:* it builds, its tests pass, and it is not published. *Needs T18.*

## 0.8 Dashboards

- [x] **T47 Measures.** Written definitions, daily totals from history, by project, team, division and organization. *Accept:* totals equal the source for invented data; small teams are hidden. *Needs T31.*
- [x] **T48 Dashboards.** Five standard views and own dashboards with filters and sharing. *Accept:* a viewer never sees a number beyond their rights; charts have a table and work without colour; 100 teams load in under two seconds on the test machine. *Needs T47.*

## 0.9 Feedback and updates

- [x] **T49 Feedback.** In-app form, votes, status, administrator review, optional sending to the project after a preview. *Accept:* text is shown as text everywhere; nothing leaves by default. *Needs T29.*
- [x] **T50 Exception monitor.** Type, place, version, role and count, grouped, with a time limit on storage. *Accept:* planted keys and names never appear. *Needs T23.*
- [x] **T51 Update groups.** Early, standard and stable, feature switches by team, signed releases checked before install, deadline for security fixes. *Accept:* a changed package is refused; a rise in exceptions stops the rollout. *Needs T22.*

## 1.0 Ready to share

- [x] **T52 Security review.** Threat model, automatic tests for the OWASP ASVS level 2 points that apply, dependency and secret scan, signed build with a parts list. *Accept:* a list of each point with its proof or its gap. *Needs T51.*
- [x] **T53 Security lab.** Optional package: isolated copy with invented data, blocked outside network, scheduled attack tests, findings as tickets. *Accept:* the lab cannot reach an outside address. *Needs T52.*
- [x] **T54 AI improvement pipeline.** Optional package, off by default: sorting of feedback, specification for a person to approve, build in isolation, two human reviews, spending limit. *Accept:* planted instructions in feedback never reach code or keys; no step can approve or release. *Needs T53.*
- [x] **T55 First experience.** Demo data, guided first steps, full documentation, screenshots, README for both editions. *Accept:* a new person reaches a first result in ten minutes by following the README. *Needs T52.*
- [x] **T56 Release candidate.** Every check, upgrade from 0.1, full release checklist, list of `[L]` items and known gaps, draft release notes and draft launch post in `docs/launch/`. *Accept:* nothing is published. *Needs T55.*

## 1.0.1 What a day in a company showed

An invented company with 18 roles was played through on the server edition, with a clock that went on for a year. These points came out of it. Most are small.

- [x] **T79 Requests to another team.** Everyone can open a ticket for a team that wants it, such as IT support, and follows only the own request. *Accept:* the person sees no other ticket of that team; a form for each kind of request; the limit for each person holds. *Needs a merged pilot.*
- [x] **T80 From an idea to the work.** Administrators hear of a new idea. One press makes a ticket, a goal or an item for the improvement pipeline from it, and the state follows. *Accept:* the author and everyone who voted hear of each answer; the text of an idea can order nothing. *Needs a merged pilot.*
- [x] **T81 Open security issues beside a release.** Whoever approves sees the open critical and high issues of that repository. An environment can refuse a release with a new critical one at once, and not only after its deadline. *Accept:* a test with an issue that was found one minute before; nothing confidential shows its title. *Needs a merged pilot.*
- [x] **T82 The AI for everyone who leads or checks.** Executive, compliance, auditor and administrators may use a model that is allowed for the whole company. *Accept:* the AI tells an executive totals only; every look stays inside the rights. *Needs a merged pilot.*
- [x] **T83 Duties with a date.** Access reviews, a tried restore, replacing keys, ending roles and ending tokens have a rhythm, an owner and a reminder. *Accept:* the person and the manager hear of a role 14 days before it ends; a missed duty stands on Home and in evidence. *Needs a merged pilot.*
- [x] **T84 More ready roles.** Intern, support agent, owner of a team without code, and partner from outside. *Accept:* each has only the pages that it needs; the table test covers them.
- [x] **T85 Joiners and leavers.** A list of steps for a new and for a leaving person, by role, with an owner for each step. It starts by hand or when the directory adds or ends someone. *Accept:* nothing gives a right by itself. *Needs T79 and T84.*
- [x] **T86 One page for an audit.** The time, the sample, open questions and what was handed over, with a menu for auditors that shows only what they need. *Accept:* the export holds the questions and answers too. *Needs T83.*
- [x] **T87 A summary for leaders.** Once a week or month on Home and by mail: delivery, risk, releases, what needs a decision. *Accept:* only totals, and small teams stay hidden. *Needs T82.*

## 1.1 Protection of data in a company

- [x] **T57 Legal hold.** Someone with a right of its own puts a person, a team or a project on hold, with a reason and a second person. *Accept:* no retention rule, no bin, no person and no leaving colleague can delete what is on hold; the end of the hold needs two people again; the history shows both. *Needs a merged pilot.*
- [x] **T58 Investigation and export.** Two people open a case with a reason, people, a time and words. It reads chats and files only inside these limits and exports them with a check file. *Accept:* no role can read a private chat without a case; each reading is in the history; the case ends by itself; a company can choose that the person is told. *Needs T57.*
- [x] **T59 Check for sensitive data.** Finds passwords, keys, card numbers, national numbers and own patterns in messages, files, answers of the AI and shared documents. Warn, hide or block, by model, team and sensitivity. Works on the own server, without a request to anyone. *Accept:* planted values never reach a model that may not see them; the history names the kind, never the value; a wrong hit can be reported. *Needs a merged pilot.*
- [L] **T60 Microsoft Purview.** A module for companies that sign in with Entra ID. It asks Purview whether a message may go to the AI, and reports the message and the answer, so that audit, retention and investigation of Purview cover them. *Accept:* the company chooses what happens when Purview does not answer; off by default; tested with recorded messages, then live. *Needs T59 and a test tenant.*
- [x] **T61 Feed for security tools.** The history goes to a SIEM by syslog over TLS or HTTPS, such as Microsoft Sentinel or Splunk. *Accept:* nothing is lost when the tool is away for a day; no text of a chat, no key. *Needs a merged pilot.*
- [x] **T62 Finer retention.** Rules by team and sensitivity, also for tickets and shared documents, with a preview of what would go. *Accept:* a hold wins over every rule; the longer of two rules wins; the preview equals the result. *Needs T57.*
- [x] **T63 Team folders.** Files, documents and chats that a team shares, with reading and changing as two rights. *Accept:* someone who leaves the team loses access at the next request; the isolation tests cover it. *Needs a merged pilot.*
- [x] **T64 Sealed files.** The content of files is encrypted with the master key before it goes to a folder, S3 or Azure Blob. *Accept:* the bucket alone shows nothing; keys can be replaced while people work; only the listed library is used. *Needs a merged pilot.*
- [x] **T65 Open points of the security review.** End one sign-in from a list, sign out from every page, a local list of leaked passwords, and a warning when the database is reached without TLS. *Accept:* the points in ASVS.md change from Gap to Tested.

## 1.2 Live, and what needs you

- [x] **T66 Live updates.** Boards, notices and pages change without a new load. *Accept:* rights are checked for each message that is sent; 500 open pages on the test server; works behind the TLS proxy; pages still work when it is off. *Needs a merged pilot.*
- [L] **T67 Mail that needs you.** A module with a page and a card on Home. Each person connects the own mailbox, Microsoft 365 first and then Gmail, only for reading and with the smallest right that works. It shows what waits for an answer, has a date, or names a ticket, a release or a customer. *Accept:* nobody else sees it, administrators neither; a mail is not stored, only its number and what the person decided; the first sorting works without AI; the AI reads a mail only with a model that may see it; orders hidden in a mail change nothing. *Needs T59, T66 and a test account.*
- [L] **T68 From mail to work.** Make a ticket, a to-do or a meeting from a mail, and write a draft of the answer. *Accept:* each change waits for a yes; AstraForge never sends a mail as the person without the yes. *Needs T67.*
- [L] **T69 Teams and Slack that need you.** Mentions and direct messages stand in the same list, with a link to the place. *Accept:* the same rules as for mail. *Needs T67.*

## 1.3 Astra Talk, an optional module

- [x] **T70 Messages between people.** One to one and in groups, with files, mentions and quiet hours. Off until a company turns it on. A team or a person can stay out. *Accept:* AstraForge works fully without it; no administrator opens a message in the app; text is shown as text; the isolation tests cover it. Called private, never end-to-end encrypted. *Needs T66.*
- [x] **T71 Talk beside the work.** A conversation on a ticket, a release or an incident. *Accept:* it has the rights of that item, also when the item becomes confidential. *Needs T70.*
- [x] **T72 The AI in a conversation.** It writes a summary or prepares tickets, only when a member asks. *Accept:* everyone in the conversation sees that it reads; words of others change nothing without a yes. *Needs T70.*
- [x] **T73 Rules for messages.** Retention, legal hold, investigation and the check for sensitive data cover them too. *Accept:* the tests of T57 to T62 pass with messages. *Needs T57, T58, T59, T62 and T70.*
- [?] **T74 End-to-end encryption.** Not an own one. A connection to Element (Matrix) for companies that need it. The owner decides after the first use of Talk.

## Later

- [x] **T75 Roles for one project, and guests.** Also a setting for each team whether a manager sees single tickets. *Needs a merged pilot.*
- [x] **T76 Faster search.** Under half a second with 60,000 chat messages on PostgreSQL. It took about 1.5 seconds under load. Now it takes between 10 and 50 thousandths of a second without other load, with 120,000 messages in the database and 60,000 of them from one person, when PostgreSQL offers `pg_trgm`.
- [x] **T77 Local tests.** Run the tests of a project in an isolated folder and show the results.
- [x] **T78 A second yes for connections that can write.** The AppSec lead agrees. Until then a new connection starts as read-only.

## Owner tasks

The scheduled task cannot do these. Items that depend on them stay marked `[L]`.

- [ ] Personal or trial accounts for live tests: Entra ID, Okta, SailPoint, Azure, Jira, Azure DevOps, ServiceNow. Never an employer's or client's.
- [ ] A second person for security review
- [ ] An outside pentest before calling it 1.0
- [ ] Employment contract, name and licence check, with a lawyer where needed
- [ ] Reading and merging `feature/convergence-pilot-v2` into `main`, after the checklist on a PC
- [ ] A Microsoft 365 test tenant with Purview and a mailbox, and a Google test account, for T60 and T67
- [ ] A decision about the order of 1.0.1, 1.1, 1.2 and 1.3
- [ ] The first signed release of AstraForge, with a key that is kept offline. Without it no company can load an update from inside the app

## Phoenix: words into work

The owner-directed follow-up is tracked in [Phoenix plan](phoenix/README.md), including 42 build items, 89 planned tests and the 302-action coverage inventory. The historical T01–T87 entries above remain unchanged.
