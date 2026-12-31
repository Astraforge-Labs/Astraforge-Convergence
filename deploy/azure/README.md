# AstraForge in Azure

For Container Apps, PostgreSQL, Key Vault and Front Door. Nothing in this folder is needed for the other kits.

The guide is [docs/AZURE.md](../../docs/AZURE.md). It has the values for development, test and production, the commands, and what it costs to watch.

| File | For |
|---|---|
| `main.bicep` | Everything that is created |
| `dev.bicepparam`, `test.bicepparam`, `production.bicepparam` | The values of each place. Fill in your own |
| `release.sh` | Brings a new version beside the old one, checks it and switches |
| `test.sh` | Checks these files without an account. It runs on GitHub for every change |

**It was never started in a real Azure account by the authors.** Try it in a test subscription first.
