# Known limitations of 1.0.0rc1

## Tested with simulated services only

These parts are implemented and covered by automated tests. They have not been confirmed with a live account or system.

| Area | What is still missing |
| --- | --- |
| Azure installation | A deployment into a real subscription |
| GitHub, GitLab and Azure Repos | A test repository in each, also for watching a repository |
| Jira and Azure Boards sync | A test project in each |
| Sign-in to Jira and Slack, GitHub Apps | An application registered with each of them |
| ServiceNow | A developer instance |
| Single sign-on with Okta | A test tenant. Keycloak runs as a real server in the tests, and Entra ID was tried in one test tenant |
| SCIM provisioning | Entra ID, Okta and SailPoint |
| AI providers | One real answer from each except OpenAI, and one picture and one scanned PDF for each that reads images |
| ChatGPT plan sign-in | One complete sign-in and sign-out |
| Files in Amazon S3 and Azure Blob Storage | A real bucket and a real container. Both were tried with local emulators |
| ClamAV | A real installation. The test speaks its protocol |
| The 45 connections | A live account for each |
| Email | A real mail server, also for meeting invitations |
| Goals | One repository from a finding to its fix, with a real scan before and after |
| Patching | The live data sources, and the Windows script on a real machine |
| Calendar | A private address of a real Outlook and a real Google calendar |
| Other AI assistants | One real assistant over the Model Context Protocol |
| Pipeline template | One run on GitHub with a self-hosted runner |

## Not done yet

- An independent security review and a penetration test.
- Daily use by a real team.
- A usability test with people who have never seen it, a test with a screen reader, and a test on a touch screen.
- A release signed with an offline key.
- A test of the editor extension in a real Visual Studio Code.
- The security lab and the test step of the improvement pipeline inside a container. Both ran on Linux without one.
- Generated pipelines on GitHub Actions and Azure Pipelines, and the Bicep and Terraform examples in their own tools.

## AI

- How often a model understands a request depends on the model, and has not been measured. `python tools/try_model.py` measures it with your own model, on a copy without your data. In the level *Normal*, a reversible change runs at once, so a misunderstood one does too, with an Undo beside it.
- The chat can carry out about 80 of the changes in the application. About 125 more work only by hand, and about 65 stay with a person or a secure form on purpose. [The list](../actions.csv) names each one.
- A scanned PDF needs a model that reads images.

## Files and documents

- Files are scanned for malware only when you set up ClamAV. See [the server guide](../SERVER.md).
- Files are stored in the database until you choose another place. In a bucket or a container, they are not part of the database backup.
- The limit is 10 MB for a file in a ticket and 20 MB in a chat.
- Text is read from PDF, Word, Excel and PowerPoint files. Protected files and the old binary Office formats cannot be read.
- A PDF created by AstraForge supports the letters of western languages. For others, use Word or print the page.
- Tables support 25 Excel functions. Other formulas stay as text.
- A shared conversation is a copy. Two people cannot write in the same one.

## Server and integrations

- A person or token may make 600 requests a minute on each server. Visitors who are not signed in are limited only at sign-in, so set a limit in the proxy.
- The connection to the database uses TLS only when its address asks for it.
- AstraForge does not know which authentication factors were used at the identity provider.
- A pipeline that does not ask AstraForge can still be started in GitHub or Azure DevOps. [Releases](../RELEASES.md) shows the check to add.
- The sync does not create, start or close sprints in Jira or Azure Boards.
- The state of a ServiceNow incident is read when it is linked, not continuously.
- An external calendar is read once an hour and never written.
- AstraForge does not change lock files or checksum files. It creates a ticket with the command.
- AstraForge does not look for updates and does not install any by itself. An administrator can enter a signed release notice.

## Analysis

- The security lab tries single requests, not chains of steps like a human attacker.
- When a rollout stops because errors rose, the cause can be somewhere else.
- A burndown forecast uses the last four weeks. It names absences and does not include them.

[The OWASP ASVS self-assessment](../security/ASVS.md) lists 3 gaps in 253 requirements, with the reason for each.
