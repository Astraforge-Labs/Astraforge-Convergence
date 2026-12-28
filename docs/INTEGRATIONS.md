# Working with other services

Everything here was built from the documentation of each service and tested against stand-ins. None of it was tried with a real account yet. Start with a test project.

## Sync with Jira or Azure Boards

Open a project, choose **Sync**, and match the states, types and people of both sides.

- Tickets, states and comments move in both directions, every two minutes. A webhook makes it faster.
- When only one side changed a field, the other one follows. When both changed the same field, the owner of the field wins, or a person decides under **Sync**. Nothing is overwritten without that.
- New Jira items bring their comments, state history and, if you choose it, files up to 10 MB. Azure Boards brings comments and state history.
- A ticket that is deleted on one side stays on the other.
- The sync acts with the rights of the person who saved it. When that person leaves, someone else has to save it again.

A message from a webhook is only a reason to look. Its content is never used, so repeated, late or false messages change nothing.

## Signing in instead of using a key

**Jira and Slack:** choose *Sign in instead of using a key*. You register an app there once and enter its client ID. AstraForge uses the authorization code flow with PKCE and renews the token by itself. Such a connection stops when the person who signed in leaves the team. Atlassian ignores PKCE today, so the client secret and the one-time state protect the sign-in there. Read Atlassian's rules for OAuth apps before you use one app for several organizations.

**GitHub App:** on the server edition, a GitHub App belongs to the team and not to a person. AstraForge opens a prepared form on GitHub. You bring back the App ID and the private key.

## GitLab and Azure Repos

Workbench, Cops and Deploy work with GitHub, GitLab (also your own server) and Azure Repos. Write a repository as `group/project` for GitLab and `project/repository` for Azure.

| Key | Needs |
| --- | --- |
| GitLab access token | `api`, or `read_api` and `read_repository` for reading only |
| Azure DevOps token | Code (read and write), Build (read and execute), Work items (read and write), Test management (read) |

## ServiceNow

Link a change request to a release, or let AstraForge create one after you confirm it. Turn on *Needs an approved change request* for an environment, and a release there starts only when ServiceNow says `approved`. AstraForge asks again right before the start.

## Results from a pipeline

A pipeline with a token can send what it knows:

```
POST /api/v1/tests      {"repo": "o/r", "commit": "...", "branch": "main", "text": "<JUnit XML>"}
POST /api/v1/scans/import  {"repo": "o/r", "branch": "main", "commit": "...", "text": "<scanner file>"}
POST /api/v1/links      {"tickets": "PAY-12", "kind": "deployment", "url": "https://...", "label": "Test", "status": "done"}
POST /api/v1/releases/ID/finish  {"result": "done"}
```

## Visual Studio Code

The folder `editors/vscode` holds an extension that shows issues in the code, your tickets, and whether a fix worked. See its README. It is not in the Marketplace.
