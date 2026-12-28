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
- [ ] **T08 Local sign-in.** First setup with a one-time code, Argon2id, time-based second factor, recovery codes, sessions, sign-out everywhere, limits on attempts. *Accept:* no hint whether an account exists; session changes at sign-in; a code works once. *Needs T07.*
- [ ] **T09 History.** Named events with before and after, hash link, search, export, copy to outside storage. *Accept:* every change in the product creates one event; no key or message text in it; a removed or changed event is found by the check command. *Needs T08.*
- [ ] **T10 Application catalogue.** Applications with owner team, repositories, environments, data sensitivity, importance and links. Import from a Backstage `catalog-info.yaml`. Scans, projects and pull requests point to an application. *Accept:* a repository resolves to its owner and reviewers; missing owners are listed. *Needs T07.*
- [ ] **T11 Team screens.** Organization, teams, people, roles and access explanation, team switcher. *Accept:* each role sees only what it may use; keyboard and small screen work. *Needs T10.*
- [ ] **T12 Install on one server.** Containers and a plain Windows Server path, TLS proxy example, setup command, backup and restore commands, move from the personal edition. *Accept:* a clean install, a backup and a restore into an empty database work in a script. *Needs T11.*
- [ ] **T13 Isolation review.** An automatic test signs in as each role in two teams and tries every route with the other team's identifiers. *Accept:* no leak through data, count, error text, search or timing of "not found". *Needs T12.*

## 0.3 Identity

- [ ] **T14 OIDC.** Code flow with PKCE, several providers, key rotation, group and app role mapping, sign-out. *Accept:* wrong issuer, audience, nonce, state, algorithm and expiry are refused; an unmapped person gets nothing. *Needs T13.*
- [ ] **T15 SCIM.** Users, groups, schemas, resource types, filters, paging, partial updates, versions, client credentials and bearer tokens. *Accept:* recorded message styles of Entra ID, Okta and SailPoint pass; disabling ends access; a run that would remove too many people pauses. *Needs T14.*
- [ ] **T16 SailPoint guide.** Setup for the SCIM 2.0 source, entitlement names, certification, removal. *Accept:* the guide's requests run against the app in a test. *Needs T15.*
- [ ] **T17 SAML broker.** Optional Keycloak with a ready realm, identifier mapping and setup guide. *Accept:* a SAML sign-in against a local test identity provider reaches the right person, also when SCIM created that person. *Needs T15.*
- [ ] **T18 Access for other tools.** App clients with scopes, device sign-in for the command line, personal tokens with an end date, versioned API with an OpenAPI file. *Accept:* a token never exceeds its owner's rights; only hashes are stored; the API file matches the routes. *Needs T14.*
- [ ] **T19 Vault keys.** Master key in Azure Key Vault and HashiCorp Vault, managed identity, short cache, alert. *Accept:* rotation, outage and recovery work with stand-ins. *Needs T05.*
- [ ] **T20 AI control.** Allowed models for each team, data sensitivity rules, spending limits, usage record, keys owned by the organization, clear notice before code leaves. *Accept:* a blocked model cannot be reached by any route; a limit stops the next request. *Needs T10.*

## 0.4 Operations

- [ ] **T21 Azure install.** Bicep for Container Apps, PostgreSQL, Key Vault, storage, network and monitoring, with one settings file each for dev, test and production. *Accept:* it builds without warnings; no key in files; public access is off except the front door. *Needs T19.*
- [ ] **T22 Blue-green.** Scripts to start, check, switch and return. Version rule for the database. *Accept:* the previous version passes its tests on the new database; only the active version runs jobs. *Needs T21.*
- [ ] **T23 Monitoring.** Structured logs without personal data, OpenTelemetry-compatible measures, health of syncs and jobs, administrator page. *Accept:* a request can be followed through the worker; no key or content in logs. *Needs T04.*
- [ ] **T24 Sizing and support policy.** Load test with 100 teams, 2,000 people and 500,000 tickets, prerequisites page, supported versions, upgrade guide. *Accept:* measured numbers, with the machine named. *Needs T22.*

## 0.5 Boards

- [ ] **T25 Item types and states.** Epic, feature, story, task, bug, finding, parent items, custom states in fixed categories, allowed moves. *Accept:* old projects move without loss; reports do not change when a state is edited. *Needs T13.*
- [ ] **T26 Fields and board design.** Custom fields, required fields by state, columns, swimlanes, work limits, card fields, saved views. *Accept:* drag and drop and keyboard respect rules and limits. *Needs T25.*
- [ ] **T27 Ticket page.** Comments, mentions, watchers, history, attachments with size, type and access checks. *Accept:* a mention gives nobody access; a file cannot run in the page. *Needs T25.*
- [ ] **T28 Linked work.** Branches, pull requests, pipeline runs, test results, scans, reports and deployments, linked by ticket number. *Accept:* repeated messages create one link; links to hidden work show nothing. *Needs T27.*
- [ ] **T29 Notifications and search.** In-app, email, Slack and Teams messages, personal settings, time zones. Search across permitted work. *Accept:* messages contain no hidden content; search respects access. *Needs T27.*
- [ ] **T30 Rules.** Trigger, conditions, actions, run history, own service account, chain limit. *Accept:* a loop stops and names the rule; a rule cannot do what its owner cannot. *Needs T28.*
- [ ] **T31 Planning.** Backlog order, sprints with history, capacity by person, dependencies between teams, start and end reports. *Accept:* a dependency shows only what the other team allows. *Needs T26.*

## 0.6 Roles at work

- [ ] **T32 Home pages.** One for each role, showing work that waits for that person. *Accept:* each role reaches its main task in two steps. *Needs T31.*
- [ ] **T33 Findings from other scanners.** SARIF plus CycloneDX, Trivy, Checkov, Gitleaks and DefectDojo, one record for repeated results, deadlines by severity and importance, owner from the catalogue. *Accept:* a second import changes nothing; joined findings show the reason and can be split. *Needs T10.*
- [ ] **T34 Fix verification.** Comparison by tool and version, across branches and releases, with a signed result. *Accept:* the full case list in `tests/test_work.py`, plus renamed files, changed tool versions and partial scans. *Needs T33.*
- [ ] **T35 Exceptions.** Request, review, approval, end date, reminder, reopening. *Accept:* nobody approves their own; an ended exception reopens the finding. *Needs T33.*
- [ ] **T36 Change review.** Queue for infrastructure, pipeline and access changes, with policies on Terraform plan and Bicep what-if output, reviewer from the catalogue, decision tied to the commit. *Accept:* a new commit ends an approval; an old plan is marked as old. *Needs T35.*
- [ ] **T37 Release control.** Environments, approvals, freeze periods, locks, emergency path with a review afterwards. *Accept:* only an approved commit can be released; the emergency path is always visible. *Needs T36.*
- [ ] **T38 Tests and requirements.** Import JUnit results, link them to items, show untested items, connect TestRail and Azure Test Plans for reading. *Accept:* a failed or missing test is shown before release. *Needs T28.*
- [ ] **T39 Evidence.** The full record of a change, export with check file, control list with own wording, auditor view with an end date, access reviews. *Accept:* the export can be checked without AstraForge; no copyrighted standard text is included. *Needs T37.*

## 0.7 Integrations

- [ ] **T40 Connection sign-in.** Authorization code with PKCE for Jira and Slack, guided GitHub App setup, token refresh, team-owned connections. *Accept:* a removed person's connection stops; tokens refresh once under load. *Needs T18.*
- [ ] **T41 Sync engine.** Field owner, value and person mapping, loop control, retry, conflict list, polling with optional signed webhooks. *Accept:* outages, repeats, reordered messages and double edits lose nothing. *Needs T40.*
- [ ] **T42 Jira two-way.** Items, states, comments by choice, attachments within limits, import with history. *Accept:* the sync engine tests with Jira message formats. *Needs T41.*
- [ ] **T43 Azure Boards two-way.** Same as Jira. *Needs T41.*
- [ ] **T44 ServiceNow changes and incidents.** Create, read and link, approval state for releases. *Needs T41.*
- [ ] **T45 More code hosts.** Azure Repos and GitLab in Workbench, Cops and Deploy. *Accept:* the same tests as GitHub. *Needs T40.*
- [ ] **T46 VS Code extension.** Findings, tasks and fix check beside the code, with device sign-in. *Accept:* it builds, its tests pass, and it is not published. *Needs T18.*

## 0.8 Dashboards

- [ ] **T47 Measures.** Written definitions, daily totals from history, by project, team, division and organization. *Accept:* totals equal the source for invented data; small teams are hidden. *Needs T31.*
- [ ] **T48 Dashboards.** Five standard views and own dashboards with filters and sharing. *Accept:* a viewer never sees a number beyond their rights; charts have a table and work without colour; 100 teams load in under two seconds on the test machine. *Needs T47.*

## 0.9 Feedback and updates

- [ ] **T49 Feedback.** In-app form, votes, status, administrator review, optional sending to the project after a preview. *Accept:* text is shown as text everywhere; nothing leaves by default. *Needs T29.*
- [ ] **T50 Exception monitor.** Type, place, version, role and count, grouped, with a time limit on storage. *Accept:* planted keys and names never appear. *Needs T23.*
- [ ] **T51 Update groups.** Early, standard and stable, feature switches by team, signed releases checked before install, deadline for security fixes. *Accept:* a changed package is refused; a rise in exceptions stops the rollout. *Needs T22.*

## 1.0 Ready to share

- [ ] **T52 Security review.** Threat model, automatic tests for the OWASP ASVS level 2 points that apply, dependency and secret scan, signed build with a parts list. *Accept:* a list of each point with its proof or its gap. *Needs T51.*
- [ ] **T53 Security lab.** Optional package: isolated copy with invented data, blocked outside network, scheduled attack tests, findings as tickets. *Accept:* the lab cannot reach an outside address. *Needs T52.*
- [ ] **T54 AI improvement pipeline.** Optional package, off by default: sorting of feedback, specification for a person to approve, build in isolation, two human reviews, spending limit. *Accept:* planted instructions in feedback never reach code or keys; no step can approve or release. *Needs T53.*
- [ ] **T55 First experience.** Demo data, guided first steps, full documentation, screenshots, README for both editions. *Accept:* a new person reaches a first result in ten minutes by following the README. *Needs T52.*
- [ ] **T56 Release candidate.** Every check, upgrade from 0.1, full release checklist, list of `[L]` items and known gaps, draft release notes and draft launch post in `docs/launch/`. *Accept:* nothing is published. *Needs T55.*

## Owner tasks

The scheduled task cannot do these. Items that depend on them stay marked `[L]`.

- [ ] Personal or trial accounts for live tests: Entra ID, Okta, SailPoint, Azure, Jira, Azure DevOps, ServiceNow. Never an employer's or client's.
- [ ] A second person for security review
- [ ] An outside pentest before calling it 1.0
- [ ] Employment contract, name and licence check, with a lawyer where needed
- [ ] Reading and merging `feature/team-edition` into `main`
