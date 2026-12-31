# Run AstraForge on Azure

The files in `deploy/azure` make everything in one resource group. They are built and checked on GitHub, and they have not been deployed to a real subscription yet. Try them in a trial subscription first, and expect to correct something.

| Part | Service | Who can reach it |
|---|---|---|
| App | Container Apps, two or more copies in production | Azure Front Door through a private link, or named networks in `dev` |
| Database | PostgreSQL Flexible Server 17 | Only the private network |
| Master key | Key Vault, an RSA key that never leaves it | Only the private network, only the app's own identity |
| Settings, history copy, backups | File shares | Only the private network |
| Entrance | Front Door Premium with a web application firewall and a request limit | Everyone |
| Logs and alerts | Log Analytics, alerts by email | Your administrators |

Rough size of each stage. Look up prices in the Azure price calculator before you start, because Front Door Premium and a zone-redundant database are the large items.

| Stage | Entrance | Database | Copies of the app |
|---|---|---|---|
| `dev` | Direct, only from networks you name | 2 small cores, backups for 7 days | 1 |
| `test` | Front Door | 2 cores, 14 days | 1 |
| `production` | Front Door | 4 cores in two zones, 35 days and a copy in another region | 2 or more |

## Before you start

- A resource group for each stage, and the right to assign roles in it (Owner, or Contributor with User Access Administrator).
- The Azure CLI with Bicep. Sign in with `az login`.
- A container registry in the same resource group, with the image: `az acr build --registry REGISTRY --image astraforge:VERSION --file deploy/container/Dockerfile .`
- A domain name for each stage.

## First deployment

1. In `deploy/azure/STAGE.bicepparam`, set the host, the alert address and, for `dev`, your networks.
2. Set the values that never go into a file:

   ```sh
   export ASTRAFORGE_IMAGE=REGISTRY.azurecr.io/astraforge:VERSION ASTRAFORGE_REGISTRY=REGISTRY ASTRAFORGE_RELEASE=v1
   export POSTGRES_ADMIN_PASSWORD="$(openssl rand -base64 36)"
   ```

   Keep the password in your own password store. You need it for each deployment.
3. `az deployment group create --resource-group GROUP --parameters deploy/azure/STAGE.bicepparam`
4. Make the database and its two accounts: `az containerapp job start --resource-group GROUP --name NAME-setup`. The app cannot start before this has run once, so its first copies fail and try again.
5. With Front Door: approve the private link of the app's environment under **Networking, Private endpoint connections**. Add the DNS records for your domain: a CNAME to the output `frontDoorAddress`, and a TXT record `_dnsauth` with the output `domainCheck`.
6. With `direct`: bind your domain and a managed certificate to the container app.
7. Read the first setup code in Log Analytics: `ContainerAppConsoleLogs_CL | where Log_s contains "setup"`.

## Updates without a pause

`deploy/azure/release.sh` runs two releases side by side.

| Step | What happens |
|---|---|
| `start` | Makes a backup, starts the new release without traffic and updates the tables |
| `check` | Tests the new release at its own address |
| `switch` | Sends people to it, and lets it run the background jobs |
| `return` | Sends them back to the release before |

The release before keeps working on the new tables. A test on GitHub proves that for every change. So `return` needs no restore. With Front Door, run `check` from a machine inside the private network.

## Backups

PostgreSQL keeps its own backups for the days in the table above, and can go back to any minute in them. The job `NAME-backup` also writes a dump each night into the share `backups`. Copy it to another subscription. The key in Key Vault has purge protection, so a deleted vault can be recovered for 90 days. Without the key, saved passwords and tokens cannot be read.

## What is left to you

- Policies of your organization, such as required tags or a hub network.
- A second administrator, and the sign-in with your company account from `docs/PROVISIONING.md`.
- Sending the logs to your security team.
