# Versions and support

AstraForge is free software without a promise of support. These are the rules that the project follows.

## Supported versions

| What | Supported |
|---|---|
| AstraForge | The latest version. Security fixes go only there |
| Update from | The version before. From an older one, update one version after the other, or restore a backup into an empty database of the newest version |
| Python | 3.11 to 3.13 |
| PostgreSQL | 15 to 17, tested with 16 and 17 |
| Server | Linux with systemd, Windows Server 2022 and newer, containers on x86-64 and Arm |
| Browser | The last two versions of Edge, Chrome, Firefox and Safari. Tests run in Chrome |
| Personal edition | Windows 10 and 11. Linux and macOS work, and keys are protected there only by file permissions |

A version of Python, PostgreSQL or Windows leaves this list when its own maker stops security updates.

## How versions are numbered

Before 1.0, a change of the second number can change how something works. From 1.0, only the first number does. The address `/api/v1` stays compatible: fields and routes are added, not removed. A route that goes away is marked in the changelog one version before.

## Update

1. Read `CHANGELOG.md` for the new version.
2. Update a test server first, with a copy of the data.
3. Follow the update steps for your installation in `docs/SERVER.md` or `docs/AZURE.md`. Each makes a backup.
4. Open Administration, System, and check that nothing needs attention.

On a server, the version before works on the new tables, so you can go back without a restore until you update again. Going back further needs the backup.

## Your own computer: copy, restore, update

Stop AstraForge first. Run these in the folder of the app. On Windows, use `py` instead of `python` if that is how you start it.

```sh
python -m astraforge backup my-work.bak      # one file with everything: work, chats, documents, files, settings
python -m astraforge restore my-work.bak     # only into an empty data folder, so it never replaces work
```

- **Update:** make a copy, put the new version in place of the old one, and start it. Your data stays where it is.
- **Go back to the version before:** an older version does not open data that a newer one has changed. Move the data folder away, and restore the copy from before the update.
- **Another computer or Windows account:** your work comes along. Saved keys and passwords do not, because Windows protects them for your account. Enter them again.

The data lies in `%LOCALAPPDATA%\Astraforge` on Windows, and in `~/.local/share/astraforge` elsewhere. Set `ASTRAFORGE_DATA` to use another folder.
