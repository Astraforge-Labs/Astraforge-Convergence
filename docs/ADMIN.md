# Administrator: the short guide

For whoever runs AstraForge for a team. The details are in [SERVER.md](SERVER.md), and who does what is in [GUIDE.md](GUIDE.md).

## Before the first team

1. **Two administrators.** Strong rights need a second one to agree. Alone, you can act, and the history marks it.
2. **Backup every day**, encrypted, to another machine. Keep `keys.json` somewhere else again. See [Back up and restore](SERVER.md#back-up-and-restore).
3. **Try one restore** on another machine and write down the time.
4. **Decide two numbers:** how much work you may lose, and how long you may be without AstraForge. With a daily backup you can lose a day. A good start for a trial is one day and four hours.
5. **Models, Rules:** choose which model may see which data. Without a rule for sensitive data, think of everything as sensitive.
6. **Connections:** give each one only the repositories or projects that it needs, and tick *For reading only* where that is enough.
7. **Administration, Kept data:** choose how long chats, files and other personal data stay, and how much space each person has for files. To keep files outside the database or to scan them for malware, see [SERVER.md](SERVER.md).
8. **Pipelines:** add the question to AstraForge, see [RELEASES.md](RELEASES.md). Without it, someone can start a deployment in GitHub or Azure DevOps and go past the approvals.

9. **Duties and audits, Duties:** press *Add the usual duties* and give each one to someone. It reminds two weeks before, on the day, and when it is late. What you write when it is done is the proof for an audit.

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
| A change needs to be proven | **Evidence**, or `astraforge --config FOLDER history check` |

## What you cannot see

Confidential tickets, projects and issues are open only to the people on their list. You are not on it, on purpose. When someone with such items leaves, a second administrator agrees, and they go to someone in the team.
