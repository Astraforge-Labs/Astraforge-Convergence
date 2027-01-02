# Server guide

One server with 2 processors is enough for about 300 people who work at the same time. See [Size](#size) for the measurements.

The server edition is a release candidate. Use it for trials first, see [known limitations](launch/KNOWN_GAPS.md).

## What you need

| Item | Requirement |
|---|---|
| Server | 2 processor cores, 4 GB memory, 40 GB disk. Linux with containers or systemd, or Windows Server 2022 or newer |
| Database | PostgreSQL 15 or newer. The container setup brings version 17 |
| Python | 3.11 or newer. Not needed with containers |
| PostgreSQL client tools | `pg_dump` and `pg_restore`, at least as new as the database. Not needed with containers |
| Address | A name such as `astraforge.example.com` that points to the server |
| Certificate | Caddy gets one by itself for a public name. For an internal name, use a certificate from your own authority |
| Outgoing network | Your AI provider and the services you connect, on port 443. `api.osv.dev` for known vulnerabilities. For patching: `api.deps.dev`, `endoflife.date` and `www.cisa.gov`. The calendars that people add |
| A second place | For backups, the master key and a copy of the history |

Test and production need a server and a database each. Never point two environments at the same database.

## Files that matter

| File | Content | Who may read it |
|---|---|---|
| `astraforge.env` | Address, proxy, and the limited database account | The app |
| `keys.json` | The master key that protects saved keys | The app |
| `owner.env` | The database owner, for updates, backup and restore | Administrators only |

Back up `keys.json` once after setup and after each `keys rotate`. Keep it apart from the database backups. A backup without this file cannot open saved keys, and nobody can make the file again.

## Containers

`sh deploy/container/start.sh astraforge.example.com` does all of this in one step, see [deploy/container](../deploy/container/README.md). The single steps are:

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

## Linux with systemd

Install PostgreSQL first. Then, as root in the AstraForge folder:

```sh
export ASTRAFORGE_POSTGRES_ADMIN='host=127.0.0.1 user=postgres password=…'
deploy/linux/install.sh https://astraforge.example.com
journalctl -u astraforge
```

The app goes to `/opt/astraforge`, the settings to `/etc/astraforge`. Run the same script from a newer version to update. It makes a backup first and keeps the version before in `/opt/astraforge/app.old`.

## Windows Server

Install Python for all users and PostgreSQL. Add the `bin` folder of PostgreSQL to the path. Then, in an elevated PowerShell in the AstraForge folder:

```powershell
$env:ASTRAFORGE_POSTGRES_ADMIN = 'host=127.0.0.1 user=postgres password=...'
.\deploy\windows\Install-AstraForge.ps1 -Url https://astraforge.example.com
Get-Content "$env:ProgramData\AstraForge\logs\astraforge.log"
```

AstraForge runs as Local Service from a scheduled task that starts with Windows. The settings are in `C:\ProgramData\AstraForge`. Run the same script from a newer version to update. A stop ends open requests at once.

## TLS proxy

Outside the container setup, AstraForge listens only on this server, on port 8080. A proxy adds TLS. Caddy works on Linux and Windows with this file:

```
astraforge.example.com {
	reverse_proxy 127.0.0.1:8080 {
		flush_interval -1
	}
}
```

Other proxies need three things: pass the original `Host` header, set `X-Forwarded-For`, and do not hold back answers. For nginx that is `proxy_set_header Host $host`, `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for` and `proxy_buffering off`. Put the address of the proxy into `ASTRAFORGE_TRUSTED_PROXIES`. Without it, everyone seems to come from the proxy, and the limit on sign-in attempts counts them together.

## First sign-in

Open the address with `/#setup` and type the code from the log. It works once. You become the platform administrator. Then create teams and send invitations. Make a second administrator soon, because nobody else can reset your sign-in. When nobody can sign in any more, `astraforge --config FOLDER server rescue EMAIL` on the server makes someone an administrator and prints a link for a new password.

## Back up and restore

Run a backup every day, for example with cron or Task Scheduler, and copy it to another machine:

```sh
cd /opt/astraforge/app
/opt/astraforge/venv/bin/python -m astraforge --config /etc/astraforge backup /var/backups/astraforge/$(date +%F).dump
```

This file holds your work in readable form. Let a program of your choice encrypt it on the way, so that it never lies on the disk unprotected. With [age](https://github.com/FiloSottile/age):

```sh
age-keygen -o backup-key.txt        # once. Keep this file on another machine, together with a copy of keys.json
astraforge --config /etc/astraforge backup /var/backups/astraforge/{date}.age --through "age -r age1YOURPUBLICKEY"
astraforge --config /etc/astraforge restore FILE.age --through "age -d -i backup-key.txt"
```

`{date}` becomes the day and the time. To set it once, add `ASTRAFORGE_BACKUP_THROUGH="age -r age1YOURPUBLICKEY"` to `owner.env`. AstraForge puts a checksum behind the data, so a file that was cut off is refused. **Administration, System** shows when the last backup was made, and warns after a week without one.

A backup is useful only after a restore was tried. Try it on another machine twice a year, and write down how long it took. The command says it at the end. Restore works only into a database without tables:

1. Stop AstraForge.
2. Empty the database as its administrator. This deletes everything in it:
   `psql -d astraforge -c 'DROP SCHEMA public CASCADE' -c 'CREATE SCHEMA public AUTHORIZATION pg_database_owner'`
3. Put back `keys.json` from the time of the backup, if it has changed.
4. Run `astraforge --config FOLDER restore FILE`. It checks the saved keys and the history, and signs everyone out.
5. Start AstraForge.

On a new server, run the setup first, then these steps with the old `keys.json`.

## Move work from the personal edition

Create the team and the person on the server first. Then run this once, on a machine that can reach the server's database, as the Windows user of the personal edition:

```
astraforge --config FOLDER move "%LOCALAPPDATA%\Astraforge" --team "Payments" --person asha@example.com
```

`FOLDER` holds copies of `astraforge.env` and `keys.json`. Delete these copies afterwards. Projects, applications, connections with their keys, models, scans, chats, drafts and the history are copied. A ChatGPT plan sign-in is not, because it works only in the personal edition.

## Keep the master key in a key vault

Instead of `keys.json`, the master key can stay in Azure Key Vault or HashiCorp Vault. It never leaves the vault. AstraForge sends only the small keys of single secrets there, and keeps an opened one in memory for five minutes. After a longer outage, saved keys cannot be used until the vault answers again. Everything else goes on.

| | Azure Key Vault | HashiCorp Vault |
|---|---|---|
| Key | RSA, 2048 bits or more | A transit key of the type `aes256-gcm96` |
| `ASTRAFORGE_KEY_SERVICE` | `azure:https://NAME.vault.azure.net/keys/KEY` | `hashicorp:https://vault.example.com:8200/transit/KEY` |
| Sign-in | Managed identity, workload identity, or `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET` | `VAULT_ROLE_ID` and `VAULT_SECRET_ID`, `VAULT_KUBERNETES_ROLE`, or `VAULT_TOKEN` |
| Rights | Role **Key Vault Crypto Service Encryption User** on the key. To rotate from AstraForge also **Key Vault Crypto Officer** | `read` on `transit/keys/KEY`, `update` on `transit/encrypt/KEY`, `transit/decrypt/KEY` and, to rotate, `transit/keys/KEY/rotate` |

To move from the key file, add `ASTRAFORGE_KEY_SERVICE` to `astraforge.env`, keep `ASTRAFORGE_KEY_FILE`, and start once. AstraForge seals every saved key again. Then remove `ASTRAFORGE_KEY_FILE`, but keep the file for as long as you keep older backups. Turn on soft delete and purge protection in the vault, because a lost key means lost secrets.

## TLS for the database connection

When PostgreSQL runs on another machine, add `sslmode=verify-full` and `sslrootcert=/path/to/ca.pem` to `ASTRAFORGE_DATABASE` and `ASTRAFORGE_DATABASE_OWNER`. Without it, someone in the network between could read everything or answer in place of the database. `server check` and the page **System** warn you.

## Leaked passwords

A new password that stands in a published leak is refused. A short list comes with AstraForge. For the full one, download the SHA-1 list of Have I Been Pwned with its official downloader as one file, sorted by value, and name it in `ASTRAFORGE_LEAKED`. Nobody outside is asked.

## Files outside the database

What people give to a chat, and files in tickets, lie in the database. This needs no setup, and each backup holds them. Move them out when they make the database large. Update every server first, then set `ASTRAFORGE_FILES` in `astraforge.env`:

| Place | `ASTRAFORGE_FILES` | Sign-in |
|---|---|---|
| A folder or a share | `folder:/var/lib/astraforge/files` | The account that runs AstraForge can write there, and nobody else can read |
| Amazon S3, and Garage, SeaweedFS, Ceph or others that speak like it | `s3:https://BUCKET.s3.REGION.amazonaws.com` or `s3:https://files.example.com/BUCKET` | `AWS_REGION`, and the role of the container or `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` |
| Azure Blob Storage | `azure:https://ACCOUNT.blob.core.windows.net/CONTAINER` | Managed identity with the role **Storage Blob Data Contributor** on the container |

Then run `astraforge --config FOLDER server check`. It writes, reads and deletes a small file. `astraforge --config FOLDER server files` moves what is there already. To move from one outside place to another, name the old one in `ASTRAFORGE_FILES_BEFORE`.

- **On your own servers:** for a test or a small team, stay with the database or use a folder, because neither needs another program. When several servers share the files, use a share or your own S3 storage. We tried it with Garage 2.6.0 on one machine, without TLS and only with sample files. For Garage, set `AWS_REGION` to the `s3_region` of its settings. The address needs `https://`, except on the same machine. MinIO speaks the same way, but its free edition is no longer maintained.
- **AstraForge encrypts each file before it leaves the server**, with an own key for each file, and the master key protects these keys. The bucket alone shows nothing, and without the master key nobody can open the files. So the backup of `keys.json` counts for them too. A new master key does not touch the files. If a tool of yours has to read the bucket, set `ASTRAFORGE_FILES_SEALED=no`. Files from before are read as they are, and `server files` encrypts them.
- Files in the database and the text of chats are not encrypted by AstraForge. Turn on encryption for the disk or the database.
- Keep the bucket or container private. AstraForge never gives out a link to it. People get each file through AstraForge, which checks their rights every time.
- The place sees random names, sealed content and sizes, but not the name of a file or whose it is. A checksum in the database shows when content was changed there. Such a file is not given out.
- **A backup of the database does not hold these files then.** Turn on versions or soft delete in the bucket for at least as long as you keep backups.

## Scan files for malware

Set `ASTRAFORGE_SCANNER` to `clamd:HOST:3310` or `clamd:/run/clamav/clamd.ctl`. ClamAV then checks every file before AstraForge keeps it. Set `StreamMaxLength` in `clamd.conf` to 25M. When the scanner does not answer, no file is taken.

## History outside the database

Set `ASTRAFORGE_HISTORY_COPY` to a folder on another disk or share that administrators of the database cannot change. `astraforge --config FOLDER history check` then also finds removed events.

## Zero-downtime update

With containers, two versions can run side by side:

```sh
docker compose build app                          # after getting the new version
docker tag astraforge:local astraforge:v2
sh bluegreen.sh start v2                          # backup, tables, and the new version beside the old one
sh bluegreen.sh check
sh bluegreen.sh switch                            # people and background jobs go to v2
sh bluegreen.sh return                            # only if something is wrong
sh bluegreen.sh finish                            # stops the old version
```

Only the active version runs background jobs. The version before keeps working on the new tables, so going back needs no restore.

## Size

Measured with `tools/load.py` on 28 December 2026. The machine was a cloud workspace with 2 processors, Linux, Python 3.13 and PostgreSQL 16. The app, the database and the simulated people shared these 2 processors. The data was invented: 100 teams, 2,000 people, 500,000 tickets in 500 projects, and 250,000 history events, together 344 MB.

| People clicking about every 5 seconds | Requests a second | Half under | 95% under | Failed |
|---:|---:|---:|---:|---:|
| 200 | 45 | 6 to 57 ms | 94 ms | 0 |
| 400 | 89 | 25 to 74 ms | 163 ms | 0 |
| 600 | 118 | 600 to 730 ms | 1.3 s | 0 |

Measured again on 31 December 2026 with the finer rules of access: 200 people, 44 requests a second, half under 11 to 69 ms, 95% under 166 ms, none failed.

At 600 people the 2 processors were the limit. Real people click less often than every 5 seconds. Scans, AI answers and imports were not part of the load.

| People signed in at the same time | App | PostgreSQL |
|---:|---|---|
| Up to 300 | 1 copy, 2 processors, 2 GB | 2 processors, 4 GB |
| Up to 1,000 | 2 copies, 2 processors each | 4 processors, 16 GB |
| More | Add a copy for each 400 people, then measure | 8 processors and more |

The lower rows are estimates from the first. Run `tools/load.py` on your own machine before you rely on them. It makes its own database and removes it again.

### Search in chats

The search uses the extension `pg_trgm`, which comes with PostgreSQL. AstraForge adds it with the update when the owner account may do that. If not, the search still works and reads all chats of the person, about half a second for 60,000 messages. An administrator of the database can add it before the update: `CREATE EXTENSION pg_trgm;`

## Live updates

An open page asks every three seconds whether something has changed. This needs no setting in the proxy. On our test machine with two cores, one server answered 380 such questions a second, and 500 open pages need 170. `ASTRAFORGE_LIVE=off` turns it off. Pages then change when someone opens them.

## Watch it

- **Administration, System** shows servers, failed jobs, late schedules and other problems.
- The log has one JSON line for each request and job, without names, addresses or content. Lines with the same `trace_id` belong together, also when a job continues a request. A `traceparent` header from your proxy is used.
- Set `ASTRAFORGE_METRICS_TOKEN` to a long random text to open `/metrics` for Prometheus or the OpenTelemetry Collector, with that text as bearer token. Alert on `astraforge_jobs_dead`, on `astraforge_errors_total`, and on slow `astraforge_request_seconds`.

- **Administration, History** also holds refused attempts, once an hour for each person and request. Administrators get a message when someone was refused 30 times or asked for 100 things that are not there within an hour.
- Each person and each token may make 600 requests a minute on each server. Change it with `ASTRAFORGE_REQUESTS_PER_MINUTE`. This does not replace a limit in your proxy against visitors.

## How long data stays

**Administration, Kept data** deletes old chats, files, calendar entries, done to-dos, done tickets, shared documents and AI numbers after the days that you choose, for everyone, for a team or for sensitive data. A legal hold is stronger than every rule. The history of changes stays forever, because it is sealed. It holds names and titles, so say so in your privacy notice. A backup keeps what it had, so delete old backups too.

## When something is wrong

`astraforge --config FOLDER server check` looks at the settings, the keys and the database, and says what to do. `/health/live` answers when the process runs, `/health/ready` when it can also reach the database.
