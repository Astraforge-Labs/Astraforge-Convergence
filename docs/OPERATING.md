# Running AstraForge over time

## Reports

**Reports** shows daily totals. Each chart has a definition and a table. AstraForge counts once an hour, and counts the last three days again each time.

- A person sees totals of the teams where they have *See totals for a team* or can see the tickets.
- A team with fewer than four members is hidden from everyone outside it, and is left out of larger totals.
- There are no numbers about single people.

If you imported old history, an administrator can count a whole year again: `astraforge api POST measures/count`.

## Feedback

Everyone can write and vote in **Settings, Feedback**. Administrators answer, hide or remove an entry. *Tell the project* prepares a text without names. You check it and send it yourself on GitHub. AstraForge sends nothing.

## Unexpected errors

**Administration, Updates** lists errors by kind, place in the code, version, and how often. It never keeps the message, the values or a name. Entries are removed after 30 days.

## Features for some teams first

Put each team into a group: early, standard or stable. Then choose who gets a feature. For a day after a feature reaches more teams, AstraForge compares the number of unexpected errors in an hour with the day before. When there are at least six in an hour and more than three times as many as before, it goes one step back and tells the administrators. Errors are not tied to one feature, so look at the list before you try again.

## Signed releases

Whoever makes your releases signs them. This can be you, if you change the code.

```
astraforge release key FOLDER       makes a key pair, once
astraforge release sign FOLDER      signs every file in the folder
astraforge release check FOLDER     refuses a changed, missing or added file
```

These commands need the package `cryptography`, which the server edition has.

Put the public key into `ASTRAFORGE_RELEASE_KEYS`. For `sign`, set `ASTRAFORGE_RELEASE_PRIVATE_KEY` for that one command. Keep the private key offline.

Before you sign, you can write `release.json` with `{"version": "1.2.0", "security": true, "deadline": "2027-03-01", "notes": "..."}`. An administrator can read the signed list in **Administration, Updates**. After the deadline, the system page shows a warning until the new version runs.

AstraForge does not look for updates and does not install any by itself.
