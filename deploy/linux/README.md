# AstraForge on Linux

For one server with systemd. Nothing in this folder is needed for Windows, containers or Azure.

## What you need

- A Linux server with systemd, Python 3.11 or newer and PostgreSQL 15 or newer
- 2 processor cores and 4 GB of memory for up to 100 people
- Root rights for the installation. The app itself runs as its own user without rights

## Install

Install PostgreSQL first. Then, as root in the AstraForge folder:

```sh
export ASTRAFORGE_POSTGRES_ADMIN='host=127.0.0.1 user=postgres password=…'
deploy/linux/install.sh https://astraforge.example.com
journalctl -u astraforge
```

The app goes to `/opt/astraforge`, the settings to `/etc/astraforge`. Run the same script from a newer version to update. It makes a backup first and keeps the version before in `/opt/astraforge/app.old`.

## Afterwards

1. Put a TLS proxy in front of it. [docs/SERVER.md](../../docs/SERVER.md#tls-proxy) has examples.
2. Open the address, enter the code from the log and make the first administrator.
3. Open **Settings, First setup**.
4. Copy the master key to a safe place, and plan a daily backup. Try to restore one before you rely on it.

[docs/SERVER.md](../../docs/SERVER.md) holds the rest: files, backup and restore, updates without a pause, sizes, and what to do when something is wrong.

## Test of this kit

`test.sh` installs, updates, backs up and restores on a test machine. It runs on GitHub for every change. **Do not run it on a server with data.**
