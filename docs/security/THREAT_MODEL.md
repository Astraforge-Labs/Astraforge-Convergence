# Threat model

What AstraForge protects, from whom, and how. Read it with [the point-by-point review](ASVS.md), which lists the proof and the gaps.

## What there is to protect

| Level | Examples | Protection |
| --- | --- | --- |
| Secret | Keys of models and services, authenticator secrets, signing keys | Encrypted with AES-256-GCM, never sent to a browser, never in logs or backups in readable form |
| Confidential | Tickets, projects and issues that someone has closed | Only the people on the list, kept by row rules in PostgreSQL. No role goes around it, not even in a whole organization |
| Restricted | Findings, code, tickets, comments, files, evidence | Only the team, and there only people with a right for this area. Checked in the service and again by row rules in PostgreSQL. Turn on disk encryption for the database |
| Internal | Names, roles, history, totals | People with that permission. Totals of small teams are hidden |
| Open | The name and colour on the sign-in page, whether the server is alive | None |

## Who could attack

| Who | What they could try | What stands in the way |
| --- | --- | --- |
| A visitor without an account | Guess a password, use a stolen link, read a page | Every request needs a session. Attempts are limited for each account and address. Links work once |
| A person of another team | Open a record by its id, search for it, count its totals | The same answer as for a record that does not exist. The isolation test tries every role with every request |
| A person of the same team | Approve their own request, lower the rules for a moment, make a second account, hide a change | Whoever asks does not decide, also through a service account of their own. Weaker protection needs a second person, and new accounts need an administrator. An approval ends when its facts change. The history is sealed every minute |
| A manager or administrator | Read work that is not theirs, give themselves rights, sign in as someone else | They have totals only. Privileged permissions, any right for oneself, a sign-in link for someone with strong rights or confidential items, and handing over confidential items need a second administrator. **Not stopped:** an administrator who is alone. The history says so |
| Someone who wants to hide a problem | Make a serious issue confidential, so that nobody asks about it | Only whoever answers for risks can do that. The issue still counts and still holds back a release, and the history says who closed one, without its title. Calling it harmless needs a second person who can see it |
| Someone who looks around | Try many pages and ids | Refused attempts are in the history, and administrators get a message when there are many |
| Another website | Use the session of a signed-in person | Origin, content type and SameSite=Strict |
| A stolen token or pipeline key | Approve, change an account, make more tokens | Tokens cannot do these at all, and the rights to decide cannot be given to one. Tokens and service accounts have scopes and an end date |
| Someone who starts the pipeline in the other tool | Go past the approvals | The pipeline asks AstraForge before it deploys, see [Releases](../RELEASES.md). **Not stopped** when the pipeline does not ask, or when someone removes the question |
| Someone with a copy of the database | Read keys, sign in | Keys are encrypted with a master key that is kept elsewhere. Passwords use Argon2id |
| Someone with the database and the master key | Everything | **Not stopped.** Use a key vault and keep the two apart |
| Text in tickets, code, feedback or service replies | Give orders to an AI model | A model can only name one of a few fixed lookups, which read and never change anything, with the rights of the person who asks. Its answer is text, or one of a few fixed changes, which run with the rights of that person. Fixed rules, and not the model, decide which of them wait for a yes: everything that reaches other people or other tools, or that cannot be taken back, and in the level Normal also several deletions and very many changes. After the model has read a longer text of others, such as a ticket, a file, a mail or a page, a change starts only when the person has typed the item and each new value themselves. After it has read titles that others wrote, and while an earlier message holds a file or a pasted text, a change starts only when the person spoke of the item or of the new value. This counts in the level Autonomous too, except for titles. The person, the organization and each model can lower the level. **What is left:** when the person writes that the late tickets are done, a hidden order in a title could add up to 20 others to them. The person sees each of them and can take them back. Addresses that it writes are not links |
| A changed link, such as `../../etc/passwd` in place of an id | Open a file, another page or someone else's item | A link is a kind from a fixed list and an id of 32 characters. Anything else is refused before the database or a file is asked. The right to see the item is checked each time |
| A file with a trap | Fill the memory, break the reader, read other files, run a macro or a formula, show a page as AstraForge | Files are read in a process of its own with limits, and own XML definitions are refused. Nothing in a file is run. Every file is given out as a download that cannot run in the page. In made files a text never becomes a formula, and a formula can only calculate |
| Someone with access to the bucket for files | Read or swap files, learn whose they are | The names there are random. A file whose checksum changed is not given out. **Not stopped:** reading them. Limit who can open the bucket, and let the cloud encrypt it |
| Words in a file that speak to the AI | Give orders in the name of the person | Text of a file counts as text of others. After it, a change waits for a yes unless the person has typed the item and the new values themselves. Text that Word hides is left out |
| A connected service that was taken over | Send wrong data, lead the server to an inner address | Addresses are checked, redirects stop, answers have a size limit and are read as data |
| A changed release of AstraForge | Run other code on your server | Signed releases that are checked before installation, packages pinned by hash |

## Limits

| What | Limit |
| --- | --- |
| Request body | 30 MB |
| File in a ticket | 10 MB, always offered as a download, never opened by the server |
| File of a person | 20 MB, and 1 GB for each person unless an administrator changes it. Its name must fit to its content |
| Reading a file | In a process of its own: 40 seconds, 1 GB of memory on Linux, 300 MB unpacked, 2 million letters. No settings, keys or database there |
| Files from scanners | 30 MB and 50,000 results. XML with its own definitions is refused |
| Answer of a service | 20 MB, with a time limit |
| Repository for a scan | Checked for its size before and while it is unpacked |
| Password | 12 to 256 characters. Not the name, "password", "astraforge", a well-known series or a password from a published leak |
| Wrong sign-ins | See `accounts.py`: a growing wait for the account and for the address |
| Session | Ends after 30 minutes without use, and after 8 hours. Several at once are allowed. A disabled person is out with the next request |
| Invitation, reset link | Work once. A reset link ends after 24 hours |
| Jobs that take long | Scans, imports, sync and evidence run in the background, five tries each |
| Requests | 600 a minute for each person and each token, on each server. `ASTRAFORGE_REQUESTS_PER_MINUTE` changes it |

A limit against visitors who are not signed in belongs into your proxy. `deploy/container/Caddyfile` has none.

## What confidential does not mean

- Whoever runs the database or has a backup can read everything in it.
- What left before stays where it is: an email, a message in a channel, a file, a signed proof, an AI answer in the chat of someone else.
- Totals count confidential items, so that nobody is told that all is well when it is not. In a small team, a number can say that something exists.
- An AI model gets the text when a person on the list asks about it. The rules for models say which one may see what.

## The AI and the rights of a person

The AI has no account and no rights of its own. A change that it prepares is a list of requests of the app, which run as the person and are checked like a click: the right, the team, the project, and for a connection its list. The check happens when the change runs, not when it was prepared. Work in the background asks for the rights of that day too. What a role cannot do by hand, the chat cannot do for it.

## Ways to sign in

1. Password and authenticator code. A recovery code replaces the authenticator code once.
2. Company sign-in with OpenID Connect. A provider counts only after a test, passwords can be ended for everyone but one or two emergency administrators, and the last way in for an administrator stays. SAML works through Keycloak. The strength is set at the provider.
3. A token, a device code or client credentials, for the API only.
4. In the personal edition: the key from the launcher, only from the same computer.

There is no other way in.

## Keys

| Key | Made by | Where | Change it |
| --- | --- | --- | --- |
| Master key | `astraforge keys create`, or your key vault | A file outside the database, or the vault | `keys rotate`, then `keys prune` |
| Data keys, AES-256-GCM | AstraForge, one for each secret | In the database, encrypted with the master key | With each new value |
| File keys, AES-256-GCM | AstraForge, one for each file outside the database | In the database, encrypted with the master key | `keys rotate` wraps them again. The files stay as they are |
| Signing key for evidence, Ed25519 | AstraForge at first use | In the database, encrypted | Not offered yet |
| Release key, Ed25519 | `astraforge release key` | Offline, with whoever makes the releases | Make a new one and trust both for a while |
| Session, token and link secrets | The random source of the system, 256 bits | Only their SHA-256 hash is stored | They end by themselves |

## Who can read what is private

Chats, own files, documents that are not shared, to-dos and calendars belong to one person. In AstraForge only two people together can read them, with the right *case.manage*, inside the limits of an investigation. The right counts only for the whole organization, a second administrator has to agree when someone gets it, and no token can have it. An administrator who gives it to themselves needs a second administrator for that, a second person for the investigation, and leaves four events in the history. Whoever runs the server or the database can read it without AstraForge.

Messages in Astra Talk belong to the people in the conversation, and one about an item to whoever may see that item now. The database keeps this rule too. Only an investigation by two people reaches them otherwise. Astra Talk is not end-to-end encrypted, so whoever runs the server or its database could read them.

## Guests of one project

A guest is in no team. The session of the database does not name the team, so its rows stay hidden also when a check in the app is missing, and only the project opens through a list of its own. A guest gets four levels of rights to tickets and none to code, scans, releases, connections or models, and cannot hide a ticket from the team. They see the names of the people of the team, to mention them. A token of a guest opens nothing.

## Local tests

Only the personal edition runs code of a project, on a copy, in a place without network, without the home folder, except for Python itself when it lies there, and without the data of AstraForge, with a limit for time and output. On Linux this uses the namespaces of the kernel, elsewhere a container without rights. It stops mistakes and simple attacks. It is not a virtual machine: do not run code that you believe to be an attack.

## Known gaps

- A guest hears that something in the tickets of the team has changed, without what or where, because the live updates name only the kind of thing.
- The check for sensitive data finds what has a clear form. A password in a sentence without the word password, a number in a picture or text in another writing gets through.
- A legal hold covers chats, files, documents, tickets, comments, to-dos and calendars. It does not cover goals, plans of the AI and what lies in other tools.
- Syslog has no answer, so an event that is on its way when the line breaks can be lost. HTTPS has one.

- The checks were written by the same hands as the code. A second person and a penetration test are still missing.
- Files are scanned for malware only when ClamAV is set up.
- On Windows and macOS the process that reads a file has a limit for time and for what it unpacks, but none for its memory.
- Refused attempts wait up to a minute in memory before they are written. When the server is killed in that minute, they are lost.
- The personal edition trusts every program that runs under the same account.
