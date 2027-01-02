# Administrator: the short guide

For whoever runs AstraForge for a team. The details are in [SERVER.md](SERVER.md), and who does what is in [GUIDE.md](GUIDE.md).

## Before the first team

1. **Two administrators.** Privileged permissions need the approval of a second one. Alone, you can act, and the history marks it.
2. **Backup every day**, encrypted, to another machine. Keep `keys.json` somewhere else again. See [Back up and restore](SERVER.md#back-up-and-restore).
3. **Try one restore** on another machine and write down the time.
4. **Decide two numbers:** how much work you may lose, and how long you may be without AstraForge. With a daily backup you can lose a day. A good start for a trial is one day and four hours.
5. **AI models, Rules:** choose which model may see which data. *Sensitive data* on the same page looks at every text before it goes to a model or a team. Passwords and keys are taken out, and for card, account and identity numbers the person is asked first. Add your own patterns, such as `EMP-######`. It finds what has a clear form. It cannot read pictures.
6. **Connections:** give each one only the repositories or projects that it needs, and tick *For reading only* where that is enough.
7. **Administration, Kept data:** choose how long chats, files, done tickets and shared documents stay, for everyone, for one team or for sensitive data. The longest time that fits counts. *What would go now* shows what the next night would delete. Also choose how much space each person has for files. To keep files outside the database or to scan them for malware, see [SERVER.md](SERVER.md).
8. **Pipelines:** add the question to AstraForge, see [RELEASES.md](RELEASES.md). Without it, someone can start a deployment in GitHub or Azure DevOps and go past the approvals.

9. **Administration, Security tools:** send the history to Microsoft Sentinel, Splunk or another tool, so that your security team sees attacks where it looks already.
10. **Administration, Mail and chats:** if people should see what in their mail needs them, enter the application that they sign in to. Choose *Only sender, subject and time* unless the text is really needed. You never see their mail.
11. **Legal hold and investigations:** give the role *Legal and investigations* to two people who are not administrators, such as someone from legal and someone from HR. You need them before the first case, not during it.
12. **Duties and audits, Duties:** press *Add the usual duties* and give each one to someone. It reminds two weeks before, on the day, and when it is late. What you write when it is done is the proof for an audit.

## Every week

- **Settings, Feedback:** answer new ideas. *Make it work* turns one into a ticket. The state follows the ticket, and everyone who voted hears of it.

- **Administration, System:** failed jobs, the last backup, connections that do not work.
- **Administration, History:** filter for *refused*. A few are normal. Many from one person are worth a question.
- **Second person:** requests that wait for you.

## When something happens

| What | What to do |
| --- | --- |
| Someone leaves | **Teams, People:** *Disable*, then *Hand over work* |
| Someone may have a stolen key | **Connections:** *Change*, then a new key. The old one stops counting in AstraForge. Revoke it in the other tool too |
| The AI does something strange | **AI models, Rules:** *Stop all AI work*. Everything else goes on |
| Something urgent has to go live | An emergency release. One other person approves, and someone reviews it afterwards |
| No administrator can sign in | On the server: `astraforge --config FOLDER server rescue EMAIL`. This makes that person an administrator and prints a link for a new password. The history keeps it |
| A lawyer or an authority says that data must stay | Two people with the role *Legal and investigations*: **Legal hold**, *Start a legal hold* |
| There is a serious reason to read what someone keeps private | The same two people: **Legal hold**, Investigations. See below |
| A change needs to be proven | **Evidence**, or `astraforge --config FOLDER history check` |

## What you cannot see

Confidential tickets, projects and issues are open only to the people on their list. You are not on it, on purpose. You do not see chats, own files or calendars either. When someone with such items leaves, a second administrator agrees, and they go to someone in the team.

## Legal hold and investigations

- **A hold counts at once.** Someone names a person, a team or a project and says why. A second person agrees within 14 days, or it ends. While it counts, the database keeps a copy of everything of it that is deleted or changed. People notice nothing, unless you tell them. To end it, two people are needed again, and then the copies go.
- **An investigation** names the people, the days, what is looked at and, if you like, some words. A second person has to agree, and nobody goes alone, not even when there is only one. Only these two can use it, for up to 90 days. Each look stands in the history, without a name or a title. At the end the people are told, unless you chose otherwise and the second person agreed.
- **Nobody decides about themselves.** Someone whom it is about does not see the request, even with the same role.
- **Ask your lawyer first.** In many countries you may read private messages of employees only under conditions, or only after you told the works council. AstraForge keeps the rules that you give it. It does not know the law.
- A hold does not reach what is only in a backup, in another tool, or in a chat outside AstraForge.

## Astra Talk, guests and connections

- **Astra Talk is off.** Turn it on in **Settings, Astra Talk**, for everyone or without some teams. You cannot read a conversation that you are not in. Tell people that it is not end-to-end encrypted: whoever runs the server or its database could read it. Retention, legal hold and investigations cover it.
- **Guests** see one project. Whoever manages the team adds them. An invitation for someone new needs an administrator, like every other account. Look at them at the same time as at the members of a team: **Guests** in the details of each project.
- **Managers see only totals** is a switch on the page of a team. It counts for people whose only role there is Manager.
- **Connections only read at first.** To let one change something, untick *For reading only*. Someone with the right to decide about security exceptions, such as the AppSec lead, has to agree. When nobody else has that right, it goes on at once and the history says so. An own connection of one person needs no second one.

## Who sees what

- **Somebody new starts with only their own things:** chat, to-dos, calendar and files. **Teams, People, Invite a new person** does that. What belongs to a team comes with a role in that team, for as long as you choose.
- **The AI has the rights of the person who asks, and no others.** Every change that it makes goes through the same request as a click, and is checked again at the moment when it runs. A right that you take away also stops what was prepared before.
- **How far the AI may go without a yes** is set under **AI models, Rules**: look only, ask first, normal or autonomous. It starts with normal. People can choose a lower level for themselves, and a model can have a lower limit of its own. Messages to people, changes in other tools and what cannot be taken back wait for a yes in every level.
- **Each connection can have a list.** *Who may use it* on its page opens it for everyone in the team whose role uses connections, or only for the roles and people that you name, for reading or also for changing, with an end date if you like. The list never gives more than a role. Whoever would give themselves access needs a second person.
- **Identity tools** (Entra ID, Okta, CyberArk, Auth0, SailPoint) are only for the role *IAM administrator*, and for whoever that person adds. Nobody else finds them, also not through the chat. **After an update** from a version without this role, give it to somebody first: until then nobody sees such connections.
- **One person, two sides.** When somebody gets two rights that should be apart, such as asking for releases and approving them, AstraForge says so, and **Teams, People** shows it. It does not refuse it, because a small team may have no choice. Decisions about one's own request are always refused.

## Microsoft Purview

If your company uses Entra ID and Purview, **Administration, Microsoft Purview** connects them. Purview then says whether a question may go to a model, and keeps questions and answers for its own search, holds and investigations.

1. In Entra ID, register an application. Give it the application permissions `ProtectionScopes.Compute.User`, `Content.Process.User` and `User.ReadBasic.All` of Microsoft Graph, and consent as an administrator.
2. In Purview, make rules for this application.
3. Enter the directory ID, the application ID and the secret, and press *Try it*.

When this is on, the text of questions and answers goes to Microsoft. What the AI looks up in AstraForge does not. This was tested only with recorded answers and not yet with a real directory.
