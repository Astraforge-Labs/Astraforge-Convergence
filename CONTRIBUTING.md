# Contributing

Thank you for helping.

1. For anything larger than a small fix, open an issue first so we can agree on it.
2. Run the tests: `python -m unittest`. They need nothing installed and do not use the internet. One test also checks YAML if PyYAML is present. `ruff check . && ruff format --check .` and `prettier --check "astraforge/**/*.{js,css}"` check the style, in the versions that the Check workflow names.
3. Open a pull request and write "I agree to the contributor agreement". Read [CLA.md](CLA.md) first.

Read [the architecture](docs/ARCHITECTURE.md) before a larger change.

## Rules for the code

- A service that loads a record calls `access.reach` with the team of the record. A list uses `access.only`. A new record gets its team from `access.team_for_new`.
- Use Python's standard library only. A new dependency needs a very good reason.
- All outside requests go through `net.py`. Never open a connection another way.
- Anything that changes an outside service goes through `approvals.py`.
- Never log, return or display a key. Never put one in a test.
- The interface builds elements with `h()` and never from HTML text. Colours come from the variables in `astraforge.css`.
- Every feature must work with a keyboard, in light and dark, and on a narrow window.
- Errors say what happened and what to do next.
- Add a test for each fix that fails without it.
- A new request that changes something goes into [docs/actions.csv](docs/actions.csv), with whether the chat can do it.
- An ability of the AI prepares exact requests and nothing else. `abilities/rules.py` decides whether it waits for a yes, never the model. It looks at what the change does and where the words came from, and never at how a sentence starts.

| File | Purpose |
| --- | --- |
| `sso.py` | Single sign-on with OpenID Connect, and roles from groups |
| `scim.py` | Provisioning with SCIM 2.0 |
| `keys.py`, `keyservice.py` | Sealing of saved keys, with a key file, Azure Key Vault or HashiCorp Vault |
| `tokens.py`, `client.py`, `openapi.py` | Tokens, service accounts, device sign-in, the command line client and the API description |
| `ai.py` | Rules, limits and usage of AI models |
| `monitor.py`, `release.py` | Log lines, measures, the System page and switching between versions |
| `accounts.py` | Sign-in, authenticator codes, sessions, setup and resets for the server edition |
| `catalog.py`, `yamlish.py` | Applications, their owners and repositories, and the Backstage import |
| `install.py`, `deploy/` | Server setup, checks, updates, backup, restore and moving in |
| `history.py` | Named events, before and after, sealing, search and export |
| `people.py` | Divisions, teams, people, roles and invitations |
| `access.py` | People, permissions and the check that every route needs |
| `web.py` | The one path for every request: limits, headers, errors, streams |
| `server.py` | Routes and the personal web server |
| `jobs.py` | Background work. Every handler must be safe to repeat |
| `teamserver.py`, `postgres.py`, `keys.py` | Web server, database and key encryption of the server edition |
| `providers.py`, `chatgpt.py`, `context.py`, `chat.py` | AI models and conversations |
| `ask.py`, `answering.py`, `objectives.py` | What the AI can look up, one answer from the question to the end, and what is still open of a request |
| `abilities/` | What the AI can change. `catalog.py` lists it, `rules.py` decides what waits for a yes, `orders.py` compares a change with the typed words after a text of others, `plans.py` runs and undoes it |
| `work_import.py`, `ideas.py` | Project plans from a file, and the ideas under the question box |
| `connector.py`, `connectors/` | Connections |
| `github.py`, `cops.py`, `rules.py`, `deploy.py`, `projects.py` | The four Astra sections |
| `home.py` | The first page and the first steps |
| `sandbox.py` | Running code without a network |
| `lab/` | Attacks against an isolated copy. Not part of the installed app |
| `modules/` | Parts that can be left out, one folder each. See [docs/MODULES.md](docs/MODULES.md) |
| `routing.py`, `rowrules.py` | What the core and the modules share: requests with their permissions, and row rules |
| `feedback.py`, `updates.py` | Feedback, unexpected errors, features for some teams, signed releases |
| `hosts.py`, `grants.py` | GitLab and Azure Repos, sign-in to other services |
| `issues.py`, `readers.py`, `signing.py` | One record for each security problem, formats of other scanners, signed results |
| `reviews.py`, `releases.py`, `quality.py`, `proofs.py` | Change review, release control, tests and kept proof of a fix |
| `board.py`, `tickets.py`, `planning.py`, `notices.py` | Board design, the ticket page, sprints, messages and search |
| `db.py`, `vault.py`, `approvals.py`, `net.py` | Storage, keys, approvals and network safety |
| `web/` | Interface, one file for each section |

Before a release, complete [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md).

## Changing the tables

Two versions run on the same tables during an update. Only add tables and columns with a default. Remove something one version after its last use. `deploy/compatibility.sh` runs the tests of the version before on the new tables.
