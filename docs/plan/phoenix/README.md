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
