# Connections

Each service is one JSON file in `astraforge/connectors`. Restart AstraForge after you add or change one.

## Add a service

```json
{
  "id": "example",
  "name": "Example",
  "category": "Monitoring",
  "docs": "https://example.com/api-docs",
  "evidence": {"level": "docs", "source": "https://example.com/api-docs", "checked": "2026-12-28"},
  "base": "https://api.example.com",
  "self_hosted": false,
  "fields": [{"id": "token", "label": "API token", "type": "secret"}],
  "auth": {"type": "headers", "headers": {"Authorization": "Bearer {token}"}},
  "test": {"path": "/v1/me"},
  "operations": [
    {"id": "alerts", "label": "List alerts", "path": "/v1/alerts", "query": {"limit": "50"}, "items": "data",
     "map": {"title": "name", "key": "id", "status": "state", "url": "link"}}
  ]
}
```

- `items` is where the list is in the reply. Leave it out if the reply is a list.
- `map` says which value to show as title, key, status, detail and link.
- `params` on an action asks the person for a value, used as `{name}` in the path, query or body.
- `"writes": true` makes an action ask for approval every time.
- `"tasks": true` lets the board import from it.

Look at a similar file for other sign-in types. Then run `python -m unittest`. The tests call every action of every file against simulated replies.

Only add an action that you found in the service's own documentation, and link it. After you use it with a real account, say so in the pull request.

## Every action

"Checked against" says what the request was compared with. None has been tested with a live account yet.

| Service | Actions | Checked against |
| --- | --- | --- |
| Argo CD | List applications | API specification |
| CircleCI | List pipelines | Documentation page |
| HCP Terraform | List organizations; List workspaces | API specification |
| Jenkins | List jobs | API specification |
| Octopus Deploy | List projects | API specification |
| Auth0 | List users; List applications | API specification |
| CyberArk PAM | List safes; List privileged accounts | API specification |
| Microsoft Entra ID (read directory) | List users; List app registrations; List conditional access policies; List service principals | API specification |
| Okta (read directory) | List users; List applications; List recent events | API specification |
| SailPoint Identity Security Cloud | List identities; List access profiles; List roles; List sources; List certification campaigns | API specification |
| Azure DevOps | List projects; List recent builds; List repositories; List repositories of all projects; List results of a test run | Documentation page |
| Confluence Cloud | List spaces; List recent pages | API specification |
| GitHub | List repositories; List open issues; Create an issue (changes data, needs approval) | API specification |
| GitLab | List your projects; List issues assigned to you; List open merge requests | API specification |
| Jira Cloud | Search issues; Create an issue (changes data, needs approval) | API specification |
| Linear | List open issues | API specification |
| Notion | Search pages | API specification |
| Azure Key Vault | List secret names | Documentation page |
| HashiCorp Vault | List secret engines | API specification |
| Microsoft Azure | List subscriptions; List resources | Documentation page |
| Cloudflare | List zones | API specification |
| DigitalOcean | List droplets | API specification |
| BrowserStack | List builds | Documentation page |
| TestRail | List projects; List test runs; List tests of a run | Documentation page |
| Databricks | List clusters; List jobs | API specification |
| Power BI | List workspaces | Documentation page |
| Datadog | List monitors | API specification |
| Grafana | List dashboards; List alert rules | API specification |
| Prometheus | List active alerts; Run a query | API specification |
| Sentry | List organizations; List unresolved issues | API specification |
| Microsoft Defender XDR | List incidents; List alerts | API specification |
| Tenable Vulnerability Management | List scans; List vulnerabilities | API specification |
| OWASP Dependency-Track | List projects | Documentation page |
| GitGuardian | List open secret incidents | API specification |
| Snyk | List organizations; List open issues | Documentation page |
| SonarQube | List open issues | API specification |
| Freshservice | List tickets | Documentation page |
| Jira Service Management | List service desks; List your requests | API specification |
| PagerDuty | List open incidents; List services | API specification |
| ServiceNow | List open incidents; List open changes; Create an incident (changes data, needs approval) | API specification |
| HubSpot | List deals | API specification |
| Miro | List boards | API specification |
| Slack | List channels; Send a message (changes data, needs approval) | API specification |
| Hugging Face | Search models | API specification |
| Langfuse | List recent traces | API specification |

## Logos

Logos come from [Simple Icons](https://simpleicons.org), which records each owner's source. `astraforge/web/logos/sources.json` lists the source and brand rules for each. A service shows a letter when its logo is not available there or its licence does not fit. To add one, use the owner's own file, check that their brand rules allow this use, and record the source.
