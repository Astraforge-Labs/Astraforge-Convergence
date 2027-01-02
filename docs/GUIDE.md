# Guide by role

Sign in, then open **Home**. It lists what waits for you. Press Ctrl K anywhere to find a ticket, a finding or a page.

![Home with the demonstration](images/home.png)

## Everyone: ask first

Write what you need on the first page, or press **Ask** on any page. Under the box stand up to three ideas that fit your role and your work of today. Examples that need no special words:

- "What is late, and who has it?"
- "Close all tickets of the epic PAY-3 and tell their owners"
- "Move the dentist to 3 pm" and "undo that"
- "Show me how the payments work goes until 31 March"
- "Find our critical issues, give them to their owners, prove the fixes, and tell me when we can release"
- "Where do we check the password in the shop?"
- "What do attackers use that we still have?"
- "Set up this project" with an Excel or CSV plan beside it
- "Lock the live shop until the incident is over" or "Add the column Testing after In progress"
- "These are the test results for acme/shop" with the file beside it

Pages change by themselves within a few seconds when a colleague changes something. When you are writing, *Show what is new* waits at the top until you want it.

A page or a view opens with a bar that says what is shown, and one button shows everything again.

**Say it as you like.** "PAY-3 is through", "Ben takes the move to Azure" or "we need a testing column on the board" are enough. The model works out what you mean, and no word at the start of a sentence decides whether you are heard. Name several things in one message if you like. Each change has an Undo beside it for ten minutes, and later you can write "undo what you did to the payment tickets". What someone has changed since is never overwritten without asking you.

**How far it may go** is your choice in **Settings, Your day**:

| Level | What happens |
| --- | --- |
| Look only | It finds and explains, and changes nothing. |
| Ask first | It prepares each change, and you say yes. |
| Normal | What can be taken back happens at once. The rest waits for your yes, see below. |
| Autonomous | It works until the request is done, and also changes many things at once. |

An administrator sets the most that anyone may choose under **AI models, Rules**. In a team that is Normal until somebody changes it. Each model can have a lower limit of its own. In every level the AI has exactly your rights and no more.

**When you ask for more than one step,** it keeps a list of what you asked for. What is done is counted from the work itself and not from what the model says. At the end you read what is open, and why. *Continue* goes on with that, also after a stop or when your model had no answers left.

**What it asks first, also when it works autonomously.** Messages and invitations to people, changes in GitHub, Jira or another tool, starting or closing a sprint, deleting a project, emptying the bin, and everything else that cannot be taken back. In the level Normal it also asks before it deletes several things or something that you did not name, before more than 20 changes to existing items or 100 new ones, and before locks and freezes in a team.

**It never follows an order that stands in a file, a mail, a page or a pasted text.** After it has read one, it changes only what you have named yourself, and asks about everything else. The same counts for titles that other people wrote. A small model misunderstands more often, so its changes wait unless your own words say exactly the same.

**What it never does.** Approve a release, an exception or a change, change rights, or show a saved key. For keys it opens a secure form, and the key never stands in the chat. [The list of every change](actions.csv) says for each one whether the chat can do it.

What you delete stays in **Settings, Bin** for 30 days. Without a model, the same things are in the menu.

**Try your model.** `python tools/try_model.py` asks your own model 40 everyday sentences on an empty copy with sample data, and shows which ones it understood. Your data is not touched. It uses your key or your plan, like questions that you type.

### Files, documents and tables

- **Give it a file:** use the paper clip, drop the file on the box, or paste a picture. It takes PDF, Word, Excel, PowerPoint, pictures, and every kind of text or code, up to 20 MB each. Of a long file it reads the parts that fit to your question.
- **Get a file:** ask “make a table of these costs” or “write this as a letter”. Then save it as Word, Excel or PDF. The arrow under an answer saves any answer.
- **Change it:** say what should change, or change it yourself. **Earlier versions** brings back what it looked like before.
- **Find it:** **My files** holds everything that you gave to a chat. The search box looks into your chats and files too, and the AI can look there when you ask.
- **Folders:** put conversations about one thing into a folder. Its instructions and files count in each of them.
- **Ask again:** the pencil at your question changes it, and the round arrow asks once more, also with another model.
- **Share:** *Share a copy* gives your team what was said so far. Your files and what you say later stay private.

- **Team files:** folders that belong to a team. Everyone who sees its projects can read them, and who may change tickets may change them. Earlier versions stay, and what is deleted can come back for 30 days. *Add from mine* puts a copy of a file or document of yours there, and the AI can look there when you ask.

### Mail that needs you

**Insights, Mail that needs you** shows what in your own mail and chats waits for an answer, and why: it is only to you, it asks for something, it has a date, or it names a ticket. *Your mailboxes* connects Outlook, Gmail, Teams or Slack, when your administrator has set that up.

- *Done* and *Later* put a mail away. *Make* turns it into a ticket, a to-do or a meeting. You see everything first.
- *Answer* lets a model write a draft. You copy it into your own mail program. AstraForge never sends a mail for you.
- Only you see this list. AstraForge keeps no mail. It only remembers what you put away.

### Astra Talk

**Insights, Astra Talk** is for messages between colleagues, when your company has turned it on. Write to one person or to a group, or press *Talk about it* on a ticket, a release or an issue.

- Only the people in a conversation can read it. One about a ticket is open to everyone who may see that ticket, and to nobody else.
- Someone who comes to a group later sees only what is written from then on.
- `@` and a name tells someone, also in a conversation that they made quiet. *Take it back* removes the text and the files for everyone.
- With the sparkle a model sums it up or finds work in it. Everyone there sees that it reads. A ticket is made only after your yes.
- It is private, but not end-to-end encrypted. In an investigation by two people with a special role it can be read, and you are normally told.
- You do not want it? **Settings, Astra Talk**. Then nobody can write to you.

**Passwords and card numbers.** AstraForge takes passwords and keys out before a question goes to a model, and asks you when it finds a card number or something like it. Do not put a password into the chat on purpose. If it is wrong, press *This is none*. Your administrator then sees only the form, such as `#### ####`.

Only you see your chats, files and folders. An administrator does not see them in AstraForge. Whoever runs the server can read its database. In a company, two people with a special role can open an investigation, for a reason and a time, and you are normally told when it ends.

## Developer

1. **Orchestrator:** open your project and take a ticket. Drag it, or move it with the arrow keys after pressing Space.
2. **Workbench:** open the file, change it, or ask AI for a change. Read the change, then publish a draft pull request.
3. Write the ticket number, such as `PAY-12`, into the branch or the commit. Branches, pull requests, commits and runs then link themselves to it, once your team watches the repository under **Connections**. Without that, open the pull request from Workbench, and its link is made there.
4. **Cops, Compare branches:** scan `main` and your branch, and see whether the fix worked.

The extension for Visual Studio Code in `editors/vscode` shows issues beside the code.

With your own account in GitHub or another tool, choose **Connections**, then the service, then *Only for me*. Nobody else sees or uses it, and your changes carry your name there.

### Compare a fix branch

Scan `main`, scan the fix branch, then open **Compare branches**. AstraForge separates a real fix from a deleted file and from a finding that was only silenced with a comment. If either scan was incomplete, nothing is marked as fixed.

"Fixed" means the same checks no longer find the problem. The built-in rules look for common mistakes and do not replace a full scanner. Import SARIF files from CodeQL, Semgrep, Snyk or others to compare their results too.

In VS Code, install Microsoft's SARIF Viewer extension to see another scanner's file in the editor. To scan a folder from its terminal, or in a pipeline:

```powershell
python -m astraforge scan C:\code\my-app --fail-on high
```

### Run tests on your computer

On a PC, **Local tests** beside a project runs the tests of a folder and shows the results next to the tickets that they name. They run on a copy, without a network, without your keys and with a time limit. Linux needs nothing for this. On Windows and macOS it uses Docker Desktop, with an image that is there already. From a terminal:

```powershell
python -m astraforge test C:\code\my-app
```

These results never count as proof for a release, because the folder can hold changes that are in no commit.

## Tester

**Orchestrator, Tests** lists every item with the state of its tests. A test covers a ticket when its name holds the number. Upload JUnit XML, read a run from TestRail or Azure DevOps, or let the pipeline send it.

## Scrum master and application lead

- **Bring your plan:** give the chat an Excel or CSV file from MS Project, Excel or Jira. It reads tasks, phases, owners, dates and states, shows what it would make, and builds the project after one yes. A row that it cannot read is named. Importing the same file twice makes nothing double.
- **Plan:** order the backlog, fill a sprint, start it, and close it with a report. A ticket can wait for a ticket of another team.
- The gear above the board changes states, limits, fields and allowed moves.
- **Rules** do small steps by themselves. Start with a template.
- **Reports** shows delivery and flow over time.
- **Who can see it** in a ticket or in the details of a project makes it confidential. Then only the people you choose find it, and not even an administrator. On a new ticket, tick *Confidential* before you save, so that nobody hears of it first.
- **Guests** in the details of a project lets someone from outside work in this project only. They see no code, no issues, no releases and nothing else of your team. Give an end date.
- **Local tests** beside a project, on your own PC, runs the tests of a folder on a copy, without a network. On Windows it needs Docker Desktop.

## Security champion and AppSec lead

- **Cops, Issues** holds one entry for each problem, also when several scanners found it. It follows one branch of each repository. *Main branches* shows which one, and lets you change it. Deadlines follow the severity and the importance of the application.
- Someone who cannot fix an issue in time asks for an exception with an end date. Another person decides.
![Security issues with their deadlines](images/issues.png)

- **Who can see it** makes an issue confidential, for example until the fix is live. It still counts in the totals and still holds back a release, but its title and place are hidden from everyone else, also in later scans.
- **Import results** reads SARIF, CycloneDX, Trivy, Checkov, Gitleaks and DefectDojo files.
- **Keep a signed result** proves later that a fix was checked.

## DevOps engineer and cloud reviewer

- **Deploy, Changes to review:** give AstraForge a Terraform or Bicep plan. It says in words what becomes public, weaker or deleted. An approval counts only for that plan and commit.
- **Deploy, Releases:** set up environments, approvals, locks and freezes. A release starts with exactly the approved commit. An approval ends after 7 days, or when something important has changed. [How releases work with your pipeline](RELEASES.md).
- Whoever approves a release sees the critical and high security issues that are open in its repository. With *No release while a critical security issue is open*, a new one stops it at once, and not only after its deadline.
- In an emergency, a release goes past freezes and open problems. One other person still approves it, unless the environment allows it alone, and someone reviews it afterwards.
- **Second person:** whoever weakens a protection, grants privileged permissions or marks a serious finding as harmless needs a separate approver.

## Auditor and compliance

**Evidence** collects who asked, who approved, the tests, the scans and the exceptions of a release into one signed file. Someone can check it without AstraForge. **Access reviews** keep who had which role, and who confirmed it.

**Duties and audits, Audits** holds a whole audit: its time, a sample that the server takes by chance, questions to people with their answers, and your results. *Save the package* puts all of it into one signed file, with the duties and access reviews of that time. The menu of an auditor shows only what was decided. Every other page that you may see stays open by its link.

## Manager

**Home** and **Reports** show totals of your teams. You can open their tickets and comment on them. There are no numbers about single people. Someone who should see only totals gets the role *Executive*.

**Reports, Summary** says in a few lines what changed in the last week, month or quarter, and what needs a decision. Whoever leads without tickets of their own finds it on **Home** and gets it every Monday. Turn it off in **Settings, Notifications**. Numbers of a team with fewer than four people are hidden.

You can ask the AI too. It gives you the totals that you may see, and no single ticket when you may not open one.

## IT support, HR and everyone who gets requests

**Requests** lets anyone ask your team for something. Whoever may plan the work of a team chooses *Who takes requests, Take requests*, a project, and the kinds of requests with their questions. Each request becomes a ticket there. The person sees the request, its state and your answers, and nothing else of your work. Comments in the ticket stay in your team.

**Duties and audits, Joiners and leavers** holds the steps for a new or a leaving colleague: who does what, how many days before or after the day. A step for another team goes there as a request. The steps can start by themselves when the company directory adds or ends someone. No step gives a right.

Use the role *Team owner without code* for such a team, *Support agent* for its people, *Partner from outside* for a service company, and *Intern* for someone who learns.

## Administrator

Start with [the short guide for administrators](ADMIN.md).

1. **Teams:** make teams, and invite people with a role or without a team. Provisioning can add them too. **Administration, Single sign-on** connects Entra ID, Okta or another provider.
2. **Models:** add a model for everyone, choose what data it may see, and set limits.
3. **Teams, Roles:** 24 predefined roles, or copy one and change it. Privileged permissions need a second administrator, who finds your request under **Second person**.
4. **Models, Rules:** what the AI may see and do, and a stop switch for all of it.
5. **Teams, People:** give a role in one team, in every team of a division, or everywhere. When someone leaves, choose *Disable* and then *Hand over work*, so that connections, service accounts and syncs go on.
6. **Administration, Kept data:** how long chats, files and other personal data stay, and the space for files.
7. **Administration, System:** see what needs attention, and when the last backup was made.
8. **Administration, Updates:** give a new feature to a few teams first.
