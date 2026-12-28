# Progress

Newest first. Each run adds: date, item, what was built, how it was tested (simulated or live), what is open, and what the next run should know.

## 2026-12-28, T01 Route permissions

- **Built:** `access.py` with 20 named permissions, a person with rights for each team, and the built-in person for the personal edition. All 58 routes declare their permissions, and `dispatch` checks them for any web server. Approving a change needs the right for that kind of change.
- **Tested:** 96 unit tests on Python 3.13, 165 browser checks in Chrome, own scan clean. All simulated.
- **Open:** routes check whether a person holds a right in any team. The check for the team of one record comes with T06, when records carry a team.
- **For the next run:** call `access.require(permission, team)` in the service that loads the record. Outside a request, use `access.acting_as`. The reviewed route list is in `tests/test_access.py`, so a new route needs a line there.

## 2026-12-28, plan

The branch, the rules and the backlog were created. Version 0.1 is the starting point: 81 tests pass on Windows and Linux. No product code has changed yet.
