# A pipeline for your own copy

`astraforge.yml` brings a version to **development**, then to **test**, and to **production** after someone has approved it. It uses the installation for Linux on a runner of your own in each place. It holds only placeholders, so nothing here belongs to a real company.

## Set it up

1. Copy the file: `cp deploy/pipeline/astraforge.yml .github/workflows/deploy.yml`
2. Replace each placeholder:

| Placeholder | What to write | Example |
|---|---|---|
| `<<DEVELOPMENT_HOST>>`, `<<TEST_HOST>>`, `<<PRODUCTION_HOST>>` | The names under which people open each one | `astraforge.example.com` |
| `<<RUNNER_DEVELOPMENT>>`, `<<RUNNER_TEST>>`, `<<RUNNER_PRODUCTION>>` | The label of your own runner on each machine | `astra-prod` |

3. In GitHub, open **Settings, Environments**. Make `development`, `test` and `production`. For `production`, turn on **Required reviewers**, and do not let people approve their own run.
4. Give each environment its own values:

| Name | Kind | Meaning |
|---|---|---|
| `ASTRAFORGE_POSTGRES_ADMIN` | Secret | How the installation reaches PostgreSQL on that machine |
| `ASTRAFORGE_HOST` | Variable | The same name as above |

5. Check it: `sh deploy/pipeline/check.sh .github/workflows/deploy.yml`. The pipeline runs the same check first and stops as long as one placeholder is left.

## Good to know

- Each place has its own database, its own master key and its own secrets. Nothing goes from one to the other except the version.
- The installation makes a backup before each update and keeps the version before.
- A runner of your own runs what is in the repository. Use it only for a private copy, or allow only trusted people to start this pipeline.
- For Windows, containers or Azure, use the steps from the folder of that kit instead of the step "Install or update".
