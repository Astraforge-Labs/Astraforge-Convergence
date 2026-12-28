# AstraForge Convergence

An open-source workspace for planning, building, checking and releasing software, with the AI model you choose. It runs on your own Windows PC.

![The planning board](docs/images/board.png)

| Section | What it does |
| --- | --- |
| **Chat** | Talk to any AI model you added. Attach text files, or data from a connected service. |
| **Astra Orchestrator** | Sprint plan, drag-and-drop board, and an assistant that reads the board and suggests tasks. |
| **Astra Workbench** | Open a GitHub repository, edit files, ask AI for a change, review it, and create a draft pull request. See test results, or open the branch in VS Code. |
| **Astra Cops** | Scan a branch for risky code, stored secrets, infrastructure and pipeline mistakes, and vulnerable packages. Compare two branches to see whether a fix worked. Import results from other scanners. |
| **Astra Deploy** | Build GitHub Actions and Azure Pipelines files, edit infrastructure and policy files, and start pipeline runs. |
| **Connections** | 45 services through one simple format. |

This is version 0.1, for one person on one PC. Read [what it does not do yet](#what-it-does-not-do-yet) before you rely on it.

## Start on Windows

1. Install [Python 3.11 or newer](https://www.python.org/downloads/windows/).
2. Download this repository (Code, then Download ZIP) and extract it.
3. Double-click `Start-Astraforge.cmd`.

Your browser opens. Keep the black window open while you use AstraForge, and close it to stop. There is nothing else to install: no packages, no Docker and no WSL.

From PowerShell: `python -m astraforge`. To use another port, add `serve --port 7400`.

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

Most connections only read. Four can also change something: create a GitHub or Jira issue, create a ServiceNow incident, or send a Slack message. AstraForge shows you exactly what will be sent and waits for your approval each time.

These connections were built from each service's published API description and tested against simulated replies. **They have not been tested against live accounts yet.** [docs/CONNECTORS.md](docs/CONNECTORS.md) lists every action and shows how to add a service with one JSON file.

For Workbench, Cops and Deploy, connect GitHub with a [fine-grained token](https://github.com/settings/personal-access-tokens) for the repositories you choose:

| Permission | Level | Used for |
| --- | --- | --- |
| Contents | Read and write | Open files, create a branch |
| Pull requests | Read and write | Create draft pull requests |
| Actions | Read and write | Show test results and runs, start a run |
| Commit statuses | Read | Show results from other test services |
| Issues | Read and write | Import issues to the board, create an issue |
| Workflows | Read and write | Only if you publish pipeline files |

## Compare a fix branch

![Comparing two branches](docs/images/compare.png)

Scan `main`, scan the fix branch, then open **Compare branches**. AstraForge separates a real fix from a deleted file and from a finding that was only silenced with a comment. If either scan was incomplete, nothing is marked as fixed.

"Fixed" means the same checks no longer find the problem. The built-in rules look for common mistakes and do not replace a full scanner. Import SARIF files from CodeQL, Semgrep, Snyk or others to compare their results too.

In VS Code, install Microsoft's SARIF Viewer extension to see another scanner's file in the editor. To scan a folder from its terminal, or in a pipeline:

```powershell
python -m astraforge scan C:\code\my-app --fail-on high
```

## Your data and safety

- Everything is stored in `%LOCALAPPDATA%\Astraforge`. There is no account and no tracking.
- On Windows, keys are encrypted for your Windows account. On other systems they are protected by file permissions only.
- Your text goes to the AI provider you choose. Dependency scans send package names and versions to [osv.dev](https://osv.dev). Connections talk to the service you connected. Nothing else leaves the PC.
- The app accepts requests only from this PC and only from the browser it opened. Do not put it on a network or behind a public address.
- Back up with `python -m astraforge backup D:\backup.sqlite3`. Stored keys only work for the same Windows account.

## Change the look

**Settings** has light and dark themes, density, product name and brand colour. Colours are adjusted automatically so that text stays readable.

## What it does not do yet

- Team sign-in, roles and shared projects. This is planned next.
- AI agents that act on their own. AI proposes, and you approve.
- Running your project's tests on the PC. Test results come from GitHub.
- Code hosting other than GitHub in Workbench, Cops and Deploy.
- Applying infrastructure, or running policies. It writes the files.
- Its own VS Code extension.

The plan is in [docs/ROADMAP.md](docs/ROADMAP.md).

## Licence

AstraForge Convergence is free software under the [GNU Affero General Public License v3.0](LICENSE).

- You may use it, also at work and to make money, and you may change and sell it.
- If you give someone a copy, or let others use your changed version over a network, you must offer them its complete source code under the same licence.
- To build a closed product with it, ask for a [commercial licence](COMMERCIAL.md).

The licence covers the code, not the [name and logo](TRADEMARKS.md). Other people's work is listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Want to help? Read [CONTRIBUTING.md](CONTRIBUTING.md).
