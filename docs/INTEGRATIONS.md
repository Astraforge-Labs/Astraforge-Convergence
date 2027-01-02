# Working with other services

Everything here follows the public documentation of each service and was tested against simulated services. None of it has been tested with a live account yet. Start with a test project.

## Sync with Jira or Azure Boards

Open a project, choose **Sync**, and match the states, types and people of both sides.

- Tickets, states and comments move in both directions, every two minutes. A webhook makes it faster.
- When only one side changed a field, the other one follows. When both changed the same field, the owner of the field wins, or a person decides under **Sync**. Nothing is overwritten without that.
- New items bring their comments, state history and, if you choose it, files.
- A ticket that is deleted on one side stays on the other.
- The sync acts with the rights of the person who saved it. When that person leaves, someone else has to save it again.

A message from a webhook is only a reason to look. Its content is never used, so repeated, late or false messages change nothing.

### What moves

| | Jira | Azure Boards |
| --- | --- | --- |
| Title, description, state, type, priority, owner, due date | Yes | Yes |
| Points | With the name of your field | Yes |
| Parent | Yes. A parent must stand on a higher level | Yes |
| Sprint of an item | Yes, by name. The key needs the right to read boards and sprints | Yes, by the name of the iteration |
| Text, number, date and choice fields | Match them with the fields of your board | The same |
| Comments | Yes | Yes |
| Files of new items, up to 10 MB | Yes | Yes |

A sprint that exists only there is made here, with its dates. A sprint that exists only here is not made there. Starting and closing a sprint stays with people, on each side.

When a parent is not part of the sync yet, the item waits for it and moves under it later. When one side changes the type and the other the parent, and the two do not fit, the type stays.

A sync from an older version keeps parents and sprints apart until you choose *Change* and turn them on.

## Work that links itself

Open a GitHub, GitLab or Azure DevOps connection and choose **Watch a repository**. AstraForge then looks every five minutes. The first look goes back 30 days.

- Branches, pull requests, commits on the main branch and pipeline runs that name a ticket, such as `PAY-12`, are linked to it. For a pull request, its title, text, branch and commits count.
- A pull request keeps its state: draft, open, merged or closed. A rule can act on it, for example move the ticket when it is merged.
- It uses the rights of the person who added it and stops when that person loses them.
- On the server, **Webhook** gives you an address and a secret, so that it looks at once. The message is only a reason to look.
- Of 50 pull requests at most, the commits are read in one look.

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

An emergency release, or one that failed, can open an incident. You see the text and confirm it. An incident that exists can be linked too, also after the release has ended. Link the same number again to read its state.

## Results from a pipeline

A pipeline with a token can send what it knows:

```
POST /api/v1/tests      {"repo": "o/r", "commit": "...", "branch": "main", "text": "<JUnit XML>"}
POST /api/v1/scans/import  {"repo": "o/r", "branch": "main", "commit": "...", "text": "<scanner file>"}
POST /api/v1/links      {"tickets": "PAY-12", "kind": "deployment", "url": "https://...", "label": "Test", "status": "done"}
POST /api/v1/releases/go         {"environment": "Production", "repo": "o/r", "commit": "..."}
POST /api/v1/releases/ID/finish  {"result": "done"}
```

`releases/go` asks whether this commit may go live now. See [Releases](RELEASES.md).

## Limit a connection

A connection works with everything that its key can open. For GitHub, GitLab, Azure DevOps and Jira you can name the repositories or projects it is for, and any connection can be for reading only. AstraForge refuses the rest, also in the chat. This does not replace a key with few rights, because the limit counts only inside AstraForge.

A key can be replaced under **Change** without setting up the connection again.

## Visual Studio Code

The folder `editors/vscode` holds an extension that shows issues in the code, your tickets, and whether a fix worked. See its README. It is not in the Marketplace.

## Permissions of a GitHub token

For GitHub, use a [fine-grained token](https://github.com/settings/personal-access-tokens) for the repositories you choose:

| Permission | Level | Used for |
| --- | --- | --- |
| Contents | Read and write | Open files, create a branch |
| Pull requests | Read and write | Create draft pull requests |
| Actions | Read and write | Show test results and runs, start a run |
| Commit statuses | Read | Show results from other test services |
| Issues | Read and write | Import issues to the board, create an issue |
| Workflows | Read and write | Only if you publish pipeline files |
