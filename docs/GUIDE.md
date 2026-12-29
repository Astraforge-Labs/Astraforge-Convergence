# Guide by role

Sign in, then open **Home**. It lists what waits for you. Press Ctrl K anywhere to find a ticket, a finding or a page.

![Home with the demonstration](images/home.png)

## Developer

1. **Orchestrator:** open your project and take a ticket. Drag it, or move it with the arrow keys after pressing Space.
2. **Workbench:** open the file, change it, or ask AI for a change. Read the change, then publish a draft pull request.
3. Write the ticket number, such as `PAY-12`, into the branch or the commit. Branches, pull requests, commits and runs then link themselves to it, once your team watches the repository under **Connections**. Without that, open the pull request from Workbench, and its link is made there.
4. **Cops, Compare branches:** scan `main` and your branch, and see whether the fix worked.

The extension for Visual Studio Code in `editors/vscode` shows issues beside the code.

## Tester

**Orchestrator, Tests** lists every item with the state of its tests. A test covers a ticket when its name holds the number. Upload JUnit XML, read a run from TestRail or Azure DevOps, or let the pipeline send it.

## Scrum master and application lead

- **Plan:** order the backlog, fill a sprint, start it, and close it with a report. A ticket can wait for a ticket of another team.
- The gear above the board changes states, limits, fields and allowed moves.
- **Rules** do small steps by themselves. Start with a template.
- **Reports** shows delivery and flow over time.

## Security champion and AppSec lead

- **Cops, Issues** holds one entry for each problem, also when several scanners found it. It follows one branch of each repository. *Main branches* shows which one, and lets you change it. Deadlines follow the severity and the importance of the application.
- Someone who cannot fix an issue in time asks for an exception with an end date. Another person decides.
![Security issues with their deadlines](images/issues.png)

- **Import results** reads SARIF, CycloneDX, Trivy, Checkov, Gitleaks and DefectDojo files.
- **Keep a signed result** proves later that a fix was checked.

## DevOps engineer and cloud reviewer

- **Deploy, Changes to review:** give AstraForge a Terraform or Bicep plan. It says in words what becomes public, weaker or deleted. An approval counts only for that plan and commit.
- **Deploy, Releases:** set up environments, approvals, locks and freezes. A release starts with exactly the approved commit.
- In an emergency, a release can go out first. It stays visible until someone else has reviewed it.

## Auditor and compliance

**Evidence** collects who asked, who approved, the tests, the scans and the exceptions of a release into one signed file. Someone can check it without AstraForge. **Access reviews** keep who had which role, and who confirmed it.

## Manager

**Home** and **Reports** show totals of your teams, never a single ticket or person.

## Administrator

1. **Teams:** make teams, invite people, or connect the company sign-in.
2. **Models:** add a model for everyone, choose what data it may see, and set limits.
3. **Settings, System:** see what needs attention.
4. **Settings, Updates:** give a new feature to a few teams first.
