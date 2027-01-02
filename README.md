# AstraForge Convergence

An open-source workspace for planning, building, checking and releasing software, with the AI model you choose. Run it on your own PC, or on a server for your teams. Keep the parts you need and change the rest.

![The first page with the line of the day, the question, and an own list](docs/images/home.png)

**Say what you need, in your own words.** The AI looks it up in your work and in the tools that you have connected, opens the right page, or puts a view together. It makes small changes at once and puts an Undo beside them. It asks you before it sends a message to people, changes something in another tool, or does something that cannot be taken back. Every page also works by hand and without AI.

![One message becomes a project with a sprint and three tickets, closes a ticket, and puts a call on the own list, each with an Undo](docs/images/chat.png)

*Pictures in this file show invented data, and the answers in them come from a stand-in for a model.*

| Section | What it does |
| --- | --- |
| **Home** | Your day, your own list, what waits for you, and one place to ask. Answers link to the exact items, and the AI sees only what you may see |
| **Your plan becomes a project** | Give the chat an Excel or CSV file from MS Project, Excel or Jira. Phases, sprints, tickets, owners, dates and states are there after one yes |
| **Files and documents** | Give the chat a PDF, Word, Excel or PowerPoint file or a picture. Get documents and tables back, save them as Word, Excel or PDF, and find everything again under My files |
| **Goals** | Work that goes on for days: from a finding to its owner, the fix, the proof and the release |
| **Views** | Pages with numbers, lists, boards and a burndown with a forecast, by asking or by hand. Pin, share, print, or make a report |
| **Calendar** | Your events with Outlook or Google, sprints, freezes, releases, and who is away |
| **Astra Orchestrator** | Backlog, sprints and a drag-and-drop board with your own states, fields and rules. Two-way sync with Jira and Azure Boards |
| **Astra Workbench** | Edit files of a repository, ask AI for a change, review it, and create a draft pull request |
| **Astra Cops** | Scan a branch, import results of other scanners, follow each issue to its deadline, and prove that a fix worked |
| **Patching** | What is old in your repositories and on your machines, what attackers use now, and when an update fits |
| **Astra Deploy** | Build pipeline files, review infrastructure changes, and release only what was approved and tested |
| **Reports and Evidence** | Totals with a written definition, and signed evidence for an audit |
| **Connections** | 45 services through one simple format |

> **Not sure which way fits you?** [Start here](docs/START_HERE.md): your own computer, a server on Linux, on Windows, with containers or in Azure, or your own pipeline. Each has its own folder and guide.

## See it in ten minutes

You need a computer with [Python 3.11 or newer](https://www.python.org/downloads/). No key and no account.

1. Download this repository (Code, then Download ZIP) and extract it.
2. On Windows, double-click `Start-Astraforge.cmd`. On Linux or macOS, open a terminal in the folder and run `python3 -m astraforge`. Your browser opens.
3. The workspace is empty and yours. The first page lists the first steps.

**Look around with invented data first.** In the folder, run `python docs/demo/shop.py` (on Linux and macOS `python3`). It opens a separate copy with an online shop: a running sprint, two scans and six weeks of history. It never touches your own workspace. [The tour](docs/demo/README.md) shows what to look at.

Keep the black window open while you use AstraForge, and close it to stop.

## Two editions, one code

| | On your PC | On a server |
| --- | --- | --- |
| For | One person | Teams, up to a few hundred people at once |
| Needs | Python, nothing else | Linux, Windows Server or containers, and PostgreSQL |
| Sign-in | The browser that the launcher opened | Password and authenticator, or your company sign-in (Entra ID, Okta, Keycloak and others), with provisioning |
| Rights | Everything | 24 roles, or your own, in a team, a division or everywhere. Teams do not see each other's work, and tickets, projects and issues can be confidential |
| Start | `Start-Astraforge.cmd` | [docs/SERVER.md](docs/SERVER.md), or [docs/AZURE.md](docs/AZURE.md) |

Work from a PC can move into a team later.

![A file in the chat, and the table that came back](docs/images/files.png)

![The planning board](docs/images/board.png)

## Use your own AI model

Open **Models**, then **Add model**. You can add several and switch between them in any conversation.

| What you have | Choose | What to do |
| --- | --- | --- |
| OpenAI API key | OpenAI | Paste the key, then press Find models. |
| ChatGPT plan | ChatGPT plan | Sign in on OpenAI's page and allow AstraForge to use your plan. No API key is needed. Your plan's limits apply. |
| Claude API key | Claude (Anthropic) | Paste a key from the Claude Console. |
| Gemini, Mistral, DeepSeek or OpenRouter key | The matching name | Paste the key, then press Find models. |
| Azure OpenAI | Azure OpenAI | Enter your resource address, key and deployment name. |
| No account, free on this PC | Ollama or LM Studio | Start the program, download a model in it, then press Find models. |
| Anything else that is OpenAI-compatible | Other compatible service | Enter the address ending in `/v1`, and a key if it needs one. |

Press **Test model** afterwards. It sends one short message, which online providers may charge for.

**Can I use my Claude Pro or Max plan?** No. Anthropic does not allow other apps to use those sign-ins, so Claude needs an API key, which is billed separately.

**Which model works best?** The strongest one you can connect. It chooses the right step more often and asks less. In our own first use, OpenAI's GPT Sol understood far more than a small Qwen model on a PC. Use a local model when your organization does not let its data leave.

**Which local model should I pick?** One that fits your graphics memory. Set **Limits** to a context size the model and your PC can handle. If answers are cut off, raise Longest answer.

## Connect your services

Open **Connections**, choose a service and paste its key. Use a key with the fewest permissions you need.

| Category | Services |
| --- | --- |
| Build and release | Argo CD, CircleCI, HCP Terraform, Jenkins, Octopus Deploy |
| Identity | Auth0, CyberArk PAM, Microsoft Entra ID, Okta, SailPoint Identity Security Cloud |
| Planning and code | Azure DevOps, Confluence Cloud, GitHub, GitLab, Jira Cloud, Linear, Notion |
| Secrets | Azure Key Vault, HashiCorp Vault |
| Cloud | Microsoft Azure, Cloudflare, DigitalOcean |
| Testing | BrowserStack, TestRail |
| Data | Databricks, Power BI |
| Monitoring | Datadog, Grafana, Prometheus, Sentry |
| Security operations | Microsoft Defender XDR, Tenable Vulnerability Management |
| Application security | OWASP Dependency-Track, GitGuardian, Snyk, SonarQube |
| IT service | Freshservice, Jira Service Management, PagerDuty, ServiceNow |
| Collaboration | HubSpot, Miro, Slack |
| AI tools | Hugging Face, Langfuse |

Most connections only read. A few can also create an issue, an incident or a message. AstraForge shows you exactly what will be sent and waits for your approval each time.

These connections were built from each service's published API description and tested against simulated replies. **They have not been tested against live accounts yet.** [docs/CONNECTORS.md](docs/CONNECTORS.md) lists every action and shows how to add a service with one JSON file.

Jira and Azure Boards can also stay in sync with a board in both directions. Workbench, Cops and Deploy work with GitHub, GitLab and Azure Repos. [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) explains both, and signing in instead of using a key.

For GitHub, use a [fine-grained token](https://github.com/settings/personal-access-tokens) for the repositories you choose:

| Permission | Level | Used for |
| --- | --- | --- |
| Contents | Read and write | Open files, create a branch |
| Pull requests | Read and write | Create draft pull requests |
| Actions | Read and write | Show test results and runs, start a run |
| Commit statuses | Read | Show results from other test services |
| Issues | Read and write | Import issues to the board, create an issue |
| Workflows | Read and write | Only if you publish pipeline files |

## Compare a fix branch

Scan `main`, scan the fix branch, then open **Compare branches**. AstraForge separates a real fix from a deleted file and from a finding that was only silenced with a comment. If either scan was incomplete, nothing is marked as fixed.

"Fixed" means the same checks no longer find the problem. The built-in rules look for common mistakes and do not replace a full scanner. Import SARIF files from CodeQL, Semgrep, Snyk or others to compare their results too.

In VS Code, install Microsoft's SARIF Viewer extension to see another scanner's file in the editor. To scan a folder from its terminal, or in a pipeline:

```powershell
python -m astraforge scan C:\code\my-app --fail-on high
```

## Run your tests here

On a PC, **Local tests** beside a project runs the tests of a folder and shows the results next to the tickets that they name. They run on a copy, without a network, without your keys and with a time limit. Linux needs nothing for this. On Windows and macOS it uses Docker Desktop, with an image that is there already. From a terminal:

```powershell
python -m astraforge test C:\code\my-app
```

These results never count as proof for a release, because the folder can hold changes that are in no commit.

## Reports

![Reports with a definition and a table for each chart](docs/images/reports.png)

Each chart says what it counts and can turn into a table. There are no numbers about single people, and teams with fewer than four members stay hidden. See [docs/OPERATING.md](docs/OPERATING.md).

## Your data and safety

- On a PC, everything is stored in `%LOCALAPPDATA%\Astraforge`. On a server, it is in your database. There is no tracking.
- Keys are encrypted: for your Windows account on a PC, and with a master key outside the database on a server. On Linux and macOS, the PC edition protects them by file permissions only.
- Your text goes to the AI provider you choose. Dependency scans send package names and versions to [osv.dev](https://osv.dev). Patching also asks [deps.dev](https://deps.dev) for versions and [endoflife.date](https://endoflife.date) for the end of support, and reads the public list of attacked weaknesses from CISA. Connections talk to the service you connected. Nothing else leaves.
- A change in an outside service is shown first and waits for your approval.
- Never put the PC edition on a network. It has no accounts.
- [SECURITY.md](SECURITY.md) says what AstraForge protects against and what not. [The review](docs/security/ASVS.md) lists the proof and the known gaps.

## Make it your own

**Leave out, replace or add whole parts.** Reports, evidence, goals, patching, the calendar, ticket rules, watched repositories, ServiceNow, the Jira and Azure Boards sync, and the improvement pipeline are modules: delete the folder and the rest still works. [docs/MODULES.md](docs/MODULES.md) shows how, with a complete example.

Change the name and colour in **Settings**. Add a service with [one JSON file](docs/CONNECTORS.md), a pipeline starter in `astraforge/starters`, or a scanner rule in `astraforge/rules.py`. [CONTRIBUTING.md](CONTRIBUTING.md) says which file does what. The API is described in [docs/openapi.json](docs/openapi.json).

Two parts are optional and off: [the security lab](lab/README.md), and [the way from feedback to a change with an AI model](docs/IMPROVE.md).

## What was not tested yet

This is a release candidate. Its tests run against stand-ins, on SQLite and PostgreSQL. These things have not happened yet:

- A measured test with real AI models. It has been tried with GPT Sol and a small Qwen model, and nobody has counted how often each picks the right look or change.
- A test with a real account of any calendar, code host or connected service. Of the sign-in providers, only Entra ID was tried, with one person in a test tenant.
- A review by a second person, and a penetration test.
- Use by a real team for daily work.

Start with a test project. The full list is in [docs/launch/KNOWN_GAPS.md](docs/launch/KNOWN_GAPS.md).

## All guides

| Guide | For |
| --- | --- |
| [Guide by role](docs/GUIDE.md) | Everyone |
| [Server](docs/SERVER.md), [Azure](docs/AZURE.md), [provisioning](docs/PROVISIONING.md), [running it over time](docs/OPERATING.md) | Whoever runs the server |
| [Connections](docs/CONNECTORS.md), [sync, code hosts and pipelines](docs/INTEGRATIONS.md) | Whoever connects services |
| [Releases, and what your DevOps tool does](docs/RELEASES.md) | Whoever releases software |
| [Threat model](docs/security/THREAT_MODEL.md), [security review](docs/security/ASVS.md) | Security |
| [Modules](docs/MODULES.md) | Whoever changes the app |
| [Versions and support](docs/SUPPORT.md), [roadmap](docs/ROADMAP.md) | Whoever decides to use it |

## Licence

AstraForge Convergence is free software under the [GNU Affero General Public License v3.0](LICENSE).

- You may use it, also at work and to make money, and you may change and sell it.
- If you give someone a copy, or let others use your changed version over a network, you must offer them its complete source code under the same licence.
- To build a closed product with it, ask for a [commercial licence](COMMERCIAL.md).

The licence covers the code, not the [name and logo](TRADEMARKS.md). Other people's work is listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Want to help? Read [CONTRIBUTING.md](CONTRIBUTING.md).
