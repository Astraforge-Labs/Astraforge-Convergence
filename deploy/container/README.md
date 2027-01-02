# AstraForge with containers

For Docker with the Compose plugin, on any system. Nothing in this folder is needed for the other kits.

## What you need

- Docker with the Compose plugin
- 2 processor cores and 4 GB of memory for up to 100 people
- For a team: a DNS name that points to this server. Caddy obtains the certificate for a public name

## Install

In the folder of AstraForge:

```sh
sh deploy/container/start.sh                         # a trial on this computer, at https://localhost
sh deploy/container/start.sh astraforge.example.com  # for a team
```

On Windows with Docker Desktop, double-click `Start-Server.cmd`, or run `deploy\container\start.ps1 astraforge.example.com` in PowerShell.

The script creates a database password, builds the containers, sets up PostgreSQL and starts everything. It shows the address and a one-time code for the first administrator. Run it again to start AstraForge after a stop. It never replaces your data.

[docs/SERVER.md](../../docs/SERVER.md#containers) lists the same steps one by one.

**Save the master key now.** Without it, nobody can read the saved keys after a restore. In this folder, run `docker compose cp app:/config/keys.json .`, move the file to a safe place and delete it here.

| Task | Command |
|---|---|
| Check | `docker compose run --rm admin server check` |
| Back up | `docker compose run --rm admin backup /backups/NAME.dump` |
| Update | Get the new version, keep the files `.env`, `secrets` and `backups` of this folder, and run the start script. It saves a backup and updates the database |

## Afterwards

1. Open the address, enter the code from the log and make the first administrator.
2. Open **Settings, First setup**.
3. Copy the master key to a safe place, and plan a daily backup. Try to restore one before you rely on it.

[docs/SERVER.md](../../docs/SERVER.md) holds the rest: files, backup and restore, zero-downtime updates, sizes, and what to do when something is wrong.

## Test of this kit

`test.sh` installs with both start scripts, updates and restores. It runs on GitHub for every change. **Do not run it on a server with data.**
