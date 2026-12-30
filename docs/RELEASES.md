# Releases, and what your DevOps tool does

AstraForge decides **whether** a commit may go somewhere. GitHub Actions, GitLab CI or Azure Pipelines **does** it.

| Step | Where it happens |
| --- | --- |
| Asking, approvals, freezes, locks, checks, how long an approval lasts | AstraForge only. Nothing about it is sent to the other tool |
| Is the newest commit of the branch still the approved one? | AstraForge reads it from the other tool |
| Starting the pipeline | AstraForge sends one instruction: run this pipeline on this branch |
| Building and deploying | The other tool only |
| The end: done or failed | The pipeline tells AstraForge, or a person marks it |

## How long an approval counts

An approval is for one commit, in one environment as it was. It ends, and someone has to approve again, when

- it is older than the days of the environment, 7 unless you change it,
- the repository, pipeline, connection or branch of the environment was changed,
- someone who gave it may not approve releases any more,
- a critical security issue was found in this repository since.

AstraForge looks once an hour and again right before the start. When the number of approvals was changed, the higher one counts.

## Who may weaken the rules

Fewer approvals, a longer time, no tests, another pipeline, removing an environment, ending a freeze or opening a lock of someone else needs a second person. It waits under **Second person**. Someone who holds the right alone in their team can go on, and the history says that nobody else could agree.

## An emergency

It goes past freezes and open problems, but one other person still approves it. In the settings of an environment you can let people with the right *Release alone in an emergency* do it alone. Everyone who approves releases is told at once, and someone else writes the review afterwards.

## Close the other door

Whoever can start your pipeline directly in GitHub, GitLab or Azure DevOps goes past AstraForge. Close this in two steps.

**1. Let the pipeline ask.** Copy [`deploy/pipeline/ask.sh`](../deploy/pipeline/ask.sh) into your repository and call it before the step that deploys. Any other answer than yes stops the run, also when AstraForge cannot be reached. Make a service account under **Teams, Company sign-in** with the right *Start a pipeline*, and give it a role with that right in the team.

GitHub Actions:

```yaml
- name: May this go live?
  id: release
  env:
    ASTRAFORGE_URL: https://astraforge.example.com
    ASTRAFORGE_CLIENT_ID: ${{ secrets.ASTRAFORGE_CLIENT_ID }}
    ASTRAFORGE_CLIENT_SECRET: ${{ secrets.ASTRAFORGE_CLIENT_SECRET }}
  run: echo "id=$(sh ask.sh Production "$GITHUB_REPOSITORY" "$GITHUB_SHA")" >> "$GITHUB_OUTPUT"
# your deployment comes here
```

GitLab CI:

```yaml
deploy:
  script:
    - RELEASE=$(sh ask.sh Production "$CI_PROJECT_PATH" "$CI_COMMIT_SHA")
    # your deployment comes here
    - sh ask.sh done "$RELEASE"
```

Azure Pipelines:

```yaml
- script: |
    RELEASE=$(sh ask.sh Production "$(System.TeamProject)/$(Build.Repository.Name)" "$(Build.SourceVersion)") || exit 1
    # your deployment comes here
    sh ask.sh done "$RELEASE"
  env:
    ASTRAFORGE_URL: https://astraforge.example.com
    ASTRAFORGE_CLIENT_ID: $(ASTRAFORGE_CLIENT_ID)
    ASTRAFORGE_CLIENT_SECRET: $(ASTRAFORGE_CLIENT_SECRET)
```

**2. Protect that step in the other tool.** Someone who can edit the pipeline could remove the question. So protect the branch and the pipeline file there, keep the secrets for production in an environment that only this pipeline can read, and limit who may start it.

The server has to be reachable from the runner. The personal edition listens only on your own PC, so this is for the server edition.

These examples were tested against AstraForge with `sh` and `curl`. They were not tested inside GitHub, GitLab or Azure DevOps.
