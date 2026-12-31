# Phoenix: words into work

Baseline: squash-merged main, 71b930efee1128f88b31a82952f89292a358d99b. Work only on feature/phoenix; main is not a development branch. This is an owner-directed build, not the old scheduled team-edition backlog.

The attached inventories are a planning snapshot from the prior handover, not independently certified results. All 89 tests are initially not run. Coverage classifications and historical source locations must be reconciled with the actual routes before they are marked implemented.

## Acceptance gates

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
