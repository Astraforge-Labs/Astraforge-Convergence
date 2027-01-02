# AstraForge Convergence

AstraForge Convergence is an open-source, self-hosted workspace for software teams. It brings planning, code, security findings, releases and identity work into one place, and lets you work on all of it in plain language with the AI model of your choice.

Ask "what is late, and who has it?", attach a project plan and have it turned into sprints and tickets, or ask which critical issues still block a release. Every page also works by hand, without AI.

![The home page with the day, the assistant and a personal to-do list](docs/images/home.png)

> ### Project status: release candidate (1.0.0rc1)
>
> Use it for evaluation and for test projects, **not for production or confidential data yet**.
>
> - The automated tests pass on SQLite and PostgreSQL. Most external services were tested against simulated APIs, not live accounts.
> - There has been no independent security review and no penetration test.
> - There is no warranty and no guaranteed support.
>
> [Known limitations](docs/launch/KNOWN_GAPS.md) lists everything that has not been verified. Feedback is welcome in [Issues](https://github.com/Astraforge-Labs/Astraforge-Convergence/issues).

## Choose your edition

Both editions are the same code. You can start with the personal edition and move your work to a server later.

| | Personal edition | Server edition |
| --- | --- | --- |
| **For** | One person on one computer | Teams, with accounts and permissions |
| **Runs on** | Windows 10 or 11, macOS, Linux | Docker, Linux, Windows Server 2022 or newer, Azure |
| **You need** | Python 3.11 to 3.13. Nothing else | Docker with Compose, **or** Python and PostgreSQL 15 to 17 |
| **Hardware** | Any recent computer | 2 CPU cores, 4 GB memory, 40 GB disk for up to about 300 concurrent users |
| **Sign-in** | None. Only this computer can reach it | Password with an authenticator app, or single sign-on (Entra ID, Okta and other OpenID Connect providers) |
| **Database** | SQLite, built in | PostgreSQL with row-level security |
| **Time to start** | About 2 minutes | About 10 minutes for a trial |
| **Cost** | Free | Free |

An AI model is optional. You can add one after the start: an API key, a ChatGPT plan (personal edition only), or a local model with Ollama or LM Studio.

## Start the personal edition

**Option 1: download and open**

1. Install [Python](https://www.python.org/downloads/) 3.11 or newer, if you do not have it.
2. [Download the ZIP](https://github.com/Astraforge-Labs/Astraforge-Convergence/archive/refs/heads/main.zip) and extract it.
3. On Windows, double-click `Start-Astraforge.cmd`. On macOS or Linux, run `python3 -m astraforge` in the folder.

Your browser opens with an empty workspace. Keep the window with the program open while you use it, and close it to stop.

**Option 2: one command, without installing Python**

With [uv](https://docs.astral.sh/uv/getting-started/installation/), which downloads Python by itself:

```sh
uvx --from https://github.com/Astraforge-Labs/Astraforge-Convergence/archive/refs/heads/main.zip astraforge
```

**Explore it with sample data.** In the extracted folder, run `python docs/demo/shop.py` (`python3` on macOS and Linux). It opens a separate copy with a sample online shop: a running sprint, security scans and six weeks of history. Your own workspace is not touched. [The tour](docs/demo/README.md) takes five minutes.

## Start the server edition

You need [Docker Desktop](https://docs.docker.com/get-docker/), or Docker with Compose on Linux. Download and extract the ZIP as above.

| System | Command |
| --- | --- |
| Windows | Double-click `Start-Server.cmd` |
| macOS, Linux | `sh deploy/container/start.sh` |

The script builds the containers, sets up PostgreSQL and starts everything at **https://localhost**. It then shows a one-time code. Open the address it names, enter the code and create the first administrator. You need an authenticator app on your phone for the second factor.

Your browser warns about the certificate, because it was created on your own computer. That is expected for a local trial.

**For your team:** run the same script with the name of your server, for example `sh deploy/container/start.sh astraforge.example.com`. Caddy then obtains a public certificate. [Choose an installation](docs/START_HERE.md) compares containers, Linux, Windows Server and Azure, and [the server guide](docs/SERVER.md) covers backup, updates and single sign-on.

## First steps

1. **Connect an AI model** under **Set up, AI models**. The strongest model you can connect gives the best results. Use a local model when your data must not leave your network.
2. **Ask for something** on the home page, or attach an Excel or CSV project plan and write "set up this project".
3. **Connect a service** such as GitHub, Jira or ServiceNow under **Set up, Connections**. Use a token with the fewest permissions.

## What it can do

![One message becomes a project with a sprint and tickets, each change with an Undo](docs/images/chat.png)

*The pictures show sample data and simulated AI answers.*

| Area | Capabilities |
| --- | --- |
| **AI chat** | Looks up and changes work in plain language, across every area below. Reads and writes Word, Excel and PDF files |
| **Planning** (Astra Orchestrator) | Backlog, sprints, boards with your own states, fields and rules. Two-way sync with Jira and Azure Boards |
| **Code** (Astra Workbench) | Edit repository files, ask for a change, review it and open a draft pull request |
| **Security** (Astra Cops) | Scan branches, import SARIF and other scanner results, track remediation deadlines and verify that a fix worked |
| **Releases** (Astra Deploy) | Pipeline templates, infrastructure change review, approvals, freezes and signed evidence |
| **Patching** | Outdated and actively exploited components in repositories and on machines |
| **Governance** | Role-based access control, separation of duties, access reviews, legal hold and a tamper-evident audit trail |
| **Identity** | Single sign-on, SCIM 2.0 provisioning, and connections to Entra ID, Okta, SailPoint and CyberArk |
| **Calendar, goals, reports** | Your day, long-running goals, dashboards and a burndown with a forecast |
| **Connections** | [45 services](docs/CONNECTORS.md), each described in one JSON file |

## Technical decisions

| Decision | Reason |
| --- | --- |
| **The model proposes, the application decides** | The AI returns a structured request. The application checks it with your own permissions, like a click. Fixed rules, never the model, decide whether it needs confirmation |
| **Undo instead of constant confirmation** | Reversible changes that you asked for run at once and can be undone. Messages to people, changes in other systems and anything irreversible wait for your confirmation |
| **Untrusted content gives no orders** | Files, web pages, emails and titles written by others can carry prompt injection. After reading them, the AI changes only what you named yourself |
| **Python standard library only** in the personal edition | Nothing to install and a small supply chain. The server edition adds five packages and their dependencies, pinned by version and hash |
| **SQLite and PostgreSQL** | No database administration for one person. On a server, PostgreSQL row-level security enforces team separation a second time, below the application |
| **No front-end build and no CDN** | Plain JavaScript modules under a strict content security policy. The browser loads nothing from third parties |
| **Modules you can remove** | Calendar, goals, reports, patching, sync and others are folders. Delete one, and the rest keeps working |

More in [the architecture](docs/ARCHITECTURE.md) and [the threat model](docs/security/THREAT_MODEL.md).

## Your data

- The personal edition stores everything on your computer: `%LOCALAPPDATA%\Astraforge` on Windows, `~/.local/share/astraforge` elsewhere. The server edition stores it in your PostgreSQL database, and files optionally in S3 or Azure Blob Storage.
- There is no telemetry.
- Data leaves your system only for what you use: your AI provider receives your questions and the content needed to answer them, and connected services receive your requests. Dependency and patch checks send package names and versions to [osv.dev](https://osv.dev), [deps.dev](https://deps.dev) and [endoflife.date](https://endoflife.date), and read the list of exploited vulnerabilities from CISA. Optional integrations such as Microsoft Purview or a log export send data where you point them.
- Saved keys are encrypted. In the personal edition on macOS and Linux, only file permissions protect them.
- Never expose the personal edition to a network. It has no accounts.

## What has been verified

| Integration | Simulated tests | Live test |
| --- | --- | --- |
| OpenAI | Yes | A 12-week simulated organization, 13 questions in the chat |
| Microsoft Entra ID single sign-on | Yes | One test tenant |
| Keycloak (OpenID Connect and SAML) | Yes | Real server, in each test run |
| Docker, Linux, Windows Server installation | | Installed, updated and restored in each test run |
| Azure deployment | Template checks only | No |
| Okta, SailPoint, SCIM provisioning from Entra ID | Yes | No |
| GitHub, GitLab, Jira, Azure DevOps, ServiceNow and the other connections | Yes | No |
| Other AI providers | Yes | No |

## Documentation

| Guide | For |
| --- | --- |
| [Guide by role](docs/GUIDE.md) | Everyone |
| [Installation options](docs/START_HERE.md), [server](docs/SERVER.md), [Azure](docs/AZURE.md), [operations](docs/OPERATING.md) | Whoever runs a server |
| [Administration](docs/ADMIN.md), [single sign-on and provisioning](docs/PROVISIONING.md) | Administrators |
| [Connections](docs/CONNECTORS.md), [integrations](docs/INTEGRATIONS.md), [releases](docs/RELEASES.md) | Whoever connects other tools |
| [Security policy](SECURITY.md), [threat model](docs/security/THREAT_MODEL.md), [OWASP ASVS self-assessment](docs/security/ASVS.md) | Security teams |
| [Architecture](docs/ARCHITECTURE.md), [modules](docs/MODULES.md), [contributing](CONTRIBUTING.md), [API](docs/openapi.json) | Developers |
| [Versions and support](docs/SUPPORT.md), [roadmap](docs/ROADMAP.md), [changelog](CHANGELOG.md) | Whoever decides to use it |

## Licence

AstraForge Convergence is free software under the [GNU Affero General Public License v3.0](LICENSE). You may use, change and sell it, also at work. If you give it to others, or let them use your changed version over a network, you must offer them its complete source code under the same licence. For a closed product, ask for a [commercial licence](COMMERCIAL.md).

The licence does not cover the [name and logo](TRADEMARKS.md). Third-party work is listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
