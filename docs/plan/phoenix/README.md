# Phoenix: words into work

Baseline: squash-merged main, 71b930efee1128f88b31a82952f89292a358d99b. Work only on feature/phoenix; main is not a development branch. This is an owner-directed build, not the old scheduled team-edition backlog.

The attached inventories are a planning snapshot from the prior handover, not independently certified results. All 89 tests are initially not run. Coverage classifications and historical source locations must be reconciled with the actual routes before they are marked implemented.

## Acceptance gates

**Priority override (owner, 31 December 2026): objective loop and chat UX before additional feature coverage.** Work through P01–P04 below before resuming broad feature expansion:
- P01: correct attachment/follow-up routing and robust import dates.
- P02: durable objective progress and bounded no-progress continuation; explicit known/unknown provider reset, secure setup guidance, restart and approval.
- P03: precise objective decomposition and verification (each requested item, not just areas), full durable resumable execution/background jobs and retry, secure-setup completion and all human answer flows.
- P04: native provider tool-call adapters (OpenAI, ChatGPT plan, Anthropic, Gemini) through the same typed action gate with text fallback; live provider/browser/PostgreSQL validation.


1. B01, B02, B08: permission-filtered tool instructions, bounded lookup rounds, clear failure reporting. No model output alone is evidence of a successful action.
2. B03–B11: typed durable plans with dependency validation, immutable preview tied to approval, reauthorization per step, idempotency, restart recovery, honest progress, safe retry/compensation. Skip dependent work when a prerequisite fails; don't skip unrelated work. Never promise Undo for irreversible external actions.
3. B12–B19: extract structured rows deterministically, preserve source row identity, match people only when unambiguous, validate dates and dependencies, show duplicates/change preview. Harden the isolated parser. Established file-processing libraries are candidates; dependency approval, license/pin/security review and package-free fallback must precede adoption.
4. B20–B26: forms scoped to a typed integration, submitted directly to credential storage and never to the model. Use established OAuth where available. Test secrets in logs, stored chat, errors, model payload, and artifacts. For arbitrary endpoints validate destination and redirect boundaries, block unsafe internal destinations by default and enforce connector policy. Never auto-approve.
5. B27–B31: reconcile 302-action inventory, don't expose raw HTTP or unrestricted endpoints. For each capability track input schema, permission, risk, confirmation, result, undo, and tests. CI rejects uncovered new state-changing routes unless an explicit classification is justified.
6. B32–B35: goals, deployment plans and scheduled monitoring, including restart, notification, actual completion evidence and human approval gates.
7. B36–B39: onboarding, modes, accessible and responsive UI without hiding security decisions.
8. B40–B42: cross-cutting attack/authorization tests for every increment, not an afterthought.

## Release gate

Preserve the original release checklist. Run SQLite and PostgreSQL, package-free startup, security scan, required browser/role checks, and regression for each touched area. Treat mocked models and real models as different evidence. The complete checklist import (T005) needs a staged test without goals and a final one after B32, with a real small local model and strong model. Do not claim completeness until all mandatory tests pass and remaining live integration limitations are disclosed. Keep main unchanged until reviewed.

## Source inventories

- [Build list](build.csv): 42 items, dependencies, acceptance criteria.
- [Tests](tests.csv): 89 planned tests and their evidence fields.
- [Coverage](coverage.csv): 302 classified state-changing actions.

No model or credentials are required for simulated tests; live acceptance needs user-authorized test accounts and configured models, not production secrets.

## Increment 1 (31 December 2026)

- Permission-filtered creation hints for small-model prompts; bounded separate instruction lookup budget; explicit no-change fallback when a write request ends in lookup failure. These are initial B01/B02/B08 slices, not proof of real-model reliability.
- Restricted `plan.batch` compiles multiple existing creation actions to one persistent plan and one required human confirmation. The plan can create a project with planned sprints, nested tickets assigned to newly created sprints, personal tasks and calendar events. It uses existing services, permissions, approval and undo machinery. No arbitrary HTTP, external writes, approval decisions or credentials. Cross-team batches are refused. Undo guards a project against remaining foreign or modified tickets/sprints.
- No new runtime packages, routes or schema migrations. General stage orchestration, retry, document parsing, full coverage, secure forms and real-model acceptance remain open.
- Baseline checkout before changes: 1,135 discovered, 932 passed, 195 skipped, 7 failed and 1 errored. All 8 failures/errors were in local-test/improvement/sandbox tests; the sandbox encountered PermissionError when enumerating network interfaces in this environment. No tests were disabled. Re-run in CI and a supported local environment.

## Increment 2 (31 December 2026)

- Initial B12/B14/B15/B16: deterministic checklist import from the already-isolated XLSX text reader or CSV. Visible table rows with recognized title headers become tickets, completed rows are excluded, source row references and expectations are preserved, and a unique exact readable-team assignee can be matched. Unresolved owners are left unassigned; explicit dates are preserved.
- An optional start/end and sprint length schedule undated rows across business days and associate them to planned sprints. Optional personal reminders and a review to-do appear in the same required confirmation and depend on project creation. A file cannot trigger direct writes. Sensitive matches are removed under existing policy before review; team sharing policy also applies.
- Using the actual 88-row owner-provided checklist (not checked into the repo), isolated personal-edition tests with simulated 8,192 and 32,000 context models both created 1 project + 88 tickets + 2 sprints + 6 calendar reminders + 1 to-do = 98 successful changes, zero failed, after one Yes. Exact file was supplied locally to the test; no production data changed. The automatic 88-row synthetic regression tests the same execution path.
- T005 remains open: real models, goals, duplicate reconciliation, richer import formats and scheduling constraints are not yet verified. Existing XLSX extraction normalizes cell whitespace and pipes, and is not a lossless spreadsheet import. No new runtime dependency was introduced.

## Increment 3 (31 December 2026)

- B17: a private, persistent extracted-content fingerprint scoped to importing person and team prevents identical checklist reuploads (even renamed or using a new project code). Migration 39 adds the provenance table, linked to its project; one transaction inserts the project and unique provenance, rolling back a duplicate. Undo/deleting the project removes the provenance. This does not yet compare modified rows against an existing import.
- B20/B21/B24/B25: typed SHOW setup cards for supported connections and model providers, requiring human click and existing management rights. Only a manifest/provider ID is accepted; extra fields and unknown services are refused, and the card never auto-opens. The browser invokes existing forms and direct authorized API endpoints; normal Settings/Connections records are reused. No key enters the model instruction. OAuth may navigate to the provider, and a successful connection is shown locally, not automatically sent as a new model turn. The existing vault uses DPAPI on Windows, AES-GCM for the server edition, and file permissions rather than encryption in non-Windows personal mode. Real service, full browser and end-to-end secret tests remain open.
- B28: an automated inventory gate checks all 302 mutation-route classifications and rights, including rejection of a synthetic new unclassified action. It does not certify that all classified actions work. Optional modules may be physically removed.
- Previous commit CI: 12/12 jobs succeeded. Local focused regression: 128 discovered, 120 passed, 8 PostgreSQL-only skipped, no failures; offline scanner 0 findings in 302 files. SQLite and model/service stand-ins; PostgreSQL must run in CI for migration 39. Browser launch was attempted but the executor's Chromium binary is missing. Browser verification is not claimed.

## Increment 4 (31 December 2026)

- B11/B23: local model context warning and explicit opt-in to 16,384 tokens (only if the model and memory support this); detected removed passwords/keys/tokens offer a human-operated secure connection picker. Existing secret-detection policy is not a guarantee against undetected credentials. Browser verification remains open.
- B27/B34: confirmed, typed application registration and creation of protected deployment environments, using existing catalogue/release services and team permissions. New environments require passing tests and 1–5 human approvals, strict checks and no emergency bypass; no pipeline binding, running a release or automatic policy removal. Duplicate environment creation is rechecked at the write.
- B32/B35: a read-only project completion goal can be configured through the existing goals interface and included in a confirmed checklist import. It polls actual ticket states and refuses to count disappeared or invisible work as complete; newly added tickets also count while the monitor runs. The monitor must be stopped manually if undoing the import; a full goal/plan undo is not claimed.
- The actual owner-provided 88-row workbook was executed in an isolated SQLite database through the plan API: one approval, 99 successful changes (1 project, 88 tickets, 2 sprints, 6 calendar events, 1 personal to-do, 1 goal), zero failed. The actual workbook is not in the repository. This is a deterministic plan-level test, not real-model or browser verification, so T005 is still open.

- Focused regression: 249 discovered, 219 passed, 30 skipped (environment-specific); no failures. JavaScript syntax and offline scanner passed (0 findings in 302 files). Full GitHub CI is still required.

## Increment 5 — objective-loop priority (31 December 2026)

- P01: small-model prompt hints now use attached Excel/CSV metadata from this message or earlier conversation messages, plus nearby explicit work requests for delegation follow-ups. The three exact owner messages are tested at 8,192 context with stand-in replies, not a real-model completion run. Import normalizes ISO, unambiguous slash dates and unstyled Excel 1900 serial dates; ambiguous slash dates choose day/month/year and show the other interpretation in the ticket preview; invalid date remains unset (or receives a scheduled date when scheduling was explicitly requested) with a warning. Styled Excel 1904 dates use existing extraction; unstyled serials assume 1900 system.
- P02: migration 40 adds private objectives with associated plans; persisted plan step states establish recorded operation counts. Server-side intent categories guide bounded follow-up (6 work rounds for small models, up to 25 for strong objective requests, separate bounded help, cumulative estimated token budget). Two consecutive no-progress replies stop. A model with no verified change cannot claim completion. The chat card reports recorded areas and counts, not semantic completeness of the entire request. Existing Yes and Stop controls remain; after an approval finishes in an open chat, the remaining objective can continue under current permissions. Explicit continuation and suitable answers reuse the saved objective and all new changes require existing human confirmation; exact prepared request replays are refused at plan creation. This is not complete cross-restart automatic execution or semantic deduplication of differently worded requests. Plan evidence follows the existing 30-day plan retention policy; expired/missing evidence does not count as done.
- Provider 429/ChatGPT usage_limit preserves work and shows reset only when valid provider fields or Retry-After supply one; otherwise shows an unknown reset. Local UI shows a reset timestamp/remaining minutes, Continue, and model picker. No automatic provider switch or limit bypass. Missing uniquely named known service lookup offers the existing human-operated secure connection card; no secrets in model arguments.
- P03/P04 pending: per-item semantic verification, generalized objective decomposition, all answer/connection completion paths, reliable server-side automatic continuation across browser close/restart, safe failed-step retry, native provider tool calls, real-model and browser acceptance. Structured deployment plans remain unimplemented and the objective card explicitly reports this.

- Focused integration regression: 201 discovered, 193 passed, 8 environment-specific skips. Subsequent focused chat regression 31/31 passed. Actual 88-row workbook through isolated plan API and SQLite: 99 operations, zero failures, ledger tracks 6 areas. Offline scanner 0 findings (303 files); JavaScript syntax passed. Browser launch unavailable in this executor (Chromium missing previously). Full CI and live provider tests remain mandatory.


## Review corrections — c1d8bd1

- The previous-version baseline now references the rewritten commit with the identical Git tree. Existing mandatory approval policy for application and environment creation remains unchanged; the policy inventory now explicitly includes both shared-state operations.
- Objective requirements save explicit quantities and names before execution; a model can declare structured requirements before a plan exists. For known creation routes a returned identity must resolve to a current database record; duplicate identities and unrelated names do not satisfy the requested count. Explicit quantities and names cannot be lowered or replaced by the model. General free-text semantic requirements and non-creation effects remain limited to recorded plan evidence.
- Two no-progress continuation attempts are allowed after a reply without actions; actual progress resets the counter. Broader work-intent fallback and model-declared objectives cover ordinary wording and attached plans.
- Native tool request/stream/result adapters for OpenAI, ChatGPT plan, Anthropic and Gemini all use the existing typed LOOK/SHOW/DO interpreter, not a separate write path. Unsupported native tool schemas fall back before execution; an incomplete or invalid native call is not executed. No provider can approve, elevate privileges or enter credentials. Simulated-provider tests are not real-model acceptance.
- Full CI, the owner's real models, browser flows and unrestricted semantic decomposition remain distinct release gates.


## Review corrections — 04d2246

- An objective now distinguishes create, change, move and delete. The application checks current database values for changes and moves, and confirms deletion by record absence and the associated bin entry for reversible deletions. A successful plan status alone does not establish the effect.
- Explicit human quantities (including zero, common number words through ninety-nine, modifiers and e.g. `three of ten tickets`) are reserved under the objective row lock in the same transaction that saves a plan. Prepared, waiting, failed, stopped or undone work consumes the reservation; a new explicit human instruction is required for additional changes. Approval rechecks the limit, including plans prepared by earlier versions. Old objectives infer the action from saved human wording without a schema migration. This intentionally favors refusing an uncertain replacement over accidentally modifying another record.
- Explicit named mutation targets and common board-state destinations are checked before preparation. Model declarations cannot expand a counted mutation into another area/action. The existing permission, version checks, mandatory confirmation and undo rules are unchanged. After approval, browser continuation requires an open, actionable requirement; completed and uncertain objectives do not automatically continue.
- The owner's required simulations cover deleting exactly two of six to-dos, moving three of ten tickets, assignment, close, rejected excess batches, waiting reservations, wrong destination and a later reverted state. General free-text semantics, arbitrary undocumented actions, real-provider/browser tests are not certified by these simulations.

## Owner real-test corrections — 5b489ee

- A delegated split of newly created tickets between In progress and To do uses the actual project states (Backlog on the default board). A compound project plan previews those initial states in the creation batch itself; the objective verifies the current end state rather than counting how many move requests were sent. For an earlier saved objective, already-correct tickets count towards that split. Explicit counted mutations keep their existing reservation limits. Already-correct ticket move/change checks are read-only.
- Compatible reversible batches of at most 100 operations may run directly only from the person's explicit request, with no attachments, foreign lookup or folder material, subject to the existing permissions and organization/person confirmation settings. File plans still need one confirmation of their prepared changes. Several deletions and all-list deletion require confirmation. Resumes retain the original human wording rather than treating the continuation control as new authority.
- An unproductive explicit Continue halts further model calls. The user can change the request, close it as manually accepted (not database-verified), or stop it without undoing the work. A named singular to-do deletion is limited to one exact unique owned record and refuses a model-selected different record; missing or ambiguous matches require clarification.
- Simulated regressions exercise the owner's verbatim request, a real attached test file, a hidden file instruction, an older saved split resumed after a provider limit, wrong/ambiguous named deletions, all-delete preview, already-correct tickets, and a blocked Continue. The actual GPT Sol rerun and browser interaction are not certified by these tests. No new runtime dependencies or migration.
