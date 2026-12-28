# Known gaps of 1.0.0rc1

## Built with stand-ins, never tried with a real account

| Item | What is missing |
| --- | --- |
| Azure installation (T21) | A deployment into a real subscription |
| Sign-in to Jira and Slack, GitHub Apps (T40) | An app registered with each of them |
| Two-way sync with Jira (T42) and Azure Boards (T43) | A test project in each |
| ServiceNow (T44) | A developer instance |
| GitHub, GitLab and Azure Repos, also watching a repository (T45) | A test repository in each |
| Company sign-in and provisioning | Entra ID, Okta and SailPoint. Keycloak was tested as a real server |
| AI providers and the ChatGPT plan | One real answer from each |
| 45 connections | A real account for each |
| Email | A real mail server |

## Not done

- A review by a second person, and a penetration test.
- Use by a real team, a test with a screen reader, and a test on a touch screen.
- A start on a real Windows PC by a person. GitHub runs all tests on Windows.
- The extension in a real Visual Studio Code.
- The security lab and the test step of the improvement pipeline inside a container. Both ran on Linux without one.
- Generated pipelines on GitHub Actions and Azure Pipelines, and the Bicep and Terraform examples in their own tools.

## Known limits

- Uploaded files are not scanned for malware.
- Requests of a signed-in person are not limited in number. Set a limit in the proxy.
- The company sign-in does not tell AstraForge which factors were used.
- A person can end all their sessions, but not one of them.
- The connection to the database uses TLS only when its address asks for it.
- The sync does not make sprints in Jira or Azure Boards, and does not start or close them.
- The state of an incident in ServiceNow is read when it is linked, not by itself.
- Attack ideas from a model try single requests, not a chain of steps like a person would.
- When a rollout stops because errors rose, the cause can be somewhere else.
- The parts cannot be left out yet. This is the next step, see the roadmap.

[The security review](../security/ASVS.md) lists 10 gaps of 253 points with the reason for each.
