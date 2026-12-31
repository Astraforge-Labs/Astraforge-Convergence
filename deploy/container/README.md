# AstraForge with containers

For Docker with the Compose plugin, on any system. Nothing in this folder is needed for the other kits.

## What you need

- Docker with the Compose plugin
- 2 processor cores and 4 GB of memory for up to 100 people
- A name that leads to this machine. Caddy gets the certificate by itself

## Install

```sh
cd deploy/container
cp .env.example .env                      # set ASTRAFORGE_HOST
install -d -m 700 secrets
openssl rand -hex 24 > secrets/postgres_password
chmod 644 secrets/postgres_password       # the folder protects it
sudo install -d -o 10001 -m 700 backups
docker compose build app
docker compose run --rm setup
docker compose up -d --wait
docker compose logs app                   # shows the address and code for the first administrator
```

Save the master key now: `docker compose cp app:/config/keys.json .`, move that file to a safe place, and delete it here.

| Task | Command |
|---|---|
| Check | `docker compose run --rm admin server check` |
| Back up | `docker compose run --rm admin backup /backups/NAME.dump` |
| Update | Back up, get the new version, `docker compose build app`, `docker compose run --rm admin server update`, `docker compose up -d --wait` |

## Afterwards

1. Put a TLS proxy in front of it. [docs/SERVER.md](../../docs/SERVER.md#tls-proxy) has examples.
2. Open the address, enter the code from the log and make the first administrator.
3. Open **Settings, First setup**.
4. Copy the master key to a safe place, and plan a daily backup. Try to restore one before you rely on it.

[docs/SERVER.md](../../docs/SERVER.md) holds the rest: files, backup and restore, updates without a pause, sizes, and what to do when something is wrong.

## Test of this kit

`test.sh` builds, starts, updates and restores in containers. It runs on GitHub for every change.
