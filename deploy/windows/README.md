# AstraForge on Windows Server

For one Windows server. Nothing in this folder is needed for Linux, containers or Azure. To try AstraForge on your own Windows computer, you need none of this: see the [README](../../README.md#start-the-personal-edition).

## What you need

- Windows Server 2022 or newer, Python 3.11 or newer for all users, and PostgreSQL 15 or newer
- 2 processor cores and 4 GB of memory for up to 100 people
- An elevated PowerShell for the installation. The app itself runs as Local Service

## Install

Install Python for all users and PostgreSQL. Add the `bin` folder of PostgreSQL to the path. Then, in an elevated PowerShell in the AstraForge folder:

```powershell
$env:ASTRAFORGE_POSTGRES_ADMIN = 'host=127.0.0.1 user=postgres password=...'
.\deploy\windows\Install-AstraForge.ps1 -Url https://astraforge.example.com
Get-Content "$env:ProgramData\AstraForge\logs\astraforge.log"
```

AstraForge runs as Local Service from a scheduled task that starts with Windows. The settings are in `C:\ProgramData\AstraForge`. Run the same script from a newer version to update. A stop ends open requests at once.

## Afterwards

1. Put a TLS proxy in front of it. [docs/SERVER.md](../../docs/SERVER.md#tls-proxy) has examples.
2. Open the address, enter the code from the log and make the first administrator.
3. Open **Settings, First setup**.
4. Copy the master key to a safe place, and plan a daily backup. Try to restore one before you rely on it.

[docs/SERVER.md](../../docs/SERVER.md) holds the rest: files, backup and restore, zero-downtime updates, sizes, and what to do when something is wrong.

## Test of this kit

`Test-Install.ps1` installs, updates, backs up and restores on a test machine. It runs on GitHub for every change. **Do not run it on a server with data.**
