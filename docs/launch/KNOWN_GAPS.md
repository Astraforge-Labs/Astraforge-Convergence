# Known gaps of 1.0.0rc1

## Built with stand-ins, never tried with a real account

| Item | What is missing |
| --- | --- |
| Azure installation (T21) | A deployment into a real subscription |
| Sign-in to Jira and Slack, GitHub Apps (T40) | An app registered with each of them |
| Two-way sync with Jira (T42) and Azure Boards (T43) | A test project in each |
| ServiceNow (T44) | A developer instance |
| GitHub, GitLab and Azure Repos, also watching a repository (T45) | A test repository in each |
| Company sign-in and provisioning | Okta and SailPoint, and provisioning from Entra ID. Keycloak was tested as a real server. Entra ID was tried with one person in a real test tenant |
| AI providers and the ChatGPT plan | One real answer from each but OpenAI, and one picture and one scanned PDF for each that can see |
| Files in Amazon S3 and Azure Blob | A real bucket and a real container. The S3 signature was compared with the one of Amazon's own library. Both were tried with local stand-ins: moto, and Azurite from Microsoft |
| ClamAV | A real one. The test speaks its protocol |
| 45 connections | A real account for each |
| Email | A real mail server, also for an invitation to a meeting |
| **The AI interface** | The questions in [GUIDE.md](../GUIDE.md), and a second model. One model from OpenAI answered 13 other questions and prepared some changes, in an invented company |
| Goals | One repository from a finding to its fix, with a real scan before and after |
| Patching | deps.dev, osv.dev, endoflife.date and the list of CISA, and the script for Windows on a real Windows machine |
| Calendar | The private address of a real Outlook and a real Google calendar |
| Other assistants | One real assistant over the Model Context Protocol |
| The pipeline template | One run on GitHub with an own runner |

## Not done

- A review by a second person, and a penetration test.
- Use by a real team, a test with a screen reader, and a test on a touch screen.
- A start by a person who has never seen it. The owner runs it on a Windows PC, and GitHub runs all tests on Windows.
- A release that is signed with a key that is kept offline.
- The extension in a real Visual Studio Code.
- The security lab and the test step of the improvement pipeline inside a container. Both ran on Linux without one.
- Generated pipelines on GitHub Actions and Azure Pipelines, and the Bicep and Terraform examples in their own tools.

## Known limits

- The chat can carry out about 80 of the changes that the app has. About 125 more work by hand only, and about 65 stay with a person or a secure form on purpose. [The list](../actions.csv) names each one.
- How often a model understands a sentence depends on the model. Nobody has measured it yet. `python tools/try_model.py` measures it with your own model, on a copy without your work. A wrong step that can be taken back happens at once in the level Normal, with an Undo beside it.

- Files are scanned for malware only when you set up ClamAV. See [SERVER.md](../SERVER.md).
- A person or token may make 600 requests a minute on each server. Visitors who are not signed in are limited only at sign-in. Set a limit in the proxy.
- Files lie in the database until you choose another place. Files in tickets can have 10 MB, and files in a chat 20 MB.
- When files lie in a bucket or a container, a backup of the database does not hold them.
- AstraForge reads the text of PDF, Word, Excel and PowerPoint files, but no text in pictures. A scanned PDF needs a model that can look at pictures. Protected files and the old formats of Office cannot be read.
- A PDF that AstraForge makes knows the letters of western languages. For others use Word, or print the page.
- Tables know 25 functions of Excel. Another formula stays as text.
- A shared conversation is a copy. Two people cannot write in the same one. Folders of conversations belong to one person.
- A pipeline that does not ask AstraForge can still be started in GitHub or Azure DevOps. [Releases](../RELEASES.md) shows the question.
- The company sign-in does not tell AstraForge which factors were used.
- The connection to the database uses TLS only when its address asks for it.
- The sync does not make sprints in Jira or Azure Boards, and does not start or close them.
- The state of an incident in ServiceNow is read when it is linked, not by itself.
- Attack ideas from a model try single requests, not a chain of steps like a person would.
- When a rollout stops because errors rose, the cause can be somewhere else.
- The forecast of a burndown knows only the last four weeks. It names who is away and does not count it.
- A calendar from elsewhere is read once an hour and never written.
- A file with checksums or a lock file is not changed by AstraForge. It writes a ticket with the command.
- AstraForge loads its own new version and checks it, and a person installs it.

[The security review](../security/ASVS.md) lists 3 gaps of 253 points with the reason for each.
